# Cue reference

For a compact loop, pass this object to `fl_ost_bounce`. At 120 BPM the eight beats produce exactly 192,000 stereo frames. Pattern and Playlist track indices start at 1. Channel IDs, note starts and clip starts begin at 0. All times below are quarter-note beats. Live Piano Roll tools instead use bars.

```json
{
  "score": {
    "cue": {
      "title": "Lantern",
      "bpm": 120,
      "parts": [
        {"channel": 0, "pattern": 1, "notes": [[62,0,0.75,99],[69,1,0.45,79],[72,1.5,0.45,85],[77,2,1.4,88],[76,3.5,0.42,61]]},
        {"channel": 1, "pattern": 2, "notes": [[38,0,3.5,87],[34,4,1.8,80],[36,6,1.8,72]]}
      ],
      "clips": [
        {"track": 1, "pattern": 1, "start": 0, "length": 4, "repeat": 2},
        {"track": 2, "pattern": 2, "start": 0, "length": 8}
      ]
    },
    "voices": {
      "0": {"sound": "glass", "reverb": 0.2, "pan": 0.15},
      "1": {"sound": "bass", "gain_db": -6}
    },
    "loop": true,
    "stems": true
  }
}
```

Each note is [MIDI key, beat within pattern, duration, velocity from 1 to 127]. Direct mode needs a voice per used channel. It folds up to three seconds of release into the loop head and scales all stems together. A non-loop includes a three-second tail. Use `length_beats` for intentional trailing space. An absolute WAV is pitched relative to `root` (default 60). Use `sound: "vst:alias"` for a configured instrument and `effects: ["alias"]` for configured VST3 effects. The direct renderer uses its own voices, gain, pan and effects. It ignores FL mixer state.

For `fl_ost_build`, pass a cue instead. On a Windows installation with factory Basic and Metal templates this adds a bass channel to the four existing channels, then places two clips.

```json
{
  "cue": {
    "title": "Patrol",
    "template": "basic",
    "bpm": 112,
    "instruments": [{"bank":"metal","channel":1,"name":"Bass","mixer":5}],
    "parts": [{"channel":4,"pattern":1,"notes":[[38,0,1.5,100],[41,2,0.75,85],[36,3,0.75,84]]}],
    "clips": [{"pattern":1,"track":1,"start":0,"length":4,"repeat":2}]
  }
}
```

Inspect the actual template before assuming a channel number. A bank may also be a trusted absolute FLP or WAV. To reuse a complex VST chain, start with a template that already contains it. Donor copying transfers a channel and its saved state. Project-level dependencies, mixer effects, sample libraries, routing and plugin licenses do not travel with it. Keep external media in stable locations. Optional curves address existing automation channel IDs with increasing [beat, normalized value] points. Use `replace_playlist` and `replace_notes` only when replacement in the new copy is intended.

For batches send `{"mode":"direct","items":[...]}` with the Score objects inside the list, omitting the outer score key. In projects or fl mode each item is a Cue. Batch outputs are separated by index. Keep the client running until the queue finishes.
