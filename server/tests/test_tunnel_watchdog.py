"""tunnel_watchdog — 연결 상태(/ready) 기반 판정, Tunnel not found, 인터넷 끊김 대기, 간격 늘리기.

진짜 cloudflared·`fsh`는 부르지 않는다. 상태 주소는 이 프로세스가 루프백에 띄운 가짜 HTTP 서버다.
로그 예시는 2026-12-03 M1·M5 장애 로그(cloudflared 2026.9~10)의 실제 문구다.
"""
from __future__ import annotations

import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

import tunnel_watchdog as tw

QUICK_START = (
    "2026-12-03T03:22:55Z INF Requesting new quick Tunnel on trycloudflare.com...\n"
    "2026-12-03T03:22:57Z INF |  https://sample-quick-tunnel-name.trycloudflare.com  |\n"
    "2026-12-03T03:22:58Z INF Starting metrics server on 127.0.0.1:20242/metrics\n"
)
NAMED_START = (
    "2026-12-03T03:22:58Z INF Starting tunnel tunnelID=00000000-0000-0000-0000-000000000000\n"
    "2026-12-03T03:22:58Z INF Starting metrics server on 127.0.0.1:20243/metrics\n"
)
NOT_FOUND = (
    '2026-12-03T03:09:08Z ERR Register tunnel error from server side error="Unauthorized: '
    'Tunnel not found" connIndex=0 event=0 ip=198.41.192.227\n'
)
DIAL_FAIL = (
    '2026-12-03T00:18:41Z ERR Failed to dial a quic connection error="failed to dial to edge '
    'with quic: timeout: no recent network activity" connIndex=0 event=0 ip=198.41.200.43\n'
)


# ── 로그 읽기 ────────────────────────────────────────────────────────────────


def test_parse_log_reads_metrics_quick_and_events():
    info = tw.parse_log(QUICK_START + NOT_FOUND + DIAL_FAIL * 2)
    assert info.metrics_addr == "127.0.0.1:20242"
    assert info.quick is True
    assert info.not_found == 1
    assert info.failures == 2


def test_parse_log_named_tunnel_is_not_quick():
    info = tw.parse_log(NAMED_START + NOT_FOUND)
    assert info.quick is False
    assert info.metrics_addr == "127.0.0.1:20243"


@pytest.mark.parametrize("addr", [
    "10.0.0.5:20241", "example.com:20241", "127.0.0.1", "127.0.0.1:abc", "127.0.0.1:0",
    "127.0.0.1:70000",
])
def test_metrics_addr_must_be_loopback(addr):
    assert tw.safe_metrics_addr(addr) is None
    assert tw.parse_log(f"INF Starting metrics server on {addr}/metrics\n").metrics_addr is None


def test_logtail_prime_ignores_old_events_but_learns_tunnel(tmp_path: Path):
    log = tmp_path / "cloudflared.log"
    log.write_text(QUICK_START + NOT_FOUND * 5)
    tail = tw.LogTail(log)
    tail.prime()
    assert tail.metrics_addr == "127.0.0.1:20242" and tail.quick
    info, reset = tail.poll()
    assert (info.not_found, reset) == (0, False)
    with log.open("a") as f:
        f.write(NOT_FOUND)
    info, reset = tail.poll()
    assert (info.not_found, reset) == (1, False)


def test_logtail_detects_truncate_and_rewrite(tmp_path: Path):
    log = tmp_path / "cloudflared.log"
    log.write_text(QUICK_START + DIAL_FAIL * 3)
    tail = tw.LogTail(log)
    tail.prime()
    # `fsh tunnel restart`: `: >` 로 비우고 새 터널이 더 길게 써도(크기가 안 줄어 보여도) 새로 읽는다
    log.write_text(NAMED_START.replace("20243", "20244") + DIAL_FAIL * 10)
    info, reset = tail.poll()
    assert reset is True
    assert tail.metrics_addr == "127.0.0.1:20244"
    assert tail.quick is False
    assert info.failures == 10
    # 새 로그를 계속 이어 읽는다 — 다시 "새 로그"로 보면 끊긴 시간이 매번 초기화된다
    with log.open("a") as f:
        f.write(DIAL_FAIL)
    info, reset = tail.poll()
    assert (reset, info.failures) == (False, 1)
    info, reset = tail.poll()
    assert (reset, info.failures) == (False, 0)


