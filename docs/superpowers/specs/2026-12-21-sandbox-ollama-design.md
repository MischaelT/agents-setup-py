# Sandboxed Ollama server (experimental)

## Goal

Users of this tool asked to run Ollama inside a sandbox. The server and its model files cannot
read the user's files and can reach only the model registry. Programs on the host use it at
`localhost:11434`, like a normal Ollama.

The feature is experimental and opt-in. Nothing changes for people who do not start it.

## Out of scope

- Connecting sandboxed apps to this server.
- Testing GPU types. The CPU always works, a GPU is used if Ollama finds it.
- Installing Ollama, desktop launchers, starting at login.
- A choice of port.

## Approach

A new small script, `sandbox-setup/sandbox-ollama`, with its own `bwrap` call.

The other option was more flags in `sandbox-app`. It was rejected: `sandbox-app` mounts
`~/github` and `~/_proj`, the display socket, a private bus, a keyring and the link pipes. A
server needs none of them, and turning each one off would touch code that every app depends on.

## The sandbox

- Fake home: `~/.sandbox/ollama/home`. Models are in `.ollama/models` inside it.
- Read-only: `/usr`, `/etc`, `/sys`. Ollama must be installed under `/usr` (the official
  installer uses `/usr/local`).
- `/dev/dri` when it exists. A new `/proc`, `/dev` and `/tmp`.
- No project folders, no display, no bus, no `host-run`, no link opening, no SSH agent.
- `--unshare-all --die-with-parent --clearenv`. No `--share-net`.
- Environment: `HOME`, `PATH`, `LANG`, `OLLAMA_HOST=127.0.0.1:11434`, `OLLAMA_NO_CLOUD=1`,
  `HTTPS_PROXY=http://127.0.0.1:3128`, `NO_PROXY=localhost,127.0.0.1,::1`. `HTTP_PROXY` is not
  set, because Ollama's documentation warns that it can break client connections.

## Network out: model downloads

The same filtering proxy as `sandbox-app --net-filter`: `sandbox-net proxy` on the host, and
`socat` in the sandbox from port 3128 to its socket.

`sandbox-setup/net-defaults/ollama/allowed-domains` holds:

```
registry.ollama.ai
dd20bb891979d25aebc8bec07b2b3bbc.r2.cloudflarestorage.com
```

The second name is where the registry redirected a model download on 2026-12-21. It is listed
exactly. A wildcard would allow every storage bucket on that service, including an attacker's.
If Ollama changes the name, downloads fail and `network.log` shows the new one.

`scripts/install-wrapper.sh` already copies it to `~/.sandbox/ollama/allowed-domains` if that
file does not exist. `--net-log` passes through to the proxy, as in `sandbox-app`.

## Network in: the API

`sandbox-net forward-callback` already passes a host `localhost` port into a sandbox. The script
runs it for port 11434 with a time limit of one year. `sandbox-net` needs no new command.

It enters the sandbox's network with `nsenter`, which needs the AppArmor profile from
`scripts/install-apparmor-profile.sh`.

## Use

```bash
sandbox-ollama [--net-log]     # runs in the foreground, Ctrl+C stops it
ollama pull <model>            # on the host, as usual
```

## Failures

The script stops with a message, and starts nothing, when:

- `ollama`, `socat`, `nsenter`, `python3` or `~/bin/sandbox-net` is missing;
- port 11434 is in use, for example by the service the Ollama installer creates;
- a sandboxed Ollama already runs;
- the proxy or the forwarder does not start.

## Files

| File | Change |
|---|---|
| `sandbox-setup/sandbox-ollama` | new |
| `sandbox-setup/net-defaults/ollama/allowed-domains` | new |
| `sandbox-setup/scripts/install-wrapper.sh` | installs the script and the defaults |
| `sandbox-setup/scripts/undo.sh` | removes the script |
| `sandbox-setup/SANDBOX-BWRAP.md` | a section marked experimental |
| `tests/test_sandbox_ollama.py` | new |

## Testing

Automated, with a fake `bwrap`, `ollama` and proxy: the `bwrap` arguments hold no project
folder, no `--share-net` and no display; each failure above exits without starting `bwrap`; the
proxy and forwarder are gone after the script ends.

By hand, in this order:

1. `nsenter` can enter a `bwrap` sandbox's network after the profile is installed. This is not
   yet proven. If it fails, the API needs another way in and this design changes.
2. A small model downloads through the proxy.
3. A long streamed answer arrives whole through the forwarder.
4. Whether the GPU is used.

## Risks

- The server sees every prompt and answer. The registry is reachable and accepts uploads, so a
  hostile Ollama or model file could send them there.
- Every program and user on the machine can call `localhost:11434`, as with a normal Ollama.
- A GPU device gives the sandbox a path to the kernel's graphics driver.
