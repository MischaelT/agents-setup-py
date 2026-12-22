#!/usr/bin/env bash
# Check that Claude and Codex really leave outside the VPN.
#
# Usage: ./setup-vpn/test-novpn.sh      (no sudo, from a normal terminal)
#
# Connects wg0 if it is down, and disconnects it again at the end. While wg0 is
# up, your other traffic goes through the VPN. Asks api.anthropic.com for your
# IP address twice, with and without novpn, and compares the two.
set -euo pipefail

tunnel_iface="wg0"
bypass_group="novpn"
trace_url="https://api.anthropic.com/cdn-cgi/trace"
failure_count=0

pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; failure_count=$((failure_count + 1)); }

# Prints nothing when the request fails.
exit_ip() { "$@" curl -s -m 10 "$trace_url" | sed -n 's/^ip=//p' || true; }

if [[ $(id -gn) == "$bypass_group" ]]; then
  echo "This shell is already outside the VPN. Run the script from a normal terminal." >&2
  exit 2
fi

if systemctl is-active --quiet vpnbypass.service; then
  pass "vpnbypass.service is active"
else
  fail "vpnbypass.service is not active. Run: sudo ./setup-vpn/killswitch install-bypass"
fi

if ! ip link show "$tunnel_iface" >/dev/null 2>&1; then
  echo "Connecting $tunnel_iface..."
  nmcli connection up "$tunnel_iface" >/dev/null
  trap 'nmcli connection down "$tunnel_iface" >/dev/null && echo "Disconnected $tunnel_iface."' EXIT
fi

vpn_ip=$(exit_ip)
direct_ip=$(exit_ip novpn)
echo "      IP without novpn: ${vpn_ip:-no reply}"
echo "      IP with novpn:    ${direct_ip:-no reply}"

if [[ $(ip route get 1.1.1.1) != *"dev $tunnel_iface "* ]]; then
  fail "$tunnel_iface does not carry internet traffic, so the two IPs prove nothing"
elif [[ -z $vpn_ip || -z $direct_ip ]]; then
  fail "a request got no reply"
elif [[ $vpn_ip == "$direct_ip" ]]; then
  fail "novpn did not leave outside the VPN"
else
  pass "novpn leaves outside the VPN"
fi

for command_name in claude codex; do
  if [[ $(bash -ic "type -t $command_name" 2>/dev/null) == function ]]; then
    pass "$command_name in a terminal goes through novpn"
  else
    fail "$command_name in a terminal is not the novpn function (see ~/.bash_aliases)"
  fi
done

running_pids=$(pgrep -i -x 'claude|claude-desktop|codex|chatgpt' || true)
if [[ -z $running_pids ]]; then
  echo "      No Claude, Codex or ChatGPT is running."
fi
for pid in $running_pids; do
  # a process can end between pgrep and ps
  read -r group_name process_name < <(ps -o group=,comm= -p "$pid") || continue
  if [[ $group_name != "$bypass_group" ]]; then
    fail "$process_name (pid $pid) still uses the VPN. Quit it and start it again."
  fi
done

echo
if ((failure_count)); then
  echo "$failure_count check(s) failed."
  exit 1
fi
echo "All checks passed."
