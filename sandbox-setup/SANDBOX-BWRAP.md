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

This is the preferred setup. [SANDBOX-LINUX-USER.md](SANDBOX-LINUX-USER.md) is an
alternative for VS Code only: a separate `agent` Linux user with Remote-SSH. It does not
cover the desktop apps. Use one of the two for VS Code, not both.

## 1. How it fits together

| Program | Sandbox name | Command run inside | Fake home |
|---|---|---|---|
| Claude desktop app | `claude` | `claude-desktop` | `~/.sandbox/claude/home` |
| ChatGPT desktop app | `chatgpt` | `chatgpt` | `~/.sandbox/chatgpt/home` |
| VS Code | `vscode` | `/usr/share/code/code` | `~/.sandbox/vscode/home` |

The sandbox name only picks the folder `~/.sandbox/<name>`, with the fake home in `home/`. Programs with different names do not share
settings, sign-in or tools.

Every step below is a script in [scripts/](scripts/). This guide only calls them. Each script
starts with a header comment that says what it does and what it changes. Paths in this guide
are relative to this folder.

| Script | Section | What it does |
|---|---|---|
| `install-apparmor-profile.sh` | 2 | Lets `/usr/bin/bwrap` create user namespaces (uses sudo). |
| `install-wrapper.sh` | 3 | Installs the wrapper `sandbox-app`, the kill command `sandbox-stop` and `sandbox-host-run` (the host side of the optional `--host-run`) into `~/bin`. |
| `run-app.sh [--host-run] <claude\|chatgpt\|vscode> [folder]` | 4 | Starts one program in its sandbox from a terminal. |
| `install-launchers.sh <claude\|chatgpt\|vscode\|all> [--host-run]` | 5, 6 | Makes the normal icons and `vscode://` links start the sandbox. |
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
- On systems with `kernel.apparmor_restrict_unprivileged_userns=1` (KDE neon, Ubuntu 24.04
  and newer), an AppArmor profile for `bwrap`. Without it a desktop launch fails with
  `bwrap: setting up uid map: Permission denied`.

Install the profile once:

```bash
scripts/install-apparmor-profile.sh
```

It copies [apparmor-bwrap](apparmor-bwrap) to `/etc/apparmor.d/bwrap` and loads it. The profile
lets only `/usr/bin/bwrap` create user namespaces. After this, any program that runs `bwrap`
can create user namespaces on this machine.

## 3. The wrapper script

The wrapper is the file [sandbox-app](sandbox-app) in this folder. Install it:

```bash
scripts/install-wrapper.sh
```

