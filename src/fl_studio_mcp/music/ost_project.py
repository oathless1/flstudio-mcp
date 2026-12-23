"""Copy-only FLP authoring for trusted game-score templates. No plugin discovery."""

from __future__ import annotations

import os
import re
import struct
import sys
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

FACTORY = {
    "sfx": "Utility/SFX transitions/SFX transitions.flp",
    "basic": "Minimal/Basic/Basic.flp",
    "empty": "Empty/Empty.flp",
    **{s.lower(): f"Advanced/Instrumental/{s}.flp" for s in ("Metal", "Rock", "Jazz", "Funk")},
}


def engine():
    if sys.version_info < (3, 11):
        raise RuntimeError("Use Python 3.11+ for saved-project tools.")
    import flpkit

    return flpkit


def application():
    if sys.platform != "win32":
        raise RuntimeError("FL desktop rendering and factory aliases require Windows.")
    # A server administrator may pin the trusted executable. No tool argument executes a path.
    override = os.environ.get("FLSTUDIO_MCP_FL64")
    if override:
        exe = Path(override)
        if exe.is_absolute() and exe.name.lower() == "fl64.exe" and exe.is_file():
            return exe
        raise ValueError("FLSTUDIO_MCP_FL64 must point to an installed FL64.exe")
    root = Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Image-Line"
    for version in ("2026", "2025", "2024", "21", "20"):
        exe = root / ("FL Studio " + version) / "FL64.exe"
        if exe.is_file():
            return exe
    raise FileNotFoundError("Set FLSTUDIO_MCP_FL64 to the installed FL64.exe.")


def source(name, extensions=(".flp",)):
    if name.lower() in FACTORY and ".flp" in extensions:
        path = application().parent / "Data" / "Templates" / FACTORY[name.lower()]
    else:
        path = Path(name)
    if (
        not path.is_absolute()
        or str(path).startswith(("\\\\", "//"))
        or path.suffix.lower() not in extensions
        or not path.is_file()
    ):
        raise ValueError(
            f"Expected a local absolute {extensions} file or supported factory template"
        )
    return path.resolve(strict=True)


def new_folder(label):
    root = Path(os.environ.get("FLSTUDIO_MCP_OUTPUT", Path.home() / ".flstudio-mcp" / "ost"))
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=label + "-", dir=root)).resolve()


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Instrument(Spec):
    """Copy a saved generator from a trusted FLP, or add a local WAV sampler."""

    bank: str = Field(description="Factory alias, trusted absolute FLP, or WAV path")
    channel: int = Field(default=0, ge=0, le=999)
    name: str | None = Field(None, min_length=1, max_length=48, pattern=r"^[^\x00-\x1f]+$")
    mixer: int | None = Field(None, ge=0, le=125)


class Part(Spec):
    """Notes are [MIDI pitch, start beat, duration beats, velocity 1..127]."""

    channel: int = Field(ge=0, le=999)
    pattern: int = Field(ge=1, le=999)
    notes: list[tuple[int, float, float, int]] = Field(min_length=1, max_length=50000)
    transpose: int = Field(0, ge=-48, le=48)
    volume: float | None = Field(None, ge=0, le=1)
    pan: float | None = Field(None, ge=-1, le=1)


class Placement(Spec):
    pattern: int = Field(ge=1, le=999)
    track: int = Field(ge=1, le=500)
    start: float = Field(ge=0, le=100000, description="Start in beats from zero")
    length: float = Field(gt=0, le=100000, description="Clip length in beats")
    repeat: int = Field(1, ge=1, le=256)


class Curve(Spec):
    channel: int = Field(ge=0, le=999)
    points: list[tuple[float, float]] = Field(min_length=2, max_length=2048)


