# Review and revise a cue

Start with `fl_ost_status`. Both profiles support this workflow. Use a trusted saved FLP and keep its external samples available. No plugin scans are needed.

## Choose a sound with evidence

Use `fl_ost_instruments` with `source="project"` and a specific template to see saved generators. Search for a sound using `query`. Follow `next_offset` when present. For example, try `{"source":"project","template":"jazz","query":"piano"}`. Match the saved bank before using any channel number. Instrument names, editions and presets vary.

| Evidence | How to use it |
| --- | --- |
| Project | The rack contains this generator. Use its channel ID in a saved project or copy it from a trusted donor. Check that it actually plays. |
| Direct | These synthesized voices are available to the standalone renderer and sketch previews. The strings voice approximates an ensemble. |
| Catalog | This is a descriptive entry. Verify the instrument in a saved bank or live rack before promising its sound. |

Report the bank and patch when known. If the instrument is present but its preset is unknown, say so. Never present a substitute voice as the original sound.

## Work in the correct meter

`fl_ost_build` and `fl_ost_edit` accept a global `meter` such as `"3/4"`. `fl_ost_read` returns the meter, whether it was assumed and the number of signature markers. A single constant MIDI time signature transfers on import. Musical time in notes and clips uses quarter notes. In the review and preview tools, bars start at 1 and beat numbers count the denominator units within each bar.

For a waltz at 96 BPM, 16 bars of 3/4 contain 48 quarter notes and last 30 seconds. Bar 9 starts at 15 seconds. In 6/8 each bar still contains three quarter notes but has six eighth-note positions. Keep the original FLP if you want to change the meter later. Changing the global meter leaves existing note positions unchanged.

These tools assume constant tempo and a time-signature grid. Check the FL project if it uses legacy time divisions, tempo automation, pickups or local markers. They reject marked meter changes for bar operations. For a known constant section, provide a correctly trimmed recording with its BPM and meter.

## Save before changing anything

1. Read a section with `fl_ost_read`. Save the returned path or template name and revision.
2. Call `fl_ost_versions` with the following arguments after substituting the values.

```json
{
  "plan": {
    "action": "save", "song": "Ring 1", "title": "First piano take",
    "template": "<absolute FLP path>", "revision": "<revision>"
  }
}
```

3. Retain the returned `checkpoint` ID. Call `fl_ost_versions` with `{"plan":{"action":"list","song":"Ring 1"}}` to find it after restarting. Checkpoints are saved under the configured output folder in `checkpoints`.
4. Pass the original `checkpoint` plus the edited `template` and `revision` to `action="compare"`. Alternatively supply `other` as a second checkpoint ID. Counts show changed records. A pitch change counts as one removal and one addition. A byte difference may involve a field outside the report.
5. Use `{"plan":{"action":"restore","checkpoint":"<checkpoint ID>"}}` to obtain a new FLP. Keep working on the returned path. Checkpoints contain the project file only. External samples, plugins and authorizations remain separate.

## Preview only the bars you need

Use `fl_ost_preview` for 1–16 bars. The tool returns a WAV, the first bar of the WAV and measured levels. It does not play sound or transmit the audio to the client.

```json
{
  "plan": {
    "template": "<absolute FLP path>", "revision": "<revision>",
    "bar": 9, "bars": 1, "engine": "native", "preroll_bars": 1
  }
}
```

- `native` launches FL64 on Windows with a shortened copy of a modern single-arrangement pattern Playlist. Supply the saved revision. Up to four preceding bars can warm up sustained notes and effects before the cut. A short render can differ from continuous playback. FL startup and plugin loading take time.
- `audio` reads an existing aligned `wav` directly, including the effects and automation present in that file. This is the fastest way to inspect a render. Omit `preroll_bars`. For a WAV with no project, provide `bpm` and `meter`. Use a new render after changing the project.
- `sketch` plays pattern notes with a standalone piano by default. Optionally set `voices` keyed by channel. Use for timing and pitches. Muting, effects, automation and internal clip looping may change how the native arrangement sounds.

## Show what happened

Call `fl_ost_review` with the matching project and preview. For a full-song WAV use `wav_start_bar=1`. A preview of bar 9 begins at bar 9. Confusing those positions puts the audio under the wrong notes. Supply `inline=true` only to send the PNG to the client. Otherwise the tool returns a local path and compact report.

```json
{
  "plan": {
    "template": "<absolute FLP path>", "revision": "<revision>",
    "wav": "<bar 9 preview WAV>", "wav_start_bar": 9,
    "bar": 9, "bars": 1, "inline": true, "limit": 4
  }
}
```

Use the FLP alone for a piano roll or the audio alone for waveform and spectral energy. The audio report includes quiet runs measured on 10 ms blocks. Defaults are −60 dBFS and at least 300 ms. Optional `reference` and `reference_seconds` compare against an equally long reference excerpt. Differences are mix minus reference. FFmpeg adds loudness and true peak. The waveform is scaled to the window peak.

Key and one triad per bar are estimates. Interval markers identify overlapping semitones, minor ninths and repeated pitches on the same channel for at least 50 ms. The tool samples one active voice per pitch. Exclude drums or keyswitch channels using `channels` for note analysis. This filter leaves the supplied audio unchanged. Distinguish written rests from quiet audio. Give the user a short list of observations by bar and beat. Preserve intentional tension and silence unless they ask for a change.

## Compact profile

Set `FLSTUDIO_MCP_PROFILE=compact` in the MCP server environment and restart the server. Verify `profile` via `fl_ost_status`. The Claude plugin launcher defaults to compact. The general server entry point defaults to full. Compact mode exposes 15 tools, uses smaller default read pages and summarizes job status. Pass `detail=true` to get complete job results or an explicit `limit` to change page size.

All names below use the `fl_ost_` prefix.

| Task | Tools |
| --- | --- |
| Inspect and protect | status, read, instruments, versions |
| Compose and revise | build, edit, import_midi, perform |
| Check a passage | preview, review |
| Render and mix | render, loop, stems, automix, cancel |

Use `fl_ost_loop` to produce aligned loop regions. Use the optional master and loop settings on `fl_ost_automix` for a combined production job. For standalone mastering, delivery formats, live controls or other advanced operations use the full profile. Compact mode controls tool visibility in this server. It does not sandbox FL Studio or the plugins it loads.
