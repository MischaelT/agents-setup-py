# Sandbox network filter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A sandbox started with `--net-filter` has no network of its own and reaches only listed hosts through a host proxy. Links route to your browser or a browser inside the sandbox, and an `ssh-agent` on the host signs for `ssh` after you approve.

**Architecture:** One new host-side Python script, `sandbox-net`, with the subcommands `proxy`, `route-link` and `forward-callback`. `sandbox-app` (bash) starts the proxy, drops `--share-net`, bridges the proxy socket to `127.0.0.1:3128` inside the sandbox, and sends links through `route-link`. Two small host scripts handle SSH key approval.

**Tech Stack:** Python 3.12 standard library, bash, `socat`, `nsenter`, `zenity`, `ssh-agent`; tests with pytest, run as `uv run --no-project --with pytest python -m pytest <file> -q -p no:cacheprovider` from `agents-setup-py/`.

**Spec:** `docs/superpowers/specs/2026-12-04-sandbox-net-filter-design.md` (all paths below are inside `/home/admin/github/agents-setup-py`).

## Global Constraints

- Python scripts: standard library only, first line `#!/usr/bin/python3 -I`, no `.py` extension, no `__init__.py`. Tests load a script like `tests/test_sandbox_host_run.py` does (`importlib.machinery.SourceFileLoader`).
- Test file basenames are unique. This plan creates `test_sandbox_net.py`, `test_sandbox_ssh.py`, `test_sandbox_netfilter_launch.py`.
- Port of the in-sandbox proxy address: `3128`. Entry without a port in `allowed-domains`: `443`. Callback ports: `1024` to `65535`. Forwarder life: `300` seconds. Key dialog timeout: `120` seconds.
- The proxy accepts only `CONNECT`. Loopback and unspecified addresses are always refused. Every failure blocks; none opens the network.
- Log lines never hold paths or query strings. Log file: `~/.sandbox/<app>/network.log`.
- Names follow the code-readability rules: a name says what the value holds. Docstrings and comments never mention the spec or plan.
- No commits (your decision). `sandbox-app`, `run-app.sh`, `install-launchers.sh`, `install-wrapper.sh`, `undo.sh` and `SANDBOX-BWRAP.md` also hold the host-run session's uncommitted edits: read the current file first, change only what a step names, never revert other lines.
- Baseline: `tests/test_sandbox_launch.py::test_claude_launcher_has_restart_without_host_run` already fails (the `novpn` prefix from the other session). Ignore it.
- Subagent dispatch: prefer `caveman:cavecrew-builder` for tasks of 1 to 2 files (Tasks 2 to 10), `general-purpose` for Tasks 1, 11, 12. Do not pass `model`. Briefs are 15 lines or fewer and name the task; reports go to `/tmp/claude-1000/s/770807008090/scratchpad/net-filter/task-<N>.md` with a 5-line reply.
- Test hygiene: for every test added, ask which regression goes unnoticed without it. The tests below are the ones that stay.

## Review Focus

- A name that resolves to `127.0.0.1` or `169.254.169.254` is refused (Task 3).
- `*.example.com` matches `a.example.com` and `a.b.example.com`, never `example.com`, `badexample.com` or `example.com.evil.net` (Task 2).
- A `CONNECT` target with userinfo, port `0` or `65536`, an empty host or an unbracketed IPv6 address is refused, not crashed on (Task 4).
- A link whose `redirect_uri` is `http://localhost:5000@evil.com`, `http://localhost.evil.com:5000`, port `80` or port `70000` starts no forwarder (Task 5).
- A missing, unreadable or half-written `allowed-domains` file means an empty list, and one bad line does not drop the good lines (Task 2).

---

### Task 1: Check the assumptions that can be checked now

**Files:**
- Create: `docs/superpowers/plans/2026-12-20-sandbox-net-filter-checks.md` (one line per check: PASS or FAIL, the command, the key output)

