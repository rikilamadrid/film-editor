# Sound and music

Extends sections 5 and 7 of `references/craft.md` and section 4 of `references/advanced-craft.md`. Use it at stage 5 (soundtrack), stage 7 onward (cutting) and stage 10 (music supervision). Sound design and mixing have their own references (§5). Sources and evidence levels: `~/.film-editor/research/music-sound.md`.

You cannot hear. Every judgement of sync, level and feel is the director's. Your part is to prepare a correct map, place things precisely, measure what can be measured, and say which is which. Numbers are starting values at 30 fps.

## 1. The music map, confirmed by ear

`scripts/music_analysis.py` gives a reliable tempo and beat grid on steady, produced music. Its bar 1, metre (assumed 4/4), phrase starts and sections are assumptions. They drive the whole structure, so confirm them before cutting:

```
python3 scripts/click_track.py TRACK <project>/.film-editor/music/TRACK.music.json OUT.wav [--shift-beats N]
```

This writes the song with clicks on it: a high click on each assumed bar start, a double click on each phrase start, a soft click on other beats. The director listens for a minute and says "right", "the bar starts one beat later" (`--shift-beats 1`), or "it is in three". Record the confirmed map in `editing/decisions.md`. Until then, call the map provisional in everything you write.

If the track is live, acoustic or rubato, the grid will drift: say so, and work from markers the director places by ear. A neural beat tracker (beat_this) is an optional extra that needs their approval to install; it is not needed for steady tracks.

## 2. Cutting to music

- **Plan by phrase.** One visual idea per four- or eight-bar phrase; changes of place or energy on section boundaries. Choose the shots inside a phrase from the picture, not from the grid.
- **Do not cut every bar.** In a study of 548 official music videos (Prétet et al., 2021) the average shot was 4.76 s against an average bar of 2.30 s; the commonest shot length matched the beat in about two thirds of the clips and the bar in about one fifth. That cuts met bar lines only a minority of the time is our inference from those figures, not a result. Cutting every bar line is more mechanical than a music video.
- **Vary shot length inside every phrase.** Never more than three consecutive cuts on the same beat position.
- **Keep exact downbeat cuts for structure:** a section entry, a drop, the title, the first shot after a rest. One or two per sequence.
- **Hit with an action, not a cut.** A step, a door, a turn or a splash peaking on the accent is stronger than a cut there. Slip the shot so the event lands on or just before the beat.
- **Early, never late.** When a cut must hit a beat, put the new shot's first frame one or two frames before it. Snap each cut to the frame nearest its own beat time; never step by a rounded frames-per-beat value.
- **Build and release.** Shorten shots across a phrase (two bars, one bar, two beats), for one phrase at most and no shorter than about 8 frames. Follow a peak with a hold of at least two bars.
- **Rests are events.** Put the key image, a location sound or black in the music's own gaps.
- **Check yourself.** After a cut, run `reference_fingerprint.py` on the export and report the share of cuts on the beat and on bar starts, section by section.

## 3. Editing the music

- Lock the track's real ending to the end of the film and its real start to the beginning; join in the middle at matching bars (same kind of section, same bar position), removing whole multiples of four or eight bars.
- Join just before a downbeat with a very short fade, or with a 0.5–2 s crossfade centred on the bar line for sustained material. Never inside a held note, a reverb tail or a sung word, and never across different keys.
- End on the composed ending and let it ring 2–5 s. A fade-out is the last resort; say when an ending was manufactured.
- The director auditions every join.

## 4. Selective music supervision

Music is one voice among several, not wallpaper. Read the sound designer's foreground map first.

- **Introduce it deliberately:** an entrance on a gesture, a cut or a phrase start, never a fade-in from nothing at a random point.
- **Let it breathe:** dominant in montages and graphic sequences; receding for conversations, intimate moments and interesting ambience; absent in some passages.
- **Re-enter on phrase boundaries,** and leave on phrase endings or a composed rest. No start-stop without a reason.
- **No mechanical ducking:** recessions are gentle curves with reasons (`sound-mixing.md` §3). No pre-rendered ducking baked into a stem; keep the music as editable segments with keyframes.
- **Make a commercial track feel edited into the film:** splices on matching bars (§3), crossfades on bar lines, its own ending at the film's end.
- The music editor writes `music-vNN.json`: segments (src_in, rec_in, rec_out), crossfades and volume curves in dB, each with a one-line reason.

## 5. Sound design and mix

In their own references: `references/sound-design.md` (roles, functional timeline, continuous ambience, J/L practice, SFX restraint, silence) and `references/sound-mixing.md` (corrective processing, levels, dynamic range, mastering targets, the gain-only loudness step, matched-loudness A/B, the FCP XML audio route, audio QA). Targets: YouTube −16.5 LUFS (−17 to −16), Reels −16 (−17 to −15), true peak ≤ −2 dBTP. Audio-aware music entries, exits and transitions: `references/audio-aware-editing.md`.

## 6. Rights

General information, not legal advice. Do not place a track in a final cut without a licence record in `editing/decisions.md`: track, artist, source URL, licence and version or plan, date, proof, credit line, permitted use.

- Creative Commons treats syncing music to picture as an adaptation, so **NoDerivatives (ND) tracks cannot be used** in a published film. Flag ShareAlike and NonCommercial.
- YouTube Audio Library clearance is stated for YouTube only. Instagram's library covers music added inside the app.
- For a commercial song, say plainly that the result on upload (claim, mute, block) cannot be known in advance. The decision is the director's.
