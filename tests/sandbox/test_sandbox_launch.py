"""Starting a sandbox with and without host-run, the client inside it, stopping it, launchers."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux sandbox")

SANDBOX_SETUP = Path(__file__).resolve().parents[2] / "setup-sandbox"


def write_script(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


@pytest.mark.parametrize("flags,has_host_run", [
    ([], True), (["--host-run"], True), (["--no-host-run"], False),
])
def test_host_run_is_on_unless_turned_off(tmp_path, flags, has_host_run):
    home, runtime, programs = tmp_path / "home", tmp_path / "runtime", tmp_path / "programs"
    runtime.mkdir()
    write_script(home / "bin" / "sandbox-host-run", "#!/bin/sh\n")
    write_script(programs / "bwrap", '#!/bin/sh\nprintf \'%s\\n\' "$@" > "$BWRAP_LOG"\n')
    environment = {
        "HOME": str(home), "USER": "tester", "PATH": f"{programs}:/usr/bin:/bin",
        "XDG_RUNTIME_DIR": str(runtime), "WAYLAND_DISPLAY": "wayland-0",
        "BWRAP_LOG": str(tmp_path / "bwrap.log"),
    }
    subprocess.run(
        [SANDBOX_SETUP / "bin" / "sandbox-app", *flags, "demo", "true"],
        env=environment, stdout=subprocess.DEVNULL, check=True, timeout=30,
    )
    bwrap_arguments = (tmp_path / "bwrap.log").read_text(encoding="utf-8").splitlines()
    assert (f"{runtime}/host-run" in bwrap_arguments) is has_host_run
    assert (home / ".sandbox" / "demo" / "bin" / "host-run").exists() is has_host_run


def fake_host(tmp_path: Path, bwrap: str) -> tuple[Path, dict[str, str]]:
    """A home, a runtime folder and a fake bwrap; returns the folder of fake programs and the environment."""
    home, runtime, programs = tmp_path / "home", tmp_path / "runtime", tmp_path / "programs"
    runtime.mkdir()
    write_script(programs / "bwrap", bwrap)
    environment = {
        "HOME": str(home), "USER": "tester", "PATH": f"{programs}:/usr/bin:/bin",
        "XDG_RUNTIME_DIR": str(runtime), "WAYLAND_DISPLAY": "wayland-0",
    }
    return programs, environment


def run_sandbox_app(environment: dict[str, str], *arguments: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [SANDBOX_SETUP / "bin" / "sandbox-app", *arguments], env=environment,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, check=False, timeout=30,
    )


@pytest.mark.parametrize("confirms", [True, False])
def test_quit_sandbox_starts_the_app_outside_only_after_you_confirm(tmp_path, confirms):
    programs, environment = fake_host(tmp_path, "#!/bin/sh\nexit 199\n")
    write_script(programs / "zenity", f"#!/bin/sh\nexit {0 if confirms else 1}\n")
    marker = tmp_path / "started-outside"
    write_script(programs / "app", f"#!/bin/sh\ntouch {marker}\n")
    assert run_sandbox_app(environment, "--no-host-run", "demo", "app").returncode == 0
    deadline = time.monotonic() + 3
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert marker.exists() is confirms


def test_unanswered_host_run_request_is_refused_under_its_id(tmp_path):
    # the fake bwrap plays the sandbox: it sends one request and keeps the reply
    bwrap = """#!/usr/bin/python3
import os, sys
arguments = sys.argv[1:]
binds = {arguments[i + 2]: arguments[i + 1] for i, a in enumerate(arguments[:-2]) if a == "--bind"}
runtime = os.environ["XDG_RUNTIME_DIR"]
with open(binds[runtime + "/host-run"], "w") as request_pipe:
    request_pipe.write("req-1\\tmalformed\\n")
with open(binds[runtime + "/host-run-reply"]) as reply_pipe, open(os.environ["REPLY_LOG"], "w") as log:
    log.write(reply_pipe.read())
