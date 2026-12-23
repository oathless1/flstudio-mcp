"""OST production surface. Live monitoring is separate from offline authoring."""

from __future__ import annotations

import json
import shutil
import sys
import threading
from typing import Annotated, Literal

from fastmcp import FastMCP
from pydantic import Field

from .. import safety
from ..connection import get_bridge
from ..music import ost_audio as audio
from ..music import ost_project as project
from ..music import ost_sound as sound
from ..music.ost_project import Cue, Instrument, Placement
from ..music.ost_sound import Score

WRITE = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False}
READ = {"readOnlyHint": True, "destructiveHint": False}
_jobs = {}
_lock = threading.Lock()


def _run(folder, items, mode, timeout):
    entries = []
    uid = folder.name

    def status(state):
        body = {
            "job": uid,
            "state": state,
            "completed": len(entries),
            "total": len(items),
            "failed": sum(not r.get("ok") for r in entries),
            "results": entries.copy(),
            "manifest": str(folder / "results.json"),
        }
        temp = folder / "results.tmp"
        temp.write_text(json.dumps(body, indent=2), encoding="utf-8")
        temp.replace(folder / "results.json")
        with _lock:
            _jobs[uid]["report"] = body

    try:
        status("running")
        for index, item in enumerate(items):
            if _jobs[uid]["stop"].is_set():
                status("cancelled")
                return
            dest = folder / f"{index + 1:03}"
            dest.mkdir()
            try:
                if mode == "direct":
                    result = sound.bounce(item, dest)
                else:
                    result = project.build(item, dest)
                    if mode == "fl":
                        output = audio.render(result["project"], timeout)
                        result["render"] = output
                        result["ok"] = output["ok"]
            except Exception as exc:
                result = {"ok": False, "error": str(exc)}
            entries.append({"index": index, **result})
            if result.get("render", {}).get("pid"):
                status("blocked_by_fl")
                return
            status("running")
        status("done" if all(r["ok"] for r in entries) else "done_with_errors")
    except Exception as exc:
        with _lock:
            _jobs[uid]["report"] = {"state": "failed", "error": str(exc), "job": uid}


def submit(items, mode, timeout):
    with _lock:
        if any(j["report"]["state"] in ("running", "queued") for j in _jobs.values()):
            raise ValueError("An OST batch is already running. Use fl_ost_status.")
        if len(_jobs) >= 25:
            _jobs.pop(next(iter(_jobs)))
        folder = project.new_folder("batch")
        uid = folder.name
        report = {"job": uid, "state": "queued", "total": len(items), "folder": str(folder)}
        _jobs[uid] = {"stop": threading.Event(), "report": report}
    threading.Thread(target=_run, args=(folder, items, mode, timeout), daemon=True).start()
    return report


