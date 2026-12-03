# Creative references, fingerprints and the library

Use this when the director says something like "I love the creative language of this video; analyse it and propose how to apply its principles to my footage", when they want to save a reference, and when writing treatments.

The aim is to learn how a film works and carry over principles. Never copy another creator's footage, graphics, soundtrack or shot sequence.

## 1. Get the reference lawfully

- **Local file the director gives you:** use it.
- **Public URL:** do not download it yourself. Read what the page offers (title, description, transcript, written breakdowns) and say that this is all you have. If the director wants the measured analysis, they download the file where the site's terms allow and give you the path.
- **Openly licensed material** (Creative Commons, public domain): record the licence and attribution in a `SOURCE.md` next to the file.

Keep reference files and their analysis out of footage folders: `<project root>/.film-editor/references/` for a project, `~/.splice87/library/` for keepers.

## 2. Measure

```
python3 scripts/reference_fingerprint.py REFERENCE OUT_DIR --label NAME --frames [--ocr]
```

It writes `NAME.fingerprint.json`, `NAME.fingerprint.md`, one small frame per shot (three for shots of 4 s or more) and a contact sheet. Run time depends on length and resolution: 4.5 s for the 52 s 480p Sintel trailer with `--frames --ocr`, 17.6 s for a 24 s 1080p export.

What it measures, and how far to trust it:

| Feature | Method | Trust |
|---|---|---|
| Shots, shot lengths, shot changes per minute | hard cuts from a per-frame score (`scdet`): "strong" above the threshold, "probable" when a weaker score stands out from its neighbours; plus black-frame boundaries; plus `--cuts-file` | Approximate in both directions. On a 24 s export with a known cut list it found 9 of 10 picture cuts (cuts between similar or dark pictures are the ones missed) and added 4 false cuts in fast action. Slow dissolves are not found at all. Cuts and fades already inside a source clip look like the editor's own. Treat the count, the shortest shot and the mean as rough; check against the frames. When the real cut list is known (your own export), pass it with `--cuts-file`. |
| Possible soft transitions | whole-picture change over half a second inside a shot | A list of times to look at, not a finding. Whip pans, missed cuts, dissolves and fast action all trigger it, and it can miss real cuts. |
| Pacing by fifth, intensity curve | cut rate, movement and loudness, each scaled 0–1 | Built on the shot list, so it inherits its errors. Treat the shape as a hint; the blend is a convenience, not a standard measure. |
| Movement direction and speed | global picture motion at 6 fps | Checked against synthetic pans and tilts. Push-ins, pull-outs and rotation are not measured. |
| Palette, brightness, tonal range, saturation | `palettegen`, `signalstats` | Reliable as description. Letterbox bars add black to the palette. |
| Texture | SI/TI (ITU-T P.910) | Relative only: compare references with each other or with your footage. |
| Loudness, quiet moments | EBU R128, `silencedetect` | Reliable. |
| Tempo, beat grid, cuts on the beat | `music_analysis.py` on the reference's own audio | Tempo is an estimate; bars and phrases are assumed. Compare "on beat" with the "by chance" figure before concluding anything. Speech and effects confuse it. |
| On-screen text (`--ocr`) | macOS Vision on the sampled frames, local | Finds text, position and relative size on the sampled frames, including one per black segment. Misses short titles and animation; does not identify fonts; recognition is not tied to a language, so check accents. OCR text from the director's own frames is content taken from the frames: it falls under the frame-viewing permission. |

## 3. Interpret

Write `NAME.interpretation.md` next to the report (the report itself is rewritten on every run). Rules:

- Mark each statement with its basis: `[measured]`, `[seen in frames]`, `[heard]`, `[from the page text]`, `[inferred]`.
- You may look at the contact sheet and frames of a public or licensed reference. For the director's own footage the usual permission rule applies.
- You cannot hear. Sound design claims need the director's ears, a transcript or a written breakdown; otherwise list them under "not available".
- Never say you watched a film when you had its title, description or frames only.
- Describe mechanisms, not adjectives: "holds wide shots 6–9 s then answers with 1–2 s details" is useful; "cinematic pacing" is not.

Use the director’s stated taste first; ask what they love only when that is materially unclear. Their answer outranks measurements.

## 4. Blueprint

```
python3 scripts/reference_fingerprint.py REFERENCE OUT_DIR --label NAME --blueprint SECONDS --music-json YOUR_TRACK.music.json
```

The blueprint divides the reference into five equal parts and scales them to your film's length: the pace inside each part and where intensity rises and falls. No structure is detected, so the parts will not match the reference's real sections. With your track's analysis the part boundaries snap to your bars or phrases. It keeps the reference's shot lengths (pace reads the same at any length) and changes the number of shots.

Use it as a starting structure in the paper edit, then let the footage and the story override it. Record in `editing/decisions.md` which principles were taken from which reference.

## 4b. Conformance gate: re-measure the cut

```
python3 scripts/reference_fingerprint.py EXPORT OUT_DIR --label v03 --review --cuts-file CUTS.txt
python3 scripts/reference_gate.py OUT_DIR/NAME.fingerprint.json OUT_DIR/v03.fingerprint.json OUT_DIR [--music-json YOUR_TRACK.music.json]
python3 scripts/reference_gate.py --self-check OUT_DIR/NAME.fingerprint.json OUT_DIR/v03.fingerprint.json OUT_DIR
```

