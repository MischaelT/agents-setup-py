#!/bin/bash
# Usage: run-app.sh [--no-host-run] [--net-filter] [--net-log] [--ssh-agent] <claude|chatgpt|vscode> [folder]
# Starts one program inside its sandbox from a terminal, so error messages stay visible.
# Close any running copy of the program first.
# claude and chatgpt run outside the VPN, through /usr/local/bin/novpn.
# --no-host-run takes away the host-run command (see SANDBOX-BWRAP.md).
# --net-filter, --net-log and --ssh-agent go to sandbox-app unchanged (see SANDBOX-BWRAP.md).
# With --net-filter the program also gets --proxy-server=http://127.0.0.1:3128, because an Electron
# app may ignore the proxy variables.
# For VS Code it calls /usr/share/code/code, not the "code" script: that script exits at once,
# and the sandbox ends with it. The folder (default ~/github) must be under ~/github or ~/_proj.
# Changes: nothing on disk except what the program itself writes into ~/.sandbox/<name>/home.
set -euo pipefail

usage() {
  echo "Usage: ${0##*/} [--no-host-run] [--net-filter] [--net-log] [--ssh-agent] <claude|chatgpt|vscode> [folder]" >&2
  exit 2
}

sandbox_flags=()
proxy_server_arguments=()
while [ $# -gt 0 ]; do
  case "$1" in
    --net-filter)
      sandbox_flags+=("$1")
      proxy_server_arguments=(--proxy-server=http://127.0.0.1:3128)
      shift ;;
    --no-host-run|--net-log|--ssh-agent) sandbox_flags+=("$1"); shift ;;
    *) break ;;
  esac
done

[ $# -ge 1 ] || usage

case "$1" in
  claude)  exec /usr/local/bin/novpn "$HOME/bin/sandbox-app" --tray "${sandbox_flags[@]}" claude claude-desktop --ozone-platform=wayland \
             --password-store=gnome-libsecret "${proxy_server_arguments[@]}" ;;
  chatgpt) exec /usr/local/bin/novpn "$HOME/bin/sandbox-app" --tray "${sandbox_flags[@]}" chatgpt chatgpt --ozone-platform=wayland \
             --password-store=gnome-libsecret "${proxy_server_arguments[@]}" ;;
  vscode)  exec "$HOME/bin/sandbox-app" "${sandbox_flags[@]}" vscode /usr/share/code/code --ozone-platform=wayland \
             "${proxy_server_arguments[@]}" --new-window "${2:-$HOME/github}" ;;
  *)       usage ;;
esac
