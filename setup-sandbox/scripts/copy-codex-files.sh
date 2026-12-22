#!/bin/bash
# Usage: copy-codex-files.sh <chatgpt|vscode>
# Step 3 of the copy: your Codex files, from your real home into the fake home of one sandbox
# (~/.sandbox/<name>/home). Skip it if you do not use Codex. Close the sandboxed program first:
# its databases are in use.
#   ~/.codex     about 1.5 GB. Holds your Codex sign-in (auth.json), which is copied as plain
#                text, so the sandboxed program can read it.
#   ~/.agents    the Codex skills. Skipped if you have none. Skills are often symlinks: a link
#                works inside the sandbox only if its target is under ~/github or ~/_proj.
#   vscode also  the codex command (~/.local/bin/codex). The ChatGPT app gets none.
# Changes: only files under ~/.sandbox/<name>/home. Nothing in your real home changes.
# Rerun-safe: ~/.codex keeps the sandbox version of every file that exists there; delete the
# sandbox copy first to refresh it. ~/.agents replaces files that differ with the host version.
set -euo pipefail

usage() {
  echo "Usage: ${0##*/} <chatgpt|vscode>" >&2
  exit 2
}

[ $# -eq 1 ] || usage
app_name=$1
case "$app_name" in
  chatgpt|vscode) ;;
  *)              usage ;;
esac

if [ ! -d "$HOME/.codex" ]; then
  echo "error: $HOME/.codex not found. Skip this step if you do not use Codex." >&2
  exit 1
fi

# shellcheck source=lib.sh source-path=SCRIPTDIR
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

fake_home_dir="$HOME/.sandbox/$app_name/home"

make_dir_in_fake_home "$fake_home_dir/.codex"
rsync -a --ignore-existing "$HOME/.codex/" "$fake_home_dir/.codex/"
copy_if_present "$HOME/.agents/" "$fake_home_dir/.agents/"

if [ "$app_name" = vscode ]; then
  make_dir_in_fake_home "$fake_home_dir/.local/bin"
  copy_if_present "$HOME/.local/bin/codex" "$fake_home_dir/.local/bin/"
fi

echo "copied Codex files into $fake_home_dir"
