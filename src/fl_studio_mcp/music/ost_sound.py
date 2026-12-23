"""Standalone 48 kHz renderer for cues. Independent of FL and desktop audio."""

from __future__ import annotations

import json
import math
import os
import tempfile
from pathlib import Path

import numpy as np
from pydantic import Field

from .ost_audio import meters
from .ost_project import Cue, Spec, source

SR = 48000
VOICES = ("piano", "glass", "pluck", "bass", "strings", "pad", "lead", "drums", "organ")


class Voice(Spec):
    sound: str = Field(description="Built-in voice, absolute WAV path, or vst:alias")
    root: int = Field(60, ge=0, le=127)
    gain_db: float = Field(0, ge=-60, le=12)
    pan: float = Field(0, ge=-1, le=1)
    reverb: float = Field(0, ge=0, le=0.6)
    effects: list[str] = Field(default_factory=list, max_length=6)


class Score(Spec):
    cue: Cue
    voices: dict[int, Voice]
    loop: bool = False
    stems: bool = False
    length_beats: float | None = Field(None, gt=0, le=4096)


def plugins():
    """Alias mapping is controlled by the server operator, never by tool arguments."""
    return json.loads(os.environ.get("FLSTUDIO_MCP_VST3_JSON", "{}"))


def plugin(alias, instrument):
    from pedalboard import load_plugin

    path = plugins().get(alias)
    if not path or not Path(path).is_absolute() or Path(path).suffix.lower() != ".vst3":
        raise ValueError("Use a trusted VST3 alias configured in FLSTUDIO_MCP_VST3_JSON.")
    instance = load_plugin(path)
    if bool(instance.is_instrument) != instrument:
        raise ValueError(f"Wrong plugin type for {alias}")
    return instance


def synth(sound, key, duration, rng):
    f = 440 * 2 ** ((key - 69) / 12)
    tail = {"strings": 0.65, "pad": 1.3, "glass": 1.1, "piano": 0.5}.get(sound, 0.16)
    n = round(SR * (duration + tail))
    if sound == "drums":
        t = np.arange(int(SR * 0.85)) / SR
        noise = rng.standard_normal(t.size)
        if key in (35, 36):
            x = np.sin(2 * np.pi * (53 * t + 2.5 * (1 - np.exp(-62 * t)))) * np.exp(-10 * t)
            return x + 0.09 * noise * np.exp(-160 * t)
        if key in (38, 40, 39):
            return 0.46 * np.sin(2 * np.pi * 185 * t) * np.exp(-20 * t) + 0.31 * noise * np.exp(
                -22 * t
            )
        if key in (41, 43, 45, 47, 48, 50):
            return (
                0.72
                * np.sin(2 * np.pi * ((key - 30) * 9 * t + 1 - np.exp(-20 * t)))
                * np.exp(-10 * t)
            )
        return np.diff(noise, prepend=0) * np.exp((-62 if key in (42, 44) else -6) * t) * 0.085
    t = np.arange(n) / SR
    phase = 2 * np.pi * f * t
    attack = {"strings": 0.065, "pad": 0.14, "lead": 0.012}.get(sound, 0.003)
    env = np.minimum(1, t / attack) * np.maximum(0, 1 - np.maximum(t - duration, 0) / tail) ** 2
    if sound in ("strings", "pad"):
        x = (
            sum(
                (np.sin(h * phase * 1.0019) + np.sin(h * phase * 0.9983) + np.sin(h * phase))
                / h ** (1.25 if sound == "strings" else 2)
                for h in range(1, 9)
                if h * f < 19000
            )
            / 4
        )
        return x * env * (0.72 + 0.09 * np.sin(t * 3.2))
    if sound == "glass":
        return env * np.sin(phase + 2.6 * np.sin(phase * 2.005) * np.exp(-6 * t)) * np.exp(-1.7 * t)
    if sound in ("pluck", "piano"):
        d = 4.8 if sound == "pluck" else 1.5
        return (
            env
            * sum(
                np.sin(h * phase * (1 + 0.000035 * h * h)) * np.exp(-d * t * h**0.55) / h**1.36
                for h in range(1, 9)
                if h * f < 19000
            )
            * 0.76
        )
    if sound == "bass":
        return env * np.tanh(
            1.5 * np.sin(phase)
            + 0.34 * np.sin(phase * 2)
            + 0.25 * np.sin(phase * 3) * np.exp(-8 * t)
        )
    if sound == "organ":
        return env * (0.6 * np.sin(phase) + 0.25 * np.sin(phase * 2) + 0.15 * np.sin(phase * 3))
    if sound == "lead":
        return env * np.tanh(np.sin(phase + 0.09 * np.sin(t * 32)) * 1.7 + 0.47 * np.sin(phase * 2))
    raise ValueError(f"Unknown voice {sound}, choose {VOICES} or a configured VST3")


