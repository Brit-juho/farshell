"""agent_status.on_event 의 cwd 전달 회귀.

그리드 뷰가 "어느 tmux 세션이 지금 작업 중인지"를 판정하려면 훅 이벤트를
cwd로 매칭해야 한다(서버에 hook session_id ↔ tmux 세션명 매핑이 따로 없음).
pre/post에서 state에 cwd가 쌓이는지, stop에서 state를 지우기 직전에 cwd만은
돌려주는지가 이 매칭의 전제 조건이다.
"""

import pytest

import agent_status


@pytest.fixture(autouse=True)
def _reset_state():
    agent_status._state.clear()
    yield
    agent_status._state.clear()


def test_pre_stores_cwd():
    state = agent_status.on_event("pre", {"session_id": "s1", "tool_name": "Bash", "cwd": "/repo/a"})
    assert state["cwd"] == "/repo/a"


def test_post_keeps_cwd_from_pre():
    agent_status.on_event("pre", {"session_id": "s1", "tool_name": "Bash", "cwd": "/repo/a"})
    state = agent_status.on_event("post", {"session_id": "s1"})
    assert state["cwd"] == "/repo/a"
    assert state["tool"] is None


def test_stop_keeps_cwd_and_entry_survives():
    """A1에서 계약이 바뀌었다 — stop이 엔트리를 지우지 않는다.

    이전에는 `_state.pop`이라 "done이라는 상태"가 서버에 남지 않았고, 그래서
    새로고침하면 done 배지가 사라졌다. 이제 엔트리를 유지하고 status만
    done으로 바꾼다(A5 복원의 전제). cwd는 여전히 그대로 실려 나온다.
    """
    agent_status.on_event("pre", {"session_id": "s1", "tool_name": "Bash", "cwd": "/repo/a"})
    result = agent_status.on_event("stop", {"session_id": "s1"})
    assert result["cwd"] == "/repo/a"
    assert result["status"] == "done"
    assert agent_status.get_state("s1")["status"] == "done"


def test_stop_without_prior_pre_still_records_done():
    """도구를 하나도 안 쓴 응답(claude -p "ok" 같은)도 완료로 남아야 한다."""
    result = agent_status.on_event("stop", {"session_id": "never-seen"})
    assert result["status"] == "done"
    assert result["cwd"] is None


def test_stop_payload_cwd_wins_over_stale_state_cwd():
    """stop 페이로드에 cwd가 직접 오면(정상 케이스) 그걸 우선한다."""
    agent_status.on_event("pre", {"session_id": "s1", "tool_name": "Bash", "cwd": "/repo/old"})
    result = agent_status.on_event("stop", {"session_id": "s1", "cwd": "/repo/new"})
    assert result["cwd"] == "/repo/new"


def test_all_active_includes_cwd():
    agent_status.on_event("pre", {"session_id": "s1", "tool_name": "Bash", "cwd": "/repo/a"})
    active = agent_status.all_active()
    assert len(active) == 1
    assert active[0]["cwd"] == "/repo/a"
    assert active[0]["session_id"] == "s1"


# --- 호스트 차원 (N7/N39, 2026-09-13) -------------------------------------------
#
# 멀티호스트 2단계의 선행 조건. 맥 두 대에 똑같이 `dev` 세션이 있는 건 기본 이름이라
# 거의 확실히 일어나는 상황이고, 그때 원격 상태가 로컬 조회에 섞이면
#   - 로컬 `dev` 탭에 남의 승인 대기 배지가 뜨고
#   - **큐가 로컬 pane을 원격 상태 때문에 차단**한다(더 나쁜 쪽)
# 이 절은 그 두 가지가 구조적으로 불가능함을 고정한다.


def test_same_tmux_name_on_two_hosts_does_not_collide():
    a = agent_status  # 모듈 직접 사용 — _reset_state가 autouse로 초기화한다
    a.report("s-local", a.WORKING, session="dev")
    a.report("s-remote", a.WAITING, session="dev", host="gpu-box")

    assert a.status_for_session("dev") == a.WORKING            # 로컬 조회
    assert a.status_for_session("dev", host="gpu-box") == a.WAITING