- [ ] **Step 1: Check 2, `nsenter` reaches the sandbox's `localhost`.** Start `bwrap --unshare-all --die-with-parent --ro-bind / / --proc /proc --dev /dev --info-fd 3 python3 -m http.server --bind 127.0.0.1 8765 3> /tmp/netcheck-info.json &` (use the scratchpad folder, not `/tmp`), read `child-pid` from the file, then run `nsenter --user --preserve-credentials --net --target <child-pid> socat - TCP:127.0.0.1:8765` with `GET / HTTP/1.0` and a blank line on stdin. PASS: the output starts with `HTTP/1.0 200`, and no `sudo` was used. Stop the server afterwards.
- [ ] **Step 2: Check 3, Chrome starts inside the sandbox.** Run `sandbox-setup/sandbox-app --no-host-run netcheck /usr/bin/google-chrome --headless=new --dump-dom about:blank`. PASS: output contains `<html`, and no `--no-sandbox` was needed. Then remove the folder `~/.sandbox/netcheck` that this created. FAIL with `No usable sandbox`: stop and report; do not add `--no-sandbox`.
- [ ] **Step 3: Check 5, `ssh-agent` obeys the askpass exit status.** In a scratch folder: create a key (`ssh-keygen -t ed25519 -N '' -f key`), a script `ask-no` that appends a line to `asked.log` and exits 1, and `ask-yes` that does the same and exits 0. Run `SSH_ASKPASS=<ask-no> SSH_ASKPASS_REQUIRE=force ssh-agent -D -a agent.sock &`, add the key with `SSH_AUTH_SOCK=agent.sock ssh-add -c key`, then sign with `SSH_AUTH_SOCK=agent.sock ssh-keygen -Y sign -f key.pub -n check somefile`. PASS: signing fails and `asked.log` has one line. Repeat with a new agent and `ask-yes`: signing succeeds.
- [ ] **Step 4: Write the findings file and stop if any check failed.** Report the failing check to the user; do not start Task 2.

### Task 2: Allowlist parsing and matching

**Files:**
- Create: `sandbox-setup/sandbox-net`
- Create: `tests/test_sandbox_net.py`

**Interfaces:**
- Produces, in `sandbox-net`:
  - `@dataclass(frozen=True) class AllowedTarget: host_pattern: str; port: int; is_ip_address: bool`
  - `parse_allowlist_line(line: str) -> AllowedTarget | None`: `None` for blank, `#` comment or invalid lines. Lowercases, strips a trailing dot, accepts `name`, `*.name`, `name:port`, `203.0.113.7[:port]`, `[2001:db8::1][:port]`. The stored IP has no brackets, in `ipaddress` canonical text. Port range `1` to `65535`, default `443`.
  - `load_allowlist(path: Path) -> list[AllowedTarget]`: `[]` when the file is missing or unreadable; skips bad lines.
  - `host_matches(host_pattern: str, host: str) -> bool`

- [ ] **Step 1: Write failing tests** in `tests/test_sandbox_net.py` (module loader as in the constraints, variable `net`):
  - `test_parse_allowlist_line` parametrized: `"claude.ai"` → `AllowedTarget("claude.ai", 443, False)`; `"  Claude.AI.  "` → same; `"*.example.com:22"` → `("*.example.com", 22, False)`; `"10.0.0.5:8080"` → `("10.0.0.5", 8080, True)`; `"[2001:db8::1]:22"` → `("2001:db8::1", 22, True)`; `"203.0.113.7"` → `("203.0.113.7", 443, True)`; and `None` for `""`, `"# note"`, `"host:0"`, `"host:65536"`, `"host:abc"`, `"a b"`.
  - `test_host_matches_wildcard`: `host_matches("*.example.com", h)` is `True` for `a.example.com`, `a.b.example.com` and `A.Example.COM`; `False` for `example.com`, `badexample.com`, `example.com.evil.net`.
  - `test_load_allowlist_survives_bad_input`: a missing path gives `[]`; a file with `claude.ai`, a binary garbage line and `github.com:22` gives the two good entries.
- [ ] **Step 2: Run to verify they fail** (`AttributeError`/missing script).
- [ ] **Step 3: Implement** the three functions and the dataclass in `sandbox-setup/sandbox-net` (executable, with a `main()` that does nothing yet). IPv6 detection with `ipaddress.ip_address`; a name never counts as IP.
- [ ] **Step 4: Run to verify they pass.**

