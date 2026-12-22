"""The sandbox network proxy: allowlist parsing, the connect decision and the CONNECT server."""

import contextlib
import importlib.machinery
import importlib.util
import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux sandbox")

SCRIPT = Path(__file__).resolve().parents[2] / "setup-sandbox" / "bin" / "sandbox-net"


def load_net():
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("sandbox_net", str(SCRIPT))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


net = load_net() if sys.platform == "linux" else None


@pytest.mark.parametrize("line, expected", [
    ("claude.ai", ("claude.ai", 443, False)),
    ("  Claude.AI.  ", ("claude.ai", 443, False)),
    ("*.example.com:22", ("*.example.com", 22, False)),
    ("10.0.0.5:8080", ("10.0.0.5", 8080, True)),
    ("[2001:db8::1]:22", ("2001:db8::1", 22, True)),
    ("203.0.113.7", ("203.0.113.7", 443, True)),
    ("", None),
    ("# note", None),
    ("host:0", None),
    ("host:65536", None),
    ("host:abc", None),
    ("a b", None),
])
def test_parse_allowlist_line(line, expected):
    target = net.parse_allowlist_line(line)
    assert target == (None if expected is None else net.AllowedTarget(*expected))


@pytest.mark.parametrize("host, is_match", [
    ("a.example.com", True),
    ("a.b.example.com", True),
    ("A.Example.COM", True),
    ("example.com", False),
    ("badexample.com", False),
    ("example.com.evil.net", False),
])
def test_host_matches_wildcard(host, is_match):
    assert net.host_matches("*.example.com", host) is is_match


def test_load_allowlist_survives_bad_input(tmp_path):
    assert net.load_allowlist(tmp_path / "missing") == []
    allowlist_file = tmp_path / "allowed-domains"
    allowlist_file.write_bytes(b"claude.ai\n\xff\xfe\x00garbage\ngithub.com:22\n")
    assert net.load_allowlist(allowlist_file) == [
        net.AllowedTarget("claude.ai", 443, False),
        net.AllowedTarget("github.com", 22, False),
    ]


FAKE_ADDRESSES = {
    "ok.example.com": ["93.184.216.34"],
    "evil.example.com": ["127.0.0.1"],
    "mixed.example.com": ["93.184.216.34", "10.0.0.1"],
}


def fake_resolver(name):
    return FAKE_ADDRESSES.get(name, [])


def decide(host, port, allowlist_lines, is_log_only=False):
    allowlist = [net.parse_allowlist_line(line) for line in allowlist_lines]
    return net.decide_connect(host, port, allowlist, fake_resolver, is_log_only)


def test_name_must_be_listed_with_its_port():
    allowed = decide("ok.example.com", 443, ["ok.example.com"])
    assert allowed.is_allowed and allowed.connect_address == "93.184.216.34"
    assert not decide("ok.example.com", 22, ["ok.example.com"]).is_allowed
    unlisted = decide("other.example.com", 443, ["ok.example.com"])
    assert not unlisted.is_allowed and unlisted.reason == "not listed"


@pytest.mark.parametrize("host", ["evil.example.com", "mixed.example.com"])
def test_name_resolving_to_non_public_address_is_refused(host):
    decision = decide(host, 443, ["*.example.com"])
    assert not decision.is_allowed
    assert decision.reason == "resolves to a non-public address"


def test_listed_name_that_does_not_resolve_is_refused():
    decision = decide("gone.example.com", 443, ["*.example.com"])
    assert not decision.is_allowed and decision.reason == "does not resolve"


def test_ip_literals():
    assert decide("10.0.0.5", 22, ["10.0.0.5:22"]).connect_address == "10.0.0.5"
    assert not decide("10.0.0.5", 23, ["10.0.0.5:22"]).is_allowed
    assert not decide("127.0.0.1", 22, ["127.0.0.1:22"]).is_allowed
    assert not decide("93.184.216.34", 443, []).is_allowed


def test_log_only_marks_unlisted_connections():
    assert decide("ok.example.com", 443, [], is_log_only=True).reason == "allowed, not listed"
    assert decide("ok.example.com", 443, ["ok.example.com"], is_log_only=True).reason == "allowed"
    assert decide("93.184.216.34", 443, [], is_log_only=True).reason == "allowed, not listed"