def test_remote_waiting_does_not_block_local_queue():
    """큐 5번 관문이 보는 값 — 원격이 waiting이어도 로컬 투입은 막히면 안 된다."""
    a = agent_status  # 모듈 직접 사용 — _reset_state가 autouse로 초기화한다
    a.report("s-local", a.IDLE, session="dev")
    a.report("s-remote", a.WAITING, session="dev", host="gpu-box")
    assert a.status_for_session("dev") != a.WAITING


def test_same_cwd_on_two_hosts_does_not_collide():
    """두 맥의 홈 경로는 사용자 이름이 같으면 문자열까지 똑같다."""
    a = agent_status  # 모듈 직접 사용 — _reset_state가 autouse로 초기화한다
    cwd = "/Users/example/proj"
    a.report("s-local", a.WORKING, cwd=cwd)
    a.report("s-remote", a.WAITING, cwd=cwd, host="gpu-box")
    assert a.status_for_cwd(cwd) == a.WORKING
    assert a.status_for_cwd(cwd, host="gpu-box") == a.WAITING


def test_identical_sid_on_two_hosts_does_not_overwrite():
    """transcript_path는 두 맥에서 문자열까지 같을 수 있다 — 덮어쓰면 안 된다."""
    a = agent_status  # 모듈 직접 사용 — _reset_state가 autouse로 초기화한다
    sid = "/Users/example/.claude/projects/x/session.jsonl"
    a.report(sid, a.WORKING)
    a.report(sid, a.DONE, host="gpu-box")
    assert a.get_status(sid) == a.WORKING
    assert a.get_status(sid, host="gpu-box") == a.DONE


def test_entries_carry_host_and_session_id():
    """_state의 키는 불투명하다 — 엔트리 필드가 유일한 식별 경로여야 한다."""
    a = agent_status  # 모듈 직접 사용 — _reset_state가 autouse로 초기화한다
    a.report("s1", a.WORKING, host="gpu-box")
    ent = a.get_state("s1", host="gpu-box")
    assert ent["host"] == "gpu-box"
    assert ent["session_id"] == "s1"


def test_local_entries_default_to_local_host():
    a = agent_status  # 모듈 직접 사용 — _reset_state가 autouse로 초기화한다
    a.report("s1", a.WORKING)
    assert a.get_state("s1")["host"] == a.LOCAL_HOST


def test_ack_is_host_scoped():
    a = agent_status  # 모듈 직접 사용 — _reset_state가 autouse로 초기화한다
    a.report("s1", a.DONE)
    a.report("s1", a.DONE, host="gpu-box")
    a.ack("s1")
    assert a.get_status("s1") == a.IDLE
    assert a.get_status("s1", host="gpu-box") == a.DONE  # 원격은 그대로


def test_on_waiting_is_host_scoped():
    a = agent_status  # 모듈 직접 사용 — _reset_state가 autouse로 초기화한다
    a.report("s1", a.WORKING)
    a.report("s1", a.WORKING, host="gpu-box")
    a.on_waiting("s1", True, host="gpu-box")
    assert a.get_status("s1") == a.WORKING
    assert a.get_status("s1", host="gpu-box") == a.WAITING


def test_on_event_is_host_scoped():
    a = agent_status  # 모듈 직접 사용 — _reset_state가 autouse로 초기화한다
    payload = {"session_id": "s1", "cwd": "/x", "tool_name": "Bash"}
    a.on_event("pre", payload)
    a.on_event("pre", payload, host="gpu-box")
    a.on_event("stop", payload, host="gpu-box")
    assert a.get_status("s1") == a.WORKING       # 로컬은 아직 working
    assert a.get_status("s1", host="gpu-box") == a.DONE


def test_all_active_reports_host_per_entry():
    a = agent_status  # 모듈 직접 사용 — _reset_state가 autouse로 초기화한다
    payload = {"session_id": "s1", "cwd": "/x", "tool_name": "Bash"}
    a.on_event("pre", payload)
    a.on_event("pre", {**payload, "session_id": "s2"}, host="gpu-box")
    rows = {r["session_id"]: r["host"] for r in a.all_active()}
    assert rows == {"s1": a.LOCAL_HOST, "s2": "gpu-box"}