class Cue(Spec):
    title: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _-]{0,59}$")
    template: str = "basic"
    bpm: float | None = Field(None, ge=20, le=500)
    meter: str | None = Field(
        None,
        pattern=r"^(?:[1-9]|1[0-6])/(?:2|4|8|16)$",
        description="Global time signature, e.g. 3/4. Beat fields still use quarter notes.",
    )
    instruments: list[Instrument] = Field(default_factory=list, max_length=32)
    parts: list[Part] = Field(default_factory=list, max_length=512)
    clips: list[Placement] = Field(default_factory=list, max_length=2048)
    curves: list[Curve] = Field(default_factory=list, max_length=128)
    arrangement: int = Field(0, ge=0, le=999)
    replace_playlist: bool = False
    replace_notes: bool = False

    @model_validator(mode="after")
    def limits(self):
        if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", self.title.strip()):
            raise ValueError("Reserved filename")
        if (
            sum(c.repeat for c in self.clips) > 10000
            or sum(len(p.notes) for p in self.parts) > 250000
        ):
            raise ValueError("Split very large arrangements into cues.")
        if len({(p.pattern, p.channel) for p in self.parts}) != len(self.parts):
            raise ValueError("Combine notes for each pattern and channel in one part.")
        return self


def read(path):
    if path.stat().st_size > 256 * 1024 * 1024:
        raise ValueError("Project exceeds 256 MiB.")
    project = engine().read(path)
    if project.trial_saved:
        raise ValueError("This saved project cannot be edited reliably. Use a compatible template.")
    return project


def instrument_name(c):
    if not c.plugin:
        return "Sampler" if c.kind == 0 else None
    return c.plugin.vst.name if c.plugin.vst else c.plugin.internal_name


def inspect_project(name):
    m = read(source(name))
    return {
        **signature(events(source(name))[1]),
        "version": m.fl_version,
        "ppq": m.ppq,
        "bpm": m.tempo,
        "channels": [
            {
                "channel": c.index,
                "name": c.name,
                "instrument": instrument_name(c),
                "automation": c.is_automation,
            }
            for c in m.channels
        ],
        "patterns": sorted({n.pattern for n in m.notes}),
        "clip_count": len(m.playlist),
        "playlist": [vars(i) for i in m.playlist[:128]],
        "playlist_units": "ticks",
        "note_count": len(m.notes),
    }


def signature(rows):
    fields = dict(rows)
    n = int.from_bytes(fields.get(17, b"\x04"), "little")
    d = int.from_bytes(fields.get(18, b"\x04"), "little")
    markers = sum(t == 148 and int.from_bytes(b, "little") >= 0x8000000 for t, b in rows)
    return dict(
        meter=f"{n}/{d}", meter_markers=markers, meter_assumed=17 not in fields or 18 not in fields
    )


def set_signature(rows, meter):
    if signature(rows)["meter_markers"]:
        raise ValueError("This project has local time signature markers. Preserve its meter map.")
    for tag, num in zip((17, 18), map(int, meter.split("/")), strict=True):
        sites = [i for i, (t, _) in enumerate(rows) if t == tag]
        if len(sites) != 1:
            raise ValueError("Missing or ambiguous global time signature.")
        rows[sites[0]] = (tag, bytes([num]))


def events(path):
    f = engine()
    data = path.read_bytes()
    head, raw = f.codec.chunks(data)
    if len(head) != 6 or len(data) != 22 + len(raw):
        raise ValueError("Unsupported FLP container")
    rows = [(i, bytes(raw[o : o + n])) for i, o, n in f.codec.Stream(raw)]
    if b"".join(f.codec.frame_event(i, b) for i, b in rows) != raw:
        raise ValueError("Unsupported event framing. No output written.")
    return bytearray(head), rows


def save(path, head, rows):
    frame = engine().codec.frame_event
    raw = b"".join(frame(i, b) for i, b in rows)
    path.write_bytes(
        b"FLhd" + struct.pack("<I", 6) + head + b"FLdt" + struct.pack("<I", len(raw)) + raw
    )


def mixer_target(fields):
    # Modern rack blocks use a word (104) rather than the old byte (22).
    return int.from_bytes(fields.get(104, fields.get(22, b"\0")), "little")


def route_channel(block, insert):
    found = False
    for j, (tag, _) in enumerate(block):
        if tag in (22, 104):
            block[j] = (tag, insert.to_bytes(2 if tag == 104 else 1, "little"))
            found = True
    if not found:
        at = next((i for i, (tag, _) in enumerate(block) if tag == 219), len(block))
        block.insert(at, (22, bytes([insert])))


