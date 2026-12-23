"""Deterministic performance edits, automation shapes and beat-based MIDI import."""

from __future__ import annotations

import math
import random
from collections import defaultdict, deque
from typing import Literal

from pydantic import Field, model_validator

from . import ost_project as fp
from .ost_project import Spec


class Feel(Spec):
    template: str
    revision: str = Field(pattern="^[0-9a-f]{64}$")
    pattern: int = Field(ge=1, le=999)
    channel: int = Field(ge=0, le=999)
    start: float = Field(0, ge=0, le=100000)
    end: float | None = Field(None, gt=0, le=100000)
    low: int = Field(0, ge=0, le=127)
    high: int = Field(127, ge=0, le=127)
    seed: int = Field(0, ge=0, le=2147483647)
    grid: float = Field(0.5, gt=0, le=8, description="Grid spacing in quarter-note beats")
    strength: float = Field(0, ge=0, le=1, description="Pull toward nearest grid point")
    swing: float = Field(
        0, ge=-0.49, le=0.49, description="Shift odd subdivisions by this fraction of grid"
    )
    strum_ms: float = Field(0, ge=0, le=150, description="Time between chord tones")
    order: Literal["up", "down", "alternate"] = "up"
    timing_ms: float = Field(0, ge=0, le=150, description="Seeded timing variation per onset")
    velocity_jitter: int = Field(0, ge=0, le=40)
    velocity_scale: float = Field(1, gt=0, le=2)
    gate: float = Field(1, ge=0.05, le=3, description="Duration multiplier")
    transpose: int = Field(0, ge=-48, le=48)

    @model_validator(mode="after")
    def bounds(self):
        if self.low > self.high or (self.end is not None and self.end <= self.start):
            raise ValueError("Invalid selection bounds.")
        return self


def perform(plan, preview_only):
    from . import studio_edit as ed

    p, rev, _, _ = ed._snapshot(fp.source(plan.template))
    if rev != plan.revision:
        raise ValueError("Stale project revision")
    if not p.tempo or not p.ppq:
        raise ValueError("Need a saved project tempo and PPQ.")
    tick_ms = p.ppq * p.tempo / 60000
    grid = plan.grid * p.ppq
    if grid < 1:
        raise ValueError("Grid is shorter than one tick.")
    start = round(plan.start * p.ppq)
    end = round(plan.end * p.ppq) if plan.end is not None else None
    onsets = defaultdict(list)
    others = set()
    for i, n in enumerate(p.notes):
        if n.pattern != plan.pattern or n.channel != plan.channel:
            continue
        if (
            n.position < start
            or (end is not None and n.position >= end)
            or not plan.low <= n.key <= plan.high
        ):
            others.add((n.key, n.position))
        else:
            if n.length <= 0 or n.length >= 0x7FFFFFFF:
                raise ValueError("Convert step hits to Piano Roll notes first.")
            onsets[n.position].append((i, n))
    if not onsets or sum(map(len, onsets.values())) > 4096:
        raise ValueError("Select 1–4096 notes in one pattern and channel.")
    rng = random.Random(plan.seed)
    changes = []
    hits = defaultdict(list)
    chord = 0
    for pos, notes in sorted(onsets.items()):
        line = math.floor(pos / grid + 0.5)
        delta = (line * grid - pos) * plan.strength + (line % 2) * grid * plan.swing
        base = pos + delta + rng.uniform(-plan.timing_ms, plan.timing_ms) * tick_ms
        descending = plan.order == "down" or (plan.order == "alternate" and chord % 2 == 1)
        if len(notes) > 1:
            chord += 1
        for j, (i, n) in enumerate(sorted(notes, key=lambda row: row[1].key, reverse=descending)):
            t = max(start, round(base + j * plan.strum_ms * tick_ms))
            if end is not None and t >= end:
                raise ValueError(
                    "Onset moved out of selection. Widen end or reduce timing offsets."
                )
            key = n.key + plan.transpose
            if not 0 <= key <= 127:
                raise ValueError("Transposition leaves the MIDI key range.")
            if (key, t) in others:
                raise ValueError("Edit creates a duplicate pitch at the same tick.")
            others.add((key, t))
            v = n.velocity
            if plan.velocity_jitter or plan.velocity_scale != 1:
                v = max(
                    1,
                    min(
                        127,
                        round(v * plan.velocity_scale)
                        + rng.randint(-plan.velocity_jitter, plan.velocity_jitter),
                    ),
                )
            duration = max(1, round(n.length * plan.gate))
            hits[key].append((t, t + duration))
            fields = {}
            for attr, new, old in [
                ("start", t / p.ppq, n.position / p.ppq),
                ("length", duration / p.ppq, n.length / p.ppq),
                ("velocity", v, n.velocity),
                ("pitch", key, n.key),
            ]:
                if new != old:
                    fields[attr] = new
            if fields:
                changes.append(ed.NoteChange(index=i, **fields))
    overlaps = 0
    for times in hits.values():
        times.sort()
        overlaps += sum(a[1] > b[0] for a, b in zip(times, times[1:], strict=False))
    result = dict(
        ok=True,
        seed=plan.seed,
        selected=sum(map(len, onsets.values())),
        changed=len(changes),
        overlapping_pairs=overlaps,
        preview=[x.model_dump(exclude_none=True, exclude_defaults=True) for x in changes[:24]],
        preview_only=preview_only,
    )
    if changes and not preview_only:
        result.update(
            ed.edit(
                ed.Edit(template=plan.template, revision=rev, notes=changes),
                fp.new_folder("performance"),
            )
        )
    return result


