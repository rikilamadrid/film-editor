# Sound design

Sound is half the film. A cut is not finished because its picture works; it is finished when its sound world is continuous, intimate and comfortable. Use this from the paper edit onward, with `references/sound-mixing.md` for engineering and loudness and `references/sound-and-music.md` for music.

**Honesty rule.** No agent can listen. Measurements, waveforms and level plans are not a listening review. Mark every perceptual claim (harsh, warm, cohesive, masked) as *inferred*, and leave the heard judgement to the director.

## 1. Roles

For any film with real sound, treat audio as its own set of workstreams (see `references/orchestration.md`). One agent may hold several roles, but say which role a decision comes from.

| Role | Owns | Delivers |
|---|---|---|
| **Sound designer** | the acoustic world: DIA, LOC, AMB and SFX events, J/L offsets, the foreground map | `sound-design-vNN.json` (events with source, src_in, rec_in/out, level, fades, reason), `foreground-vNN.json`, a list of source problems with times |
| **Music editor** | the music's structure and breathing: splices on phrases, entrances, recessions, absences | `music-vNN.json` (segments, crossfades, gentle volume curves in dB with reasons) |
| **Mixing engineer** | corrective processing per source, levels, automation, the final XML and an offline reference mix | `processing-vNN.json`, `<film>_vNN.xml`, `mix-reference-vNN.wav`, an `audio_qa.py` report |
| **Independent audio reviewer** | a critique that did not make the mix: technical and creative | timestamped problem list, matched-loudness A/B against the previous version, challenges to decisions, a plain statement that it cannot listen |

Write the **foreground map** first: a time-ordered list of who leads (music, a voice, ambience or silence) and why. Every other plan reads it.

## 2. A timeline organised by function

Track order, top to bottom: **DIA** (dialogue and personal moments), **LOC** (original location sync), **AMB** (continuous beds from original recordings, room tone), **SFX** (designed accents), **MUS** (music). One function per track; two tracks of a function at most. Name tracks in the plan (`tracks-vNN.json`): Premiere ignores XML track names, so the Premiere operator renames them after import.

Never leave the mix as pre-rendered stems if the director may want to adjust it. An editable per-clip timeline with clip gain and keyframes is the deliverable.

## 3. Continuous acoustic environments

- **The audience should not hear every video cut.** Do not switch each clip's sound on and off with its picture. A place has one continuous bed that runs under all its shots.
- Build each bed from the place's own recordings (the quietest, steadiest stretches), joined with 0.5–2 s Constant Power crossfades. Fill gaps with room tone from the same source, never digital silence.
- Change the bed when the place changes, with a J-cut (the next place heard 0.3–1 s early, or 1–3 s for a scene bridge, 6–10 dB under until the cut) or an L-cut (the old place trailing under the new picture).
- Lay sync sound (LOC) over the bed only where it adds something: a voice, a laugh, a footstep, a door, a passing scooter.
- Compositions, photographs and graphic plates still sit in a place: carry its bed under them, a little lower.
- Recipes: J/L-cuts in `premiere.md` §4 (connector) or as offsets in the XML plan (`sound-mixing.md` §6).

## 4. Personal moments lead

Conversations, real laughter, a reaction, a kiss, a playful gesture and its natural sound are sometimes the principal focus. When they are:

- the voice or the sound leads; the music recedes (8–12 dB under for a location moment, 12–18 dB under speech) or stops on a phrase ending;
- never bury them under music or decorate them with effects;
- let the action finish (the whole moonwalk, the whole laugh);
- keep their background: a voice with its street around it reads as real, a voice isolated by heavy noise reduction does not.

### Natural sound emphasis and sound bridges

Validated in two personal productions (see `references/subject-and-action.md` §7 and §10):

- **Lift the room, dip the music.** For a make, a laugh or a cheer, raise the natural sound (about +6 dB) and dip the music (about −6 dB) around it, instead of raising everything. Apply the per-shot peak cap after the lift (`scripts/edit_build.py` does) and check true peak in the export.
- **Natural-sound intro.** Let a place's own sound (a gym, a whistle, a street) open a sequence before the cue enters.
- **L-cut under cards.** Keep the outgoing shot's sound running under a chapter card or title, so the card is heard as part of the scene.
- **J-led sound and delayed picture.** Start the next shot's sound early (`a_lead`) to pull the viewer across the cut, or hold its picture back (`v_delay`) while its sound leads. Fade the lead in over most of its length; never start it on a hard edge.

