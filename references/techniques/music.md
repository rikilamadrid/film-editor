# Music supervision cards

These cards work with `references/sound-and-music.md` (confirming by ear, cutting without beat-cutting, edits, rights) and
`scripts/music_analysis.py` (beats, phrases, sections). **No agent can hear.** Moods inferred from tags and
measurements are proposals for the director's ears.

## MU1 · A music identity for each film
- **What:** before searching, write the film's musical identity in `editing/creative-direction.md`. Cover:
  - instrumentation family (e.g. felt piano and tape pulse; nylon guitar and brushes; analogue synth arpeggio;
    field-recorded percussion; post-rock guitars);
  - tempo band;
  - texture (sparse/dense, dry/wet);
  - era or region connection;
  - what the music must **never** be (e.g. "no epic trailer drums, no generic ukulele, no chamber strings by default").
- **Directions to consider (not a menu to cycle):**
  - indie electronic/downtempo (movement, curiosity);
  - ambient pulse (thinking beds);
  - lo-fi or instrumental hip-hop (personal, playful);
  - modern jazz (cities, wit);
  - post-rock (journeys that build);
  - regional instruments, sourced respectfully, when the place calls for them (credit the musician);
  - minimal piano or guitar (family, memory);
  - experimental or field recordings (sound-led films).
- **Why:** the old default (chamber music, generic royalty-free) came from searching before deciding.
- **Leave out when:** the director supplies the music; then the identity describes how to cut it.

## MU2 · Thinking vs feeling music
- **What:**
  - **thinking** music is neutral, steady and low in the mids, sitting under information (maps, documents, process);
  - **feeling** music is melodic, dynamic and emotional, earned at turns.
- The director's own stated method alternates them and "earns" the feeling cue; the channel's score is bespoke [written
  sources, see the reference study]. Copy the structure, never the music.
- **Build:**
  - Mark each paper-edit section T or F.
  - Thinking beds: 70–110 BPM, sparse, no lead melody.
  - Feeling cues enter on a phrase, at an emotional turn, usually after a short pause (ED7).
- **Leave out when:** a pure mood piece or music video (it's all feeling, shaped by dynamics).

## MU3 · Spotting: where music starts, turns and stops
- **What:** decide the music's entry, change and exit points like a supervisor, not wall-to-wall underscore.
  - Music enters on the question, not the title.
  - It changes when the story changes subject or place.
  - It drops out before a reveal or a personal moment.
  - It resolves with the element the film held back (a melody, a drum, a major chord), then a tail or silence.
- **Job taxonomy [inf]:**
  - **curiosity:** sparse pulse or mallet motif, rising filter;
  - **movement:** steady groove, cut on bar lines;
  - **tension:** a drone or pedal, quickening, then out;
  - **reflection:** long sustain, 60–80 BPM;
  - **resolution:** the withheld element, then a clean tail.
- **Build:** a spotting table in the paper edit (time, job, cue, entry/exit technique); `music_analysis.py` phrase and
  section times; J-cuts into downbeats (ED1).

## MU4 · Phrase-true music edits
- **What:** edit music at bar or phrase boundaries with crossfades of 10–60 ms on matching beats; never chop
  mid-phrase. Shorten by removing whole phrases; end on a real ending or a designed tail.
- **Build:** A, with phrase times from `music_analysis.py`; verify with the click and phrase map and the director's ears.

## MU5 · Rights tiers: inspiration, temp, cleared
- **Three tiers, kept apart in `editing/music-cues.md`:**
  - **inspiration** (a reference only, never in the timeline);
  - **temp** (an audition, labelled TEMP in the clip name; never exported for publication);
  - **cleared** (with licence evidence: the track page URL, the licence (CC BY or CC0, never NC or ND for
    publication), a snapshot date, and the attribution text).
- **Pitfalls:**
  - Content ID can claim CC tracks: keep the evidence.
  - A public-domain composition is not a public-domain recording.
  - Some catalogues mix NC tracks into search results.
  - YouTube Audio Library terms may not travel off-platform.
- **Sources** (licence clarity in the private research; check each track page every time):
  - Free Music Archive (per-track CC BY or CC0, MP3 320);
  - ccMixter (CC BY 3.0; credit is three lines);
  - Internet Archive netlabels;
  - Musopen (public-domain recordings);
  - the paid libraries the director subscribes to (Musicbed, Artlist, Epidemic, Soundstripe, Uppbeat: subscription
    terms decide what stays licensed).
- **Quality:** prefer lossless or 320 kbps masters; measure with `music_measure.py`.
