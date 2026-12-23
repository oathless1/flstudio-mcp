"""Read and patch selected FLP records on copies. Never load a plugin in Python."""

from __future__ import annotations

import hashlib
import struct
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from . import ost_project as fp
from .ost_performance import Shape
from .ost_project import Spec

Section = Literal["channels", "patterns", "notes", "playlist", "automation", "effects", "mixer"]


def revision(data):
    return hashlib.sha256(data).hexdigest()


def _text(s):
    return (s + "\0").encode("utf-16-le")


def _num(data):
    return int.from_bytes(data, "little")


def _rack(rows):
    """Return channel -> [start, end). Reject ambiguous spans when writing."""
    result = {}
    start = None
    for j, (tag, _) in enumerate(rows):
        if tag in (64, 99, 236):
            if start is not None:
                result[_num(rows[start][1])] = (start, j)
            start = j if tag == 64 else None
    return result


def _links(rows):
    for tag, b in rows:
        if tag == 227 and len(b) >= 12:
            yield _num(b[2:4]), _num(b[8:12])


def _mixer_prefix(rows):
    for tag, b in rows:
        if tag == 225 and len(b) % 12 == 0:
            for _, addr, _ in struct.iter_unpack("<IIi", b):
                if addr in (0x20001FC0, 0x70001FC0):
                    return addr >> 16
    return None


def _mixer(rows):
    prefix = _mixer_prefix(rows)
    if prefix is None:
        return
    for tag, b in rows:
        if tag == 225 and len(b) % 12 == 0:
            for _, addr, val in struct.iter_unpack("<IIi", b):
                if addr >> 16 >= prefix:
                    yield addr, val


def _fx_name(effect):
    p = effect.plugin
    return p.vst.name if p.vst else p.internal_name


def _snapshot(path):
    if path.stat().st_size > 256 * 1024 * 1024:
        raise ValueError("Project exceeds 256 MiB.")
    rev = revision(path.read_bytes())
    p = fp.read(path)
    head, rows = fp.events(path)
    if rev != revision(path.read_bytes()):
        raise ValueError("Project changed during read. Retry after saving.")
    return p, rev, head, rows