## 5. SFX with restraint

Designed sound is welcome only where it has a job:

- an interface gesture the film itself shows (a player, a Play click);
- graphic compositions and postcard transitions;
- a meaningful match cut;
- photo sequences (a shutter belongs to a photograph);
- a few selected accents.

Not every movement or cut needs a sound. No whoosh, impact, click or riser packs. Every effect sits inside the film's acoustic world: below the real ambience in level, matched in space (a little of the bed's reverb, never dry and bright on top). List every sound that was not recorded on location, with its source and licence.

## 6. Silence and contrast

- Quiet is an event. A held quiet bed with one small sound, 2–4 s, entered on a phrase ending, makes the next entrance count.
- Unnatural silence (a digital drop to nothing inside a scene) reads as a fault. `audio_qa.py` flags it.
- Energy is not loudness. Contrast, rhythm and a well-placed entrance give energy; level does not.

## 7. Checklist before handing to the mix

- Foreground map written; music editor has read it.
- Every place has a continuous bed; no video cut is audible as a sound cut unless it is designed (say why).
- Personal moments listed with times, each with its lead and the music's behaviour.
- Each SFX listed with its job; anything without a job is removed.
- Source problems listed with times: wind, handling, clipping, harshness, noise-floor jumps, hum, rumble.

## 8. Timeline cue plans (`scripts/sound_plan.py`)

Status: K-level. Synthetic tests only (`tests/test_sound_plan.py`); not yet used in a production; no claim of listening.

A plan lists sounds for **picture events** on the edit timeline (a door, a reaction, a cut, a reveal, a joke beat, a transition). It exists to prevent one failure: dozens of effects whose positions were never specified. Every cue has:

- `id`, `anchor` {`event`: what is seen or heard, `t`: timeline seconds **or** `ref`: an event id from the plan's `events` / `--events`};
- `purpose` (impact, anticipation, transition, texture, comedic, reveal, ambience-bed, foley, silence, music-sync) and a non-empty `why`;
- `relation` sync | lead | lag with `offset_ms` (a whoosh leads a cut by 4–8 frames; an impact lands on the frame);
- `duration`, `gain_db`, `fades` {in_ms, out_ms, shape}, `frequency` {highpass_hz, lowpass_hz, notes}, `spatial` {pan, width};
- `source`: `location` (ref to the original recording, `authentic: true`), `library` (file + license), `synth` (an `sfx_synth.py` category) or `silence`; `dialogue` {protect, duck_db}; `music` {relation under | replaces | hits-beat, beat_t}.

Rules (`check`): a cue that does not resolve to a time is reported unplaced and dropped, never kept silently. At most one designed onset per 1.5 s in any 10 s window (configurable), per-purpose spacing, impact and comedic in sync within ±1 frame, anticipation leads, designed cues over dialogue protect it and duck ≥ 6 dB, cues past the film's end dropped, library files carry a license. Busy plans without a silence get a warning. Only location recordings are authentic; voices and reactions are never invented (voice / reaction sources and designed files named as such are refused).

```
python3 scripts/sound_plan.py from-events events.json --tone comedic --duration 95 --out plan.json   # small starter plan
python3 scripts/sound_plan.py check plan.json --dialogue dialogue.json --duration 95                # exit 2 on problems
python3 scripts/sound_plan.py render plan.json --duration 95 --out sfx.wav --seq-in 0 --fragment sfx.audio.json
```

`render` mixes only synth cues into the stem (through `sfx_cues.py`); location and library cues become their own `audio[]` items in the native_build fragment (roles `location`, `location ambience`, `secondary sfx`), editable in the timeline with authentic/designed kept. `from-events` proposes about one cue per 4 s at most (calm and nostalgic: per 8 s), whooshes only for whip, speed-ramp and camera-motion transitions, and location beds and reactions only from the event's own audio. The editor edits the plan; a human listens.