def channel_block(item, index):
    """Use the donor's own channel and plugin state. Never search VST folders."""
    wav = item.bank.lower().endswith(".wav")
    path = source("basic" if wav else item.bank)
    donor = read(path)
    origin = 0 if wav else item.channel
    c = next((c for c in donor.channels if c.index == origin), None)
    if not c or c.kind not in (0, 2):
        raise ValueError("The requested bank channel must be a sampler or generator.")
    _, rows = events(path)
    start = rows.index((64, struct.pack("<H", origin)))
    end = next(j for j in range(start + 1, len(rows)) if rows[j][0] in (64, 99))
    block = rows[start:end]
    if any(i in (65, 224, 233, 236, 238) for i, _ in block):
        raise ValueError("Unsupported generator layout")
    block[0] = (64, struct.pack("<H", index))

    def set_field(tag, payload, after):
        at = next((j for j, (i, _) in enumerate(block) if i == tag), None)
        if at is None:
            at = next(j for j, (i, _) in enumerate(block) if i == after) + 1
            block.insert(at, (tag, payload))
        else:
            block[at] = (tag, payload)

    if wav:
        sample = source(item.bank, (".wav",))
        set_field(196, (str(sample) + "\0").encode("utf-16-le"), 20)
    label = item.name or (sample.stem[:48] if wav else c.name)
    set_field(203, (label + "\0").encode("utf-16-le"), 212)
    # Channel filter group and target mixer are project-specific. Do not inherit them.
    block = [(i, bytes(4) if i == 145 else b) for i, b in block]
    route_channel(block, item.mixer or 0)
    return block, instrument_name(c)


def prepare(path, cue, m):
    head, rows = events(path)
    if cue.meter:
        set_signature(rows, cue.meter)
    added = []
    if cue.instruments:
        idx = max((c.index for c in m.channels), default=-1) + 1
        count = int.from_bytes(head[2:4], "little")
        if idx != count or count != len(m.channels) or count + len(cue.instruments) > 1000:
            raise ValueError("Use a contiguous template rack with room for new channels.")
        at = next(i for i, (tag, _) in enumerate(rows) if tag == 99)
        for item in cue.instruments:
            block, label = channel_block(item, idx)
            rows[at:at] = block
            at += len(block)
            added.append((idx, label))
            idx += 1
        head[2:4] = struct.pack("<H", idx)
    if cue.clips:
        for j, (tag, _) in enumerate(rows):
            if tag == 9:
                rows[j] = (9, b"\x01")  # Song mode
                break
    save(path, head, rows)
    check = read(path)
    for idx, expected in added:
        if not any(c.index == idx and instrument_name(c) == expected for c in check.channels):
            raise ValueError("Generator identity did not round trip")
    return [{"channel": i, "instrument": label} for i, label in added]


def place(path, cue, project):
    """Preserve other arrangements and opaque records. Write uncut pattern clips."""
    f = engine()
    head, rows = events(path)
    current = 0
    known = {n.pattern for n in project.notes}
    known.update(int.from_bytes(b, "little") for tag, b in rows if tag == 65)
    sites = []
    for i, (tag, b) in enumerate(rows):
        if tag == 99:
            current = int.from_bytes(b, "little")
        if tag == 233 and current == cue.arrangement:
            sites.append(i)
    if len(sites) != 1:
        raise ValueError("Template needs exactly one Playlist event for this arrangement.")
    site = sites[0]
    original = rows[site][1]
    major = int(project.fl_version.split(".")[0] or "0")
    stride = (
        f.detect.playlist_stride(original)
        if original
        else {20: 32, 21: 60, 24: 80, 25: 80, 26: 88}.get(major)
    )
    if stride not in (32, 60, 80, 88):
        raise ValueError("Unsupported Playlist layout. Supply an FL-authored pattern clip.")
    records = [original[i : i + stride] for i in range(0, len(original), stride)]
    seq = max((int.from_bytes(b[32:36], "little") for b in records), default=0)
    if cue.replace_playlist:
        records = []
    expected = []
    for clip in cue.clips:
        if clip.pattern not in known:
            raise ValueError(f"Unknown pattern {clip.pattern}. Supply notes first.")
        for n in range(clip.repeat):
            start = round((clip.start + n * clip.length) * project.ppq)
            length = round(clip.length * project.ppq)
            if length < 1 or start + length > 2147483647:
                raise ValueError("Clip is outside the supported tick range.")
            seq += 1
            b = bytearray(stride)
            struct.pack_into(
                "<IHHIHH", b, 0, start, 20480, 20480 + clip.pattern, length, 500 - clip.track, 0
            )
            struct.pack_into("<HHI", b, 16, 120, 64, 0x80806440)
            if stride == 88:
                struct.pack_into("<II", b, 24, 0, length)
            else:
                struct.pack_into("<ii", b, 24, -1, -1)
            if stride >= 60:
                struct.pack_into("<I", b, 32, seq)
                struct.pack_into("<f", b, 52, 1.0)
            if stride >= 80:
                struct.pack_into("<d", b, 64, 1.0)
            records.append(bytes(b))
            expected.append((start, length, clip.track, clip.pattern))
    records.sort(key=lambda b: int.from_bytes(b[:4], "little"))
    rows[site] = (233, b"".join(records))
    save(path, head, rows)
    from collections import Counter

    got = Counter(
        (x.position, x.length, x.track, x.pattern)
        for x in read(path).playlist
        if x.arrangement == cue.arrangement
    )
    if sum(got.values()) != len(records) or Counter(expected) - got:
        raise ValueError("Playlist readback mismatch")
    return len(expected)