def page(
    template, section, offset=0, limit=64, channel=None, pattern=None, arrangement=None, insert=None
):
    """Stable absolute indices are assigned before applying any filters."""
    p, rev, _, rows = _snapshot(fp.source(template))
    if channel is not None and section not in ("channels", "notes", "automation", "playlist"):
        raise ValueError("This section has no channel filter.")
    if pattern is not None and section not in ("notes", "patterns", "playlist"):
        raise ValueError("This section has no pattern filter.")
    if arrangement is not None and section != "playlist":
        raise ValueError("Only playlist accepts arrangement.")
    if insert is not None and section not in ("mixer", "effects"):
        raise ValueError("Use insert on mixer or effects.")
    records = []
    total = 0

    def add(**item):
        nonlocal total
        if any(
            v is not None and item.get(k) != v
            for k, v in (
                ("channel", channel),
                ("pattern", pattern),
                ("arrangement", arrangement),
                ("insert", insert),
            )
        ):
            return
        if offset <= total < offset + limit:
            records.append(item)
        total += 1

    if section == "channels":
        rack = _rack(rows)
        for c in p.channels:
            lo, hi = rack.get(c.index, (0, 0))
            block = dict(rows[lo:hi])
            add(
                channel=c.index,
                name=c.name,
                instrument=fp.instrument_name(c),
                kind=c.kind,
                enabled=bool(_num(block[0])) if 0 in block else None,
                sample=c.sample_path or None,
                mixer=fp.mixer_target(block),
                volume=c.volume / 12800,
                pan=(c.pan - 6400) / 6400,
                pitch=c.pitch_semitones,
                automation_points=len(c.automation),
            )
    elif section == "patterns":
        counts = {}
        names = {}
        current = None
        for tag, b in rows:
            if tag == 65:
                current = _num(b)
                counts.setdefault(current, {})
            elif tag == 193 and current is not None:
                names[current] = b.decode("utf-16-le", errors="replace").rstrip("\0")
            elif tag in (64, 99, 236):
                current = None
        for n in p.notes:
            per = counts.setdefault(n.pattern, {})
            per[n.channel] = per.get(n.channel, 0) + 1
        for number, per in sorted(counts.items()):
            add(
                pattern=number,
                name=names.get(number),
                notes_by_channel=per,
                note_count=sum(per.values()),
            )
    elif section == "notes":
        packed = (
            record
            for tag, b in rows
            if tag == 224
            for record in fp.engine().NOTE_STRUCT.iter_unpack(b)
        )
        for i, (n, raw) in enumerate(zip(p.notes, packed, strict=True)):
            add(
                index=i,
                **vars(n),
                start_beat=n.position / p.ppq,
                length_beats=n.length / p.ppq,
                group=raw[5],
                pitchofs=raw[6] - 120,
                release_raw=raw[8],
                color=raw[9] & 15,
                mod_x=raw[12],
                mod_y=raw[13],
                flags=raw[1],
            )
    elif section == "playlist":
        for i, c in enumerate(p.playlist):
            add(index=i, **vars(c), start_beat=c.position / p.ppq, length_beats=c.length / p.ppq)
    elif section == "automation":
        links = list(_links(rows))
        for c in p.channels:
            for j, pt in enumerate(c.automation):
                add(
                    channel=c.index,
                    name=c.name,
                    point=j,
                    beat=pt.position,
                    value=pt.value,
                    tension=pt.tension,
                    targets=[hex(a) for ch, a in links if ch == c.index],
                )
    elif section == "effects":
        for e in p.mixer:
            add(insert=e.insert, slot=e.slot, plugin=_fx_name(e))
    elif section == "mixer":
        levels = dict(_mixer(rows))
        prefix = _mixer_prefix(rows) or 0
        for i in sorted({i for i, _ in p.mixer_slots}):
            base = (prefix + i * 64) << 16
            add(
                insert=i,
                volume_raw=levels.get(base + 0x1FC0),
                pan_raw=levels.get(base + 0x1FC1),
                slots=[
                    {
                        "slot": s,
                        "enabled": levels.get(base + (s << 16) + 0x1F00),
                        "wet_raw": levels.get(base + (s << 16) + 0x1F01),
                    }
                    for s in range(10)
                    if any(e.insert == i and e.slot == s for e in p.mixer)
                ],
                free_slots=p.empty_slots(i),
                effects={str(e.slot): _fx_name(e) for e in p.mixer if e.insert == i},
            )
    else:
        raise ValueError("Unknown section")
    return dict(
        section=section,
        **fp.signature(rows),
        revision=rev,
        ppq=p.ppq,
        bpm=p.tempo,
        offset=offset,
        total=total,
        next_offset=offset + limit if offset + limit < total else None,
        items=records,
        source="saved FLP, excludes unsaved live changes",
    )


class NoteChange(Spec):
    """Index from fl_ost_read notes, in the original unfiltered project."""

    index: int = Field(ge=0)
    delete: bool = False
    pitch: int | None = Field(None, ge=0, le=127)
    velocity: int | None = Field(None, ge=1, le=127)
    pan: int | None = Field(None, ge=0, le=128)
    color: int | None = Field(None, ge=0, le=15)
    pitchofs: int | None = Field(None, ge=-120, le=120)
    release_raw: int | None = Field(None, ge=0, le=127)
    mod_x: int | None = Field(None, ge=0, le=255)
    mod_y: int | None = Field(None, ge=0, le=255)
    start: float | None = Field(None, ge=0, le=100000)
    length: float | None = Field(None, gt=0, le=100000)


class ClipChange(Spec):
    """Original clip index. Move, duplicate or delete. Start in beats, track from 1."""

    index: int = Field(ge=0)
    action: Literal["move", "duplicate", "delete"] = "move"
    track: int | None = Field(None, ge=1, le=500)
    start: float | None = Field(None, ge=0, le=100000)
    length: float | None = Field(None, gt=0, le=100000, description="Pattern clips only, in beats")


