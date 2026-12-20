#!/bin/bash
# Usage: install-wrapper.sh
# Installs the wrapper that runs one program inside a bubblewrap sandbox:
#   sandbox-app <app-name> <command> [args...]
# The sandbox name picks the folder ~/.sandbox/<name>; its home/ folder becomes the program's $HOME.
# It also installs sandbox-stop, which kills one sandbox: sandbox-stop <app-name>
# sandbox-host-run, the host side of the host-run command, and sandbox-tray-bridge,
# which sandbox-app copies into a sandbox started with --tray (see SANDBOX-BWRAP.md).
# Changes: writes these four files into ~/bin and makes them
# executable. Rerun it after you edit any of the files.
set -euo pipefail

sandbox_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

mkdir -p "$HOME/bin"
for wrapper_name in sandbox-app sandbox-stop sandbox-host-run sandbox-tray-bridge; do
  cp "$sandbox_dir/$wrapper_name" "$HOME/bin/$wrapper_name"
  chmod +x "$HOME/bin/$wrapper_name"
  echo "installed $HOME/bin/$wrapper_name"
done

case ":$PATH:" in
  *":$HOME/bin:"*) ;;
  *) echo "note: $HOME/bin is not on PATH, call the wrapper by its full path" ;;
esac
