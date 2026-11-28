#!/bin/sh
# film-editor installer: links this repository into agent skill folders. One copy, many agents.
#
#   ./install.sh [install|update|uninstall|status] [options]
#
#   install    link ~/.agents/skills/film-editor -> this repository (Codex and other Agent Skills clients)
#              and ~/.claude/skills/film-editor -> ~/.agents/skills/film-editor (Claude Code)
#   update     git pull --ff-only in this repository, then re-check the links
#   uninstall  remove only links that resolve to this repository; nothing else is touched
#   status     show each target and what it points to
#
# Options:
#   --claude-dir DIR     a Claude Code config folder to link into (repeatable; default ~/.claude).
#                        Use it for extra profiles, e.g. --claude-dir ~/.claude --claude-dir ~/.claude-personal
#   --no-claude          do not link into any Claude Code folder
#   --agents-dir DIR     the shared Agent Skills folder (default ~/.agents/skills)
#   --replace-existing   if a target is a real folder or a link to somewhere else, move it aside to
#                        $FILM_EDITOR_HOME/backups/ (default ~/.film-editor/backups/) instead of stopping
#   --dry-run            print what would happen
#
# Idempotent: running install twice changes nothing. It never deletes a real folder or file.
# Exit codes: 0 ok, 1 usage, 2 a target is in the way (nothing changed for that target).
set -eu

REPO=$(cd "$(dirname "$0")" && pwd -P)
NAME=film-editor
ACTION=install
AGENTS_DIR="$HOME/.agents/skills"
CLAUDE_DIRS=""
NO_CLAUDE=0
REPLACE=0
DRY=0
BACKUPS="${FILM_EDITOR_HOME:-$HOME/.film-editor}/backups"

case "${1:-}" in install|update|uninstall|status) ACTION=$1; shift ;; esac
while [ $# -gt 0 ]; do
  case "$1" in
    --claude-dir) CLAUDE_DIRS="$CLAUDE_DIRS
$2"; shift 2 ;;
    --no-claude) NO_CLAUDE=1; shift ;;
    --agents-dir) AGENTS_DIR=$2; shift 2 ;;
    --replace-existing) REPLACE=1; shift ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,23p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 1 ;;
  esac
done
[ -n "$CLAUDE_DIRS" ] || CLAUDE_DIRS="$HOME/.claude"
[ "$NO_CLAUDE" = 1 ] && CLAUDE_DIRS=""

[ -f "$REPO/SKILL.md" ] || { echo "no SKILL.md next to install.sh" >&2; exit 1; }

run() { if [ "$DRY" = 1 ]; then echo "would: $*"; else "$@"; fi; }
real() { (cd "$1" 2>/dev/null && pwd -P) || echo ""; }    # resolved folder, or empty

PRIMARY="$AGENTS_DIR/$NAME"
RC=0

# link TARGET SOURCE: make TARGET a symlink to SOURCE, unless it already resolves to this repository
link() {
  target=$1; source=$2
  if [ -L "$target" ] || [ -e "$target" ]; then
    if [ "$(real "$target")" = "$REPO" ]; then echo "ok        $target"; return 0; fi
    if [ "$REPLACE" != 1 ]; then
      what="a real folder"; [ -L "$target" ] && what="a link to $(readlink "$target")"
      echo "IN THE WAY $target is $what. Compare it with $REPO, then rerun with --replace-existing to move it to $BACKUPS/" >&2
      RC=2; return 0
    fi
    stamp=$(date +%Y%m%d-%H%M%S)
    run mkdir -p "$BACKUPS"
    run mv "$target" "$BACKUPS/$NAME-skill-$stamp"
    echo "moved     $target -> $BACKUPS/$NAME-skill-$stamp"
  fi
  run mkdir -p "$(dirname "$target")"
  run ln -s "$source" "$target"
  echo "linked    $target -> $source"
}

# unlink TARGET: remove TARGET only if it is a symlink that resolves to this repository
unlink_ours() {
  target=$1
  if [ -L "$target" ] && [ "$(real "$target")" = "$REPO" ]; then run rm "$target"; echo "removed   $target"
  elif [ -L "$target" ] || [ -e "$target" ]; then echo "left      $target (not a link to this repository)"
  else echo "absent    $target"; fi
}

status_of() {
  target=$1
  if [ -L "$target" ]; then
    r=$(real "$target"); mark="other"; [ "$r" = "$REPO" ] && mark="ours"
    echo "$mark      $target -> $(readlink "$target")${r:+ (resolves to $r)}"
  elif [ -e "$target" ]; then echo "real dir  $target (not managed by this installer)"
  else echo "absent    $target"; fi
}

for_claude() {    # no pipe: link() must set RC in this shell
  old_ifs=$IFS; IFS='
'
  for d in $CLAUDE_DIRS; do
    IFS=$old_ifs
    if [ -n "$d" ]; then "$@" "$d/skills/$NAME"; fi
  done
  IFS=$old_ifs
}

link_claude() { link "$1" "$PRIMARY"; }   # Claude Code links go through the shared folder

case "$ACTION" in
  install|update)
    [ "$ACTION" = update ] && run git -C "$REPO" pull --ff-only
    link "$PRIMARY" "$REPO"
    for_claude link_claude
    ;;
  uninstall)
    for_claude unlink_ours
    unlink_ours "$PRIMARY"
    ;;
  status)
    echo "repository $REPO"
    status_of "$PRIMARY"
    for_claude status_of
    ;;
esac
exit $RC
