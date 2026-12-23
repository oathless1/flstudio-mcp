"""Analyze actual audio, including opt-in Windows FL process loopback."""

from __future__ import annotations

import csv
import json
import math
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

from .ost_project import application, new_folder, read, source

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def ffmpeg(*args):
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("Install FFmpeg on PATH for loudness and game-format conversion.")
    cmd = [exe, "-hide_banner", "-nostdin", "-nostats", "-n", *map(str, args)]
    run = subprocess.run(cmd, capture_output=True, timeout=300, creationflags=HIDDEN)
    log = run.stderr.decode(errors="replace")
    if run.returncode:
        raise RuntimeError(log[-500:])
    return log


def meters(path):
    """Bounded FFT blocks, no peak-to-loudness conversions."""
    from pedalboard.io import AudioFile

    with AudioFile(str(path)) as audio:
        rate = int(audio.samplerate)
        channels = audio.num_channels
        if channels not in (1, 2) or not 8000 <= rate <= 384000:
            raise ValueError("Use mono or stereo audio at 8–384 kHz.")
        if audio.frames > rate * 1800:
            raise ValueError("Measure at most 30 minutes per cue.")
        power = np.zeros(2049)
        window = np.hanning(4096)
        peak = 0.0
        frames = over = 0
        cross = np.zeros((channels, channels))
        first = last = None
        while frames < audio.frames:
            data = audio.read(min(65536, audio.frames - frames))
            if not data.size or not np.isfinite(data).all():
                raise ValueError("Invalid or incomplete audio.")
            if first is None:
                first = data[:, 0].copy()
            last = data[:, -1].copy()
            frames += data.shape[1]
            peak = max(peak, float(np.abs(data).max()))
            over += int((np.abs(data) >= 1).sum())
            x = data.astype(float)
            cross += x @ x.T
            blocks = np.pad(x, ((0, 0), (0, -x.shape[1] % 4096))).reshape(-1, 4096)
            power += (abs(np.fft.rfft(blocks * window)) ** 2).sum(axis=0)
    if not frames:
        raise ValueError("No samples decoded.")

    def db(x):
        return round(20 * math.log10(x), 2) if x > 0 else None

    freq = np.fft.rfftfreq(4096, 1 / rate)
    bands = {
        k: round(
            100 * float(power[(freq >= a) & (freq < b)].sum()) / max(float(power.sum()), 1e-20), 2
        )
        for k, a, b in [
            ("sub", 0, 80),
            ("bass", 80, 250),
            ("low_mid", 250, 500),
            ("mid", 500, 2000),
            ("presence", 2000, 6000),
            ("high", 6000, 400000),
        ]
    }
    corr = None
    if channels == 2 and cross[0, 0] * cross[1, 1] > 0:
        corr = round(float(cross[0, 1] / np.sqrt(cross[0, 0] * cross[1, 1])), 3)
    out = {
        "duration_seconds": round(frames / rate, 5),
        "frames": frames,
        "sample_rate": rate,
        "channels": channels,
        "sample_peak_dbfs": db(peak),
        "rms_dbfs": db(math.sqrt(cross.trace() / frames / channels)),
        "samples_at_full_scale": over,
        "band_energy_percent": bands,
        "stereo_correlation": corr,
        "seam_step": round(float(np.max(np.abs(first - last))), 6),
        "silent": peak < 1e-7,
    }
    if not out["silent"] and shutil.which("ffmpeg"):
        try:
            log = ffmpeg("-i", path, "-af", "loudnorm=print_format=json", "-f", "null", "-")
            result = json.loads(log[log.rindex("{") : log.rindex("}") + 1])
            for key, src in [
                ("integrated_lufs", "input_i"),
                ("true_peak_dbtp", "input_tp"),
                ("range_lu", "input_lra"),
            ]:
                value = float(result[src])
                out[key] = value if math.isfinite(value) else None
        except (ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
            out["loudness_warning"] = str(error)
    return out


def fl_pids():
    result = subprocess.run(
        ["tasklist.exe", "/FI", "IMAGENAME eq FL64.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        timeout=8,
        creationflags=HIDDEN,
        check=True,
    )
    return [
        int(row[1])
        for row in csv.reader(result.stdout.decode(errors="replace").splitlines())
        if len(row) > 1 and row[0].casefold() == "fl64.exe"
    ]


def live(seconds, pid=None, *, save=False, playback=None):
    if sys.platform != "win32":
        raise RuntimeError("Per-application loopback requires Windows.")
    from process_audio_capture import ProcessAudioCapture

    candidates = fl_pids()
    if pid is None and len(candidates) == 1:
        pid = candidates[0]
    if not pid or pid not in candidates:
        return {"ok": False, "fl_pids": candidates, "error": "Choose exactly one running FL64.exe."}
    if not ProcessAudioCapture.is_supported():
        raise RuntimeError("This system lacks Windows per-process audio capture.")
    if playback is not None:
        if len(candidates) != 1:
            raise ValueError("Automatic transport needs exactly one FL process.")
        state = playback.call("get_play_state", {})
        if state.get("playing") is not False or state.get("recording") is not False:
            raise ValueError("Start with FL transport stopped and recording off.")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "listen.wav"
        # INCLUDE mode only. Never fall back to the desktop or microphone.
        with ProcessAudioCapture(pid=pid, output_path=str(path)) as capture:
            capture.start()
            if playback is None:
                time.sleep(seconds)
            else:
                try:
                    if not playback.call("play", {}).get("playing"):
                        raise RuntimeError("FL did not start playback.")
                    time.sleep(seconds)
                finally:
                    if playback.call("get_play_state", {}).get("recording") is False:
                        playback.call("stop", {})
        try:
            result = meters(path)
        except (RuntimeError, OSError, ValueError) as exc:
            return {
                "ok": False,
                "error": str(exc),
                "hint": "Play FL via shared Windows audio, or analyze a rendered WAV.",
            }
        if result["silent"]:
            return {
                "ok": False,
                "error": "No FL signal. ASIO may bypass Windows loopback. Analyze the render.",
            }
        out = {"ok": True, "source": "FL64 process loopback", "pid": pid, "metrics": result}
        if save:
            dest = new_folder("realtime") / "mix.wav"
            shutil.copyfile(path, dest)
            out["wav"] = str(dest)
            if result["duration_seconds"] < seconds * 0.95:
                out.update(ok=False, error="Incomplete recording. Check the FL audio driver.")
        return out


_render_lock = threading.Lock()
_pending = None


def render(project, timeout, minimum_seconds=None):
    """Serialize FL64 exports. Never close a running FL process on timeout."""
    global _pending
    if not _render_lock.acquire(blocking=False):
        return {"ok": False, "error": "A native render is already running in this server."}
    try:
        if _pending is not None and _pending.poll() is None:
            return {
                "ok": False,
                "pid": _pending.pid,
                "error": "Previous FL render is still active.",
            }
        _pending = None
        return _export(project, timeout, minimum_seconds)
    finally:
        _render_lock.release()


def _export(project, timeout, minimum_seconds):
    global _pending
    src = source(project)
    read(src)
    exe = application()
    folder = new_folder("render")
    staged = folder / "score.flp"
    shutil.copyfile(src, staged)
    engine_path = folder / "score.wav"
    proc = subprocess.Popen(
        [str(exe), "/Ewav", "/O" + str(folder), "/R", str(staged)],
        cwd=exe.parent,
        creationflags=HIDDEN,
    )
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _pending = proc
        return {
            "ok": False,
            "pid": proc.pid,
            "folder": str(folder),
            "error": "FL render still active. Check for plugin dialogs before retrying.",
        }
    # FL can use the default project basename on some builds. Only consider a
    # single alternative in this fresh, isolated folder, never a stale mix.
    candidates = list(folder.glob("*.wav"))
    if not engine_path.exists() and len(candidates) == 1:
        engine_path = candidates[0]
    if code or not engine_path.is_file() or engine_path.stat().st_size <= 44:
        return {
            "ok": False,
            "exit_code": code,
            "folder": str(folder),
            "error": "No verified WAV. Check plugins, samples and render dialogs.",
            "hint": "Retry after saving and closing other FL sessions. Keep the original mix.",
        }
    try:
        values = meters(engine_path)
    except (RuntimeError, OSError, ValueError) as exc:
        return {"ok": False, "error": "Unreadable native WAV: " + str(exc), "folder": str(folder)}
    error = None
    if values["silent"]:
        error = "FL rendered silence. Verify instrument samples, Playlist clips and mixer routing."
    elif minimum_seconds is not None and values["duration_seconds"] < minimum_seconds:
        error = "Native render shorter than minimum_seconds. Check arrangement and song mode."
    result = {"ok": error is None, "engine": "FL64", "wav": str(engine_path), "metrics": values}
    if error:
        result["error"] = error
    return result


def deliver(audio, target, fmt, start=0.0, end=None):
    """Select time range with sample-aligned cuts and an optional constant-gain trim."""
    path = source(audio, (".wav", ".ogg", ".flac", ".mp3", ".aif", ".aiff"))
    folder = new_folder("asset")
    if end is not None and end <= start:
        raise ValueError("end must exceed start")
    stage = folder / "region.wav"
    cut = ["-ss", start]
    if end is not None:
        cut += ["-t", end - start]
    ffmpeg("-i", path, *cut, "-ar", "48000", "-ac", "2", "-c:a", "pcm_f32le", stage)
    m = meters(stage)
    if m["silent"] or (end is not None and abs(m["duration_seconds"] - (end - start)) > 0.002):
        raise ValueError("Silent or short region. Check time bounds.")
    gain = 0.0
    if target is not None:
        if m.get("integrated_lufs") is None or m.get("true_peak_dbtp") is None:
            raise ValueError("Need measurable integrated LUFS and true peak. Try a longer region.")
        gain = min(target - m["integrated_lufs"], -1.5 - m["true_peak_dbtp"])
    dest = folder / (path.stem + "-game." + fmt)
    codec = {"ogg": ["libvorbis", "-q:a", "7"], "wav": ["pcm_s24le"], "flac": ["flac"]}[fmt]
    ffmpeg("-i", stage, "-af", f"volume={gain}dB", "-c:a", *codec, dest)
    after = meters(dest)
    return {
        "ok": not after["silent"],
        "audio": str(dest),
        "metrics": after,
        "gain_db": round(gain, 2),
        "target_lufs": target,
        "peak_limited": target is not None and gain < target - m["integrated_lufs"],
    }
