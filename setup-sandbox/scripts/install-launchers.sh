#!/bin/bash
# Usage: install-launchers.sh <claude|chatgpt|vscode|all> [--net-filter] [--ssh-agent]
# Makes the normal desktop icons start the sandbox. A launcher in ~/.local/share/applications
# with the same file name overrides the system one.
#   claude   com.anthropic.Claude.desktop (also drops DBusActivatable, which would bypass the wrapper)
#   chatgpt  chatgpt.desktop
#   claude and chatgpt always run outside the VPN: every Exec= line of theirs starts with
#   /usr/local/bin/novpn (install it first: sudo setup-vpn/killswitch install-bypass).
#   claude and chatgpt start with --tray, so that they get a filtered bus for their tray icon.
#   They also get a "Quit sandbox" entry in the icon's right-click menu. It runs
#   ~/bin/sandbox-stop, for when the tray icon does not show, and then opens the normal
#   app outside the sandbox (claude-desktop or chatgpt). Next to it, "Restart without host-run"
#   stops the sandbox and starts it again without the host-run command.
#   claude: Claude's own "Launch at login" setting writes ~/.config/autostart/claude-desktop.desktop
#   with the bare program, so at login Claude would start outside the sandbox. If that file is
#   there, its Exec= line is changed to start the sandbox.
#   vscode   com.microsoft.VSCode.desktop and com.microsoft.VSCode.UrlHandler.desktop
#            (the second one handles vscode:// links, used by sign-ins such as GitHub)
#   --net-filter and --ssh-agent are put right after ~/bin/sandbox-app in every command line that
#   starts the sandbox, including "Restart without host-run" (see SANDBOX-BWRAP.md).
#   With --net-filter, those command lines also pass --proxy-server=http://127.0.0.1:3128 to the
#   program, because an Electron program may ignore the proxy variables.
# Each file is copied from /usr/share/applications again on every run, then edited.
# Changes: writes the files above into ~/.local/share/applications and refreshes the desktop
# database. Fails if any Exec= line of an installed file does not call ~/bin/sandbox-app.
set -euo pipefail

usage() {
  echo "Usage: ${0##*/} <claude|chatgpt|vscode|all> [--net-filter] [--ssh-agent]" >&2
  exit 2
}

[ $# -ge 1 ] || usage
app_choice=$1
shift
sandbox_flags=""
proxy_server_argument=""
for option in "$@"; do
  case "$option" in
    --net-filter) sandbox_flags="$sandbox_flags $option"; proxy_server_argument=" --proxy-server=http://127.0.0.1:3128" ;;
    --ssh-agent) sandbox_flags="$sandbox_flags $option" ;;
    *) usage ;;
  esac
done

system_apps_dir=/usr/share/applications
user_apps_dir="$HOME/.local/share/applications"
wrapper="$HOME/bin/sandbox-app"
# the wrapper with its flags: what stands in front of the other arguments of a sandbox command line
wrapper_command="$wrapper$sandbox_flags"
stop_wrapper="$HOME/bin/sandbox-stop"
novpn=/usr/local/bin/novpn
installed_launchers=()

# copy a system launcher into the user folder and remember it for the final Exec= check
copy_launcher() {
  cp "$system_apps_dir/$1" "$user_apps_dir/"
  installed_launchers+=("$user_apps_dir/$1")
}

# add_sandbox_actions <launcher path> <sandbox name> <program>
# Adds two entries to the right-click menu of the icon, and keeps the actions the launcher has.
# "Quit sandbox" stops the sandbox, then starts the program unsandboxed. "Restart without
# host-run" stops the sandbox, then starts it again without the host-run command.
add_sandbox_actions() {
  local launcher_path=$1 sandbox_name=$2 program=$3
  if grep -q '^Actions=' "$launcher_path"; then
    sed -i '/^Actions=/s/;*$/;Quit;RestartWithoutHostRun;/' "$launcher_path"
  else
    sed -i 's|^Type=Application$|&\nActions=Quit;RestartWithoutHostRun;|' "$launcher_path"
  fi
  printf '\n[Desktop Action Quit]\nName=Quit sandbox\nExec=%s %s %s\n' "$stop_wrapper" "$sandbox_name" "$program" >> "$launcher_path"
  printf '\n[Desktop Action RestartWithoutHostRun]\nName=Restart without host-run\nExec=%s %s %s --tray --no-host-run %s %s %s\n' \
    "$stop_wrapper" "$sandbox_name" "$wrapper_command" "$sandbox_name" "$program" \
    "--ozone-platform=wayland --password-store=gnome-libsecret$proxy_server_argument" >> "$launcher_path"
}