class ChannelChange(Spec):
    channel: int = Field(ge=0, le=999)
    # The source channel belongs to the donor, never the destination.
    replace_with: fp.Instrument | None = None
    name: str | None = Field(None, min_length=1, max_length=48, pattern=r"^[^\x00-\x1f]+$")
    mixer: int | None = Field(None, ge=0, le=125)
    volume: float | None = Field(None, ge=0, le=1)
    pan: float | None = Field(None, ge=-1, le=1)


class EffectChange(Spec):
    """Copy a saved effect. Replacing or removing requires the current label."""

    insert: int = Field(ge=0, le=125)
    slot: int = Field(ge=0, le=9)
    bank: str | None = None
    bank_insert: int = Field(0, ge=0, le=125)
    bank_slot: int = Field(0, ge=0, le=9)
    expected: str | None = Field(None, min_length=1)
    remove: bool = False


class Lane(Spec):
    """New automation channel and matching Playlist clip. Points are [beat, normalized value]."""

    target: Literal[
        "channel_volume",
        "channel_pan",
        "channel_pitch",
        "mixer_volume",
        "mixer_pan",
        "effect_mix",
        "effect_param",
        "generator_param",
    ]
    parameter: int | None = Field(None, ge=0, le=32767, description="Verified FL parameter index")
    plugin: str | None = Field(
        None, min_length=1, description="Exact plugin label for parameter links"
    )
    index: int = Field(ge=0, le=999, description="Channel or mixer insert, according to target")
    slot: int | None = Field(None, ge=0, le=9)
    track: int = Field(ge=1, le=500)
    start: float = Field(0, ge=0, le=100000)
    arrangement: int = Field(0, ge=0, le=999)
    points: list[tuple[float, float]] = Field(min_length=2, max_length=2048)
    shape: Shape | None = Field(
        None,
        description="Sine, triangle and pump use two points for duration and value range.",
    )
    seed: str = Field(
        "sfx", description="FL 2025 SFX transitions template or its trusted absolute copy"
    )

    @model_validator(mode="after")
    def validate_lane(self):
        if (self.slot is not None) != self.target.startswith("effect_"):
            raise ValueError("Provide a slot for effect targets only.")
        param = self.target.endswith("_param")
        if (self.parameter is not None) != param or (self.plugin is not None) != param:
            raise ValueError("Parameter targets require both parameter and plugin.")
        if self.points[0][0] != 0 or any(
            not (0 <= x <= 100000 and 0 <= v <= 1) for x, v in self.points
        ):
            raise ValueError("Start at beat 0. Values are in 0..1.")
        if any(a[0] >= b[0] for a, b in zip(self.points, self.points[1:], strict=False)):
            raise ValueError("Automation times must increase.")
        if self.shape:
            self.shape.expand(self.points)
        return self


class MixerChange(Spec):
    """FL mixer fader scale. 1 is unity. Pan is -1 to +1. Wet uses 0..1."""

    insert: int = Field(ge=0, le=125)
    volume: float | None = Field(None, ge=0, le=1)
    pan: float | None = Field(None, ge=-1, le=1)
    slot: int | None = Field(None, ge=0, le=9)
    wet: float | None = Field(None, ge=0, le=1)
    enabled: bool | None = None

    @model_validator(mode="after")
    def check(self):
        if (self.slot is not None) != (self.wet is not None or self.enabled is not None):
            raise ValueError("Specify a slot only with wet or enabled.")
        if self.volume is None and self.pan is None and self.slot is None:
            raise ValueError("Supply a mixer adjustment.")
        return self


def _mix(rows, changes, effects):
    if not changes:
        return {}
    prefix = _mixer_prefix(rows)
    if prefix is None:
        raise ValueError("Unrecognized mixer layout")
    edits = {}
    for change in changes:
        if change.slot is not None and (change.insert, change.slot) not in effects:
            raise ValueError("No effect in mixer slot")
        base = (prefix + change.insert * 64) << 16
        slot = base + ((change.slot or 0) << 16)
        for address, value, scale in [
            (base + 0x1FC0, change.volume, 12800),
            (base + 0x1FC1, change.pan, 6400),
            (slot + 0x1F01, change.wet, 12800),
            (slot + 0x1F00, change.enabled, 1),
        ]:
            if value is None:
                continue
            if address in edits:
                raise ValueError("Duplicate mixer change")
            edits[address] = round(value * scale)
    found = set()
    for j, (tag, b) in enumerate(rows):
        if tag != 225:
            continue
        data = bytearray(b)
        for k, (_, addr, _) in enumerate(struct.iter_unpack("<IIi", b)):
            if addr in edits:
                if addr in found:
                    raise ValueError("Ambiguous mixer address")
                struct.pack_into("<i", data, k * 12 + 8, edits[addr])
                found.add(addr)
        rows[j] = (tag, bytes(data))
    if found != set(edits):
        raise ValueError("Mixer target missing from template")
    return edits