# ---------------------------------------------------------------------------
# P2-1(ADR-34) — 에이전트 귀속을 엔트리에 박는다.

def test_agent_param_on_event_sets_the_entry_agent():
    result = agent_status.on_event(
        "pre", {"session_id": "s1", "cwd": "/x", "tool_name": "Bash"}, agent="codex",
    )
    assert result["agent"] == "codex"


def test_e1_missing_agent_does_not_clear_the_existing_value():
    """구버전 훅 설치는 `agent`를 안 실어 보낼 수 있다 — 그 요청이 이미 박힌
    이름을 지우면 안 된다."""
    agent_status.on_event("pre", {"session_id": "s1", "cwd": "/x"}, agent="claude")
    result = agent_status.on_event("post", {"session_id": "s1"})  # agent 없음
    assert result["agent"] == "claude"


def test_e2_repeated_same_agent_does_not_touch_other_fields():
    agent_status.on_event("pre", {"session_id": "s1", "cwd": "/x"}, agent="claude")
    since_before = agent_status.get_state("s1")["since"]
    ent = agent_status._state[agent_status._key("s1")]
    ent["since"] = 0  # since가 실제로 갱신 안 되는지 보려고 인위적으로 되돌린다
    agent_status._apply_agent(ent, "claude")  # 같은 값 재적용
    assert ent["since"] == 0, "같은 agent 재적용이 다른 필드를 건드리면 안 된다"


def test_e6_empty_string_agent_is_ignored():
    agent_status.on_event("pre", {"session_id": "s1", "cwd": "/x"}, agent="claude")
    result = agent_status.on_event("post", {"session_id": "s1"}, agent="")
    assert result["agent"] == "claude"


def test_e11_overlong_or_invalid_agent_names_are_rejected():
    too_long = "a" * 33
    result = agent_status.on_event("pre", {"session_id": "s1", "cwd": "/x"}, agent=too_long)
    assert result.get("agent") is None

    result2 = agent_status.on_event(
        "post", {"session_id": "s1"}, agent="claude; rm -rf /",
    )
    assert result2.get("agent") is None

    result3 = agent_status.on_event("post", {"session_id": "s1"}, agent="qwen-code")
    assert result3["agent"] == "qwen-code"  # 하이픈은 허용


def test_last_primary_signal_wins_between_self_report_and_hook():
    """자기보고(report)와 훅(on_event)이 같은 엔트리에 섞여도 **마지막으로
    도착한 1차 신호**가 이긴다 — 어느 경로든 자기 이름이 정확하다고 믿는다."""
    agent_status.report("s1", agent_status.WORKING, agent="aider")
    assert agent_status.get_state("s1")["agent"] == "aider"
    agent_status.on_event("pre", {"session_id": "s1", "cwd": "/x"}, agent="codex")
    assert agent_status.get_state("s1")["agent"] == "codex"


def test_report_validates_agent_through_the_same_gate_as_hooks():
    """`_apply_agent`가 유일한 진입점이다 — `fsh pane report --agent`도
    E11(길이·문자 제한)을 통과해야 한다."""
    agent_status.report("s1", agent_status.WORKING, agent="claude; rm -rf /")
    assert agent_status.get_state("s1").get("agent") is None


def test_drop_shell_placeholders_only_removes_screen_placeholders():
    """훅 없이 끝난 에이전트의 화면 감지 자리표시만 빈 셸 세션에서 치운다(2026-10-16 server-2 오탐)."""
    agent_status.on_waiting("pane:sh", True, session="sh")                   # 화면 감지 자리표시
    agent_status.report("pane:rep", "working", session="sh")                 # 자기보고 엔트리
    agent_status.on_event("pre", {"session_id": "h1", "tool_name": "Bash"}, session="hk")  # 훅 엔트리
    agent_status.on_waiting("pane:other", True, session="other")             # 셸이 아닌 세션

    assert agent_status.drop_shell_placeholders({"sh"}) == 1
    keys = {e["session_id"] for e in agent_status._state.values()}
    assert keys == {"pane:rep", "h1", "pane:other"}


