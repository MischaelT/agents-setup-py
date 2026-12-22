#!/bin/bash
# Usage: undo.sh [--apparmor] [--delete-data]
# Removes the launchers and the wrapper. The fake homes stay.
#   (default)      removes the four .desktop files in ~/.local/share/applications and
#                  ~/bin/sandbox-app, ~/bin/sandbox-stop, ~/bin/sandbox-host-run,
#                  ~/bin/sandbox-tray-bridge, ~/bin/sandbox-net, ~/bin/sandbox-ssh-askpass,
#                  ~/bin/sandbox-ssh-add and ~/bin/sandbox-ollama. If install-launchers.sh changed
#                  ~/.config/autostart/claude-desktop.desktop, its Exec= line starts the bare
#                  program again.
#   --apparmor     also unloads and deletes /etc/apparmor.d/bwrap and /etc/apparmor.d/nsenter
#                  (uses sudo)
#   --delete-data  also deletes ~/.sandbox: the sign-in data, settings, extensions and tool
#                  copies of all sandboxes. This is permanent, so the script asks you to type
#                  "delete" first.
set -euo pipefail

remove_apparmor=false
delete_data=false
for option in "$@"; do
  case "$option" in
    --apparmor)    remove_apparmor=true ;;
    --delete-data) delete_data=true ;;
    *) echo "Usage: ${0##*/} [--apparmor] [--delete-data]" >&2; exit 2 ;;
  esac
done

user_apps_dir="$HOME/.local/share/applications"
rm -f "$user_apps_dir/com.anthropic.Claude.desktop" \
      "$user_apps_dir/chatgpt.desktop" \
      "$user_apps_dir/com.microsoft.VSCode.desktop" \
      "$user_apps_dir/com.microsoft.VSCode.UrlHandler.desktop"
update-desktop-database "$user_apps_dir"
# install-launchers.sh points Claude's "Launch at login" file at the wrapper; point it back at
# the bare program, or Claude would not start at login once the wrapper is gone
autostart_file="$HOME/.config/autostart/claude-desktop.desktop"
if grep -qs "^Exec=.*$HOME/bin/sandbox-app" "$autostart_file"; then
  sed -i "s|^Exec=.*|Exec=claude-desktop --startup|" "$autostart_file"
  echo "restored the Exec= line of $autostart_file"
fi
rm -f "$HOME/bin/sandbox-app" "$HOME/bin/sandbox-stop" "$HOME/bin/sandbox-host-run" \
      "$HOME/bin/sandbox-tray-bridge" "$HOME/bin/sandbox-net" "$HOME/bin/sandbox-ssh-askpass" \
      "$HOME/bin/sandbox-ssh-add" "$HOME/bin/sandbox-ollama"
echo "removed launchers and the sandbox-* files in $HOME/bin"

if $remove_apparmor; then
  for profile_name in bwrap nsenter; do
    if [ -e "/etc/apparmor.d/$profile_name" ]; then
      sudo apparmor_parser -R "/etc/apparmor.d/$profile_name"
      sudo rm "/etc/apparmor.d/$profile_name"
      echo "removed /etc/apparmor.d/$profile_name"
    fi
  done
fi

if $delete_data; then
  read -r -p "Type delete to permanently remove $HOME/.sandbox: " answer
  if [ "$answer" = delete ]; then
    rm -r "$HOME/.sandbox"
    echo "removed $HOME/.sandbox"
  else
    echo "kept $HOME/.sandbox"
  fi
fi