class Stem(Spec):
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _-]{0,47}$")
    channels: list[int] = Field(min_length=1, max_length=256)


def stem_projects(template, revision_id, groups, folder):
    """Isolate only playable channels. Keep mode, muted parts, automation and FX intact."""
    original, rev, head, rows = _snapshot(fp.source(template))
    if rev != revision_id:
        raise ValueError("Stale project revision")
    if not original.playlist or dict(rows).get(9) != b"\x01":
        raise ValueError("Channel stems require a saved song-mode Playlist")
    if len({g.name.casefold() for g in groups}) != len(groups):
        raise ValueError("Choose unique stem names")
    if any(c.kind not in (0, 2, 4, 5) for c in original.channels):
        raise ValueError("Layer or unsupported channel type. Render the full mix.")
    rack = _rack(rows)
    enabled = {}
    for ch in original.channels:
        if ch.is_automation:
            continue
        lo, hi = rack[ch.index]
        at = [j for j in range(lo, hi) if rows[j][0] == 0]
        if len(at) != 1 or rows[at[0]][1] not in (b"\0", b"\1"):
            raise ValueError("Unknown channel enable flag")
        if rows[at[0]][1] == b"\1":
            enabled[ch.index] = at[0]
    for g in groups:
        if not set(g.channels) <= enabled.keys():
            raise ValueError("Use active playable channels only. Check the channels page.")
    out = []
    for n, g in enumerate(groups):
        stage = folder / f"{n + 1:02}-{g.name}.flp"
        stem = rows.copy()
        for idx, j in enabled.items():
            if idx not in g.channels:
                stem[j] = (0, b"\0")
        fp.save(stage, head, stem)
        if fp.events(stage)[1] != stem:
            raise ValueError("Stem isolation readback mismatch")
        out.append(stage)
    return out


class Edit(Spec):
    template: str
    revision: str = Field(
        pattern="^[0-9a-f]{64}$", description="From fl_ost_read. Required to reject stale edits."
    )
    bpm: float | None = Field(None, ge=20, le=500)
    meter: str | None = Field(None, pattern=r"^(?:[1-9]|1[0-6])/(?:2|4|8|16)$")
    channels: list[ChannelChange] = Field(default_factory=list, max_length=64)
    effects: list[EffectChange] = Field(default_factory=list, max_length=64)
    mixer: list[MixerChange] = Field(default_factory=list, max_length=128)
    notes: list[NoteChange] = Field(default_factory=list, max_length=4096)
    clips: list[ClipChange] = Field(default_factory=list, max_length=2048)
    automation: list[Lane] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def valid(self):
        if (
            self.bpm is None
            and not self.meter
            and not any(
                (self.channels, self.notes, self.clips, self.effects, self.automation, self.mixer)
            )
        ):
            raise ValueError("Supply at least one edit.")
        for items, keys in [
            (self.notes, ("index",)),
            (self.clips, ("index",)),
            (self.channels, ("channel",)),
            (self.effects, ("insert", "slot")),
        ]:
            if len(items) != len({tuple(getattr(x, k) for k in keys) for x in items}):
                raise ValueError("Combine changes to a given record in one edit.")
        return self


def _ticks(beats, ppq):
    n = round(beats * ppq)
    if n > 2147483647 or n < 0:
        raise ValueError("Position outside FL tick range")
    return n


