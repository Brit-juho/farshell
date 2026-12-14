"""승인 대기 Web Push(waiting_push) — 진입점 하나, 회차당 한 번, 보고 있는 사람이 있을 때만 생략, ttl·urgency·topic.

지키는 것:
  - 훅(permission·AskUserQuestion pre·Codex request_user_input)과 화면 감지(on_waiting) 모두 대기 진입에서 알린다.
  - 같은 대기 안에서 질문이 바뀌거나 화면이 다시 그려져도 다시 알리지 않는다(prompt_id·세션 가드).
  - 연결 하나 붙어 있다고 막지 않는다 — 그 세션을 보이는 채·초점을 가진 채 최근 입력한 화면이 있을 때만 생략.
  - push.send에 ttl >= 300, Urgency high, Topic/tag(이름의 해시)가 실린다. 본문에 세션 이름이 없다.
  - prompt_id는 재시작 뒤 1부터 다시 세지 않는다.
"""

from __future__ import annotations

import threading

import pytest

import agent_status
import waiting_push
from agent_status import WAITING, WORKING


@pytest.fixture(autouse=True)
def _reset():
    agent_status._state.clear()
    waiting_push._reset_for_tests()
    yield
    agent_status._state.clear()
    waiting_push._reset_for_tests()


@pytest.fixture
def hooked():
    """대기 진입 알림을 기록만 한다(발송 스레드 없이)."""
    seen: list[dict] = []
    agent_status.set_waiting_hook(seen.append)
    yield seen
    agent_status.set_waiting_hook(None)


@pytest.fixture
def sent(monkeypatch):
    """waiting_push의 실제 발송 경로를 동기로 돌리고 push.send 호출을 기록한다."""
    calls: list[dict] = []
    monkeypatch.setattr("push.available", lambda: True)

    def fake_send(title, body="", url="/", **kw):
        calls.append({"title": title, "body": body, "url": url, **kw})
        return {"ok": True, "sent": 1, "expired": 0}

    monkeypatch.setattr("push.send", fake_send)

    class SyncThread:
        def __init__(self, target, args=(), **_):
            self._t, self._a = target, args

        def start(self):
            self._t(*self._a)

    monkeypatch.setattr(waiting_push.threading, "Thread", SyncThread)
    monkeypatch.setattr("delegation.waiting_push_text", lambda s: None)
    agent_status.set_waiting_hook(waiting_push.on_enter_waiting)
    yield calls
    agent_status.set_waiting_hook(None)


def _perm(sid="s1", tool="Bash"):
    return agent_status.on_event("permission", {"session_id": sid, "tool_name": tool,
                                                "tool_input": {"command": "ls"}}, session="dev")


# --- 진입점 -----------------------------------------------------------------


def test_hook_permission_enters_waiting_once(hooked):
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "hi"}, session="dev")
    ent = _perm()
    assert ent["status"] == WAITING
    assert len(hooked) == 1
    assert hooked[0]["tmux_session"] == "dev" and hooked[0]["prompt_id"] == ent["prompt_id"]
    # 같은 대기에 또 온 권한 요청(다른 질문) — 이미 waiting이라 진입이 아니다.
    _perm(tool="Write")
    assert len(hooked) == 1


def test_hook_ask_user_question_pre_enters_waiting(hooked):
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "hi"}, session="dev")
    agent_status.on_event("pre", {"session_id": "s1", "tool_name": "AskUserQuestion", "tool_use_id": "t1",
                                  "tool_input": {"questions": [{"question": "Q?", "options": [{"label": "a"}]}]}},
                          session="dev", agent="claude")
    assert len(hooked) == 1


def test_codex_request_user_input_enters_waiting(hooked):
    agent_status.on_event("prompt", {"session_id": "c1", "prompt": "hi"}, session="cx", agent="codex")
    agent_status.on_event("pre", {"session_id": "c1", "tool_name": "request_user_input", "tool_use_id": "t1"},
                          session="cx", agent="codex")
    assert agent_status._state["c1"]["status"] == WAITING
    assert len(hooked) == 1


def test_screen_path_enters_waiting_and_redraw_does_not_repeat(hooked):
    agent_status.report("s1", WORKING, session="dev")
    agent_status.on_waiting("s1", True, question="Continue?", options=[{"key": "1", "label": "Yes"}])
    agent_status.on_waiting("s1", True, question="Continue?", options=[{"key": "1", "label": "Yes"}])
    agent_status.on_waiting("s1", True, question="Other?", options=[{"key": "1", "label": "Yes"}])
    assert len(hooked) == 1


