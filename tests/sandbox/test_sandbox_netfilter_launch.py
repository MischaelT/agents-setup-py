"""sandbox-app with --net-filter: no shared network, a proxy socket instead, and its refusals."""

import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux sandbox")

SANDBOX_SETUP = Path(__file__).resolve().parents[2] / "setup-sandbox"

# Logs one argument per line and reports a sandbox process id, as the real bwrap does on its info
# descriptor. With BWRAP_STOP_FILE set, it then stays alive until that file exists.
FAKE_SANDBOX_PID = 4242
FAKE_BWRAP = """#!/bin/sh
printf '{"child-pid": 4242}' >&3
printf '%s\\n' "$@" > "$BWRAP_LOG"
while [ -n "${BWRAP_STOP_FILE:-}" ] && [ ! -e "$BWRAP_STOP_FILE" ]; do sleep 0.1; done
"""

# proxy: logs its arguments, binds the Unix socket named by its third argument and sleeps.
# route-link: answers "host 54545" for a claude.ai link, "host -" for a plain-host link, an
# unknown answer for a garbage link and "sandbox -" for any other.
# forward-callback: sleeps, like the real forwarder.
# Every route-link and forward-callback call is appended to LINK_LOG as one line, and the process
# id of the proxy and of each forwarder to PID_LOG, so that a test can check they are stopped.
FAKE_SANDBOX_NET = """#!/bin/sh
case "$1" in
  route-link)
    echo "$*" >> "$LINK_LOG"
    case "$3" in
      *claude.ai*) echo "host 54545" ;;
      *plain-host*) echo "host -" ;;
      *garbage*) echo "somewhere else" ;;
      *) echo "sandbox -" ;;
    esac ;;
  forward-callback)
    echo "$*" >> "$LINK_LOG"
    echo "forwarder $$" >> "$PID_LOG"
    exec sleep 60 ;;
  proxy)
    echo "proxy $$" >> "$PID_LOG"
    printf '%s\\n' "$@" > "$NET_LOG"
    exec python3 -c 'import socket, sys, time
socket.socket(socket.AF_UNIX).bind(sys.argv[1])
time.sleep(60)' "$3" ;;
esac
"""

FAKE_SANDBOX_NET_THAT_FAILS = "#!/bin/sh\nexit 1\n"


