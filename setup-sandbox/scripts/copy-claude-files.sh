#!/bin/bash
# Usage: copy-claude-files.sh <claude|vscode>
# Step 2 of the copy: your Claude Code files, from your real home into the fake home of one
# sandbox (~/.sandbox/<name>/home). Skip it if you do not use Claude Code. Close the sandboxed
# program first: its databases are in use.
#   ~/.claude       whole: transcripts of all projects, .credentials.json (your Claude Code
#                   sign-in), settings, rules, hooks, skills and plugins
#   ~/.claude.json  MCP servers and per-project state
#   vscode also     the claude command (~/.local/bin/claude and ~/.local/share/claude). The
#                   Claude app brings its own Claude Code, so it gets none.
# The plain-text sign-in is copied too, so the sandboxed program can read it.
# Skills in ~/.claude/skills are often symlinks. A link works inside the sandbox only if its
# target is under ~/github or ~/_proj. Plugins need the tools from copy-data.sh.
# Changes: only files under ~/.sandbox/<name>/home. Nothing in your real home changes.
# Rerun-safe:
#   claude  files already in the sandbox are kept.
#   vscode  files that differ are replaced with the host version and files that exist only in
#           the sandbox are kept. ~/.claude/projects and ~/.claude.json keep the sandbox
#           version once it exists; delete the sandbox copy first to refresh one of them.
set -euo pipefail

usage() {
  echo "Usage: ${0##*/} <claude|vscode>" >&2
  exit 2
}

[ $# -eq 1 ] || usage
app_name=$1
case "$app_name" in
  claude|vscode) ;;
  *)             usage ;;
esac

if [ ! -d "$HOME/.claude" ]; then
  echo "error: $HOME/.claude not found. Skip this step if you do not use Claude Code." >&2
  exit 1
fi

# shellcheck source=lib.sh source-path=SCRIPTDIR
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

fake_home_dir="$HOME/.sandbox/$app_name/home"

copy_claude_app_files() {
  make_dir_in_fake_home "$fake_home_dir/.claude"
  rsync -a --ignore-existing "$HOME/.claude/" "$fake_home_dir/.claude/"
  copy_if_present "$HOME/.claude.json" "$fake_home_dir/.claude.json" --ignore-existing
}

copy_vscode_claude_files() {
  make_dir_in_fake_home "$fake_home_dir/.claude" "$fake_home_dir/.local/bin" "$fake_home_dir/.local/share"
  rsync -a --exclude=/projects/ "$HOME/.claude/" "$fake_home_dir/.claude/"
  copy_if_present "$HOME/.claude/projects/" "$fake_home_dir/.claude/projects/" --ignore-existing
  copy_if_present "$HOME/.claude.json" "$fake_home_dir/.claude.json" --ignore-existing
  copy_if_present "$HOME/.local/bin/claude" "$fake_home_dir/.local/bin/"
  copy_if_present "$HOME/.local/share/claude" "$fake_home_dir/.local/share/"
}

case "$app_name" in
  claude) copy_claude_app_files ;;
  vscode) copy_vscode_claude_files ;;
esac

echo "copied Claude Code files into $fake_home_dir"
