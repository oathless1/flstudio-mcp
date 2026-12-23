---
name: fl-studio-mcp
description: Compose and batch game soundtracks, arrange FL Studio projects, render loopable stems, analyze mixes, or control a live session through the flstudio MCP. Use for game cues, OSTs, FL Studio mixing, instruments and Piano Roll work.
---

# FL Studio production

Default to FL Studio factory instruments, effects and samples only. Use native renders for that sound. Use third-party or substitute voices only on explicit request. Check `fl_ost_instruments` for verified bank paths and channel numbers. For this PC's stock template use the returned bank directly as `template`. Treat description estimates and unverified licenses accordingly. Never overwrite or close an open project.

Start with the requested deliverable. Call `fl_ost_status` for engines, aliases and jobs. Offline work can continue with FL closed. In full mode use `fl_ping` before MIDI controls and follow its next step if the bridge is unavailable.

For revisions, use [Review and revise a cue](references/review.md). Check the saved meter and revision. Use `fl_ost_instruments` with a named project to confirm rack entries, then `fl_ost_versions` to checkpoint the preferred take. Preview a short passage with `fl_ost_preview`. Use `fl_ost_review` for an aligned note map and audio report. Describe the observed bars and beats, and leave musical decisions to the user. With the compact profile use only the 15 tools listed in the review guide. Use `fl_ost_read` for inspection and `fl_ost_loop` on the rendered WAV or aligned stems. The full profile adds live, standalone and format conversion tools.

For automatic mixing, WAV mastering, performance edits, MIDI expression or loop exports, follow [the production workflow](references/production.md). Use `fl_ost_automix` for native FLP copies. Check the selected render, actual meter readings, target flags and final file before claiming success.

For MIDI import, changes to an existing song, new automation or native stems, follow [Saved project editing and live controls](references/studio.md). Read the relevant sections with `fl_ost_read`, pass the revision to `fl_ost_edit`, then verify the new path. Use `fl_live_overview` for the open rack.

## Choose the path

- **Game audio with no setup** — use `fl_ost_bounce`. Compose a Score with tempo, patterns and clips. Render with built-in voices, user-selected WAVs or configured VST3 aliases. A catalog entry alone does not imply that a VST is installed or configured.
- **Editable FL Studio session** — call `fl_ost_inspect` on the factory alias or trusted template. Use `fl_ost_build` to append instruments, write notes, place patterns, and optionally change existing automation. Use `fl_ost_load_instrument` or `fl_ost_place_clips` for isolated edits. Each returns a new path. Pass that path forward. Verify the result with `fl_ost_inspect`. File readback establishes structure only. Never say FL loaded it until confirmed.
- **Exact sounds of a saved project** — use `fl_ost_render` on Windows with a trusted FLP. Check ok, output and metrics. On failure retain the project. For the actual running session, offer `fl_ost_record_mix` with user authorization. If the user requests a different sound set, `fl_ost_rescore` plays constant-tempo MIDI or uncut FL pattern clips using new voices. Identify this substitution.
- **Many cues** — test a representative short cue, then call `fl_ost_batch`. Choose projects for FLPs, fl for FLPs plus native renders, or direct for standalone WAVs. Poll `fl_ost_status(job=...)` until terminal. Inspect failures and retain results.json. Retry failed items only after addressing the cause. `fl_ost_cancel` stops between cues.

Use [the cue examples](references/cues.md) for field names, index bases, loops and instrument assignment.

## Game scoring and delivery

Build a musical identity per location or faction. Carry a motif across exploration, tension and combat. Vary rhythm, harmony and instrumentation between intensities. Leave space for dialogue and game effects. Match tempo, length, downbeat and harmonic rhythm for layers designed to crossfade. Use stems from one score for a common gain and exact alignment. Keep one-shot intros, endings and stingers separate from the repeating body.

Check duration, frame count, peak, integrated loudness when available, stereo correlation and seam step. A small boundary step cannot prove a musical loop. Compare the last bar into the first. If a cue clips, identify the source and recheck after changes. Do not normalize adaptive stems separately. Use `fl_ost_deliver` for 48 kHz WAV, OGG or FLAC and any requested gain target. Report actual results and paths.

## Listening and mixing

Use `fl_ost_analyze` on a specified bounce and optional reference for measured audio. Only capture a live mix when the user asks. `fl_ost_listen` temporarily measures the FL process and discards the recording. `fl_ost_record_mix` retains a WAV. Shared Windows output is required. Never substitute a microphone or desktop recording. Only send an excerpt to an audio-capable client via `fl_ost_audition` when the user requests audio sharing. State exactly what you measured or heard.

For live adjustments, check routing, headroom and levels before adding processing. Use `fl_mix_watch_start` and `fl_mix_watch_stop` over the passage, then review `fl_diagnose_mix`. Avoid assuming track names convey the spectrum. Prefer `fl_catalog_inspect` and `fl_catalog_set_param` for supported controls. Use exact live plugin, index and parameter labels. Check verified and after. Recheck at matched level on the same passage.

## Live editor boundaries

The live MIDI connection cannot drag clips or insert plugins. Use saved-project tools for that. Choose a fresh pattern or project copy for notes. Make sure FL has focus and MCP Apply has been run once this session. Confirm the actual open Piano Roll target. Selecting a rack channel alone may leave the old editor active. Use explicit append unless replacement was requested. Avoid blind retries after a timeout. Rollback covers logged writes in the active project session, with separate limits on notes and preset changes.