class Shape(Spec):
    kind: Literal["smooth", "ease_in", "ease_out", "hold", "sine", "triangle", "pump"]
    cycles: int = Field(1, ge=1, le=128)
    resolution: int = Field(16, ge=4, le=128)

    def expand(self, points):
        periodic = self.kind in ("sine", "triangle", "pump")
        if (periodic and len(points) != 2) or (not periodic and self.cycles != 1):
            raise ValueError("Oscillation needs exactly two endpoints. Only oscillators repeat.")
        count = self.cycles * self.resolution
        if (len(points) - 1) * (2 if self.kind == "hold" else count) >= 2048:
            raise ValueError("Reduce cycles or resolution to fit 2048 points.")
        result = [points[0]]
        for (x, a), (y, b) in zip(points, points[1:], strict=False):
            if self.kind == "hold":
                result.extend([(y - (y - x) * 0.001, a), (y, b)])
                continue
            for k in range(1, count + 1):
                t = k / count
                phase = (k % self.resolution) / self.resolution
                factor = {
                    "smooth": t * t * (3 - 2 * t),
                    "ease_in": t * t,
                    "ease_out": t * (2 - t),
                    "sine": (1 - math.cos(phase * math.tau)) / 2,
                    "triangle": 1 - abs(2 * phase - 1),
                    "pump": 1 - (1 - phase) ** 3,
                }[self.kind]
                result.append((x + (y - x) * t, min(1, max(0, a + (b - a) * factor))))
        if any(t[0] <= s[0] for s, t in zip(result, result[1:], strict=False)):
            raise ValueError("Automation intervals are too short.")
        return result


class Control(Spec):
    midi: int = Field(ge=0, le=15)
    source: Literal["pitch", "pan", "volume", "expression", "modulation"]
    target: Literal["channel_pitch", "channel_pan", "channel_volume", "generator_param"]
    track: int = Field(ge=1, le=500)
    plugin: str | None = None
    parameter: int | None = Field(None, ge=0, le=32767)
    minimum: float = Field(0, ge=0, le=1)
    maximum: float = Field(1, ge=0, le=1)

    def lane(self, events, rack, duration, ppq):
        from .studio_edit import Lane

        if not events:
            raise ValueError(f"No {self.source} events for MIDI channel {self.midi}.")
        final = round(duration * ppq)
        values = {
            0: {"pitch": 0.5, "pan": 0.5, "volume": 100 / 127, "expression": 1, "modulation": 0}[
                self.source
            ]
        }
        for beat, value in events:
            values[round(beat * ppq)] = value
        # Preserve sustained values between widely spaced controller messages.
        points = {}
        last = None
        for tick, v in sorted(values.items()):
            if last is not None and last == v:
                continue
            if last is not None and tick - 1 > next(reversed(points)):
                points[tick - 1] = last
            points[tick] = v
            last = v
            if len(points) > 2048:
                raise ValueError("Too many automation points. Thin the MIDI controller data first.")
        points[final] = last
        return Lane(
            target=self.target,
            index=rack,
            track=self.track,
            parameter=self.parameter,
            plugin=self.plugin,
            points=[
                (tick / ppq, self.minimum + (self.maximum - self.minimum) * v)
                for tick, v in points.items()
            ],
        )


