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
from ..music import ost_finish as finish
from ..music import ost_mix as mix
from ..music import ost_performance as performance
from ..music import ost_project as project
from ..music import ost_sound as sound
from ..music import studio_edit as studio
from ..music.ost_project import Cue, Instrument, Placement
from ..music.ost_sound import Score
from . import ost_claude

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
                elif mode == "stems":
                    output = audio.render(str(item), timeout)
                    result = {
                        "project": str(item),
                        "stem": item.stem[3:],
                        "ok": output["ok"],
                        "render": output,
                    }
                    if output["ok"]:
                        metrics = output["metrics"]
                        size = (metrics["sample_rate"], metrics["frames"])
                        previous = next((e["format"] for e in entries if e.get("format")), None)
                        result["format"] = size
                        if previous and previous != size:
                            result.update(
                                ok=False,
                                error="Stem frame count or sample rate differs. Check tails.",
                            )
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
        report = {"job": uid, "state": "queued", "folder": str(folder), "mode": mode}
        if mode != "automix":
            report["total"] = len(items)
        _jobs[uid] = {"stop": threading.Event(), "report": report}

    def worker():
        def publish(value):
            with _lock:
                _jobs[uid]["report"] = value

        try:
            if mode == "automix":
                mix.run(items[0], folder, _jobs[uid]["stop"], publish)
            else:
                _run(folder, items, mode, timeout)
        except Exception as exc:
            publish({**report, "state": "failed", "ok": False, "error": str(exc)})

    threading.Thread(target=worker, daemon=True).start()
    return report