### Task 3: Connect decision

**Files:**
- Modify: `sandbox-setup/sandbox-net`
- Test: `tests/test_sandbox_net.py`

**Interfaces:**
- Consumes: `AllowedTarget`, `host_matches`.
- Produces: `@dataclass(frozen=True) class ConnectDecision: is_allowed: bool; reason: str; connect_address: str | None` and `decide_connect(host: str, port: int, allowlist: list[AllowedTarget], resolve_addresses: Callable[[str], list[str]], is_log_only: bool) -> ConnectDecision`.
- Rules: host lowercased, trailing dot stripped. IP literal: loopback or unspecified → refused (even listed); allowed when listed with that port (`connect_address` = the IP); in log-only mode a public IP on 443 is allowed unlisted. Name: allowed when a pattern matches and the port equals the entry's port (log-only: any name on 443); every resolved address must satisfy `ipaddress.ip_address(a).is_global`, else refused `"resolves to a non-public address"`; no addresses → refused `"does not resolve"`; `connect_address` = first resolved address. Reasons for unlisted: `"not listed"`.

- [ ] **Step 1: Write failing tests.** `fake_resolver = lambda name: {"ok.example.com": ["93.184.216.34"], "evil.example.com": ["127.0.0.1"], "meta.example.com": ["169.254.169.254"], "mixed.example.com": ["93.184.216.34", "10.0.0.1"]}.get(name, [])`.
  - `test_name_must_be_listed_with_its_port`: list `["ok.example.com"]`; `(ok.example.com, 443)` allowed with `connect_address == "93.184.216.34"`; `(ok.example.com, 22)` refused; `(other.example.com, 443)` refused with reason `"not listed"`.
  - `test_name_resolving_to_non_public_address_is_refused`: `evil.example.com`, `meta.example.com` and `mixed.example.com`, all listed via `*.example.com`, are refused.
  - `test_ip_literals`: listed `10.0.0.5:22` allowed; `10.0.0.5:23` refused; listed `127.0.0.1:22` still refused; unlisted `93.184.216.34:443` refused.
  - `test_log_only_allows_public_names_on_443_only`: `(ok.example.com, 443)` allowed unlisted; `(ok.example.com, 22)` refused; `(evil.example.com, 443)` refused.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** `ConnectDecision` and `decide_connect`.
- [ ] **Step 4: Run to verify they pass.**

### Task 4: Proxy server, log and `proxy` subcommand

**Files:**
- Modify: `sandbox-setup/sandbox-net`
- Test: `tests/test_sandbox_net.py`

**Interfaces:**
- Consumes: `load_allowlist`, `decide_connect`.
- Produces: `parse_connect_request(request_head: bytes) -> tuple[str, int] | None` (host, port from `CONNECT host:port HTTP/1.x`; `None` for any other method, empty host, userinfo `@`, port outside `1` to `65535`, or an IPv6 address without brackets); `handle_client(client: socket.socket, app_dir: Path, is_log_only: bool, open_upstream: Callable[[str, int], socket.socket]) -> None`; `write_log_line(app_dir: Path, verdict: str, host: str, port: int, reason: str) -> None` (appends `<ISO time> <verdict> <host>:<port> <reason>`); CLI `sandbox-net proxy <app-dir> <socket-path> [--log-only]` (creates the socket with mode `0600`, serves with one thread per connection, reads `<app-dir>/allowed-domains` on every request).
- Responses: `HTTP/1.1 200 Connection established\r\n\r\n` then relay both ways; refused: `HTTP/1.1 403 Forbidden\r\n\r\n`; any other method: `HTTP/1.1 405 Method Not Allowed\r\n\r\n`. Request head limit 16 KiB, read timeout 10 s, upstream connect timeout 10 s.

