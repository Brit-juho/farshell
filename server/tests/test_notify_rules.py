"""푸시 알림 규칙(notify_rules) — 종류(승인 대기·작업 완료·접근 요청) × 규칙(끔·보고 있으면 생략·항상·연결 있으면 생략).

지키는 것:
  - 기본(키 없음·모르는 값·읽기 실패)은 켜짐 · 「보고 있는 세션이면 생략」.
  - 「보고 있다」 = 보이는 채 · 초점 · 그 세션 · 최근 180초 입력(waiting_push presence). 숨은 연결은 막지 않는다.
  - 「연결된 화면이 있으면 생략」은 예전 동작 — 승인 대기·작업 완료는 `/ws-notify`, 접근 요청은 `/ws-workspace` 연결.
  - 끄면 아무것도 안 보낸다. 본문에 세션 이름이 없다.
"""

from __future__ import annotations

import asyncio

import pytest

import agent_status
import deps
import notify_rules
import waiting_push
from agent_status import WAITING
from routes import pty as pty_routes

KINDS = notify_rules.KINDS


@pytest.fixture(autouse=True)
def _reset():
    agent_status._state.clear()
    waiting_push._reset_for_tests()
    deps.notify_clients.clear()
    yield
    agent_status._state.clear()
    waiting_push._reset_for_tests()
    deps.notify_clients.clear()


def _settings(monkeypatch, values: dict):
    monkeypatch.setattr("workspace.load", lambda: {"settings": dict(values)})


def _rule(monkeypatch, kind: str, mode: str):
    """mode: off · watching · never · connected."""
    if mode == "off":
        _settings(monkeypatch, {f"notify.{kind}Push": False})
    else:
        _settings(monkeypatch, {f"notify.{kind}Push": True, f"notify.{kind}Skip": mode})


def _watch(session: str, key: int = 1, *, hidden=False, focused=True, idle_ms=500):
    waiting_push.note_presence(key, {"type": "visibility", "hidden": hidden, "focused": focused,
                                     "session": session, "idle_ms": idle_ms})


