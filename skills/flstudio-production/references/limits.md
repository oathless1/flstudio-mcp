# Limits and how to talk about them

These limits refer to live MIDI scripting. The OST tools also work with saved copies.

| Cannot | Consequence |
|---|---|
| Load a new VST/AU/FLEX instance | Use `fl_ost_load_instrument` with a donor FLP for saved copies |
| Load favourite presets programmatically | User loads a preset in FL. Inspect exposed controls with `fl_catalog_inspect` before editing. |
| Read all unsaved Piano Roll notes | Check live writes visually. Read saved notes with `fl_ost_read` |
| Create/move/resize Playlist clips live | Use `fl_ost_place_clips` or `fl_ost_edit` on a saved copy |
| Delete patterns | Empty patterns stay; name test patterns clearly |
| Render/bounce audio, load audio files | Use `fl_ost_bounce`, `fl_ost_render` or a WAV sampler |
| Draw live automation clips | Create lanes with `fl_ost_edit` or edit saved curves with `fl_ost_build` |
| Read FL's output audio | Opt-in Windows process measurement via `fl_ost_listen` |

Use `fl_live_overview` and `fl_set_channel_route` for live rack assignments. Use `fl_set_route` for mixer sends.

## Writes FL refuses

- Any write while a dialog is open (the welcome screen counts) → `FL_BUSY`.
  Ask the user to close it; do not retry in a loop.
- Writes also fail while FL is in the background for hotkey-driven paths; the
  pyscript trigger needs FL active.

## Levels and "sounds wrong"

- `fl_get_track_level` returns `playing: false` when the transport is stopped
  *or* the window landed on silence. Re-check `fl_get_play_state` before
  concluding a track is dead.
- A single 1.2 s snapshot can miss clipping in a drop; use
  `fl_mix_watch_start` → play the loudest section → `fl_mix_watch_stop`.
- Without plugins loaded there is no EQ/compression to offer. Say so instead of
  proposing a chain the session cannot build (`fl_setup_chain` reports MISSING
  steps for exactly this reason).

## Honesty rules for this bridge

- Never claim a note write landed without a visual check.
- If a tool returns `verified: false` / `verified: true` on a stale read, trust
  the screenshot for notes and the fresh readback for mixer values.
- Say which of your actions were destructive, and keep a `.mid` export as the
  backup for anything the user performed live.
