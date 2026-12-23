"""Catalog tools. The only live data source is the FL controller."""

from __future__ import annotations

from typing import Annotated, Literal

from fastmcp import FastMCP
from pydantic import Field

from .. import protocol, safety
from ..connection import get_bridge
from ..music.catalog import CHAINS, PROFILES, identify, key, plan

Index = Annotated[int, Field(ge=0)]
Slot = Annotated[int, Field(ge=-1, le=9)]


def page(bridge, track, slot, start=0):
    reply = bridge.call(
        protocol.CMD_PLUGIN_GET_PARAMS,
        {"track": track, "slot": slot, "start": start, "catalog": True},
    )
    if reply.get("ok") is False or not reply.get("plugin"):
        raise ValueError(reply.get("error") or "FL did not identify this plugin.")
    return reply


def inspect_controls(bridge, track, slot, query="", start=0, limit=30):
    """Follow sparse VST pages. Return a continuation instead of dropping hits."""
    items = []
    first = page(bridge, track, slot, start)
    label = first["plugin"]
    profile = identify(label)
    terms = query.casefold().split()
    current = first
    for _ in range(500):
        if current["plugin"] != label:
            raise ValueError("Plugin changed during inspection.")
        for control in current["params"]:
            if all(t in control["name"].casefold() for t in terms):
                items.append(control)
                if len(items) == limit:
                    break
        if len(items) == limit:
            nxt = items[-1]["i"] + 1
            if nxt >= first["total"]:
                nxt = None
            break
        nxt = current.get("next_start")
        if nxt is None:
            break
        if nxt <= start:
            raise ValueError("FL returned a repeated page.")
        start = nxt
        current = page(bridge, track, slot, start)
    else:
        raise ValueError("Too many FL parameter pages.")
    return {
        "track": track,
        "slot": slot,
        "plugin": label,
        "profile": profile.describe() if profile else None,
        "guard_supported": first.get("catalog_guard") is True,
        "controls": items,
        "next_start": nxt,
    }


def change(bridge, track, slot, plugin, index, name, value):
    """Re-check before writing. Keep the same identity guard on retries and undo."""
    profile = identify(plugin)
    if profile is None or profile.instrument != (slot == -1):
        raise ValueError("Unknown plugin or wrong target type. Inspect the loaded instance.")
    guarded = safety.guard_project(bridge)
    live = page(guarded, track, slot, index)
    if live.get("catalog_guard") is not True:
        raise ValueError("Install the fork's controller using setup and restart FL Studio.")
    if (
        live["plugin"] != plugin
        or not name.strip()
        or not any(c["i"] == index and c["name"] == name for c in live["params"])
    ):
        raise ValueError("Plugin or control changed. Inspect the slot again.")
    address = {
        "track": track,
        "slot": slot,
        "param": index,
        "expected_plugin": plugin,
        "expected_name": name,
    }
    cmd = protocol.CMD_PLUGIN_SET_PARAM
    result = safety.safe_write(
        guarded,
        tool="catalog_set_param",
        scope=f"plugin_param:{track}:{slot}:{index}",
        command=cmd,
        params=dict(address, value=value),
        build_restore=lambda before: {"command": cmd, "params": dict(address, value=before["v"])},
        verify_value=("v", value, 0.0001),
        verify_attempts=1,
        verify_delay=0.4,
    )
    if result.get("verified") is False:
        result.update(ok=False, hint="Check after for FL's actual value. It may have snapped.")
    return result


def register(mcp: FastMCP) -> None:
    read = {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False}

    @mcp.tool(annotations=read)
    def fl_plugin_catalog(
        query: str = "",
        kind: Literal["all", "instrument", "effect"] = "all",
    ) -> dict:
        """Browse curated names and roles offline. No installation or license check."""
        found = [
            p.describe()
            for p in PROFILES
            if (kind == "all" or p.instrument == (kind == "instrument"))
            and (identify(query) == p or key(query) in key(p.name) or key(query) in key(p.role))
        ]
        return {"source": "curated", "count": len(found), "plugins": found}

    @mcp.tool(annotations=read)
    def fl_list_chains() -> dict:
        """List available signal chains, in suggested order, without contacting FL."""
        return {k: [identify(n).name for n in names] for k, names in CHAINS.items()}

    @mcp.tool(annotations=read)
    def fl_setup_chain(
        chain_type: str,
        track: Index | None = None,
        channel: Index | None = None,
    ) -> dict:
        """Plan without loading or writing. Optionally check a mixer track and/or
        Channel Rack index in FL. Omit both for offline planning. Use fl_list_chains first."""
        chain = chain_type.strip().lower().replace(" ", "_").replace("-", "_")
        if chain not in CHAINS or (track is None and channel is None):
            return plan(chain)
        bridge = get_bridge()
        slots = []
        generator = None
        if track is not None:
            reply = bridge.call(protocol.CMD_PLUGIN_LIST, {"track": track})
            if "slots" not in reply:
                raise ValueError(reply.get("error") or "Could not read mixer slots.")
            slots = reply["slots"]
        if channel is not None and any(identify(n).instrument for n in CHAINS[chain]):
            generator = page(bridge, channel, -1)["plugin"]
        return plan(chain, track=track, channel=channel, slots=slots, generator=generator)

    @mcp.tool(annotations=read)
    def fl_catalog_inspect(
        track: Index,
        slot: Slot,
        query: str = "",
        start: Index = 0,
        limit: Annotated[int, Field(ge=1, le=100)] = 30,
    ) -> dict:
        """Read real FL control names, indices and values. Slot -1 means track is
        the channel index, slots 0..9 are mixer effects. Use next_start for more."""
        return inspect_controls(get_bridge(), track, slot, query, start, limit)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True})
    def fl_catalog_set_param(
        track: Index,
        slot: Slot,
        plugin: str,
        index: Index,
        name: str,
        value: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)],
    ) -> dict:
        """Change one catalog control. Copy the exact plugin, index (i) and name
        from fl_catalog_inspect. Value is normalized 0..1. Check verified and after.
        Supports dry-run and fl_rollback_last_change."""
        return change(get_bridge(), track, slot, plugin, index, name, value)