@pytest.fixture
def pushed(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr("push.available", lambda: True)
    monkeypatch.setattr("push.send", lambda title, body="", url="/", **kw: calls.append((title, body, kw)) or
                        {"ok": True, "sent": 1, "expired": 0})
    return calls


# --- 정규화 -----------------------------------------------------------------------


# 기존 셋은 보고 있으면 생략, 예전에 조건 없이 항상 보내던 새 셋(위임·큐·ntfy)은 항상 보냄이 기본 — 알림을 잃지 않게.
EXPECTED_DEFAULT = {"waiting": "watching", "done": "watching", "access": "watching",
                    "delegate": "never", "queue": "never", "external": "never"}


def test_kinds_are_the_six_known():
    assert set(KINDS) == set(EXPECTED_DEFAULT)


@pytest.mark.parametrize("kind", KINDS)
def test_defaults_are_on_and_per_kind_skip(kind):
    want = {"enabled": True, "skip": EXPECTED_DEFAULT[kind]}
    assert notify_rules.normalize(kind, {}) == want
    assert notify_rules.normalize(kind, None) == want


@pytest.mark.parametrize("kind", KINDS)
def test_bad_values_fall_back_to_sending(kind):
    got = notify_rules.normalize(kind, {f"notify.{kind}Push": "no", f"notify.{kind}Skip": "sometimes"})
    assert got == {"enabled": True, "skip": EXPECTED_DEFAULT[kind]}   # 명시적 false만 끈다, 모르는 조건은 기본


def test_read_failure_uses_defaults(monkeypatch):
    def boom():
        raise OSError("disk")
    monkeypatch.setattr("workspace.load", boom)
    assert notify_rules.read("done") == {"enabled": True, "skip": "watching"}
    assert notify_rules.read("external") == {"enabled": True, "skip": "never"}


def test_unknown_kind_is_rejected():
    with pytest.raises(ValueError):
        notify_rules.normalize("other", {})


# --- decide: 종류 × 규칙 ------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_off_never_sends(kind, monkeypatch):
    _rule(monkeypatch, kind, "off")
    assert notify_rules.decide(kind, sessions=["dev"], connected=lambda: False) == (False, "off")


@pytest.mark.parametrize("kind", KINDS)
def test_watching_skips_only_when_that_session_is_watched(kind, monkeypatch):
    _rule(monkeypatch, kind, "watching")
    assert notify_rules.decide(kind, sessions=["dev"], connected=lambda: True)[0] is True     # 연결만 있음
    _watch("other")
    assert notify_rules.decide(kind, sessions=["dev"])[0] is True                              # 다른 세션
    _watch("dev", key=2, hidden=True)
    assert notify_rules.decide(kind, sessions=["dev"])[0] is True                              # 숨은 탭
    _watch("dev", key=3, idle_ms=181_000)
    assert notify_rules.decide(kind, sessions=["dev"])[0] is True                              # 자리 비움
    _watch("dev", key=4)
    assert notify_rules.decide(kind, sessions=["dev"]) == (False, "watching")


@pytest.mark.parametrize("kind", KINDS)
def test_watching_with_unknown_session_sends(kind, monkeypatch):
    _rule(monkeypatch, kind, "watching")
    _watch("dev")
    assert notify_rules.decide(kind, sessions=[None])[0] is True


@pytest.mark.parametrize("kind", KINDS)
def test_always_sends_even_when_watched(kind, monkeypatch):
    _rule(monkeypatch, kind, "never")
    _watch("dev")
    assert notify_rules.decide(kind, sessions=["dev"], connected=lambda: True) == (True, "always")


@pytest.mark.parametrize("kind", KINDS)
def test_connected_mode_is_the_old_rule(kind, monkeypatch):
    _rule(monkeypatch, kind, "connected")
    assert notify_rules.decide(kind, sessions=["dev"], connected=lambda: True) == (False, "connected")
    _watch("dev")
    assert notify_rules.decide(kind, sessions=["dev"], connected=lambda: False)[0] is True


def test_any_session_uses_any_present_screen(monkeypatch):
    _rule(monkeypatch, "access", "watching")
    assert notify_rules.decide("access", any_session=True)[0] is True
    _watch("dev", hidden=True)
    assert notify_rules.decide("access", any_session=True)[0] is True
    _watch("whatever", key=2)
    assert notify_rules.decide("access", any_session=True) == (False, "watching_any")


def test_any_watched_ignores_stale_input():
    _watch("dev", idle_ms=200_000)
    assert waiting_push.any_watched() is False


# --- 실제 발송 지점: 승인 대기 --------------------------------------------------------


@pytest.fixture
def sync_waiting(monkeypatch):
    class SyncThread:
        def __init__(self, target, args=(), **_):
            self._t, self._a = target, args

        def start(self):
            self._t(*self._a)

    monkeypatch.setattr(waiting_push.threading, "Thread", SyncThread)
    monkeypatch.setattr("delegation.waiting_push_text", lambda s: None)
    agent_status.set_waiting_hook(waiting_push.on_enter_waiting)
    yield
    agent_status.set_waiting_hook(None)


def _enter_waiting(sid: str = "s1"):
    agent_status.on_event("prompt", {"session_id": sid, "prompt": "hi"}, session="dev")
    ent = agent_status.on_event("permission", {"session_id": sid, "tool_name": "Bash",
                                               "tool_input": {"command": "ls"}}, session="dev")
    assert ent["status"] == WAITING


@pytest.mark.parametrize("mode,watched,connected,expect", [
    ("off", False, False, 0),
    ("watching", True, False, 0),
    ("watching", False, True, 1),
    ("never", True, True, 1),
    ("connected", False, True, 0),
    ("connected", True, False, 1),
])
def test_waiting_push_follows_rule(mode, watched, connected, expect, monkeypatch, pushed, sync_waiting):
    _rule(monkeypatch, "waiting", mode)
    if watched:
        _watch("dev")
    if connected:
        deps.notify_clients.add(object())
    _enter_waiting()
    assert len(pushed) == expect


# --- 실제 발송 지점: 작업 완료 --------------------------------------------------------


class _WS:
    def __init__(self):
        self.texts = []

    async def send_text(self, t):
        self.texts.append(t)


@pytest.fixture
def done_session(monkeypatch):
    class Info:
        tmux_name = "dev"
    monkeypatch.setattr(pty_routes.session_store, "get", lambda sid: Info() if sid == "s1" else None)


@pytest.mark.parametrize("mode,watched,connected,expect", [
    ("off", False, False, 0),
    ("watching", True, True, 0),
    ("watching", False, True, 1),      # 숨은 탭 하나(연결만)는 막지 않는다
    ("never", True, True, 1),
    ("connected", False, True, 0),
    ("connected", True, False, 1),
])
def test_done_push_follows_rule(mode, watched, connected, expect, monkeypatch, pushed, done_session):
    _rule(monkeypatch, "done", mode)
    if watched:
        _watch("dev")
    ws = _WS()
    if connected:
        deps.notify_clients.add(ws)
    asyncio.run(pty_routes.on_task_complete("s1", "rm -rf /x/dev", b""))
    assert len(pushed) == expect
    if connected:
        assert len(ws.texts) == 1           # 화면 알림은 규칙과 무관하게 간다
    for title, body, _ in pushed:
        assert "dev" not in title + body and "/x" not in title + body


def test_done_push_unknown_session_sends_when_watching(monkeypatch, pushed, done_session):
    _rule(monkeypatch, "done", "watching")
    _watch("dev")
    asyncio.run(pty_routes.on_task_complete("gone", "x", b""))
    assert len(pushed) == 1


# --- 실제 발송 지점: 접근 요청 --------------------------------------------------------


def _view(agent="claude-a", target="shell"):
    return {"id": "r1", "kind": "read", "agent": {"name": agent, "id": "$1"},
            "target": {"nick": "nick", "mode": None, "name": target, "id": "$2"}}


@pytest.fixture
def quiet_events(monkeypatch):
    from routes import agent_share as share_routes
    import authz.events as authz_events

    async def nop(*a, **k):
        return None
    monkeypatch.setattr(share_routes, "_broadcast", nop)
    monkeypatch.setattr(authz_events, "emit", nop)
    return share_routes


@pytest.mark.parametrize("mode,watched,connected,expect", [
    ("off", None, False, 0),
    ("watching", "claude-a", True, 0),     # 요청한 에이전트 세션을 보고 있음
    ("watching", "shell", False, 0),       # 대상 세션을 보고 있음
    ("watching", "other", True, 1),        # 다른 세션만 보고 있음 — 연결만으로는 막지 않는다
    ("never", "claude-a", True, 1),
    ("connected", None, True, 0),
    ("connected", "claude-a", False, 1),
])
def test_access_push_follows_rule(mode, watched, connected, expect, monkeypatch, pushed, quiet_events):
    import routes.system as system_routes
    _rule(monkeypatch, "access", mode)
    if watched:
        _watch(watched)
    monkeypatch.setattr(system_routes, "_workspace_clients", {object()} if connected else set())
    asyncio.run(quiet_events.announce_view(_view(), "body"))
    assert len(pushed) == expect
    for title, body, _ in pushed:
        assert "claude-a" not in title + body and "shell" not in title + body


def test_access_without_sessions_uses_any_screen(monkeypatch, pushed, quiet_events):
    import routes.system as system_routes
    _rule(monkeypatch, "access", "watching")
    monkeypatch.setattr(system_routes, "_workspace_clients", set())
    generic = {"id": "g1", "kind": "generic", "subject": {"name": "alias"}}
    assert quiet_events.access_sessions(generic) == []
    asyncio.run(quiet_events.announce_view(generic, "b", kind="generic", legacy=False))
    assert len(pushed) == 1
    _watch("unrelated")
    asyncio.run(quiet_events.announce_view(generic, "b", kind="generic", legacy=False))
    assert len(pushed) == 1                 # 보고 있는 화면이 있으면 생략(세션 무관)


# --- 새 종류: 기본은 예전 동작(항상 보냄) ---------------------------------------------------
# 위임(delegation._push) · 큐 막힘(queue_runner._notify) · ntfy/Telegram 완료(output_watcher)는 예전에 조건 없이 보냈다.
# 키가 없으면 보고 있어도 · 연결이 있어도 보내야 한다(알림을 잃지 않게).

MODES = [
    # (mode, 보고 있는 세션, /ws-notify 연결, 기대 발송 수). mode None = 키 없음(기본).
    (None, "dev", True, 1),
    ("off", None, False, 0),
    ("watching", "dev", False, 0),
    ("watching", "other", True, 1),
    ("never", "dev", True, 1),
    ("connected", None, True, 0),
    ("connected", "dev", False, 1),
]


def _apply(monkeypatch, kind, mode, watched, connected):
    if mode is None:
        _settings(monkeypatch, {})
    else:
        _rule(monkeypatch, kind, mode)
    if watched:
        _watch(watched)
    if connected:
        deps.notify_clients.add(object())


# ntfy/Telegram — 가짜 notify 모듈 함수로 보낸 것을 센다(실제 네트워크 없음).


@pytest.fixture
def ntfy(monkeypatch):
    import notify
    sent: list[tuple] = []
    monkeypatch.setattr(notify, "is_configured", lambda: True)

    async def fake_send(title, message, priority="default", tags=""):
        sent.append((title, message))
        return True
    monkeypatch.setattr(notify, "send", fake_send)

    class Info:
        tmux_name = "dev"
    monkeypatch.setattr(deps.session_store, "get", lambda sid: Info() if sid == "s1" else None)
    return sent


@pytest.mark.parametrize("mode,watched,connected,expect", MODES)
def test_external_completion_follows_rule(mode, watched, connected, expect, monkeypatch, ntfy):
    import output_watcher
    _apply(monkeypatch, "external", mode, watched, connected)
    w = output_watcher.OutputWatcher()
    called = []

    async def cb(sid, summary, audio):
        called.append(sid)
    w.on_notify(cb)
    asyncio.run(w._send_notification("s1", "작업이 완료되었습니다. ok"))
    assert len(ntfy) == expect
    assert called == ["s1"]                  # 화면 콜백(on_task_complete)은 규칙과 무관하게 불린다


def test_external_not_configured_sends_nothing(monkeypatch, ntfy):
    import notify
    import output_watcher
    monkeypatch.setattr(notify, "is_configured", lambda: False)
    _settings(monkeypatch, {})
    asyncio.run(output_watcher.OutputWatcher()._send_notification("s1", "x"))
    assert ntfy == []


def test_external_unknown_session_sends_when_watching(monkeypatch, ntfy):
    import output_watcher
    _rule(monkeypatch, "external", "watching")
    _watch("dev")
    asyncio.run(output_watcher.OutputWatcher()._send_notification("gone", "x"))
    assert len(ntfy) == 1


def test_external_rule_does_not_touch_web_push_rule(monkeypatch, ntfy, pushed):
    """ntfy를 끄는 것과 웹 푸시 작업 완료(`done`)는 서로 따로다."""
    import output_watcher
    _settings(monkeypatch, {"notify.externalPush": False})
    asyncio.run(output_watcher.OutputWatcher()._send_notification("s1", "x"))
    assert ntfy == []
    monkeypatch.setattr(pty_routes.session_store, "get", deps.session_store.get)
    asyncio.run(pty_routes.on_task_complete("s1", "x", b""))
    assert len(pushed) == 1


# 위임 — _push가 규칙을 보고, 호출 지점은 이 맥 세션(부모·자식)만 넘긴다.


@pytest.mark.parametrize("mode,watched,connected,expect", MODES)
def test_delegate_push_follows_rule(mode, watched, connected, expect, monkeypatch, pushed):
    import delegation
    _apply(monkeypatch, "delegate", mode, watched, connected)
    delegation._push("t", "b", sessions=("dev", "child-1"))
    assert len(pushed) == expect


def test_delegate_watching_child_session_also_skips(monkeypatch, pushed):
    import delegation
    _rule(monkeypatch, "delegate", "watching")
    _watch("child-1")
    delegation._push("t", "b", sessions=("dev", "child-1"))
    assert pushed == []


def test_delegate_local_names_skip_other_macs():
    assert notify_rules.local_names({"name": "dev", "host": ""}, {"name": "s-1", "host": "m5"}, None,
                                    {"name": ""}, {"name": "kid"}) == ["dev", "kid"]


def test_delegate_stopped_call_site_passes_local_sessions(monkeypatch, pushed, tmp_path):
    """실제 호출 지점: 자식이 보고 없이 턴을 마침 → 「하위 세션이 보고 없이 멈췄습니다」."""
    import delegation
    monkeypatch.setenv("VT_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(delegation, "_flush", lambda did: None)
    monkeypatch.setattr(delegation, "_session_identity", lambda name: {"key": "c:1", "pane": "%2"})
    item = {"id": "d-9", "state": delegation.RUNNING, "child": {"key": "c:1", "name": "kid", "pane": "%2"},
            "parent": {"key": "p:1", "name": "dev", "pane": "%1"}, "outbox": []}

    def fresh():
        with delegation._locked():
            delegation._write({"items": [dict(item)], "spawns": []})
    _rule(monkeypatch, "delegate", "watching")
    _watch("dev")                            # 부모를 보고 있음 → 생략
    fresh()
    delegation.on_agent_event("kid", "done", {})
    assert pushed == []
    waiting_push._reset_for_tests()          # 아무도 안 봄 → 보냄
    fresh()
    delegation.on_agent_event("kid", "done", {})
    assert len(pushed) == 1


# 큐 막힘 — 대상 세션 · 원격(이름 없음) · 대상 없음(아무 화면).


@pytest.mark.parametrize("mode,watched,connected,expect", MODES)
def test_queue_push_follows_rule(mode, watched, connected, expect, monkeypatch, pushed):
    import queue_runner
    _apply(monkeypatch, "queue", mode, watched, connected)
    queue_runner._notify("t", "b", {"target": {"session": "dev"}, "text": "x"})
    assert len(pushed) == expect


def test_queue_targets(monkeypatch, pushed):
    import queue_runner
    assert queue_runner._notify_target({"target": {"session": "dev"}}) == (["dev"], False)
    assert queue_runner._notify_target({"target": {"session": "dev", "host": "m5"}}) == ([], False)
    assert queue_runner._notify_target({"text": "x"}) == ([], True)
    _rule(monkeypatch, "queue", "watching")
    _watch("unrelated")
    queue_runner._notify("t", "b", {"target": {"session": "dev", "host": "m5"}})
    assert len(pushed) == 1                  # 원격 항목은 여기 화면과 무관 — 보냄
    queue_runner._notify("t", "b", {"text": "x"})
    assert len(pushed) == 1                  # 대상 없는 항목은 보고 있는 화면이 하나라도 있으면 생략


def test_queue_exhausted_call_site(monkeypatch, pushed):
    import queue_runner
    _rule(monkeypatch, "queue", "watching")
    _watch("dev")
    queue_runner._notify_exhausted({"target": {"session": "dev"}, "text": "x", "blocked_reason": "r"})
    assert pushed == []
    _rule(monkeypatch, "queue", "never")
    queue_runner._notify_exhausted({"target": {"session": "dev"}, "text": "x", "blocked_reason": "r"})
    assert len(pushed) == 1


# 본문 — 기기 밖(ntfy/Telegram)·잠금 화면으로 가는 글에는 터미널 출력·사용자 글·사용자명·호스트명을 싣지 않는다.

LEAKS = ("alice", "acme-host", "secret-repo", "SECRET", "rm -rf")


def test_external_completion_body_has_no_terminal_text(monkeypatch, ntfy):
    import output_watcher
    from i18n import tr
    _settings(monkeypatch, {})
    w = output_watcher.OutputWatcher()
    got = []

    async def cb(sid, summary, audio):
        got.append(summary)
    w.on_notify(cb)
    summary = w._summarize([b"make deploy", b"SECRET-OUTPUT token=abc", b"\x1b[32malice@acme-host\x1b[0m:~/secret-repo % "])
    assert "alice@acme-host" in summary                  # 요약 자체는 앱 안 이벤트용으로 그대로
    asyncio.run(w._send_notification("s1", summary))
    assert ntfy == [("FarShell: s1", tr("작업 완료"))]
    for leak in LEAKS + ("dev",):                        # 세션 이름(tmux `dev`)도 없다
        assert leak not in ntfy[0][0] + ntfy[0][1]
    assert got == [summary]


def test_queue_push_bodies_have_no_item_text(monkeypatch, pushed, tmp_path):
    import queue_runner
    import queue_store
    from i18n import tr
    monkeypatch.setenv("VT_STATE_DIR", str(tmp_path))
    _settings(monkeypatch, {})
    item = {"target": {"session": "dev"}, "text": "SECRET rm -rf ~/secret-repo", "blocked_reason": "원격 전송 실패: alice@acme-host"}
    queue_runner._notify_exhausted(item)
    queue_store.add("SECRET rm -rf ~/secret-repo", target={"session": "dev"})
    with queue_store._locked():
        items = queue_store._read_unlocked()
        items[0]["status"] = queue_store.STATUS_SENDING
        items[0]["sending_at"] = 1.0
        queue_store._write_unlocked(items)
    queue_runner.sweep_once()
    assert [(t, b) for t, b, _ in pushed] == [
        (tr("큐 항목이 계속 막힘"), tr("큐 막힘 — 큐에서 확인하세요")),
        (tr("큐 투입이 멈춤"), tr("큐 막힘 — 들어갔는지 확인 후 해제하세요")),
    ]
    for t, b, _ in pushed:
        for leak in LEAKS:
            assert leak not in t + b


@pytest.mark.parametrize("mode,watched,connected,expect", [
    ("never", None, False, True), ("off", None, False, False),
    ("watching", None, False, True), ("watching", "anything", False, False),   # 세션 없는 요청: 보고 있는 화면이 하나라도 있으면 생략
    ("connected", None, True, False), ("connected", None, False, True),
])
def test_fsh_run_external_check_endpoint(mode, watched, connected, expect, monkeypatch):
    from routes import voice as voice_routes
    _apply(monkeypatch, "external", mode, watched, connected)
    assert asyncio.run(voice_routes.notify_external_check()) == {"send": expect}


def test_fsh_run_external_check_error_sends(monkeypatch):
    from routes import voice as voice_routes

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(notify_rules, "decide", boom)
    assert asyncio.run(voice_routes.notify_external_check()) == {"send": True}


def test_client_event_ntfy_is_outside_rules(monkeypatch):
    """tmux 접속 알림(보안 통지)은 규칙과 무관하게 보낸다 — external을 꺼도."""
    import notify
    from routes import system as system_routes
    sent = []

    async def fake_send(title, message, priority="default", tags=""):
        sent.append(title)
        return True
    monkeypatch.setattr(notify, "send", fake_send)
    monkeypatch.setattr(notify, "is_configured", lambda: True)
    _settings(monkeypatch, {"notify.externalPush": False})

    class Req:
        async def json(self):
            return {"event": "attached", "session": "?"}
    asyncio.run(system_routes.notify_client_event(Req()))
    assert len(sent) == 1
