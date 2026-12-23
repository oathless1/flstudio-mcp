# Edit and render a saved FL Studio project

Use this path when the user wants an editable FLP, actual FL Studio sound or an unattended Windows export. Work on trusted project files. A saved FLP cannot show unsaved changes. Keep the original project and any referenced samples available.

## Choose the source

- **From a score** — use `fl_ost_build` with a factory template or an absolute FLP path. Inspect the rack before assigning note parts. The new project path becomes the input to the next call.
- **From MIDI** — call `fl_ost_import_midi` with a local absolute MIDI path to see the used channels. Then supply `mapping`. For example, `{"0":0,"2":{"bank":"metal","channel":1,"mixer":2}}` routes MIDI channel 0 to rack channel 0 and adds the Metal template's bass for MIDI channel 2. Each MIDI channel gets its own pattern and Playlist track. For sustain, pitch wheel and controller lanes, or tempo changes, follow [MIDI expression and automation](production.md#midi-expression-and-automation).
- **From an existing FLP** — pass its absolute path directly to `fl_ost_read`. Prefer a template already containing the intended plugins, licenses, presets and routing.

## Read the saved state

Call `fl_ost_read(template, section)`. Choose `notes`, `patterns`, `playlist`, `channels`, `effects`, `mixer` or `automation`. Filter by pattern and channel for note work, by arrangement for clips, or by insert for the mixer. Follow `next_offset` until null. Use the absolute item indices returned by the tool. Stop and read again if the revision changes between pages.

- Channel, insert, slot, arrangement, note index and clip index start at 0. Insert 0 is the master. Pattern and Playlist track start at 1.
- Note and clip positions and durations include ticks and beats. Write `start` and `length` in beats. Note pan uses 0–128 with center 64. Channel and mixer pan use −1 to +1. A note color is a zero-based MIDI channel.
- Mixer readback uses raw FL units. A mixer volume of 12800 corresponds to unity. Set mixer volume and effect wet level from 0 to 1. Linked automation may override static changes.

## Make a copy with fl_ost_edit

For this example, first build a four-beat pattern 1 on channel 0 of the factory Basic template at 120 BPM. Place one four-beat clip at beat 0. Read its saved revision. Substitute the returned path and revision in this request.

```json
{
  "plan": {
    "template": "<absolute FLP path>",
    "revision": "<64 hex characters from fl_ost_read>",
    "channels": [
      {"channel": 0, "replace_with": {"bank": "metal", "channel": 1}, "mixer": 1, "name": "Bass"}
    ],
    "effects": [
      {"insert": 1, "slot": 0, "bank": "metal", "bank_insert": 2, "bank_slot": 1}
    ],
    "mixer": [{"insert": 1, "volume": 0.75, "pan": 0, "slot": 0, "wet": 0.8}],
    "notes": [{"index": 0, "pitch": 40, "velocity": 95}],
    "clips": [{"index": 0, "action": "duplicate", "start": 4, "track": 1}],
    "automation": [
      {"target": "channel_volume", "index": 0, "track": 3, "points": [[0, 0.2], [4, 0.78], [8, 0.3]]}
    ]
  },
  "render": true,
  "minimum_seconds": 3.95
}
```

Each input record can appear once per transaction. Move or duplicate a clip with a new beat or track. Resize pattern clips with `length`. Delete a clip with `action="delete"` or a note with `delete=true`. To replace an occupied effect slot, supply its exact current plugin name in `expected`. For removal, provide `expected` and `remove=true` without a bank. Presets copied from a bank can still depend on external samples, plugin versions, automation and other tracks.

### New automation lanes

New lanes use FL 2024/2025 file layouts and a local copy of FL's factory **SFX transitions** envelope. The default seed alias is `sfx`. A trusted absolute copy of that template can be passed as `seed`. Use a free Playlist track. Points are [beat relative to clip start, value from 0 to 1]. Start at 0, increase beats strictly and use the last point to set length. Set the lane's `start` to place it later. Pan center is 0.5.

| Target | Address |
| --- | --- |
| `channel_volume`, `channel_pan`, `channel_pitch` | Rack channel as `index` |
| `mixer_volume`, `mixer_pan` | Mixer insert as `index` |
| `effect_mix` | Insert as `index` and effect `slot` |
| `generator_param` | Channel as `index`, exact `plugin`, verified `parameter` index |
| `effect_param` | Insert as `index`, `slot`, exact `plugin`, verified `parameter` index |

Check parameter indices in the matching FL plugin version first. The tool checks the plugin label, but cannot confirm an offline plugin's parameter semantics. Never guess an index. Existing linked lanes can be edited with `fl_ost_build` and `curves`. Complex links or VST wrappers require a short native listening test.

## Native export and stems

`fl_ost_render` launches Windows FL64 in its installation directory using an isolated project copy. Some plugins can prompt or require an interactive desktop. If FL returns no WAV, check dialogs and retry with other FL sessions closed after saving work. A timeout leaves FL running. Never terminate another session. Relative sample references can break when a project moves.

Use `fl_ost_stems` with a saved song-mode project, the latest revision and groups such as `[{"name":"Drums","channels":[0,1,2,3]},{"name":"Bass","channels":[4]}]`. Each export mutes the other sound sources on a separate copy. Poll `fl_ost_status(job)` and check individual results, duration, signal and frame alignment. Shared compressors, sidechains and sends can change the sound when isolated. These channel-group renders may not sum back to the master.

## Current live session

Update the FLStudioMCP controller from this checkout before live work. Call `fl_live_overview` for the current rack group, selected pattern, playback mode, generators, insert assignments and optional step hits. Use both returned `channel` and `global_index` for `fl_set_channel_route` and `fl_set_channel_name`. Refresh after changing channel groups. `fl_set_transport_mode` selects song or pattern playback. `fl_set_pattern_length` sets whole beats on MIDI scripting API 39+. Check `verified` and `after` on writes. Use `fl_rollback_last_change` for a logged change in the same session.

The live step grid does not describe every Piano Roll note. Live note writes use the focused editor and the armed MCP Apply script. Shortcut dispatch cannot confirm that the notes reached FL. For exact readback of notes and clip positions use a freshly saved project.