def register(mcp: FastMCP):
    @mcp.tool(annotations=READ)
    def fl_ost_status(job: str = "") -> dict:
        """List engines, configured VST3 aliases and job IDs, or poll one batch."""
        with _lock:
            if job:
                return (
                    _jobs[job]["report"]
                    if job in _jobs
                    else {"ok": False, "error": "Unknown job. See saved results.json."}
                )
            try:
                exe = str(project.application())
            except (RuntimeError, OSError, ValueError):
                exe = None
            return {
                "fl_executable": exe,
                "ffmpeg": bool(shutil.which("ffmpeg")),
                "builtin_voices": list(sound.VOICES),
                "vst3_aliases": sorted(sound.plugins()),
                "factory_aliases": list(project.FACTORY),
                "python": sys.version.split()[0],
                "jobs": {k: v["report"]["state"] for k, v in _jobs.items()},
            }

    @mcp.tool(annotations=READ)
    def fl_ost_inspect(template: str) -> dict:
        """Read a trusted absolute .flp or factory alias (basic, empty, metal, jazz, rock, funk).
        Lists generator names, zero-based channel IDs, patterns, PPQ and Playlist items in ticks."""
        return project.inspect_project(template)

    @mcp.tool(annotations=WRITE)
    def fl_ost_build(cue: Cue) -> dict:
        """Build a NEW FLP copy from a trusted template. Use beats, not bars. Notes are
        [pitch,start,duration,velocity 1..127]. Insert instruments before writing parts,
        place repeated pattern clips and edit existing automation curves. No live FL needed."""
        return safety.preview_write(tool="ost_build", params=cue.model_dump()) or project.build(
            cue, project.new_folder("project")
        )

    @mcp.tool(annotations=WRITE)
    def fl_ost_load_instrument(template: str, instrument: Instrument) -> dict:
        """Append one saved generator (bank FLP and source channel) or WAV sampler to
        a new project copy. No folder scans. Use fl_ost_inspect to choose the bank channel."""
        cue = Cue(title="Rack", template=template, instruments=[instrument])
        return safety.preview_write(
            tool="ost_load_instrument", params=cue.model_dump()
        ) or project.build(cue, project.new_folder("rack"))

    @mcp.tool(annotations=WRITE)
    def fl_ost_place_clips(
        template: str,
        clips: Annotated[list[Placement], Field(min_length=1, max_length=2048)],
        arrangement: int = 0,
        replace_playlist: bool = False,
    ) -> dict:
        """Place existing pattern clips in a new FLP. Track and pattern start at 1.
        Start and length are beats. Source remains untouched."""
        cue = Cue(
            title="Arranged",
            template=template,
            clips=clips,
            arrangement=arrangement,
            replace_playlist=replace_playlist,
        )
        return safety.preview_write(
            tool="ost_place_clips", params=cue.model_dump()
        ) or project.build(cue, project.new_folder("arranged"))

    @mcp.tool(annotations=WRITE)
    def fl_ost_render(
        project_path: str, timeout: Annotated[int, Field(ge=10, le=1800)] = 120
    ) -> dict:
        """Windows FL64 single-project render to an isolated WAV. Only trusted saved FLPs.
        Check ok and metrics. Launching a project can load installed third-party plugins."""
        return safety.preview_write(
            tool="ost_render", params={"project": project_path}
        ) or audio.render(project_path, timeout)

    @mcp.tool(annotations=WRITE)
    def fl_ost_bounce(score: Score) -> dict:
        """Create stereo 48 kHz WAV with optional aligned stems and loop tail folding.
        Standalone renderer uses cue BPM, parts and clips with a voice per channel.
        Sounds include piano, glass, pluck, bass, strings, pad, lead, organ, drums,
        WAV filenames and vst:alias. Does not reproduce the live FL mix."""
        return safety.preview_write(tool="ost_bounce", params=score.model_dump()) or sound.bounce(
            score, project.new_folder("mix")
        )

    @mcp.tool(annotations=WRITE)
    def fl_ost_batch(
        mode: Literal["projects", "fl", "direct"],
        items: Annotated[list[Score | Cue], Field(min_length=1, max_length=64)],
        timeout: Annotated[int, Field(ge=10, le=1800)] = 180,
    ) -> dict:
        """Queue 1..64 cues. Use Score items for direct WAVs, Cue items for projects
        or fl (build then FL64 render). Keep the server running. Poll fl_ost_status(job).
        Results are saved to results.json. Inspect individual failures."""
        if not all(isinstance(x, Score) == (mode == "direct") for x in items):
            raise ValueError("Direct mode requires scores. Other modes require cues.")
        return safety.preview_write(
            tool="ost_batch", params={"mode": mode, "count": len(items)}
        ) or submit(items, mode, timeout)

    @mcp.tool(annotations=WRITE)
    def fl_ost_cancel(job: str) -> dict:
        """Stop a running batch between cues, retaining completed files."""
        preview = safety.preview_write(tool="ost_cancel", params={"job": job})
        if preview:
            return preview
        with _lock:
            if job not in _jobs or _jobs[job]["report"]["state"] not in ("running", "queued"):
                return {"ok": False, "error": "No active job by that ID"}
            _jobs[job]["stop"].set()
        return {"ok": True, "stop_after_current": True}

    @mcp.tool(annotations=READ)
    def fl_ost_analyze(path: str, reference: str | None = None) -> dict:
        """Measure actual WAV/FLAC/OGG/MP3 audio, plus optional reference.
        Reports peaks, RMS, stereo correlation and spectral shares. FFmpeg adds LUFS and dBTP."""

        def measure(name):
            return audio.meters(
                project.source(name, (".wav", ".flac", ".ogg", ".mp3", ".aiff", ".aif"))
            )

        a = measure(path)
        out = {"mix": a}
        if reference:
            b = measure(reference)
            out["reference"] = b
            out["mix_minus_reference_points"] = {
                k: round(v - b["band_energy_percent"][k], 2)
                for k, v in a["band_energy_percent"].items()
            }
            if a.get("integrated_lufs") is not None and b.get("integrated_lufs") is not None:
                out["lufs_difference"] = round(a["integrated_lufs"] - b["integrated_lufs"], 2)
        return out

    @mcp.tool(annotations={**WRITE, "destructiveHint": True})
    def fl_ost_listen(
        seconds: Annotated[int, Field(ge=2, le=30)] = 8, pid: int | None = None
    ) -> dict:
        """On explicit user request measure playing FL64.exe on Windows via temporary
        process loopback. No microphone or desktop fallback. Return metrics, discard recording.
        ASIO/exclusive output can be silent. Use fl_ost_analyze on a bounce in that case."""
        return safety.preview_write(
            tool="ost_listen", params={"seconds": seconds, "pid": pid}
        ) or audio.live(seconds, pid)

    @mcp.tool(annotations=WRITE)
    def fl_ost_deliver(
        path: str,
        format: Literal["wav", "ogg", "flac"] = "wav",
        target_lufs: Annotated[float | None, Field(ge=-40, le=-5)] = None,
        start_seconds: Annotated[float, Field(ge=0)] = 0,
        end_seconds: float | None = None,
    ) -> dict:
        """FFmpeg game export at 48 kHz. Optionally cut a loop region and apply a
        constant gain toward target_lufs capped by measured peak headroom. Rechecks the output."""
        return safety.preview_write(tool="ost_deliver", params={"path": path}) or audio.deliver(
            path, target_lufs, format, start_seconds, end_seconds
        )

    @mcp.tool(annotations={**WRITE, "destructiveHint": True})
    def fl_ost_record_mix(
        seconds: Annotated[int, Field(ge=2, le=480)],
        control_playback: bool = False,
        pid: int | None = None,
    ) -> dict:
        """On explicit request save a real-time WAV of FL64 only. Shared Windows audio.
        Optionally start at the current stopped position and stop after the interval.
        Check duration. This is a real-time recording, not a sample-exact offline bounce."""
        preview = safety.preview_write(tool="ost_record_mix", params={"seconds": seconds})
        if preview:
            return preview
        bridge = safety.guard_project(get_bridge()) if control_playback else None
        return audio.live(seconds, pid, save=True, playback=bridge)

    @mcp.tool(annotations=WRITE)
    def fl_ost_rescore(
        path: str,
        voices: dict[int, sound.Voice],
        loop: bool = False,
        stems: bool = False,
        length_beats: float | None = None,
        arrangement: int = 0,
    ) -> dict:
        """Render existing constant-tempo MIDI channels (0..15) or simple uncut FLP
        pattern clips (rack channel IDs) with new voices. No original mixer, CC, pitch
        bend or plugin settings. Native FL projects with automation need fl_ost_render."""
        preview = safety.preview_write(tool="ost_rescore", params={"path": path})
        if preview:
            return preview
        score = sound.from_file(path, voices, loop, stems, length_beats, arrangement)
        return sound.bounce(score, project.new_folder("rescore"))

    @mcp.tool(annotations={**WRITE, "destructiveHint": True}, output_schema=None)
    def fl_ost_audition(
        path: str,
        start_seconds: Annotated[float, Field(ge=0)] = 0,
        seconds: Annotated[int, Field(ge=1, le=10)] = 6,
    ):
        """Only when the user requests audio shared with the MCP client, send a short
        stereo WAV excerpt of the specified bounce or saved FL-only recording. Requires
        FFmpeg and an audio-capable client. Otherwise use local fl_ost_analyze metrics."""
        import base64
        import tempfile
        from pathlib import Path

        from mcp.types import AudioContent

        preview = safety.preview_write(
            tool="ost_audition", params={"path": path, "seconds": seconds}
        )
        if preview:
            return preview
        src = project.source(path, (".wav", ".ogg", ".flac", ".mp3", ".aif", ".aiff"))
        with tempfile.TemporaryDirectory() as temp:
            excerpt = Path(temp) / "clip.wav"
            audio.ffmpeg(
                "-ss",
                start_seconds,
                "-i",
                src,
                "-t",
                seconds,
                "-ac",
                "2",
                "-ar",
                "24000",
                "-c:a",
                "pcm_s16le",
                excerpt,
            )
            if excerpt.stat().st_size <= 100:
                raise ValueError("No audio at the requested position.")
            return AudioContent(
                type="audio",
                mimeType="audio/wav",
                data=base64.b64encode(excerpt.read_bytes()).decode("ascii"),
            )
