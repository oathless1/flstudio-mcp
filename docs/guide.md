# FL Studio OST · Studio guide

[← Back to the studio](../README.md) · [Live setup](#setup) · [Plugin catalog](#plugin-catalog) · [Troubleshooting](#troubleshooting) · [Tool reference](#tools)

Build game music in batches with Claude Code or another MCP client. This community fork extends [Rosa Synthesiz's FL Studio MCP](https://github.com/rosasynthesiz/flstudio-mcp) with 27 game scoring tools, a production skill and a curated catalog. No automatic plugin or preset folder discovery.

## Install in Claude Code

```text
/plugin install fl-studio-ost --marketplace oathless1/flstudio-mcp
```

If your client uses two steps, run `/plugin marketplace add oathless1/flstudio-mcp` followed by `/plugin install fl-studio-ost@oathless-ost`. Enable one FL server at a time. [Install uv](https://docs.astral.sh/uv/) and make it available on PATH. The plugin requests Python 3.12 and a locked environment. The first run can download Python and wheels. Put FFmpeg on PATH for integrated LUFS, true peak, format conversion and audio excerpts. Only the live MIDI controls require the [controller setup](#setup).

Try this in Claude after enabling the plugin.

> Use fl_ost_status. Make three 16-bar loops for the same level at 108 BPM in D minor. Keep a common motif across exploration, tension and combat. Use the direct engine with separate stems. Verify identical frame counts, report peaks and export a stereo OGG for each loop. Leave my open project alone.

## Choose a production path

| Goal | Tool | What you get |
| --- | --- | --- |
| See the setup or check a job | `fl_ost_status` | Engines, explicitly configured VST3 aliases and batch reports |
| Inspect a saved template | `fl_ost_inspect` | Rack IDs, instrument names, patterns and Playlist positions in ticks |
| Review a passage | `fl_ost_review` | Piano roll, waveform and spectrogram, bar-specific observations and optional reference comparison |
| Preview 1–16 bars | `fl_ost_preview` | Native pattern render, existing WAV region or substitute sketch voices |
| Protect a take | `fl_ost_versions` | Save, list and compare named checkpoints or restore a fresh FLP |
| Find a suitable instrument | `fl_ost_instruments` | Search descriptions and distinguish saved rack channels from catalog entries |
| Read a saved FLP | `fl_ost_read` | Paged notes, patterns, clips, channels, mixer, effects and automation with a file revision |
| Edit a project copy | `fl_ost_edit` | Change notes and clips, swap instruments and effects, mix, draw automation and optionally render |
| Import MIDI | `fl_ost_import_midi` | Map instruments, extend sustain, flatten tempo changes or convert selected controllers to automation |
| Shape a performance | `fl_ost_perform` | Preview and apply swing, strum, quantization, velocity, transposition and timing |
| Mix on saved copies | `fl_ost_automix` | Measure native groups, adjust levels, check new renders and optionally master and loop in one job |
| Master a rendered mix | `fl_ost_master` | 24-bit WAV with optional EQ, compression, stereo width and limiting, then measured LUFS and true peak |
| Export loop regions | `fl_ost_loop` | Exact frame counts, shared peak trim, optional intro, tail folding or crossfade |
| Export native stems | `fl_ost_stems` | Render selected source groups through FL Studio and check frame alignment |
| Check the open rack | `fl_live_overview` | Current group, generators, assignments, playback mode and optional steps |
| Route or rename a channel | `fl_set_channel_route`, `fl_set_channel_name` | Check group and global channel IDs before a live write |
| Switch playback mode | `fl_set_transport_mode` | Select song or pattern mode |
| Set pattern length | `fl_set_pattern_length` | Whole beats on FL MIDI scripting API 39 or later |
| Make an editable project | `fl_ost_build` | New FLP with instruments, notes, levels, existing automation curves and clips |
| Add a generator | `fl_ost_load_instrument` | New FLP with a donor channel from a trusted bank or a WAV sampler |
| Place patterns | `fl_ost_place_clips` | Repeated clips at specified beats and Playlist tracks on a copy |
| Render without FL | `fl_ost_bounce` | 48 kHz stereo WAV and optional aligned 24-bit stems from a score |
| Revoice an arrangement | `fl_ost_rescore` | Direct render of constant-tempo MIDI or uncut FLP patterns with new sounds |
| Render through FL Studio | `fl_ost_render` | Windows FL64 command-line attempt with WAV and signal checks |
| Queue cues | `fl_ost_batch`, `fl_ost_cancel` | Up to 64 items per batch, independent folders and a results manifest |
| Measure a recording or compare with a reference | `fl_ost_analyze` | Peak, RMS, frequency bands, stereo correlation and boundary step, plus loudness with FFmpeg |
| Check FL playback | `fl_ost_listen` | Windows FL-only process loopback, returns metrics and discards temporary audio |
| Save actual playback | `fl_ost_record_mix` | Real-time WAV, optionally starting and stopping the transport |
| Share a short excerpt | `fl_ost_audition` | Up to 10 seconds of stereo WAV for an audio-capable MCP client, on request |
| Prepare files for a game | `fl_ost_deliver` | Time range extraction, optional loudness adjustment, WAV, FLAC or OGG and new measurements |

[Example requests and JSON](../claude-plugin/skills/fl-studio-mcp/references/cues.md) · [Claude production skill](../claude-plugin/skills/fl-studio-mcp/SKILL.md)

See [From an editable FLP to a finished loop](../claude-plugin/skills/fl-studio-mcp/references/production.md) for a complete native mix job and MIDI performance examples.

See [Review and revise a cue](../claude-plugin/skills/fl-studio-mcp/references/review.md) for 3/4 and 6/8 timing, checkpoint restoration and bar previews. Set `FLSTUDIO_MCP_PROFILE=compact` in the server environment for 15 saved-project tools, shorter read pages and summarized job reports. Restart and check `fl_ost_status` to verify. The Claude launcher defaults to compact. Use the full profile for live controls.

### Batch workflow

1. Choose `direct` for portable audio, `projects` for editable FLPs, or `fl` to build projects and attempt native renders. The direct engine uses built-in synthesis, supplied WAVs or configured VST3s. It does not emulate the FL mixer.
2. Submit one short test, then queue the other cues. Keep the server running and poll `fl_ost_status(job=...)`. Read the per-item results. Cancellation takes effect between cues. A native timeout leaves the FL process alone and stops the queue.
3. Check loudness, clipping, duration, layer alignment and loop boundaries on the actual deliverables. A small sample discontinuity is only one loop check. Listen across the seam. Stems share one gain so they sum back to the master within quantization error.
4. Outputs live in `~/.flstudio-mcp/ost/` unless you set `FLSTUDIO_MCP_OUTPUT`. Each run gets a fresh folder. Keep this folder if your game or FL project references it.

### Instruments and project compatibility

- On Windows, use `basic`, `empty`, `metal`, `rock`, `funk` or `jazz` when those factory templates are installed. Inspect them first. You can also supply an absolute path to a trusted FLP. Set `FLSTUDIO_MCP_FL64` to the full FL64.exe path for a custom installation.
- For a favorite third-party instrument, use a trusted template containing it, or save one bank project with your sounds and reuse the channel IDs. FL must have the actual plugins, samples and licenses to play those channels. Complex routing or automation links may need the original template. External files with relative paths can go missing after a copy.
- The standalone renderer supports an optional operator-defined `FLSTUDIO_MCP_VST3_JSON` environment variable, for example `{"keys":"C:/Music/TrustedKeys.vst3"}`. Use `vst:keys` as a sound. Effect aliases use bare names. Only configure trusted native plugins. They execute code on the host and can require UI, authorization or extra media. The fork ships no VSTs. There is no scan or automatic preset selection.
- The [FLP format is undocumented](https://pypi.org/project/flpkit/). The fork uses flpkit with additional channel and Playlist writing. Use copies and confirm a short test in your version of FL before large batches. Disk readback cannot guarantee playback. These tools do not remotely change the open Playlist or hot-insert plugins in its rack.
- [Image-Line's command-line renderer](https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/fformats_save_export.htm) produced WAVs on Windows with FL Studio 2025 initially closed. Check for dialogs, missing media and plugin licenses if no WAV appears. A successful exit alone is insufficient. Follow the [saved project editing and live controls guide](../claude-plugin/skills/fl-studio-mcp/references/studio.md) for a complete edit and render example.
- Windows x64 process audio uses shared audio output. Exclusive drivers and ASIO may bypass loopback. The tools never switch to the microphone or system-wide capture. A client must support MCP audio to receive excerpts. Meter data alone cannot evaluate musical taste or replace listening.

## Plugin catalog

### Try it

- “Plan a metal rhythm chain offline. Show the instrument and effects in order.”
- “Check channel 0 and Insert 5 against that chain. Tell me which plugins are missing or out of order. Don't change anything.”
- “Find the gain controls on Gojira. Show me the current values and wait for approval.”
- “Undo the last parameter change and report the value FL returned.”

| Recipe | Instrument, when applicable | Suggested effects in signal order |
| --- | --- | --- |
| `metal_rhythm` | Ample Metal Hellrazer | Pro-G → Archetype Gojira → Pro-Q 4 → Pro-MB |
| `metal_lead` | Ample Metal R | Archetype Gojira → Pro-Q 4 → Timeless 3 → ValhallaVintageVerb |
| `drum_bus` | Superior Drummer 3 | Pro-Q 4 → Pro-C 3 → Saturn 2 |
| `orchestral` | SRX ORCHESTRA | Pro-Q 4 → Pro-R 2 |
| `synth` | Twin 3 | Volcano 3 → Timeless 3 → ValhallaVintageVerb |
| `vocal` | — | Pro-Q 4 → Pro-C 3 → Pro-DS → Pro-R 2 |
| `bass` | — | Pro-Q 4 → Pro-C 3 → Saturn 2 |
| `master` | — | Pro-Q 4 → Pro-MB → Pro-L 2 |

These are starting points. Check routing and gain staging by ear. The catalog contains names and search hints only. It supplies no plugin software, presets or licenses. [Edit the profiles and recipes](../src/fl_studio_mcp/music/catalog.py) to add more.

## Start this fork in Codex

Use this checkout for the controller **and** server. The regular PyPI package launches upstream. If you already have this repository, start in its root and skip the clone.

```shell
git clone https://github.com/oathless1/flstudio-mcp.git
cd flstudio-mcp
uv run --locked --python 3.12 fl-studio-mcp --version
```

1. Install [uv](https://docs.astral.sh/uv/) if needed. In [examples/codex.toml](../examples/codex.toml) set the checkout path, then merge the server section into `~/.codex/config.toml`. Disable any duplicate FL server entry. Restart Codex. The catalog and offline chains are available without FL.
2. For live work on Windows, run [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) and create `FLStudioMCP RX` and `FLStudioMCP TX`. Keep loopMIDI running. macOS can use automatic ports.
3. Close FL and run `uv run --locked --python 3.12 fl-studio-mcp setup`. This installs the fork's controller and seeds the piano roll script. Open FL when prompted. On Windows, enable RX in MIDI Settings, select controller type **FLStudioMCP**, and set the same free port number on RX input and TX output.
4. Open a copy of a project and run `uv run --locked --python 3.12 fl-studio-mcp doctor`. Look for **READY**. Load the intended instruments and effects yourself or use a template. FL's MIDI API cannot instantiate them.

## How it works

The [Codex example](../examples/codex.toml) exposes a subset of the full server and requests approval for writes. It omits generic parameter setters, screenshot tools, calibration and audio-file analysis. The full server retains upstream tools for other MCP clients, including generic setters without catalog guards. An allowlist limits tool calls. It does not sandbox the process. Setup and diagnostics access FL settings, and undo uses a local change log.

- **Plan offline.** `fl_plugin_catalog`, `fl_list_chains` and `fl_setup_chain(chain_type="metal_lead")` need no FL connection. A catalog match does not confirm installation.
- **Compare live.** Add `track` for the mixer and/or `channel` for the instrument. The planner compares labels, flags duplicates and checks effect order. It never inserts, reorders or routes anything. A missing match can also mean FL returned a wrapper name.
- **Inspect.** Use `fl_catalog_inspect(track=5, slot=0, query="gain")` for the first effect on Insert 5. For an instrument use its channel index as `track` with `slot=-1`. Follow `next_start` for additional named controls.
- **Adjust.** Copy the exact live label, parameter index and name into `fl_catalog_set_param`. A value between 0 and 1 is normalized, so 0.5 does not imply a particular dB value. Check `verified` and `after`. The controller checks the names again on writes and undo. Identically named replacement instances cannot be distinguished. Some plugins expose few controls or ignore writes.
- **Recover.** `fl_set_dry_run` previews supported writes. `fl_rollback_last_change` restores the last logged change in the same project session. Save a copy first. Preset navigation and piano roll edits have separate limitations. Request `mode="append"` to preserve existing notes.

## Verify the checkout

```shell
uv run --locked --extra dev --python 3.12 python -m pytest tests/test_catalog.py
```

The tests use a simulated controller. They do not establish how any particular VST build behaves in FL. When changing the server, run `python scripts/sync_claude_plugin.py` to refresh the bundled Claude copy.

## Full server reference

The following reference covers all 128 tools. The example Codex configuration enables a subset including the OST tools.

## Capabilities

### Mixing & diagnosis
- **Mix Doctor** — scans the whole mix and reports concrete problems (clipping, low headroom, level imbalance, missing high-pass, ungrouped related tracks, overlapping EQ boosts), each with the exact evidence and a proposed fix. Fixes are applied one at a time, only on approval, through a snapshot → write → readback → rollback safety layer. Master clipping is resolved by trimming the contributing source tracks rather than pulling the master.
- **Full-song peak watch** — holds a running peak per track across playback, so level decisions are based on the loudest moment of the actual song, not a single instant.
- **Calibrated processing intents** — musical EQ, compression, reverb, and delay moves mapped to real plugin parameters (native and third-party), each applied as one reversible change.
- **Level-aware compression** — sets thresholds relative to a track's measured level during playback.
- **Gain staging** — proposes per-track trims toward a healthy level with proper master headroom.
- **Reference match** — compares your mix's level and tonal balance against a reference track.
- **Bulk track control** — solo or mute a whole group (drums, vocals, …) in one step, with a one-call reset.
- **Track & channel coloring** — color a track, a channel, or a whole group (drums, vocals, …) by color name or hex, reversible like every other change.

### Plugin & preset control
- Read and set plugin parameters by name, on native and third-party plugins (the parameter list is resolved live).
- **Verified writes** — every parameter write is re-read on a fresh tick and retried (0.4 s apart) if FL did not take it; the answer carries `verified` / `attempts` and a `hint`, so a swallowed write is reported instead of echoed back as if it worked.
- **Batch parameter changes** — `fl_plugin_set_params` sets several knobs of one plugin in a single paced burst and one undo step; `fl_rollback_last_change` puts them all back together.
- **Catalog planning** compares suggested chains against loaded plugins when you provide mixer or channel addresses.


### Composition
- **Multi-track MIDI export** — generate a complete arrangement as a standard MIDI file to import.
- **Multi-pattern arrangement** — create, name, clone, and mark sections.
- **Pattern control** — list (paginated), select, rename, and read the length (beats/bars via the project PPQ) of any pattern; select and rename are single reversible steps with their own rollback.
- **Drum patterns in the step sequencer**: read or set a channel's steps in the current pattern, e.g. `x...x...x...x...`, reversible like every other change.
- **Note and chord writing** into the piano roll, with quantize to a grid (for new notes and existing ones).
- **Composition in any scale or mode** — Western modes, pentatonic, ragas, maqam, and beyond — through the scale composer, where Claude supplies the notes for the requested scale.

### Audio analysis
- Tempo and key estimation from an audio file.
- Melody-to-MIDI transcription (CREPE pitch tracking, with a lighter fallback).
- **Chords-to-MIDI** transcription of polyphonic audio (keys, piano, guitar) with Spotify's Basic Pitch, as notes for the piano roll or a `.mid` file.
- **Drums to MIDI**: a drum loop or stem to kick, snare, clap, closed and open hi-hat, aligned to the beat, as a `.mid` or straight into the step sequencer of the channels you choose (one undo step).

The full server exposes 128 tools, plus 6 live resources (project, mixer, transport, channels, patterns, status) that Claude can read directly.

## What sets it apart

The assistant can plan with the curated catalog offline and read measured levels or exposed controls from a live project.

## Limitations

These are properties of FL Studio's scripting API, stated plainly:

- **Live MIDI limitations.** For Playlist clips, instrument banks and rendering, use the OST tools above. Live changes and project copies are separate.
- **Only some plugin parameters accept arbitrary values.** Levels and gains do; stepped parameters (filter types, orders, selectors) snap to their own grid steps, so an off-grid request cannot land; some parameters (Fruity Parametric EQ 2's band widths) ignore writes entirely. The parameter tools re-read and retry, then report `verified: false` with a `hint` and the value FL actually holds, instead of echoing the request as if it had landed.
- **Note writing is armed once per session.** A generated pyscript writes notes into the piano roll; FL exposes no API to run a pyscript, so you run "MCP_Apply" once from the piano roll's scripting menu at the start of a session.
- **Micro-tonal and gamaka-heavy music is approximated.** Scales with intervals smaller than a semitone (e.g. Arabic maqam) are rounded to the nearest semitone, and traditions built on gamaka/ornamentation (e.g. Carnatic) get the *scale framework* — the correct swaras and intervals — not gamaka or micro-tonal rendering. That's a limit of 12-tone MIDI, not of the tools.

## Requirements

- **macOS** or **Windows 10/11** (Linux: untested, the macOS path should apply)
- **FL Studio 2025** or newer (tested on 26.1)
- **Claude Code**, **Claude Desktop**, Cursor, Codex or any MCP client
- **Python 3.12 recommended** for the complete OST toolset. Python 3.10 provides only the older MIDI workflow.
- Virtual MIDI ports:
  - macOS: nothing to install, the server creates them
  - Windows: **loopMIDI** ([download](https://www.tobias-erichsen.de/software/loopmidi.html))
- Optional: **ffmpeg** on PATH (for MP3 analysis)

## Setup

### macOS

1. **Run setup:**
   ```bash
   uv run --locked --python 3.12 fl-studio-mcp setup
   ```
   It copies the controller script into FL Studio's user-data folder (a
   different existing copy is kept next to it as a `.bak-<date>` file), then
   waits for FL Studio.
2. **Open FL Studio and load any project.** If FL was already open, restart it
   once. Setup prints `Status: READY` when FL answers.
3. **Add the server to your client:** run `uv run --locked --python 3.12 fl-studio-mcp connect` and paste
   the entry it prints (Claude Code, Claude Desktop, Cursor, Codex).

That is all. How it works: the server creates two virtual MIDI ports that share
one name, `FLStudioMCP`. The controller script lists that name as its supported
device, so FL links the script, pairs input and output on one port number and
enables them without any clicks. FL has to see the ports when it starts the
first time; after that it re-attaches by itself.

Working from a clone instead: `./scripts/install_macos.sh` does the same inside
a private `.venv` in the repo (your system Python is not touched).

Already using IAC Driver ports named `FLStudioMCP RX` / `FLStudioMCP TX`? They
keep working and are used first. `FLSTUDIO_MCP_VIRTUAL_PORTS=0` stops the
server from creating its own ports.

### Windows

Windows cannot create MIDI ports from a program, so loopMIDI is still needed.

1. **Create two loopMIDI ports** named exactly `FLStudioMCP RX` and
   `FLStudioMCP TX`:
   - Install and open [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html).
   - Existing unrelated ports can remain in place.
   - Type `FLStudioMCP RX` in **New port-name**, click **+**. Repeat for `FLStudioMCP TX`.
   - Keep loopMIDI running (it can start with Windows).
2. **Install:**
   ```bat
   git clone https://github.com/oathless1/flstudio-mcp
   cd flstudio-mcp
   scripts\install_windows.bat
   ```
   The server goes into a `.venv` folder inside the repo, using Python
   3.12/3.11/3.10 when available. The installer prints the full paths of the
   commands. It finds your Documents folder even when it is redirected
   (OneDrive, non-English names) and follows FL's own "User data folder"
   setting; if it still cannot find the folder, run
   `setx FL_SETTINGS "<folder>\FL Studio\Settings"` once and open a new terminal.
3. **Configure FL Studio once** — Options > MIDI Settings:
   - Input list: select `FLStudioMCP RX`, turn on **Enable**, set Controller
     type to **FLStudioMCP**, and give it a Port number.
   - Output list: select `FLStudioMCP TX` and give it the **same** Port number.
4. **Check:** `.venv\Scripts\fl-studio-mcp.exe doctor` should print `Status: READY`.
5. **Add the server to your client:** `.venv\Scripts\fl-studio-mcp.exe connect`
   prints the entry, with the full path already filled in.

### Both platforms

**No daemon to start.** The first MCP server that starts owns the MIDI ports
and shares them on a local socket; a second client joins it automatically.
The standalone daemon (`fl-studio-mcp-daemon`, Windows: `scripts\start_daemon.bat`)
is still there for one case: an MCP client that cannot receive MIDI itself,
such as the Microsoft Store build of Claude Desktop. Start the daemon first and
the server joins it. An older config with `FLSTUDIO_MCP_TRANSPORT=tcp` keeps
working, with or without the daemon; the setting is no longer needed. Set
`FLSTUDIO_MCP_TRANSPORT=daemon` to make a server use the daemon only and never
open MIDI itself.

**Note writing is armed once per session.** Open the piano roll and choose
**Tools > Scripting > MCP > MCP Apply** once. On macOS the note bridge then
sends `Cmd+Opt+Y`; grant Accessibility permission to the app that runs the MCP
server (**System Settings > Privacy & Security > Accessibility**).

**Optional audio features** (not installed by default):
```
pip install -e ".[audio]"                    # tempo/key, drums to MIDI, light melody
pip install -e ".[audio,audio-accurate]"     # + CREPE (accurate melody)
pip install -e ".[audio-chords]"             # chords: then also run
pip install --no-deps basic-pitch==0.4.0     #   (skips its TensorFlow requirement)
```
The installers take `FLMCP_EXTRAS` (`all`, `none`, or any of `audio accurate chords`);
the Windows installer also asks.

**Undo is tied to the project.** Every change Claude makes can be rolled back
with `fl_rollback_last_change`, but only inside the project and FL session it
was made in. An entry from another project is refused, never applied.

After updating, run `setup` again and restart FL Studio so the controller and
the server are the same version (`doctor` reports a mismatch). See
[bridge correctness regressions](https://github.com/oathless1/flstudio-mcp/blob/main/docs/bridge-correctness-regressions.md) for
numeric JSON compatibility, dry-run behavior, and localized parameter names.

## Install as a Claude plugin

This repository is also a Claude Code plugin marketplace. In Claude Code run:

```
/plugin marketplace add oathless1/flstudio-mcp
/plugin install fl-studio-ost@oathless-ost
```

Or in one line from your terminal:

```bash
claude plugin install fl-studio-ost --marketplace oathless1/flstudio-mcp
```

The plugin lives in the `claude-plugin/` folder. It adds the `flstudio` MCP server with 15 compact tools by default and 128 in full mode and a skill that teaches Claude how to use them.

- **What runs:** Claude Code starts `uv run` on `claude-plugin/server.py`, a bundled copy of this server, with the dependency versions pinned in `claude-plugin/uv.lock`. `uv` downloads those pinned packages from PyPI the first time it runs, as prebuilt wheels only.
- **What it needs:** [uv](https://docs.astral.sh/uv/) installed, Python 3.12 (uv can supply it), and FL Studio 2025 or newer for live editing. Do the one-time setup described in [Setup](#setup) first (macOS: `fl-studio-mcp setup`; Windows: loopMIDI ports and the MIDI Settings step). Without it, `fl_ping` tells Claude which step is missing.
The live controller uses local MIDI and a local socket. Some tools launch programs such as FFmpeg or FL Studio. The MCP client receives tool results, including audio excerpts when requested.

Live edits can change the open session. Save a copy first. Only supported edits can be rolled back. On macOS, piano roll entry requires Accessibility permission.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Anything about connecting | `fl-studio-mcp doctor` checks each stage and prints one status code and the one next step. Start here. |
| A change is refused with `FL_BUSY` | FL Studio refuses writes while a dialog is open (the welcome screen counts). Close it or load a project, then try again. |
| Virtual MIDI ports not found / not detected | The two ports must be named **exactly** `FLStudioMCP RX` and `FLStudioMCP TX`. loopMIDI's default `loopMIDI Port` names won't work. Recreate them in loopMIDI (Windows) or IAC Driver (macOS), make sure loopMIDI is running, then re-run the installer. |
| `FL Studio Settings\Hardware folder not found` | Open FL Studio once so it creates its user-data folder. If you moved that folder (Options > File settings > User data folder), `setx FL_SETTINGS "<that folder>\FL Studio\Settings"`, open a new terminal and re-run. |
| `fl-studio-mcp-daemon` is not recognized | The commands live in the repo's `.venv\Scripts\` folder. Run them by full path (the installer prints it). |
| Python crashes on start / MIDI library fails to load (Windows) | Install Python 3.12 from python.org, delete the `.venv` folder, and re-run the installer. |
| No `[FLStudioMCP] Ready` in FL's Script output | The controller isn't registered: set the `FLStudioMCP RX` input's **Controller type** to **FLStudioMCP** in MIDI Settings, confirm `device_FLStudioMCP.py` is in `Settings\Hardware\FLStudioMCP\`, then fully restart FL Studio. |
| Claude can't reach FL / `fl_ping` fails | Run `fl-studio-mcp doctor` and do the step it prints. `fl_ping` returns the same `status` and `next`. Most common: FL Studio has no project loaded yet, or FL was opened before the server the first time (restart FL once). |
| `fl_ping` says the heartbeat is stale (`Ready` is shown, but FL stops answering) | Usually happens after changing MIDI Settings while the script is running. Open View > Script output, select the FLStudioMCP tab and click **Reload script** (or restart FL Studio). Also check that the Output port number is on `FLStudioMCP TX`, not `FLStudioMCP RX`. |
| Note-writing does nothing | Run `MCP_Apply` once from the piano roll's scripting menu this session — it arms the note bridge. |
| macOS note-trigger fails | Grant Accessibility permission to the app running the MCP server or daemon, then click the FL Piano roll and try `Cmd+Opt+Y`. |
| Audio tools error or are unavailable | Re-run the installer and answer Y to "Install audio to MIDI?" (or install the extras manually, see Setup step 2). |
| The installer stops because the MCP server is running | Claude Desktop or Claude Code is running `fl-studio-mcp.exe` from the `.venv`, which locks its files. Quit Claude Desktop or Claude Code, then re-run. |

## Usage examples

Plain-language prompts:

- "Scan my mix and tell me what's wrong."
- "Set up a vocal chain on the lead vocal using my plugins."
- "Show the guitar instruments in the catalog."
- "Compose an 8-bar melody in D Dorian and write it to the selected channel."
- "Export this arrangement to a MIDI file."
- "What tempo and key is this track?" (on an audio file)

## Tools

128 tools, grouped by area.

### Transport

- `fl_ping` — Check that FL Studio is running and the controller script is loaded.
- `fl_get_tempo` — Read the project tempo in BPM.
- `fl_set_tempo` — Set the project tempo (10–999 BPM).
- `fl_play` — Start playback.
- `fl_stop` — Stop playback.
- `fl_toggle_play` — Toggle play and stop, like the spacebar.
- `fl_record` — Toggle record-arm.
- `fl_get_play_state` — Report whether FL is playing or recording.
- `fl_get_song_position` — Read the playhead position in beats.
- `fl_set_song_position` — Move the playhead to a beat position.

### Project, mixer & channel state

- `fl_get_project_state` — Tempo, transport state, and pattern, channel and mixer counts.
- `fl_get_mixer_state` — Every mixer track with name, volume, pan, mute and solo.
- `fl_get_channel_state` — Every channel-rack channel with name, volume, pan, mute and solo.
- `fl_set_mixer_volume` — Set a mixer track's volume (linear or dB).
- `fl_set_mixer_pan` — Set a mixer track's pan (-1 left to +1 right).
- `fl_set_mixer_mute` — Mute or unmute a mixer track.
- `fl_set_mixer_solo` — Solo or unsolo a mixer track.
- `fl_set_mixer_name` — Rename a mixer track.
- `fl_set_channel_volume` — Set a channel's volume (linear or dB).
- `fl_set_channel_pan` — Set a channel's pan (-1 left to +1 right).
- `fl_set_channel_mute` — Mute or unmute a channel.
- `fl_set_channel_solo` — Solo or unsolo a channel.
- `fl_take_snapshot` — Read the current state of a scope for before/after comparison.
- `fl_rollback_last_change` — Undo the most recent write from its saved snapshot.
- `fl_set_dry_run` — Preview writes without changing the project.

### Mix Doctor & gain staging

- `fl_diagnose_mix` — Scan the whole mix and report problems with proposed fixes (read-only).
- `fl_apply_mix_fix` — Apply one Mix Doctor fix with snapshot, readback and rollback.
- `fl_mix_watch_start` — Start a full-song peak watch that keeps each track's loudest moment.
- `fl_mix_watch_status` — Report whether a peak watch is running and for how long.
- `fl_mix_watch_stop` — Stop the peak watch and diagnose the mix on full-song peaks.
- `fl_gain_stage` — Propose per-track fader trims toward a healthy level with master headroom.
- `fl_reference_match` — Compare your mix's level and tonal balance to a reference track.

### Processing intents

- `fl_apply_eq_intent` — Apply a musical EQ move on Fruity Parametric EQ 2.
- `fl_apply_compression_intent` — Compress with Fruity Limiter or FabFilter Pro-C, relative to the measured level.
- `fl_apply_reverb_intent` — Reverb moves on Fruity Reeverb 2 (decay, wet, high-cut) as one undoable change.
- `fl_apply_delay_intent` — Delay moves on Fruity Delay (time, feedback, wet, feedback cut) as one undoable change.
- `fl_get_track_level` — Measure a mixer track's level from its meter over a short window.

### Plugin parameters

- `fl_plugin_list` — List the filled effect slots on a mixer track.
- `fl_plugin_get_params` — List every named parameter of a plugin with its value and display text.
- `fl_plugin_set_param` — Set one plugin parameter, then verify it landed.
- `fl_plugin_set_params` — Set several parameters of one plugin as a single rollback unit.
- `fl_plugin_overview` — Summarise a plugin: how controllable it is and its parameters grouped by role.
- `fl_plugin_find_params` — Search a plugin's parameters by name.
- `fl_plugin_calibrate_param` — Learn a parameter's real unit (dB, Hz, ms, %) by sweeping it, then restoring it.
- `fl_plugin_set_param_value` — Set a parameter to a real-unit value, for example 6 dB or 30 %.
- `fl_plugin_intent` — Make a musical change by intent: brighter, darker, wider, more drive and others.
- `fl_load_plugin` — Explains why FL's API cannot load a plugin and what to do instead.

All plugin tools also reach channel-rack instruments: pass `slot=-1` and the channel index as `track`.

### Presets & processing chains

- `fl_plugin_catalog` — Search the catalog by product, alias, role or type.
- `fl_list_chains` — Show all eight signal chains.
- `fl_setup_chain` — Plan offline or compare with a loaded instrument and effects.
- `fl_catalog_inspect` — Read a page of live controls and their exact labels.
- `fl_catalog_set_param` — Write one guarded parameter and check the result.
- `fl_plugin_preset` — Read a plugin's preset (info) or step to the next/previous one; navigation has no rollback.

### Routing

- `fl_get_routing` — Show which tracks a mixer track sends to.
- `fl_get_routing_all` — Show routing for every mixer track.
- `fl_get_channel_routing` — Show which mixer track each channel is linked to.
- `fl_detect_cleanup_candidates` — Flag empty channels and unused mixer tracks, with a reason (read-only).
- `fl_set_route` — Turn a send between two mixer tracks on or off.
- `fl_group_tracks` — Route a group of tracks into a bus, and the bus to the master.

### Bulk mute, solo & color

- `fl_solo_tracks` — Solo a group (drums, vocals, …) so only it is audible.
- `fl_mute_tracks` — Mute a group of tracks.
- `fl_clear_mute_solo` — Unmute and unsolo every mixer track.
- `fl_set_track_color` — Color mixer tracks by name, group, color name or hex.
- `fl_set_channel_color` — Color channel-rack channels.
- `fl_get_track_color` — Read a mixer track's color (int, hex and RGB).
- `fl_get_channel_color` — Read a channel-rack channel's color (int, hex and RGB).

### Composition & arrangement

- `fl_write_piano_roll_notes` — Write notes into the open piano roll.
- `fl_quantize_pattern` — Quantize the notes already in the open piano roll.
- `fl_write_raga_melody` — Write a melody in any scale into the selected channel.
- `fl_write_raga_chords` — Write chords or a progression in any scale into the selected channel.
- `fl_get_step_grid` — Read which step-sequencer steps are on for a channel.
- `fl_set_step_grid` — Set exactly which step-sequencer steps are on for a channel.
- `fl_arrange_new_pattern` — Create, select and name the next empty pattern.
- `fl_arrange_select_channel` — Select a channel-rack channel.
- `fl_arrange_clone_pattern` — Clone a pattern with its notes and rename the clone.
- `fl_arrange_add_marker` — Add a named timeline marker at a bar.
- `fl_export_midi` — Write a multi-track .mid file from an arrangement.

### Playlist & arrangement

- `fl_playlist_tracks` — List playlist tracks with name, mute and solo state (paged).
- `fl_playlist_mute_track` — Mute or unmute a playlist track.
- `fl_playlist_solo_track` — Solo a playlist track; refused when it could not be undone cleanly.
- `fl_playlist_rename_track` — Rename a playlist track.
- `fl_playlist_set_track_color` — Colour a playlist track by name or hex.
- `fl_arrangement_markers` — List the timeline markers.
- `fl_arrangement_selection` — Read the current time selection in the playlist.

### Setup report

- `fl_capabilities` — Report what this setup automates and which steps stay manual.

### Patterns

- `fl_pattern_list` — List the project's patterns with their names.
- `fl_pattern_select` — Switch the working pattern; one undo step.
- `fl_pattern_rename` — Rename a pattern; one undo step.
- `fl_pattern_get_length` — Read a pattern's length in beats, bars and ticks.

### Undo & introspection

- `fl_undo` — One FL undo step; outside the rollback layer, with a warning about what it can and cannot undo.
- `fl_api_probe` — List the names one FL scripting module exposes, optionally filtered; read-only.

### Debugging

- `fl_screenshot` — Capture FL Studio's **window** (not the whole display) to a PNG so the assistant can see the plugin window, hint bar or focus; `whole_screen=true` and `region=[x, y, w, h]` are explicit opt-ins. macOS and Windows, never writes outside its own shots folder.

### Audio analysis

- `fl_analyze_audio` — Estimate tempo and key of an audio file.
- `fl_extract_melody` — Transcribe a single-line melody from audio to notes.
- `fl_extract_chords` — Transcribe chords from audio to notes.
- `fl_extract_drums` — Detect drum hits in a loop or stem and sort them into kick, snare, clap and hi-hats.

## Architecture

A thin controller script runs inside FL Studio and returns only cheap, raw data; all judgement — diagnosis, calibration, planning — happens server-side. The two talk over MIDI SysEx, the only channel FL's script sandbox allows. The first MCP server to start owns the MIDI ports and shares them on a local socket, so several clients can use one FL Studio at once. Note authoring uses a generated pyscript bridge: the server re-triggers the armed `MCP_Apply` script with the platform run-last-script shortcut after a brief window focus. Every project-modifying tool routes through a snapshot → write → readback → rollback safety layer backed by a change log that is tied to the open project.

Design notes and findings are in [`docs/`](https://github.com/oathless1/flstudio-mcp/tree/main/docs).

## FAQ

**Can Claude control FL Studio?**
Yes. With this MCP server Claude reads and changes the open project: mixer levels, plugin parameters, piano-roll notes, step-sequencer drums, patterns, routing, tempo and transport.

**Which AI assistants does it work with?**
Any MCP client. `fl-studio-mcp connect` prints the ready-made entry for Claude Code, Claude Desktop, Cursor and Codex.

**Which FL Studio versions are supported?**
FL Studio 2025 and 2026. It is tested on 26.1 (Producer Edition), on macOS and Windows 11.

**Does it work on a Mac?**
Yes, and setup is one command: the server creates its own MIDI ports and FL Studio links them by itself. Windows needs the free loopMIDI tool.

**Can it load plugins, load samples or render audio?**
Use the OST tools above. The live MIDI API still cannot insert plugins or render.

**Is it safe to use on a real project?**
Supported mixer and plugin writes use `fl_rollback_last_change`. Project builds create new files. Keep backups for other edits. Undo entries are tied to the project they were made in, so an old entry is never applied to another project. A dry-run mode shows what would change without changing it.

**Is it free?**
Yes. MIT licence, open source.

## License

MIT — see [LICENSE](https://github.com/oathless1/flstudio-mcp/blob/main/LICENSE).

## Status & contributing

This fork is a development build. Test on a copy before a production session. [Upstream project](https://github.com/rosasynthesiz/flstudio-mcp).
