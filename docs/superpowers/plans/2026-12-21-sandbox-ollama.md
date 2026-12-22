# Sandboxed Ollama Server Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** `sandbox-ollama` runs `ollama serve` in its own sandbox, reachable from the host at `localhost:11434`.

**Architecture:** A bash script with its own `bwrap` call and no shared network. Downloads go out through `sandbox-net proxy` and an inner `socat` bridge. The API comes in through `sandbox-net forward-callback`, which `sandbox-net` already has.

**Tech Stack:** bash, bubblewrap, socat, pytest (fake programs).

**Spec:** `docs/superpowers/specs/2026-12-21-sandbox-ollama-design.md`

## Global Constraints

- No commits. Other sessions' uncommitted edits are in this tree: change only what a task names.
- The feature is opt-in. No file that an app sandbox runs changes behaviour (`sandbox-app`, `sandbox-net` stay untouched).
- Port is `11434`. No option for it.
- Downloads list, exactly: `registry.ollama.ai` and `dd20bb891979d25aebc8bec07b2b3bbc.r2.cloudflarestorage.com`. No wildcard.
- Sandbox environment sets `HTTPS_PROXY`, never `HTTP_PROXY`.
- Run tests from `agents-setup-py/`: `uv run --no-project --with pytest python -m pytest tests/test_sandbox_ollama.py -q -p no:cacheprovider`. Known baseline failure elsewhere: `test_claude_launcher_has_restart_without_host_run`.
- Comments never mention specs or plans. Readable names.

## Review Focus

1. A host Ollama service already on `127.0.0.1:11434`: refuse to start. The forwarder alone would still bind `[::1]` and hide the clash. (Task 1, busy-port test)
2. A second `sandbox-ollama` while one runs: refuse, leave the first alone. (Task 1)
3. The forwarder cannot start: exit non-zero, no sandbox left behind. (Task 1)
4. Ctrl+C or `sandbox-stop ollama`: no proxy, forwarder or sandbox process remains. (Task 1)
5. No `allowed-domains` file: every download is refused, never allowed. This is `sandbox-net`'s behaviour, already tested in `test_sandbox_net.py`.

---

### Task 1: The `sandbox-ollama` script

**Files:**
- Create: `sandbox-setup/sandbox-ollama` (mode 755)
- Create: `sandbox-setup/net-defaults/ollama/allowed-domains`
- Test: `tests/test_sandbox_ollama.py`

**Interfaces:**
- Consumes: `~/bin/sandbox-net proxy <app_dir> <socket> [--log-only]`; `~/bin/sandbox-net forward-callback <app_dir> <sandbox_pid> <port> --seconds <n>`, which writes its pid to `<app_dir>/.callback-forwarder.pid` once it listens and exits 1 if it cannot.
- Produces: `sandbox-ollama [--net-log]`; `app_dir=~/.sandbox/ollama`; `<app_dir>/.bwrap-info.json`, the file `sandbox-stop ollama` reads.

**Behaviour, in order:**
1. Any argument other than `--net-log`: usage, exit 2.
2. Require `ollama`, `bwrap`, `socat`, `nsenter`, `python3` (`command -v`) and an executable `~/bin/sandbox-net`. Message `sandbox-ollama: needs <name>`, exit 1.
3. `flock -n` on `<app_dir>/.lock`; held: `already runs`, exit 1.
4. Port busy if a bash `/dev/tcp` connect to `127.0.0.1` or `::1` on 11434 succeeds: exit 1.
5. Start the proxy on `$XDG_RUNTIME_DIR/sandbox-ollama-net.$$`; wait up to 5 s for the socket, as the `--net-filter` block of `sandbox-app` does.
6. Start `bwrap` in the background with `--info-fd 3 3> "$app_dir/.bwrap-info.json"`. Arguments as in the spec's "The sandbox": `--new-session`, `--symlink` lines as in `sandbox-app`, `--bind "$app_dir/home" "$HOME"`, the proxy socket bound at `/tmp/net-proxy`, `--dev-bind-try /dev/dri /dev/dri`. Inside: `sh -c` that starts `socat TCP-LISTEN:3128,bind=127.0.0.1,fork,reuseaddr UNIX-CONNECT:/tmp/net-proxy &` and then `exec ollama serve`.
7. Read `child-pid` (wait up to 5 s), start the forwarder with `--seconds 31536000`, wait up to 5 s until the pid file holds its pid. Otherwise message, exit 1.
8. Print `sandbox-ollama: listening on localhost:11434`, then `wait` for `bwrap` and exit with its status.

