"""Bounded readback and verified live FL commands. Requires the updated controller."""

from __future__ import annotations

from typing import Annotated, Literal

from fastmcp import FastMCP
from pydantic import Field

from .. import safety
from ..connection import get_bridge

Read = {"readOnlyHint": True, "idempotentHint": True}
Write = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True}
Index = Annotated[int, Field(ge=0)]


def _checked(info):
    if info.get("ok") is not True:
        raise ValueError(info.get("error", "Update the FLStudioMCP controller and reload FL."))
    return info


def rack_change(channel, global_index, field, value):
    params = {"channel": channel, "global_index": global_index, field: value}

    def restore(before):
        if _checked(before).get("global_index") != global_index or before.get(field) is None:
            raise ValueError("Rack channel changed. Run fl_live_overview again.")
        if field == "target" and before[field] < 0:
            raise ValueError("Cannot restore this unassigned mixer target.")
        return {"command": "rack_set", "params": {**params, field: before[field]}}

    result = safety.safe_write(
        get_bridge(),
        tool="rack_" + field,
        scope=f"rack:{channel}",
        command="rack_set",
        params=params,
        build_restore=restore,
        verify_state=(field, value),
    )
    if not result.get("dry_run") and result.get("after", {}).get("global_index") != global_index:
        result.update(
            ok=False,
            verified=False,
            error="Rack changed during readback. Inspect before continuing.",
        )
    return result


def register(mcp: FastMCP):
    @mcp.tool(annotations=Read)
    def fl_live_overview(
        start: Index = 0,
        limit: Annotated[int, Field(ge=1, le=32)] = 8,
        steps: Annotated[int, Field(ge=0, le=64)] = 0,
        include_effects: bool = True,
    ) -> dict:
        """Read current FL project, mode, pattern, visible rack group, generators, insert
        assignments and their effects. Optional steps reads the current step sequencer,
        not arbitrary piano roll notes. For exact saved notes and clips use fl_ost_read."""
        bridge = safety.guard_project(get_bridge())
        state = bridge.call("get_project_state")
        number = state["pattern_number"]
        bridge.pattern = number
        info = _checked(bridge.call("live_info"))
        end = min(start + limit, state["channel_count"])
        channels = []
        inserts = {}
        for i in range(start, end):
            c = _checked(bridge.call("rack_info", {"channel": i}))
            mix = bridge.call("channel_get", {"index": i})
            if mix.get("name") != c["name"]:
                raise ValueError("Channel changed during inspection")
            c.update({k: mix.get(k) for k in ("vol_norm", "pan", "mute", "solo")})
            if steps:
                c["steps_on"] = bridge.call("channel_get_grid", {"channel": i, "length": steps})[
                    "steps"
                ]
            target = c["target"]
            if include_effects and target is not None and target >= 0 and target not in inserts:
                inserts[target] = bridge.call("plugin_list", {"track": target})["slots"]
            channels.append(c)
        last = bridge.call("get_project_state")
        if last["channel_count"] != state["channel_count"] or last["pattern_number"] != number:
            raise ValueError("Rack or pattern changed while reading. Refresh.")
        return {
            "project": state,
            "session": info,
            "channels": channels,
            "effects_by_insert": inserts,
            "next_start": end if end < state["channel_count"] else None,
            "scope": "Visible rack group. Step grid is not polyphonic note readback.",
        }

    @mcp.tool(annotations=Write)
    def fl_set_channel_route(channel: Index, global_index: Index, insert: Index) -> dict:
        """Route a live rack channel to a mixer insert (0 master). Supply both channel
        and global_index from fl_live_overview to avoid changes across rack filters."""
        return rack_change(channel, global_index, "target", insert)

    @mcp.tool(annotations=Write)
    def fl_set_channel_name(
        channel: Index,
        global_index: Index,
        name: Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[^\x00-\x1f]+$")],
    ) -> dict:
        """Rename a live channel using its channel and global_index from fl_live_overview."""
        return rack_change(channel, global_index, "name", name)

    @mcp.tool(annotations=Write)
    def fl_set_transport_mode(mode: Literal["pattern", "song"]) -> dict:
        """Choose pattern or song playback explicitly. Refuses during recording."""

        def restore(b):
            if _checked(b).get("mode") not in ("pattern", "song"):
                raise ValueError("Transport mode unavailable")
            return {"command": "mode_set", "params": {"mode": b["mode"]}}

        return safety.safe_write(
            get_bridge(),
            tool="mode_set",
            scope="mode",
            command="mode_set",
            params={"mode": mode},
            build_restore=restore,
            verify_state=("mode", mode),
        )

    @mcp.tool(annotations=Write)
    def fl_set_pattern_length(
        index: Annotated[int, Field(ge=1)], beats: Annotated[int, Field(ge=1, le=1024)]
    ) -> dict:
        """Set a live pattern's length in whole beats (MIDI scripting API 39+).
        Read back and keep the previous beat length for undo."""

        def restore(b):
            old = _checked(b).get("length_beats")
            if old is None or int(old) != old or not 1 <= old <= 1024:
                raise ValueError("Existing length cannot be restored exactly")
            return {"command": "pattern_set_length", "params": {"index": index, "beats": int(old)}}

        return safety.safe_write(
            get_bridge(),
            tool="pattern_set_length",
            scope=f"pattern:{index}",
            command="pattern_set_length",
            params={"index": index, "beats": beats},
            build_restore=restore,
            verify_state=("length_beats", beats),
        )