It reads the two fingerprints (no media) and writes `v03.conformance.json` and `.md`. Each metric shows the reference value, the export value, the tolerance and PASS, NEAR, MISS or N/A, with a plain hint about what to adjust. It compares cut rate, median shot length, spread (interquartile range over the median), the share of shots under 1 s and over 4 s, the pacing curve (correlation of shot length over normalised time, with the fifth that departs most), time on black, cuts on the beat (only with a beat grid of tempo confidence 1.5 or more, shown next to the share expected by chance), loudness, loudness range, quiet moments and loudness shape, and on-screen text when both films were run with `--ocr`. `--self-check` reads the blueprint inside the reference fingerprint, or a bare blueprint JSON, and compares running time and, for each of the five sections, the number of shots, mean shot length and black, plus the intensity shape. Change tolerances with `--tol METRIC=PASS,NEAR` or `--tolerances FILE.json`. `--strict` exits 2 on any MISS.

**Intent, not only conformance.** Before cutting, write an intent brief and pass it with `--intent BRIEF.md` (or JSON `{"take": [...], "diverge": [...]}`): bullets under a heading with "Take" (what you learn from the reference: "restraint and long holds", "cuts land on phrase starts", "typography enters late and quietly") and under one with "Diverge" (what you do differently on purpose: "our subject is slower"). Plain sentences are matched to measured dimensions by keyword (pace, rhythm_variety, pacing_shape, beat, loudness, quiet, text, black, length). A tag such as `[pace slower]` makes the match explicit. A NEAR or MISS on a dimension the brief diverges on, in the declared direction, is reported as DECLARED-DIVERGENCE. A MISS the brief does not declare is flagged "undeclared: decide whether intentional", and says so when it breaks something the brief takes. Lines no dimension covers ("warmer colour") are listed as not measurable. Keyword matching is crude, so check how each line was read in the report's Intent section.

**Learning is not copying.** The derivation guard reports TOO-CLOSE (mechanical copy risk) when the pacing curve correlates at 0.95 or more and, after scaling both films to the same length, the cut times coincide (80% within 1.5% of the running time), the shot-length sequence is the same, or the five sections keep the same proportions. Re-cut by varying at least `--vary-min` (default 2) of: shot order and lengths, cut placement, section proportions, opening and ending, beat relation. Keep the principle (the rhythm grammar, the hierarchy of long and short, timing relationships such as a hold before a release). The guard sees timing only: it cannot tell copied shots, graphics or music.

**Grammar.** The report states the reference's transferable principles, each beside the measurement it rests on, for example the typical shot against the spread, acceleration toward the end, a quiet stretch before the last cut, an opening hold, the beat relation and when type enters. These are interpretations of numbers, labelled as such. The report ends with the questions numbers cannot answer: does each cut have a reason, does the pace serve the emotion, is the typography hierarchy clear. Answer them yourself from the frames, and from listening where you can, before presenting the cut.

Run it on your own rough and fine cuts before presenting them. A MISS is a question to answer by looking: keep the difference when the story needs it and say so in `editing/decisions.md`. The gate measures resemblance to the reference, not quality, and it inherits every limit of the fingerprint (the shot list most of all; pass the timeline's cut list for the export). It never measures shot content, continuity or how the mix sounds.

## 5. Several references, one original treatment

One reference invites imitation. Select two or three that differ from the authorised brief/library, then combine by dimension: for example structure from one, pacing curve from another, typography from a third. State in the treatment what comes from where and what is new. If two references conflict on a dimension, choose by the brief, not by averaging.

Carry over: structure, pacing shape, the kind of shot that opens and closes, how sound leads picture, how much text and where, palette temperature and contrast.
Do not carry over: specific shots or shot order, a title design, a logo animation, the music, a signature transition used as a trademark.

## 6. The library (`~/.splice87/library/`)

A small, persistent set of references the director has chosen, so their taste is learned once.

- One folder per reference: `library/<slug>/entry.md` (copy `assets/templates/library-entry.md`) plus the fingerprint files. Do not store the video itself unless it is openly licensed; store the URL.
- `library/INDEX.md`: one line per entry (name, creator, what the director likes, project types).
- Add an entry only when the director asks to save one. Write "What the director likes" in their words.
- After a project uses a reference, add a dated line under "Lessons from applying it".
- Before proposing treatments, read `INDEX.md` and open the entries that match the project type. Do not ask again about preferences already recorded there.

Three places for taste, kept separate:

| Where | Holds | Changes when |
|---|---|---|
| `~/.splice87/creative-profile.md` | lasting preferences across all films | The director says yes to "keep this for future projects?" |
| `~/.splice87/library/` | references and what they like in each | they save a reference or a project teaches a lesson |
| `<project>/editing/decisions.md` | choices for this film only | any project decision |

## Contemporary radar and evidence (2026-11-27)

Use `creative-library.md` for the concise portable radar and saved creator studies; `creative-intelligence.md` defines renewal. The current request to establish this library authorises those entries. Preserve user-specific applications and taste in the existing `~/.splice87/library/`; do not build a second media database.

A public player may be inspected through permitted browser playback without extracting/downloading its media. Log URL, player time and the still actually observed; sampled frames do not prove motion or sound. If no player access is available, use creator statements and accessible stills, label them accurately and continue production. Do not invent timecodes or stall the project waiting for reference access. Published chapter labels are navigation locators only.

## Inaccessible inspiration is not a production gate

The director's standing instruction: record an inaccessible inspiration link and continue autonomous discovery of accessible, exceptional finished work. Do not make the director obtain recordings as a prerequisite. Keep personal references pinned and unanalysed until accessible, label evidence honestly, and seek actual visual inspection elsewhere. Delegate discovery and production-ready assets in parallel; translate observations into original editorial choices. Never stop authorised creative production merely because one inspiration source cannot be opened.
