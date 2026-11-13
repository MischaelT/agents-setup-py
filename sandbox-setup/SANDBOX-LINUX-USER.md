# Run VS Code and AI agents as a separate Linux user (Remote-SSH to localhost)

## Goal

VS Code's window runs as your normal user. Everything that executes code runs as a
restricted user called `agent`: the extension host, integrated terminals, and AI
extensions such as Claude Code. `agent` can write only to the folders you allow, so a
destructive command like `rm -rf ~` fails with "Permission denied" at the OS level.

```
 you (admin)                     agent
 ┌──────────────┐   ssh :22     ┌────────────────────────────┐
 │ VS Code UI   │ ────────────► │ vscode-server              │
 └──────────────┘  localhost    │ extensions, terminals, AI  │
                                │ writes only to project dir │
                                └────────────────────────────┘
```

This is an alternative to [SANDBOX-BWRAP.md](SANDBOX-BWRAP.md), which is the preferred
setup. It covers VS Code only. The standalone Claude and ChatGPT desktop apps are not
covered. Use one of the two guides for VS Code, not both.

## Prerequisites

- Linux with `sudo`, and the `acl` and `openssh-server` packages.
- VS Code with the "Remote - SSH" extension (`ms-vscode-remote.remote-ssh`).

Replace these example values throughout:

| Value | Example |
|---|---|
| Your user | `admin` |
| Restricted user | `agent` |
| Allowed folders | `/home/admin/_proj`, `/home/admin/github` |

## 1. Create the restricted user

```bash
sudo apt install acl openssh-server
sudo useradd -m -s /bin/bash agent
```

## 2. Give `agent` access to your folders only

### 2.1 Allow the folders

List every folder `agent` may work in. Each one is granted together with all its
subfolders. This example allows `/home/admin/_proj` and `/home/admin/github`. A
shell variable keeps the commands short. It lasts only for the current terminal, so
set it again in a new terminal:

```bash
ALLOWED=(/home/admin/_proj /home/admin/github)
```

Give `agent` read/write on each allowed folder, now and for files created later. The
`u:admin` line lets you keep editing files that `agent` creates:

```bash
for d in "${ALLOWED[@]}"; do
  sudo setfacl -R    -m u:agent:rwX "$d"
  sudo setfacl -R -d -m u:agent:rwX "$d"
  sudo setfacl -R -d -m u:admin:rwX "$d"
done
```

- `-R` applies the ACL to everything that exists now.
- `-d` sets the default ACL, so new files and folders inherit it.
- `X` gives execute only on directories and on files that already have it.

### 2.2 Block your home from other readers

```bash
chmod 750 /home/admin
```

This sets your home to `rwxr-x---`: you can read and write, the group `admin` can
read and enter, and everyone else has no access. Without it, a world-readable home
(`755`) would let `agent` read everything in it, such as `~/.ssh` or `~/.aws`. Many
distributions already default to `750` or `700`. Check with `ls -ld /home/admin`.

- Members of group `admin` can still browse your home. Use `700` if other people are
  in that group.
- With option A below, use `750`, not `700`. `chmod` also changes the ACL mask, and
  `700` sets it to `---`, which cancels the `--x` entry for `agent` and locks it out.
  If you do use `700`, run the `setfacl -m u:agent:--x /home/admin` command again.
  Option B needs no entry on your home, so `700` is fine there.
- Anything that relied on reading your home as "other", such as a web server serving
  `~/public_html`, loses access.

The allowed folders live inside your home, so `agent` still needs a way to reach them.
Pick one option. Option A is the default: it keeps your paths, but a folder nested in
your home needs each of its parents opened separately (see 2.4). Choose option B if you
want your home closed completely.

#### Option A (default): keep the paths and deny the rest of your home

`agent` keeps the `/home/admin/...` paths. It may pass through your home, but every
other entry in it is denied.

Let `agent` pass through your home directory without listing or writing it:

```bash
sudo setfacl -m u:agent:--x /home/admin
```

