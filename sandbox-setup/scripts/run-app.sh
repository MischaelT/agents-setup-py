#!/bin/bash
# Usage: run-app.sh [--host-run] <claude|chatgpt|vscode> [folder]
# Starts one program inside its sandbox from a terminal, so error messages stay visible.
# Close any running copy of the program first.
# --host-run gives the program the host-run command (see SANDBOX-BWRAP.md).
# For VS Code it calls /usr/share/code/code, not the "code" script: that script exits at once,
# and the sandbox ends with it. The folder (default ~/github) must be under ~/github or ~/_proj.
# Changes: nothing on disk except what the program itself writes into ~/.sandbox/<name>/home.
set -euo pipefail

usage() {
  echo "Usage: ${0##*/} [--host-run] <claude|chatgpt|vscode> [folder]" >&2
  exit 2
}

host_run_flag=()
if [ "${1:-}" = --host-run ]; then
  host_run_flag=(--host-run)
  shift
fi

[ $# -ge 1 ] || usage

case "$1" in
  claude)  exec "$HOME/bin/sandbox-app" --tray "${host_run_flag[@]}" claude claude-desktop --ozone-platform=wayland ;;
  chatgpt) exec "$HOME/bin/sandbox-app" --tray "${host_run_flag[@]}" chatgpt chatgpt --ozone-platform=wayland ;;
  vscode)  exec "$HOME/bin/sandbox-app" "${host_run_flag[@]}" vscode /usr/share/code/code --ozone-platform=wayland \
             --new-window "${2:-$HOME/github}" ;;
  *)       usage ;;
esac