def write_script(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


class Launch:
    """A fake host for sandbox-app: a home, a runtime folder, a fake bwrap and a fake sandbox-net."""

    def __init__(self, tmp_path: Path, sandbox_net: str = FAKE_SANDBOX_NET):
        self.home = tmp_path / "home"
        self.runtime = tmp_path / "runtime"
        self.runtime.mkdir()
        self.app_dir = self.home / ".sandbox" / "demo"
        self.bwrap_log = tmp_path / "bwrap.log"
        self.net_log = tmp_path / "net.log"
        self.link_log = tmp_path / "link.log"
        self.pid_log = tmp_path / "pids.log"
        self.xdg_open_log = tmp_path / "xdg-open.log"
        self.stop_file = tmp_path / "stop"
        programs = tmp_path / "programs"
        write_script(programs / "bwrap", FAKE_BWRAP)
        write_script(programs / "xdg-open", '#!/bin/sh\nprintf \'%s\\n\' "$1" >> "$XDG_OPEN_LOG"\n')
        write_script(self.home / "bin" / "sandbox-net", sandbox_net)
        self.environment = {
            "HOME": str(self.home), "USER": "tester", "PATH": f"{programs}:/usr/bin:/bin",
            "XDG_RUNTIME_DIR": str(self.runtime), "WAYLAND_DISPLAY": "wayland-0",
            "BWRAP_LOG": str(self.bwrap_log), "NET_LOG": str(self.net_log),
            "LINK_LOG": str(self.link_log), "PID_LOG": str(self.pid_log), "XDG_OPEN_LOG": str(self.xdg_open_log),
        }

    def run(self, *flags: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [SANDBOX_SETUP / "bin" / "sandbox-app", "--no-host-run", *flags, "demo", "true"],
            env=self.environment, capture_output=True, text=True, check=False, timeout=30,
        )

    def bwrap_arguments(self) -> list[str]:
        return self.bwrap_log.read_text(encoding="utf-8").splitlines()

    @contextmanager
    def running(self, *flags: str) -> Iterator[Path]:
        """Run sandbox-app with a fake bwrap that stays alive; yield the pipe that carries links."""
        process = subprocess.Popen(
            [SANDBOX_SETUP / "bin" / "sandbox-app", "--no-host-run", *flags, "demo", "true"],
            env={**self.environment, "BWRAP_STOP_FILE": str(self.stop_file)},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            wait_until(lambda: self.bwrap_log.exists() and self.bwrap_log.stat().st_size > 0)
            bwrap_arguments = self.bwrap_arguments()
            [link_pipe] = [
                bwrap_arguments[index + 1] for index, argument in enumerate(bwrap_arguments)
                if argument == "--bind" and bwrap_arguments[index + 2] == f"{self.runtime}/open-url"
            ]
            yield Path(link_pipe)
        finally:
            self.stop_file.touch()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()

    def started_process_ids(self, kind: str) -> list[int]:
        """The ids of the fake proxy or fake forwarders (kind: "proxy" or "forwarder") that ran."""
        lines = self.pid_log.read_text(encoding="utf-8").splitlines()
        return [int(line.split()[1]) for line in lines if line.startswith(kind)]

    def send_link(self, link_pipe: Path, url: str) -> None:
        with open(link_pipe, "w", encoding="utf-8") as pipe:
            pipe.write(url + "\n")


def assert_processes_stopped(process_ids: list[int]) -> None:
    assert process_ids
    for process_id in process_ids:
        wait_until(lambda: not Path(f"/proc/{process_id}").exists(), seconds=5)


def wait_until(condition: Callable[[], bool], seconds: float = 10) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def environment_variables_set_in(bwrap_arguments: list[str]) -> dict[str, str]:
    """The NAME -> value pairs that bwrap gets as consecutive `--setenv NAME value` lines."""
    return {
        bwrap_arguments[index + 1]: bwrap_arguments[index + 2]
        for index, argument in enumerate(bwrap_arguments) if argument == "--setenv"
    }


def test_filtered_launch_has_no_shared_network(tmp_path):
    launch = Launch(tmp_path)
    result = launch.run("--net-filter")
    assert result.returncode == 0, result.stderr
    bwrap_arguments = launch.bwrap_arguments()
    assert "--share-net" not in bwrap_arguments
    # the resolver socket there is open to every user: a way out around the proxy
    assert "/run/systemd/resolve" not in bwrap_arguments
    proxy_settings = {
        name: value for name, value in environment_variables_set_in(bwrap_arguments).items()
        if "proxy" in name.lower() or name == "NODE_USE_ENV_PROXY"
    }
    assert proxy_settings == {
        "HTTP_PROXY": "http://127.0.0.1:3128", "HTTPS_PROXY": "http://127.0.0.1:3128",
        "http_proxy": "http://127.0.0.1:3128", "https_proxy": "http://127.0.0.1:3128",
        "NO_PROXY": "localhost,127.0.0.1,::1", "no_proxy": "localhost,127.0.0.1,::1",
        "NODE_USE_ENV_PROXY": "1",
    }
    # the socket the proxy was told to listen on is the one bound into the sandbox
    proxy_arguments = launch.net_log.read_text(encoding="utf-8").splitlines()
    assert proxy_arguments[:2] == ["proxy", str(launch.app_dir)]
    proxy_socket = proxy_arguments[2]
    assert proxy_socket.startswith(f"{launch.runtime}/sandbox-demo-net.")
    assert ["--bind", proxy_socket, f"{launch.runtime}/net-proxy"] in [
        bwrap_arguments[index:index + 3] for index in range(len(bwrap_arguments))
    ]
    assert (launch.app_dir / ".net-mode").read_text(encoding="utf-8").strip() == "filter"
    assert not Path(proxy_socket).exists()
    assert_processes_stopped(launch.started_process_ids("proxy"))


def test_unfiltered_launch_still_shares_the_network(tmp_path):
    launch = Launch(tmp_path)
    result = launch.run()
    assert result.returncode == 0, result.stderr
    assert "--share-net" in launch.bwrap_arguments()
    assert "/run/systemd/resolve" in launch.bwrap_arguments()
    assert (launch.app_dir / ".net-mode").read_text(encoding="utf-8").strip() == "open"
    assert not launch.net_log.exists()


def test_net_log_makes_the_proxy_only_log(tmp_path):
    launch = Launch(tmp_path)
    result = launch.run("--net-filter", "--net-log")
    assert result.returncode == 0, result.stderr
    assert launch.net_log.read_text(encoding="utf-8").splitlines()[-1] == "--log-only"


def test_net_log_without_net_filter_is_an_error(tmp_path):
    launch = Launch(tmp_path)
    result = launch.run("--net-log")
    assert result.returncode == 2 and "--net-filter" in result.stderr
    assert not launch.bwrap_log.exists()


def test_filtered_launch_refuses_to_join_an_unfiltered_sandbox(tmp_path):
    launch = Launch(tmp_path)
    launch.app_dir.mkdir(parents=True)
    (launch.app_dir / ".bwrap-info.json").write_text(
        f'{{"child-pid": {os.getpid()}}}', encoding="utf-8"
    )
    os.mkfifo(launch.app_dir / ".launch-relay")
    (launch.app_dir / ".net-mode").write_text("open\n", encoding="utf-8")
    result = launch.run("--net-filter")
    assert result.returncode == 1
    assert 'the running sandbox of "demo" is not filtered' in result.stderr
    assert not launch.bwrap_log.exists()


def test_filtered_launch_fails_when_the_proxy_does_not_start(tmp_path):
    launch = Launch(tmp_path, sandbox_net=FAKE_SANDBOX_NET_THAT_FAILS)
    result = launch.run("--net-filter")
    assert result.returncode == 1
    assert not launch.bwrap_log.exists()


def test_sign_in_link_goes_to_the_host_browser_with_a_forwarder(tmp_path):
    launch = Launch(tmp_path)
    with launch.running("--net-filter") as link_pipe:
        launch.send_link(link_pipe, "https://claude.ai/o")
        wait_until(lambda: launch.xdg_open_log.exists() and launch.link_log.read_text().count("\n") >= 2)
    assert launch.xdg_open_log.read_text(encoding="utf-8").splitlines() == ["https://claude.ai/o"]
    assert f"forward-callback {launch.app_dir} {FAKE_SANDBOX_PID} 54545" in (
        launch.link_log.read_text(encoding="utf-8").splitlines()
    )
    assert_processes_stopped(launch.started_process_ids("forwarder"))


@pytest.mark.skipif(not os.access("/usr/bin/google-chrome", os.X_OK), reason="no Chrome")
def test_other_link_goes_to_the_sandbox_browser(tmp_path):
    launch = Launch(tmp_path)
    with launch.running("--net-filter") as link_pipe:
        received = []
        reader = threading.Thread(
            target=lambda: received.append((launch.app_dir / ".launch-relay").read_bytes()),
        )
        reader.start()
        launch.send_link(link_pipe, "http://localhost:3000/")
        reader.join(timeout=10)
    # the number of arguments, then the arguments, each ending with a NUL
    assert received[0].decode().split("\0")[:-1] == [
        "5", "/usr/bin/google-chrome", f"--user-data-dir={launch.home}/.config/sandbox-browser",
        "--ozone-platform=wayland", "--proxy-server=http://127.0.0.1:3128",
        "http://localhost:3000/",
    ]
    assert not launch.xdg_open_log.exists()


def test_unfiltered_link_loop_is_unchanged(tmp_path):
    launch = Launch(tmp_path)
    with launch.running() as link_pipe:
        launch.send_link(link_pipe, "https://claude.ai/o")
        wait_until(launch.xdg_open_log.exists)
    assert launch.xdg_open_log.read_text(encoding="utf-8").splitlines() == ["https://claude.ai/o"]
    assert not launch.link_log.exists()


def test_run_app_passes_the_network_flags(tmp_path):
    write_script(tmp_path / "bin" / "sandbox-app", '#!/bin/sh\necho "$@"\n')
    result = subprocess.run(
        [SANDBOX_SETUP / "scripts" / "run-app.sh", "--net-filter", "--net-log", "--ssh-agent", "vscode"],
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, check=True, timeout=30,
    )
    assert result.stdout.startswith("--net-filter --net-log --ssh-agent vscode ")
    assert "--proxy-server=http://127.0.0.1:3128" in result.stdout.split()
    unfiltered = subprocess.run(
        [SANDBOX_SETUP / "scripts" / "run-app.sh", "vscode"],
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, check=True, timeout=30,
    )
    assert "--proxy-server=http://127.0.0.1:3128" not in unfiltered.stdout


@pytest.mark.skipif(
    not Path("/usr/share/applications/com.anthropic.Claude.desktop").exists()
    or not os.access("/usr/local/bin/novpn", os.X_OK),
    reason="no app or no novpn",
)
def test_launchers_carry_the_flags_everywhere(tmp_path):
    write_script(tmp_path / "programs" / "update-desktop-database", "#!/bin/sh\n")
    subprocess.run(
        [SANDBOX_SETUP / "scripts" / "install-launchers.sh", "claude", "--net-filter"],
        env={"HOME": str(tmp_path), "PATH": f"{tmp_path}/programs:/usr/bin:/bin"},
        capture_output=True, check=True, timeout=30,
    )
    launcher = tmp_path / ".local/share/applications/com.anthropic.Claude.desktop"
    sandbox_app_lines = [
        line for line in launcher.read_text(encoding="utf-8").splitlines()
        if line.startswith("Exec=") and f"{tmp_path}/bin/sandbox-app" in line
    ]
    # at least the main entry and the restart action
    assert len(sandbox_app_lines) >= 2
    assert all(f"{tmp_path}/bin/sandbox-app --net-filter " in line for line in sandbox_app_lines)


def test_install_wrapper_keeps_existing_lists(tmp_path):
    claude_dir = tmp_path / ".sandbox" / "claude"
    claude_dir.mkdir(parents=True)
    (claude_dir / "allowed-domains").write_text("mine.example\n", encoding="utf-8")
    for _ in range(2):
        subprocess.run(
            [SANDBOX_SETUP / "scripts" / "install-wrapper.sh"],
            env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
            capture_output=True, check=True, timeout=30,
        )
    assert (claude_dir / "allowed-domains").read_text(encoding="utf-8") == "mine.example\n"
    assert "claude.ai" in (claude_dir / "link-domains").read_text(encoding="utf-8").split()
    assert os.access(tmp_path / "bin" / "sandbox-net", os.X_OK)


def test_link_for_the_host_browser_without_a_port_has_no_forwarder(tmp_path):
    launch = Launch(tmp_path)
    with launch.running("--net-filter") as link_pipe:
        launch.send_link(link_pipe, "https://plain-host.example/")
        wait_until(launch.xdg_open_log.exists)
        time.sleep(0.5)
    assert launch.xdg_open_log.read_text(encoding="utf-8").splitlines() == ["https://plain-host.example/"]
    assert not any("forward-callback" in line for line in launch.link_log.read_text().splitlines())


def link_routed_to_the_sandbox_browser_is_silent(launch: Launch, url: str) -> bool:
    """Send a link, give sandbox-app time to act, and say whether it stayed silent everywhere."""
    with launch.running("--net-filter") as link_pipe:
        relay = os.open(launch.app_dir / ".launch-relay", os.O_RDONLY | os.O_NONBLOCK)
        try:
            launch.send_link(link_pipe, url)
            wait_until(lambda: launch.link_log.exists() and url in launch.link_log.read_text())
            time.sleep(0.5)
            try:
                relayed = os.read(relay, 4096)
            except BlockingIOError:
                relayed = b""
        finally:
            os.close(relay)
    return not relayed and not launch.xdg_open_log.exists()


def test_link_with_an_unknown_route_opens_nothing(tmp_path):
    assert link_routed_to_the_sandbox_browser_is_silent(
        Launch(tmp_path), "https://garbage.example/"
    )


@pytest.mark.skipif(os.access("/usr/bin/google-chrome", os.X_OK), reason="Chrome is installed")
def test_link_for_the_sandbox_browser_opens_nothing_without_chrome(tmp_path):
    assert link_routed_to_the_sandbox_browser_is_silent(Launch(tmp_path), "http://localhost:3000/")


def test_launch_that_joins_a_running_sandbox_leaves_its_network_mode(tmp_path):
    launch = Launch(tmp_path)
    launch.app_dir.mkdir(parents=True)
    (launch.app_dir / ".bwrap-info.json").write_text(
        f'{{"child-pid": {os.getpid()}}}', encoding="utf-8"
    )
    os.mkfifo(launch.app_dir / ".launch-relay")
    (launch.app_dir / ".net-mode").write_text("filter\n", encoding="utf-8")
    reader = threading.Thread(target=(launch.app_dir / ".launch-relay").read_bytes)
    reader.start()
    result = launch.run()
    reader.join(timeout=10)
    assert result.returncode == 0, result.stderr
    assert (launch.app_dir / ".net-mode").read_text(encoding="utf-8").strip() == "filter"
    assert not launch.bwrap_log.exists()
