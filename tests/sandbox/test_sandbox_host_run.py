"""The host side of host-run: which commands run at once, which ask, and which are refused."""

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux sandbox")

SCRIPT = Path(__file__).resolve().parents[2] / "setup-sandbox" / "bin" / "sandbox-host-run"


def load_host_run():
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("sandbox_host_run", str(SCRIPT))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


host_run = load_host_run() if sys.platform == "linux" else None

STAGING = "t-staging"
K = f"kubectl --context={STAGING} -n web"


def policy():
    return host_run.Policy(
        auto_read_contexts=frozenset({STAGING, "t-prod"}),
        production_contexts=frozenset({"t-prod"}),
        is_loaded=True,
    )


@pytest.mark.parametrize("line", [
    f"{K} get pods", f"{K} get po,svc -o yaml", f"{K} describe deploy/api",
    f"{K} logs api-1 --tail 50 -c app", f"kubectl --context {STAGING} get nodes",
    f"kubectl --context={STAGING} -nweb get pods", "tsh status",
    "kubectl config current-context",
])
def test_listed_reads_run_without_asking(line):
    command = host_run.classify(line, policy())
    assert command.verdict is host_run.Verdict.AUTOMATIC, command.refusal_reason


@pytest.mark.parametrize("line", [
    f"{K} get secrets", f"{K} get pods,secrets", f"{K} get pod/a secret/b",
    f"{K} get pods/a,secrets",
    f"{K} delete pod a",
    f"{K} get pods -o go-template-file=/etc/passwd",
    "kubectl --context=t-prod -n web get pods", "kubectl --context=other -n web get pods",
    f"kubectl --context={STAGING} get pods", f"{K} exec a -- sh -c 'ls -it'",
    "tsh kube login c",
    f"{K} delete pod a --force --grace-period=0",
])
def test_everything_else_asks(line):
    command = host_run.classify(line, policy())
    assert command.verdict is host_run.Verdict.ASK, command.refusal_reason


@pytest.mark.parametrize("line", [
    "kubectl -n web get pods", f"{K} --context=t-prod get pods", f"{K} proxy",
    f"{K} get pods --server=https://x", f"{K} get pods -shttps://x",
    f"{K} get pods --insecure_skip_tls_verify", f"{K} exec -it a -- bash",
    f"{K} logs -f a", f"{K} apply -k dir", f"{K} apply -f -",
    f"{K} apply -f https://x/y.yaml", f"{K} apply -f a.yaml,b.yaml", f"{K} get pods -Z",
    "kubectl --message --context=t-staging delete pod a", "tsh login", "tsh --proxy x logout", "kubectl 'unclosed",
])
def test_dangerous_forms_are_refused(line):
    command = host_run.classify(line, policy())
    assert command.verdict is host_run.Verdict.REFUSED
    assert command.refusal_reason


def test_shell_characters_stay_plain_arguments():
    command = host_run.classify(f"{K} get pods ; rm /", policy())
    assert command.argv[0] == "kubectl" and ";" in command.argv


def test_other_commands_run_through_bash():
    command = host_run.classify("docker ps | head", policy())
    assert command.argv == ("bash", "-c", "docker ps | head")


def test_no_policy_means_nothing_is_automatic():
    command = host_run.classify("tsh status", host_run.Policy())
    assert command.verdict is host_run.Verdict.ASK


@pytest.mark.parametrize("line", [
    f"{K} apply -f m.yaml", f"{K} apply -fm.yaml", f"{K} apply --filename=m.yaml",
])
def test_every_manifest_spelling_is_found(line):
    command = host_run.classify(line, policy())
    [manifest] = command.manifests
    assert manifest.path == "m.yaml"
    assert command.argv[manifest.argv_index] == manifest.prefix + "m.yaml"


@pytest.mark.parametrize("content", ['auto_read_contexts = "x"', "other = []", "not toml ["])
def test_unusable_policy_file_is_reported(tmp_path, content):
    policy_path = tmp_path / "host-run-policy.toml"
    policy_path.write_text(content, encoding="utf-8")
    loaded = host_run.load_policy(policy_path)
    assert not loaded.is_loaded and loaded.problem


