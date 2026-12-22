#!/bin/bash
# Usage: verify-inside.sh
# Run it inside a sandboxed program (VS Code terminal, or the Code tab of the Claude app).
# Checks that the home is the private fake home, that secrets and the system are out of reach,
# and that ~/github and ~/_proj are writable. Prints one ok or FAIL line per check and exits
# with 1 if any check failed.
# In a sandbox started with --net-filter (HTTPS_PROXY is set) it also checks that there is no
# direct network connection, that no name lookup works (the proxy looks names up on the host) and
# that the proxy refuses a name that is not listed.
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

# the proxy answers "response 403" to a CONNECT for a name that is in no list
proxy_refuses_unlisted_name() {
  local curl_output
  if curl_output=$(curl -sS --max-time 10 -o /dev/null -x "$HTTPS_PROXY" https://sandbox-verify-unlisted.example.net 2>&1); then
    return 1
  fi
  [[ $curl_output == *"response 403"* ]]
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

secret_like_names=$(env | cut -d= -f1 | grep -v -E '^(CLAUDE_CODE_MESSAGING_TOKEN|BAGGAGE)$' | grep -i -E 'key|token|secret')
if [ -z "$secret_like_names" ]; then
  report ok "no key, token or secret in the environment"
else
  report FAIL "environment has key, token or secret variables: $(echo "$secret_like_names" | tr '\n' ' ')"
fi

if [ -n "${HTTPS_PROXY:-}" ]; then
  check "no direct network connection" cannot_run timeout 3 bash -c 'exec 3<>/dev/tcp/1.1.1.1/443'
  check "no name lookup inside the sandbox" cannot_run getent hosts example.com
  check "the proxy refuses a name that is not listed" proxy_refuses_unlisted_name
  echo "note: listed hosts are not checked here, open one by hand"
fi

echo "$failure_count check(s) failed"
[ "$failure_count" -eq 0 ]