def midi_data(path, sustain, flatten_bpm):
    """Return played notes, controller events and metadata. Flattening preserves seconds."""
    import mido

    if path.stat().st_size > 8388608:
        raise ValueError("MIDI file exceeds 8 MiB.")
    song = mido.MidiFile(path)
    meters = []
    if song.type == 2 or song.ticks_per_beat <= 0:
        raise ValueError("Use synchronous beat-based MIDI.")
    notes = defaultdict(list)
    active = defaultdict(deque)
    held = defaultdict(dict)
    pedal = defaultdict(bool)
    controls = defaultdict(list)
    tempo = 500000
    elapsed = 0.0
    ticks = changes = pedals = extended = 0

    def finish(channel, key, on, off):
        nonlocal extended
        pos, vel, released = on
        if off <= pos:
            raise ValueError("MIDI note has no duration.")
        notes[channel].append((key, pos, off - pos, vel))
        extended += int(off > released)

    def release(channel, beat):
        for key, on in held[channel].items():
            finish(channel, key, on, beat)
        held[channel].clear()

    beat = 0
    for msg in mido.merge_tracks(song.tracks):
        ticks += msg.time
        if msg.type == "time_signature":
            if ticks and not meters:
                meters.append("4/4")
            meter = f"{msg.numerator}/{msg.denominator}"
            if not meters or meters[-1] != meter:
                meters.append(meter)
        elapsed += mido.tick2second(msg.time, song.ticks_per_beat, tempo)
        beat = ticks / song.ticks_per_beat if flatten_bpm is None else elapsed * flatten_bpm / 60
        if msg.type == "set_tempo":
            if not msg.tempo:
                raise ValueError("Invalid zero MIDI tempo.")
            if ticks and msg.tempo != tempo:
                if flatten_bpm is None:
                    raise ValueError(
                        "Changing tempo. Use flatten_bpm to preserve seconds at fixed BPM."
                    )
                changes += 1
            tempo = msg.tempo
        if not hasattr(msg, "channel"):
            continue
        ch = msg.channel
        if msg.type == "control_change":
            if msg.control == 64:
                pedals += 1
                pedal[ch] = msg.value >= 64
                if not pedal[ch]:
                    release(ch, beat)
            elif msg.control in (1, 7, 10, 11):
                name = {1: "modulation", 7: "volume", 10: "pan", 11: "expression"}[msg.control]
                value = msg.value / 127
                if name == "pan":
                    value = msg.value / 128 if msg.value <= 64 else 0.5 + (msg.value - 64) / 126
                controls[ch, name].append((beat, value))
        elif msg.type == "pitchwheel":
            controls[ch, "pitch"].append(
                (beat, 0.5 + msg.pitch / (16384 if msg.pitch < 0 else 16382))
            )
        elif msg.type in ("note_on", "note_off"):
            key = msg.note
            queue = active[ch, key]
            if msg.type == "note_on" and msg.velocity:
                if key in held[ch]:
                    finish(ch, key, held[ch].pop(key), beat)
                queue.append((beat, msg.velocity))
            elif queue:
                start, vel = queue.popleft()
                on = (start, vel, beat)
                if sustain and pedal[ch] and not queue:
                    held[ch][key] = on
                else:
                    finish(ch, key, on, beat)
    if any(active.values()):
        raise ValueError("MIDI contains unterminated notes.")
    for ch in held:
        release(ch, beat)
    if not notes:
        raise ValueError("No MIDI notes to import.")
    summary = dict(
        meters=meters,
        pedal_events=pedals,
        extended_notes=extended,
        tempo_changes_flattened=changes,
        controllers=[
            dict(midi=ch, source=k, events=len(v)) for (ch, k), v in sorted(controls.items())
        ],
    )
    return notes, beat, flatten_bpm or mido.tempo2bpm(tempo), controls, summary
