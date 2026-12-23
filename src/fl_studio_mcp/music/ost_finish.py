"""Non-destructive WAV finishing, meter verification and beat-accurate loop exports."""

from __future__ import annotations

import json
import math
import tempfile
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from . import ost_audio as audio
from .ost_project import Spec, source


class Band(Spec):
    frequency: float = Field(ge=25, le=18000)
    gain_db: float = Field(ge=-6, le=6)
    q: float = Field(1, ge=0.2, le=8)


class MasterSettings(Spec):
    target_lufs: float = Field(-16, ge=-36, le=-6)
    ceiling_dbtp: float = Field(-1.5, ge=-10, le=-0.3)
    eq: list[Band] = Field(default_factory=list, max_length=6)
    width: float = Field(1, ge=0, le=1.5, description="Stereo side multiplier. 1 preserves width.")
    ratio: float = Field(1, ge=1, le=6, description="1 bypasses compression")
    threshold_db: float = Field(-18, ge=-48, le=-3)
    attack_ms: float = Field(25, ge=1, le=200)
    release_ms: float = Field(150, ge=15, le=2000)
    limit_db: float = Field(
        0,
        ge=0,
        le=6,
        description="Maximum requested drive beyond measured headroom. 0 disables limiter.",
    )


class Master(MasterSettings):
    path: str


def _report(folder, result):
    path = folder / "report.json"
    result["report"] = str(path)
    path.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    return result


def _loud(metrics):
    if metrics.get("integrated_lufs") is None or metrics.get("true_peak_dbtp") is None:
        raise ValueError(
            "Need measurable loudness and true peak. Check FFmpeg, signal and duration."
        )
    return metrics["integrated_lufs"], metrics["true_peak_dbtp"]


def master(plan, folder):
    src = source(plan.path, (".wav", ".aif", ".aiff", ".flac"))
    before = audio.meters(src)
    _loud(before)
    sr = before["sample_rate"]
    if sr > 96000 or sr < 32000:
        raise ValueError("Use 32–96 kHz audio for mastering.")
    chain = ["aformat=sample_fmts=dbl"]
    for b in plan.eq:
        if b.frequency >= sr / 2:
            raise ValueError("EQ frequency must be below Nyquist.")
        chain.append(f"equalizer=f={b.frequency}:t=q:w={b.q}:g={b.gain_db}")
    if plan.width != 1:
        if before["channels"] != 2:
            raise ValueError("Width requires stereo audio.")
        chain.append(f"extrastereo=m={plan.width}:c=0")
    if plan.ratio > 1:
        chain.append(
            f"acompressor=threshold={10 ** (plan.threshold_db / 20)}:ratio={plan.ratio}"
            f":attack={plan.attack_ms}:release={plan.release_ms}:link=maximum"
        )
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        pre = Path(temp) / "pre.wav"
        audio.ffmpeg("-i", src, "-af", ",".join(chain), "-c:a", "pcm_f32le", pre)
        processed = audio.meters(pre)
        lu, tp = _loud(processed)
        headroom = plan.ceiling_dbtp - tp - 0.15
        gain = min(plan.target_lufs - lu, headroom + plan.limit_db, 18)
        limit = plan.ceiling_dbtp - 0.2
        attempts = []
        valid = []
        for i in range(4):
            # Always work from the same float intermediate. Never stack limiters.
            filters = [f"volume={gain}dB:precision=double"]
            if plan.limit_db and gain > headroom:
                filters.append(
                    f"alimiter=limit={10 ** (limit / 20)}:level=0:latency=1:attack=5:release=80"
                )
            path = Path(temp) / f"candidate-{i}.wav"
            audio.ffmpeg("-i", pre, "-af", ",".join(filters), "-c:a", "pcm_s24le", path)
            m = audio.meters(path)
            lufs, peak = _loud(m)
            if any(before[k] != m[k] for k in ("frames", "channels", "sample_rate")):
                raise ValueError("Master length or format changed. Disable limiting and retry.")
            attempts.append(dict(gain_db=round(gain, 3), lufs=lufs, dbtp=peak, filters=filters))
            if peak > plan.ceiling_dbtp or m["samples_at_full_scale"]:
                # Check intersample overshoot too. Tighten the limiter, then try a safe trim.
                if gain > headroom and i < 2:
                    limit = max(-20, limit - (peak - plan.ceiling_dbtp) - 0.3)
                    continue
                gain = min(headroom, gain - (peak - plan.ceiling_dbtp) - 0.25)
                continue
            error = plan.target_lufs - lufs
            valid.append((abs(error), i, path, m))
            if abs(error) <= 0.3:
                break
            updated = min(gain + error, headroom + plan.limit_db, 18)
            if abs(updated - gain) < 0.05 or any(
                abs(a["gain_db"] - updated) < 0.02 for a in attempts
            ):
                break
            gain = updated
        if not valid:
            return _report(
                folder,
                dict(
                    ok=False, error="No candidate met the measured peak ceiling", attempts=attempts
                ),
            )
        deviation, i, path, after = min(valid, key=lambda x: x[0])
        out = folder / "Master.wav"
        if out.exists():
            raise FileExistsError(out)
        path.rename(out)
    return _report(
        folder,
        dict(
            ok=True,
            wav=str(out),
            metrics=after,
            before=before,
            processed=processed,
            settings=plan.model_dump(),
            filters=chain,
            selected_pass=i + 1,
            attempts=attempts,
            target_met=deviation <= 0.5,
            source_full_scale=bool(before["samples_at_full_scale"]),
            warning="Check mono compatibility" if (after["stereo_correlation"] or 0) < 0 else None,
        ),
    )


