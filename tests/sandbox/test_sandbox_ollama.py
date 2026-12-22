"""sandbox-ollama: an Ollama server with no shared network, its refusals and its clean-up."""

import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux sandbox")

SANDBOX_SETUP = Path(__file__).resolve().parents[2] / "setup-sandbox"
OLLAMA_PORT = 11434
FAKE_SANDBOX_PID = 4242

# Logs one argument per line and reports a sandbox process id, as the real bwrap does on its info
# descriptor. Then it stays alive until the stop file exists.
FAKE_BWRAP = """#!/bin/sh
echo "bwrap $$" >> "$PID_LOG"
printf '{"child-pid": 4242}' >&3
printf '%s\\n' "$@" > "$BWRAP_LOG"
while [ ! -e "$BWRAP_STOP_FILE" ]; do sleep 0.1; done
"""

# proxy: logs its arguments, binds the Unix socket named by its third argument and sleeps.
# forward-callback: logs its arguments, writes the pid file as the real one does and sleeps.
FAKE_SANDBOX_NET = """#!/bin/sh
case "$1" in
  forward-callback)
    echo "$*" >> "$FORWARD_LOG"
    echo "forwarder $$" >> "$PID_LOG"
    printf '%s' "$$" > "$2/.callback-forwarder.pid"
    exec sleep 60 ;;
  proxy)
    echo "proxy $$" >> "$PID_LOG"
    printf '%s\\n' "$@" > "$NET_LOG"
    exec python3 -c 'import socket, sys, time
socket.socket(socket.AF_UNIX).bind(sys.argv[1])
time.sleep(60)' "$3" ;;
esac
"""

FAKE_SANDBOX_NET_WITHOUT_FORWARDER = FAKE_SANDBOX_NET.replace(
    'echo "$*" >> "$FORWARD_LOG"', "exit 1",
)


def port_is_free() -> bool:
    for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        with socket.socket(family) as probe:
            probe.settimeout(1)
            if probe.connect_ex((address, OLLAMA_PORT)) == 0:
                return False
    return True


@pytest.fixture(autouse=True)
def require_free_port():
    if not port_is_free():
        pytest.skip(f"port {OLLAMA_PORT} is in use on this machine")


