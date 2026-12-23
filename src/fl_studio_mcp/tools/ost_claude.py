"""A small production surface for visual review, bar previews, checkpoints and sounds."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Annotated, Literal

from fastmcp import FastMCP
from pydantic import Field

from .. import safety
from ..music import catalog
from ..music import ost_bars as bars
from ..music import ost_project as fp
from ..music import ost_review as charts
from ..music import ost_sound as sound
from ..music import ost_versions as backup
from ..music import studio_edit as ed

WRITE = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False}
COMPACT = {
    f"fl_ost_{name}"
    for name in (
        "status",
        "read",
        "edit",
        "build",
        "perform",
        "import_midi",
        "render",
        "loop",
        "automix",
        "cancel",
        "stems",
        "preview",
        "review",
        "versions",
        "instruments",
    )
}
COMPACT_HELP = """Use fl_ost_status, then fl_ost_read on saved FLPs. Compact covers project
copies and renders. No live control. Pass the latest revision, checkpoint with fl_ost_versions
and prefer a short bar preview before a full FL render. Review reports are observations.
Use only FL Studio factory instruments, samples and effects unless the user opts in.
Use native previews and fl_ost_loop for aligned exports. Check the installed handbook.
Only load trusted projects and plugins. Switch FLSTUDIO_MCP_PROFILE to full and restart
for additional tools."""


def compact():
    return os.getenv("FLSTUDIO_MCP_PROFILE", "full").strip().lower() == "compact"


def job_summary(report):
    keys = (
        "job",
        "state",
        "current",
        "completed",
        "total",
        "max_renders",
        "failed",
        "ok",
        "manifest",
        "target_met",
        "balance_met",
        "reason",
        "final_wav",
        "error",
        "folder",
    )
    result = {key: report[key] for key in keys if key in report}
    if "selected" in report:
        choice = report["selected"]
        result["selected"] = {k: choice[k] for k in ("project", "revision", "wav")}
        result["selected"].update(
            {k: choice["metrics"].get(k) for k in ("integrated_lufs", "true_peak_dbtp")}
        )
    if "master" in report:
        result["master_target_met"] = report["master"].get("target_met")
    if report.get("results"):
        result["files"] = [
            {
                "wav": r["render"].get("wav"),
                "ok": r["ok"],
                "stem": r.get("stem"),
                "error": r.get("error") or r["render"].get("error"),
            }
            for r in report["results"]
            if "render" in r
        ][:8]
    for r in (report.get("renders") or report.get("results") or [])[-1:]:
        last = r.get("render", r)
        if "pid" in last:
            result["pid"] = last["pid"]
    result["details"] = "Pass detail=true for all measurements and paths."
    return result


# Catalog provenance is distinct from actual project state. No plugin file discovery.
VOICES = {
    "piano": "Synthesized hammered attack and fading harmonics. Sketch melodies and harmony.",
    "glass": "Bright bell attack with a ringing decay. Sparse highlights.",
    "pluck": "Short pitched attack. Ostinatos and broken chords.",
    "bass": "Rounded low synth. Simple bass lines.",
    "strings": "Detuned sustained ensemble approximation. Long backing chords.",
    "pad": "Soft slow stereo-friendly sustain. Harmonic bed.",
    "lead": "Focused upper-register synth. Melodies.",
    "drums": "Synthetic kick, snare and hats. Rhythm sketches.",
    "organ": "Steady sustained harmonics. Held chords and countermelodies.",
}
GUIDE = {
    "FabFilter One": "Subtractive synth. Simple leads and bass lines.",
    "FabFilter Twin 3": "Layered synthesizer. Moving pads, leads and bass.",
    "Ample Metal Hellrazer": "Extended-range electric guitar. Low riffs and palm-muted rhythms.",
    "Ample Metal R": "Electric guitar. Riffs, power chords and melodic lines.",
    "Superior Drummer 3": "Sampled acoustic drums. Kit and room depend on the loaded library.",
    "SRX ORCHESTRA": "Orchestral patches. Check the selected string, wind or brass patch.",
    "Wave Traveller": "Image-Line sample playback with time manipulation. Texture and transitions.",
    "FL Studio VSTi": "Nested FL Studio host. Sound depends on the inner project.",
    "FL Studio VSTi (multi)": "Multi-output FL Studio host. Sound depends on the inner project.",
    "DirectWave": "Image-Line sampler. Verify the specific instrument bank.",
    "FPC": "Image-Line drum pads. Confirm the kit and note map.",
    "MiniSynth": "Image-Line synthesizer. Check the loaded patch.",
    "Sampler": "Image-Line sample player. Check the referenced audio.",
}


def handbook(template, source, query, offset, limit):
    items = []
    inventory = os.getenv("FLSTUDIO_MCP_INSTRUMENTS")
    if source == "direct" or (source == "all" and not inventory):
        items.extend(dict(name=n, origin="standalone", sound=VOICES[n]) for n in sound.VOICES)
    if inventory and source in ("all", "catalog"):
        local = json.loads(Path(inventory).read_text(encoding="utf-8"))
        items.extend(row for row in local if source == "catalog" or row["origin"] == "FL Studio")
    elif source in ("all", "catalog"):
        for profile in catalog.PROFILES:
            if not profile.instrument:
                continue
            items.append(
                dict(
                    name=profile.name,
                    origin="Image-Line"
                    if profile.name.startswith(("FL Studio", "Wave Traveller"))
                    else "third-party",
                    sound=GUIDE.get(profile.name, profile.role),
                    evidence="catalog only",
                )
            )
    if source in ("all", "project") and template:
        p, _, _, rows = ed._snapshot(fp.source(template))
        rack = ed._rack(rows)
        for ch in p.channels:
            if ch.kind not in (0, 2):
                continue
            name = fp.instrument_name(ch)
            profile = catalog.identify(name)
            label = profile.name if profile else name
            hint = GUIDE.get(label, "Uncharacterized instrument. Check the patch.")
            if label == "DirectWave" and ch.index in rack:
                lo, hi = rack[ch.index]
                state = dict(rows[lo:hi]).get(213, b"")
                if b"Close Grand" in state:
                    hint = "Close Grand piano. Acoustic piano melody and chords."
                elif b"Rhodes" in state:
                    hint = "Rhodes electric piano. Rounded attack."
            items.append(
                dict(
                    channel=ch.index,
                    name=name,
                    label=ch.name,
                    origin="saved rack",
                    sound=hint,
                    evidence="saved FLP, playback unverified",
                )
            )
    elif source == "project":
        raise ValueError("Provide a trusted template or factory alias.")
    if query:
        items = [
            x for x in items if query.casefold() in " ".join(str(v) for v in x.values()).casefold()
        ]
    return dict(
        total=len(items),
        items=items[offset : offset + limit],
        next_offset=offset + limit if len(items) > offset + limit else None,
        note=(
            "Local inventory. Stock by default. Use catalog for all. Licenses unverified."
            if inventory and source in ("all", "catalog")
            else "Direct voices are standalone. Catalog entries do not prove installation."
            " No scans."
        ),
    )


def register(mcp: FastMCP):
    @mcp.tool(annotations=WRITE)
    def fl_ost_preview(plan: bars.Preview) -> dict:
        """Export 1–16 bars to WAV. Native launches FL on a trusted, shortened pattern
        Playlist copy with revision. Audio seeks an existing aligned render, preserving
        automation and effects. Sketch uses substitute voices (default piano).
        Beat 1 of bar 1 is the song start. Constant meter and tempo only."""
        return safety.preview_write(tool="ost_preview", params=plan.model_dump()) or bars.preview(
            plan, fp.new_folder("preview")
        )

    @mcp.tool(annotations=WRITE, output_schema=None)
    def fl_ost_review(plan: charts.Review):
        """Make a local PNG and short report of saved FLP notes and/or a rendered audio
        window. FLP and WAV must align. Includes estimated key, possible close intervals
        and rests by bar, quiet audio, waveform, spectrum and optional reference differences.
        Set inline=true to send the image to the client. Constant meter and BPM only."""
        from fastmcp.tools import ToolResult
        from mcp.types import ImageContent, TextContent

        report = safety.preview_write(tool="ost_review", params=plan.model_dump()) or charts.review(
            plan, fp.new_folder("review")
        )
        content = [
            TextContent(
                type="text", text=json.dumps(report, ensure_ascii=False, separators=(",", ":"))
            )
        ]
        if plan.inline and report.get("image"):
            content.append(
                ImageContent(
                    type="image",
                    data=base64.b64encode(Path(report["image"]).read_bytes()).decode("ascii"),
                    mimeType="image/png",
                )
            )
        return ToolResult(content=content, structured_content=report)

    @mcp.tool(annotations=WRITE)
    def fl_ost_versions(plan: backup.Version) -> dict:
        """Save a named FLP checkpoint with song, title, template and revision. List by
        song, compare checkpoint against other ID or template + revision, or restore
        checkpoint to a NEW copy. No external samples or plugin licenses are backed up."""
        if plan.action in ("save", "restore"):
            preview = safety.preview_write(tool="ost_versions", params=plan.model_dump())
            if preview:
                return preview
        return backup.versions(plan)

    @mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False})
    def fl_ost_instruments(
        template: str | None = None,
        source: Literal["all", "project", "catalog", "direct"] = "all",
        query: str = "",
        offset: Annotated[int, Field(ge=0)] = 0,
        limit: Annotated[int, Field(ge=1, le=40)] = 12,
    ) -> dict:
        """Search by sound or instrument. Prefer source=project with an explicit FLP or
        factory alias for evidence of rack channels. Direct voices belong to the standalone
        engine. Catalog describes possible sounds only. No scans or plugin loading."""
        return handbook(template, source, query, offset, limit)
