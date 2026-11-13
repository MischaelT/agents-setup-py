#!/bin/bash
# Usage: verify-inside.sh
# Run it inside a sandboxed program (VS Code terminal, or the Code tab of the Claude app).
# Checks that the home is the private fake home, that secrets and the system are out of reach,
# and that ~/github and ~/_proj are writable. Prints one ok or FAIL line per check and exits
# with 1 if any check failed.
# In the Claude app, CLAUDE_CODE_MESSAGING_TOKEN and BAGGAGE are set by the app for its own
# processes, not by your shell, so the environment check skips them.
# Changes: creates and removes one temporary file in ~/github and in ~/_proj.
set -uo pipefail

failure_count=0

report() {
  echo "$1  $2"
  [ "$1" = ok ] || failure_count=$((failure_count + 1))
}

# check <description> <command...>: ok when the command succeeds
check() {
  local description=$1
  shift
  if "$@" > /dev/null 2>&1; then report ok "$description"; else report FAIL "$description"; fi
}

cannot_run() {
  ! "$@"
}

can_write_and_remove_in() {
  local probe_file
  probe_file=$(mktemp "$1/.sandbox-probe.XXXXXX") && rm "$probe_file"
}

echo "home:     $HOME"
echo "contents: $(find "$HOME" -mindepth 1 -maxdepth 1 -printf '%f ')"

check "home is the private fake home (no ~/.sandbox)" test ! -e "$HOME/.sandbox"
check "$HOME/.ssh does not exist" test ! -e "$HOME/.ssh"
check "/etc/shadow is not readable" cannot_run cat /etc/shadow
check "$HOME/github is writable" can_write_and_remove_in "$HOME/github"
check "$HOME/_proj is writable" can_write_and_remove_in "$HOME/_proj"
check "/usr is read-only" cannot_run touch /usr/test

secret_like_names=$(env | grep -v -E '^(CLAUDE_CODE_MESSAGING_TOKEN|BAGGAGE)=' | grep -i -E 'key|token|secret' | cut -d= -f1)
if [ -z "$secret_like_names" ]; then
  report ok "no key, token or secret in the environment"
else
  report FAIL "environment has key, token or secret variables: $(echo "$secret_like_names" | tr '\n' ' ')"
fi

echo "$failure_count check(s) failed"
[ "$failure_count" -eq 0 ]
