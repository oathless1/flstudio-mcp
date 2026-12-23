# FL Studio OST for Claude Code

This fork includes the FL Studio MCP, an OST production skill and 128 tools for live control, saved projects, batch scoring, monitoring and audio delivery. Based on [Rosa Synthesiz’s FL Studio MCP](https://github.com/rosasynthesiz/flstudio-mcp).

The [cue review guide](skills/fl-studio-mcp/references/review.md) covers instrument selection, bar previews, visual feedback, checkpoints and the optional 15-tool compact profile.

## Install

```text
/plugin install fl-studio-ost --marketplace oathless1/flstudio-mcp
```

Install [uv](https://docs.astral.sh/uv/) on PATH. The plugin requests an isolated Python 3.12 environment with locked packages. The first run may download Python and prebuilt wheels. FFmpeg enables loudness readings, game format conversion and short audio previews.

Ask Claude to run `fl_ost_status`. Try a [short offline test](skills/fl-studio-mcp/references/cues.md) with the direct renderer or [edit and render a saved FLP](skills/fl-studio-mcp/references/studio.md). For live MIDI controls follow the [FL controller setup](https://github.com/oathless1/flstudio-mcp/blob/main/docs/guide.md#setup). Windows process loopback uses shared audio. Test native renders before queueing work. Only load trusted projects and plugins.

Read the [production guide](https://github.com/oathless1/flstudio-mcp/blob/main/docs/guide.md) for output folders, privacy and limitations.