def test_new_episode_after_answer_enters_again(hooked):
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "hi"}, session="dev")
    _perm()
    agent_status.on_event("post", {"session_id": "s1", "tool_name": "Bash"}, session="dev")
    assert agent_status._state["s1"]["status"] == WORKING
    _perm()
    assert len(hooked) == 2
    assert hooked[0]["prompt_id"] != hooked[1]["prompt_id"]


def test_hook_failure_does_not_break_transition():
    def boom(_):
        raise RuntimeError("x")
    agent_status.set_waiting_hook(boom)
    try:
        agent_status.on_event("prompt", {"session_id": "s1", "prompt": "hi"}, session="dev")
        assert _perm()["status"] == WAITING
    finally:
        agent_status.set_waiting_hook(None)


# --- 발송 · 중복 제거 ---------------------------------------------------------


def test_hook_waiting_pushes_with_ttl_urgency_topic(sent):
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "hi"}, session="secret-project")
    _perm()
    assert len(sent) == 1
    c = sent[0]
    assert c["ttl"] >= 300
    assert c["urgency"] == "high"
    assert c["topic"] and c["topic"] == c["tag"] and len(c["topic"]) <= 32
    assert "secret-project" not in c["topic"]
    assert "secret-project" not in c["title"] + c["body"]


def test_topic_is_per_session():
    a = waiting_push.topic_for("local", "a")
    assert a == waiting_push.topic_for("local", "a")
    assert a != waiting_push.topic_for("local", "b")


def test_dedupe_same_prompt_id():
    ent = {"host": "local", "tmux_session": "dev", "prompt_id": "77"}
    assert waiting_push.should_push(ent, now=1000.0) is True
    assert waiting_push.should_push(ent, now=2000.0) is False


def test_session_guard_absorbs_quick_reentry():
    assert waiting_push.should_push({"host": "local", "tmux_session": "dev", "prompt_id": "1"}, now=1000.0)
    assert not waiting_push.should_push({"host": "local", "tmux_session": "dev", "prompt_id": "2"}, now=1002.0)
    assert waiting_push.should_push({"host": "local", "tmux_session": "dev", "prompt_id": "3"}, now=1010.0)
    assert waiting_push.should_push({"host": "local", "tmux_session": "other", "prompt_id": "4"}, now=1010.5)


def test_remote_host_entries_do_not_push():
    assert waiting_push.should_push({"host": "m5", "tmux_session": "dev", "prompt_id": "1"}) is False


def test_screen_placeholder_then_hook_owner_is_one_push(sent):
    # 화면 감지가 먼저 자리표시로 대기를 만들고, 곧이어 훅 소유자가 같은 세션에서 대기에 들어간다.
    agent_status.on_waiting("pane:dev", True, question="Allow?", session="dev")
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "hi"}, session="dev")
    _perm()
    assert len(sent) == 1


def test_delegation_child_uses_delegation_text(sent, monkeypatch):
    monkeypatch.setattr("delegation.waiting_push_text", lambda s: ("하위 세션이 승인을 기다립니다", "p → c"))
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "hi"}, session="child")
    _perm()
    assert [c["title"] for c in sent] == ["하위 세션이 승인을 기다립니다"]


# --- 억제 -------------------------------------------------------------------


def test_connected_but_not_watching_does_not_suppress(sent):
    # 숨은 탭(옛 화면: hidden만), 초점 없는 창, 다른 세션을 보는 화면 — 전부 보낸다.
    waiting_push.note_presence(1, {"type": "visibility", "hidden": True})
    waiting_push.note_presence(2, {"type": "visibility", "hidden": False, "focused": False,
                                   "session": "dev", "idle_ms": 0})
    waiting_push.note_presence(3, {"type": "visibility", "hidden": False, "focused": True,
                                   "session": "other", "idle_ms": 0})
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "hi"}, session="dev")
    _perm()
    assert len(sent) == 1


def test_watching_same_session_suppresses(sent):
    waiting_push.note_presence(9, {"type": "visibility", "hidden": False, "focused": True,
                                   "session": "dev", "idle_ms": 1000})
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "hi"}, session="dev")
    _perm()
    assert sent == []


def test_watch_window_expires_and_forget():
    waiting_push.note_presence(9, {"type": "visibility", "hidden": False, "focused": True,
                                   "session": "dev", "idle_ms": 0}, now=1000.0)
    assert waiting_push.is_watched("dev", now=1000.0 + 179)
    assert not waiting_push.is_watched("dev", now=1000.0 + 181)
    assert waiting_push.is_watched("dev", now=1000.0 + 10)
    waiting_push.forget(9)
    assert not waiting_push.is_watched("dev", now=1000.0 + 10)


