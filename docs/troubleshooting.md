# Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| The agent doesn't know the skill | Not linked for this profile | `./install.sh status`. If you use several Claude Code profiles (`CLAUDE_CONFIG_DIR`), add `--claude-dir <that folder>`. In Claude Code, `/reload-skills` or restart |
| `install.sh` prints `IN THE WAY` | An older copy or a link to elsewhere exists | Compare it with your clone, then `./install.sh --replace-existing` (it's moved to `~/.film-editor/backups/`) |
| `link` prints `NOT SET` (exit 3) | Connector paths not recorded | `session.py connector --node … --server …` |
| `link` prints `SKIPPED` (exit 2) | A project file differs from the adapter | Merge by hand, keeping the ten denied tools |
| `link` refuses the folder | Not a project root, or a footage folder | Point at the folder with the `.prproj` or `CLAUDE.md` |
| `startup` exits 2 with "names no active project" or "not '…prproj'" | No project, or another project, is open in Premiere | Open the intended project in Premiere yourself; the agent never opens or switches projects |
| `startup` exits 2 at the lease step | Another session holds the Premiere lease, owns port 8095 or is open in the project, or this environment is not authorised | `session.py status --project …` shows who; hand off or close that session |
| `startup` exits 3, 4 or 5 | As `preflight` below (startup runs it first) | As below |
| `preflight` exits 4 (timeout) | Premiere is not answering, usually because a modal dialog is open (save prompt, missing media, warning) | Dismiss the dialog in Premiere, then run `preflight` again; re-read the project and timeline before repeating any edit |
| `preflight` exits 5 | Connector server failed to start (its error is printed), or the panel is not connected | Fix the server install, or open Window → Extensions → Premiere Connector |
| `preflight` exits 2 | Another session owns port 8095 (it is the Premiere operator), or the deny rules are missing | Work read-only or hand off; run `link` for missing deny rules |
| `get_status` says not connected | Panel closed, Premiere not running, or another server on port 8095 | Open Window → Extensions → Premiere Connector; close the other session |
| `status` says another session holds the lease or is open in the project | Another agent is working | Work read-only, or finish there with `session.py handoff` |
| `status` asks to authorise the environment | First film work from this account or harness | Answer once; the agent records it with `session.py authorise` |
| A script says `missing dependency: ffmpeg` | ffmpeg not on `PATH` | `brew install ffmpeg` |
| `motion_render.swift` warns about a font | Font not installed | Install it or choose another; CoreText substitutes silently otherwise |
| An export WARNs on loudness | Outside the platform's accepted range | Expected sometimes; your sonic profile's reference mix wins over generic targets |
| YouTube discovery or download problems | yt-dlp missing, rate limits, private videos, authorisation | See the troubleshooting table in [YouTube Archive & Creative Remastering](youtube-archive.md#troubleshooting) |
| `undo` didn't revert an edit | Scripted edits span several Premiere undo steps | The agent uses `restore_checkpoint`; ask it to restore the last checkpoint |