- [ ] **Step 1: Write failing tests.** `test_parse_connect_request` parametrized: `b"CONNECT claude.ai:443 HTTP/1.1\r\n\r\n"` → `("claude.ai", 443)`; `b"CONNECT [2001:db8::1]:22 HTTP/1.1\r\n\r\n"` → `("2001:db8::1", 22)`; `None` for `GET http://a/ HTTP/1.1`, `CONNECT :443`, `CONNECT a@b:443`, `CONNECT a:0`, `CONNECT a:65536`, `CONNECT 2001:db8::1:22`. `test_handle_client_relays_for_listed_host_and_logs`: a `socket.socketpair()` as client, `open_upstream` returns one end of a second socketpair that echoes; app dir holds `allowed-domains` with `ok.example.com`; send the CONNECT head, expect `200` then echoed bytes; `network.log` has a line with `allowed ok.example.com:443`. `test_handle_client_refuses_unlisted`: reply starts with `HTTP/1.1 403`, `open_upstream` was never called, log has `refused`. `test_handle_client_rejects_plain_get`: reply starts with `HTTP/1.1 405`.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** the functions and the `proxy` subcommand in `main()`. Resolution uses `socket.getaddrinfo`; the upstream connection goes to `connect_address`, not to the name.
- [ ] **Step 4: Run to verify they pass.**

### Task 5: Link routing and `route-link`

**Files:**
- Modify: `sandbox-setup/sandbox-net`
- Test: `tests/test_sandbox_net.py`

**Interfaces:**
- Consumes: `host_matches`, `write_log_line`.
- Produces: `@dataclass(frozen=True) class LinkRoute: destination: str; callback_port: int | None` where `destination` is `"host-browser"` or `"sandbox-browser"`; `route_link(url: str, link_host_patterns: list[str]) -> LinkRoute`; `find_callback_port(url: str) -> int | None`; CLI `sandbox-net route-link <app-dir> <url>` printing `host <port>` or `host -` or `sandbox -`, reading `<app-dir>/link-domains` (same line rules as the allowlist, ports ignored) and logging `link-host` or `link-sandbox` with host and port only.
- Rules: `https` and a matching host → `host-browser`, with `callback_port` from `find_callback_port`; everything else (including `http://claude.ai`) → `sandbox-browser`, port `None`. `find_callback_port` reads the percent-decoded `redirect_uri` query parameter; it returns the port only for scheme `http`, hostname `localhost`, `127.0.0.1` or `::1` (as `urllib.parse` reports it), and a port from `1024` to `65535`.

- [ ] **Step 1: Write failing tests.** `test_route_link`: with patterns `["claude.ai", "*.anthropic.com"]`: `https://claude.ai/login` → `LinkRoute("host-browser", None)`; `https://claude.ai/o?redirect_uri=http%3A%2F%2Flocalhost%3A54545%2Fcallback` → `("host-browser", 54545)`; `http://claude.ai/` → `("sandbox-browser", None)`; `http://localhost:3000/` → sandbox; `https://evil.example/?redirect_uri=http://localhost:54545/cb` → `("sandbox-browser", None)`. `test_find_callback_port_rejects_lookalikes` parametrized to `None`: `http://localhost:5000@evil.com/cb`, `http://localhost.evil.com:5000/cb`, `http://localhost:80/cb`, `http://localhost:70000/cb`, `https://localhost:5000/cb`; and `http://[::1]:5000/cb` → `5000`. `test_route_link_command_prints_decision_and_logs_host_only`: run the script's `main(["route-link", app_dir, url])` with a URL carrying `code=SECRET`; stdout is `host 54545`; `network.log` contains `claude.ai` and not `SECRET`.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** `LinkRoute`, `route_link`, `find_callback_port` and the `route-link` subcommand.
- [ ] **Step 4: Run to verify they pass.**

### Task 6: Callback forwarder

**Files:**
- Modify: `sandbox-setup/sandbox-net`
- Test: `tests/test_sandbox_net.py`

