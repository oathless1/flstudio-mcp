"""FastMCP entry point for the FL Studio MCP server.

Run with::

    python -m fl_studio_mcp.server

or, after ``pip install -e .``, with::

    fl-studio-mcp

One-time setup, connection check and client entry::

    fl-studio-mcp setup
    fl-studio-mcp doctor
    fl-studio-mcp connect

To see what MIDI ports the host OS exposes::

    fl-studio-mcp --list-ports
"""

from __future__ import annotations

import logging
import os
import sys

from fastmcp import FastMCP

from . import __version__
from .connection import list_ports
from .protocol import port_from_fl_name, port_to_fl_name
from .tools import arrange as arrange_tools
from .tools import audio as audio_tools
from .tools import bulk as bulk_tools
from .tools import chains as chains_tools
from .tools import color as color_tools
from .tools import compose as compose_tools
from .tools import drums as drums_tools
from .tools import export as export_tools
from .tools import mix_doctor as mix_doctor_tools
from .tools import mixing as mixing_tools
from .tools import ost as ost_tools
from .tools import ost_claude
from .tools import phase1 as phase1_tools
from .tools import pattern as pattern_tools
from .tools import pianoroll as pianoroll_tools
from .tools import plugin as plugin_tools
from .tools import preset as preset_tools
from .tools import probe as probe_tools
from .tools import resources as resource_defs
from .tools import routing as routing_tools
from .tools import steps as steps_tools
from .tools import transport as transport_tools
from .tools import undo as undo_tools
from .tools import visual as visual_tools


from .tools import capabilities as capabilities_tools
from .tools import loader as loader_tools
from .tools import playlist as playlist_tools
from .tools import vst as vst_tools

logger = logging.getLogger("fl_studio_mcp")


SERVER_INSTRUCTIONS = """\
FL Studio MCP server -- control FL Studio from an AI assistant.

CATALOG
  Use fl_plugin_catalog, fl_list_chains and fl_setup_chain without addresses
  offline. Catalog entries are suggestions, never proof of installation.
  For a live target call fl_catalog_inspect. Use fl_catalog_set_param with
  the returned plugin, index and exact control label. Never guess parameter
  indices, copy settings between versions or claim an unverified change.

GAME MUSIC
  Use FL Studio factory instruments, samples and effects by default. Other sounds require
  an explicit user request. Standalone voices are substitutes.
  Start with fl_ost_status. Offline OST tools work without a MIDI connection.
  Use fl_ost_inspect and fl_ost_build for saved-project Playlist placement,
  donor instruments and automation. Use fl_ost_render for trusted saved FLPs,
  fl_ost_bounce for standalone voices, and fl_ost_batch for queues.
  Measure actual audio with fl_ost_analyze. For a requested live mix check,
  use fl_ost_listen during playback. Never infer hearing from meters alone.
  Do not use a project or plugin from an untrusted source.

CONNECTION
  Call fl_ping before live requests. It returns a `status` code and a `next` step. If the
  status is not READY, tell the user that one step; do not retry other tools.
  One-time setup for the user is `fl-studio-mcp setup` in a terminal, then
  opening FL Studio. `fl-studio-mcp doctor` re-checks at any time.

LIMITS YOU SHOULD KNOW ABOUT (these are FL API limitations, not server bugs)
  - The live MIDI API cannot insert plugins, place clips or render audio.
    Use the saved-project tools above for those tasks.
  - Patterns: fl_arrange_new_pattern names and selects the next EMPTY
    pattern, fl_arrange_clone_pattern copies one. Patterns cannot be deleted.
  - FL refuses every write while a dialog is open (the welcome screen
    counts). The error says FL_BUSY; ask the user to close it.

When the user asks for something outside these limits, explain the limit
clearly rather than retrying.
"""


def build_server() -> FastMCP:
    mcp = FastMCP(
        name="fl-studio-mcp",
        version=__version__,
        instructions=ost_claude.COMPACT_HELP if ost_claude.compact() else SERVER_INSTRUCTIONS,
    )
    ost_claude.register(mcp)
    if ost_claude.compact():
        ost_tools.register(mcp)
        mcp.enable(names=ost_claude.COMPACT, only=True)
        return mcp
    transport_tools.register(mcp)
    phase1_tools.register(mcp)      # project/mixer/channel read+write + safety
    from .tools import studio_live
    studio_live.register(mcp)
    pianoroll_tools.register(mcp)   # Phase 2: write notes into the piano roll
    plugin_tools.register(mcp)      # Phase 1B: plugin param read/write (name or index)
    mixing_tools.register(mcp)      # Slice B: high-level EQ mixing intents
    routing_tools.register(mcp)     # Routing/cleanup Slice 1: read-only
    bulk_tools.register(mcp)        # Bulk mute/solo: server-side group orchestration
    color_tools.register(mcp)       # Track/channel coloring: name/hex -> FL RGB, one rollback unit
    arrange_tools.register(mcp)     # Arrangement Slice 1: pattern create/clone + markers
    resource_defs.register(mcp)     # MCP resources: fl://status, fl://project, ...
    audio_tools.register(mcp)       # Integration 2/3: audio analysis (tempo/key)
    compose_tools.register(mcp)     # Raga/scale composer: write Claude notes via the bridge
    chains_tools.register(mcp)      # Genre chain setup: map recipes to existing plugins
    ost_tools.register(mcp)
    export_tools.register(mcp)      # MIDI export: arrangement spec -> type-1 .mid on disk
    mix_doctor_tools.register(mcp)  # Mix Doctor: diagnose whole mix + gated apply-fixes
    steps_tools.register(mcp)       # Step sequencer: read/write drum steps (safety layer)
    drums_tools.register(mcp)       # Drums to MIDI, optionally into the step sequencer
    pattern_tools.register(mcp)     # E-2: pattern list/select/rename/get_length
    preset_tools.register(mcp)      # E-5: plugin preset info/next/prev
    probe_tools.register(mcp)       # E-5: fl_api_probe (module name listing)
    undo_tools.register(mcp)        # E-5: fl_undo (outside the safety layer)
    capabilities_tools.register(mcp)
    loader_tools.register(mcp)
    playlist_tools.register(mcp)
    vst_tools.register(mcp)
    visual_tools.register(mcp)      # E-3: fl_screenshot (agent debugging)
    return mcp


def _print_ports() -> int:
    ports = list_ports()
    expected_out = port_to_fl_name()
    expected_in = port_from_fl_name()
    print("Expected port names (override via FLSTUDIO_MCP_PORT_TO_FL / _FROM_FL):")
    print("  server output (commands -> FL):  %r" % expected_out)
    print("  server input  (responses <- FL): %r" % expected_in)
    print()
    print("MIDI output ports visible to this Python process:")
    for name in ports["outputs"]:
        marker = "  -> " if expected_out.lower() in name.lower() else "     "
        print(marker + repr(name))
    print()
    print("MIDI input ports visible to this Python process:")
    for name in ports["inputs"]:
        marker = "  <- " if expected_in.lower() in name.lower() else "     "
        print(marker + repr(name))
    return 0


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("FLSTUDIO_MCP_LOG", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if "--list-ports" in sys.argv:
        sys.exit(_print_ports())
    if "--version" in sys.argv:
        print(__version__)
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] in ("setup", "doctor", "connect"):
        from . import setup_cli
        sys.exit(setup_cli.run(sys.argv[1:]))

    logger.info(
        "fl-studio-mcp %s; ports: out=%r, in=%r",
        __version__, port_to_fl_name(), port_from_fl_name(),
    )
    server = build_server()
    server.run()  # stdio transport by default


if __name__ == "__main__":
    main()