def _records(rows, p, changes, notes):
    if not changes:
        return
    pool = p.notes if notes else p.playlist
    edits = {c.index: c for c in changes}
    if max(edits) >= len(pool):
        raise ValueError("Unknown record index")
    cursor = 0
    for j, (tag, b) in enumerate(rows):
        if tag != (224 if notes else 233) or not b:
            continue
        stride = 24 if notes else fp.engine().detect.playlist_stride(b)
        if not stride or len(b) % stride:
            raise ValueError("Unknown record layout")
        chunks = [b[i : i + stride] for i in range(0, len(b), stride)]
        seq = max((_num(x[32:36]) for x in chunks), default=0)
        output = []
        for raw in chunks:
            c = edits.get(cursor)
            cursor += 1
            if c is None:
                output.append(raw)
                continue
            if notes and c.delete:
                if c.model_dump(exclude={"index", "delete"}, exclude_none=True):
                    raise ValueError("Cannot modify a deleted note")
                continue
            if not notes and c.action == "delete":
                if c.start is not None or c.track is not None or c.length is not None:
                    raise ValueError("Cannot move a deleted clip")
                continue
            x = bytearray(raw)
            if c.start is not None:
                struct.pack_into("<I", x, 0, _ticks(c.start, p.ppq))
            if notes:
                if c.length is not None:
                    length = _ticks(c.length, p.ppq)
                    if not length:
                        raise ValueError("Duration below one tick")
                    struct.pack_into("<I", x, 8, length)
                if c.pitch is not None:
                    struct.pack_into("<H", x, 12, c.pitch)
                if c.pan is not None:
                    x[20] = c.pan
                if c.velocity is not None:
                    x[21] = c.velocity
                if c.pitchofs is not None:
                    x[16] = 120 + c.pitchofs
                if c.release_raw is not None:
                    x[18] = c.release_raw
                if c.color is not None:
                    x[19] = (x[19] & 0xF0) | c.color
                if c.mod_x is not None:
                    x[22] = c.mod_x
                if c.mod_y is not None:
                    x[23] = c.mod_y
            else:
                if c.length is not None:
                    length = _ticks(c.length, p.ppq)
                    if not length or _num(raw[6:8]) <= 20480:
                        raise ValueError("Resize requires a pattern clip and at least one tick")
                    offset = _num(raw[24:28])
                    if raw[24:32] == bytes([255]) * 8:
                        offset = 0
                    if offset + length > 2147483647:
                        raise ValueError("Unsupported clip offset")
                    struct.pack_into("<I", x, 8, length)
                    struct.pack_into("<II", x, 24, offset, offset + length)
                if c.track is not None:
                    struct.pack_into("<H", x, 12, 500 - c.track)
                if c.action == "duplicate":
                    if x[:4] == raw[:4] and x[12:14] == raw[12:14]:
                        raise ValueError("Duplicate at a different beat or track")
                    output.append(raw)
                    if stride >= 60:
                        seq += 1
                        struct.pack_into("<I", x, 32, seq)
            if _num(x[:4]) + _num(x[8:12]) > 2147483647 and (
                not notes or _num(x[8:12]) != 0xFFFFFFFF
            ):
                raise ValueError("End outside FL tick range")
            output.append(bytes(x))
        if output != chunks:
            rows[j] = (tag, b"".join(sorted(output, key=lambda b: _num(b[:4]))))
    if cursor != len(pool):
        raise ValueError("Cannot safely map record indices")


def _set_field(block, tag, b, after):
    found = [i for i, (t, _) in enumerate(block) if t == tag]
    if len(found) > 1:
        raise ValueError("Ambiguous channel field")
    if found:
        block[found[0]] = (tag, b)
    else:
        index = next((j for j, (t, _) in enumerate(block) if t == after), None)
        if index is None:
            raise ValueError("Unsupported rack layout")
        block.insert(index + 1, (tag, b))