def expand(score):
    cue = score.cue
    if not cue.bpm or not cue.clips or not cue.parts or cue.curves or cue.instruments:
        raise ValueError(
            "Direct audio needs BPM, parts, clips and voices. Use FL for donor channels and curves."
        )
    patterns = {}
    for part in cue.parts:
        patterns.setdefault(part.pattern, []).append(part)
    notes = {}
    count = work = extent = 0
    scale = 60 / cue.bpm
    for clip in cue.clips:
        if clip.pattern not in patterns:
            raise ValueError("Direct playback requires all referenced notes in the cue.")
        extent = max(extent, clip.start + clip.repeat * clip.length)
        for part in patterns[clip.pattern]:
            if part.channel not in score.voices:
                raise ValueError(f"Assign a voice to channel {part.channel}.")
            if part.volume is not None or part.pan is not None:
                raise ValueError("Use voice gain_db and pan for standalone audio.")
            for pitch, start, dur, vel in part.notes:
                pitch += part.transpose
                if not (
                    0 <= pitch <= 127 and 0 <= start < clip.length and dur > 0 and 1 <= vel <= 127
                ):
                    raise ValueError("Check pitch, velocity and note times against the clip.")
                length = min(dur, clip.length - start) * scale
                count += clip.repeat
                work += clip.repeat * (length + 0.5)
                if count > 80000 or work > 70000 or length > 90:
                    raise ValueError("Split dense or long cues into sections.")
                for i in range(clip.repeat):
                    when = (clip.start + i * clip.length + start) * scale
                    notes.setdefault(part.channel, []).append((pitch, when, length, vel))
    seconds = (score.length_beats or extent) * scale
    if seconds < 0.05 or seconds > 480 or (score.length_beats and score.length_beats < extent):
        raise ValueError("Cue must cover all clips and run 0.05 to 480 seconds.")
    return round(seconds * SR), notes


def voice_audio(voice, notes, n, loop, rng):
    from pedalboard import Reverb
    from pedalboard.io import AudioFile

    extra = SR * 3
    size = n + extra
    if voice.sound.startswith("vst:"):
        inst = plugin(voice.sound[4:], True)
        events = []
        for key, start, dur, v in notes:
            events.extend([(bytes([144, key, v]), start), (bytes([128, key, 0]), start + dur)])
        events.sort(key=lambda e: (e[1], e[0][0]))
        stereo = inst(events, duration=size / SR, sample_rate=SR, num_channels=2)
        stereo = np.ascontiguousarray(stereo[:, :size])
    else:
        wav = None
        if voice.sound.lower().endswith(".wav"):
            with AudioFile(str(source(voice.sound, (".wav",)))) as reader:
                if reader.frames > reader.samplerate * 60:
                    raise ValueError("One-shot samples must be under one minute.")
                wav = reader.read(reader.frames).mean(axis=0)
                rate = reader.samplerate
        mono = np.zeros(size, np.float32)
        for key, start, dur, v in notes:
            pos = round(start * SR)
            if wav is None:
                x = synth(voice.sound, key, dur, rng)
            else:
                step = rate / SR * 2 ** ((key - voice.root) / 12)
                points = np.arange(min(round((dur + 0.025) * SR), int(len(wav) / step))) * step
                x = np.interp(points, np.arange(wav.size), wav)
                x *= np.clip((len(x) - np.arange(len(x))) / (0.025 * SR), 0, 1)
            used = min(len(x), size - pos)
            mono[pos : pos + used] += x[:used] * (v / 127) ** 1.45
        stereo = np.stack([mono, mono])
    for effect in voice.effects:
        stereo = plugin(effect, False)(stereo, SR)
    if voice.reverb:
        stereo = Reverb(room_size=0.68, damping=0.5, wet_level=voice.reverb, dry_level=0.85)(
            stereo, SR
        )
    angle = (voice.pan + 1) * np.pi / 4
    stereo *= np.array([[math.cos(angle)], [math.sin(angle)]]) * 10 ** (voice.gain_db / 20)
    if loop:
        for at in range(n, size, n):
            count = min(size - at, n)
            stereo[:, :count] += stereo[:, at : at + count]
        stereo = stereo[:, :n]
    else:
        stereo[:, -960:] *= np.linspace(1, 0, 960)
    if not np.isfinite(stereo).all() or not np.any(stereo):
        raise ValueError(f"Invalid or silent instrument: {voice.sound}")
    return stereo


