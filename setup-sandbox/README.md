# Sandbox scripts

Run VS Code and the Claude and ChatGPT desktop apps in a bubblewrap sandbox on Linux. Each program sees only
`~/github`, `~/_proj`, a private fake home and the read-only system files.
Not part of `agents-setup`: run them by hand. The full guide is [docs/SANDBOX-BWRAP.md](docs/SANDBOX-BWRAP.md).

## Features

- **File isolation.** Your real home (`~/.ssh`, `~/.aws`, `~/.gnupg`, browser profiles, other projects) is not visible.
  Each program gets its own fake home in `~/.sandbox/<app>/home`, so programs share no settings, sign-in or tools.
  The kernel enforces this with mount and process namespaces.
- **Normal launchers.** The usual desktop icons and `vscode://` links start the sandboxed program.
- **Data migration.** Scripts copy your app data, command-line tools, `~/.claude` and `~/.codex` into the fake homes.
- **Host commands on approval (`host-run`).** A sandboxed agent can ask the host to run a command.
  Listed read-only commands run at once; all others need your sudo password. `--no-host-run` turns it off.
- **Network filter (`--net-filter`).** The sandbox has no network of its own. A proxy on the host lets only the
  domains in `allowed-domains` through. `--net-log` logs instead of blocking, to build the list.
- **Link routing.** With the filter, `https` links that match `link-domains` open in your browser, and every other
  link opens in a Chrome inside the sandbox. Sign-in `localhost` callbacks are forwarded into the sandbox.
- **SSH without exposing keys (`--ssh-agent`).** The sandbox gets its own `ssh-agent` on the host. The key never
  enters the sandbox, and a dialog asks you to approve each use.
- **Tray icon (`--tray`).** The app's tray icon shows on the desktop through a filtered bus.
- **Stop and verify.** `sandbox-stop` ends a sandbox and all its processes. `verify-inside.sh` and `verify-outside.sh`
  check the isolation.
- **Ollama (experimental).** `sandbox-ollama` runs `ollama serve` with no network, no display and none of your folders.
- **Undo.** `scripts/undo.sh` removes the launchers and the wrapper, and optionally the AppArmor profile and the data.

Limits, such as the two shared folders being writable, are in the guide's "Known limits" and "Risks" sections.

| Folder | What it holds |
|---|---|
| `bin/` | The commands. `scripts/install-wrapper.sh` copies them to `~/bin`. |
| `scripts/` | Setup steps you run from this folder: install, copy data, verify, undo. Each starts with a header comment that says what it changes. |
| `apparmor/` | AppArmor profiles for `bwrap` and `nsenter`. `scripts/install-apparmor-profile.sh` installs them. |
| `net-defaults/<app>/` | Default domain lists for `--net-filter`. `scripts/install-wrapper.sh` copies them to `~/.sandbox/<app>/` when they are missing. |
| `docs/` | The guide. |

## Commands in `bin/`

| Command | What it does |
|---|---|
| `sandbox-app [flags] <app-name> <command> [args...]` | Runs one program in its sandbox. Every launcher goes through it. |
| `sandbox-stop <app-name> [command...]` | Stops a sandbox and every process in it. Run it on the host. |
| `sandbox-host-run` | Host side of the `host-run` command: runs commands a sandboxed program asks for. Listed read-only commands run at once, all others after you approve. |
| `sandbox-net` | Filtering proxy of `--net-filter`: lets a sandbox reach only the domains in its `allowed-domains`. |
| `sandbox-ssh-add <app-name> <keyfile> [server...]` | Adds an SSH key to the agent of a sandbox started with `--ssh-agent`, limited to the servers if you name any. |
| `sandbox-ssh-askpass` | The approval dialog the SSH agent shows before each use of a key. |
| `sandbox-tray-bridge` | Runs inside the sandbox and passes the app's tray icon to the desktop. |
| `sandbox-ollama [--net-log]` | Runs `ollama serve` in its own sandbox. Experimental. |

## Order of the setup steps