Passing through is not enough. Most folders in your home are `755` and most files are
`644`, so `agent` can still read them by path (for example `/home/admin/.config/...`)
even though it cannot list `/home/admin`. Deny `agent` on every top-level entry except
the allowed folders. A denied folder also blocks everything inside it. Add one
`! -name` for each allowed folder that sits directly in your home:

```bash
find /home/admin -mindepth 1 -maxdepth 1 ! -name _proj ! -name github \
  -exec setfacl -m u:agent:--- {} +
```

Make new entries in your home inherit the deny:

```bash
setfacl -d -m u:agent:--- /home/admin
```

- New files created directly in your home are no longer readable by other users.
- An app that replaces a file by renaming it (for example `.claude.json`) can drop the
  entry. Run the `find` command again now and then.
- To let `agent` read one denied entry again, run `setfacl -x u:agent <entry>`.
- For an allowed folder that is nested in your home, see 2.4.

#### Option B: bind-mount the folders outside your home

`agent` gets no access to `/home/admin` at all. Each allowed folder appears a second
time under `/srv/agent`, and `agent` works from there. The kernel resolves
`/srv/agent/_proj` without passing through your home, so nothing in your home has to
be opened.

The cost is that the paths change. VS Code opens `/srv/agent/_proj/lyftr` instead of
`/home/admin/_proj/lyftr`, and absolute paths inside existing `.venv` folders break
because they point into `/home/admin`. Recreate those virtualenvs from the new path.

Mount each allowed folder at `/srv/agent/<folder name>` and keep the mounts across
reboots. Run this once, because it appends to `/etc/fstab`:

```bash
for d in "${ALLOWED[@]}"; do
  sudo mkdir -p "/srv/agent/$(basename "$d")"
  echo "$d /srv/agent/$(basename "$d") none bind 0 0" | sudo tee -a /etc/fstab
done
sudo systemctl daemon-reload
sudo mount -a
```

Make sure `agent` has no entry on your home. This prints nothing when it is clean:

```bash
getfacl -c /home/admin | grep agent
```

If it prints a line, remove the entries it shows:

```bash
sudo setfacl -x u:agent /home/admin
sudo setfacl -x d:u:agent /home/admin
```

### 2.3 Block secret files

The grants above also expose files such as `.env` and private keys. Remove all
access for `agent` on files that look like secrets. Skip virtualenv and dependency
folders, because blocking library files (for example `cacert.pem` in `site-packages`)
breaks Python.

Dry run first. This only lists the matches:

```bash
ACTION=(-print)
find "${ALLOWED[@]}" \
  -type d \( -name node_modules -o -name .git -o -name site-packages -o -name env -o -name venv -o -name .venv -o -name __pycache__ \) -prune -o \
  -type f \( -name '.env' -o -name '.env.*' -o -name '*.env' -o -name '.envrc' \
     -o -name '*.pem' -o -name '*.key' -o -name '*.p12' -o -name '*.pfx' -o -name '*.kdbx' \
     -o -name 'id_rsa*' -o -name 'id_ed25519*' -o -name 'id_ecdsa*' \
     -o -name '.npmrc' -o -name '.netrc' -o -name '.git-credentials' \
     -o -name 'credentials*' -o -name 'secrets*' \
     -o -name '*.tfvars' -o -name 'terraform.tfstate*' \) \
  ! -name '*.example' ! -name '*.sample' ! -name '*.template' ! -name '*.pub' \
  ! -name '*.py' ! -name '*.pyi' ! -name '*.pyc' \
  "${ACTION[@]}"
```

Review the list. It should contain only real secrets. If it lists library files, add
the folder name to the prune group (`-o -name <name>`). Then apply it by changing the
action and running the same `find` command again:

```bash
ACTION=(-exec setfacl -m u:agent:--- {} +)
```

Block secret directories the same way:

```bash
find "${ALLOWED[@]}" \
  -type d \( -name node_modules -o -name .git -o -name site-packages -o -name env -o -name venv -o -name .venv -o -name __pycache__ \) -prune -o \
  -type d \( -name .aws -o -name .ssh -o -name .gnupg -o -name .kube \) \
  -exec setfacl -m u:agent:--- {} +
```

Notes:

- Run this section again after every re-run of the grant commands in 2.1 (the grant
  restores access), and after you add new `.env` or key files.
- To let `agent` read one blocked file again, run `setfacl -x u:agent <file>`.
- `.git` is skipped because `agent` needs it. Tokens in `.git/config` remote URLs and
  secrets committed in history stay readable.
- The name patterns are a heuristic. A file such as `config.json` that holds a token
  is not caught.
- Folders named `env`, `venv` and `.venv` are skipped. Check for a real secret inside
  a folder named `env` with `find "${ALLOWED[@]}" -type d -name env`.

### 2.4 Add another folder later

1. Add the folder to the list, then run the grant loop from 2.1 for it only:
   ```bash
   NEW=/home/admin/work/another-project
   sudo setfacl -R    -m u:agent:rwX "$NEW"
   sudo setfacl -R -d -m u:agent:rwX "$NEW"
   sudo setfacl -R -d -m u:admin:rwX "$NEW"
   ```
2. Make the folder reachable for `agent`.
   - Option A (default): give `agent` traverse-only access to every parent directory
     above it that is not already allowed. This loop does that for all parents up to
     `/`:
     ```bash
     d=$(dirname "$NEW")
     while [ "$d" != / ]; do sudo setfacl -m u:agent:--x "$d"; d=$(dirname "$d"); done
     ```
     Check the result with `namei -l "$NEW"`. For each parent inside your home, also
     deny `agent` on the other entries of that parent, as in 2.2. Keep the allowed
     folder, or the next parent on the path:
     ```bash
     find /home/admin/work -mindepth 1 -maxdepth 1 ! -name another-project \
       -exec setfacl -m u:agent:--- {} +
     ```
   - Option B: add a bind mount for it. Run this once, because it appends to
     `/etc/fstab`:
     ```bash
     sudo mkdir -p "/srv/agent/$(basename "$NEW")"
     echo "$NEW /srv/agent/$(basename "$NEW") none bind 0 0" | sudo tee -a /etc/fstab
     sudo systemctl daemon-reload
     sudo mount -a
     ```
3. Run the secret-blocking commands from 2.3 for the new folder (set
   `ALLOWED=("$NEW")` first).
4. For git repositories, run once as `agent`:
   `git config --global --add safe.directory "$NEW"`.
5. Check it as `agent` (see section 6).

## 3. Set up SSH key login to `agent`

Create a key as your normal user. Skip this if you already have one you want to use:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/agentbox
```

Install the public key for `agent`. The `from=` prefix makes the key work only from
the same machine:

```bash
sudo install -d -m 700 -o agent -g agent /home/agent/.ssh
echo "from=\"127.0.0.1,::1\" $(cat ~/.ssh/agentbox.pub)" | sudo tee /home/agent/.ssh/authorized_keys
sudo chown agent:agent /home/agent/.ssh/authorized_keys
sudo chmod 600 /home/agent/.ssh/authorized_keys
```

Make sshd listen on localhost only, and disable password login for `agent`. Without
`ListenAddress`, sshd accepts connections on every network interface, and your own
account is reachable from the network with its password. The `from=` prefix covers only
the `agent` key. Create `/etc/ssh/sshd_config.d/agent.conf`. The `ListenAddress` lines go
before the `Match` block, because everything after `Match` applies to `agent` only:

```bash
sudo tee /etc/ssh/sshd_config.d/agent.conf <<'EOF'
ListenAddress 127.0.0.1
ListenAddress ::1

Match User agent
    PasswordAuthentication no
    AllowTcpForwarding yes