def build(cue, folder):
    f = engine()
    path = source(cue.template)
    project = read(path)
    if not project.fl_version or int(project.fl_version.split(".")[0]) not in {20, 21, 24, 25, 26}:
        raise ValueError("Use an FL 20, 21, 2024, 2025 or 2026 template.")
    final = folder / (cue.title + ".flp")
    if final.exists():
        raise FileExistsError("Choose a unique cue title")
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp) / "build.flp"
        stage.write_bytes(path.read_bytes())
        added = prepare(stage, cue, project)
        if cue.bpm is not None:
            f.set_tempo(stage, cue.bpm)
        f.hide_info_on_open(stage)
        m = read(stage)
        channels = {c.index for c in m.channels if c.kind in (0, 2)}
        settings = {}
        for part in cue.parts:
            if part.channel not in channels:
                raise ValueError(f"Channel {part.channel} is not a playable instrument.")
            if not cue.replace_notes and m.notes_in(part.pattern, part.channel):
                raise ValueError("Occupied pattern/channel. Choose another or set replace_notes.")
            notes = []
            for key, beat, length, velocity in sorted(part.notes, key=lambda n: n[1]):
                key += part.transpose
                if not (
                    0 <= key <= 127
                    and 0 <= beat <= 100000
                    and 1 <= velocity <= 127
                    and 1 <= round(length * m.ppq) <= 2147483647
                ):
                    raise ValueError("Invalid pitch, beat, duration or velocity.")
                notes.append(f.NoteSpec(key, beat, length, velocity / 127))
            f.write_notes(stage, notes, pattern=part.pattern, channel=part.channel, mode="replace")
            if part.volume is not None or part.pan is not None:
                new = (part.volume, part.pan)
                if settings.setdefault(part.channel, new) != new:
                    raise ValueError(
                        "Channel levels are global. Use an automation channel for changes."
                    )
        for ch, (vol, pan) in settings.items():
            f.set_channel_levels(stage, ch, volume=vol, pan=pan)
        for curve in cue.curves:
            last = -1
            for pos, val in curve.points:
                if not 0 <= val <= 1 or pos < 0 or pos <= last:
                    raise ValueError("Points need increasing beats and values in 0..1")
                last = pos
            f.write_automation(
                stage, curve.channel, [f.AutomationPointSpec(*p) for p in curve.points]
            )
        count = place(stage, cue, read(stage)) if cue.clips else 0
        result = read(stage)
        saved_meter = signature(events(stage)[1])
        if cue.meter and saved_meter["meter"] != cue.meter:
            raise ValueError("Meter readback mismatch")
        for part in cue.parts:
            if len(result.notes_in(part.pattern, part.channel)) != len(part.notes):
                raise ValueError("Note count changed during assembly.")
        stage.rename(final)
    return {
        "ok": True,
        "project": str(final),
        **saved_meter,
        "title": cue.title,
        "bpm": result.tempo,
        "added_instruments": added,
        "notes": len(result.notes),
        "placed_clips": count,
        "total_clips": len(result.playlist),
        "verified": "FLP file readback only",
    }
