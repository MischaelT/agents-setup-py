"""The helpers that ask the user before a sandbox signs with an SSH key, and add keys to its agent."""

import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux sandbox")

SANDBOX_SETUP = Path(__file__).resolve().parents[2] / "setup-sandbox"


def write_script(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


@pytest.mark.parametrize("zenity_exit_code,expected_exit_code", [(0, 0), (1, 1), (5, 1)])
def test_askpass_exit_status_follows_the_dialog(tmp_path, zenity_exit_code, expected_exit_code):
    programs = tmp_path / "programs"
    zenity_log = tmp_path / "zenity.log"
    write_script(
        programs / "zenity",
        f'#!/bin/sh\nprintf \'%s\\n\' "$@" > "{zenity_log}"\nexit {zenity_exit_code}\n',
    )
    result = subprocess.run(
        [SANDBOX_SETUP / "bin" / "sandbox-ssh-askpass", "Allow use of key /k?"],
        env={"PATH": f"{programs}:/usr/bin:/bin", "SANDBOX_APP": "demo"},
        capture_output=True, check=False, timeout=30,
    )
    zenity_arguments = zenity_log.read_text(encoding="utf-8").splitlines()
    assert result.returncode == expected_exit_code
    assert "--question" in zenity_arguments and "--timeout=120" in zenity_arguments
    [text_argument] = [argument for argument in zenity_arguments if argument.startswith("--text=")]
    assert "demo" in text_argument and "Allow use of key /k?" in text_argument


def test_askpass_escapes_markup_in_the_prompt(tmp_path):
    programs = tmp_path / "programs"
    zenity_log = tmp_path / "zenity.log"
    write_script(programs / "zenity", f'#!/bin/sh\nprintf \'%s\\n\' "$@" > "{zenity_log}"\n')
    subprocess.run(
        [SANDBOX_SETUP / "bin" / "sandbox-ssh-askpass", "key <a&b>"],
        env={"PATH": f"{programs}:/usr/bin:/bin", "SANDBOX_APP": "demo"},
        capture_output=True, check=True, timeout=30,
    )
    assert "key &lt;a&amp;b&gt;" in zenity_log.read_text(encoding="utf-8")


def test_ssh_add_uses_the_agent_of_that_sandbox(tmp_path):
    runtime, programs = tmp_path / "runtime", tmp_path / "programs"
    runtime.mkdir()
    ssh_add_log = tmp_path / "ssh-add.log"
    write_script(
        programs / "ssh-add",
        f'#!/bin/sh\nprintf \'%s\\n\' "$SSH_AUTH_SOCK" "$@" > "{ssh_add_log}"\n',
    )
    environment = {"PATH": f"{programs}:/usr/bin:/bin", "XDG_RUNTIME_DIR": str(runtime)}
    command = [SANDBOX_SETUP / "bin" / "sandbox-ssh-add", "demo", "/keys/id_test"]

    missing = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=30)
    assert missing.returncode == 1
    assert 'sandbox-ssh-add: no running sandbox "demo" with --ssh-agent' in missing.stderr
    assert not ssh_add_log.exists()

    agent_socket = runtime / "sandbox-demo-ssh-agent"
    agent_socket.touch()
    subprocess.run(command, env=environment, check=True, timeout=30)
    assert ssh_add_log.read_text(encoding="utf-8").splitlines() == [
        str(agent_socket), "-c", "/keys/id_test",
    ]

    # with servers, the key is limited to them
    subprocess.run([*command, "github.com", "gitlab.com"], env=environment, check=True, timeout=30)
    assert ssh_add_log.read_text(encoding="utf-8").splitlines() == [
        str(agent_socket), "-c", "-h", "github.com", "-h", "gitlab.com", "/keys/id_test",
    ]


# Logs one argument per line.
FAKE_BWRAP = "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$BWRAP_LOG\"\n"

# Binds the Unix socket named by its third argument and sleeps (the proxy of a filtered launch).
FAKE_SOCKET_SERVER = """#!/bin/sh
exec python3 -c 'import socket, sys, time
socket.socket(socket.AF_UNIX).bind(sys.argv[1])
time.sleep(60)' "$3"
"""