**Interfaces:**
- Consumes: `write_log_line`.
- Produces: CLI `sandbox-net forward-callback <app-dir> <sandbox-pid> <port> [--seconds 300]`: kills any forwarder whose pid is in `<app-dir>/.callback-forwarder.pid` and writes its own pid there; listens on `127.0.0.1:<port>` (and `[::1]:<port>` if it can); for each connection starts `nsenter --user --preserve-credentials --net --target <sandbox-pid> socat STDIO TCP:127.0.0.1:<port>` with the connection as its stdin and stdout; exits after `--seconds` or when `/proc/<sandbox-pid>` is gone. If no address can be bound it logs `refused <port> port busy` and exits with status `1`.

- [ ] **Step 1: Write failing tests** with a fake `nsenter` placed first in `PATH`: a script that appends its arguments to `$FAKE_NSENTER_LOG` and runs `exec socat STDIO TCP:127.0.0.1:$FAKE_INSIDE_PORT`. `test_forwarder_passes_callback_into_the_sandbox`: a thread serves one echo on a free port `inside_port`; start the forwarder on another free port `listen_port` with `--seconds 5` and the test's own pid as sandbox pid; connect to `listen_port`, send `ping`, expect `ping` back; the fake's log contains `--user --preserve-credentials --net --target <pid>` and `TCP:127.0.0.1:<listen_port>`. `test_forwarder_refuses_busy_port`: bind the port first; exit status `1`, `network.log` contains `port busy`.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** the `forward-callback` subcommand.
- [ ] **Step 4: Run to verify they pass.**

### Task 7: SSH approval helpers

**Files:**
- Create: `sandbox-setup/sandbox-ssh-askpass`
- Create: `sandbox-setup/sandbox-ssh-add`
- Create: `tests/test_sandbox_ssh.py`

**Interfaces:**
- Produces: `sandbox-ssh-askpass <prompt>` (bash): runs `zenity --question --timeout=120` with text holding `$SANDBOX_APP` and the prompt (`&`, `<`, `>` escaped), exits `0` only when zenity exits `0`. `sandbox-ssh-add <app> <keyfile>` (bash): runs `ssh-add -c <keyfile>` with `SSH_AUTH_SOCK=$XDG_RUNTIME_DIR/sandbox-<app>-ssh-agent`; exits `1` with `sandbox-ssh-add: no running sandbox "<app>" with --ssh-agent` when that socket does not exist.

- [ ] **Step 1: Write failing tests** with fake `zenity` and `ssh-add` first in `PATH`. `test_askpass_exit_status_follows_the_dialog` parametrized over zenity exit codes `0 → 0`, `1 → 1`, `5 → 1`; the fake logs its arguments; `SANDBOX_APP=demo`; the text argument contains `demo` and the prompt `Allow use of key /k?` . `test_ssh_add_uses_the_agent_of_that_sandbox`: with a socket file at `$XDG_RUNTIME_DIR/sandbox-demo-ssh-agent`, the fake `ssh-add` sees that `SSH_AUTH_SOCK` and the arguments `-c <keyfile>`; without the socket the script exits `1` and the message names `demo`.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** both scripts (executable).
- [ ] **Step 4: Run to verify they pass.**

### Task 8: `sandbox-app` filter mode

**Files:**
- Modify: `sandbox-setup/sandbox-app` (flag loop at the top; "Already running" block; before the `bwrap_args=(` array; the `bwrap_args` array and its `--setenv` list; the `trap` line; the `start-app` heredoc)
- Create: `tests/test_sandbox_netfilter_launch.py`

**Interfaces:**
- Produces: flags `--net-filter`, `--net-log` (only with `--net-filter`, else exit `2` with a message), `--ssh-agent` (parsed here, used in Task 10). With `--net-filter`: the script requires `$HOME/bin/sandbox-net` and `socat` (else exit `1`); starts `"$HOME/bin/sandbox-net" proxy "$app_dir" "$XDG_RUNTIME_DIR/sandbox-$app_name-net.$$" [--log-only]` in the background, waits up to 5 s for the socket (else exit `1`), adds its pid to the `trap` kill list and the socket to its `rm -f` list; binds the socket to `$XDG_RUNTIME_DIR/net-proxy`; leaves out `--share-net`; sets `HTTP_PROXY`, `HTTPS_PROXY`, `http_proxy`, `https_proxy` to `http://127.0.0.1:3128`, `NO_PROXY` and `no_proxy` to `localhost,127.0.0.1,::1`, `NODE_USE_ENV_PROXY=1`; `start-app` starts `socat TCP-LISTEN:3128,bind=127.0.0.1,fork,reuseaddr UNIX-CONNECT:$XDG_RUNTIME_DIR/net-proxy &` before the app. A new sandbox writes `filter` or `open` into `$app_dir/.net-mode`. A launch with `--net-filter` that finds a running sandbox (the existing `child-pid` test) whose `.net-mode` is not `filter` exits `1` with `the running sandbox of "<app>" is not filtered`.