def test_log_only_allows_public_names_on_443_only():
    assert not decide("ok.example.com", 22, [], is_log_only=True).is_allowed
    assert not decide("evil.example.com", 443, [], is_log_only=True).is_allowed


def test_log_only_allows_public_ip_on_443():
    assert decide("93.184.216.34", 443, [], is_log_only=True).is_allowed
    assert not decide("10.0.0.5", 443, [], is_log_only=True).is_allowed


@pytest.mark.parametrize("request_head, expected", [
    (b"CONNECT claude.ai:443 HTTP/1.1\r\n\r\n", ("claude.ai", 443)),
    (b"CONNECT [2001:db8::1]:22 HTTP/1.1\r\n\r\n", ("2001:db8::1", 22)),
    (b"GET http://a/ HTTP/1.1\r\n\r\n", None),
    (b"CONNECT :443 HTTP/1.1\r\n\r\n", None),
    (b"CONNECT a@b:443 HTTP/1.1\r\n\r\n", None),
    (b"CONNECT a:0 HTTP/1.1\r\n\r\n", None),
    (b"CONNECT a:65536 HTTP/1.1\r\n\r\n", None),
    (b"CONNECT 2001:db8::1:22 HTTP/1.1\r\n\r\n", None),
])
def test_parse_connect_request(request_head, expected):
    assert net.parse_connect_request(request_head) == expected


def run_proxy_session(tmp_path, monkeypatch, request_head, allowed_domains="ok.example.com\n"):
    """Send request_head through handle_client; return the client socket, upstream calls and thread."""
    (tmp_path / "allowed-domains").write_text(allowed_domains)
    monkeypatch.setattr(net, "resolve_addresses", lambda name: ["93.184.216.34"])
    client, proxy_side = socket.socketpair()
    upstream_proxy_side, upstream_far_side = socket.socketpair()
    upstream_calls = []

    def echo_upstream():
        while chunk := upstream_far_side.recv(1024):
            upstream_far_side.sendall(chunk)
        upstream_far_side.close()

    def open_upstream(address, port):
        upstream_calls.append((address, port))
        return upstream_proxy_side

    threading.Thread(target=echo_upstream, daemon=True).start()
    handler = threading.Thread(
        target=net.handle_client, args=(proxy_side, tmp_path, False, open_upstream), daemon=True
    )
    handler.start()
    client.settimeout(5)
    client.sendall(request_head)
    return client, upstream_calls, handler


def test_handle_client_relays_for_listed_host_and_logs(tmp_path, monkeypatch):
    client, upstream_calls, handler = run_proxy_session(
        tmp_path, monkeypatch, b"CONNECT ok.example.com:443 HTTP/1.1\r\n\r\n"
    )
    established = b"HTTP/1.1 200 Connection established\r\n\r\n"
    assert client.recv(len(established)) == established
    client.sendall(b"ping")
    assert client.recv(4) == b"ping"
    client.shutdown(socket.SHUT_WR)
    handler.join(5)
    assert upstream_calls == [("93.184.216.34", 443)]
    assert "allowed ok.example.com:443" in (tmp_path / "network.log").read_text()


def client_hello(server_name: str) -> bytes:
    """The first TLS record a real client sends to server_name."""
    outgoing = ssl.MemoryBIO()
    tls = ssl.create_default_context().wrap_bio(ssl.MemoryBIO(), outgoing, server_hostname=server_name)
    with contextlib.suppress(ssl.SSLWantReadError):
        tls.do_handshake()
    return outgoing.read()


@pytest.mark.parametrize("server_name,passes", [("ok.example.com", True), ("other.example.org", False)])
def test_tls_must_name_the_connect_host_as_its_server(tmp_path, monkeypatch, server_name, passes):
    client, _, handler = run_proxy_session(
        tmp_path, monkeypatch, b"CONNECT ok.example.com:443 HTTP/1.1\r\n\r\n"
    )
    client.recv(len(b"HTTP/1.1 200 Connection established\r\n\r\n"))
    hello = client_hello(server_name)
    client.sendall(hello)
    echoed = b""
    while len(echoed) < len(hello) and (chunk := client.recv(65536)):
        echoed += chunk
    assert (echoed == hello) is passes
    client.close()
    handler.join(5)
    log = (tmp_path / "network.log").read_text()
    assert ("TLS server name other.example.org does not match" in log) is not passes


