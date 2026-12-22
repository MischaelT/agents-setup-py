#!/usr/bin/env bash
# Set up a WireGuard VPN in NetworkManager.
#
# Usage: setup-wireguard-vpn.sh [NAME]
#   NAME  connection/interface name (default: wg0, max 15 chars)
#
# Uses ~/.config/wireguard/NAME.conf. If that file does not exist, creates
# it from a template (mode 600) and opens it in $VISUAL / $EDITOR (default
# nano). Fill in the values, save and close the editor; the script then
# checks the file, imports it with nmcli and brings the connection up.
# GUI editors must block until closed, e.g. EDITOR="code --wait".
set -euo pipefail

name="${1:-wg0}"
conf_dir="$HOME/.config/wireguard"
conf_file="$conf_dir/$name.conf"
editor="${VISUAL:-${EDITOR:-nano}}"
required_fields=(PrivateKey Address DNS PublicKey AllowedIPs Endpoint)

if [[ ! "$name" =~ ^[A-Za-z0-9_=+.-]{1,15}$ ]]; then
  echo "Invalid name '$name': use 1-15 chars [A-Za-z0-9_=+.-]." >&2
  exit 1
fi

command -v nmcli >/dev/null || { echo "nmcli not found." >&2; exit 1; }

is_wg_key() { [[ "$1" =~ ^[A-Za-z0-9+/]{42}[AEIMQUYcgkosw480]=$ ]]; }

# Print the value of "Field = value" from the config, without spaces.
field_value() {
  sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "$conf_file" |
    head -n1 | tr -d '[:space:]'
}

# Print one line per problem in the config; print nothing if it is valid.
config_problems() {
  local field value
  for field in "${required_fields[@]}"; do
    value="$(field_value "$field")"
    if [[ -z "$value" ]]; then
      echo "$field is empty."
    elif [[ "$field" == *Key ]] && ! is_wg_key "$value"; then
      echo "$field is not a valid WireGuard key."
    fi
  done
}

write_template() {
  mkdir -p "$conf_dir"
  chmod 700 "$conf_dir"
  (
    umask 077
    cat >"$conf_file" <<'EOF'
[Interface]
PrivateKey =
Address =
DNS =

[Peer]
PublicKey =
AllowedIPs = 0.0.0.0/0, ::/0
Endpoint =
EOF
  )
}

if [[ -f "$conf_file" ]]; then
  echo "Using existing $conf_file"
else
  write_template
  echo "Created template $conf_file"
fi
chmod 600 "$conf_file"

problems="$(config_problems)"
while [[ -n "$problems" ]]; do
  echo "Fill in $conf_file, then save and close the editor."
  $editor "$conf_file"
  problems="$(config_problems)"
  [[ -z "$problems" ]] && break
  echo "Config problems:"
  sed 's/^/  /' <<<"$problems"
  read -rp "Edit again? [Y/n]: " reply
  [[ "$reply" =~ ^[Nn]$ ]] && { echo "Aborted."; exit 1; }
done

if nmcli -t -f NAME connection show | grep -Fxq "$name"; then
  read -rp "Connection '$name' exists. Replace it? [y/N]: " reply
  [[ "$reply" =~ ^[Yy]$ ]] || { echo "Aborted."; exit 1; }
  nmcli connection delete "$name"
fi

nmcli connection import type wireguard file "$conf_file"
# Fixed fwmark so the killswitch script can allow the tunnel's own packets.
nmcli connection modify "$name" connection.autoconnect yes wireguard.fwmark 0x52066
nmcli connection up "$name"

echo "Done. Control with: nmcli connection up|down $name"