- [ ] **Step 1: Write failing tests** reusing the fake-`bwrap` pattern of `tests/test_sandbox_launch.py` (own helper copy; a fake `bwrap` that logs one argument per line; a fake `$HOME/bin/sandbox-net` that binds the Unix socket path it receives as its third argument with `python3` and sleeps; `socat` is the real one). `test_filtered_launch_has_no_shared_network`: `--net-filter` run has no `--share-net` line, has `--setenv HTTPS_PROXY http://127.0.0.1:3128` as consecutive lines, and a `--bind <socket> <runtime>/net-proxy` pair; an unfiltered run still has `--share-net` and writes `open` to `.net-mode`. `test_net_log_without_net_filter_is_an_error`: exit status `2`. `test_filtered_launch_refuses_to_join_an_unfiltered_sandbox`: prepare `~/.sandbox/demo/.bwrap-info.json` with `{"child-pid": <test pid>}`, a FIFO `.launch-relay`, and `.net-mode` = `open`; the run exits `1` with the message above and the fake `bwrap` was not called. `test_filtered_launch_fails_when_the_proxy_does_not_start`: a fake `sandbox-net` that exits `1` → status `1`, `bwrap` not called.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** the changes in `sandbox-app` as described, in the existing style (comment above each block saying what it does).
- [ ] **Step 4: Run to verify they pass**, then run `tests/test_sandbox_launch.py` and `tests/test_sandbox_host_run.py` and confirm only the baseline failure remains.

### Task 9: `sandbox-app` link routing

**Files:**
- Modify: `sandbox-setup/sandbox-app` (the "link pipe" loop)
- Test: `tests/test_sandbox_netfilter_launch.py`

**Interfaces:**
- Consumes: `sandbox-net route-link` output (`host <port|->` or `sandbox -`) and `forward-callback`.
- Behaviour: without `--net-filter` the loop is unchanged. With it, after the existing one-line `http(s)` check, the loop runs `"$HOME/bin/sandbox-net" route-link "$app_dir" "$url"`. `host`: if the port is not `-`, start `"$HOME/bin/sandbox-net" forward-callback "$app_dir" <child-pid from .bwrap-info.json> <port> &`, then `xdg-open "$url"`. `sandbox`: write one launch to the relay pipe, `timeout 3 tee "$relay_fifo"`, as NUL-separated arguments ending with an empty argument: `/usr/bin/google-chrome --user-data-dir=$HOME/.config/sandbox-browser --ozone-platform=wayland --proxy-server=http://127.0.0.1:3128 <url>`. Any other `route-link` output, or no Chrome at `/usr/bin/google-chrome`: open nothing.

- [ ] **Step 1: Write failing tests.** The fake `bwrap` waits until a stop file exists; the test finds the link FIFO from the `--bind <fifo> <runtime>/open-url` pair in the bwrap log; fake `sandbox-net` prints a decision chosen by the URL (`host 54545` for URLs containing `claude.ai`, else `sandbox -`) and logs `forward-callback` calls; fake `xdg-open` logs its argument. `test_sign_in_link_goes_to_the_host_browser_with_a_forwarder`: write `https://claude.ai/o` to the FIFO; `xdg-open` got it, and one `forward-callback` call has port `54545`. `test_other_link_goes_to_the_sandbox_browser`: write `http://localhost:3000/` to the FIFO; `xdg-open` was not called, and the relay FIFO received the Chrome command line above (read it with a thread). `test_unfiltered_link_loop_is_unchanged`: without `--net-filter` the same URL reaches `xdg-open` and `sandbox-net` is not called.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** the loop change.
- [ ] **Step 4: Run to verify they pass.**