"""
    _, environment = fake_host(tmp_path, bwrap)
    write_script(tmp_path / "home" / "bin" / "sandbox-host-run", "#!/bin/sh\nexit 1\n")
    environment["REPLY_LOG"] = str(tmp_path / "reply.log")
    run_sandbox_app(environment, "demo", "true")
    assert (tmp_path / "reply.log").read_text() == "req-1\n77\nhost-run: refused, malformed request\n"


def test_exit_before_the_sandbox_starts_leaves_no_link_pipe(tmp_path):
    _, environment = fake_host(tmp_path, "#!/bin/sh\n")
    # host-run is on, but ~/bin/sandbox-host-run is missing
    assert run_sandbox_app(environment, "demo", "true").returncode == 1
    assert list((tmp_path / "runtime").glob("sandbox-demo-open-url.*")) == []


def test_info_file_without_a_process_id_starts_a_new_sandbox(tmp_path):
    _, environment = fake_host(tmp_path, f"#!/bin/sh\ntouch {tmp_path}/bwrap-ran\n")
    app_dir = tmp_path / "home" / ".sandbox" / "demo"
    app_dir.mkdir(parents=True)
    (app_dir / ".bwrap-info.json").write_text("{}")
    os.mkfifo(app_dir / ".launch-relay")
    assert run_sandbox_app(environment, "--no-host-run", "demo", "true").returncode == 0
    assert (tmp_path / "bwrap-ran").exists()


def test_app_name_that_is_not_a_plain_name_is_refused(tmp_path):
    _, environment = fake_host(tmp_path, "#!/bin/sh\n")
    assert run_sandbox_app(environment, "--no-host-run", "../escape", "true").returncode == 2
    assert not (tmp_path / "home" / "escape").exists()


def test_relay_listener_keeps_empty_arguments(tmp_path):
    source = (SANDBOX_SETUP / "bin" / "sandbox-app").read_text(encoding="utf-8")
    write_script(
        tmp_path / "relay-listener", source.split("<<'LISTENER'\n", 1)[1].split("\nLISTENER\n", 1)[0] + "\n"
    )
    os.mkfifo(tmp_path / "launch-relay")
    listener = subprocess.Popen(
        [tmp_path / "relay-listener"], env={"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": str(tmp_path)}
    )
    try:
        output = tmp_path / "arguments"
        launch = ["sh", "-c", f'printf "[%s]" "$@" > {output}', "sh", "", "last"]
        with open(tmp_path / "launch-relay", "wb") as relay:
            relay.write(b"".join(f"{part}\0".encode() for part in [len(launch), *launch]))
        deadline = time.monotonic() + 5
        while not (output.exists() and output.stat().st_size) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert output.read_text() == "[][last]"
    finally:
        listener.kill()


@pytest.fixture
def client(tmp_path):
    """The host-run script that sandbox-app writes into the sandbox, with its two pipes."""
    source = (SANDBOX_SETUP / "bin" / "sandbox-app").read_text(encoding="utf-8")
    script = source.split("<<'CLIENT'\n", 1)[1].split("\nCLIENT\n", 1)[0] + "\n"
    write_script(tmp_path / "host-run", script)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    os.mkfifo(runtime / "host-run")
    os.mkfifo(runtime / "host-run-reply")

    def run(stdin_text: str):
        return subprocess.run(
            [tmp_path / "host-run", "--batch"], input=stdin_text, text=True, capture_output=True,
            env={"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": str(runtime)}, timeout=30, check=False,
        )

    run.runtime = runtime
    return run


def test_batch_client_sends_one_tab_separated_request(client):
    requests = []

    def answer_as_host():
        with open(client.runtime / "host-run", encoding="utf-8") as request_pipe:
            fields = request_pipe.readline().rstrip("\n").split("\t")
        requests.append(fields)
        with open(client.runtime / "host-run-reply", "w", encoding="utf-8") as reply_pipe:
            reply_pipe.write(f"{fields[0]}\n3\nfrom the host\n")

    host = threading.Thread(target=answer_as_host, daemon=True)
    host.start()
    result = client("echo a\n\necho b\n")
    host.join(timeout=10)
    assert requests[0][2:] == ["echo a", "echo b"]
    assert (result.returncode, result.stdout) == (3, "from the host\n")


def test_batch_client_rejects_a_tab(client):
    result = client("echo\ta\n")
    assert result.returncode == 2 and "tab" in result.stderr


@pytest.mark.skipif(
    not Path("/usr/share/applications/com.anthropic.Claude.desktop").exists(), reason="no app"
)
def test_claude_launcher_has_restart_without_host_run(tmp_path):
    write_script(tmp_path / "programs" / "update-desktop-database", "#!/bin/sh\n")
    subprocess.run(
        [SANDBOX_SETUP / "scripts" / "install-launchers.sh", "claude"],
        env={"HOME": str(tmp_path), "PATH": f"{tmp_path}/programs:/usr/bin:/bin"},
        capture_output=True, check=True, timeout=30,
    )
    launcher = tmp_path / ".local/share/applications/com.anthropic.Claude.desktop"
    sections = launcher.read_text(encoding="utf-8").split("\n[")
    [actions_line] = [line for line in sections[0].splitlines() if line.startswith("Actions=")]
    assert "Quit;" in actions_line and "RestartWithoutHostRun;" in actions_line
    [restart] = [s for s in sections if s.startswith("Desktop Action RestartWithoutHostRun]")]
    assert "Name=Restart without host-run\n" in restart
    assert (
        f"Exec=/usr/local/bin/novpn {tmp_path}/bin/sandbox-stop claude {tmp_path}/bin/sandbox-app "
        "--tray --no-host-run claude claude-desktop " in restart
    )


def test_undo_points_claude_autostart_back_at_the_bare_program(tmp_path):
    write_script(tmp_path / "programs" / "update-desktop-database", "#!/bin/sh\n")
    autostart_file = tmp_path / ".config/autostart/claude-desktop.desktop"
    autostart_file.parent.mkdir(parents=True)
    autostart_file.write_text(
        "[Desktop Entry]\nType=Application\n"
        f"Exec=/usr/local/bin/novpn {tmp_path}/bin/sandbox-app --tray claude claude-desktop --startup\n"
    )
    subprocess.run(
        [SANDBOX_SETUP / "scripts" / "undo.sh"],
        env={"HOME": str(tmp_path), "PATH": f"{tmp_path}/programs:/usr/bin:/bin"},
        capture_output=True, check=True, timeout=30,
    )
    assert "Exec=claude-desktop --startup\n" in autostart_file.read_text()


def test_run_app_passes_no_host_run(tmp_path):
    # vscode: claude and chatgpt go through /usr/local/bin/novpn, which a test cannot replace
    write_script(tmp_path / "bin" / "sandbox-app", '#!/bin/sh\necho "$@"\n')
    result = subprocess.run(
        [SANDBOX_SETUP / "scripts" / "run-app.sh", "--no-host-run", "vscode"],
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, check=True, timeout=30,
    )
    assert result.stdout.startswith("--no-host-run vscode /usr/share/code/code")
