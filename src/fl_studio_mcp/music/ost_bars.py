"""Bar addressing shared by score review and short renders. One beat unit is a quarter."""

from __future__ import annotations

import struct
from collections import defaultdict
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from . import ost_audio as audio
from . import ost_project as fp
from . import ost_sound as sound
from . import studio_edit as ed
from .ost_project import Spec


class Window(Spec):
    template: str | None = Field(
        None,
        description="Trusted saved FLP. Omit only when reading audio with explicit BPM and meter.",
    )
    revision: str | None = Field(None, pattern="^[0-9a-f]{64}$")
    wav: str | None = Field(
        None,
        description="Optional aligned render of the same arrangement, starting at wav_start_bar.",
    )
    wav_start_bar: int = Field(1, ge=1, le=100000)
    bpm: float | None = Field(None, ge=20, le=500)
    meter: str | None = Field(None, pattern=r"^(?:[1-9]|1[0-6])/(?:2|4|8|16)$")
    bar: int = Field(1, ge=1, le=100000, description="One-based first bar")
    bars: int = Field(4, ge=1, le=64)
    arrangement: int = Field(0, ge=0, le=999)

    @model_validator(mode="after")
    def source_check(self):
        if not self.template and not (self.wav and self.bpm and self.meter):
            raise ValueError("Provide a saved template or audio with BPM and meter.")
        if not self.template and self.revision:
            raise ValueError("Revision belongs to the saved FLP.")
        if self.wav and self.wav_start_bar > self.bar:
            raise ValueError("Audio begins after the requested bar.")
        return self


class Preview(Window):
    engine: Literal["native", "audio", "sketch"]
    preroll_bars: int = Field(
        0,
        ge=0,
        le=4,
        description="Native only. Include preceding bars to preserve ringing notes and effects.",
    )
    voices: dict[int, sound.Voice] = Field(default_factory=dict)
    timeout: int = Field(60, ge=10, le=600)

    @model_validator(mode="after")
    def compatible(self):
        if (self.engine == "audio") != bool(self.wav):
            raise ValueError("Provide wav only for the audio engine.")
        if self.engine == "native" and not self.revision:
            raise ValueError("Pass the saved FLP revision before launching FL.")
        if self.engine != "native" and self.preroll_bars:
            raise ValueError("Preroll is for the native renderer.")
        if self.engine != "sketch" and self.voices:
            raise ValueError("Voices are for sketch mode only.")
        if self.bars > 16:
            raise ValueError("Preview 1–16 bars at a time.")
        return self