### Task 10: `sandbox-app` SSH agent and wrappers

**Files:**
- Modify: `sandbox-setup/sandbox-app`
- Test: `tests/test_sandbox_ssh.py`

**Interfaces:**
- Behaviour with `--ssh-agent`: requires executable `$HOME/bin/sandbox-ssh-askpass` (else exit `1`); removes a stale `$XDG_RUNTIME_DIR/sandbox-$app_name-ssh-agent`; starts `ssh-agent -D -a "$XDG_RUNTIME_DIR/sandbox-$app_name-ssh-agent"` in the background with `SSH_ASKPASS=$HOME/bin/sandbox-ssh-askpass`, `SSH_ASKPASS_REQUIRE=force`, `SANDBOX_APP=$app_name`; waits up to 5 s for the socket, else exit `1`; kills it in the `trap`; binds the socket to `$XDG_RUNTIME_DIR/ssh-agent` and sets `SSH_AUTH_SOCK` to that path.
- With `--net-filter`, `sandbox-app` writes `ssh`, `scp`, `sftp` into `$app_dir/bin`: `ssh` runs `exec /usr/bin/ssh -o ProxyCommand='socat - PROXY:127.0.0.1:%h:%p,proxyport=3128' "$@"`; `scp` runs `exec /usr/bin/scp -S /sandbox-bin/ssh "$@"`; `sftp` runs `exec /usr/bin/sftp -S /sandbox-bin/ssh "$@"`. Without `--net-filter` those three files are removed.

- [ ] **Step 1: Write failing tests** (fake `bwrap`, fake `ssh-agent` that logs its arguments and the three environment variables and binds the socket it gets after `-a`). `test_ssh_agent_is_started_and_bound`: the fake saw `-D -a <runtime>/sandbox-demo-ssh-agent`, `SSH_ASKPASS=<home>/bin/sandbox-ssh-askpass` and `SANDBOX_APP=demo`; the bwrap log has the `--bind` pair to `<runtime>/ssh-agent` and `--setenv SSH_AUTH_SOCK <runtime>/ssh-agent`. `test_launch_fails_when_the_agent_does_not_start`: fake exits `1` → status `1`, `bwrap` not called. `test_filtered_launch_writes_ssh_wrappers`: after a `--net-filter` run, `~/.sandbox/demo/bin/ssh` contains the exact `ProxyCommand` line above and `scp` contains `-S /sandbox-bin/ssh`; after an unfiltered run the three files are gone.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** in `sandbox-app`.
- [ ] **Step 4: Run to verify they pass**, then `tests/test_sandbox_netfilter_launch.py`.

### Task 11: Scripts around `sandbox-app`

**Files:**
- Modify: `sandbox-setup/scripts/run-app.sh`, `sandbox-setup/scripts/install-launchers.sh`, `sandbox-setup/scripts/install-wrapper.sh`, `sandbox-setup/scripts/undo.sh`
- Create: `sandbox-setup/net-defaults/claude/allowed-domains`, `sandbox-setup/net-defaults/claude/link-domains`, and the same two files under `net-defaults/chatgpt/` and `net-defaults/vscode/`
- Test: `tests/test_sandbox_netfilter_launch.py`

**Interfaces:**
- `run-app.sh` accepts `--net-filter`, `--net-log`, `--ssh-agent` (any order, with `--no-host-run`) before the app name and passes them to `sandbox-app`.
- `install-launchers.sh <app> [--net-filter] [--ssh-agent]` puts the given flags right after `$wrapper` in every `sandbox-app` command line it writes, including the "Restart without host-run" action; its final `Exec=` check still passes.
- `install-wrapper.sh` also installs `sandbox-net`, `sandbox-ssh-askpass`, `sandbox-ssh-add` into `~/bin`, and copies each `net-defaults/<app>/*` to `~/.sandbox/<app>/` only when the target is missing.
- `undo.sh` removes the three new files from `~/bin`.
- Default lists: `claude/allowed-domains` = `api.anthropic.com`, `claude.ai`, `platform.claude.com`; `claude/link-domains` = `claude.ai`, `platform.claude.com`; the other four files hold one comment line saying to fill them from a `--net-log` run.

