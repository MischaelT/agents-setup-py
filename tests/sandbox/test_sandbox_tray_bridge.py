"""The tray bridge shows a tray item from the sandbox's private bus on a second (host) bus."""

import select
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

SYSTEM_PYTHON = "/usr/bin/python3"
REPO_DIR = Path(__file__).resolve().parents[2]
BRIDGE = REPO_DIR / "setup-sandbox" / "bin" / "sandbox-tray-bridge"
TRAY_PEER = REPO_DIR / "tests" / "fakes" / "tray_peer.py"
HOST_PREFIX = "org.freedesktop.StatusNotifierItem-101"
HOST_NAME = f"{HOST_PREFIX}-1"

pytestmark = pytest.mark.skipif(
    shutil.which("dbus-daemon") is None
    or shutil.which("gdbus") is None
    or subprocess.run([SYSTEM_PYTHON, "-c", "import gi"], capture_output=True).returncode != 0,
    reason="needs dbus-daemon, gdbus and the system Python with gi",
)


def read_line(process: subprocess.Popen) -> str:
    ready, _, _ = select.select([process.stdout], [], [], 10)
    assert ready, f"no output from {process.args}"
    return process.stdout.readline().strip()


@pytest.fixture
def start() -> Iterator:
    processes: list[subprocess.Popen] = []

    def start_process(*command: str) -> subprocess.Popen:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1
        )
        processes.append(process)
        return process

    yield start_process
    for process in reversed(processes):
        process.kill()
        process.wait()


def start_bus(start, socket_path: Path) -> str:
    daemon = start(
        "dbus-daemon", "--session", "--nofork", "--print-address", f"--address=unix:path={socket_path}"
    )
    return read_line(daemon)


def gdbus_call(address: str, destination: str, path: str, method: str, *arguments: str) -> str:
    completed = subprocess.run(
        ["gdbus", "call", "--address", address, "--dest", destination,
         "--object-path", path, "--method", method, *arguments],
        capture_output=True, text=True, timeout=10,
    )
    return completed.stdout.strip() or completed.stderr.strip()


def test_tray_item_works_across_the_two_buses(start, tmp_path: Path) -> None:
    sandbox_bus = start_bus(start, tmp_path / "sandbox")
    host_bus = start_bus(start, tmp_path / "host")
    watcher = start(SYSTEM_PYTHON, str(TRAY_PEER), "watcher", host_bus)
    assert read_line(watcher) == "ready"
    start(SYSTEM_PYTHON, str(BRIDGE), sandbox_bus, host_bus, HOST_PREFIX)
    subprocess.run(
        ["gdbus", "wait", "--address", sandbox_bus, "--timeout", "10", "org.kde.StatusNotifierWatcher"],
        check=True, timeout=15,
    )
    item = start(SYSTEM_PYTHON, str(TRAY_PEER), "item", sandbox_bus)
    assert read_line(item) == "ready"
    assert read_line(watcher) == f"RegisterStatusNotifierItem {HOST_NAME}"

    title = gdbus_call(
        host_bus, HOST_NAME, "/StatusNotifierItem",
        "org.freedesktop.DBus.Properties.Get", "org.kde.StatusNotifierItem", "Title",
    )
    assert title == "(<'fake title'>,)"

    gdbus_call(host_bus, HOST_NAME, "/StatusNotifierItem", "org.kde.StatusNotifierItem.Activate", "3", "4")
    assert read_line(item) == "Activate 3 4"

    monitor = start("gdbus", "monitor", "--address", host_bus, "--dest", HOST_NAME)
    assert read_line(monitor).startswith("Monitoring signals")
    assert "is owned by" in read_line(monitor)
    item.stdin.write("emit\n")
    assert "NewStatus ('Active',)" in read_line(monitor)

    item.kill()
    assert "does not have an owner" in read_line(monitor)