def _channels(rows, p, changes):
    expected = {}
    for c in changes:
        original = next((ch for ch in p.channels if ch.index == c.channel), None)
        region = _rack(rows).get(c.channel)
        if not region or not original or original.kind not in (0, 2):
            raise ValueError("Choose a playable generator or sampler channel")
        start, end = region
        block = rows[start:end]
        if any(i in (65, 224, 227, 233, 236, 238) for i, _ in block):
            raise ValueError("Unsafe channel boundaries")
        if c.replace_with:
            if any(addr >> 16 == c.channel and addr & 0x8000 for _, addr in _links(rows)):
                raise ValueError(
                    "Replacing this generator would invalidate a plugin automation link"
                )
            donor = c.replace_with
            if donor.mixer is not None and c.mixer is not None and c.mixer != donor.mixer:
                raise ValueError("Conflicting mixer destinations")
            if donor.mixer is None:
                donor = donor.model_copy(update={"mixer": fp.mixer_target(dict(block))})
            block, label = fp.channel_block(donor, c.channel)
            expected[c.channel] = label
        if c.name is not None:
            _set_field(block, 203, _text(c.name), 212)
        if c.mixer is not None:
            fp.route_channel(block, c.mixer)
        rows[start:end] = block
    return expected


def _slot(rows, insert, slot):
    track = -1
    start = None
    for j, (tag, b) in enumerate(rows):
        if tag == 236:
            track += 1
            start = None
        if track != insert:
            continue
        if tag == 201:
            start = j
        if tag == 98:
            if b[0] == slot:
                return (j if start is None else start), j
            start = None
    raise ValueError(f"Missing insert {insert} slot {slot}")


def _effects(rows, p, changes):
    expected = {(e.insert, e.slot): _fx_name(e) for e in p.mixer}
    for c in changes:
        target = c.insert, c.slot
        if expected.get(target) != c.expected:
            raise ValueError(
                "Slot changed or occupied. Supply expected with its current plugin label."
            )
        start, end = _slot(rows, *target)
        if (start != end) != (target in expected):
            raise ValueError("Unsupported slot layout")
        if target in expected and any(
            (addr >> 16) in {prefix + 64 * c.insert + c.slot for prefix in (0x2000, 0x7000)}
            and (addr & 0x8000 or (c.remove and addr & 0xFFFF in (0x1F00, 0x1F01)))
            for _, addr in _links(rows)
        ):
            raise ValueError("Changing this slot would orphan an automation link")
        if c.remove:
            if not c.expected or c.bank is not None:
                raise ValueError("Removal needs expected and no bank")
            del rows[start:end]
            del expected[target]
            continue
        if not c.bank:
            raise ValueError("Supply a donor FLP or factory bank")
        donor, _, _, bank = _snapshot(fp.source(c.bank))
        fx = next(
            (e for e in donor.mixer if (e.insert, e.slot) == (c.bank_insert, c.bank_slot)), None
        )
        if not fx:
            raise ValueError("Donor slot is empty")
        a, b = _slot(bank, c.bank_insert, c.bank_slot)
        block = bank[a:b]
        if (
            len(block) < 2
            or block[1][0] != 212
            or len(block[1][1]) < 8
            or any(t not in (201, 212, 203, 155, 128, 41, 213) for t, _ in block)
        ):
            raise ValueError("Unsupported effect wrapper")
        block[1] = (212, struct.pack("<II", *target) + block[1][1][8:])
        rows[start:end] = block
        expected[target] = _fx_name(fx)
    return expected


def _address(lane, p, effects, generators):
    if lane.target == "generator_param":
        if generators.get(lane.index) != lane.plugin:
            raise ValueError("Generator label does not match the target channel")
        return (lane.index << 16) + 0x8000 + lane.parameter
    if lane.target.startswith("channel_"):
        if not any(c.index == lane.index and c.kind in (0, 2) for c in p.channels):
            raise ValueError("Unknown automation instrument")
        return (lane.index << 16) + {"channel_volume": 0, "channel_pan": 1, "channel_pitch": 4}[
            lane.target
        ]
    if not 0 <= lane.index <= 125 or not any(i == lane.index for i, _ in p.mixer_slots):
        raise ValueError("Choose an existing insert")
    base = (0x7000 + lane.index * 64) << 16
    if lane.target == "effect_param":
        if effects.get((lane.index, lane.slot)) != lane.plugin:
            raise ValueError("Effect label does not match the target slot")
        return base + (lane.slot << 16) + 0x8000 + lane.parameter
    if lane.target == "effect_mix":
        if (lane.index, lane.slot) not in effects:
            raise ValueError("Effect slot is empty")
        return base + (lane.slot << 16) + 0x1F01
    return base + 0x1FC0 + int(lane.target == "mixer_pan")