1. `scripts/install-apparmor-profile.sh` (only on systems that restrict user namespaces, such as Ubuntu 24.04 and newer)
2. `scripts/install-wrapper.sh`
3. `scripts/run-app.sh <claude|chatgpt|vscode>` to try each program by hand
4. `scripts/install-launchers.sh <claude|chatgpt|vscode|all>`
5. `scripts/copy-data.sh`, `scripts/copy-claude-files.sh`, `scripts/copy-codex-files.sh` to move your data in
6. `scripts/set-vscode-keyring.sh` (before the first start of VS Code)
7. `scripts/verify-inside.sh` and `scripts/verify-outside.sh`

`scripts/undo.sh` removes it all again. Section numbers and details are in the guide.

## Sandbox any other program

`sandbox-app` runs any program, not only the three above. The scripts know only `claude`, `chatgpt` and `vscode`,
so for another program you do the steps by hand. The examples use the name `myapp` and the program
`/opt/MyApp/myapp`.

1. Do steps 1 and 2 of the setup above once.
2. Pick a sandbox name: letters, digits, `.`, `_` and `-`, starting with a letter or digit. The program gets its own
   fake home in `~/.sandbox/<name>/home`.
3. Start the program from a terminal, so that error messages stay visible:

   ```bash
   ~/bin/sandbox-app myapp /opt/MyApp/myapp --ozone-platform=wayland
   ```

   - The sandbox ends when the command ends. If the command is a script that starts the program and exits at once,
     call the real program instead (for VS Code: `/usr/share/code/code`, not `code`).
   - The program must live under `/usr` or `/opt`, or inside the fake home (`~/bin`, `~/.local/bin`). Snap and
     Flatpak programs do not run.
   - Electron and Chromium programs: `--ozone-platform=wayland` makes them use Wayland.
     `--password-store=gnome-libsecret` lets them keep their sign-in (guide, section 8). Add `--no-sandbox` if the
     program crashes at start. More fixes are in the table in section 4 of the guide.
4. Put flags before the name when you need them. Details are in the guide's "Network filter, sandbox browser and SSH":

   ```bash
   ~/bin/sandbox-app --net-filter --net-log myapp /opt/MyApp/myapp --proxy-server=http://127.0.0.1:3128
   ```

   - `--net-filter` lets through only the domains in `~/.sandbox/myapp/allowed-domains`. A missing list blocks all.
     Electron programs also need `--proxy-server=http://127.0.0.1:3128`, because they may ignore the proxy variables.
   - `--net-log` lets every public domain pass and logs it to `~/.sandbox/myapp/network.log`. Copy the hosts you
     trust into `allowed-domains`, then start again without `--net-log`.
   - `--tray` shows the tray icon. `--ssh-agent` and `--no-host-run` work as for the other programs.
5. Make the desktop icon start the sandbox. Copy the system launcher into your own folder:

   ```bash
   cp /usr/share/applications/myapp.desktop ~/.local/share/applications/
   ```

   In the copy, make every `Exec=` line start with the full path of `sandbox-app`, its flags and the name.
   `.desktop` files do not expand `~`. For example, `Exec=/opt/MyApp/myapp %U` becomes
   `Exec=/home/<user>/bin/sandbox-app myapp /opt/MyApp/myapp --ozone-platform=wayland %U`.
   Delete the line `DBusActivatable=true` if there is one, because it starts the program without the wrapper.
   Then refresh the menu: `update-desktop-database ~/.local/share/applications`.
6. Stop the sandbox with `~/bin/sandbox-stop myapp`. Unsaved work in the program is lost.
7. To undo, delete `~/.local/share/applications/myapp.desktop` and run `update-desktop-database` as above.
   `scripts/undo.sh` does not know this file. `~/.sandbox/myapp` holds the program's data and settings.

To move existing settings in, copy them into the fake home while the program is closed, for example
`cp -a ~/.config/MyApp ~/.sandbox/myapp/home/.config/`.

What the sandbox does not give a program:

- Your home, except `~/github` and `~/_proj`. Files elsewhere do not open. What the program saves elsewhere stays
  in its fake home.
- Sound, camera and other devices. Only the GPU (`/dev/dri`) is there.
- X11. On an X11 session, see the guide's "X11 sessions".
- Keyboard input in a terminal. The command runs with its input from `/dev/null`, so interactive terminal programs
  do not work.

## Tests

`tests/sandbox/` at the repo root.