def register(mcp: FastMCP):
    @mcp.tool(annotations=WRITE)
    def fl_ost_perform(plan: performance.Feel, preview_only: bool = True) -> dict:
        """Preview or commit seeded swing, strum, velocity, timing, quantization, gate
        or transpose on saved Piano Roll notes. Filter one pattern/channel by pitch
        and onset beat [start,end). Every Playlist use of the pattern is affected.
        Check preview and overlapping_pairs before setting preview_only=false."""
        if not preview_only:
            preview = safety.preview_write(tool="ost_perform", params=plan.model_dump())
            if preview:
                return preview
        return performance.perform(plan, preview_only)

    @mcp.tool(annotations=WRITE)
    def fl_ost_automix(plan: mix.Mix) -> dict:
        """Queue native FL64 measurement and correction passes on saved copies. Supply
        fl_ost_read revision. Optional groups use relative isolated RMS targets in dB,
        attenuating loud rack channels only. The master fader aims for target_lufs
        (default -18) or a reference's loudness, within the true peak limit and unity.
        Requires FFmpeg, trusted FLP/plugins. Poll fl_ost_status(job). Check selected,
        target_met and balance_met. Optionally supply master and loop settings to finish
        the selected WAV in the same job. Check final_wav. Keep the server running."""
        return safety.preview_write(tool="ost_automix", params=plan.model_dump()) or submit(
            [plan], "automix", plan.timeout
        )

    @mcp.tool(annotations=WRITE)
    def fl_ost_master(plan: finish.Master) -> dict:
        """Master a rendered WAV, FLAC or AIFF to a fresh 24-bit WAV via FFmpeg.
        Optional parametric EQ, width, compression and limiting are off by default.
        Recheck duration, true peak and LUFS. Check target_met even when ok.
        This processes audio outside the FLP. Avoid mastering adaptive stems separately."""
        return safety.preview_write(tool="ost_master", params=plan.model_dump()) or finish.master(
            plan, project.new_folder("master")
        )

    @mcp.tool(annotations=WRITE)
    def fl_ost_loop(plan: finish.Loop) -> dict:
        """Extract frame-aligned constant-tempo WAV loops and optional intros, applying
        one shared peak trim across stems. Use cut for exact cuts, crossfade for a
        continuing performance or wrap_tail for a decaying effects tail. Non-cut modes
        require post_ms of recorded audio after the loop. Check seams and the summed mix."""
        return safety.preview_write(tool="ost_loop", params=plan.model_dump()) or finish.loop(
            plan, project.new_folder("loop")
        )

    @mcp.tool(annotations=READ)
    def fl_ost_status(job: str = "", detail: bool | None = None) -> dict:
        """List engines and job IDs, or poll one job. Use detail=false for a summary,
        true for full measurements. Compact profile defaults to a summary."""
        with _lock:
            if job:
                if job in _jobs and (detail is False or (detail is None and ost_claude.compact())):
                    return ost_claude.job_summary(_jobs[job]["report"])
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
                "profile": "compact" if ost_claude.compact() else "full",
                "fl_executable": exe,
                "ffmpeg": bool(shutil.which("ffmpeg")),
                "builtin_voices": list(sound.VOICES),
                "vst3_aliases": sorted(sound.plugins()),
                "factory_aliases": list(project.FACTORY),
                "python": sys.version.split()[0],
                "jobs": {k: v["report"]["state"] for k, v in _jobs.items()},
            }

    @mcp.tool(annotations=READ)
    def fl_ost_read(
        template: str,
        section: studio.Section,
        offset: Annotated[int, Field(ge=0)] = 0,
        limit: Annotated[int, Field(ge=1, le=256)] | None = None,
        channel: Annotated[int, Field(ge=0)] | None = None,
        pattern: Annotated[int, Field(ge=1)] | None = None,
        arrangement: Annotated[int, Field(ge=0)] | None = None,
        insert: Annotated[int, Field(ge=0)] | None = None,
    ) -> dict:
        """Read one page of a saved FLP or factory alias. Includes revision and original
        indices for fl_ost_edit. Follow next_offset until null. Channel, insert, slot and
        arrangement from 0. Pattern and Playlist track from 1. Raw note pan 0..128.
        Positions and lengths are ticks with beat equivalents. No unsaved live edits."""
        return studio.page(
            template,
            section,
            offset,
            limit or (12 if ost_claude.compact() else 64),
            channel,
            pattern,
            arrangement,
            insert,
        )

    @mcp.tool(annotations=WRITE)
    def fl_ost_edit(
        plan: studio.Edit,
        render: bool = False,
        timeout: Annotated[int, Field(ge=10, le=1800)] = 120,
        minimum_seconds: Annotated[float, Field(gt=0, le=1800)] | None = None,
    ) -> dict:
        """Edit a NEW copy at the revision returned by fl_ost_read. Batch note edits,
        clip moves/duplicates/deletes, channel replacements, mixer effects, tempo and
        new FL 2024/25 automation lanes. Use beats. Bank FLPs must be trusted.
        Optional native Windows render launches FL and the project's plugins."""
        if minimum_seconds is not None and not render:
            raise ValueError("minimum_seconds requires render=true")
        preview = safety.preview_write(
            tool="ost_edit", params={"plan": plan.model_dump(), "render": render}
        )
        if preview:
            return preview
        result = studio.edit(plan, project.new_folder("edited"))
        if render:
            try:
                result["render"] = audio.render(result["project"], timeout, minimum_seconds)
            except (OSError, RuntimeError, ValueError) as exc:
                result["render"] = {"ok": False, "error": str(exc)}
            result["ok"] = result["render"]["ok"]
        return result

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
    def fl_ost_import_midi(
        path: str,
        template: str = "basic",
        mapping: dict[int, int | Instrument] | None = None,
        title: str = "Imported",
        first_pattern: Annotated[int, Field(ge=1, le=999)] = 1,
        first_track: Annotated[int, Field(ge=1, le=500)] = 1,
        replace_playlist: bool = False,
        sustain: bool = False,
        flatten_bpm: Annotated[float, Field(ge=20, le=500)] | None = None,
        controls: Annotated[list[performance.Control], Field(max_length=32)] | None = None,
    ) -> dict:
        """Inspect MIDI without mapping, or build an editable FLP copy.
        Map each zero-based MIDI channel to an existing rack ID or a trusted bank
        instrument. One new pattern and Playlist track per channel. Opt into pedal
        sustain, flatten tempo changes to a fixed BPM preserving seconds, or map
        pitch wheel and CC1/7/10/11 to automation on separate tracks. Check pitch
        range on the target instrument. One constant MIDI time signature can transfer."""
        src = project.source(path, (".mid", ".midi"))
        notes, duration, bpm, events, metadata = performance.midi_data(src, sustain, flatten_bpm)
        parts = [project.Part(pattern=1, channel=ch, notes=notes[ch]) for ch in sorted(notes)]
        summary = {
            **metadata,
            "bpm": bpm,
            "beats": duration,
            "channels": [
                {
                    "midi": p.channel,
                    "notes": len(p.notes),
                    "low": min(x[0] for x in p.notes),
                    "high": max(x[0] for x in p.notes),
                }
                for p in parts
            ],
            "omitted": "Unmapped controllers, track names, program and meter changes",
            "sustain": sustain,
        }
        if mapping is None:
            if controls:
                raise ValueError("Supply mapping to write controller automation.")
            return summary
        if len(metadata["meters"]) > 1:
            raise ValueError(
                "Changing MIDI time signatures require separate constant-meter sections."
            )
        if set(mapping) != {p.channel for p in parts}:
            raise ValueError("Map every MIDI channel exactly once. Inspect without mapping first.")
        preview = safety.preview_write(
            tool="ost_import_midi",
            params={
                **summary,
                "mapping": {
                    str(k): v.model_dump() if isinstance(v, Instrument) else v
                    for k, v in mapping.items()
                },
                "controls": [c.model_dump() for c in controls or []],
                "template": template,
                "replace_playlist": replace_playlist,
            },
        )
        if preview:
            return preview
        original = project.read(project.source(template))
        if original.playlist and not replace_playlist:
            raise ValueError("Use an empty Playlist or request replace_playlist on the new copy.")
        instruments = []
        clips = []
        writes = []
        for n, part in enumerate(parts):
            entry = mapping[part.channel]
            if isinstance(entry, Instrument):
                rack = len(original.channels) + len(instruments)
                instruments.append(entry)
            else:
                rack = entry
                if not any(c.index == rack and c.kind in (0, 2) for c in original.channels):
                    raise ValueError("Choose an existing instrument or a bank entry.")
            pat = first_pattern + n
            writes.append(project.Part(channel=rack, pattern=pat, notes=part.notes))
            clips.append(Placement(pattern=pat, track=first_track + n, start=0, length=duration))
            summary["channels"][n].update(rack=rack, pattern=pat, track=first_track + n)
        lanes = []
        tracks = {x.track for x in clips}
        rack_by_midi = {x["midi"]: x["rack"] for x in summary["channels"]}
        for control in controls or []:
            if control.track in tracks or control.midi not in rack_by_midi:
                raise ValueError(
                    "Use a mapped MIDI channel and a separate, free Playlist track per control."
                )
            rack = rack_by_midi[control.midi]
            if list(rack_by_midi.values()).count(rack) > 1:
                raise ValueError("A controller needs a dedicated instrument channel.")
            tracks.add(control.track)
            lanes.append(
                control.lane(events[control.midi, control.source], rack, duration, original.ppq)
            )
        song = Cue(
            title=title,
            template=template,
            bpm=bpm,
            meter=metadata["meters"][0] if metadata["meters"] else None,
            parts=writes,
            clips=clips,
            instruments=instruments,
            replace_playlist=replace_playlist,
        )
        result = project.build(song, project.new_folder("midi"))
        if lanes:
            path = result["project"]
            rev = studio.page(path, "channels", limit=1)["revision"]
            edited = studio.edit(
                studio.Edit(template=path, revision=rev, automation=lanes),
                project.new_folder("expression"),
            )
            result.update(
                project=edited["project"],
                revision=edited["revision"],
                automation_clips=len(lanes),
                total_clips=result["total_clips"] + len(lanes),
            )
            summary["controls"] = [x.model_dump() for x in controls]
        result["import"] = summary
        return result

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
        project_path: str,
        timeout: Annotated[int, Field(ge=10, le=1800)] = 120,
        minimum_seconds: Annotated[float, Field(gt=0, le=1800)] | None = None,
    ) -> dict:
        """Windows FL64 single-project render to an isolated WAV. Only trusted saved FLPs.
        Check ok and metrics. Launching a project can load installed third-party plugins."""
        return safety.preview_write(
            tool="ost_render", params={"project": project_path}
        ) or audio.render(project_path, timeout, minimum_seconds)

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
    def fl_ost_stems(
        template: str,
        revision: str,
        groups: Annotated[list[studio.Stem], Field(min_length=1, max_length=32)],
        timeout: Annotated[int, Field(ge=10, le=1800)] = 180,
    ) -> dict:
        """Queue native Windows FL64 channel-group WAVs from a trusted saved song.
        Pass fl_ost_read revision and groups of active rack channel IDs. For each copy
        mute other sound sources, preserving routing, automation and master FX. Shared
        effects and sidechains may sound different in isolation. Poll fl_ost_status."""
        preview = safety.preview_write(
            tool="ost_stems",
            params={"template": template, "groups": [g.model_dump() for g in groups]},
        )
        if preview:
            return preview
        paths = studio.stem_projects(template, revision, groups, project.new_folder("isolated"))
        return submit(paths, "stems", timeout)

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