class Timeline:
    def __init__(self, w):
        self.w = w
        self.rev = None
        self.rows = []
        self.notes = []
        self.warnings = []
        self.nonpattern = 0
        if w.template:
            p, self.rev, self.head, self.rows = ed._snapshot(fp.source(w.template))
            self.p = p
            if w.revision and self.rev != w.revision:
                raise ValueError("Stale project revision. Read the FLP again.")
            sig = fp.signature(self.rows)
            if sig["meter_markers"]:
                raise ValueError("Meter markers detected. Use a constant-meter audio excerpt.")
            if sig["meter_assumed"] and not w.meter:
                raise ValueError("Missing global meter. Supply the time signature.")
            if w.bpm and p.tempo and abs(w.bpm - p.tempo) > 0.001:
                raise ValueError("BPM disagrees with the saved FLP.")
            if w.meter and not sig["meter_assumed"] and w.meter != sig["meter"]:
                raise ValueError("Meter disagrees with the saved FLP.")
            self.meter = w.meter or sig["meter"]
            self.bpm = p.tempo or w.bpm
        else:
            self.meter, self.bpm = w.meter, w.bpm
        if not self.bpm or not 20 <= self.bpm <= 500:
            raise ValueError("Need a constant tempo from 20 to 500 BPM.")
        self.num, self.den = map(int, self.meter.split("/"))
        if self.den not in (2, 4, 8, 16) or not 1 <= self.num <= 16:
            raise ValueError("Unsupported time division.")
        self.width = self.num * 4 / self.den
        self.a = (w.bar - 1) * self.width
        self.length = w.bars * self.width
        self.b = self.a + self.length
        self.seconds = self.length * 60 / self.bpm
        if self.seconds > 180 or self.seconds < 0.05:
            raise ValueError("Choose a window between 50 ms and 180 seconds.")
        if w.template:
            self._arrange()

    def info(self):
        return dict(
            bar=self.w.bar,
            last_bar=self.w.bar + self.w.bars - 1,
            meter=self.meter,
            bpm=self.bpm,
            duration_seconds=round(self.seconds, 6),
            revision=self.rev,
            warnings=self.warnings,
        )

    def location(self, beat):
        units = round(beat * self.den / 4, 7)
        return dict(bar=self.w.bar + int(units // self.num), beat=round(1 + units % self.num, 4))

    def _arrange(self):
        p = self.p
        lookup = defaultdict(list)
        for n in p.notes:
            lookup[n.pattern].append(n)
        raw = []
        for tag, b in self.rows:
            if tag == 233 and b:
                stride = fp.engine().detect.playlist_stride(b)
                if stride not in (32, 60, 80, 88) or len(b) % stride:
                    raise ValueError("Unknown Playlist layout.")
                raw.extend(b[i : i + stride] for i in range(0, len(b), stride))
        self.clips = []
        visited = 0
        if not any(t == 99 and ed._num(v) == self.w.arrangement for t, v in self.rows):
            raise ValueError("Arrangement not found.")
        for clip, b in zip(p.playlist, raw, strict=True):
            if clip.arrangement != self.w.arrangement:
                continue
            pos, end = clip.position / p.ppq, (clip.position + clip.length) / p.ppq
            if pos >= self.b or end <= self.a:
                continue
            if clip.pattern is None:
                self.nonpattern += 1
                continue
            offset = ed._num(b[24:28])
            if offset == 0xFFFFFFFF:
                offset = 0
            if offset > 0x7FFFFFFF:
                raise ValueError("Unsupported pattern clip offset.")
            self.clips.append((clip.pattern, clip.track, pos, end, offset))
            for n in lookup[clip.pattern]:
                visited += 1
                if visited > 500000 or len(self.notes) >= 50000:
                    raise ValueError("Choose a smaller range for this dense arrangement.")
                t = pos + (n.position - offset) / p.ppq
                start = max(t, pos, self.a)
                span = n.length / p.ppq if 0 < n.length < 0x7FFFFFFF else 0.25
                stop = min(t + span, end, self.b)
                if stop > start:
                    self.notes.append((start - self.a, stop - self.a, n.key, n.velocity, n.channel))
        self.notes.sort()
        if self.nonpattern:
            self.warnings.append("Note map excludes audio and automation clips.")
        self.warnings.append(
            "Pattern notes only. Muting, internal loops, tempo automation and FX affect playback."
        )

    def frame(self, beat, rate):
        return round(beat * 60 * rate / self.bpm)

    def frames(self, rate):
        return self.frame(self.b, rate) - self.frame(self.a, rate)

    def samples(self, path=None, rate_limit=96000):
        from pedalboard.io import AudioFile

        file = fp.source(path or self.w.wav, (".wav", ".flac", ".aif", ".aiff", ".ogg", ".mp3"))
        with AudioFile(str(file)) as f:
            rate = int(f.samplerate)
            if f.num_channels not in (1, 2) or not 8000 <= rate <= rate_limit:
                raise ValueError("Use mono or stereo audio at 8–96 kHz.")
            skip = self.frame(self.a, rate) - self.frame(
                (self.w.wav_start_bar - 1) * self.width, rate
            )
            frames = self.frames(rate)
            if frames + skip > f.frames:
                raise ValueError(
                    "The recording does not cover all requested bars. Check wav_start_bar."
                )
            f.seek(skip)
            data = f.read(frames)
            if data.shape[1] != frames or not np.isfinite(data).all():
                raise ValueError("Incomplete audio window.")
            return data, rate


def _native_slice(t, folder):
    """Retain instrument and mixer state. Rewrite only the pattern clip window."""
    w = t.w
    if sum(tag == 233 for tag, _ in t.rows) != 1 or w.arrangement != 0:
        raise ValueError("For multiple arrangements use a rendered WAV.")
    if t.p.fl_version.split(".")[0] not in {"24", "25", "26"}:
        raise ValueError("Native preview requires a modern FLP.")
    start = max(0, t.a - w.preroll_bars * t.width)
    a, z = round(start * t.p.ppq), round(t.b * t.p.ppq)
    rows = t.rows.copy()
    for i, (tag, b) in enumerate(rows):
        if tag == 9:
            rows[i] = (9, bytes([1]))
        if tag != 233 or not b:
            continue
        stride = fp.engine().detect.playlist_stride(b)
        out = []
        for j in range(0, len(b), stride):
            record = bytearray(b[j : j + stride])
            pos, base, idx, duration = struct.unpack_from("<IHHI", record)
            if idx <= base:
                raise ValueError(
                    "Automation or audio clips present. Use audio mode with an existing render."
                )
            left = max(a, pos)
            right = min(z, pos + duration)
            if right <= left:
                continue
            offset = ed._num(record[24:28])
            offset = (0 if offset == 0xFFFFFFFF else offset) + left - pos
            if offset + right - left > 0x7FFFFFFF:
                raise ValueError("Unsupported clip offset.")
            struct.pack_into("<I", record, 0, left - a)
            struct.pack_into("<I", record, 8, right - left)
            struct.pack_into("<II", record, 24, offset, offset + right - left)
            out.append(record)
        if not out:
            raise ValueError("No pattern clips in this window.")
        rows[i] = (233, b"".join(out))
    path = folder / "Preview.flp"
    fp.save(path, t.head, rows)
    check = fp.read(path)
    if not check.playlist or any(c.position + c.length > z - a for c in check.playlist):
        raise ValueError("Preview Playlist readback failed.")
    return path, (t.a - start) * 60 / t.bpm


def preview(plan, folder):
    from pedalboard.io import AudioFile

    t = Timeline(plan)
    meta = dict(**t.info(), engine=plan.engine)
    if plan.engine == "audio":
        data, rate = t.samples()
    elif plan.engine == "native":
        path, lead = _native_slice(t, folder)
        native = audio.render(str(path), plan.timeout, lead + t.seconds - 0.001)
        if not native["ok"]:
            return {**meta, **native}
        with AudioFile(native["wav"]) as f:
            rate = int(f.samplerate)
            f.seek(round(lead * rate))
            data = f.read(t.frames(rate))
        meta.update(project=str(path), preroll_seconds=lead)
    else:
        if not t.notes:
            raise ValueError("No pattern notes in range.")
        parts = defaultdict(list)
        for a, b, key, v, ch in t.notes:
            parts[ch].append((key, a, b - a, max(1, min(127, v))))
        voices = {ch: plan.voices.get(ch, sound.Voice(sound="piano")) for ch in parts}
        cue = fp.Cue(
            title="Sketch",
            bpm=t.bpm,
            parts=[fp.Part(pattern=1, channel=c, notes=ns) for c, ns in parts.items()],
            clips=[fp.Placement(pattern=1, track=1, start=0, length=t.length)],
        )
        result = sound.bounce(sound.Score(cue=cue, voices=voices), folder)
        rate = sound.SR
        with AudioFile(result["wav"]) as f:
            data = f.read(t.frames(rate))
        meta["substitute_voices"] = {str(k): v.sound for k, v in voices.items()}
    if data.shape[1] != t.frames(rate):
        raise ValueError("Incomplete preview. Check the end of the arrangement.")
    if np.abs(data).max() > 1:
        raise ValueError("Audio exceeds full scale. Reduce gain before exporting 24-bit audio.")
    path = folder / "Bars.wav"
    with AudioFile(str(path), "w", rate, data.shape[0], bit_depth=24) as out:
        out.write(np.ascontiguousarray(data))
    metrics = audio.meters(path)
    return dict(
        **meta, ok=not metrics["silent"], wav=str(path), wav_start_bar=plan.bar, metrics=metrics
    )
