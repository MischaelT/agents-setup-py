# Run VS Code and the Claude and ChatGPT desktop apps in one bubblewrap sandbox

## Goal

Run three programs so that they, and everything they start, see only:

- two real folders, `~/github` and `~/_proj` (read/write),
- a private fake home per program, which holds its settings, sign-in and tools,
- the system files they need (read-only).

The programs are the Claude desktop app, the ChatGPT desktop app, and VS Code with its AI
extensions. One wrapper script, `~/bin/sandbox-app`, runs all three. Your real home
(`~/.ssh`, `~/.aws`, `~/.gnupg`, browser profiles, other projects) is not visible inside.
A command such as `rm -rf ~` can only delete the private fake home. The two real folders are
the exception, see "Known limits".

The kernel enforces this with mount and process namespaces. It does not depend on the
program behaving well.

## 1. How it fits together

| Program | Sandbox name | Command run inside | Fake home |
|---|---|---|---|
| Claude desktop app | `claude` | `claude-desktop` | `~/.sandbox/claude/home` |
| ChatGPT desktop app | `chatgpt` | `chatgpt` | `~/.sandbox/chatgpt/home` |
| VS Code | `vscode` | `/usr/share/code/code` | `~/.sandbox/vscode/home` |

The sandbox name only picks the folder `~/.sandbox/<name>`, with the fake home in `home/`. Programs with different names do not share
settings, sign-in or tools.

Every step below is a script in [scripts/](../scripts/). This guide only calls them. Each script
starts with a header comment that says what it does and what it changes. Paths in this guide
are relative to `setup-sandbox/`, the parent of this folder.

| Script | Section | What it does |
|---|---|---|
| `install-apparmor-profile.sh` | 2 | Lets `/usr/bin/bwrap` create user namespaces (uses sudo). |
| `install-wrapper.sh` | 3 | Installs the wrapper `sandbox-app`, the kill command `sandbox-stop`, `sandbox-host-run` (the host side of `host-run`) and `sandbox-tray-bridge` (the tray icon) into `~/bin`. |
| `run-app.sh [--no-host-run] <claude\|chatgpt\|vscode> [folder]` | 4 | Starts one program in its sandbox from a terminal. |
| `install-launchers.sh <claude\|chatgpt\|vscode\|all>` | 5, 6 | Makes the normal icons and `vscode://` links start the sandbox. |
| `copy-data.sh <claude\|chatgpt\|vscode> [--no-tools\|--tools-only]` | 7, step 1 | Copies app data and command-line tools into a fake home. |
| `copy-claude-files.sh <claude\|vscode>` | 7, step 2 | Copies `~/.claude` (with skills and plugins) and `~/.claude.json`. |
| `copy-codex-files.sh <chatgpt\|vscode>` | 7, step 3 | Copies `~/.codex` and `~/.agents` (Codex skills). |
| `set-vscode-keyring.sh` | 8 | Stops the keyring warning of VS Code. |
| `verify-inside.sh` | 9 | Checks the isolation from inside a sandboxed program. |
| `verify-outside.sh` | 9 | Checks from the host that the programs run under `bwrap`. |
| `undo.sh [--apparmor] [--delete-data]` | Undo | Removes the launchers and the wrapper. |

## 2. Requirements

- `bwrap` installed (`/usr/bin/bwrap`).
- A Wayland session (`XDG_SESSION_TYPE=wayland`). For X11 see "X11 sessions" at the end.
- A default browser, which `xdg-open` on your host starts for links.
- `xdg-dbus-proxy` (`/usr/bin/xdg-dbus-proxy`) and a tray host such as Plasma, for the tray icon
  of the Claude and ChatGPT apps. Without the proxy they start without a tray icon.
- `dbus-daemon`, `gdbus`, `gnome-keyring-daemon` and, for the tray, the system Python with `gi`
  (`python3-gi`). They run inside the sandbox from the read-only `/usr`.
- On systems with `kernel.apparmor_restrict_unprivileged_userns=1` (KDE neon, Ubuntu 24.04
  and newer), an AppArmor profile for `bwrap`. Without it a desktop launch fails with
  `bwrap: setting up uid map: Permission denied`.

Install the profile once:

```bash
scripts/install-apparmor-profile.sh
```

It copies [apparmor/bwrap](../apparmor/bwrap) to `/etc/apparmor.d/bwrap` and loads it. The profile
lets only `/usr/bin/bwrap` create user namespaces. After this, any program that runs `bwrap`
can create user namespaces on this machine.

## 3. The wrapper script

The wrapper is the file [bin/sandbox-app](../bin/sandbox-app). Install it:

```bash
scripts/install-wrapper.sh
```