EOF
```

Skip the two `ListenAddress` lines if you log in to this machine over SSH from another
computer. Then block port 22 from the network with a firewall rule instead.

Check the config for syntax errors before reloading:

```bash
sudo sshd -t
```

If `sshd -t` prints nothing, the config is valid. If your distro's main
`/etc/ssh/sshd_config` has no `Include /etc/ssh/sshd_config.d/*.conf` line, append the
same block to `/etc/ssh/sshd_config` instead.

Reload sshd. The service is named `ssh` on Debian/Ubuntu and `sshd` on Fedora/Arch:

```bash
sudo systemctl reload ssh
```

On Ubuntu 24.04 and newer (and KDE neon), systemd may start sshd through `ssh.socket`, and
that socket ignores `ListenAddress`. Check the listening addresses:

```bash
ss -ltn | grep ':22 '     # expect: only 127.0.0.1:22 and [::1]:22
```

If you still see `0.0.0.0:22` or `[::]:22`, set the socket address as well:

```bash
sudo systemctl edit ssh.socket
```

Add these lines in the editor, save, then restart the socket:

```ini
[Socket]
ListenStream=
ListenStream=127.0.0.1:22
ListenStream=[::1]:22
```

```bash
sudo systemctl daemon-reload && sudo systemctl restart ssh.socket
```

Add a host entry to `~/.ssh/config`:

```bash
mkdir -p ~/.ssh && chmod 700 ~/.ssh
tee -a ~/.ssh/config <<'EOF'

Host agentbox
    HostName localhost
    User agent
    IdentityFile ~/.ssh/agentbox
EOF
chmod 600 ~/.ssh/config
```

Test it:

```bash
ssh agentbox whoami        # prints: agent
```

## 4. Connect from VS Code

With option B, use `/srv/agent/_proj/lyftr` wherever this section, section 5 and
section 6 show a `/home/admin/...` path that `agent` opens.

1. Open the command palette and run **Remote-SSH: Connect to Host…**.
2. Choose `agentbox`. VS Code installs its server under `/home/agent/.vscode-server`.
3. Run **File: Open Folder…** and open `/home/admin/_proj/lyftr`.
4. Open the Extensions view and install your AI extension (for example Claude Code)
   with **Install in SSH: agentbox**. Extensions installed locally do not run as
   `agent`.

   To list the IDs of all your local extensions as a JSON array, run this in a
   terminal on your own machine (not inside the remote window). It needs `jq`:
   ```bash
   code --list-extensions | jq -R . | jq -s .
   ```
   Remove themes, icon packs and keymaps from the result. Paste the rest into your
   local `settings.json` as the value of `"remote.SSH.defaultExtensions"` and VS Code
   installs them on the remote at the next connect.
5. Sign in to the extension again. `agent` has its own configuration and credentials.
6. Git needs two things, run once as `agent` (`ssh agentbox`):
   ```bash
   git config --global user.name "Your Name"
   git config --global user.email "you@example.com"
   git config --global --add safe.directory /home/admin/_proj/lyftr
   ```
   The `safe.directory` line avoids the "dubious ownership" error, because the
   folder is owned by `admin`.

## 5. Verify the isolation

Open a terminal inside the remote VS Code window and run:

```bash
whoami                      # expect: agent
touch /home/admin/test      # expect: Permission denied
ls /home/admin              # expect: Permission denied
touch /home/admin/_proj/lyftr/ok && rm /home/admin/_proj/lyftr/ok   # expect: works
```

Check that files inside your home are closed too, not only the folder listing:

```bash
cat /home/admin/.gitconfig   # expect: Permission denied
ls /home/admin/.config       # expect: Permission denied
```

With option B, `ls /home/admin/_proj` also prints Permission denied.

If any command behaves differently, stop and fix the ACLs before you trust the setup.

## 6. Check whether `agent` can read a file

Test as `agent`. Reading the file as yourself proves nothing. Use a real path:

```bash
f=/home/admin/github/billing-metering-core/.env
sudo -u agent test -r "$f" && echo "agent CAN read it" || echo "agent is BLOCKED"
ssh agentbox "head -c 50 '$f'"      # same test over SSH, shows the error
getfacl "$f"                        # a "user:agent:---" line means blocked
```

- Expected for a secret file: "agent is BLOCKED" and `Permission denied`.
- Expected for a normal project file: "agent CAN read it".
- `No such file or directory` means the path is wrong, or `agent` cannot traverse a
  parent folder. Run `namei -l "$f"` to see the permissions along the path.

List every library file under `site-packages` that `agent` cannot read. The output
should be empty:

```bash
find "${ALLOWED[@]}" -path '*/site-packages/*' -type f \
  ! -exec sudo -u agent test -r {} \; -print
```

This runs `sudo` once per file and is slow on large virtualenvs. Try one project
first. If it lists files, restore them with
`find "${ALLOWED[@]}" -path '*/site-packages/*' -type f -exec setfacl -x u:agent {} +`.

## What this does not protect

- Files inside the project folder. `agent` can still delete them. Use git,
  frequent commits, and backups or snapshots.
- Code that `agent` plants in the project folder and that runs later with your full rights:
  a git hook (`.git/hooks/*`), `core.hooksPath` or `core.fsmonitor` in `.git/config`,
  `.envrc`, `.vscode/tasks.json`, `.venv/bin/activate`, a `Makefile`, or instruction files
  that your own Claude Code reads, such as `~/github/agents-setup/config/claude/CLAUDE.md`.
  Check `git status`, `git diff` and `ls .git/hooks` before you run anything from that
  folder as yourself.
- Files that other users or the system make readable to everyone (`/etc`, `/usr`,
  other homes with permissive modes).
- Secrets you put in `agent`'s home, in the project folder, or in `agent`'s git and
  SSH configuration. The agent can read and use them.
- The network. `agent` can still reach the internet and your local network.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `sshd -t`: `Missing privilege separation directory: /run/sshd` | sshd has not been started since boot, so `/run/sshd` does not exist. Run `sudo mkdir -p /run/sshd` and test again, or start the service with `sudo systemctl enable --now ssh` |
| `Permission denied (publickey)` | Wrong mode on `/home/agent/.ssh` (700) or `authorized_keys` (600), wrong owner, or the `from=` prefix does not match the connection source |
| VS Code cannot open the folder | Option A: missing `--x` ACL on `/home/admin` or `/home/admin/_proj`. Option B: the bind mount is missing, check `findmnt /srv/agent/_proj` |
| `agent` can still read a file in your home (option A) | The top-level entry has no `user:agent:---` ACL, for example because an app replaced it. Run the `find` command from 2.2 again |
| `fatal: detected dubious ownership` | Missing `safe.directory` entry for `agent` |
| Files created by `agent` cannot be edited by you | Missing default ACL for `admin` (step 2) |
| Server install hangs | `agent` has no internet access, or `~/.vscode-server` is not writable |

## Undo

With option A, first remove the deny entries from your home:

```bash
find /home/admin -mindepth 1 -maxdepth 1 -exec setfacl -x u:agent {} +
sudo setfacl -k /home/admin
```

With option B, first unmount the folders and delete the `/srv/agent` lines from
`/etc/fstab`. `rmdir` fails on a folder that is still mounted, so it cannot delete your
projects:

```bash
for d in "${ALLOWED[@]}"; do sudo umount "/srv/agent/$(basename "$d")"; done
sudo rmdir /srv/agent/* /srv/agent
```

Then, for both options:

```bash
ALLOWED=(/home/admin/_proj /home/admin/github)
for d in "${ALLOWED[@]}"; do sudo setfacl -R -b "$d"; done
sudo setfacl -x u:agent /home/admin
sudo rm /etc/ssh/sshd_config.d/agent.conf && sudo systemctl reload ssh
sudo userdel -r agent
```

`userdel -r` deletes `/home/agent` permanently, including its credentials and
VS Code server.