- [ ] **Step 1: Write failing tests.** `test_run_app_passes_the_network_flags`: with a fake `$HOME/bin/sandbox-app` logging its arguments, `run-app.sh --net-filter --net-log --ssh-agent vscode` logs those three flags before `vscode`. `test_launchers_carry_the_flags_everywhere`: after `install-launchers.sh claude --net-filter` into a fake home (same setup as the existing launcher tests), every `Exec=` line that calls `sandbox-app` contains `--net-filter`. `test_install_wrapper_keeps_existing_lists`: an existing `~/.sandbox/claude/allowed-domains` with `mine.example` survives a second run; a missing `link-domains` is created with `claude.ai`.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** the four script changes and create the six default files.
- [ ] **Step 4: Run to verify they pass**, then all three sandbox test files; only the baseline failure may remain. Run `shellcheck -S error` on the changed scripts if `shellcheck` is installed.

### Task 12: Verify script and documentation

**Files:**
- Modify: `sandbox-setup/scripts/verify-inside.sh`, `sandbox-setup/SANDBOX-BWRAP.md`

- [ ] **Step 1: Add network checks to `verify-inside.sh`**, run only when `HTTPS_PROXY` is set: `check "no direct network connection" cannot_run timeout 3 bash -c 'exec 3<>/dev/tcp/1.1.1.1/443'`; and a check that an unlisted name is refused by the proxy: `curl -sS -o /dev/null -x "$HTTPS_PROXY" https://sandbox-verify-unlisted.example.net` fails and its output contains `response 403`. Print `note: listed hosts are not checked here, open one by hand`.
- [ ] **Step 2: Document in `SANDBOX-BWRAP.md`.** Add one section "Network filter, sandbox browser and SSH" covering: the three flags and how to pass them to the launchers; the three files in `~/.sandbox/<app>/` and the line format; `--net-log` first run; the link routing table; the sign-in callback; `sandbox-ssh-add <app> <keyfile>` and the key dialog; the risks from the spec's Risks section in the same words. Change the "The network is open" bullet in "Known limits" to say it is open unless `--net-filter` is used. Touch no other line.
- [ ] **Step 3: Run** `bash -n sandbox-setup/scripts/verify-inside.sh` (PASS: no output).

### Task 13: Checks by hand (you)

Needs the finished work; the implementer prepares nothing but the command list in the final report.

- [ ] **Step 1:** Run `scripts/install-wrapper.sh`. Start Claude with `scripts/run-app.sh --net-filter --net-log claude`, sign in, use it. Open `~/.sandbox/claude/network.log` and move the hosts it needs into `allowed-domains` and `link-domains`. Also confirms spec checks 1 (the sign-in link carries `redirect_uri`) and 4 (the app works through the proxy). Repeat for ChatGPT and VS Code, and for Claude Code in a VS Code terminal.
- [ ] **Step 2:** Restart without `--net-log`. Run `verify-inside.sh`: all checks `ok`.
- [ ] **Step 3:** Add a server as `203.0.113.7:22`, run `sandbox-ssh-add vscode ~/.ssh/<key>`, and start VS Code with `--ssh-agent --net-filter`. `ssh` to that server shows the dialog; No refuses, Yes connects. This confirms spec check 6.
- [ ] **Step 4:** Start a server in the sandbox and open its `http://localhost:<port>` link: it opens in the sandbox browser.

## Self-review notes

- Spec coverage: flags (T8, T10, T11), files and line format (T2, T11), proxy (T3, T4, T8), links (T5, T9), callback (T6, T9), SSH (T7, T10), failures (T8, T10 tests), implementation table (T2 to T12), testing (every task), checks (T1, T13).
- Names used across tasks match their Interfaces blocks: `AllowedTarget`, `ConnectDecision`, `LinkRoute`, `decide_connect`, `route_link`, `find_callback_port`, `write_log_line`.