def bounce(score, folder):
    from pedalboard.io import AudioFile

    n, parts = expand(score)
    mix = np.zeros((2, n if score.loop else n + 3 * SR), np.float32)
    rng = np.random.default_rng(520)
    stemfiles = []
    peak = 0.0
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        for channel, notes in parts.items():
            x = voice_audio(score.voices[channel], notes, n, score.loop, rng)
            mix += x
            if score.stems:
                peak = max(peak, float(np.abs(x).max()))
                np.save(Path(tmp) / str(channel), x)
        peak = max(peak, float(np.abs(mix).max()))
        if not peak or not math.isfinite(peak):
            raise ValueError("Empty mix or invalid amplitude")
        gain = 0.84 / peak

        def write(path, data):
            with AudioFile(str(path), "w", SR, 2, bit_depth=24) as stream:
                stream.write(np.ascontiguousarray(data * gain, dtype=np.float32))

        if score.stems:
            for channel in parts:
                path = folder / f"stem-{channel:02}.wav"
                write(path, np.load(Path(tmp) / f"{channel}.npy", mmap_mode="r"))
                stemfiles.append(str(path))
        path = folder / (score.cue.title + ".wav")
        write(path, mix)
    result = meters(path)
    return {
        "ok": not result["silent"],
        "wav": str(path),
        "stems": stemfiles,
        "loop": score.loop,
        "engine": "direct",
        "metrics": result,
    }


def from_file(path, voices, loop, stems, beats=None, arrangement=0):
    """Re-score an existing constant-tempo SMF or uncut FL pattern arrangement."""
    from collections import defaultdict, deque

    import mido

    from .ost_project import Part, Placement, read

    data = defaultdict(list)
    clips = []
    src = source(path, (".mid", ".midi", ".flp"))
    if src.suffix.lower() == ".flp":
        m = read(src)
        bpm = m.tempo
        if not bpm:
            raise ValueError("FLP must specify the tempo.")
        for c in m.playlist:
            if c.arrangement != arrangement:
                continue
            if c.pattern is None:
                raise ValueError("Audio and automation clips require native FL rendering.")
            clips.append(
                Placement(
                    pattern=c.pattern,
                    track=c.track,
                    start=c.position / m.ppq,
                    length=c.length / m.ppq,
                )
            )
        used = {c.pattern for c in clips}
        for note in m.notes:
            if note.pattern in used:
                data[note.pattern, note.channel].append(
                    (note.key, note.position / m.ppq, note.length / m.ppq, note.velocity)
                )
    else:
        if src.stat().st_size > 8388608:
            raise ValueError("MIDI file exceeds 8 MiB.")
        song = mido.MidiFile(src)
        if song.type == 2 or song.ticks_per_beat <= 0:
            raise ValueError("Use synchronous beat-based MIDI.")
        active = defaultdict(deque)
        ticks = 0
        tempo = 500000
        for event in mido.merge_tracks(song.tracks):
            ticks += event.time
            if event.type == "set_tempo":
                if ticks and event.tempo != tempo:
                    raise ValueError("Changing tempo requires a native render.")
                tempo = event.tempo
            if event.type not in ("note_on", "note_off"):
                continue
            pending = active[event.channel, event.note]
            if event.type == "note_on" and event.velocity:
                pending.append((ticks, event.velocity))
            elif pending:
                start, vel = pending.popleft()
                data[1, event.channel].append(
                    (
                        event.note,
                        start / song.ticks_per_beat,
                        (ticks - start) / song.ticks_per_beat,
                        vel,
                    )
                )
        if any(active.values()):
            raise ValueError("MIDI contains unterminated notes.")
        if not tempo:
            raise ValueError("Invalid zero MIDI tempo.")
        bpm = mido.tempo2bpm(tempo)
        clips = [Placement(pattern=1, track=1, start=0, length=ticks / song.ticks_per_beat)]
    parts = [Part(pattern=p, channel=c, notes=notes) for (p, c), notes in data.items()]
    cue = Cue(title="Rescore", parts=parts, clips=clips, bpm=bpm)
    return Score(cue=cue, voices=voices, loop=loop, stems=stems, length_beats=beats)