FAKE_PROGRAMS = {
    "kubectl": """#!/bin/sh
echo "kubectl $*" >> "$CALL_LOG"
previous=""
for argument; do
  [ "$previous" = -f ] && cat "$argument" >> "$MANIFEST_LOG"
  previous=$argument
done
case " $* " in *" diff "*) echo "+replicas: 3"; exit 1 ;; esac
echo "kubectl output"
exit "${FAKE_KUBECTL_STATUS:-0}"
""",
    "tsh": """#!/bin/sh
echo "tsh $*" >> "$CALL_LOG"
exit "${FAKE_TSH_STATUS:-0}"
""",
    "zenity": """#!/bin/sh
printf '%s\\n' "zenity $*" >> "$CALL_LOG"
if [ "$1" = --text-info ]; then
  for argument; do
    case "$argument" in --filename=*) cat "${argument#--filename=}" >> "$REVIEW_LOG" ;; esac
  done
  exit "${FAKE_REVIEW_STATUS:-0}"
fi
[ -z "${FAKE_ON_PASSWORD:-}" ] || eval "$FAKE_ON_PASSWORD"
echo "$FAKE_PASSWORD"
exit "${FAKE_ZENITY_STATUS:-0}"
""",
    "sudo": """#!/bin/sh
case " $* " in
  *" -n "*) exit 1 ;;
  *" -S "*) read -r password; [ "$password" = right ] ;;
esac
""",
}


