#!/bin/bash
# Usage: run-app.sh [--no-host-run] <claude|chatgpt|vscode> [folder]
# Starts one program inside its sandbox from a terminal, so error messages stay visible.
# Close any running copy of the program first.
# claude and chatgpt run outside the VPN, through /usr/local/bin/novpn.
# --no-host-run takes away the host-run command (see SANDBOX-BWRAP.md).
# For VS Code it calls /usr/share/code/code, not the "code" script: that script exits at once,
# and the sandbox ends with it. The folder (default ~/github) must be under ~/github or ~/_proj.
# Changes: nothing on disk except what the program itself writes into ~/.sandbox/<name>/home.
set -euo pipefail

usage() {
  echo "Usage: ${0##*/} [--no-host-run] <claude|chatgpt|vscode> [folder]" >&2
  exit 2
}

host_run_flag=()
if [ "${1:-}" = --no-host-run ]; then
  host_run_flag=(--no-host-run)
  shift
fi

[ $# -ge 1 ] || usage

case "$1" in
  claude)  exec /usr/local/bin/novpn "$HOME/bin/sandbox-app" --tray "${host_run_flag[@]}" claude claude-desktop --ozone-platform=wayland \
             --password-store=gnome-libsecret ;;
  chatgpt) exec /usr/local/bin/novpn "$HOME/bin/sandbox-app" --tray "${host_run_flag[@]}" chatgpt chatgpt --ozone-platform=wayland \
             --password-store=gnome-libsecret ;;
  vscode)  exec "$HOME/bin/sandbox-app" "${host_run_flag[@]}" vscode /usr/share/code/code --ozone-platform=wayland \
             --new-window "${2:-$HOME/github}" ;;
  *)       usage ;;
esac
