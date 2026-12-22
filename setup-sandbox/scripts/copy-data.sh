#!/bin/bash
# Usage: copy-data.sh <claude|chatgpt|vscode> [--no-tools|--tools-only]
# Step 1 of the copy: app data and command-line tools, from your real home into the fake home
# of one sandbox (~/.sandbox/<name>/home). Close the sandboxed program first: its databases
# are in use. Anything missing on your host is skipped with a note.
#   app data  claude: the session lists in ~/.config/Claude (without them the Code tab does not
#                     show the transcripts from copy-claude-files.sh)
#             vscode: ~/.vscode (extensions, not argv.json) and ~/.config/Code/User (settings,
#                     globalStorage, workspaceStorage)
#             chatgpt: ~/.config/Codex, the data folder of the ChatGPT app, without its
#                      Chromium caches
#   tools     uv, uvx, but, ruff (~/.local/bin), ~/.local/share/uv, ~/.bun/bin and ~/.gitconfig.
#             ~/.local/bin and ~/.bun are not visible inside the sandbox. Plugins whose MCP
#             server starts with ~/.bun/bin/bun fail without them.
# Options: --no-tools skips the tools, --tools-only skips the app data (use it to refresh the
# tools after you update them on the host).
# The symlinks in the tool folders are absolute paths under $HOME and still resolve, because the
# fake home has the same path. The tool copy is about 600 MB. ~/.gitconfig has no secrets, but
# its credential helper `gh auth git-credential` finds no login in the sandbox.
# Changes: only files under ~/.sandbox/<name>/home. Nothing in your real home changes.
# Rerun-safe: for vscode and the tools, a rerun replaces files that differ with the host
# version and keeps files that exist only in the sandbox. The claude session lists, the
# chatgpt app data and ~/.gitconfig keep the sandbox version once it exists.
set -euo pipefail

usage() {
  echo "Usage: ${0##*/} <claude|chatgpt|vscode> [--no-tools|--tools-only]" >&2
  exit 2
}

[ $# -ge 1 ] || usage
app_name=$1
shift

wants_app_data=true
wants_tools=true
for option in "$@"; do
  case "$option" in
    --no-tools)   wants_tools=false ;;
    --tools-only) wants_app_data=false ;;
    *)            usage ;;
  esac
done
$wants_app_data || $wants_tools || usage

case "$app_name" in
  claude|chatgpt|vscode) ;;
  *)                     usage ;;
esac

# shellcheck source=lib.sh source-path=SCRIPTDIR
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

fake_home_dir="$HOME/.sandbox/$app_name/home"

copy_claude_app_data() {
  local host_config_dir="$HOME/.config/Claude"
  local fake_config_dir="$fake_home_dir/.config/Claude"
  local session_dir_name
  make_dir_in_fake_home "$fake_config_dir"
  for session_dir_name in claude-code-sessions local-agent-mode-sessions scratch-workspaces; do
    copy_if_present "$host_config_dir/$session_dir_name/" "$fake_config_dir/$session_dir_name/" --ignore-existing
  done
  copy_if_present "$host_config_dir/git-worktrees.json" "$fake_config_dir/git-worktrees.json" --ignore-existing
}

copy_chatgpt_app_data() {
  make_dir_in_fake_home "$fake_home_dir/.config"
  # the caches are rebuilt by the app
  copy_if_present "$HOME/.config/Codex/" "$fake_home_dir/.config/Codex/" --ignore-existing \
    --exclude=/Cache/ --exclude='/Code Cache/' --exclude=/GPUCache/ --exclude=/DawnGraphiteCache/ \
    --exclude=/DawnWebGPUCache/ --exclude=/GraphiteDawnCache/ --exclude=/ShaderCache/
}

copy_vscode_app_data() {
  make_dir_in_fake_home "$fake_home_dir/.vscode" "$fake_home_dir/.config/Code/User"
  # argv.json is excluded so the keyring setting of set-vscode-keyring.sh survives
  copy_if_present "$HOME/.vscode/" "$fake_home_dir/.vscode/" --exclude=/argv.json
  copy_if_present "$HOME/.config/Code/User/" "$fake_home_dir/.config/Code/User/"
}

copy_tools() {
  local tool_name
  make_dir_in_fake_home "$fake_home_dir/.local/bin" "$fake_home_dir/.local/share" "$fake_home_dir/.bun"
  for tool_name in uv uvx but ruff; do
    copy_if_present "$HOME/.local/bin/$tool_name" "$fake_home_dir/.local/bin/"
  done
  copy_if_present "$HOME/.local/share/uv" "$fake_home_dir/.local/share/"
  copy_if_present "$HOME/.bun/bin" "$fake_home_dir/.bun/"
  copy_if_present "$HOME/.gitconfig" "$fake_home_dir/.gitconfig" --ignore-existing
}

if $wants_app_data; then
  "copy_${app_name}_app_data"
fi
if $wants_tools; then
  copy_tools
fi

echo "copied $app_name data into $fake_home_dir"
