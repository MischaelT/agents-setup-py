#!/bin/bash
# Usage: install-wrapper.sh
# Installs the wrapper that runs one program inside a bubblewrap sandbox:
#   sandbox-app <app-name> <command> [args...]
# The sandbox name picks the folder ~/.sandbox/<name>; its home/ folder becomes the program's $HOME.
# It also installs sandbox-stop, which kills one sandbox: sandbox-stop <app-name>
# sandbox-host-run, the host side of the host-run command, and sandbox-tray-bridge,
# which sandbox-app copies into a sandbox started with --tray (see SANDBOX-BWRAP.md).
# sandbox-net (the filtering proxy of --net-filter), sandbox-ssh-askpass and sandbox-ssh-add
# (the key dialog and the key command of --ssh-agent).
# sandbox-ollama runs a sandboxed Ollama server (experimental).
# It copies each net-defaults/<app>/* file to ~/.sandbox/<app>/ when that file is not there yet,
# so your own lists stay.
# Changes: writes these eight files into ~/bin and makes them
# executable, and creates the missing default lists. Rerun it after you edit any of the files.
set -euo pipefail

sandbox_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

mkdir -p "$HOME/bin"
for wrapper_name in sandbox-app sandbox-stop sandbox-host-run sandbox-tray-bridge \
  sandbox-net sandbox-ssh-askpass sandbox-ssh-add sandbox-ollama; do
  cp "$sandbox_dir/bin/$wrapper_name" "$HOME/bin/$wrapper_name"
  chmod +x "$HOME/bin/$wrapper_name"
  echo "installed $HOME/bin/$wrapper_name"
done

for default_list in "$sandbox_dir"/net-defaults/*/*; do
  app_name=$(basename "$(dirname "$default_list")")
  target_list="$HOME/.sandbox/$app_name/$(basename "$default_list")"
  if [ ! -e "$target_list" ]; then
    mkdir -p "$HOME/.sandbox/$app_name"
    cp "$default_list" "$target_list"
    echo "installed $target_list"
  fi
done

case ":$PATH:" in
  *":$HOME/bin:"*) ;;
  *) echo "note: $HOME/bin is not on PATH, call the wrapper by its full path" ;;
esac