# Logs its arguments and the three variables sandbox-app sets, binds the socket named after -a, sleeps.
FAKE_SSH_AGENT = """#!/bin/sh
echo "$$" > "$AGENT_PID_LOG"
printf '%s\\n' "$@" "SSH_ASKPASS=$SSH_ASKPASS" "SSH_ASKPASS_REQUIRE=$SSH_ASKPASS_REQUIRE" \\
  "SANDBOX_APP=$SANDBOX_APP" > "$AGENT_LOG"
exec python3 -c 'import socket, sys, time
socket.socket(socket.AF_UNIX).bind(sys.argv[1])
time.sleep(60)' "$3"
"""


class SandboxLaunch:
    """A fake host for sandbox-app: a home, a runtime folder, a fake bwrap and a fake ssh-agent."""

    def __init__(self, tmp_path: Path, ssh_agent: str = FAKE_SSH_AGENT):
        self.home = tmp_path / "home"
        self.runtime = tmp_path / "runtime"
        self.runtime.mkdir()
        self.bwrap_log = tmp_path / "bwrap.log"
        self.agent_log = tmp_path / "agent.log"
        self.agent_pid_log = tmp_path / "agent-pid.log"
        programs = tmp_path / "programs"
        write_script(programs / "bwrap", FAKE_BWRAP)
        write_script(programs / "ssh-agent", ssh_agent)
        write_script(self.home / "bin" / "sandbox-ssh-askpass", "#!/bin/sh\n")
        write_script(self.home / "bin" / "sandbox-net", FAKE_SOCKET_SERVER)
        self.environment = {
            "HOME": str(self.home), "USER": "tester", "PATH": f"{programs}:/usr/bin:/bin",
            "XDG_RUNTIME_DIR": str(self.runtime), "WAYLAND_DISPLAY": "wayland-0",
            "BWRAP_LOG": str(self.bwrap_log), "AGENT_LOG": str(self.agent_log),
            "AGENT_PID_LOG": str(self.agent_pid_log),
        }

    def run(self, *flags: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [SANDBOX_SETUP / "bin" / "sandbox-app", "--no-host-run", *flags, "demo", "true"],
            env=self.environment, capture_output=True, text=True, check=False, timeout=30,
        )


def test_ssh_agent_is_started_and_bound(tmp_path):
    launch = SandboxLaunch(tmp_path)
    result = launch.run("--ssh-agent")
    assert result.returncode == 0, result.stderr
    agent_socket = f"{launch.runtime}/sandbox-demo-ssh-agent"
    assert launch.agent_log.read_text(encoding="utf-8").splitlines() == [
        "-D", "-a", agent_socket, f"SSH_ASKPASS={launch.home}/bin/sandbox-ssh-askpass",
        "SSH_ASKPASS_REQUIRE=force", "SANDBOX_APP=demo",
    ]
    bwrap_arguments = launch.bwrap_log.read_text(encoding="utf-8").splitlines()
    sandbox_socket = f"{launch.runtime}/ssh-agent"
    assert ["--bind", agent_socket, sandbox_socket] in [
        bwrap_arguments[index:index + 3] for index in range(len(bwrap_arguments))
    ]
    assert ["--setenv", "SSH_AUTH_SOCK", sandbox_socket] in [
        bwrap_arguments[index:index + 3] for index in range(len(bwrap_arguments))
    ]
    assert not Path(agent_socket).exists()
    agent_pid = int(launch.agent_pid_log.read_text(encoding="utf-8"))
    deadline = time.monotonic() + 5
    while Path(f"/proc/{agent_pid}").exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not Path(f"/proc/{agent_pid}").exists()


def test_launch_fails_when_the_agent_does_not_start(tmp_path):
    launch = SandboxLaunch(tmp_path, ssh_agent="#!/bin/sh\nexit 1\n")
    result = launch.run("--ssh-agent")
    assert result.returncode == 1
    assert not launch.bwrap_log.exists()


def test_filtered_launch_writes_ssh_wrappers(tmp_path):
    launch = SandboxLaunch(tmp_path)
    bin_dir = launch.home / ".sandbox" / "demo" / "bin"
    assert launch.run("--net-filter").returncode == 0
    assert (
        "exec /usr/bin/ssh -o ProxyCommand='socat - PROXY:127.0.0.1:%h:%p,proxyport=3128' \"$@\"\n"
        in (bin_dir / "ssh").read_text(encoding="utf-8")
    )
    assert "-S /sandbox-bin/ssh" in (bin_dir / "scp").read_text(encoding="utf-8")
    assert "-S /sandbox-bin/ssh" in (bin_dir / "sftp").read_text(encoding="utf-8")
    assert launch.run().returncode == 0
    assert not [name for name in ("ssh", "scp", "sftp") if (bin_dir / name).exists()]