`trap` on `EXIT` kills `bwrap`, forwarder and proxy and removes the socket; `INT` and `TERM` exit through it. `XDG_RUNTIME_DIR` falls back to `/tmp` when unset, so it works without a desktop session.

- [ ] **Step 1: Write the failing tests.** Follow `tests/test_sandbox_netfilter_launch.py`: fake `bwrap` (logs arguments, writes `{"child-pid": 4242}` to fd 3, waits for a stop file), fake `sandbox-net` (logs pids; `proxy` binds the socket and sleeps; `forward-callback` logs its arguments, writes the pid file, sleeps), fake `ollama` and `nsenter`. Skip the module when 11434 is busy on the test machine. Tests:
  - `test_sandbox_has_no_network_display_or_projects`: run with `--net-log`. `--share-net` absent; no argument contains `github`, `_proj` or `wayland`; `HTTPS_PROXY` and `OLLAMA_NO_CLOUD` set, `HTTP_PROXY` absent; proxy got `--log-only`; forwarder got `<app_dir> 4242 11434`; after the stop file, proxy and forwarder pids are gone.
  - `test_refuses_when_port_is_busy`: the test listens on `127.0.0.1:11434`. Non-zero exit, no `bwrap` log.
  - `test_refuses_without_ollama`: remove the fake. Non-zero exit naming `ollama`, no `bwrap` log.
  - `test_refuses_a_second_start`: while one runs, the second exits non-zero and the first still runs.
  - `test_stops_when_the_forwarder_fails`: fake `forward-callback` exits 1. Non-zero exit; `bwrap` and proxy gone.
- [ ] **Step 2: Run them.** Expected: all fail, the script does not exist.
- [ ] **Step 3: Write the script and the `allowed-domains` file.**
- [ ] **Step 4: Run them again.** Expected: 5 pass. Also `shellcheck -S error sandbox-setup/sandbox-ollama`: no output.

### Task 2: Install, remove, document

**Files:**
- Modify: `sandbox-setup/scripts/install-wrapper.sh` (add `sandbox-ollama` to the copy loop and header; "seven files" becomes "eight")
- Modify: `sandbox-setup/scripts/undo.sh` (add `$HOME/bin/sandbox-ollama` to the removed files and header)
- Modify: `sandbox-setup/SANDBOX-BWRAP.md` (new section "Ollama (experimental)")

`install-wrapper.sh` already copies every `net-defaults/*/*` file, so the list needs no new code.

- [ ] **Step 1: Edit the two scripts.** `bash -n` on both: no output.
- [ ] **Step 2: Write the docs section:** install Ollama under `/usr`, stop the installer's service (`sudo systemctl disable --now ollama`), run `install-wrapper.sh` and `install-apparmor-profile.sh`, use, `--net-log`, and the spec's three risks.
- [ ] **Step 3: Run the whole suite.** Expected: only the baseline failure.

### Task 3: Checks by hand (user, needs `sudo` and Ollama)

- [ ] `nsenter` enters a `bwrap` sandbox's network after the profile is installed. If it fails, stop: the API needs another way in.
- [ ] `ollama pull all-minilm` downloads; `network.log` shows no refused host.
- [ ] A long streamed answer arrives whole.
- [ ] The server log says whether the GPU is used.
