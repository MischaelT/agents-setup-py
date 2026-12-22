# Sandbox network filter and sandboxed browser

Date: 2026-12-04. Status: waiting for review.

## Goal

A misbehaving or prompt-injected agent in the sandbox cannot send data to a host you did
not list. VS Code, Claude and ChatGPT keep working, and signing in stays as easy as today.

Success means:

- A filtered sandbox has no network of its own. Its only way out is a proxy on the host
  that allows listed domains.
- Sign-in links open in your own browser, and the `localhost` callback reaches the sandbox.
- Every other link opens in a browser inside the same sandbox.
- You can use the agent's servers from that browser.
- `ssh` to listed servers works with your key, which never enters the sandbox. You approve
  every use of the key.

## Out of scope

- Ollama sandboxing. It gets its own spec.
- The host-run command policy, see `2026-12-04-sandbox-host-run-policy-design.md`.
- UDP (voice, QUIC), and services on the host's `localhost`.
- Letting the sandbox read your own `ssh-agent`, keys or `~/.ssh`.
- Publishing sandbox ports to the host.
- Reading or decrypting traffic.

## Order of work

The host-run policy work changes the same files and is not committed yet. You decided to
edit those files in place, on top of its uncommitted changes, and to make no commits. You
commit later, and the two sets of changes then share files.

## Check first

These are assumptions. If one fails, the work stops and you decide how to go on. Checks
2, 3 and 5 run first. Checks 1, 4 and 6 need the finished proxy and your sign-ins, so they
run last, by hand.

1. The sign-in links of the Claude app, Claude Code (terminal and VS Code extension) and
   Codex carry the callback address in a `redirect_uri` parameter.
2. `nsenter --user --preserve-credentials --net --target <sandbox pid>` reaches the
   sandbox's `localhost` without root.
3. Google Chrome starts inside the sandbox without `--no-sandbox`. That flag is not added
   without your approval.
4. Each app works through an HTTP proxy.
5. `ssh-agent` runs the program named in `SSH_ASKPASS` for a key added with `ssh-add -c`,
   and refuses the use of the key when that program exits with a non-zero status.
6. `ssh` reaches a listed server through the proxy with `socat ... PROXY:`.

## 1. Flags

| Flag of `sandbox-app` | Effect |
|---|---|
| none | As today: open network, links open in your browser |
| `--net-filter` | No network except the proxy. Links are routed as in section 4 |
| `--net-log` | Only with `--net-filter`. Allows every public domain and logs it, to build the lists |
| `--ssh-agent` | Gives the sandbox a separate `ssh-agent` on the host, see section 6 |

- `run-app.sh` accepts all three flags.
- `install-launchers.sh` accepts `--net-filter` and `--ssh-agent` and writes them into every
  command line it creates, including the "Restart without host-run" entry. Pass them on
  every run.
- A running sandbox remembers its mode. A launch with `--net-filter` that finds an
  unfiltered sandbox of the same name stops with an error and does not join it.

## 2. Files

All in `~/.sandbox/<app>/`, which the sandbox cannot see or change.

| File | Content |
|---|---|
| `allowed-domains` | Domains the proxy lets through, one per line |
| `link-domains` | Domains whose links open in your own browser |
| `network.log` | One line per decision: time, allowed or refused, host, port, reason |

- A line is an exact name (`claude.ai`) or `*.example.com`, which matches subdomains only.
  Matching ignores case and a trailing dot. Empty lines and `#` comments are skipped.
- In `allowed-domains` a line can carry a port: `server.example.com:22`. Without a port it
  means 443. A line can also be an IP address, for servers without a name: `203.0.113.7:22`,
  `10.0.0.5:8080` or `[2001:db8::1]:22`. Private addresses are allowed this way.
- A missing or unreadable list is an empty list.
- The lists are read on every decision, so an edit needs no restart.
- The log never holds paths or query strings: sign-in links carry codes.
- `link-domains` is kept short. Sites that accept uploads, such as `github.com`, do not
  belong in it.
