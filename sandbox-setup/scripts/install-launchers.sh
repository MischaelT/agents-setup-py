#!/bin/bash
# Usage: install-launchers.sh <claude|chatgpt|vscode|all> [--host-run]
# Makes the normal desktop icons start the sandbox. A launcher in ~/.local/share/applications
# with the same file name overrides the system one.
# --host-run adds that flag to every launcher it writes, which gives the program the host-run
# command (see SANDBOX-BWRAP.md). Files are written again on every run, so pass it every time.
#   claude   com.anthropic.Claude.desktop (also drops DBusActivatable, which would bypass the wrapper)
#   chatgpt  chatgpt.desktop
#   claude and chatgpt start with --tray, so that they get a filtered bus for their tray icon.
#   They also get a "Quit sandbox" entry in the icon's right-click menu. It runs
#   ~/bin/sandbox-stop, for when the tray icon does not show.
#   vscode   com.microsoft.VSCode.desktop and com.microsoft.VSCode.UrlHandler.desktop
#            (the second one handles vscode:// links, used by sign-ins such as GitHub)
# Each file is copied from /usr/share/applications again on every run, then edited.
# Changes: writes the files above into ~/.local/share/applications and refreshes the desktop
# database. Fails if any Exec= line of an installed file does not call ~/bin/sandbox-app.
set -euo pipefail

usage() {
  echo "Usage: ${0##*/} <claude|chatgpt|vscode|all> [--host-run]" >&2
  exit 2
}

{ [ $# -ge 1 ] && [ $# -le 2 ]; } || usage
host_run_flag=""
if [ "${2:-}" = --host-run ]; then
  host_run_flag=" --host-run"
elif [ $# -eq 2 ]; then
  usage
fi

system_apps_dir=/usr/share/applications
user_apps_dir="$HOME/.local/share/applications"
wrapper="$HOME/bin/sandbox-app"
stop_wrapper="$HOME/bin/sandbox-stop"
installed_launchers=()

# copy a system launcher into the user folder and remember it for the final Exec= check
copy_launcher() {
  cp "$system_apps_dir/$1" "$user_apps_dir/"
  installed_launchers+=("$user_apps_dir/$1")
}

# add_quit_action <launcher path> <sandbox name>
# Adds "Quit sandbox" to the right-click menu of the icon. It keeps the actions the launcher has.
add_quit_action() {
  local launcher_path=$1 sandbox_name=$2
  if grep -q '^Actions=' "$launcher_path"; then
    sed -i '/^Actions=/s/;*$/;Quit;/' "$launcher_path"
  else
    sed -i 's|^Type=Application$|&\nActions=Quit;|' "$launcher_path"
  fi
  printf '\n[Desktop Action Quit]\nName=Quit sandbox\nExec=%s %s\n' "$stop_wrapper" "$sandbox_name" >> "$launcher_path"
}

install_claude() {
  local launcher=com.anthropic.Claude.desktop
  copy_launcher "$launcher"
  sed -i "s|^Exec=claude-desktop|Exec=$wrapper --tray$host_run_flag claude claude-desktop --ozone-platform=wayland|" "$user_apps_dir/$launcher"
  sed -i '/^DBusActivatable=/d' "$user_apps_dir/$launcher"
  add_quit_action "$user_apps_dir/$launcher" claude
}

install_chatgpt() {
  local launcher=chatgpt.desktop
  copy_launcher "$launcher"
  sed -i "s|^Exec=chatgpt|Exec=$wrapper --tray$host_run_flag chatgpt chatgpt --ozone-platform=wayland|" "$user_apps_dir/$launcher"
  add_quit_action "$user_apps_dir/$launcher" chatgpt
}

install_vscode() {
  local launcher
  for launcher in com.microsoft.VSCode.desktop com.microsoft.VSCode.UrlHandler.desktop; do
    copy_launcher "$launcher"
    sed -i "s|^Exec=/usr/share/code/code|Exec=$wrapper$host_run_flag vscode /usr/share/code/code --ozone-platform=wayland|" "$user_apps_dir/$launcher"
  done
}

mkdir -p "$user_apps_dir"

case "$1" in
  claude)  install_claude ;;
  chatgpt) install_chatgpt ;;
  vscode)  install_vscode ;;
  all)     install_claude; install_chatgpt; install_vscode ;;
  *)       usage ;;
esac

update-desktop-database "$user_apps_dir"

unsandboxed_exec_count=0
for launcher_path in "${installed_launchers[@]}"; do
  while IFS= read -r exec_line; do
    echo "${launcher_path##*/}: $exec_line"
    case "$exec_line" in
      "Exec=$wrapper "*|"Exec=$stop_wrapper "*) ;;
      *) unsandboxed_exec_count=$((unsandboxed_exec_count + 1)) ;;
    esac
  done < <(grep '^Exec=' "$launcher_path")
done

if [ "$unsandboxed_exec_count" -gt 0 ]; then
  echo "error: $unsandboxed_exec_count Exec= line(s) above do not call $wrapper or $stop_wrapper" >&2
  exit 1
fi
