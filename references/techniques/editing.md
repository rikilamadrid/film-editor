# Editing grammar cards

These cards cover the craft of joining shots. Premiere routes for each technique are in `references/editorial-vocabulary.md`
and `references/premiere.md`, and the measuring and fixing of audio transitions is in `references/audio-aware-editing.md`.
These cards decide **when** to use each technique.

## ED1 · J-cut: the sound arrives first
- **What:** the next scene's sound (voice, ambience, music downbeat) starts 0.3–2 s before its picture.
- **Job:** pulls the viewer forward. The cut feels motivated because the ear already went there.
- **Evidence:** in the CIA film, 34 of the 45 detected isolated cuts had the sound change before the picture, by about
  0.5 s [meas]. J-structure is the norm in the study corpus, not an effect.
- **Build:** N: extend the incoming audio's in-point earlier on its own track (sound-design §3). Measure the overlap in
  context with `audio_qa.py --start/--end`.
- **Timing:**
  - ambience lead 0.5–2 s;
  - dialogue lead 0.2–0.6 s;
  - music downbeat lead 0–0.25 s.
- **Use when:** entering a new place, a new speaker, or a reveal.
- **Leave out when:** the cut itself should shock (ED5); or the incoming sound is ugly or noisy.

## ED2 · L-cut: the sound stays behind
- **What:** the outgoing sound continues under the next picture.
- **Job:** lets a feeling or line resonate while the eye moves on. Reactions read longer than they are.
- **Build:** N: extend the outgoing audio's out-point; fade it under the incoming ambience.
- **Timing:** 0.5–3 s, longer for emotional lines.
- **Use when:** after a laugh, a line or a meaningful sound, cutting to its consequence or a detail.
- **Leave out when:** the next shot has its own strong sync moment.

## ED3 · Sound bridge across places or times
- **What:** one continuous sound (a train, wind, music, a voice) carries the viewer across a cut between places, days or
  eras, or from photo to footage.
- **Job:** compresses travel and time without a title card. Connects the personal to the archival.
- **Build:**
  - A or N: a continuous bed on AMB or MUS spanning the cut.
  - Designed bridges (K graphics + S `air-soft`) only when there is no real sound to carry it.
  - Never label a designed bed as location sound.
- **Use when:** journeys and memories.
- **Leave out when:** the change of world should be felt as a rupture.

## ED4 · Match cut (graphic, movement, eyeline)
- **What:** a cut across two images that share a shape, direction of motion, colour or gaze. Examples:
  - wide-to-wide colour match (Trailer 0:44 [obs]);
  - a cloth wipe as motion-matched cut (NileLife 0:16 [obs]);
  - a binocular point-of-view match (Korea [obs]).
- **Job:** continuity of attention, and wit. Two things become related.
- **Build:**
  - Find candidates with `creative-intelligence.md` relationships, or VLM-supported pairs ("director to confirm").
  - Align by frame in N.
  - Check the join with `render_match.py`.
- **Use when:** the pair means something together.
- **Leave out when:** it would only be clever. One or two memorable matches per film; never a chain of them.

## ED5 · Contrast cut
- **What:** a hard cut between opposites: loud and silent, crowded and empty, official and private, then and now.
- **Job:** argument without words; humour; tension.
- **Build:** N, with a sound cut exactly on the picture cut (no J or L), often into silence or room tone (ED7).
- **Use when:** a point of view on the material is wanted.
- **Leave out when:** the film's register is gentle and continuous.

## ED6 · Rhythm plan: a fast open, a breathing body, a held ending
- **What:** shot length is planned per section, not left to habit.
- **Measured in the corpus:**
  - openings average 1.1–2.0 s per shot;
  - field and travel bodies 1.7–2.5 s;
  - map-led passages 4–9 s;
  - presenter holds up to 28 s;
  - endings slow down, with credits beside held picture.
- **Build:**
  - Write a rhythm line per section in the paper edit (target ASL plus where it changes).
  - Measure the cut with `reference_fingerprint.py` on the export, and compare.
- **Leave out when:** never leave out the plan. But the numbers are not targets to copy: a calm family film may average
  4–6 s. Plan contrast, not speed.

## ED7 · Strategic pause or silence
- **What:** music and effects drop away for 0.5–3 s, leaving room tone or a single real sound. Or a black beat.
- **Evidence:** silences in the corpus are rare and placed at structural points (Utah 25:15.8, JFK credits 27:56 [meas]).
- **Job:** emphasis; lets a moment land; resets the ear before a new section.
- **Build:** A, on the AMB track (never digital zero for long; keep room tone). A black beat in N.
- **Use when:** before the title, before the emotional turn, or after the key line.
- **Leave out when:** used more than 2–3 times in a short film, when it becomes a mannerism.

## ED8 · Montage as time compression
- **What:** a run of short shots (0.5–1.5 s) compressing a process, a day or an era, cut on music phrases rather than every
  beat.
- **Build:** N, from the music map (`music_analysis.py`), with cuts on phrase-internal accents (MU4). One sound bridge
  under it (ED3).
- **Use when:** travel days, preparations, an archive barrage (Banff, about 0.7 s per image [obs]).
- **Leave out when:** the material is a single continuous moment worth staying in.

## ED9 · Wide → medium → detail arrival
- **What:** arrive in a place on an establishing wide, then a human-scale medium, then the meaningful detail. The detail is
  the reason we are here.
- **Build:** N, with the catalogue's shot sizes. Greenland: a tiny subject in a vast frame, then face/place alternation [obs].
- **Leave out when:** the film already knows the place, or the detail is better as the cold open (ST1).

## ED10 · Motivated dissolve
- **What:** a dissolve only where time passes, memory enters, or the two images belong together (e.g. a map dissolving
  onto the exact place, as in Cyprus [obs]).
- **Build:** N Cross Dissolve after checking handles (`premiere.md`). Length 12–30 frames.
- **Leave out when:** it would only smooth a cut that is wrong; fix the cut instead.