- Default lists live in `sandbox-setup/net-defaults/<app>/`. `install-wrapper.sh` copies
  them only where no list exists. The defaults come from the checks and a `--net-log` run.

## 3. Proxy

`sandbox-net proxy` runs on the host and listens on a Unix socket that it creates itself.
The socket is bound into the sandbox. Inside, `socat` serves it on `127.0.0.1:3128`.

The proxy accepts only `CONNECT`, to a name or an IP address with a port.

For a name, all of these must hold:

- The name and the port are listed in `allowed-domains`.
- Every address the name resolves to is public. The proxy connects to one of the checked
  addresses, so a second DNS answer cannot redirect it.

For an IP address, the address and the port must both be listed.

Loopback and unspecified addresses are always refused, listed or not.

With `--net-log` a name or a public IP address on port 443 needs no listing. Private
addresses and other ports still do.

The sandbox gets `HTTP_PROXY` and `HTTPS_PROXY` in both letter cases, `NO_PROXY` for
`localhost`, `127.0.0.1` and `::1`, and `NODE_USE_ENV_PROXY=1`. The launch commands of
Claude, ChatGPT and VS Code also get `--proxy-server=http://127.0.0.1:3128`.

`--unshare-all` stays and `--share-net` is left out.

## 4. Links

The sandbox's `xdg-open` still writes the link into the link pipe. The host decides, with
`sandbox-net route-link`. The existing check stays: one line, `http` or `https`, no spaces
or control characters.

| Link | Opens in |
|---|---|
| `https` and the host matches `link-domains` | Your browser |
| Everything else | Chrome inside the sandbox |

There is no confirmation dialog.

The host starts Chrome in the sandbox through the existing launch relay:

```
/usr/bin/google-chrome --user-data-dir=<home>/.config/sandbox-browser \
  --ozone-platform=wayland --proxy-server=http://127.0.0.1:3128 <link>
```

- Each sandbox has its own browser profile.
- `localhost` skips the proxy, so the agent's servers work.
- Unlisted sites are refused by the proxy. To read one, copy the link into your browser.
- Without Chrome the link is not opened, and the log says why.

## 5. Sign-in callback

Before your browser opens a `link-domains` link, the host looks for a `redirect_uri` with
scheme `http`, host `localhost`, `127.0.0.1` or `[::1]`, and a port from 1024 to 65535.

If there is one, the host listens on that port on its own `localhost` and passes each
connection to the same port inside the sandbox. It enters the sandbox's network namespace
with `nsenter`. The host follows no file path that the sandbox provides.

- The forwarder lives for 5 minutes or until the sandbox ends.
- One forwarder per sandbox. A new one replaces the old one.
- If the port is busy on the host, the link still opens, the log records the refusal, and
  you can paste the code by hand where the program offers that.

The `claude://` return link of the Claude app keeps using the launch relay.

## 6. SSH

With `--ssh-agent`, `sandbox-app` starts a new `ssh-agent` on the host for this sandbox. It
is not your own agent, and it holds no key until you add one.

- The agent's socket is created by the host in the runtime folder and bound into the
  sandbox, where `SSH_AUTH_SOCK` points to it.
- The agent starts with `SSH_ASKPASS` set to `sandbox-ssh-askpass`. For every use of a key
  that was added with `-c`, it shows a dialog: the sandbox name and the key. Yes allows one
  use. No, closing the dialog, or 120 seconds without an answer refuses it.
- You add a key with `sandbox-ssh-add <app> <keyfile>`. It runs `ssh-add -c` against that
  agent, and the passphrase prompt stays on your terminal.
- The agent ends with the sandbox. You add the key again the next time.

With `--net-filter`, `/sandbox-bin` also holds wrappers named `ssh`, `scp` and `sftp`, which
come first in `PATH`. `ssh` adds
`-o ProxyCommand='socat - PROXY:127.0.0.1:%h:%p,proxyport=3128'`, so the connection goes
through the proxy and only listed servers answer, for example `203.0.113.7:22`. `scp` and
`sftp` call that wrapper with `-S`.

