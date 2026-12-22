"""Host-side setup scripts: they must not write outside the fake home, and verify-inside.sh must be right."""

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux sandbox")

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "setup-sandbox" / "scripts"


def make_host_home(tmp_path: Path) -> Path:
    """A synthetic real home with the files the copy scripts read."""
    host_home = tmp_path / "host"
    (host_home / ".claude").mkdir(parents=True)
    (host_home / ".claude" / "settings.json").write_text('{"from": "host"}\n', encoding="utf-8")
    (host_home / ".codex").mkdir()
    (host_home / ".codex" / "auth.json").write_text("synthetic-token\n", encoding="utf-8")
    (host_home / ".config" / "Code" / "User").mkdir(parents=True)
    (host_home / ".config" / "Code" / "User" / "settings.json").write_text("{}\n", encoding="utf-8")
    (host_home / ".sandbox" / "vscode" / "home").mkdir(parents=True)
    return host_home


def make_protected_dir(host_home: Path) -> Path:
    """A folder outside the fake home that the sandbox must not be able to get written to."""
    protected_dir = host_home / "protected"
    protected_dir.mkdir()
    (protected_dir / "settings.json").write_text("original\n", encoding="utf-8")
    return protected_dir


def run_script(host_home: Path, *command: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", SCRIPTS_DIR / command[0], *command[1:]],
        env={"HOME": str(host_home), "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, check=False, timeout=60,
    )


@pytest.mark.parametrize("command,planted_link", [
    (["copy-claude-files.sh", "vscode"], ".claude"),
    (["copy-codex-files.sh", "vscode"], ".codex"),
    (["copy-data.sh", "vscode", "--no-tools"], ".config"),
    (["set-vscode-keyring.sh"], ".vscode"),
])
def test_script_refuses_a_link_in_the_fake_home_that_leads_out(tmp_path, command, planted_link):
    host_home = make_host_home(tmp_path)
    protected_dir = make_protected_dir(host_home)
    # what a program in the sandbox can do: replace a folder of its home with a link to a host path
    (host_home / ".sandbox" / "vscode" / "home" / planted_link).symlink_to(protected_dir)

    result = run_script(host_home, *command)

    assert result.returncode != 0
    assert sorted(path.name for path in protected_dir.iterdir()) == ["settings.json"]
    assert (protected_dir / "settings.json").read_text(encoding="utf-8") == "original\n"


def test_copy_without_planted_links_still_copies(tmp_path):
    host_home = make_host_home(tmp_path)

    result = run_script(host_home, "copy-claude-files.sh", "vscode")

    assert result.returncode == 0, result.stderr
    copied_settings = host_home / ".sandbox" / "vscode" / "home" / ".claude" / "settings.json"
    assert copied_settings.read_text(encoding="utf-8") == '{"from": "host"}\n'


def test_verify_inside_flags_secret_names_not_values(tmp_path):
    environment = {
        "HOME": str(tmp_path), "PATH": "/usr/bin:/bin",
        # set by sandbox-app; its value contains "key" but the name is harmless
        "GSETTINGS_BACKEND": "keyfile",
        "SYNTHETIC_API_TOKEN": "x",
    }
    result = subprocess.run(
        ["bash", SCRIPTS_DIR / "verify-inside.sh"], env=environment,
        capture_output=True, text=True, check=False, timeout=60,
    )
    environment_lines = [line for line in result.stdout.splitlines() if "environment" in line]
    assert environment_lines == [
        "FAIL  environment has key, token or secret variables: SYNTHETIC_API_TOKEN "
    ]
