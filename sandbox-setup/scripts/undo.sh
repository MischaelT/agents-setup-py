#!/bin/bash
# Usage: undo.sh [--apparmor] [--delete-data]
# Removes the launchers and the wrapper. The fake homes stay.
#   (default)      removes the four .desktop files in ~/.local/share/applications and
#                  ~/bin/sandbox-app, ~/bin/sandbox-stop and ~/bin/sandbox-host-run
#   --apparmor     also unloads and deletes /etc/apparmor.d/bwrap (uses sudo)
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
rm -f "$HOME/bin/sandbox-app" "$HOME/bin/sandbox-stop" "$HOME/bin/sandbox-host-run"
echo "removed launchers, $HOME/bin/sandbox-app, $HOME/bin/sandbox-stop and $HOME/bin/sandbox-host-run"

if $remove_apparmor; then
  sudo apparmor_parser -R /etc/apparmor.d/bwrap
  sudo rm /etc/apparmor.d/bwrap
  echo "removed /etc/apparmor.d/bwrap"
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
