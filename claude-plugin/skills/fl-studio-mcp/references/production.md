# From an editable FLP to a finished loop

## One native mix job

Use `fl_ost_read` on the latest saved project and check the channels, automation, tempo and Playlist. Keep the original samples accessible. Use a trusted song-mode FLP on Windows with FL64 and FFmpeg available. Test a short cue before large jobs. Launching FL loads the project's plugins and can open dialogs.

This `fl_ost_automix` example assumes two active rack channels in a 120 BPM song with at least four beats and 50 ms of continuing performance. Substitute the project path, revision and actual channel IDs.

```json
{
  "plan": {
    "template": "<absolute FLP path>",
    "revision": "<64 hex characters from fl_ost_read>",
    "groups": [
      {"name":"Kick","channels":[0],"relative_db":0},
      {"name":"Clap","channels":[1],"relative_db":-3}
    ],
    "target_lufs": -22,
    "ceiling_dbtp": -2,
    "minimum_seconds": 2.05,
    "passes": 3,
    "master": {"target_lufs":-18,"ceiling_dbtp":-1.5,"limit_db":2},
    "loop": {"bpm":120,"beats":4,"mode":"crossfade","post_ms":50}
  }
}
```

Keep the server running. Poll `fl_ost_status(job)` until the job leaves queued or running. Use `fl_ost_cancel(job)` to stop between passes. Check the manifest even on failure.

1. **Balance** — omit groups to adjust only the master. Otherwise choose 2–8 disjoint groups of active instruments with unautomated rack volume. Use the musical role to choose each relative level. In the example the isolated clap should measure 3 dB below the kick over the whole song. Sparse parts, shared effects and sidechains affect those measurements. Equal RMS is rarely the goal for a full arrangement.
2. **Native renders** — compare `baseline` with `selected`. The job measures isolated groups, tries attenuating louder sources, checks the resulting spread and rejects a worse balance or increased peak excess. It makes up to five master fader corrections, without exceeding unity. Each pass renders a separate FLP. Allow time and disk space for up to 23 renders. A timeout stops the job without killing FL.
3. **Results** — `selected.project` and `selected.wav` belong together. Check `balance_met` for a residual group spread within 1 dB, measured before master fader adjustment. Check `target_met` for the native mix within 0.5 LU and below the peak ceiling. To match integrated loudness, provide `reference` instead of `target_lufs`. This does not match the reference's tone or instrumentation.
4. **Optional finishing** — `master` and `loop` run in that order on the chosen WAV. Omit either or both when unnecessary. Check `master.target_met` separately. Only use `final_wav` from a successful job. The loop region may differ in loudness from the complete master. Inspect its metrics. The optional finishing steps leave the selected FLP editable and unchanged.

A safe result can miss the loudness target. Report that explicitly. If FL is already at unity, consider a separate master. Never use extra gain to disguise a clipped source. Arrange a listening check for timbre, dynamics and transitions.

## Finishing an existing render

- `fl_ost_master` takes the same master settings plus `path` inside `plan`. It accepts WAV, FLAC and AIFF at 32–96 kHz. It starts with gain only. Optional settings include up to six EQ bands (`frequency`, `gain_db`, `q`), stereo `width`, compressor `ratio`, `threshold_db`, `attack_ms`, `release_ms` and limiter drive allowance `limit_db`. The output is a measured 24-bit WAV at the original sample rate and frame count. Compare `before`, `metrics`, `attempts` and `source_full_scale`. FFmpeg performs this processing outside the FLP.
- `fl_ost_loop` takes the loop settings plus `paths` containing a mix or aligned WAV stems. Supply the same sample rate and downbeat for all stems. `start_beat` starts at zero, and one beat means a quarter note. `save_intro` also writes the music before that beat. `cut` uses no extra audio. `crossfade` blends continuing post-roll into the loop head. `wrap_tail` folds a decaying effects tail into it. Both need actual audio after the loop for `post_ms`. All stems receive a shared sample-peak trim. Avoid independently mastering stems. Check their sum and listen across the seam and intro transition.

## More expressive performances

For `fl_ost_perform`, start with a preview. This selects one pattern and channel on a saved copy. Adjust `low` and `high` to exclude keyswitches. Select onsets from `start` up to, but excluding, `end`. Each use of the pattern changes together.

```json
{
  "plan": {
    "template": "<absolute FLP path>",
    "revision": "<64 hex characters from fl_ost_read>",
    "pattern": 1, "channel": 4, "seed": 17,
    "grid": 0.5, "strength": 0.4, "swing": 0.08,
    "strum_ms": 12, "order": "alternate",
    "timing_ms": 5, "velocity_jitter": 4, "gate": 0.95
  },
  "preview_only": true
}
```

Review `changed`, `preview` (first 24 edits) and `overlapping_pairs` among selected notes. Use the same seed and revision with `preview_only=false` to commit. A no-op creates no file. Timing uses the base project BPM. Check pattern boundaries and articulation before rendering.

## MIDI expression and automation

- Inspect using `fl_ost_import_midi` with only a local MIDI path. For tempo changes supply `flatten_bpm` on inspection and import. It preserves elapsed time to FL tick precision on one fixed tempo grid. One constant MIDI meter transfers. Split changing meters into separate sections. The original tempo map does not transfer.
- Set `sustain=true` to extend notes under CC64 until release, retrigger or song end. Inspect `extended_notes`. Track names, program selection and unassigned controls are omitted.
- With instrument `mapping`, optionally add `controls`. For example, `[{"midi":0,"source":"pan","target":"channel_pan","track":9}]` maps CC10 to a new lane on track 9. Other sources are pitch wheel (`pitch`), CC1 (`modulation`), CC7 (`volume`) and CC11 (`expression`). Targets include `channel_pitch`, `channel_volume` and `generator_param` with an exact plugin label and verified parameter number. Choose a dedicated rack channel per controlled MIDI channel and a free track per lane. Verify pitch range and set normalized `minimum` and `maximum` to taste.
- In `fl_ost_edit` automation entries, add `"shape":{"kind":"smooth"}` for curved transitions or use `ease_in`, `ease_out` and `hold`. For periodic movement use exactly two points. For example, `"points":[[0,0.25],[8,0.75]],"shape":{"kind":"sine","cycles":4,"resolution":16}` moves between those values four times over eight beats. `triangle` and `pump` also repeat. Shapes are approximations built from up to 2,048 points. Pump follows a fixed rhythm independent of audio input.
- New lanes need a compatible FL 2024/2025 project and the factory SFX transitions seed. Follow [saved project editing](studio.md) for automation addresses and safety checks.
