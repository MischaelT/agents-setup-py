"""install-launchers.sh passes the proxy address to the program only for filtered launches."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux sandbox")

SANDBOX_SETUP = Path(__file__).resolve().parents[2] / "setup-sandbox"
PROXY_ARGUMENT = "--proxy-server=http://127.0.0.1:3128"
SYSTEM_LAUNCHER = {
    "vscode": "com.microsoft.VSCode.desktop",
    "claude": "com.anthropic.Claude.desktop",
}


def sandbox_app_exec_lines(tmp_path: Path, app: str, *flags: str) -> list[str]:
    fake_programs = tmp_path / "programs"
    fake_programs.mkdir(parents=True)
    update_database = fake_programs / "update-desktop-database"
    update_database.write_text("#!/bin/sh\n", encoding="utf-8")
    update_database.chmod(0o755)
    subprocess.run(
        [SANDBOX_SETUP / "scripts" / "install-launchers.sh", app, *flags],
        env={"HOME": str(tmp_path), "PATH": f"{fake_programs}:/usr/bin:/bin"},
        capture_output=True, check=True, timeout=30,
    )
    launcher = tmp_path / ".local/share/applications" / SYSTEM_LAUNCHER[app]
    return [
        line for line in launcher.read_text(encoding="utf-8").splitlines()
        if line.startswith("Exec=") and f"{tmp_path}/bin/sandbox-app" in line
    ]


@pytest.mark.parametrize("app", ["vscode", "claude"])
def test_proxy_argument_only_for_filtered_launches(tmp_path, app):
    if not Path("/usr/share/applications", SYSTEM_LAUNCHER[app]).exists():
        pytest.skip("app not installed")
    if app == "claude" and not os.access("/usr/local/bin/novpn", os.X_OK):
        pytest.skip("no novpn")
    filtered_lines = sandbox_app_exec_lines(tmp_path / "filtered", app, "--net-filter")
    assert filtered_lines and all(PROXY_ARGUMENT in line for line in filtered_lines)
    open_lines = sandbox_app_exec_lines(tmp_path / "open", app)
    assert open_lines and not any("--proxy-server" in line for line in open_lines)