def _lane(head, rows, p, lane, effects, generators):
    """Copy only the template's volume envelope. Build its link and clip for this project."""
    if p.fl_version.split(".")[0] not in ("24", "25"):
        raise ValueError("New automation requires an FL 2024/2025 format project")
    target = _address(lane, p, effects, generators)
    if any(addr == target for _, addr in _links(rows)):
        raise ValueError("Already linked. Edit the existing automation curve instead.")
    seed, _, _, bank = _snapshot(fp.source(lane.seed))
    if (5, 0) not in set(_links(bank)) or not any(
        c.index == 5 and c.is_automation for c in seed.channels
    ):
        raise ValueError("Expected a compatible SFX transitions template with Volume on channel 5")
    a, b = _rack(bank)[5]
    block = bank[a:b]
    if any(t in (65, 224, 227, 233, 236, 238, 213) for t, _ in block):
        raise ValueError("Unsupported envelope seed")
    idx = _num(head[2:4])
    if idx >= 1000 or set(_rack(rows)) != set(range(idx)):
        raise ValueError("Need a contiguous channel rack")
    block[0] = (64, struct.pack("<H", idx))
    label = lane.target.replace("_", " ").title() + " " + str(lane.index)
    if lane.slot is not None:
        label += f" slot {lane.slot}"
    if lane.parameter is not None:
        label += f" #{lane.parameter}"
    _set_field(block, 203, _text(label), 212)
    _set_field(block, 145, bytes(4), 144)
    # Preserve the FL-authored point header and trailer.
    data = dict(block)[234]
    cut = 21 + 24 * _num(data[17:21])
    if cut > len(data):
        raise ValueError("Truncated envelope")
    points = bytearray(data[:17] + struct.pack("<I", len(lane.points)))
    prev = 0
    for k, (beat, value) in enumerate(lane.points):
        tail = 0 if not k else 0x02000000
        points.extend(struct.pack("<ddfI", beat - prev, value, 0.0, tail))
        prev = beat
    _set_field(block, 234, bytes(points) + data[cut:], 145)
    end = next(i for i, (t, _) in enumerate(rows) if t == 99)
    rows[end:end] = block
    head[2:4] = struct.pack("<H", idx + 1)
    link = next(
        b for t, b in bank if t == 227 and len(b) == 20 and _num(b[2:4]) == 5 and _num(b[8:12]) == 0
    )
    at = next(i for i, (t, _) in enumerate(rows) if t == 64)
    rows.insert(
        at,
        (
            227,
            link[:2] + struct.pack("<H", idx) + link[4:8] + struct.pack("<I", target) + link[12:],
        ),
    )
    start = _ticks(lane.start, p.ppq)
    length = _ticks(lane.points[-1][0], p.ppq)
    if not length or start + length > 2147483647:
        raise ValueError("Invalid automation duration")
    arrangement = 0
    for i, (t, blob) in enumerate(rows):
        if t == 99:
            arrangement = _num(blob)
        if t == 9:
            rows[i] = (9, b"\x01")
        if t == 233 and arrangement == lane.arrangement:
            if blob and fp.engine().detect.playlist_stride(blob) != 80:
                raise ValueError("Need 80-byte FL 2024/2025 clip records")
            records = [blob[k : k + 80] for k in range(0, len(blob), 80)]
            seq = max((_num(r[32:36]) for r in records), default=0) + 1
            record = bytearray(80)
            struct.pack_into(
                "<IHHIHHHHIffI",
                record,
                0,
                start,
                20480,
                idx,
                length,
                500 - lane.track,
                0,
                120,
                64,
                0x80806440,
                -1.0,
                -1.0,
                seq,
            )
            struct.pack_into("<f", record, 52, 1.0)
            struct.pack_into("<d", record, 64, 1.0)
            records.append(bytes(record))
            rows[i] = (233, b"".join(sorted(records, key=lambda r: _num(r[:4]))))
            return idx, target
    raise ValueError("Arrangement not found")