def test_handle_client_refuses_unlisted(tmp_path, monkeypatch):
    client, upstream_calls, handler = run_proxy_session(
        tmp_path, monkeypatch, b"CONNECT other.example.com:443 HTTP/1.1\r\n\r\n"
    )
    assert client.recv(1024).startswith(b"HTTP/1.1 403")
    handler.join(5)
    assert upstream_calls == []
    assert "refused other.example.com:443" in (tmp_path / "network.log").read_text()


def test_handle_client_rejects_plain_get(tmp_path, monkeypatch):
    client, upstream_calls, handler = run_proxy_session(
        tmp_path, monkeypatch, b"GET http://ok.example.com/ HTTP/1.1\r\n\r\n"
    )
    assert client.recv(1024).startswith(b"HTTP/1.1 405")
    handler.join(5)
    assert upstream_calls == []


def test_handle_client_logs_malformed_connect(tmp_path, monkeypatch):
    client, upstream_calls, handler = run_proxy_session(
        tmp_path, monkeypatch, b"CONNECT a@b:443 HTTP/1.1\r\n\r\n"
    )
    assert client.recv(1024).startswith(b"HTTP/1.1 403")
    handler.join(5)
    assert upstream_calls == []
    assert "refused -:0 malformed request" in (tmp_path / "network.log").read_text()


def test_head_that_trickles_in_is_cut_off_after_one_deadline(monkeypatch):
    monkeypatch.setattr(net, "TIMEOUT_SECONDS", 0.5)
    client, proxy_side = socket.socketpair()

    def trickle():
        for _ in range(40):
            try:
                client.sendall(b"x")
            except OSError:
                return
            time.sleep(0.1)

    threading.Thread(target=trickle, daemon=True).start()
    started = time.monotonic()
    assert net.read_request_head(proxy_side) is None
    assert time.monotonic() - started < 2
    client.close()
    proxy_side.close()


def test_name_lookup_that_hangs_gives_no_addresses(monkeypatch):
    monkeypatch.setattr(net, "TIMEOUT_SECONDS", 0.2)
    release_lookup = threading.Event()

    def hanging_getaddrinfo(*args, **kwargs):
        release_lookup.wait(10)
        return []

    monkeypatch.setattr(net.socket, "getaddrinfo", hanging_getaddrinfo)
    try:
        assert net.resolve_addresses("slow.example.com") == []
    finally:
        release_lookup.set()


