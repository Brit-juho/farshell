"""Codex가 SessionEnd 뒤 같은 session_id로 대화를 계속할 때(2026-12-30 M1 실측) 되살리는 규칙.

Codex에는 SessionStart 훅을 등록하지 않아서, 예전에는 종료 신호 하나로 그 대화의 상태·서브에이전트가 1시간 사라졌다.
"""

import pytest

import agent_status as A
import pane_resolve
import tmux_runner
from tmux_runner import PaneInfo


@pytest.fixture(autouse=True)
def _reset():
    A._state.clear()
    yield
    A._state.clear()


def ev(event, ts, sid="s", session="p1", agent="codex", **payload):
    return A.on_event(event, {"session_id": sid, "cwd": "/r", **payload}, session=session, agent=agent, ts=ts)


def test_prompt_after_end_revives_the_conversation():
    ev("prompt", 10)
    assert ev("session_end", 20)["released"]
    assert ev("prompt", 30)["status"] == A.WORKING
    assert A.status_for_session("p1") == A.WORKING


@pytest.mark.parametrize("event", ["pre", "permission", "permission_request", "user_prompt_submit"])
def test_new_work_events_revive(event):
    ev("prompt", 10)
    ev("session_end", 20)
    assert ev(event, 30, tool_name="Bash") is not None


@pytest.mark.parametrize("event", ["post", "post_failure", "stop", "notification", "session_end", "subagent_stop"])
def test_leftover_events_do_not_revive(event):
    ev("prompt", 10)
    ev("session_end", 20)
    assert ev(event, 30, agent_id="c1" if event == "subagent_stop" else None) is None
    assert A.get_state("s") == {}


def test_event_older_than_the_end_does_not_revive():
    ev("prompt", 10)
    ev("session_end", 20)
    assert ev("pre", 19, tool_name="Bash") is None
    assert ev("pre", 20, tool_name="Bash") is None


def test_old_hook_without_ts_keeps_the_old_rule():
    """계약 8 — 시각을 안 보내는 옛 훅은 앞뒤를 알 수 없다."""
    ev("prompt", None)
    ev("session_end", None)
    assert ev("prompt", None) is None


def test_claude_still_needs_session_start():
    ev("prompt", 10, agent="claude")
    ev("session_end", 20, agent="claude")
    assert ev("prompt", 30, agent="claude") is None


def test_duplicate_end_then_prompt():
    """훅이 두 벌이면 모든 이벤트가 두 번 온다(실측)."""
    ev("prompt", 10)
    ev("session_end", 20)
    assert ev("session_end", 21) is None
    assert ev("prompt", 22) is not None
    assert ev("prompt", 22) is not None


def test_revive_restores_subagents_and_turn_but_not_the_old_wait():
    ev("prompt", 10)
    ev("subagent_start", 11, agent_id="c1", agent_type="worker")
    ev("stop", 12)
    turn = A.get_state("s")["turn"]
    ev("permission", 13, tool_name="Bash")
    ev("session_end", 20)
    state = ev("prompt", 30)
    assert list(state["_subagents"]) == ["c1"]
    assert state["turn"] == turn
    assert state["prompt_id"] is None and state["question"] is None and "kind" not in state


def test_running_child_revives_its_parent_without_marking_it_working():
    ev("prompt", 10)
    ev("subagent_start", 11, agent_id="c1")
    ev("session_end", 20)
    state = ev("pre", 30, agent_id="c1", tool_name="Bash")
    assert state["status"] == A.IDLE
    assert state["_subagents"]["c1"]["tool"] == "Bash"


def test_ended_conversation_does_not_take_a_pane_another_one_owns():
    ev("prompt", 10, sid="a")
    ev("session_end", 20, sid="a")
    ev("prompt", 25, sid="b")
    assert ev("prompt", 30, sid="a") is None
    assert A._owner_entry("p1")["session_id"] == "b"
    assert A.get_state("a") == {}
    ev("session_end", 40, sid="b")
    assert ev("prompt", 50, sid="a") is not None, "막혔던 되살리기는 나중에 다시 시도할 수 있어야 한다"


def test_bound_session_survives_the_end_and_follows_tmux():
    ev("prompt", 10)
    A.reconcile_sessions([("$1", "p1")])
    ev("session_end", 20)
    assert A.bound_session("s") == "p1"
    A.reconcile_sessions([("$1", "renamed")])
    assert A.bound_session("s") == "renamed"
    A.reconcile_sessions([("$2", "p1")])
    assert A.bound_session("s") is None


def test_closed_tmux_session_leaves_no_binding():
    ev("prompt", 10)
    A.reconcile_sessions([("$1", "p1")])
    A.reconcile_sessions([])
    assert A.bound_session("s") is None
    later = A.time.time_ns() + 1_000_000_000
    assert ev("prompt", later, session=None).get("tmux_session") is None


def test_bound_session_is_not_offered_when_another_owns_it():
    ev("prompt", 10, sid="a")
    ev("session_end", 20, sid="a")
    ev("prompt", 25, sid="b")
    assert A.bound_session("a") is None


# ── pane_resolve: 폴더가 겹쳐도 이미 연결된 칸을 쓴다 ─────────────────────────
@pytest.fixture
def panes(monkeypatch):
    data = [PaneInfo(session="p1", command="codex", pid=1, path="/r", pane_id="%1"),
            PaneInfo(session="p2", command="codex", pid=2, path="/r", pane_id="%2")]
    monkeypatch.setattr(tmux_runner, "get_all_panes", lambda: list(data))
    return data


def test_bound_pane_wins_when_cwd_is_ambiguous(panes):
    assert pane_resolve.resolve(None, None, "/r", agent="codex", bound="p1") == ("p1", "bound")


def test_bound_pane_without_codex_is_not_used(panes):
    panes[0].command = "zsh"
    panes.append(PaneInfo(session="p3", command="codex", pid=3, path="/r", pane_id="%3"))
    assert pane_resolve.resolve(None, None, "/r", agent="codex", bound="p1") == (None, "ambiguous")


def test_bound_is_codex_only(panes):
    assert pane_resolve.resolve(None, None, "/r", agent="claude", bound="p1") == (None, "ambiguous")