`ssh-agent` does not tell the dialog which server the program is connecting to.

## 7. Failures

Every failure blocks; none opens the network.

- `--ssh-agent` is given and the agent does not start: the app does not start.
- No `socat`, `nsenter` or Python, or the proxy does not start: the app does not start.
- The proxy dies: the app has no network until you restart it.
- Routing a link fails: the link is not opened in your browser.

## 8. Implementation

`sandbox-net` is a new Python script, standard library only, run as `/usr/bin/python3 -I`,
with the subcommands `proxy` and `route-link`.

| File | Change |
|---|---|
| `sandbox-setup/sandbox-net` | New: proxy, link routing, callback forwarder |
| `sandbox-setup/sandbox-ssh-askpass` | New: the approval dialog for key use (bash, `zenity`) |
| `sandbox-setup/sandbox-ssh-add` | New: adds a key to the agent of one sandbox |
| `sandbox-setup/sandbox-app` | Flags, mode record, proxy and bridge, environment, link loop, agent, SSH wrappers |
| `sandbox-setup/net-defaults/` | New: default lists |
| `sandbox-setup/scripts/install-wrapper.sh` | Install `sandbox-net`, the two SSH helpers and missing lists |
| `sandbox-setup/scripts/install-launchers.sh` | `--net-filter`, `--ssh-agent` |
| `sandbox-setup/scripts/run-app.sh` | `--net-filter`, `--net-log`, `--ssh-agent` |
| `sandbox-setup/scripts/undo.sh` | Remove `sandbox-net` and the two SSH helpers |
| `sandbox-setup/scripts/verify-inside.sh` | Network checks |
| `sandbox-setup/SANDBOX-BWRAP.md` | Usage and limits |
| `tests/test_sandbox_net.py` | New |

## 9. Testing

Automated:

- Domain matching, including `*.example.com` against `example.com` and `badexample.com`.
- Refusal of unlisted names and IP addresses, unlisted ports, plain HTTP, loopback even
  when listed, and names that resolve to loopback or private addresses.
- A listed private IP address with its port is allowed.
- `sandbox-ssh-askpass` exits with status 0 only when the dialog answer is Yes (fake
  `zenity`).
- Link routing and which `redirect_uri` values start a forwarder.
- A filtered launch passes no `--share-net` to `bwrap`, and refuses to join an unfiltered
  sandbox.

By hand on the host:

- `verify-inside.sh`: a direct connection and an unlisted domain fail, a listed one works.
- Sign in to each app.
- Start a server in the sandbox and open its link.
- `sandbox-ssh-add`, then `ssh` to a listed server: the dialog appears, No refuses, Yes
  connects, and an unlisted server does not answer.

## Risks

- A listed site that accepts uploads can still receive data.
- Only the proxy request names the host. On a shared CDN, a program can reach another site
  behind a listed name (domain fronting).
- `host-run` commands run on the host and are not filtered.
- The agent can read the sandbox browser's profile. Do not sign in to accounts there.
- The sandbox can make a `link-domains` link of its own, which opens in your browser, and
  with it open one forwarder on a free host port for 5 minutes.
- Names that resolve to private addresses, for example over a VPN, are refused. List the IP
  address instead.
- A listed IP address of this computer reaches the services that listen on it.
- The key dialog shows the key, not the server. One approval lets the program open a
  connection to any listed server that accepts the key, and run any command there. `ssh`
  with `ControlMaster` keeps such a connection open without a new dialog.
- While the key is loaded, a program in the sandbox can make the dialog appear at any time.
  Read it, and answer No when you did not expect it.
- A server you connect to has its own internet access, and so is a way around the filter.
- `ssh-add -h <server>` limits a key to one server, if `ssh-add` and your servers support
  destination constraints. The helper does not set it.
- Programs that ignore the proxy settings have no network.
- The scripts are installed from a folder the sandbox can write. Read `git diff` before you
  run the install scripts.