# run_outside_vpn <launcher path>: every Exec= line of the launcher goes through novpn
run_outside_vpn() {
  sed -i "s|^Exec=|Exec=$novpn |" "$1"
}

require_novpn() {
  [ -x "$novpn" ] && return
  echo "error: $novpn is missing. Run first: sudo setup-vpn/killswitch install-bypass" >&2
  exit 1
}

install_claude() {
  require_novpn
  local launcher=com.anthropic.Claude.desktop
  copy_launcher "$launcher"
  # the main Exec= line takes claude:// links and goes to the unsandboxed app when that one runs;
  # the right-click actions always stay in the sandbox
  sed -i "s|^Exec=claude-desktop %U|Exec=$wrapper_command --tray --host-links claude claude-desktop --ozone-platform=wayland --password-store=gnome-libsecret$proxy_server_argument %U|" "$user_apps_dir/$launcher"
  sed -i "s|^Exec=claude-desktop|Exec=$wrapper_command --tray claude claude-desktop --ozone-platform=wayland --password-store=gnome-libsecret$proxy_server_argument|" "$user_apps_dir/$launcher"
  sed -i '/^DBusActivatable=/d' "$user_apps_dir/$launcher"
  add_sandbox_actions "$user_apps_dir/$launcher" claude claude-desktop
  run_outside_vpn "$user_apps_dir/$launcher"

  # Claude writes this file itself only when "Launch at login" is switched on, outside the sandbox
  local autostart_file="$HOME/.config/autostart/claude-desktop.desktop"
  if [ -f "$autostart_file" ]; then
    sed -i "s|^Exec=.*|Exec=$novpn $wrapper_command --tray claude claude-desktop --startup --ozone-platform=wayland --password-store=gnome-libsecret$proxy_server_argument|" "$autostart_file"
    installed_launchers+=("$autostart_file")
  fi
}

install_chatgpt() {
  require_novpn
  local launcher=chatgpt.desktop
  copy_launcher "$launcher"
  sed -i "s|^Exec=chatgpt|Exec=$wrapper_command --tray chatgpt chatgpt --ozone-platform=wayland --password-store=gnome-libsecret$proxy_server_argument|" "$user_apps_dir/$launcher"
  add_sandbox_actions "$user_apps_dir/$launcher" chatgpt chatgpt
  run_outside_vpn "$user_apps_dir/$launcher"
}

install_vscode() {
  local launcher
  for launcher in com.microsoft.VSCode.desktop com.microsoft.VSCode.UrlHandler.desktop; do
    copy_launcher "$launcher"
    sed -i "s|^Exec=/usr/share/code/code|Exec=$wrapper_command vscode /usr/share/code/code --ozone-platform=wayland$proxy_server_argument|" "$user_apps_dir/$launcher"
  done
}

mkdir -p "$user_apps_dir"

case "$app_choice" in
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
    case "${exec_line/#"Exec=$novpn "/Exec=}" in
      "Exec=$wrapper "*|"Exec=$stop_wrapper "*) ;;
      *) unsandboxed_exec_count=$((unsandboxed_exec_count + 1)) ;;
    esac
  done < <(grep '^Exec=' "$launcher_path")
done

if [ "$unsandboxed_exec_count" -gt 0 ]; then
  echo "error: $unsandboxed_exec_count Exec= line(s) above do not call $wrapper or $stop_wrapper" >&2
  exit 1
fi