def edit(plan, folder):
    """One transaction. No partial project is published if any operation fails."""
    path = fp.source(plan.template)
    p, rev, head, rows = _snapshot(path)
    if rev != plan.revision:
        raise ValueError("Stale project revision. Read the saved FLP again.")
    if p.fl_version.split(".")[0] not in {"20", "21", "24", "25", "26"}:
        raise ValueError("Unsupported FLP version")
    if plan.meter:
        fp.set_signature(rows, plan.meter)
    _records(rows, p, plan.notes, True)
    _records(rows, p, plan.clips, False)
    generators = _channels(rows, p, plan.channels)
    effects = _effects(rows, p, plan.effects)
    levels = _mix(rows, plan.mixer, effects)
    labels = {c.index: fp.instrument_name(c) for c in p.channels if c.plugin}
    labels.update(generators)
    labels = {k: v for k, v in labels.items() if v != "Sampler"}
    expanded = [
        lane.model_copy(update={"points": lane.shape.expand(lane.points), "shape": None})
        if lane.shape
        else lane
        for lane in plan.automation
    ]
    lanes = [_lane(head, rows, p, lane, effects, labels) for lane in expanded]
    final = folder / "Edited.flp"
    if final.exists():
        raise FileExistsError("Choose a fresh output directory")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / "edit.flp"
        fp.save(stage, head, rows)
        if plan.bpm is not None:
            fp.engine().set_tempo(stage, plan.bpm)
        for ch in plan.channels:
            if ch.volume is not None or ch.pan is not None:
                fp.engine().set_channel_levels(stage, ch.channel, volume=ch.volume, pan=ch.pan)
        result, new_rev, _, saved = _snapshot(stage)
        if plan.meter and fp.signature(saved)["meter"] != plan.meter:
            raise ValueError("Meter readback mismatch")
        by_id = {c.index: c for c in result.channels}
        if levels and not levels.items() <= dict(_mixer(saved)).items():
            raise ValueError("Mixer readback mismatch")
        if any(fp.instrument_name(by_id[idx]) != name for idx, name in generators.items()):
            raise ValueError("Instrument readback mismatch")
        rack = _rack(saved)
        for ch in plan.channels:
            value = by_id[ch.channel]
            lo, hi = rack[ch.channel]
            if (
                (ch.name and value.name != ch.name)
                or (ch.mixer is not None and fp.mixer_target(dict(saved[lo:hi])) != ch.mixer)
                or (ch.volume is not None and abs(value.volume / 12800 - ch.volume) > 1 / 12800)
                or (ch.pan is not None and abs((value.pan - 6400) / 6400 - ch.pan) > 1 / 6400)
            ):
                raise ValueError("Channel readback mismatch")
        if {(e.insert, e.slot): _fx_name(e) for e in result.mixer} != effects:
            raise ValueError("Effects readback mismatch")
        for (idx, target), lane in zip(lanes, expanded, strict=True):
            pts = by_id[idx].automation
            if (
                (idx, target) not in set(_links(saved))
                or len(pts) != len(lane.points)
                or any(
                    abs(pt.position - x) > 1e-7 or abs(pt.value - y) > 1e-7
                    for pt, (x, y) in zip(pts, lane.points, strict=True)
                )
                or not any(
                    c.channel == idx
                    and c.track == lane.track
                    and c.arrangement == lane.arrangement
                    and c.position == _ticks(lane.start, p.ppq)
                    and c.length == _ticks(lane.points[-1][0], p.ppq)
                    for c in result.playlist
                )
            ):
                raise ValueError("Automation readback mismatch")
        if (
            len(p.notes) - sum(c.delete for c in plan.notes) != len(result.notes)
            or len(p.playlist)
            + len(lanes)
            + sum({"delete": -1, "duplicate": 1, "move": 0}[c.action] for c in plan.clips)
            != len(result.playlist)
            or [(t, b) for t, b in rows if t in (224, 233)]
            != [(t, b) for t, b in saved if t in (224, 233)]
        ):
            raise ValueError("Score readback mismatch")
        stage.rename(final)
    return dict(
        ok=True,
        project=str(final),
        revision=new_rev,
        **fp.signature(saved),
        bpm=result.tempo,
        notes=len(result.notes),
        clips=len(result.playlist),
        effects=len(effects),
        automation_channels=[i for i, _ in lanes],
        verified="saved project readback",
    )
