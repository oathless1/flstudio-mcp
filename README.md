<h1 align="center">
  <img src="docs/ost.svg" width="100%" alt="Oathless • FL Studio OST — Game scoring with Claude Code">
</h1>

<p align="center">
  <a href="claude-plugin/skills/fl-studio-mcp/SKILL.md">🎹 Claude skill</a>　·　
  <a href="docs/guide.md#plugin-catalog">🎛️ Plugin chains</a>　·　
  <a href="claude-plugin/skills/fl-studio-mcp/references/cues.md">📀 Cue examples</a>　·　
  <a href="docs/guide.md">📖 Studio guide</a>
</p>

My FL Studio setup for scoring games with **Claude Code**. I can give Claude a scene, turn one melody into several layers of music, then take the arrangement back into FL Studio to tweak it.

The bundled production skill guides Claude through **15 compact tools** or **128 tools in full mode**, from writing piano roll notes to checking the final mix. The catalog covers **24 plugins** and **8 signal chains** without scanning my plugin folders.

## 🎹 Work on one passage

> Save my current take as “First waltz”. Show me bars 9–12 in 3/4 with the notes, waveform and spectrum lined up. Flag any overlapping semitones or silence by bar and beat. Leave the music unchanged.

[Preview bars, review a cue and restore a take](claude-plugin/skills/fl-studio-mcp/references/review.md) with either profile in Claude Code. Use a saved FLP for notes and an aligned render for audio. The instrument handbook separates rack entries, catalog descriptions and standalone voices.

## 🎚️ From project to playable loop

Give Claude a saved song and a musical goal. Try this with a copy of a trusted FL project.

> Find the lead and backing instruments. Show me which channels you picked. Keep the backing parts 4 dB below the lead, compare the new mix to the original, and master a WAV around −18 LUFS with a −1.5 dBTP ceiling. Give me the edited FLP, the WAV and the measured results.

[The production workflow](claude-plugin/skills/fl-studio-mcp/references/production.md) covers native mix passes, MIDI expression, strumming, curved automation and loop exports. FL Studio handles native renders on Windows. FFmpeg handles the separate WAV master. Check the mix by ear before shipping.

## 🌙 One castle, three cues

Paste this into Claude Code to try a short adaptive soundtrack.

> Write a four-note theme for a ruined castle at night. Use D minor, 108 BPM and 4/4. Make three 16-bar loops that can crossfade on any downbeat.

| Cue | When it plays | What changes |
| :--- | :--- | :--- |
| 🏮 **01 · Lanterns** | Exploring the courtyard | Play the theme on glass keys. Let the last note hang over a low pad. |
| 🗝️ **02 · The gate** | A guard spots the player | Keep the melody in place. Add a muted bass pulse and short strings. |
| ⚔️ **03 · No way out** | The fight begins | Double the theme an octave down. Bring in heavy drums and leave a gap before the loop turns over. |

> Use factory sounds and native renders. Export aligned WAV stems and a stereo loop for each cue. Check the loop boundaries, frame counts and peaks. Leave my open FL session alone.

[Start with the configured Windows account](CLAUDE-START.md) · The full profile adds live control and standalone rendering.

## 🎧 Install in Claude Code

Install [uv](https://docs.astral.sh/uv/) and put [FFmpeg](https://ffmpeg.org/download.html) on PATH for OGG export and loudness checks. Run this inside Claude Code.

```text
/plugin install fl-studio-ost --marketplace oathless1/flstudio-mcp
```

Ask Claude to run `fl_ost_status` to see which engines are available. For live mixer and piano roll control, follow the [FL Studio setup](docs/guide.md#setup).

<details>
<summary><b>🎚️ Which render should I use?</b></summary>

- **For a playable loop**, use the direct engine with built-in instruments, WAVs or explicitly configured VST3s. It uses its own mix.
- **For an editable score**, build a new FLP from a trusted template. Check a short cue in FL before queuing a batch.
- **For FL Studio's own mix**, use [native WAV export and stems](claude-plugin/skills/fl-studio-mcp/references/studio.md). Tested on Windows with FL Studio 2025 initially closed. Check a short cue first, especially with third-party plugins.

[Batch workflow](docs/guide.md#batch-workflow) · [Instrument setup](docs/guide.md#instruments-and-project-compatibility) · [Troubleshooting](docs/guide.md#troubleshooting)

</details>

---

🎼 **Oathless** · Built on [Rosa Synthesiz’s FL Studio MCP](https://github.com/rosasynthesiz/flstudio-mcp) · [MIT license](LICENSE)