def write_script(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


class FakeHost:
    """A home, a runtime folder and fake bwrap, sandbox-net, ollama, socat and nsenter."""

    def __init__(self, tmp_path: Path, sandbox_net: str = FAKE_SANDBOX_NET):
        self.home = tmp_path / "home"
        self.runtime = tmp_path / "runtime"
        self.runtime.mkdir()
        self.app_dir = self.home / ".sandbox" / "ollama"
        self.bwrap_log = tmp_path / "bwrap.log"
        self.net_log = tmp_path / "net.log"
        self.forward_log = tmp_path / "forward.log"
        self.pid_log = tmp_path / "pids.log"
        self.stop_file = tmp_path / "stop"
        self.programs = tmp_path / "programs"
        write_script(self.programs / "bwrap", FAKE_BWRAP)
        for program_name in ("ollama", "socat", "nsenter"):
            write_script(self.programs / program_name, "#!/bin/sh\n")
        write_script(self.home / "bin" / "sandbox-net", sandbox_net)
        self.environment = {
            "HOME": str(self.home), "PATH": f"{self.programs}:/usr/bin:/bin",
            "XDG_RUNTIME_DIR": str(self.runtime), "WAYLAND_DISPLAY": "wayland-0",
            "BWRAP_LOG": str(self.bwrap_log), "NET_LOG": str(self.net_log),
            "FORWARD_LOG": str(self.forward_log), "PID_LOG": str(self.pid_log),
            "BWRAP_STOP_FILE": str(self.stop_file),
        }

    def run(self, *flags: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [SANDBOX_SETUP / "bin" / "sandbox-ollama", *flags],
            env=self.environment, capture_output=True, text=True, check=False, timeout=30,
        )

    @contextmanager
    def running(self, *flags: str) -> Iterator[subprocess.Popen]:
        """Start sandbox-ollama in its own process group and wait until it says it listens."""
        process = subprocess.Popen(
            [SANDBOX_SETUP / "bin" / "sandbox-ollama", *flags], env=self.environment,
            stdout=subprocess.PIPE, text=True, start_new_session=True,
        )
        try:
            assert "listening on localhost:11434" in process.stdout.readline()
            wait_until(self.bwrap_log.exists)
            yield process
        finally:
            self.stop_file.touch()
            process.wait(timeout=20)
            process.stdout.close()

    def started_process_ids(self) -> dict[str, int]:
        lines = self.pid_log.read_text(encoding="utf-8").splitlines()
        return {kind: int(process_id) for kind, process_id in (line.split() for line in lines)}


def wait_until(condition: Callable[[], bool], seconds: float = 10) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def assert_processes_stopped(process_ids_by_kind: dict[str, int], *kinds: str) -> None:
    for kind in kinds:
        wait_until(lambda: not Path(f"/proc/{process_ids_by_kind[kind]}").exists(), seconds=5)


def test_sandbox_cannot_create_user_namespaces(tmp_path):
    host = FakeHost(tmp_path)
    with host.running():
        bwrap_arguments = host.bwrap_log.read_text(encoding="utf-8").splitlines()
    # bwrap refuses --disable-userns without --unshare-user; --unshare-all only tries a user namespace
    assert {"--unshare-user", "--disable-userns"} <= set(bwrap_arguments)


def test_sandbox_has_no_network_display_or_projects(tmp_path):
    host = FakeHost(tmp_path)
    with host.running("--net-log"):
        bwrap_arguments = host.bwrap_log.read_text(encoding="utf-8").splitlines()
    assert "--share-net" not in bwrap_arguments
    for forbidden_name in ("github", "_proj", "wayland", "/bus"):
        assert not [argument for argument in bwrap_arguments if forbidden_name in argument]
    variables = {
        bwrap_arguments[index + 1]: bwrap_arguments[index + 2]
        for index, argument in enumerate(bwrap_arguments) if argument == "--setenv"
    }
    assert variables["HTTPS_PROXY"] == "http://127.0.0.1:3128"
    assert variables["OLLAMA_NO_CLOUD"] == "1"
    assert "HTTP_PROXY" not in variables
    assert host.net_log.read_text(encoding="utf-8").splitlines()[-1] == "--log-only"
    assert host.forward_log.read_text(encoding="utf-8").splitlines() == [
        f"forward-callback {host.app_dir} {FAKE_SANDBOX_PID} {OLLAMA_PORT} --seconds 31536000",
    ]
    assert_processes_stopped(host.started_process_ids(), "proxy", "forwarder")


def test_ctrl_c_stops_the_sandbox_proxy_and_forwarder(tmp_path):
    host = FakeHost(tmp_path)
    with host.running() as process:
        os.killpg(process.pid, signal.SIGINT)
        assert process.wait(timeout=10) == 130
        assert_processes_stopped(host.started_process_ids(), "bwrap", "proxy", "forwarder")


def test_refuses_when_port_is_busy(tmp_path):
    host = FakeHost(tmp_path)
    with socket.create_server(("127.0.0.1", OLLAMA_PORT)):
        result = host.run()
    assert result.returncode == 1
    assert "11434 is in use" in result.stderr
    assert not host.pid_log.exists()


@pytest.mark.skipif(shutil.which("ollama", path="/usr/bin:/bin") is not None, reason="real ollama")
def test_refuses_without_ollama(tmp_path):
    host = FakeHost(tmp_path)
    (host.programs / "ollama").unlink()
    result = host.run()
    assert result.returncode == 1
    assert "needs ollama" in result.stderr
    assert not host.pid_log.exists()


def test_refuses_a_second_start(tmp_path):
    host = FakeHost(tmp_path)
    with host.running() as first_process:
        result = host.run()
        assert result.returncode == 1
        assert "already runs" in result.stderr
        assert first_process.poll() is None
        assert Path(f"/proc/{host.started_process_ids()['proxy']}").exists()


def test_stops_when_the_forwarder_fails(tmp_path):
    host = FakeHost(tmp_path, sandbox_net=FAKE_SANDBOX_NET_WITHOUT_FORWARDER)
    result = host.run()
    assert result.returncode == 1
    assert "forwarder" in result.stderr
    assert_processes_stopped(host.started_process_ids(), "bwrap", "proxy")