class LoopSettings(Spec):
    bpm: float = Field(ge=20, le=500)
    start_beat: float = Field(0, ge=0, le=100000)
    beats: float = Field(gt=0, le=100000)
    mode: Literal["cut", "wrap_tail", "crossfade"] = "cut"
    post_ms: float = Field(
        0, ge=0, le=30000, description="Available post-roll to fold or crossfade into the head"
    )
    save_intro: bool = False
    peak_dbfs: float = Field(-1.5, ge=-18, le=0)

    @model_validator(mode="after")
    def validate_loop(self):
        if (self.mode == "cut") != (self.post_ms == 0):
            raise ValueError("Specify post_ms only for wrap_tail or crossfade.")
        if self.save_intro and not self.start_beat:
            raise ValueError("Intro requires a positive start beat.")
        if self.post_ms / 1000 > 60 * self.beats / self.bpm:
            raise ValueError("Post-roll must fit within the loop.")
        return self


class Loop(LoopSettings):
    paths: list[str] = Field(
        min_length=1,
        max_length=24,
        description="Aligned WAV stems or a single mix, in the requested output order",
    )


def loop(plan, folder):
    """Two bounded-memory passes so all linked stems get exactly the same trim."""
    from pedalboard.io import AudioFile

    paths = [source(p, (".wav",)) for p in plan.paths]
    if len(set(paths)) != len(paths):
        raise ValueError("Duplicate input WAV.")
    with AudioFile(str(paths[0])) as first:
        sr = int(first.samplerate)
    if not 8000 <= sr <= 192000:
        raise ValueError("Use 8–192 kHz WAVs.")
    start = round(plan.start_beat * 60 * sr / plan.bpm)
    length = round(plan.beats * 60 * sr / plan.bpm)
    extra = round(plan.post_ms * sr / 1000)
    if length < 2 or (plan.mode != "cut" and extra < 2) or (plan.save_intro and not start):
        raise ValueError("Choose longer regions.")
    if (start + length + extra) > sr * 1800 or length + extra > 24_000_000 or start > 24_000_000:
        raise ValueError("Split long cues into shorter sections.")

    def regions(path):
        with AudioFile(str(path)) as stream:
            if stream.samplerate != sr or stream.num_channels not in (1, 2):
                raise ValueError("Match sample rates and use one or two channels.")
            if stream.frames < start + length + extra:
                raise ValueError("Short WAV. Render the full loop plus requested post-roll.")
            if plan.save_intro:
                yield "intro", stream.read(start)
            else:
                stream.seek(start)
            block = stream.read(length)
            if extra:
                tail = stream.read(extra)
                if plan.mode == "crossfade":
                    w = (1 + np.cos(np.linspace(0, np.pi, extra, dtype=np.float32))) / 2
                    block[:, :extra] = tail * w + block[:, :extra] * (1 - w)
                else:
                    # Preserve the attack. Fade the final 5 ms of the folded tail.
                    end = min(extra, round(sr * 0.005))
                    tail[:, -end:] *= np.linspace(1, 0, end, dtype=np.float32)
                    block[:, :extra] += tail
            yield "loop", block

    peak = 0.0
    fingerprints = []
    for path in paths:
        fingerprints.append((path.stat().st_size, path.stat().st_mtime_ns))
        for _, data in regions(path):
            if not np.isfinite(data).all():
                raise ValueError("Non-finite samples.")
            peak = max(peak, float(np.abs(data).max()))
            del data
    if peak < 1e-7:
        raise ValueError("Silent export.")
    gain = min(1, (10 ** (plan.peak_dbfs / 20) - 2e-7) / peak)
    outputs = []
    for i, path in enumerate(paths):
        if fingerprints[i] != (path.stat().st_size, path.stat().st_mtime_ns):
            raise ValueError("Source changed during export.")
        for kind, data in regions(path):
            dest = folder / f"{i + 1:02}-{kind}.wav"
            data *= gain
            if not np.isfinite(data).all() or np.abs(data).max() > 1:
                raise ValueError("Unexpected input change.")
            with AudioFile(str(dest), "w", sr, data.shape[0], bit_depth=24) as out:
                out.write(data)
            del data
            m = audio.meters(dest)
            if m["frames"] != (start if kind == "intro" else length):
                raise ValueError("Unexpected frame count.")
            outputs.append(dict(source=str(path), kind=kind, wav=str(dest), metrics=m))
    return _report(
        folder,
        dict(
            ok=any(not e["metrics"]["silent"] for e in outputs if e["kind"] == "loop"),
            settings=plan.model_dump(),
            outputs=outputs,
            loop_frames=length,
            sample_rate=sr,
            shared_gain_db=round(20 * math.log10(gain), 4),
            note="Shared peak trim per file. Audition the summed mix, seam and intro transition.",
        ),
    )