def test_presence_bad_values_mean_not_watching():
    for bad in ({"hidden": False, "focused": True, "session": "dev"},                     # idle 모름
                {"hidden": False, "focused": True, "session": "dev", "idle_ms": -5},
                {"hidden": False, "focused": True, "session": "dev", "idle_ms": True},
                {"hidden": False, "focused": "yes", "session": "dev", "idle_ms": 0},
                {"hidden": False, "focused": True, "session": ["dev"], "idle_ms": 0},
                {"hidden": False, "focused": True, "session": "x" * 300, "idle_ms": 0},
                "not a dict"):
        waiting_push._reset_for_tests()
        waiting_push.note_presence(1, bad, now=1000.0)
        assert not waiting_push.is_watched("dev", now=1000.0)
    assert not waiting_push.is_watched(None)


def test_unknown_session_is_never_suppressed(sent):
    waiting_push.note_presence(9, {"type": "visibility", "hidden": False, "focused": True,
                                   "session": "dev", "idle_ms": 0})
    agent_status.on_event("prompt", {"session_id": "s9", "prompt": "hi"})   # 세션을 못 정한 훅
    agent_status.on_event("permission", {"session_id": "s9", "tool_name": "Bash", "tool_input": {}})
    assert len(sent) == 1


def test_deliver_runs_off_the_caller_thread(monkeypatch):
    started = []
    monkeypatch.setattr(waiting_push, "_deliver", lambda ent: started.append(threading.current_thread().name))
    waiting_push.on_enter_waiting({"host": "local", "tmux_session": "dev", "prompt_id": "5"})
    for t in threading.enumerate():
        if t.name == "waiting-push":
            t.join(2)
    assert started == ["waiting-push"]


# --- deps · 위임 연결 --------------------------------------------------------


def test_deps_wires_the_hook_and_drops_old_screen_push():
    import deps
    src = open(deps.__file__, encoding="utf-8").read()
    assert "_push_waiting_notice" not in src
    assert "set_waiting_hook(waiting_push.on_enter_waiting)" in src


def test_delegation_waiting_no_longer_pushes_itself(monkeypatch):
    import inspect
    import delegation
    src = inspect.getsource(delegation.on_agent_event)
    assert "하위 세션이 승인을 기다립니다" not in src
    assert "하위 세션이 승인을 기다립니다" in inspect.getsource(delegation.waiting_push_text)


# --- push.send 전달 옵션 -------------------------------------------------------


def test_push_delivery_options():
    import push
    assert push._delivery_options(None, None, None) == (0, {})
    assert push._delivery_options(600, "high", "wabc") == (600, {"Urgency": "high", "Topic": "wabc"})
    t, h = push._delivery_options("x", "urgent!", "has space")
    assert t == 0 and h == {}
    assert push._delivery_options(10 ** 9, None, "a" * 33) == (28 * 24 * 3600, {})


def test_push_send_passes_ttl_headers_and_tag(monkeypatch, tmp_path):
    import json
    import push
    if not push.available():
        pytest.skip("pywebpush 미설치")
    monkeypatch.setenv("VT_STATE_DIR", str(tmp_path))
    push.add_sub({"endpoint": "https://push.invalid/x", "keys": {}}, origin="")
    captured = {}

    def fake_webpush(**kw):
        captured.update(kw)

    import pywebpush
    monkeypatch.setattr(pywebpush, "webpush", fake_webpush)
    monkeypatch.setattr(push, "_current_origin", lambda: "")
    r = push.send("t", "b", "/", ttl=600, urgency="high", topic="wabc", tag="wabc")
    assert r["sent"] == 1
    assert captured["ttl"] == 600
    assert captured["headers"] == {"Urgency": "high", "Topic": "wabc"}
    assert json.loads(captured["data"])["tag"] == "wabc"


def test_push_send_defaults_unchanged(monkeypatch, tmp_path):
    import push
    if not push.available():
        pytest.skip("pywebpush 미설치")
    monkeypatch.setenv("VT_STATE_DIR", str(tmp_path))
    push.add_sub({"endpoint": "https://push.invalid/x", "keys": {}}, origin="")
    captured = {}
    import pywebpush
    monkeypatch.setattr(pywebpush, "webpush", lambda **kw: captured.update(kw))
    monkeypatch.setattr(push, "_current_origin", lambda: "")
    push.send("t", "b")
    assert captured["ttl"] == 0 and captured["headers"] is None


# --- prompt_id 시작값 ---------------------------------------------------------


def test_prompt_seq_starts_from_time_not_zero(hooked):
    # 재시작 뒤 1부터 다시 세면 열려 있던 화면의 옛 버튼 토큰이 새 질문과 맞는다 — 시작값이 시각(ms)이어야 한다.
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "hi"}, session="dev")
    assert int(_perm()["prompt_id"]) > 10 ** 12
    src = open(agent_status.__file__, encoding="utf-8").read()
    assert "_prompt_seq = int(time.time() * 1000)" in src