def test_lookups_over_the_limit_fail_fast_and_free_their_slot(monkeypatch):
    monkeypatch.setattr(net, "TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(net, "lookup_slots", threading.BoundedSemaphore(1))
    release_lookup = threading.Event()
    lookup_calls = []

    def hanging_getaddrinfo(*args, **kwargs):
        lookup_calls.append(args)
        release_lookup.wait(10)
        return []

    monkeypatch.setattr(net.socket, "getaddrinfo", hanging_getaddrinfo)
    try:
        assert net.resolve_addresses("slow.example.com") == []
        started = time.monotonic()
        assert net.resolve_addresses("other.example.com") == []
        assert time.monotonic() - started < 0.1
        assert len(lookup_calls) == 1
    finally:
        release_lookup.set()
    assert net.lookup_slots.acquire(timeout=5)


def test_client_gets_503_and_slot_back_when_its_thread_cannot_start(tmp_path, monkeypatch):
    class ThreadThatCannotStart:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(net.threading, "Thread", ThreadThatCannotStart)
    client, proxy_side = socket.socketpair()
    client.settimeout(5)
    client_slots = threading.BoundedSemaphore(1)
    net.start_client_thread(proxy_side, tmp_path, False, client_slots)
    assert client.recv(1024).startswith(b"HTTP/1.1 503")
    assert client_slots.acquire(blocking=False)
    assert "cannot start thread" in (tmp_path / "network.log").read_text()
    client.close()


def test_refusal_is_still_sent_when_the_log_cannot_be_written(tmp_path):
    (tmp_path / "network.log").mkdir()
    client, proxy_side = socket.socketpair()
    client.settimeout(5)
    net.start_client_thread(proxy_side, tmp_path, False, threading.Semaphore(0))
    assert client.recv(1024).startswith(b"HTTP/1.1 503")
    client.close()


def test_client_over_the_thread_limit_gets_503(tmp_path):
    client, proxy_side = socket.socketpair()
    client.settimeout(5)
    no_free_slots = threading.Semaphore(0)
    net.start_client_thread(proxy_side, tmp_path, False, no_free_slots)
    assert client.recv(1024).startswith(b"HTTP/1.1 503")
    assert "too many connections" in (tmp_path / "network.log").read_text()
    client.close()


def test_route_link():
    patterns = ["claude.ai", "*.anthropic.com"]
    route = net.LinkRoute
    assert net.route_link("https://claude.ai/login", patterns) == route("host-browser", None)
    login_with_callback = "https://claude.ai/o?redirect_uri=http%3A%2F%2Flocalhost%3A54545%2Fcallback"
    assert net.route_link(login_with_callback, patterns) == route("host-browser", 54545)
    assert net.route_link("http://claude.ai/", patterns) == route("sandbox-browser", None)
    assert net.route_link("http://localhost:3000/", patterns) == route("sandbox-browser", None)
    lookalike = "https://evil.example/?redirect_uri=http://localhost:54545/cb"
    assert net.route_link(lookalike, patterns) == route("sandbox-browser", None)


@pytest.mark.parametrize("url, destination", [
    ("https://evil.com\\@claude.ai/?d=secret", "sandbox-browser"),
    ("https://evil.com\\.claude.ai/", "sandbox-browser"),
    ("https://claude.ai\\@evil.com/", "sandbox-browser"),
    ("https://claude.ai@evil.com/", "sandbox-browser"),
    ("https://evil.com@claude.ai/", "sandbox-browser"),
    ("https://claude.ai%2f@evil.com/", "sandbox-browser"),
    ("https://claude.ai%2fevil.com/", "sandbox-browser"),
    ("https://claude.ai\t.evil.com/", "sandbox-browser"),
    ("https://claude.ai\x00@evil.com/", "sandbox-browser"),
    ("https://cl\u0430ude.ai/", "sandbox-browser"),
    ("https://CLAUDE.AI/login", "host-browser"),
    ("HTTPS://claude.ai:443/login?next=/a@b", "host-browser"),
    ("https://claude.ai", "host-browser"),
])
def test_route_link_trusts_only_a_plain_authority(url, destination):
    """The host browser gets a link only if every parser, a browser's too, sees the listed host."""
    assert net.route_link(url, ["claude.ai"]).destination == destination


@pytest.mark.parametrize("url, expected_port", [
    ("http://localhost:5000@evil.com/cb", None),
    ("http://localhost.evil.com:5000/cb", None),
    ("http://localhost:80/cb", None),
    ("http://localhost:70000/cb", None),
    ("https://localhost:5000/cb", None),
    ("http://[::1]:5000/cb", 5000),
])
def test_find_callback_port_rejects_lookalikes(url, expected_port):
    assert net.find_callback_port(f"https://claude.ai/o?redirect_uri={url}") == expected_port


def test_route_link_command_prints_decision_and_logs_host_only(tmp_path, capsys):
    (tmp_path / "link-domains").write_text("claude.ai\n")
    url = "https://claude.ai/o?code=SECRET&redirect_uri=http%3A%2F%2Flocalhost%3A54545%2Fcb"
    net.main(["route-link", str(tmp_path), url])
    assert capsys.readouterr().out.strip() == "host 54545"
    log_text = (tmp_path / "network.log").read_text()
    assert "claude.ai" in log_text
    assert "SECRET" not in log_text


def test_route_link_command_logs_dash_for_a_host_with_control_characters(tmp_path, capsys):
    (tmp_path / "link-domains").write_text("claude.ai\n")
    net.main(["route-link", str(tmp_path), "https://claude\x0b.ai/"])
    assert capsys.readouterr().out.strip() == "sandbox -"
    log_text = (tmp_path / "network.log").read_text()
    assert "\x0b" not in log_text
    assert " link-sandbox -:0 " in log_text


def test_route_link_command_ignores_ip_addresses_in_link_domains(tmp_path, capsys):
    (tmp_path / "link-domains").write_text("203.0.113.7\n")
    net.main(["route-link", str(tmp_path), "https://203.0.113.7/"])
    assert capsys.readouterr().out.strip() == "sandbox -"


def find_free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def start_forwarder(tmp_path, listen_port, extra_env=None, seconds=5):
    environment = {**os.environ, **(extra_env or {})}
    command = [sys.executable, "-I", str(SCRIPT), "forward-callback", str(tmp_path), str(os.getpid()),
               str(listen_port), "--seconds", str(seconds)]
    return subprocess.Popen(command, env=environment)


def connect_when_listening(port):
    for _ in range(100):
        try:
            return socket.create_connection(("127.0.0.1", port), timeout=5)
        except OSError:
            time.sleep(0.05)
    raise AssertionError("forwarder never listened")


def can_open_owner_of_own_network_namespace() -> bool:
    """False inside a sandbox that shares the host network: its owner is out of reach there."""
    if sys.platform != "linux":
        return False
    import fcntl

    network_namespace = os.open("/proc/self/ns/net", os.O_RDONLY)
    try:
        os.close(fcntl.ioctl(network_namespace, net.NS_GET_USERNS))
        return True
    except OSError:
        return False
    finally:
        os.close(network_namespace)


@pytest.mark.skipif(not can_open_owner_of_own_network_namespace(), reason="network namespace owner out of reach")
def test_forwarder_passes_callback_into_the_sandbox(tmp_path):
    fake_bin = tmp_path / "fake-nsenter-bin"
    fake_bin.mkdir()
    fake_nsenter = fake_bin / "nsenter"
    fake_nsenter.write_text(
        '#!/bin/sh\necho "$@" >> "$FAKE_NSENTER_LOG"\nexec socat STDIO TCP:127.0.0.1:$FAKE_INSIDE_PORT\n'
    )
    fake_nsenter.chmod(0o755)
    inside_server = socket.create_server(("127.0.0.1", 0))
    inside_port = inside_server.getsockname()[1]

    def echo_once():
        connection, _ = inside_server.accept()
        with connection:
            connection.sendall(connection.recv(100))

    threading.Thread(target=echo_once, daemon=True).start()
    listen_port = find_free_port()
    nsenter_log = tmp_path / "nsenter.log"
    forwarder = start_forwarder(tmp_path, listen_port, {
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "FAKE_NSENTER_LOG": str(nsenter_log),
        "FAKE_INSIDE_PORT": str(inside_port),
    })
    try:
        with connect_when_listening(listen_port) as client:
            client.sendall(b"ping")
            assert client.recv(100) == b"ping"
    finally:
        forwarder.terminate()
        forwarder.wait()
        inside_server.close()
    logged_arguments = nsenter_log.read_text()
    assert "--net=/proc/self/fd/" in logged_arguments
    assert "--preserve-credentials" in logged_arguments
    assert f"TCP:127.0.0.1:{listen_port}" in logged_arguments


def bwrap_can_disable_user_namespaces() -> bool:
    command = ["bwrap", "--unshare-all", "--unshare-user", "--disable-userns", "--ro-bind", "/", "/", "true"]
    try:
        return subprocess.run(command, capture_output=True, timeout=10, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@pytest.mark.skipif(not bwrap_can_disable_user_namespaces(), reason="needs bwrap with user namespaces")
@pytest.mark.parametrize("user_namespace_flags", [[], ["--disable-userns"]])
def test_forwarder_reaches_a_server_in_a_real_sandbox(tmp_path, user_namespace_flags):
    port = find_free_port()
    listening_marker = tmp_path / "listening"
    echo_server = (
        "import pathlib, socket\n"
        f"server = socket.create_server(('127.0.0.1', {port}))\n"
        f"pathlib.Path({str(listening_marker)!r}).touch()\n"
        "connection, _ = server.accept()\n"
        "connection.sendall(connection.recv(100))\n"
    )
    info_path = tmp_path / "bwrap-info.json"
    with open(info_path, "w") as info_file:
        sandbox = subprocess.Popen(
            ["bwrap", "--info-fd", str(info_file.fileno()), "--unshare-all", "--unshare-user",
             *user_namespace_flags, "--die-with-parent", "--ro-bind", "/", "/",
             "--bind", str(tmp_path), str(tmp_path), sys.executable, "-I", "-c", echo_server],
            pass_fds=(info_file.fileno(),),
        )
    forwarder = None
    try:
        for _ in range(100):
            if listening_marker.exists():
                break
            time.sleep(0.05)
        sandbox_pid = json.loads(info_path.read_text())["child-pid"]
        forwarder = subprocess.Popen([sys.executable, "-I", str(SCRIPT), "forward-callback", str(tmp_path),
                                      str(sandbox_pid), str(port), "--seconds", "10"])
        with connect_when_listening(port) as client:
            client.sendall(b"ping")
            assert client.recv(100) == b"ping"
    finally:
        for process in (forwarder, sandbox):
            if process is not None:
                process.terminate()
                process.wait()


def test_forwarder_refuses_busy_port(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as busy_ipv4:
        busy_port = busy_ipv4.getsockname()[1]
        busy_ipv6 = socket.socket(socket.AF_INET6)
        try:
            busy_ipv6.bind(("::1", busy_port))
            busy_ipv6.listen()
        except OSError:
            pass
        try:
            forwarder = start_forwarder(tmp_path, busy_port)
            assert forwarder.wait(timeout=10) == 1
        finally:
            busy_ipv6.close()
    assert "port busy" in (tmp_path / "network.log").read_text()


def test_new_forwarder_replaces_the_old_one(tmp_path):
    first = start_forwarder(tmp_path, find_free_port(), seconds=30)
    second = None
    try:
        first_port = int(first.args[-3])
        connect_when_listening(first_port).close()
        second = start_forwarder(tmp_path, find_free_port(), seconds=30)
        assert first.wait(timeout=10) is not None
        pid_file = tmp_path / ".callback-forwarder.pid"
        for _ in range(100):
            if pid_file.read_text() == str(second.pid):
                break
            time.sleep(0.05)
        assert pid_file.read_text() == str(second.pid)
    finally:
        for forwarder in (first, second):
            if forwarder is not None:
                forwarder.terminate()
                forwarder.wait()


def test_finished_but_unreaped_process_counts_as_gone():
    child = subprocess.Popen(["true"])
    try:
        for _ in range(100):
            if not net.is_process_running(child.pid):
                break
            time.sleep(0.05)
        assert not net.is_process_running(child.pid)
        assert Path(f"/proc/{child.pid}").exists()
    finally:
        child.wait()


def test_listening_still_works_when_ipv6_is_not_available(monkeypatch):
    real_socket = socket.socket

    def socket_without_ipv6(family=socket.AF_INET, *args, **kwargs):
        if family == socket.AF_INET6:
            raise OSError("IPv6 is disabled")
        return real_socket(family, *args, **kwargs)

    monkeypatch.setattr(net.socket, "socket", socket_without_ipv6)
    listeners = net.listen_on_loopback(find_free_port())
    assert [listener.family for listener in listeners] == [socket.AF_INET]
    for listener in listeners:
        listener.close()


def test_forwarder_survives_a_missing_nsenter(tmp_path):
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    listen_port = find_free_port()
    forwarder = start_forwarder(tmp_path, listen_port, {"PATH": str(empty_bin)}, seconds=3)
    try:
        for _ in range(2):
            with connect_when_listening(listen_port) as client:
                assert client.recv(10) == b""
        assert forwarder.poll() is None
    finally:
        forwarder.terminate()
        forwarder.wait()
    assert "forward failed" in (tmp_path / "network.log").read_text()


def test_forwarder_keeps_serving_when_the_log_cannot_be_written(tmp_path):
    (tmp_path / "network.log").mkdir()
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    listen_port = find_free_port()
    forwarder = start_forwarder(tmp_path, listen_port, {"PATH": str(empty_bin)}, seconds=3)
    try:
        for _ in range(2):
            with connect_when_listening(listen_port) as client:
                assert client.recv(10) == b""
        assert forwarder.poll() is None
    finally:
        forwarder.terminate()
        forwarder.wait()


@pytest.mark.parametrize("port", ["0", "80"])
def test_forwarder_port_must_be_unprivileged(tmp_path, port):
    with pytest.raises(SystemExit):
        net.main(["forward-callback", str(tmp_path), str(os.getpid()), port])
