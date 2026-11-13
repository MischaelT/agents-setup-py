#!/bin/bash
# Usage: set-vscode-keyring.sh
# Stops the "no system keyring" warning of VS Code. The sandbox hides your keyring on purpose,
# so VS Code keeps its encryption key in its fake home ("password-store": "basic").
# Run it before the first start of VS Code in the sandbox.
# Changes: writes ~/.sandbox/vscode/home/.vscode/argv.json. An existing file is never
# overwritten: if it has no "password-store" entry, the script stops and tells you to add one.
set -euo pipefail

argv_file="$HOME/.sandbox/vscode/home/.vscode/argv.json"

if [ -e "$argv_file" ]; then
  if grep -q '"password-store"' "$argv_file"; then
    echo "$argv_file already sets password-store, nothing changed"
    exit 0
  fi
  echo "error: $argv_file exists. Add this line to it by hand: \"password-store\": \"basic\"," >&2
  exit 1
fi

mkdir -p "${argv_file%/*}"
echo '{ "password-store": "basic" }' > "$argv_file"
echo "wrote $argv_file"
