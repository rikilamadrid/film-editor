# Film Editor

An [Agent Skill](https://agentskills.io) that makes a coding agent (Claude Code, Codex) work as **editor and assistant editor** on your personal films in **Adobe Premiere Pro**, with you as the director.

It was built while cutting a real travel film (a YouTube film and an Instagram Reel from about 90 phone clips), and it keeps the editorial judgement, safety rules and tooling that production needed, without that film's media or private details.

## What makes it different

Most "AI video editing" tools render a montage with FFmpeg. This skill does three other things:

- **It edits your real Premiere timeline natively.** It drives Premiere through an MCP connector: clones sequences, places and trims clips, sets keyframes and easing, applies transitions, adds captions, and exports. It reads the timeline back after every change instead of trusting a `success` reply. It never swaps your Premiere edit for an FFmpeg render.
- **It brings editorial judgement, not just operations.** It works through a 13-stage workflow (brief → catalogue → treatments → music → paper edit → rough cut → review → fine cut → colour and sound → platform versions → QA → delivery) with craft references for shot grammar, pacing, music-driven editing without beat-cutting, J/L-cuts, typography and motion design, colour (including HLG → Rec.709 SDR), and sound mixed by function. Every cut needs a reason.
- **It is careful with your project.** Original media is read-only. It backs up the `.prproj` and works on a duplicated sequence, takes checkpoints before structural edits, uses a deny list for risky connector tools, and keeps a single-editor lease so two agent sessions never edit Premiere at once. It never calls an edit, render or export done until it has verified it.

You stay the director: the skill proposes, explains each choice in terms of story and feeling, and waits for your approval at each gate.

## Skills, connectors, scripts and agents

| Piece | What it is | Here |
|---|---|---|
| **Agent** | The model plus its harness, which runs tools | Claude Code or Codex |
| **Skill** | Instructions and resources the agent loads when relevant | this repository: `SKILL.md`, `references/`, `scripts/`, `assets/` |
| **Connector** | An MCP server that gives the agent tools for an application | [prmcp](https://github.com/zahediamrei/prmcp) (MCP server `premiere-connector` plus a Premiere panel), **installed separately** |
| **Scripts** | Local programs the skill runs for measurement and safety | `scripts/`: footage analysis, music and beat analysis, audio QA, export verification, motion-graphics renderer, session leases |

Without the connector the skill still analyses footage, plans and reviews, and checks exports. It cannot touch a Premiere timeline, and it says so.

## Tested platforms

| | Status |
|---|---|
| macOS (Apple silicon), Claude Code | **Tested**: discovery, scripts and the full test suite |
| Adobe Premiere Pro 26.3 through prmcp | **Tested** live in a disposable sandbox project (editing, keyframes, transitions, captions, exports). See `references/capability-matrix.md` for each technique's status |
| Codex | Project adapters provided; global discovery from `~/.agents/skills` **not yet verified** |
| Windows, Linux | **Untested.** The Premiere-side scripts (`*.swift`) are macOS-only |

## Requirements

**Required**

- An agent that supports Agent Skills (Claude Code; Codex expected).
- Python 3.11+ (standard library only, no `pip install`).
- `ffmpeg` and `ffprobe` on `PATH` (`brew install ffmpeg`).

**For Premiere editing**

- Adobe Premiere Pro (tested on 26.3).
- [prmcp](https://github.com/zahediamrei/prmcp) installed following its README: Node.js, its MCP server and the **Premiere Connector** panel (Window → Extensions → Premiere Connector).

**Optional**

- Swift (Xcode command-line tools) on macOS for `motion_render.swift` (titles and motion graphics rendered as ProRes 4444 with alpha) and `ocr_frames.swift`.

## Install

Clone the repository wherever you keep projects, then run the installer:

```sh
git clone https://github.com/rikilamadrid/film-editor.git
cd film-editor
./install.sh            # link into ~/.agents/skills and ~/.claude/skills
./install.sh status     # show what is linked where
```

The installer only creates symlinks, so there is one copy, which is this clone:

```
~/.agents/skills/film-editor  ->  <your clone>                    (Codex and other Agent Skills clients)
~/.claude/skills/film-editor  ->  ~/.agents/skills/film-editor    (Claude Code)
```

- **Extra Claude Code profiles:** `./install.sh --claude-dir ~/.claude --claude-dir ~/.claude-other`
- **An existing install in the way:** the installer stops and changes nothing. After comparing, `--replace-existing` moves the old folder to `~/.film-editor/backups/`. It never deletes it, and never puts it in a skills folder where it would load twice.
- `--dry-run` shows what would happen.

**One project only:** don't install globally. Link the skill into the project instead: `ln -s <your clone> "<project>/.claude/skills/film-editor"`, or run `python3 scripts/session.py link --project "<project>"` (see below), which adds the connector and deny-list adapters too.

### Update and uninstall

```sh
./install.sh update      # git pull --ff-only, then re-check the links
./install.sh uninstall   # remove only the links that point to this clone
```

## Connect Premiere Pro

1. Install prmcp and open its panel in Premiere.
2. Tell the skill where the server is, once per machine. This writes `~/.film-editor/connector.json`:
   ```sh
   python3 scripts/session.py connector --node "$(command -v node)" --server /path/to/prmcp/dist/server.js
   python3 scripts/session.py connector --check
   ```
3. Set up each film project folder (it must contain your `.prproj` or a `CLAUDE.md`):
   ```sh
   python3 scripts/session.py link --project "/path/to/My Film"
   ```
   This adds `.mcp.json` (Claude Code) and `.codex/config.toml` (Codex) for the connector, `.claude/settings.json` with the deny list of ten risky connector tools (arbitrary ExtendScript, save-as, close project, relink, proxies, scratch disks, metadata writes, third-party voice generation), and a link to the skill. An existing file that differs is never overwritten; `link` reports it for you to merge by hand.
4. Open the agent in the project folder and approve the `premiere-connector` server when asked.

## Start an editing session

Open your agent in the film's project folder and say what you want. The skill:

1. reads the project's `CLAUDE.md` and `editing/state.md` (the resume point);
2. checks the session register and takes the project lease (`scripts/session.py status`, then `claim`);
3. confirms Premiere has the right project open, checks disk space, and tells you where things stand.

Useful openers: `/film-editor resume`, `/film-editor brief`, or simply describe the film.

Your taste is kept in `~/.film-editor/` (or `$FILM_EDITOR_HOME`): `creative-profile.md`, `sonic-profile.md`, `working-preferences.md` (put your name there if you want to be addressed by it) and a reference library. These files grow from your feedback and only change with your permission.

## Example requests

- "Review this travel reel and suggest a more cinematic opening." It reviews the export and gives three opening treatments that differ in kind, each with its reason. A chosen one is built on a cloned sequence.
- "Edit these clips into a 30-second vertical sequence." It catalogues the clips, favouring native portrait footage, and writes a paper edit for approval. Then it builds a 1080×1920 sequence in Premiere and exports it for QA.
- "Improve the pacing and typography of this Premiere timeline." It reads the timeline, proposes specific trims and title treatments, applies them on a versioned duplicate, and verifies them with frame exports.
- "Inspect the color pipeline and correct an HLG-to-SDR export." It checks source and export colour tags with ffprobe, proposes Premiere's native SDR Conform for the HLG sources (settings are per source, not a universal grade), re-exports, and verifies the export is Rec.709 SDR with `verify_export.py`.
- "Add tasteful, frame-accurate motion graphics to this sequence." It renders titles with eased keyframes as ProRes 4444 with alpha on macOS, places them on the timeline, and checks entry and exit frames.
- "Mix this for YouTube." It organises tracks by function, designs transitions, measures each passage in context, and runs the audio gate. You make the listening judgement; the skill never claims to hear.

## What it will not do

- Modify, move, re-encode or delete your original media.
- Save over your main `.prproj` without asking, or edit a sequence marked `APPROVED`.
- Run arbitrary ExtendScript or bypass the connector's deny list.
- Claim an edit or export succeeded without re-reading the timeline or measuring the file.
- Send your footage, frames or audio to a cloud model unless you have approved it for that project and environment.
- Claim music rights it cannot verify.

## Limitations

- Premiere's own Legacy and Essential Graphics titles can't be scripted. Text comes from `add_text` (rendered images), `.mogrt` templates or the Swift motion renderer.
- Many connector tools are available but marked unverified in `references/capability-matrix.md`. The skill dry-runs them or tries them on a clone first.
- Agents cannot listen. Loudness and spectral measurements inform the mix; you judge it by ear.
- The session leases and register are a cooperative record between agent sessions, not a security boundary.
- macOS only for the Swift renderer. Windows and Linux are untested.

## Troubleshooting

| Symptom | Check |
|---|---|
| The skill doesn't appear | `./install.sh status`; in Claude Code, `/reload-skills` or restart. |
| `get_status` says not connected | Premiere running, panel open (Window → Extensions → Premiere Connector), and only one session using port 8095. |
| `link` prints `NOT SET` | Run `session.py connector --node ... --server ...` first. |
| `link` prints `SKIPPED` | A project file already exists and differs. Merge the deny list into it by hand. |
| A script says `missing dependency: ffmpeg` | `brew install ffmpeg`. |
| `status` says another session holds the lease | Another agent is editing. Work read-only or close it; hand off with `session.py handoff`. |

## Development

```sh
python3 tests/test_skill.py      # structure, spec, installer, adapters, dependency and publication checks (CI)
python3 tests/test_audio.py      # audio scripts on synthetic signals (needs ffmpeg; CI)
python3 tests/test_session.py    # session leases; must run inside a Claude Code or Codex session (local only)
```

CI also runs the official [`skills-ref`](https://github.com/agentskills/agentskills/tree/main/skills-ref) validator and a secret scan. Before publishing, also run the publication scan with a local list of private words: `FILM_EDITOR_PRIVATE_DENYLIST=~/private-words.txt python3 tests/test_skill.py -k publication`. Keep that list out of the repository.

## Credits and licence

The Premiere connector is [prmcp](https://github.com/zahediamrei/prmcp) (MIT), itself based on [antipaster/Adobe-Premiere-Pro-MCP](https://github.com/antipaster/Adobe-Premiere-Pro-MCP). It is a separate project and is not included here. Filmmakers and creators named in `references/` are cited as public references; their works are not included.

Licensed under the [MIT License](LICENSE).