def write_program(folder: Path, name: str, content: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(content, encoding="utf-8")
    (folder / name).chmod(0o755)


class Host:
    def __init__(self, root: Path):
        self.home = root / "home"
        self.working_folder = self.home / "github"
        self.app_folder = self.home / ".sandbox" / "claude"
        self.programs = root / "programs"
        self.call_log = root / "calls.log"
        self.manifest_log = root / "manifests.log"
        self.review_log = root / "review.log"

    def send(self, *lines: str, folder: Path | None = None) -> tuple[int, str]:
        request = "\t".join(["1-1", str(folder or self.working_folder), *lines])
        reply = host_run.run_request("claude", request)
        _, status, output = reply.split("\n", 2)
        return int(status), output.removesuffix("\n")

    def calls(self) -> str:
        return self.call_log.read_text(encoding="utf-8") if self.call_log.exists() else ""

    def write_policy(self) -> None:
        (self.app_folder / "host-run-policy.toml").write_text(
            f'auto_read_contexts = ["{STAGING}"]\nproduction_contexts = ["t-prod"]\n',
            encoding="utf-8",
        )


@pytest.fixture
def host(tmp_path, monkeypatch):
    host = Host(tmp_path)
    host.working_folder.mkdir(parents=True)
    host.app_folder.mkdir(parents=True)
    for name, content in FAKE_PROGRAMS.items():
        write_program(host.programs, name, content)
    monkeypatch.setenv("HOME", str(host.home))
    monkeypatch.setenv("PATH", f"{host.programs}:/usr/bin:/bin")
    monkeypatch.setenv("CALL_LOG", str(host.call_log))
    monkeypatch.setenv("MANIFEST_LOG", str(host.manifest_log))
    monkeypatch.setenv("REVIEW_LOG", str(host.review_log))
    monkeypatch.setenv("FAKE_PASSWORD", "right")
    monkeypatch.delenv("KUBECONFIG", raising=False)
    monkeypatch.setattr(host_run, "REFUSAL_PAUSE_SECONDS", 0)
    host.write_policy()
    return host


def test_automatic_command_runs_without_dialog_and_is_logged(host):
    status, output = host.send(f"{K} get pods")
    assert (status, output) == (0, "kubectl output")
    assert "zenity" not in host.calls()
    log = (host.app_folder / "host-run.log").read_text(encoding="utf-8")
    assert "claude automatic" in log and "get pods" in log and "exit 0" in log


def test_batch_asks_once_and_stops_at_first_failure(host):
    status, output = host.send("echo one", "exit 3", "echo never")
    assert status == 3
    assert host.calls().count("zenity --forms") == 1
    assert "[1/3] echo one (exit 0)\none" in output
    assert "[3/3] echo never (skipped)" in output


@pytest.mark.parametrize("lines", [("echo ok", "tsh login"), ("true",) * 11, ("x" * 501,)])
def test_whole_request_is_refused_before_any_dialog(host, lines):
    status, output = host.send(*lines)
    assert status == 77 and output.startswith("host-run: refused, ")
    assert "zenity" not in host.calls()


@pytest.mark.parametrize("password,zenity_status", [("wrong", "0"), ("right", "1")])
def test_nothing_runs_without_approval(host, monkeypatch, password, zenity_status):
    monkeypatch.setenv("FAKE_PASSWORD", password)
    monkeypatch.setenv("FAKE_ZENITY_STATUS", zenity_status)
    status, _ = host.send("touch marker")
    assert status == 77
    assert not (host.working_folder / "marker").exists()


def test_production_commands_are_flagged_in_the_dialog(host):
    host.send("kubectl --context=t-prod -n web get pods")
    assert "PRODUCTION" in host.calls()


def test_program_in_a_shared_folder_is_not_run_automatically(host, monkeypatch):
    write_program(host.working_folder / "bin", "kubectl", FAKE_PROGRAMS["kubectl"])
    monkeypatch.setenv("PATH", f"{host.working_folder}/bin:{host.programs}:/usr/bin:/bin")
    host.send(f"{K} get pods")
    assert "zenity --forms" in host.calls()


def test_run_time_is_limited(host, monkeypatch):
    monkeypatch.setattr(host_run, "BATCH_TIMEOUT_SECONDS", 1)
    status, _ = host.send("sleep 5")
    assert status == 124


def test_output_is_limited(host):
    status, output = host.send("head -c 70000 /dev/zero | tr '\\0' a")
    assert status == 0 and len(output) == 65536


def test_working_folder_outside_shared_folders_is_refused(host):
    status, _ = host.send("echo ok", folder=host.home)
    assert status == 77


def test_command_runs_in_the_shown_folder_even_if_it_is_swapped_during_the_dialog(
    host, monkeypatch
):
    project = host.working_folder / "project"
    project.mkdir()
    # while the dialog is open, the sandbox puts a link to the real home in place of the folder
    monkeypatch.setenv("FAKE_ON_PASSWORD", f'mv "{project}" "{project}.old" && ln -s "$HOME" "{project}"')
    status, _ = host.send("touch marker", folder=project)
    assert status == 0
    assert (host.working_folder / "project.old" / "marker").exists()
    assert not (host.home / "marker").exists()


def test_padding_with_spaces_is_counted_in_the_dialog(host):
    host.send("echo a" + " " * 300 + "; echo b")
    assert "echo a [300 spaces] ; echo b" in host.calls()


def write_manifest(host: Host, content: str = "replicas: 3\n") -> Path:
    manifest = host.working_folder / "m.yaml"
    manifest.write_text(content, encoding="utf-8")
    return manifest


def test_approved_copy_runs_even_if_the_file_changes(host, monkeypatch):
    manifest = write_manifest(host, "version: approved\n")
    monkeypatch.setenv("FAKE_ON_PASSWORD", f"echo 'version: swapped' > '{manifest}'")
    status, _ = host.send(f"{K} apply -f m.yaml")
    assert status == 0
    applied = host.manifest_log.read_text(encoding="utf-8")
    assert "approved" in applied and "swapped" not in applied


def test_apply_shows_manifest_and_diff_before_the_password(host):
    write_manifest(host)
    host.send(f"{K} apply -f m.yaml")
    review = host.review_log.read_text(encoding="utf-8")
    assert "replicas: 3\n" in review and "+replicas: 3" in review
    calls = host.calls()
    assert calls.index("zenity --text-info") < calls.index("zenity --forms")


def test_cancelled_review_runs_nothing(host, monkeypatch):
    write_manifest(host)
    monkeypatch.setenv("FAKE_REVIEW_STATUS", "1")
    status, _ = host.send(f"{K} apply -f m.yaml")
    assert status == 77
    assert " apply " not in host.calls() and "zenity --forms" not in host.calls()


def symlink_to_outside_file(host: Host) -> None:
    secret = host.home / "secret"
    secret.write_text("token\n", encoding="utf-8")
    (host.working_folder / "m.yaml").symlink_to(secret)


def file_with_bidi_override(host: Host) -> None:
    write_manifest(host, "a: \u202eb\n")


def file_of_65537_bytes(host: Host) -> None:
    write_manifest(host, "a" * 65537)


@pytest.mark.parametrize("prepare", [
    symlink_to_outside_file, file_with_bidi_override, file_of_65537_bytes,
])
def test_unreviewable_manifest_is_refused(host, prepare):
    prepare(host)
    status, output = host.send(f"{K} apply -f m.yaml")
    assert status == 77, output
    assert "kubectl" not in host.calls()


def test_untrusted_kubectl_does_not_run_before_approval(host, monkeypatch):
    write_manifest(host)
    write_program(host.working_folder / "bin", "kubectl", FAKE_PROGRAMS["kubectl"])
    monkeypatch.setenv("PATH", f"{host.working_folder}/bin:{host.programs}:/usr/bin:/bin")
    monkeypatch.setenv("FAKE_ZENITY_STATUS", "1")
    host.send(f"{K} apply -f m.yaml")
    assert not any(call.startswith("kubectl") for call in host.calls().splitlines())


def test_expired_session_is_explained(host, monkeypatch):
    monkeypatch.setenv("FAKE_KUBECTL_STATUS", "1")
    monkeypatch.setenv("FAKE_TSH_STATUS", "1")
    status, output = host.send(f"{K} get pods")
    assert status == 1 and "run `tsh login` on the host" in output


def test_dialog_keeps_backslashes_literal(host):
    host.send(r"true \000; echo hidden")
    assert r"1. true \\000; echo hidden" in host.calls()


def test_long_requests_are_shown_in_the_scrollable_window(host):
    host.send(*[f"echo {number} " + "x" * 400 for number in range(5)])
    assert "echo 4 xxx" in host.review_log.read_text(encoding="utf-8")


def test_kubeconfig_linked_into_a_shared_folder_is_not_trusted(host):
    (host.home / ".kube").mkdir()
    (host.working_folder / "config").write_text("", encoding="utf-8")
    (host.home / ".kube" / "config").symlink_to(host.working_folder / "config")
    host.send(f"{K} get pods")
    assert "zenity --forms" in host.calls()


@pytest.mark.parametrize("program", ["sudo", "credential-helper"])
def test_unapproved_steps_ignore_programs_in_shared_folders(host, monkeypatch, program):
    planted = host.working_folder / "bin"
    write_program(planted, program, '#!/bin/sh\necho planted >> "$CALL_LOG"\n')
    write_program(host.programs, "credential-helper", "#!/bin/sh\n")
    write_program(host.programs, "kubectl", "#!/bin/sh\ncredential-helper\n")
    monkeypatch.setenv("PATH", f"{planted}:{host.programs}:/usr/bin:/bin")
    status, output = host.send(f"{K} get pods" if program == "credential-helper" else "true")
    assert status == 0, output
    assert "planted" not in host.calls()


def test_outside_file_is_never_opened(host, monkeypatch):
    symlink_to_outside_file(host)
    opened_paths = []
    real_open = host_run.os.open

    def recording_open(path, *arguments, **keywords):
        opened_paths.append(str(path))
        return real_open(path, *arguments, **keywords)

    monkeypatch.setattr(host_run.os, "open", recording_open)
    host.send(f"{K} apply -f m.yaml")
    assert str(host.home / "secret") not in opened_paths


def test_unwritable_log_refuses_with_a_reply_and_runs_nothing(host):
    (host.app_folder / "host-run.log").mkdir()
    status, _ = host.send("touch marker")
    assert status == 77
    assert not (host.working_folder / "marker").exists()


def test_diff_says_that_other_flags_are_not_reflected(host):
    write_manifest(host)
    host.send(f"{K} apply --prune -l app=a -f m.yaml")
    assert "not reflected" in host.review_log.read_text(encoding="utf-8")
