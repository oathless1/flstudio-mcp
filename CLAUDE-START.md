# Claude Code + FL Studio on this PC

Start `claude` in a trusted folder. Check **/mcp → flstudio → Connected**. The user-wide install starts in compact mode (15 tools). No duplicate plugin installation or MIDI setup is needed. **Leave FL Studio closed for fresh native renders on this PC.**

> Write eight bars of stock piano and cello at 120 BPM in 4/4. Preview two bars, show the review image and save a checkpoint. Export the song, a loop and two matching stems.

## Working order

1. **Choose** — Check `fl_ost_status` and `fl_ost_instruments`. Use the returned absolute bank path. In `Stock.flp`, channel 4 is DirectWave Close Grand and 5 is FLEX 043 Cello. Use factory instruments, samples and effects unless explicitly requested otherwise.
2. **Compose** — Use `fl_ost_build` for notes, patterns and Playlist clips. Read IDs and revision with `fl_ost_read`. Bars start at 1. Positions and lengths use quarter notes.
3. **Check** — Use `fl_ost_preview` then `fl_ost_review` with the FLP, matching preview WAV, `wav_start_bar` and `inline=true`. Intervals and silence are observations.
4. **Revise** — Save with `fl_ost_versions`. Change notes, levels or effects with `fl_ost_edit`. Read the new copy. Restore by checkpoint ID into a fresh file.
5. **Export** — Run `fl_ost_render` then `fl_ost_stems`. Keep Claude open and poll status with `detail=true`. If only the tails differ, check both renders succeeded and cover 16 seconds. Send both paths together to `fl_ost_loop` for 32 beats. Use `wrap_tail` with 500 ms of extra audio or `cut` without it. Audition the join.

## Files and fixes

- Open `%USERPROFILE%\.flstudio-mcp` in Explorer. See `INSTRUMENTS.md`, `Stock.flp`, `ost` for results and `ost\checkpoints` for FLPs. Keep external samples separately.
- **Disconnected** — Restart Claude in a trusted folder. Check `claude mcp get flstudio`.
- **Stale revision** — Read the latest saved copy. Unsaved edits are invisible.
- **No WAV** — With FL open, use audio mode on an existing matching render. For new renders, save your work and exit FL yourself first. Never force-close FL.
- **Full mode** — In a new PowerShell window run `$env:FLSTUDIO_MCP_PROFILE="full"` then `claude`. A fresh terminal returns to compact. Live control needs [MIDI setup](docs/guide.md#setup).
