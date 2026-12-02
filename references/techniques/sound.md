# Sound design cards

House rules live in `references/sound-design.md` (roles, DIA/LOC/AMB/SFX/MUS, continuous ambience, SFX restraint,
silence) and in `references/sfx-vocabulary.md` (the original procedural SFX library and palettes). These cards connect
sound to the new graphics and the editorial techniques.

## SD1 · Sound has a job (the SFX vocabulary)
- **Pair each graphic action with a sound only when the sound makes the action physical:**

  | Graphic action | Sound |
  |---|---|
  | photo lands | `paper-land` or `tap` |
  | map marker | `pin` |
  | line or route draws | `pen-draw` for its exact duration |
  | circle | `circle-scribble` |
  | page or document | `page-turn` |
  | freeze into a photo | `shutter` (only if a camera was there) |
  | typewriter label | `typewriter-key` |
  | title landing | `soft-impact` or `tick` |
  | long camera move | `air-soft` (rarely; one per 4 s at most) |
  | reveal | `swell` (rarely) |

- **Palettes:** `paper` (tactile), `digital-minimal` (dry ticks) or `silent`, set by the style.
- **Leave out when:**
  - the music already accents that moment;
  - dialogue is speaking;
  - more than about 2 effects per second;
  - repeated identical sounds (variants rotate automatically).

## SD2 · Graphic sound sync from cues
- **What:** every rendered graphic writes a cue sheet (`--cues`). `sfx_cues.py` turns it into a stem that is
  sample-accurate to the motion, with spacing limits, humanised gain and pitch, and pan from the layer's position.
- **Build:** `motion_kit.py render … --sfx` writes `sfx.wav` and `sfx.audio.json`; `native_build.py` places the stem
  on the SFX track under the graphic. The stem sits about 12–20 dB under dialogue (short-term max ≈ −30 LUFS by
  default).
- **Verify:** `audio_qa.py --start/--end` around the graphic in context, and the director's listening note
  (`audio_qa.py feedback`).

## SD3 · Continuous place, honest ambience
- **What:** each place keeps one continuous ambience across its cuts. Transitions between places use J/L bridges
  (ED1–ED3).
- **Honesty:** generated room tones or third-party field recordings are designed sound. They are never presented as
  location recordings, and the decisions log names them.
- **Leave out when:** the place's own sound is good. Never replace real ambience with a designed bed for convenience.

## SD4 · Original sound recovery under music
- **What:** archival clips (or the director's old edits) with music baked in can sometimes recover their dialogue or
  ambience by source separation (Demucs, MIT; the repository was archived in 2025, so pin a version). Then the film's
  own music can replace the old track.
- **Build:** optional and local; it needs the director's approval for the clip. Label the output "separated, artefacts
  possible", and A/B it at matched loudness. Never claim the result is the original recording.
- **Leave out when:** the separation leaves audible artefacts in the speech band, or the original music is part of the
  memory.
