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


@pytest.mark.parametrize("kind", KINDS)
def test_defaults_are_on_and_watching(kind):
    assert notify_rules.normalize(kind, {}) == {"enabled": True, "skip": "watching"}
    assert notify_rules.normalize(kind, None) == {"enabled": True, "skip": "watching"}


@pytest.mark.parametrize("kind", KINDS)
def test_bad_values_fall_back_to_sending(kind):
    got = notify_rules.normalize(kind, {f"notify.{kind}Push": "no", f"notify.{kind}Skip": "sometimes"})
    assert got == {"enabled": True, "skip": "watching"}      # 명시적 false만 끈다, 모르는 조건은 기본


def test_read_failure_uses_defaults(monkeypatch):
    def boom():
        raise OSError("disk")
    monkeypatch.setattr("workspace.load", boom)
    assert notify_rules.read("done") == {"enabled": True, "skip": "watching"}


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