def test_logtail_long_log_is_stable_across_polls(tmp_path: Path):
    log = tmp_path / "cloudflared.log"
    log.write_text(QUICK_START + DIAL_FAIL * 20)  # 머리 비교 길이(256B)보다 길다
    tail = tw.LogTail(log)
    tail.prime()
    for _ in range(3):
        with log.open("a") as f:
            f.write(DIAL_FAIL)
        info, reset = tail.poll()
        assert (reset, info.failures) == (False, 1)
    assert tail.metrics_addr == "127.0.0.1:20242"


def test_logtail_missing_file(tmp_path: Path):
    tail = tw.LogTail(tmp_path / "none.log")
    tail.prime()
    info, reset = tail.poll()
    assert tail.metrics_addr is None and info.failures == 0 and reset is False


# ── /ready ──────────────────────────────────────────────────────────────────


class _Ready:
    def __init__(self, status: int, body: bytes):
        self.status, self.body = status, body
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(outer.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(outer.body)

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.addr = f"127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def ready_server():
    servers = []

    def make(status, payload):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        s = _Ready(status, body)
        servers.append(s)
        return s.addr

    yield make
    for s in servers:
        s.close()


def test_probe_ready_up_and_down(ready_server):
    up = ready_server(200, {"status": 200, "readyConnections": 1, "connectorId": "x"})
    down = ready_server(503, {"status": 503, "readyConnections": 0, "connectorId": "x"})
    assert tw.probe_ready(up) == 1
    assert tw.probe_ready(down) == 0


@pytest.mark.parametrize("payload", [b"not json", {"readyConnections": "1"}, {"readyConnections": -1},
                                     {"readyConnections": True}, {}])
def test_probe_ready_bad_body_is_unknown(ready_server, payload):
    assert tw.probe_ready(ready_server(200, payload)) is None


def test_probe_ready_unreachable_or_unsafe():
    assert tw.probe_ready(None) is None
    assert tw.probe_ready("127.0.0.1:1", timeout=0.5) is None
    assert tw.probe_ready("192.0.2.1:20241", timeout=0.5) is None


# ── 판정 ────────────────────────────────────────────────────────────────────


def _watch(**kw):
    base = dict(not_ready_sec=300, backoff_base=120, backoff_max=1800, window_sec=90, threshold=4)
    base.update(kw)
    return tw.Watch(**base)


NONE = tw.LogInfo()
UP = lambda: True  # noqa: E731
DOWN = lambda: False  # noqa: E731


def test_short_disconnect_does_not_restart():
    w = _watch()
    w.observe(0, NONE, True, 0)
    w.observe(299, NONE, True, 0)
    assert w.decide(299, UP).action == "none"
    w.observe(310, NONE, True, 1)  # 회복
    w.observe(700, NONE, True, 0)
    assert w.decide(700, UP).action == "none"


def test_long_disconnect_restarts():
    w = _watch()
    w.observe(0, NONE, True, 0)
    w.observe(300, NONE, True, 0)
    assert w.decide(300, UP) == tw.Decision("restart", "not_ready")


def test_tunnel_not_found_restarts_quick_tunnel_immediately():
    w = _watch()
    w.observe(0, tw.LogInfo(not_found=1), True, 0)
    assert w.decide(0, UP) == tw.Decision("restart", "tunnel_not_found")


def test_named_tunnel_not_found_never_restarts():
    w = _watch()
    w.observe(0, tw.LogInfo(not_found=3), False, 0)
    w.observe(10_000, NONE, False, 0)
    assert w.named_missing
    assert w.decide(10_000, UP).action == "none"


def test_network_down_waits_instead_of_restarting():
    w = _watch()
    w.observe(0, tw.LogInfo(not_found=1), True, 0)
    assert w.decide(0, DOWN) == tw.Decision("wait", "network_down")
    assert w.decide(20, UP).action == "restart"


def test_network_probe_only_when_restart_is_wanted():
    calls = []
    w = _watch()
    w.observe(0, NONE, True, 1)
    w.decide(0, lambda: calls.append(1) or True)
    assert calls == []


def test_backoff_doubles_and_caps_then_resets_on_recovery():
    w = _watch()
    now = 0.0
    delays = []
    for _ in range(7):
        w.observe(now, tw.LogInfo(not_found=1), True, 0)
        d = w.decide(now, UP)
        assert d.action == "restart"
        w.restarted(now, d.reason)
        delays.append(w.next_allowed - now)
        # 대기 중에는 다시 재시작하지 않는다
        w.observe(now + 1, tw.LogInfo(not_found=1), True, 0)
        assert w.decide(now + 1, UP) == tw.Decision("wait", "backoff")
        now = w.next_allowed
    assert delays == [120, 240, 480, 960, 1800, 1800, 1800]
    w.observe(now, NONE, True, 1)
    assert (w.attempts, w.next_allowed) == (0, 0.0)


def test_restart_clears_previous_tunnel_observations():
    w = _watch()
    w.observe(0, tw.LogInfo(not_found=1, failures=5), True, 0)
    w.restarted(0, "tunnel_not_found")
    assert (w.not_found, w.not_ready_since, w.failure_times, w.ready) == (False, None, [], None)
    assert w.last_reason == "tunnel_not_found" and w.attempts == 1


def test_log_fallback_only_without_ready_signal():
    w = _watch()
    w.observe(0, tw.LogInfo(failures=4), True, None)
    assert w.decide(0, UP) == tw.Decision("restart", "log_failures")
    w2 = _watch()
    w2.observe(0, tw.LogInfo(failures=4), True, 1)
    assert w2.decide(0, UP).action == "none"


def test_log_fallback_window_expires():
    w = _watch()
    w.observe(0, tw.LogInfo(failures=3), True, None)
    w.observe(100, tw.LogInfo(failures=1), True, None)
    assert w.decide(100, UP).action == "none"


def test_dead_process_after_disconnect_still_restarts():
    # 연결 0을 본 뒤 상태 주소마저 응답이 없으면(cloudflared 종료) 끊긴 시간은 계속 센다
    w = _watch()
    w.observe(0, NONE, True, 0)
    w.observe(400, NONE, True, None)
    assert w.decide(400, UP) == tw.Decision("restart", "not_ready")


def test_failed_restart_is_retried_until_connected():
    # 2026-12-31: 새 터널 발급이 실패하면 상태 주소도 실패 문구도 없어 영영 다시 시도하지 않았다
    w = _watch()
    w.restarted(0, "tunnel_not_found", ok=False)
    w.observe(20, NONE, False, None, None)
    assert w.decide(20, UP) == tw.Decision("wait", "backoff")
    w.observe(120, NONE, False, None, None)
    assert w.decide(120, UP) == tw.Decision("restart", "restart_failed")
    w.restarted(120, "restart_failed", ok=False)
    assert w.next_allowed == 360
    w.observe(200, NONE, True, 1, True)  # 늦게라도 연결되면 재시도를 그만둔다
    assert w.decide(400, UP).action == "none" and w.attempts == 0


def test_process_gone_restarts_only_when_it_lasts():
    w = _watch()
    w.observe(0, NONE, True, 1, True)
    w.observe(20, NONE, True, None, False)
    assert w.decide(20, UP).action == "none"  # 사람이 재시작하는 중일 수 있다
    w.observe(40, NONE, True, None, True)
    w.observe(60, NONE, True, None, False)
    w.observe(119, NONE, True, None, False)
    assert w.decide(119, UP).action == "none"
    w.observe(120, NONE, True, None, False)
    assert w.decide(120, UP) == tw.Decision("restart", "process_gone")


def test_unknown_process_state_does_not_restart():
    w = _watch()
    for t in range(0, 1000, 20):
        w.observe(t, NONE, True, None, None)
        assert w.decide(t, UP).action == "none"


def test_network_return_skips_long_backoff_but_keeps_base_interval():
    w = _watch()
    for t in (0, 1000, 2000, 3000):
        w.restarted(t, "restart_failed", ok=False)
    assert w.next_allowed == 3960
    assert w.decide(3020, DOWN) == tw.Decision("wait", "network_down")
    assert w.decide(3040, UP) == tw.Decision("wait", "backoff")
    assert w.decide(3120, UP).action == "restart"


@pytest.mark.parametrize("mode,wanted", [
    (None, True), ("all\n", True), ("", True), ("localhost\n", False), ("lan", False), ("tailscale", False)])
def test_narrowed_scope_is_never_reopened(tmp_path: Path, mode, wanted):
    p = tmp_path / "network_mode"
    if mode is not None:
        p.write_text(mode)
    assert tw.tunnel_wanted(p) is wanted


@pytest.mark.parametrize("rcs,expected", [([0], True), ([1], False), ([2], None)])
def test_process_probe_maps_pgrep_result(monkeypatch, rcs, expected):
    monkeypatch.setattr(tw, "_vt_getenv", lambda k, d="": {"VT_PORT": "7777"}.get(k, d))
    monkeypatch.setattr(tw.subprocess, "run",
                        lambda *a, **k: type("R", (), {"returncode": rcs[0]})())
    assert tw.tunnel_process_alive() is expected


def test_process_probe_without_pgrep_is_unknown(monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError("pgrep")

    monkeypatch.setattr(tw.subprocess, "run", boom)
    assert tw.tunnel_process_alive() is None


def test_tunnel_patterns_ignore_other_projects():
    def hit(patterns, cmd):
        return any(subprocess.run(["grep", "-Eq", "--", p], input=cmd, text=True).returncode == 0
                   for p in patterns)

    anon = "cloudflared tunnel --url http://localhost:7777"
    other = "cloudflared tunnel run other-app"
    mine = "/opt/homebrew/bin/cloudflared tunnel run my.tunnel"
    p = tw.tunnel_patterns("7777", "", "")
    assert hit(p, anon) and not hit(p, other) and not hit(p, anon + "7")
    p = tw.tunnel_patterns("7777", "my.tunnel", "host.example")
    assert hit(p, mine) and hit(p, anon) and not hit(p, other)
    assert not hit(p, "cloudflared tunnel run myxtunnel")
    assert hit(tw.tunnel_patterns("7777", "", "host.example"), "cloudflared tunnel run --token x")


def test_publisher_retries_unpublished_address():
    pub = tw.Publisher()
    url = "https://a-b.trycloudflare.com"
    assert not pub.due(0, url, "", True)
    assert not pub.due(599, url, "", True)
    assert not pub.due(600, url, "", False)  # 연결이 없으면 미룬다
    assert pub.due(620, url, "", True)
    assert not pub.due(640, url, "", True)
    assert pub.due(620 + 1200, url, "", True)
    assert not pub.due(9000, url, url, True)  # 게시됨
    assert not pub.due(9000, "", "", True)


# ── 상태 파일·요약 ──────────────────────────────────────────────────────────


def test_state_roundtrip_is_private(tmp_path: Path):
    w = _watch()
    w.observe(100, NONE, True, 0)
    p = tmp_path / "tunnel-watchdog.json"
    tw.write_state(w, 150, "network_down", path=p)
    assert (p.stat().st_mode & 0o777) == 0o600
    st = tw.read_state(p)
    assert st["notReadySince"] == 100 and st["wait"] == "network_down" and st["ready"] == 0


def test_read_state_tolerates_garbage(tmp_path: Path):
    p = tmp_path / "s.json"
    p.write_text("[1,2")
    assert tw.read_state(p) == {}
    p.write_text("[1,2]")
    assert tw.read_state(p) == {}


def test_summary_up(tmp_path: Path, ready_server):
    addr = ready_server(200, {"readyConnections": 2})
    log = tmp_path / "cloudflared.log"
    log.write_text(QUICK_START.replace("127.0.0.1:20242", addr))
    assert tw.summary(log_path=log, state_path=tmp_path / "none.json") == ["READY 2"]


def test_summary_down_with_state(tmp_path: Path, ready_server):
    addr = ready_server(503, {"readyConnections": 0})
    log = tmp_path / "cloudflared.log"
    log.write_text(QUICK_START.replace("127.0.0.1:20242", addr))
    state = tmp_path / "s.json"
    state.write_text(json.dumps({"notReadySince": 1000, "wait": "network_down"}))
    assert tw.summary(now=1600, log_path=log, state_path=state) == [
        "READY 0", "DOWN 600", "WAIT network_down"]


def test_summary_unknown_without_metrics(tmp_path: Path):
    log = tmp_path / "cloudflared.log"
    log.write_text("nothing here\n")
    assert tw.summary(log_path=log, state_path=tmp_path / "s.json") == ["READY unknown"]


def test_restart_command_points_at_existing_cli():
    # 2026-09-10 `bin/vt`가 지워진 뒤에도 그 경로를 불러 재시작이 늘 실패했다
    assert tw.FSH_BIN.name == "fsh"
    assert tw.FSH_BIN.is_file()


def test_restart_marks_child_so_fsh_does_not_spawn_another_watchdog(monkeypatch):
    seen = {}

    class R:
        returncode = 0
        stderr = ""

    def fake_run(cmd, **kw):
        seen["cmd"], seen["env"], seen["timeout"] = cmd, kw.get("env") or {}, kw.get("timeout")
        return R()

    monkeypatch.setattr(tw.subprocess, "run", fake_run)
    assert tw._restart_tunnel("not_ready") is True
    assert seen["cmd"][1:] == ["tunnel", "restart"]
    assert seen["env"].get("VT_TUNNEL_WATCHDOG_CHILD") == "1"
    assert seen["timeout"] >= 180


def test_restart_failure_is_reported(monkeypatch):
    def boom(cmd, **kw):
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(tw.subprocess, "run", boom)
    assert tw._restart_tunnel("not_ready") is False