It copies the file to `~/bin/sandbox-app` and makes it executable. It also installs
`sandbox-stop` (see "Stop a program" below) and `sandbox-host-run` (see "Run one command on the
host" below). Make sure `~/bin` is on your `PATH`, or call the scripts by their full path. To change the wrapper, edit `sandbox-app` in this folder and run the
install script again.

What it does:

- `--unshare-all --share-net`: new mount, PID, IPC, UTS and user namespaces. The network is
  shared, because the programs need the internet.
- `--die-with-parent --new-session`: the sandbox ends when the launcher ends, and terminal
  injection through `TIOCSTI` is blocked.
- `--clearenv`: your environment is dropped. API keys exported in your shell do not reach
  the program.
- `/usr`, `/etc`, `/opt`: system files, read-only. `/run/systemd/resolve` is bound
  read-only because `/etc/resolv.conf` points into it. Without it DNS fails.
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
- Session bus: none, except for the tray (next point). The program cannot reach the desktop
  portal or any other service on your session bus, so it cannot ask the desktop to start other
  programs.
- Tray: the Claude and ChatGPT launchers start the wrapper with `--tray`. The wrapper then starts
  `xdg-dbus-proxy` on the host and mounts its socket in the sandbox as the session bus. The filter
  lets the program talk only to `org.kde.StatusNotifierWatcher` (the tray host of Plasma) and own
  only `org.freedesktop.StatusNotifierItem-<pid>-1` to `-5`. Every other call and name is refused.
  Chromium puts its own process id in the tray name, and two apps cannot own one name, so the
  wrapper starts each app at a different process id inside its sandbox (the number comes from the
  sandbox name). Without `--tray` there is no bus at all, as for VS Code.
- Links: the sandbox gets its own `xdg-open`. It writes the link into a pipe. A loop in the
  wrapper, outside the sandbox, reads the pipe and starts your browser only for a one-line
  `http(s)` link without spaces. Every other link is dropped. The check cannot be skipped
  from inside, because the pipe is the only way out.
- Relay: a second launch of the same name does not start a second sandbox. It writes its
  command to a pipe, and a listener inside the running sandbox runs it there. This is what
  makes single-instance hand-off work, for example the `claude://` sign-in link or a second
  VS Code window.
- Host commands (optional, `--host-run`): the sandbox gets one more pipe, to a loop in the
  wrapper outside the sandbox, and a `host-run` command that writes into it. Without the flag
  there is no such pipe and no such command. See "Run one command on the host" below.

Not shared on purpose: the real session bus (apps started with `--tray` get the filtered one
described above), `$SSH_AUTH_SOCK`, the X11 socket, the Docker socket, and your keyring.

### Stop a program

Closing the window of the Claude or ChatGPT app only hides it, and the app keeps running. Quit it
from its tray icon. If the tray icon does not show, or for VS Code, run this in a normal terminal
on the host, not inside a sandbox:

```bash
~/bin/sandbox-stop claude
```

Use `chatgpt` or `vscode` in place of `claude` for the other programs. The command kills the
sandbox and everything in it with `SIGKILL`, so unsaved work in the program is lost. It does
nothing if the sandbox is not running. The Claude and ChatGPT launchers also get a "Quit
sandbox" entry in their right-click menu, which runs the same command (section 5).

### Run one command on the host

Sometimes a program in the sandbox needs one thing the sandbox cannot do, such as `git push` or
a tool that exists only on the host. `--host-run` gives it a way out that needs you at the
keyboard. It is off by default. Start the sandbox with the flag:

```bash
scripts/run-app.sh --host-run vscode ~/github/agents-setup-py
scripts/install-launchers.sh claude --host-run
```

`install-launchers.sh` writes the launchers again on every run, so pass the flag every time. A
sandbox that is already running keeps the setting it started with: close it and start it again.
The host needs `zenity` (`sudo apt install zenity`) and a `sudo` that asks for a password.

Inside the sandbox, the program (or you, in its terminal) runs:

```bash
host-run 'git push'
```

`host-run` takes one command line and runs it in the current folder, which must be under
`~/github` or `~/_proj`. In order:

1. `host-run` writes the request into a pipe. A loop in the wrapper, outside the sandbox, hands it
   to `~/bin/sandbox-host-run`.
2. `sandbox-host-run` checks the request: one line of 1 to 500 printable ASCII characters, and a
   working folder that exists on the host under `~/github` or `~/_proj`. Anything else is refused.
   The checks run on the host, so the program cannot skip them.
3. A dialog on your desktop shows the command and the folder and asks for your sudo password. A
   wrong password, a closed dialog, or no answer within two minutes refuses the request.
4. The command runs as you (not as root) with a limit of five minutes. `host-run` prints the first
   64 KiB of its output and exits with its status. Status 77 means the host refused.

sudo only proves that you are at the machine, because the command itself does not run through
sudo. With `NOPASSWD` in sudoers the password would confirm nothing, so every request is refused.

Every decision is appended to `~/.sandbox/<name>/host-run.log`, outside the fake home. Requests
are handled one at a time, and a refusal delays the next request by three seconds.

To try it, run this inside a sandbox that started with `--host-run`:

```bash
host-run 'id -un; echo "$HOME"'
```

A dialog opens. A wrong password prints `host-run: refused, wrong sudo password` and exits with
77. The right one prints your user name and your real home folder, which shows that the command
ran outside the sandbox.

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
| `ERR_NAME_NOT_RESOLVED` in the program | `/run/systemd/resolve` is not bound. Check the wrapper script. |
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

The script prints every `Exec=` line and fails if one does not start with
`/home/<you>/bin/sandbox-app` or `/home/<you>/bin/sandbox-stop`. Both launchers pass `--tray`
to the wrapper (section 3). The `claude://` sign-in link uses the same launcher. It reaches the running sandbox through the relay. Each launcher also gets
a "Quit sandbox" entry in its right-click menu (see "Stop a program" in section 3).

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
The copy scripts read from your real home and change nothing there.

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

All three programs warn that no system keyring is available. The sandbox hides your
keyring on purpose, so each program keeps its encryption key in its fake home. Sign-in
still works.

For VS Code you can answer the prompt "Use weaker encryption", or set it before the first
start:

```bash
scripts/set-vscode-keyring.sh
```

The script never overwrites an existing `argv.json`. If the file has no `password-store`
entry, it stops and tells you to add the line by hand.

The sandbox has no keyring access on purpose: the filter of the tray bus does not allow
`org.freedesktop.secrets`. Giving it access would remove the warnings, but it would give the program your whole keyring. Do not do that.

## 9. Verify

Open a terminal inside the sandboxed program (VS Code terminal, or the Code tab of the
Claude app) and run:

```bash
~/github/agents-setup-py/sandbox-setup/scripts/verify-inside.sh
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
`org.freedesktop.StatusNotifierItem-89-1` for ChatGPT. The number in the middle is the process id
the wrapper gave the app (`cksum` of the sandbox name modulo 200, plus 4). If the tray icon shows
but a name is missing or has another number, the app did not use the name the filter allows.

The script also checks the tools in the VS Code sandbox: it runs a command inside it through
the relay. The relay does not return output to your terminal, so the command writes it to a
file in the fake home, which the script reads on the host.

## 10. Known limits

- **Files in `~/github` and `~/_proj` are not protected.** The programs can delete or change
  them, including `~/github/agents-setup`, which holds your global agent config. Use git
  and backups.
- **Code in these folders runs later outside the sandbox.** A program in the sandbox can
  plant a file that runs with your full rights the next time you use the folder from a normal
  terminal or editor: a git hook (`.git/hooks/*`), `core.hooksPath` or `core.fsmonitor` in
  `.git/config`, `.envrc`, `.vscode/tasks.json`, `.venv/bin/activate`, a `Makefile` or a
  script you run. Your host Claude Code also reads instruction files from these folders, for
  example `~/github/agents-setup/config/claude/CLAUDE.md`, so a changed file there changes
  what your unsandboxed agent does. Before you run git, a build or an agent outside the
  sandbox in a folder the sandbox could write to, check the changes: `git status`, `git diff`,
  and `ls .git/hooks`. Push from a terminal only after you read the diff.
- **The network is open.** The programs can reach the internet and your local network. This
  setup protects files, not data in transit.
- **Links.** Only one-line `http(s)` links without spaces open, in your normal browser.
  Other schemes are dropped on purpose. The browser opens any such link, including
  `http://localhost:...` pages, so a program can make it load a page from a local service.
- **The tray bus is a hole in the isolation.** Apps started with `--tray` reach your session bus
  through `xdg-dbus-proxy`, limited to the tray host and their own tray names. They can hand the
  tray host any bus name to register, and it then calls tray methods on that name. Plasma draws
  the icon and menu the app sends. A bug in `xdg-dbus-proxy` or in the tray host could widen this
  access. To go without it, start the app without `--tray` and quit it with `sandbox-stop`
  (section 3).
- **No desktop portal.** Apart from the tray, there is no session bus, so file dialogs of the
  portal and desktop notifications are not available. The apps fall back to their own dialogs or
  lose the feature.
- **Tools in your real home** (`~/.nvm`, `pipx` tools, compilers) are not visible. Copy them
  into the fake home as in section 7, or install them system-wide.
- **Docker** does not work. The Docker socket is not bound, which is the safe choice,
  because access to it is access to root.
- **SSH and git push.** There is no SSH agent or key in the sandbox. Push from outside.
- **Read-only system.** `uv python install` and similar commands that write outside the
  fake home fail. Use the fake home or a normal terminal.
- **Copies go stale.** Tools and data you copied do not update by themselves.
- **`--host-run` is a hole you open on purpose.** An approved command runs as you outside the
  sandbox, with your real home and the environment of your desktop session, which can include
  an SSH agent. You approve the command line, not the files it runs: `host-run 'make'` runs
  whatever the `Makefile` says, and a program in the sandbox can change that file first. Approve
  only commands you recognise, and read the files they run.
- **The password dialog can be imitated.** A program in the sandbox can open its own window on
  the same Wayland display and ask for your sudo password. Type it only in the dialog titled "Run
  on the host?" that follows a request you started. A password prompt that appears when you
  started none is this attack: do not type, and look at `~/.sandbox/<name>/host-run.log`. Start
  sandboxes without `--host-run` unless you need it.
- **A kernel bug or a bubblewrap bug** can break out of the sandbox. For hostile code, use a
  virtual machine.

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
homes.
