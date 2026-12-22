# agents-setup (Python, cross-platform)

Make this machine's AI-agent skills, plugins and global instructions match one file, `manifest.yaml`.
Works on Linux, macOS and Windows.

## Repo map

| Path | What it holds |
|---|---|
| `agents_setup/` | The `agents-setup` command (Python package). |
| `manifest.yaml` | What `agents-setup` installs: skills, plugins, tools, instructions. |
| `config/` | Global agent instructions (`claude/CLAUDE.md`, `codex/AGENTS.md`) that `agents-setup` links into place. |
| `skills/`, `vendor/` | Local and vendored skills and plugin marketplaces the manifest points to. |
| `state/` | Per-user state for skills; git-ignored. |
| `setup-sandbox/` | Separate tool: bubblewrap sandbox for VS Code and the Claude and ChatGPT apps (Linux). See [its README](setup-sandbox/README.md). |
| `setup-vpn/` | Separate tool: WireGuard VPN with a kill switch (Linux). See [its README](setup-vpn/README.md). |
| `tests/` | `agents-setup/` and `sandbox/` test suites; shared fixtures in `conftest.py` and fake CLIs in `fakes/`. |
| `docs/` | Design specs and plans. See [docs/README.md](docs/README.md). |

## Install

Requires **Python 3.13+** and **git**. Install it **in editable mode from a clone** (the default `--root` is the checkout, so
`manifest.yaml`, `skills/` and `vendor/` are read from the folder you cloned).

### Recommended: virtualenv (Linux, macOS, Windows)
A venv inside the clone keeps the tool and its dependencies out of the system Python and needs no extra tools.
It also works where the system Python is "externally managed" (PEP 668, for example Homebrew), where a plain
`pip install -e .` fails with `externally-managed-environment`.

macOS: install the prerequisites first with `brew install python git uv` (uv is needed by the `ruff` tool in
`manifest.yaml`; skip what you already have).

Linux / macOS:
```bash
git clone <this-repo-url> && cd agents-setup-py
python3 -m venv .venv                 # check first: python3 --version  (3.13+)
.venv/bin/pip install -e .
.venv/bin/agents-setup --dry-run      # or: source .venv/bin/activate, then just: agents-setup --dry-run
```

Windows (PowerShell):
```powershell
git clone <this-repo-url>; cd agents-setup-py
python -m venv .venv                  # check first: python --version  (3.13+)
.\.venv\Scripts\pip install -e .
.\.venv\Scripts\agents-setup --dry-run  # or: .\.venv\Scripts\Activate.ps1, then just: agents-setup --dry-run
```

`agents-setup` is on `PATH` only while the venv is active. In a new terminal, activate the venv again or call it by its path.

Do not use `--break-system-packages` or `sudo pip`.

### Alternative: pipx (puts `agents-setup` on `PATH` for good)
```bash
brew install pipx                     # macOS; Linux / Windows: python -m pip install pipx
pipx ensurepath                       # adds ~/.local/bin to PATH; then open a new terminal
pipx install --editable .             # from the clone
agents-setup --dry-run
```

### Without installing
```bash
python3 -m venv .venv && .venv/bin/pip install pyyaml
.venv/bin/python -m agents_setup --dry-run
```

### Troubleshooting
| Symptom | Fix |
|---|---|
| `zsh: command not found: agents-setup` | With a venv, call `.venv/bin/agents-setup` or activate it. With pipx, run `pipx ensurepath`, then open a new terminal. Check with `which agents-setup`. |
| `error: externally-managed-environment` | Use a venv or `pipx` (above), not system `pip`. |
| `requires a different Python` / needs `>=3.13` | Install a newer Python (`brew install python` on macOS). Venv: `rm -rf .venv && python3.13 -m venv .venv`, then reinstall. pipx: `pipx install --force --python python3.13 --editable .` (use the version you have, 3.13 or newer). |
| `no such file or directory: env/bin/agents-setup` | The venv exists but the package was never installed into it (creating a venv does not install anything). Run `env/bin/pip install -e .` from the repo folder (use your venv's folder name), then retry. |
| `failed: tool ruff` (or any `tool:` entry) | The tool's `run:` command failed; the one in `manifest.yaml` uses `uv`. `brew install uv`, then re-run `agents-setup` (failed tools are retried; successful ones are not). Remove the entry from `tools:` if you don't want it. |
| `git: command not found` | `xcode-select --install` or `brew install git`. |
| `claude` / `codex` not found during sync | Install those CLIs and make sure they are on `PATH`; plugin steps need them. |

## Run
```bash
agents-setup --dry-run              # show what would change (changes nothing)
agents-setup                        # apply the manifest (same as: agents-setup sync)
```

| Command | What it does |
|---|---|
| `agents-setup [sync] [--dry-run] [--force]` | install what is new, leave the rest, remove what you deleted from the manifest (only things this tool made) |
| `agents-setup doctor` | read-only health check: links, plugins, saved marketplaces |
| `agents-setup project <folder> [--only NAME...] [--force] [--dry-run]` | copy the `global: false` skills and install such plugins into one project; `--list` shows everything |
| `agents-setup add <claude\|codex\|both> <repo> <path> [name]` | pin a skill at the repo's latest commit, add it to the manifest, sync |
| `agents-setup update [--check] [--force] [NAME...]` | move pins to the latest upstream commit (a skill group moves as one unit) |

`--root DIR` points at another folder holding `manifest.yaml`, `skills/`, `vendor/` and `config/` (default: this checkout).
`AGENTS_MANIFEST=/path/manifest.yaml` overrides the manifest file.

## Manifest
See the comments in `manifest.yaml`. Top-level keys: `skills` (grouped by repo, one pinned commit
per group), `config` (`mode: link` or `import`), `claude_plugins`, `codex_plugins`, `tools`. Comments survive `add` and `update`.
Own skills dropped into `skills/{shared,claude,codex}/<name>/SKILL.md` are linked without a manifest entry.

## What is recorded where
`managed.txt` in the state folder lists everything this tool created; only those things are ever changed or removed.
State folder: `$XDG_STATE_HOME/agents-setup`, else `~/.local/state/agents-setup` (Linux), `~/Library/Application Support/agents-setup` (macOS),
`%LOCALAPPDATA%\agents-setup` (Windows). Skills end up in `~/.claude/skills` and `~/.agents/skills` (Codex).

## Windows
Symlinks need Developer Mode (or an elevated shell). Without them `sync` falls back to copies and says so. A copy is made only if the
target does not exist, and an existing copy that sync made earlier is replaced only when the source is **newer** (newer modification
time, or same time but different content). A copy that you edited later than the source is left alone. Real files or folders sync did
not create are never overwritten. Set `AGENTS_FORCE_COPY=1` to use copies on any system.
`tool:` entries run with `bash -c` when bash is on PATH, otherwise with `cmd /c`.
The `claude` and `codex` commands are found with `shutil.which`, so `.cmd` shims work.

## Tests
```bash
python -m pip install -e ".[test]"
python -m pytest -q
```
Offline: upstream repos are local git repos, `claude` and `codex` are fakes (`tests/fakes`), HOME is a scratch folder.
CI runs the suite on Ubuntu, macOS and Windows (`.github/workflows/test.yml`).
