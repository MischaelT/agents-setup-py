# VPN scripts

WireGuard VPN through NetworkManager, with a kill switch. Tested on Ubuntu (KDE neon) with NetworkManager 1.46.
Not part of `sync.sh`: run them by hand.

| Script | What it does |
|---|---|
| `setup-wireguard-vpn.sh [NAME]` | Creates `~/.config/wireguard/NAME.conf` from a template (mode 600) and opens it in `$VISUAL` / `$EDITOR`. After you save and close, it checks the values, imports the file into NetworkManager with autoconnect on and fwmark `0x52066`, and connects. `NAME` defaults to `wg0`. |
| `killswitch on\|off\|status\|bypass-on\|install-bypass\|install\|uninstall` | nftables table `inet killswitch` that drops outgoing traffic not leaving through `wg0`. LAN, Docker bridges and DHCP stay allowed. `install` copies it to `/usr/local/sbin` and adds `killswitch.service`, which loads it at every boot. `install-bypass` sets up only the `novpn` bypass, without the block. Needs `sudo`. |
| `novpn COMMAND` | Runs an app outside the tunnel. Claude and ChatGPT, and `claude` and `codex` in a terminal, always start through it. `killswitch install-bypass` and `install` copy it to `/usr/local/bin`. |
| `test-novpn.sh` | Checks that `novpn`, `claude` and `codex` leave outside the tunnel and that running Claude, Codex and ChatGPT use it. Connects `wg0` for the test if it is down, then disconnects it. Run without `sudo`, from a normal terminal. |

## Setup

```bash
./scripts/vpn/setup-wireguard-vpn.sh
sudo ./scripts/vpn/killswitch install
```

Put the server's IP address, not a hostname, in `Endpoint`: while the kill switch is on and the tunnel is down, DNS is blocked, so a hostname cannot be resolved to reconnect.

With the kill switch on there is no internet unless `wg0` is connected.

## Turning the kill switch off

| Command | Effect | After a reboot |
|---|---|---|
| `sudo killswitch off` | Removes the block now. | Kill switch is on again. |
| `sudo systemctl disable --now killswitch.service` | Removes the block now and stops loading it at boot. The script stays installed. | Kill switch stays off. Turn it back on with `sudo systemctl enable --now killswitch.service`. |
| `sudo killswitch uninstall` | Removes the block, the bypass, both boot services and the installed copies. | Kill switch stays off. |

`sudo killswitch status` shows whether the block is loaded. `sudo killswitch on` loads it again.

While the kill switch is off and `wg0` is down, traffic leaves through your normal connection with your real IP address.

In all three cases the VPN itself still connects at boot, because the connection has autoconnect on. Check it with `nmcli -g connection.autoconnect connection show wg0`, which prints `yes`.

## Running an app without the VPN

`sudo ./setup-vpn/killswitch install-bypass` creates the group `novpn`, adds you to it, installs the `novpn` launcher and adds `vpnbypass.service`, which loads the bypass rules at every boot. It does not turn the kill switch on; `install` does both. Then:

```bash
novpn chatgpt
```

This starts one app outside the tunnel.

Claude and ChatGPT always run this way: [`install-launchers.sh`](../setup-sandbox/scripts/install-launchers.sh) puts `novpn` in front of every command of their desktop icons. Run `killswitch install-bypass` before it.

For `claude` and `codex` typed in a terminal, add these functions to `~/.bash_aliases` and open a new terminal:

```bash
claude() { /usr/local/bin/novpn claude "$@"; }
codex() { /usr/local/bin/novpn codex "$@"; }
```

They cover commands you type in bash. A script or program that starts `claude` or `codex` itself does not use them.

- The app and everything it starts use your normal connection and your real IP address, with the kill switch on or off, and with `wg0` up or down, as long as the bypass rules are loaded.
- An app that is already running keeps its routing. Quit it fully (tray icon too), then start it again.
- DNS lookups still go through the VPN while it is up.
- Files the app creates belong to the group `novpn`.
- `sudo killswitch off` and disabling `killswitch.service` keep the bypass, also after a reboot. `sudo killswitch uninstall` removes it, but leaves the group `novpn` in place.

The kill switch lets the tunnel's own packets through by their fwmark. If you change `wireguard.fwmark` on the connection, change `tunnel_fwmark` in `killswitch` to match. `nmcli` reads the fwmark as hexadecimal, so write it with `0x`.

The config file holds the private key. It stays in `~/.config/wireguard/`, outside this repo.
