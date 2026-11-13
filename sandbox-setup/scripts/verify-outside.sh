#!/bin/bash
# Usage: verify-outside.sh
# Run it in a normal terminal on the host while the programs are open.
#   1. Lists the running bwrap processes of the three programs. The program must run under
#      bwrap; if it shows up without it, you started the original launcher.
#   2. Runs a tool-version probe inside the VS Code sandbox through the relay and prints its
#      output. The relay does not return output, so the probe writes it to a file in the fake
#      home, which this script reads on the host.
# Changes: writes ~/.sandbox/vscode/home/probe.out and removes it again.
set -euo pipefail

echo "bwrap processes:"
pgrep -af 'bwrap.*(claude|chatgpt|code)' || echo "  none found"

probe_file="$HOME/.sandbox/vscode/home/probe.out"
rm -f "$probe_file"
"$HOME/bin/sandbox-app" vscode bash -c '{ uv --version; but --version; claude --version; } > ~/probe.out 2>&1'

echo "tools inside the vscode sandbox:"
for _ in 1 2 3 4 5 6 7 8 9 10; do
  [ -s "$probe_file" ] && break
  sleep 1
done
if [ -s "$probe_file" ]; then
  cat "$probe_file"
  rm "$probe_file"
else
  echo "  no output after 10 seconds" >&2
  exit 1
fi