def test_report_takes_over_screen_placeholder():
    agent_status.on_waiting("pane:sh", True, session="sh")
    agent_status.report("pane:sh", "working", session="sh")
    assert agent_status.drop_shell_placeholders({"sh"}) == 0


# ── agent_cwd_for: 셸이 아니라 에이전트 CLI 기준 위치 ─────────────────────────
def _seed(sid, cwd, tmux="dev", **extra):
    ent = agent_status._entry(sid, cwd)
    ent["tmux_session"] = tmux
    ent.update(extra)
    return ent


def test_agent_cwd_for_returns_cli_cwd_for_the_session():
    _seed("s1", "/trees/task")
    assert agent_status.agent_cwd_for("dev") == "/trees/task"


def test_agent_cwd_for_follows_latest_hook_cwd():
    # Claude가 내부에서 워크트리로 옮기면 다음 훅의 cwd가 바뀐다.
    _seed("s1", "/repo")
    agent_status._entry("s1", "/trees/task")
    assert agent_status.agent_cwd_for("dev") == "/trees/task"


@pytest.mark.parametrize("bad", [None, "", "relative/path", "/x\0y"])
def test_agent_cwd_for_rejects_unusable_values(bad):
    _seed("s1", bad)
    assert agent_status.agent_cwd_for("dev") is None


def test_agent_cwd_for_none_without_entry_or_name():
    assert agent_status.agent_cwd_for("dev") is None
    assert agent_status.agent_cwd_for("") is None


def test_agent_cwd_for_ambiguous_entries_fall_back():
    # 소유자 없이 서로 다른 cwd의 엔트리가 둘이면 어느 쪽인지 모른다 — 추측하지 않는다.
    _seed("s1", "/a")
    _seed("s2", "/b")
    assert agent_status.agent_cwd_for("dev") is None


def test_agent_cwd_for_ignores_released_and_other_host():
    _seed("s1", "/trees/task", released=True)
    assert agent_status.agent_cwd_for("dev") is None
    _seed("s3", "/remote", host="mac2")
    assert agent_status.agent_cwd_for("dev") is None


def test_subagent_event_does_not_move_cli_cwd():
    agent_status.on_event("session_start", {"session_id": "s1", "cwd": "/repo"}, session="dev")
    agent_status.on_event("pre", {"session_id": "s1", "tool_name": "Bash", "cwd": "/repo"}, session="dev")
    agent_status.on_event("pre", {"session_id": "s1", "agent_id": "sub-1", "tool_name": "Bash", "cwd": "/elsewhere"}, session="dev")
    assert agent_status.agent_cwd_for("dev") == "/repo"


def test_turn_time_spans_prompt_to_stop():
    """화면의 턴 시간은 입력(prompt_at)부터 완료(turn_end_at)까지 — 도구가 바뀌어도 시작 시각은 그대로다."""
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "do it"})
    started = agent_status.get_state("s1")["prompt_at"]
    agent_status.on_event("pre", {"session_id": "s1", "tool_name": "Bash"})
    agent_status.on_event("post", {"session_id": "s1"})
    agent_status.on_event("pre", {"session_id": "s1", "tool_name": "Read"})
    ent = agent_status.get_state("s1")
    assert ent["prompt_at"] == started
    assert "turn_end_at" not in ent
    agent_status.on_event("stop", {"session_id": "s1"})
    ent = agent_status.get_state("s1")
    assert ent["status"] == "done"
    assert ent["prompt_at"] == started
    assert ent["turn_end_at"] >= started


def test_new_prompt_clears_previous_turn_end():
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "a"})
    agent_status.on_event("stop", {"session_id": "s1"})
    assert "turn_end_at" in agent_status.get_state("s1")
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "b"})
    assert "turn_end_at" not in agent_status.get_state("s1")


def test_interrupt_finish_records_turn_end():
    agent_status.on_event("prompt", {"session_id": "s1", "prompt": "a", "cwd": "/r"}, session="dev")
    agent_status.finish_interrupted_for_session("dev")
    ent = agent_status.get_state("s1")
    assert ent["status"] == "done" and isinstance(ent.get("turn_end_at"), float)