It copies the file to `~/bin/sandbox-app` and makes it executable. It also installs
`sandbox-stop` (see "Stop a program" below) and `sandbox-host-run` (see "Run commands on the
host" below). Make sure `~/bin` is on your `PATH`, or call the scripts by their full path. To change the wrapper, edit `bin/sandbox-app` and run the
install script again.

What it does:

- `--unshare-all --share-net`: new mount, PID, IPC, UTS and user namespaces. The network is
  shared, because the programs need the internet.
- `--die-with-parent --new-session`: the sandbox ends when the launcher ends, and terminal
  injection through `TIOCSTI` is blocked.
- `--clearenv`: your environment is dropped. API keys exported in your shell do not reach
  the program.
- `/usr`, `/etc`, `/opt`: system files, read-only. `/run/systemd/resolve` is bound
  read-only because `/etc/resolv.conf` points into it. Without it DNS fails. With
  `--net-filter` it is not bound: its resolver socket is open to every user, so a program could
  send data out in host names around the proxy. The proxy looks names up itself, on the host.
- Fake home: `~/.sandbox/<name>/home` is mounted as `$HOME`. `~/github` and `~/_proj` are
  mounted inside it, read/write. Nothing else of your home exists.
- Window buttons: on Wayland GTK takes the window button layout from GSettings (and ignores
  `settings.ini`). The fake home has no desktop settings, so GTK would show a close button only.
  The wrapper sets `GSETTINGS_BACKEND=keyfile` and writes `button-layout` with minimize, maximize
  and close into `.config/glib-2.0/settings/keyfile` in the fake home. It keeps a `button-layout`
  that is already there, so edit that file to change the layout.
- Wrapper files: the info file, the relay pipe and the scripts live in `~/.sandbox/<name>`,
  next to `home/`, and are not mounted. The program cannot see or replace them. The wrapper
  runs on the host and writes there, so the program must never control those paths. The
  scripts are mounted read-only at `/sandbox-bin`, and the relay pipe at
  `$XDG_RUNTIME_DIR/launch-relay`.
- Display: only the Wayland socket and `/dev/dri` (GPU).
- Session bus: a private one inside the sandbox. The program cannot reach your session bus, the
  desktop portal or any other service on it, so it cannot ask the desktop to start other
  programs. The private bus starts no service on demand. It carries a keyring of its own
  (section 8) and, with `--tray`, the tray bridge.
- Tray: the Claude and ChatGPT launchers start the wrapper with `--tray`. The wrapper then starts
  `xdg-dbus-proxy` on the host and mounts its socket in the sandbox as a second bus,
  `$XDG_RUNTIME_DIR/tray-bus`. The filter lets the sandbox talk only to
  `org.kde.StatusNotifierWatcher` (the tray host of Plasma) and own only
  `org.freedesktop.StatusNotifierItem-<number>-1` to `-5`. Every other call and name is refused.
  The number comes from the sandbox name, so two sandboxes do not collide. `sandbox-tray-bridge`,
  inside the sandbox, acts as the tray host on the private bus and copies each tray icon of the
  program to the filtered bus. On the way it paints the icon green, so a sandboxed app is told
  apart from an unsandboxed copy, and adds a "Quit sandbox" entry to the tray menu (see "Stop a
  program" below).
- Links: the sandbox gets its own `xdg-open`, both on `PATH` and mounted over
  `/usr/bin/xdg-open`, so absolute-path calls also use the relay. It writes the link into a pipe. A loop in the
  wrapper, outside the sandbox, reads the pipe and starts your browser only for a one-line
  `http(s)` link without spaces. Every other link is dropped. The check cannot be skipped
  from inside, because the pipe is the only way out.
- Relay: a second launch of the same name does not start a second sandbox. It writes its
  command to a pipe, and a listener inside the running sandbox runs it there. This is what
  makes single-instance hand-off work, for example the `claude://` sign-in link or a second
  VS Code window. Two launches at the same moment take turns: the second waits until the first
  sandbox runs, then joins it.
- Host commands (on unless `--no-host-run`): the sandbox gets one more pipe, to a loop in the
  wrapper outside the sandbox, and a `host-run` command that writes into it. With the flag there
  is no such pipe and no such command. See "Run commands on the host" below.

Not shared on purpose: the real session bus (apps started with `--tray` get the filtered one
described above, next to their private bus), `$SSH_AUTH_SOCK`, the X11 socket, the Docker socket, and your keyring.

### Stop a program

Closing the window of the Claude or ChatGPT app only hides it, and the app keeps running. Quit it
from its tray icon. If the tray icon does not show, or for VS Code, run this in a normal terminal
on the host, not inside a sandbox:

```bash
~/bin/sandbox-stop claude
```

Use `chatgpt` or `vscode` in place of `claude` for the other programs. The command kills the
sandbox and everything in it with `SIGKILL`, so unsaved work in the program is lost. It does
nothing if the sandbox is not running. Extra arguments are run on the host after the stop, so
`~/bin/sandbox-stop claude claude-desktop` also opens the normal, unsandboxed app. The Claude and
ChatGPT launchers get a "Quit sandbox" entry in their right-click menu, which runs exactly that
(section 5): the sandbox stops and the unsandboxed app opens, with no isolation. The green tray
icon of a sandboxed app has the same "Quit sandbox" entry at the end of its menu. It sends `USR1`
to `start-app`, which kills every other process in the sandbox and exits with status 199. A
program in the sandbox can end it with 199 as well, so the wrapper first asks on the host
whether to start the same command outside the sandbox, without any link it was started with. No,
closing the dialog or two minutes without an answer starts nothing. Without `zenity` nothing
starts either.

Claude's own "Launch at login" setting, switched on outside the sandbox, writes
`~/.config/autostart/claude-desktop.desktop` with the bare program, so Claude starts unsandboxed
at login. `install-launchers.sh claude` changes that file, if it is there, to start the sandbox.

### Run commands on the host

Sometimes a program in the sandbox needs one thing the sandbox cannot do, such as `kubectl`
through Teleport, `docker` or `git push`. Every sandbox therefore gets the `host-run` command.
Some read-only commands run at once. Everything else needs you at the keyboard.

To take `host-run` away, start the sandbox with `--no-host-run`
(`scripts/run-app.sh --no-host-run vscode`), or use "Restart without host-run" in the right-click
menu of the Claude or ChatGPT icon. A running sandbox keeps the setting it started with, so
clicking the icon again does not bring `host-run` back: quit the app first. The host needs
`zenity` (`sudo apt install zenity`) and a `sudo` that asks for a password.

Inside the sandbox:

```bash
host-run 'kubectl --context=teleport.example.com-staging -n web get pods'
```

Several commands can be approved at once:

```bash
host-run --batch <<'EOF'
kubectl --context=teleport.example.com-staging -n web scale deployment/api --replicas=0
kubectl --context=teleport.example.com-staging -n web apply -f migration.yaml
EOF
```

A request takes 1 to 10 commands of up to 500 printable ASCII characters each, and runs in the
current folder, which must be under `~/github` or `~/_proj`. Commands run in order and stop at the
first failure. A request has five minutes of run time and 64 KiB of output. `host-run` exits with
the status of the first failed command; 77 means the host refused, 124 means time ran out.

#### What runs without asking

`kubectl` and `tsh` commands run without a shell, so `;`, `|` and `>` are plain text. Pipe the
output of `host-run` inside the sandbox instead. Every `kubectl` command except
`kubectl config current-context` must have exactly one `--context`.

| Class | Commands |
|---|---|
| Automatic | `get`, `describe`, `logs`, `top` of pods, deployments, replicasets, statefulsets, daemonsets, jobs, cronjobs, services, endpoints, ingresses, events, autoscalers and nodes, with `-n` or `-A`, on a context listed for this app. Also `tsh status`, `tsh kube ls`, `kubectl config current-context`. |
| Ask | Every other command, including `get secret`, `get configmap`, `exec`, `apply`, `delete`, `tsh kube login`, and all of `docker`, `bash` and `git`, which run through `bash -c`. |
| Refused | `proxy`, `port-forward`, `attach`, `edit`; flags that change the server or identity (`--server`, `--token`, `--kubeconfig`, `--as` and the like); `-i`, `-t`, `--watch`, `logs -f`; `-k`; unknown short flags such as `-v`; `tsh login` and `tsh logout`. |

Only the flags `-n`, `-A`, `-o wide|yaml|json|name`, `-l`, `--field-selector`, `--tail`,
`--since`, `-c`, `--previous`, `--all-containers` and `--timestamps` keep a read automatic.

#### Policy file

`~/.sandbox/<name>/host-run-policy.toml` on the host, which the sandbox cannot see. Without it
nothing runs automatically. `<name>` is `claude`, `chatgpt` or `vscode`.

```toml
auto_read_contexts = ["teleport.example.com-staging"]
production_contexts = ["teleport.example.com-prod"]
```

Take the names from `kubectl config get-contexts`. A context in both lists counts as production:
reads ask, and the dialog starts with `PRODUCTION`. An unknown key or bad syntax turns automatic
runs off, and the dialog and the log say why. Run `tsh login` and `tsh kube login` yourself.

#### Approval

A dialog shows the commands, the folder, and the cluster and namespace of each `kubectl` command,
and asks for your sudo password. For `kubectl ... -f <file>` a scrollable window opens first. It
shows the file, and for `apply` also the `kubectl diff`, which does not reflect other flags such
as `--prune`. A request too long for the password dialog is shown there as well. The host runs the copy that you saw, so a
later change of the file has no effect. A file outside `~/github` and `~/_proj`, over 64 KiB, not
UTF-8 or with hidden control characters is refused. A diff is computed before any command of a
batch runs, so it ignores their effect. Closing a window, a wrong password or two minutes without
an answer runs nothing.

Three or more spaces in a row are shown as `[N spaces]`, so padding cannot push the end of a
command out of the dialog. The commands start in the folder the dialog shows, even if a program
in the sandbox renames that folder or puts a link in its place while the dialog is open.

sudo only proves that you are at the machine, because the command itself does not run through
sudo. With `NOPASSWD` in sudoers the password would confirm nothing, so every request that needs
approval is refused. A program or `KUBECONFIG` found in a folder the sandbox can write never runs
without asking, and `sudo`, `zenity` and everything that runs before your approval are never taken
from such a folder.

Every decision, automatic runs included, is appended to `~/.sandbox/<name>/host-run.log`, outside
the fake home. Requests are handled one at a time, and a refusal delays the next by three seconds.

#### Instructions for the agent

Add these to the `CLAUDE.md` or `AGENTS.md` inside the sandbox. Safety does not depend on them.

- Use `host-run` for `kubectl` and `tsh`.
- Always give `--context` and `-n`.
- Send related changes as one `host-run --batch`.
- Give the tool call a timeout of 10 minutes: approval can take a while.
- After a refusal, do not retry or work around it.

## 4. Run each program by hand first

Test in a terminal, because a launcher icon hides error messages. Close any running copy of
the program first.

```bash
scripts/run-app.sh claude
scripts/run-app.sh chatgpt
scripts/run-app.sh vscode ~/github/agents-setup-py
```

For VS Code, the script calls `/usr/share/code/code`, not `code`. The `code` script starts VS
Code and exits at once, and that ends the sandbox with it. Give your project (`~/github/...`
or `~/_proj/...`) as the folder. Without a folder it opens `~/github`.

The first start of each program has no sign-in. Sign in again, or move your data in
(section 7).

If something fails:

| Symptom | Fix |
|---|---|
| `bwrap: setting up uid map: Permission denied` | Install the AppArmor profile (section 2). |
| `ERR_NAME_NOT_RESOLVED` in the program | `/run/systemd/resolve` is not bound. Check the wrapper script. With `--net-filter` this is by design: the program reaches hosts only through the proxy (`HTTPS_PROXY`). |
| `bwrap: Can't find source path` | A bound path is missing. Check `$WAYLAND_DISPLAY`, `~/github` and `~/_proj`. |
| `No usable sandbox!` or a crash at start | Add `--no-sandbox`. Chromium's own sandbox cannot nest in `bwrap` on systems that restrict user namespaces. The `bwrap` sandbox still protects your files. |
| Window never appears | Run from a terminal and read the output. Check that no old copy is running. |
| Blank or broken graphics | Add `--disable-gpu`, or check that `/dev/dri` exists. |
| Sign-in link opens the wrong program | The program is a link handler on your system. The sandbox's own `xdg-open` should prevent this. Check that you started it through the wrapper. |
| `~/github` and `~/_proj` are missing, but `~/home/github` exists | The program was running while data moved into `home/` (section 3). Close it and start it again with the new wrapper. |
| No history and a sign-in prompt after the move into `home/` | The old wrapper is still installed. `grep -q sandbox-bin ~/bin/sandbox-app` must succeed, and the `Exec=` line of the launcher must call it (section 5). |

## 5. Make the normal icons start the sandbox

A launcher in `~/.local/share/applications` with the same file name overrides the system
one.

### Claude and ChatGPT

```bash
scripts/install-launchers.sh claude
scripts/install-launchers.sh chatgpt
```

Claude and ChatGPT always run outside the VPN. Every `Exec=` line of their launchers starts with
`/usr/local/bin/novpn`, so first run `sudo ./setup-vpn/killswitch install-bypass` (see
[the VPN README](../../setup-vpn/README.md)). `scripts/run-app.sh` does the same.

The script prints every `Exec=` line and fails if one does not call
`/home/<you>/bin/sandbox-app` or `/home/<you>/bin/sandbox-stop`. Both launchers pass `--tray`
to the wrapper (section 3). The Claude launcher also passes `--host-links`, so the `claude://`
sign-in link goes to the normal, unsandboxed Claude when that one runs, or when no sandbox runs.
It reaches the sandbox through the relay only while the sandbox runs and the unsandboxed Claude
does not. To sign in inside the sandbox, quit the unsandboxed Claude first. The right-click
actions of the launcher (New Chat and so on) always stay in the sandbox. Each launcher also gets
a "Quit sandbox" entry in its right-click menu (see "Stop a program" in section 3), and a
"Restart without host-run" entry that starts the sandbox again with `--no-host-run`.

Close old copies started before you installed the wrapper, because they have no relay
listener. A pinned panel icon refers to the launcher by name and needs no change.

## 6. VS Code launcher

VS Code has two launchers. One opens the editor, and one handles `vscode://` links, which
sign-ins such as GitHub and Claude Code use. Your system's `vscode://` handler starts the
unsandboxed VS Code, so the second one matters.

```bash
scripts/install-launchers.sh vscode
```

`install-launchers.sh all` does sections 5 and 6 in one go.

Files that you open from outside `~/github` and `~/_proj` do not exist inside the sandbox,
so they will not open.

## 7. Move your current data into the sandboxes

Each fake home (`~/.sandbox/<name>/home`) starts empty. Close the sandboxed program before you copy into it,
because its databases are in use. A rerun keeps files that exist only in the sandbox.
The copy scripts read from your real home and change nothing there. A program in the sandbox can
replace a folder of its fake home with a link to a host folder, and a copy would follow that link.
So the scripts check every target first and stop with an error if it leads out of the fake home.
Close the program before you copy, so that it cannot put a link there after the check.

Chats and projects of the desktop apps live on the server. Each desktop app's own saved
sign-in is encrypted with a key from your host keyring, so the copy does not carry it:
sign in again. Plain files in `~/.claude`, `~/.claude.json` and `~/.codex` are copied as
they are. They include the Claude Code and Codex sign-ins, and the sandboxed program can
read them. This is intended.

The copy has three steps. Step 1 is for every program. Run step 2 if you use
Claude Code, step 3 if you use Codex, or both. Each step skips what your host does not have.
Steps 2 and 3 stop with an error if `~/.claude` or `~/.codex` is missing.

| Program | 1. App data and tools | 2. Claude Code files | 3. Codex files |
|---|---|---|---|
| Claude desktop app | `copy-data.sh claude` | `copy-claude-files.sh claude` | not used |
| ChatGPT desktop app | `copy-data.sh chatgpt` | not used | `copy-codex-files.sh chatgpt` |
| VS Code | `copy-data.sh vscode` | `copy-claude-files.sh vscode` | `copy-codex-files.sh vscode` |

### Step 1: app data and command-line tools

```bash
scripts/copy-data.sh claude    # Claude desktop app
scripts/copy-data.sh chatgpt   # ChatGPT desktop app
scripts/copy-data.sh vscode    # VS Code
```

App data:

- Claude app: `claude-code-sessions` holds the list of Code-tab sessions. Without it the
  transcripts from step 2 are not shown.
- VS Code: extensions, user settings, `globalStorage` and `workspaceStorage`. The extension
  paths are the same inside the sandbox, so they resolve. `.vscode/argv.json` is never copied
  (section 8). Logins that extensions keep in `globalStorage` can be encrypted with your host
  keyring key, which the sandbox does not have. Those extensions ask you to sign in again.
- ChatGPT app: `~/.config/Codex`, the app's own settings and local state, without its
  Chromium caches. A rerun keeps the sandbox version of files that already exist.

Tools: your tools in `~/.local/bin` and `~/.bun` are not visible inside the sandbox, so the
script copies `uv`, `uvx`, `but` (GitButler), `ruff`, `bun` and `~/.gitconfig`. Without them
Claude Code cannot run `but`, `uv` or `ruff`, and a plugin whose MCP server starts with
`~/.bun/bin/bun` (for example context-mode) fails to start. This gives the program tools of
your own, so add `--no-tools` if you want it to have none. After you update a tool on the
host, `--tools-only` copies just the tools again, and the program can stay open. Restart it so
that plugins try their MCP servers again.

The symlinks in the tool folders are absolute paths under `/home/admin`. They still resolve,
because the fake home has the same path. The copy is about 600 MB. `~/.gitconfig` has no
secrets, but its credential helper `gh auth git-credential` finds no login in the sandbox, so
pushes over HTTPS fail there. Push from a normal terminal. GitButler needs `but setup` once per
repository inside the sandbox.

To check, run this in the Code tab of the Claude app:

```bash
but --version && uv --version && ruff --version && bun --version
```

If the context-mode MCP does not start, its log
(`~/.cache/claude-cli-nodejs/*/mcp-logs-plugin-context-mode-context-mode/`) shows
`Connection failed (ENOENT) ... posix_spawn 'stdio'` until the tools are copied. After the
copy, run `/mcp` and Reconnect on the plugin.

### Step 2: Claude Code files

```bash
scripts/copy-claude-files.sh claude
scripts/copy-claude-files.sh vscode
```

`~/.claude` is copied whole: transcripts of all projects, `.credentials.json` (your Claude
Code sign-in), settings, rules, hooks, skills and plugins. `~/.claude.json` holds your MCP
servers and per-project state. VS Code also gets the `claude` command. The Claude app brings
its own Claude Code, so it gets none.

Skills in `~/.claude/skills` are often symlinks. A link works inside the sandbox only if its
target is under `~/github` or `~/_proj`. Plugins are copied with their caches and need the
tools from step 1.

A rerun keeps the sandbox version of every file in the Claude app. In VS Code it replaces
files that differ with the host version and keeps files that exist only in the sandbox, except
`~/.claude/projects` and `~/.claude.json`, which keep the sandbox version once it exists. To
refresh one of them, delete the sandbox copy first.

`~/.claude/projects` holds the Claude Code transcripts, which the Claude extension lists as
past chats. Only chats for folders under `~/github` or `~/_proj` can be opened, because no
other folder exists inside the sandbox.

Claude Code in the sandbox follows the same rules as on the host, for example the GitButler
rules. Hooks keep their host paths (`/home/admin/.claude/hooks/...`), which exist in the fake
home. Their runtimes must exist too: `node` and `bash` are in `/usr/bin`, and tools from
`~/.local/bin` come with step 1. `CLAUDE.md` imports
`~/github/agents-setup/config/claude/CLAUDE.md`, which exists inside the sandbox because
`~/github` is bound. A Claude Code chat that is already open does not reload these files, so
start a new chat after the copy. Chats you have later in unsandboxed Claude Code appear only
after you run the copy script again. Do not bind-mount the real folders instead, because
transcripts can hold secrets and file contents, and a mount would let a sandboxed agent
read and change all of them.

### Step 3: Codex files

```bash
scripts/copy-codex-files.sh chatgpt
scripts/copy-codex-files.sh vscode
```

`~/.codex` is about 1.5 GB. `~/.agents` holds the Codex skills and is skipped if you have none.
The same symlink rule as for Claude skills applies: a link works only if its target is under
`~/github` or `~/_proj`. VS Code also gets the `codex` command. A rerun keeps the sandbox
version of every file in `~/.codex`, so delete the sandbox copy first to refresh it. `~/.agents`
is refreshed on every run.

## 8. Keyring warnings

The sandbox hides your keyring on purpose, so the wrapper gives each sandbox a keyring of its
own: `gnome-keyring-daemon` on the private session bus, with its file in
`.local/share/keyrings` in the fake home. The password that unlocks it is random, kept in
`~/.sandbox/<name>/.secret-file-password` (outside the fake home, created once) and mounted
read-only at `/sandbox-keyring-password`. The program can read its own secrets; this protects
nothing from the program itself.

The Claude app keeps its sign-in only when such a keyring answers (otherwise its log says
`isEncryptionAvailable=false ... session will not persist` and it asks you to sign in again).
The Claude and ChatGPT launchers start the program with `--password-store=gnome-libsecret` so
that it uses it. `SECRET_BACKEND=file` of libsecret is not enough: Chromium searches for its key
through the Secret Service on the bus. To check it after a start, look for
`isEncryptionAvailable` in the newest lines of `~/.config/Claude/logs/main.log` in the fake home:
there must be no new warning. Sign in once more after the first start with this change.

For VS Code you can answer the prompt "Use weaker encryption", or set it before the first
start:

```bash
scripts/set-vscode-keyring.sh
```

The script never overwrites an existing `argv.json`. If the file has no `password-store`
entry, it stops and tells you to add the line by hand.

The sandbox has no keyring access on purpose: the filter of the tray bus does not allow
`org.freedesktop.secrets` of your session. Allowing it would give the program your whole keyring.
Do not do that.

## 9. Verify

Open a terminal inside the sandboxed program (VS Code terminal, or the Code tab of the
Claude app) and run:

```bash
~/github/agents-setup-py/setup-sandbox/scripts/verify-inside.sh
```

The scripts folder is visible inside the sandbox because it is under `~/github`. The script
prints `ok` or `FAIL` for each check: the home is the private fake home, `~/.ssh` is missing,
`/etc/shadow` is unreadable, `~/github` and `~/_proj` are writable, `/usr` is read-only, and the
environment holds no variable with `key`, `token` or `secret` in it.

In the Claude app, `env` still lists `CLAUDE_CODE_MESSAGING_TOKEN` and `BAGGAGE`. The app sets
them for its own processes. They do not come from your shell, because the wrapper starts with
`--clearenv`. The script skips these two, so any variable it reports needs a look.

From a normal terminal outside, check that the program really runs sandboxed:

```bash
scripts/verify-outside.sh
```

You should see `bwrap` as the parent. If you see the program without it, you started the
original launcher.

To check the tray, start the Claude and ChatGPT apps from their launchers and list the names on
your session bus:

```bash
busctl --user list | grep StatusNotifierItem
```

You should see `org.freedesktop.StatusNotifierItem-101-1` for Claude and
`org.freedesktop.StatusNotifierItem-89-1` for ChatGPT. The number in the middle comes from the
sandbox name (`cksum` of the name modulo 200, plus 4). If the tray icon shows
but a name is missing or has another number, the tray bridge did not use the name the filter
allows.

The script also checks the tools in the VS Code sandbox: it runs a command inside it through
the relay. The relay does not return output to your terminal, so the command writes it to a
file in the fake home, which the script reads on the host.

## 10. Known limits

- **Files in `~/github` and `~/_proj` are not protected.** The programs can delete or change
  them. Use git and backups.
- **Code in these folders runs later outside the sandbox.** A program in the sandbox can
  plant a file that runs with your full rights the next time you use the folder from a normal
  terminal or editor: a git hook (`.git/hooks/*`), `core.hooksPath` or `core.fsmonitor` in
  `.git/config`, `.envrc`, `.vscode/tasks.json`, `.venv/bin/activate`, a `Makefile` or a
  script you run. Your host Claude Code also reads instruction files from these folders, for
  example `~/github/agents-setup/config/claude/CLAUDE.md`, so a changed file there changes
  what your unsandboxed agent does. The plugin marketplaces in
  `~/github/agents-setup/vendor` hold hooks and servers that your host Claude Code runs. The
  scripts of this sandbox are in a shared folder too: `scripts/install-wrapper.sh` copies
  `bin/` into `~/bin`, so a changed file there runs outside the sandbox at the next launch.
  Before you run `install-wrapper.sh`, check `git status` and `git diff` in this folder.
  Before you run git, a build or an agent outside the
  sandbox in a folder the sandbox could write to, check the changes: `git status`, `git diff`,
  and `ls .git/hooks`. Push from a terminal only after you read the diff.
- **The network is open, unless you use `--net-filter`.** Without it the programs can reach the
  internet and your local network, and this setup protects files, not data in transit. See
  "Network filter, sandbox browser and SSH" below.
- **Links.** Only one-line `http(s)` links without spaces open, in your normal browser.
  Other schemes are dropped on purpose. The browser opens any such link, including
  `http://localhost:...` pages, so a program can make it load a page from a local service.
- **The tray bus is a hole in the isolation.** Apps started with `--tray` reach your session bus
  through `xdg-dbus-proxy`, limited to the tray host and their own tray names. They can hand the
  tray host any bus name to register, and it then calls tray methods on that name. Plasma draws
  the icon and menu the app sends. A bug in `xdg-dbus-proxy` or in the tray host could widen this
  access. To go without it, start the app without `--tray` and quit it with `sandbox-stop`
  (section 3).
- **No desktop portal.** Apart from the tray, your session bus is out of reach, so file dialogs of the
  portal and desktop notifications are not available. The apps fall back to their own dialogs or
  lose the feature.
- **Tools in your real home** (`~/.nvm`, `pipx` tools, compilers) are not visible. Copy them
  into the fake home as in section 7, or install them system-wide.
- **Docker** does not work. The Docker socket is not bound, which is the safe choice,
  because access to it is access to root.
- **Programs can create user namespaces.** The Electron apps (VS Code, Claude, ChatGPT) need
  them for their own renderer sandbox, so `sandbox-app` allows them. Each one opens kernel code
  that Ubuntu closes to normal programs, and a kernel bug there could give a program root on the
  host. The apps can do the same outside the sandbox, so the sandbox does not add this risk, but
  it does not remove it either. Keep the kernel up to date. `sandbox-ollama` turns them off
  (`--disable-userns`).
- **The X11 socket of Xwayland is reachable without `--net-filter`.** It is an abstract socket,
  and abstract sockets belong to the network namespace, which the sandbox then shares. Only the X
  cookie, which the sandbox cannot see, keeps it out. Never run `xhost +local:` or
  `xhost +si:localuser:$USER`: either would let the sandbox read your keystrokes in X11 apps.
- **SSH and git push.** Without `--ssh-agent` there is no SSH agent or key in the sandbox. With it, the
  sandbox reaches only a dedicated agent that asks you before each use of a key. Push from outside.
- **Read-only system.** `uv python install` and similar commands that write outside the
  fake home fail. Use the fake home or a normal terminal.
- **Copies go stale.** Tools and data you copied do not update by themselves.
- **`host-run` is a way out of the sandbox, and it is on by default.** An approved command runs
  as you, with your real home and the environment of your desktop session, which can include an
  SSH agent. You approve what you see, not everything it runs: `host-run 'make'` runs whatever the
  `Makefile` says, and `bash <script>`, compose files and images are not shown either. Approve only
  commands you recognise, and read the files they run.
- **Automatic reads leave your machine.** Pod logs, `describe` and `get -o yaml` can contain
  secrets. They go to the program and its AI provider, and the network is open. List only
  clusters where that is acceptable. A read-only Teleport role, if your administrators offer one,
  also enforces this on the server.
- **The password dialog can be imitated.** A program in the sandbox can open its own window on
  the same Wayland display and ask for your sudo password. Type it only in the dialog titled "Run
  on the host?" that follows a request you started. A password prompt that appears when you
  started none is this attack: do not type, and look at `~/.sandbox/<name>/host-run.log`. Use
  `--no-host-run` for a program that never needs the host.
- **A kernel bug or a bubblewrap bug** can break out of the sandbox. For hostile code, use a
  virtual machine.

## Network filter, sandbox browser and SSH

A misbehaving or prompt-injected agent in the sandbox cannot send data to a host you did not
list. A filtered sandbox has no network of its own. Its only way out is a proxy on the host that
lets listed domains through. Sign-in links open in your own browser and the `localhost` callback
reaches the sandbox. Every other link opens in a browser inside the same sandbox. `ssh` to listed
servers works with a key that never enters the sandbox, and you approve every use of the key.

The filter needs `scripts/install-wrapper.sh` (it installs `sandbox-net`, `sandbox-ssh-askpass`
and `sandbox-ssh-add`), `socat`, `nsenter` and Google Chrome. The callback forwarder needs the
AppArmor profile for `nsenter` (`scripts/install-apparmor-profile.sh`). The key dialog needs
`zenity`.

### The flags

| Flag of `sandbox-app` | Effect |
|---|---|
| none | Open network, links open in your browser |
| `--net-filter` | No network except the proxy. Links are routed as in the table below |
| `--net-log` | Only with `--net-filter`. Allows every public domain on port 443 and logs it, to build the lists |
| `--ssh-agent` | Gives the sandbox a separate `ssh-agent` on the host |

`scripts/run-app.sh` accepts all three, in any order, before the program name:

```bash
scripts/run-app.sh --net-filter --ssh-agent vscode
```

`scripts/install-launchers.sh` accepts `--net-filter` and `--ssh-agent`. It writes them into every
command line it creates, including "Restart without host-run". Pass them on every run, because
each run writes the launchers again:

```bash
scripts/install-launchers.sh claude --net-filter --ssh-agent
```

A running sandbox remembers its mode. A launch with `--net-filter` that finds an unfiltered
sandbox of the same name stops with an error and does not join it: quit the app first. If the
proxy or the agent does not start, the app does not start. If the proxy dies, the app has no
network until you restart it.

### The lists and the log

Three files in `~/.sandbox/<app>/` on the host, which the sandbox cannot see or change:

| File | Content |
|---|---|
| `allowed-domains` | Domains the proxy lets through, one per line |
| `link-domains` | Domains whose links open in your own browser |
| `network.log` | One line per decision: time, allowed or refused, host, port, reason |

A line is an exact name (`claude.ai`) or `*.example.com`, which matches subdomains only. Matching
ignores case and a trailing dot. Empty lines and `#` comments are skipped. In `allowed-domains` a
line can carry a port: `server.example.com:22`. Without a port it means 443. A line can also be
an IP address, for servers without a name: `203.0.113.7:22`, `10.0.0.5:8080` or
`[2001:db8::1]:22`. Private addresses are allowed this way. Loopback and unspecified addresses are
always refused, listed or not. A name must resolve only to public addresses.

A missing or unreadable list is an empty list. The lists are read on every decision, so an edit
needs no restart. The log never holds paths or query strings, because sign-in links carry codes.
Keep `link-domains` short: sites that accept uploads, such as `github.com`, do not belong in it.

`scripts/install-wrapper.sh` copies the default lists from `net-defaults/<app>/` to
`~/.sandbox/<app>/`, only where the file is missing, so your edits stay. The lists for `claude`
are filled. The lists for `chatgpt` and `vscode` hold one comment line.

To build a list, start the app once with `--net-filter --net-log`. The proxy then lets every public
name on port 443 through and logs it. Use the app, read `~/.sandbox/<app>/network.log`, copy the
hosts you trust into `allowed-domains`, and start again with `--net-filter` only. Names that need
another port or are private IP addresses are refused even then: list them by hand.

### Links

The host decides where each link goes. The check stays as before: one line, `http` or `https`, no
spaces or control characters.

| Link | Opens in |
|---|---|
| `https` and the host matches `link-domains` | Your browser |
| Everything else | Chrome inside the sandbox |

There is no confirmation dialog. Chrome in the sandbox has its own profile in
`~/.config/sandbox-browser` of the fake home and uses the proxy. `localhost` skips the proxy, so
the agent's servers work in it. The proxy refuses unlisted sites: to read one, copy the link into
your own browser. Without Chrome the link is not opened, and the log says why.

### Sign-in callback

Before your browser opens a `link-domains` link, the host looks for a `redirect_uri` with scheme
`http`, host `localhost`, `127.0.0.1` or `[::1]`, and a port from 1024 to 65535. If there is one,
the host listens on that port on its own `localhost` and passes each connection to the same port
inside the sandbox, through `nsenter`. The forwarder lives for 5 minutes or until the sandbox
ends. There is one forwarder per sandbox, and a new one replaces the old one. If the port is busy
on the host, the link still opens, the log records the refusal, and you can paste the code by hand
where the program offers that. The `claude://` return link of the Claude app keeps using the
launch relay.

### SSH

With `--ssh-agent`, `sandbox-app` starts a new `ssh-agent` on the host for this sandbox. It is not
your own agent, and it holds no key until you add one. Its socket is bound into the sandbox, where
`SSH_AUTH_SOCK` points to it.

Add a key from a terminal on the host:

```bash
sandbox-ssh-add <app> <keyfile> [server...]
```

It runs `ssh-add -c` against that agent, and the passphrase prompt stays on your terminal. With
servers, for example `github.com`, the key works only for them (`ssh-add -h`, OpenSSH 8.9 or newer
on the host and in the sandbox). Each server must already be in `~/.ssh/known_hosts` on the host,
else `ssh-add` stops with `No host keys found for destination`. Connect to it once from the host
(`ssh -T git@github.com`) and check the fingerprint it shows against the one the server publishes.
For every use of the key, a dialog shows the sandbox name and the key. Yes allows one use. No, closing
the dialog, or 120 seconds without an answer refuses it. The agent ends with the sandbox, so you
add the key again the next time.

With `--net-filter` as well, the sandbox gets `ssh`, `scp` and `sftp` wrappers that go through the
proxy, so only listed servers answer. List the server in `allowed-domains` with its port, for
example `203.0.113.7:22`.

### Risks

- A listed site that accepts uploads can still receive data.
- A TLS connection must name the listed host as its server (SNI), or the proxy closes it. The
  HTTP request inside the encryption is not visible, so a shared CDN that does not check that
  it names the same site can still pass it to another site behind a listed name (domain
  fronting). Protocols other than TLS pass unchecked.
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
- A key added without servers works for every server. Name them: `sandbox-ssh-add <app>
  <keyfile> github.com` limits the key to `github.com` (`ssh-add -h`, if `ssh-add` and your
  servers support destination constraints).
- Programs that ignore the proxy settings have no network.
- The scripts are installed from a folder the sandbox can write. Read `git diff` before you
  run the install scripts.

## Ollama (experimental)

`sandbox-ollama` runs `ollama serve` in a sandbox of its own. Programs on the host use it at
`localhost:11434`, as they use any Ollama. The server sees a fake home,
`~/.sandbox/ollama/home`, with the models in `.ollama/models`. It sees none of your folders, no
display and no session bus, and it has no network of its own. The CPU always works; a GPU is used
if Ollama finds it. The server gets `/dev/dri`, and for NVIDIA and AMD (ROCm) also their device
nodes (`/dev/nvidia*`, `/dev/kfd`) when they exist.

Install it once:

1. Install Ollama under `/usr` (the official installer uses `/usr/local`).
2. Stop the service the installer creates, because it takes the same port:
   `sudo systemctl disable --now ollama`
3. Run `scripts/install-wrapper.sh` and `scripts/install-apparmor-profile.sh`. Without the
   AppArmor profile the server starts, but every connection to `localhost:11434` is reset.

Then start the server, and use it from another terminal:

```bash
sandbox-ollama
```

```bash
ollama pull all-minilm
```

The server runs in the foreground; Ctrl+C or `sandbox-stop ollama` stops it.

Model downloads go through the filtering proxy and reach only the hosts in
`~/.sandbox/ollama/allowed-domains`. Refused hosts are in `~/.sandbox/ollama/network.log`. If
Ollama moves its model files to another host, downloads fail and the log names it.
`sandbox-ollama --net-log` lets such hosts pass and logs them.

Risks:

- The server sees every prompt and answer. The registry is reachable and accepts uploads, so a
  hostile Ollama or model file could send them there.
- Every program and user on the computer can call `localhost:11434`, as with a normal Ollama.
- A GPU gives the sandbox a path to the kernel's graphics driver.

## X11 sessions

If you use an X11 session, add these lines to `bwrap_args` in `sandbox-app` (this folder) and
run `scripts/install-wrapper.sh` again. Remove `--ozone-platform=wayland` from
`scripts/run-app.sh` and `scripts/install-launchers.sh`:

```bash
  --ro-bind /tmp/.X11-unix /tmp/.X11-unix
  --ro-bind "${XAUTHORITY:-$HOME/.Xauthority}" /tmp/.Xauthority
  --setenv DISPLAY "$DISPLAY"
  --setenv XAUTHORITY /tmp/.Xauthority
```

X11 is weak isolation: any program on the same display can read the keystrokes of the
others. On Wayland this does not happen.

## Undo

```bash
scripts/undo.sh
```

`scripts/undo.sh --delete-data` deletes the sign-in data, settings, extensions and tool copies
of all the sandboxes. It is permanent, so the script asks you to type `delete` first. Do it only
if you want to start fresh. `scripts/undo.sh --apparmor` also removes the AppArmor profile.

The default run also removes `~/bin/sandbox-host-run`. The `host-run.log` files stay with the fake
homes. If `install-launchers.sh` changed `~/.config/autostart/claude-desktop.desktop`, the
default run points it back at `claude-desktop --startup`, so Claude still starts at login.
