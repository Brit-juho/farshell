"""묶음 재시작(2026-12) — 후보 판정, 고른 목록 그대로의 계획 토큰, 동시 재시작 상한, 취소, 원격 승인 경로."""
import threading
import time

import pytest

import agent_config_context as contexts
import agent_config_restart as restart

SID = "a" * 32


def _ctx(name, tool="claude"):
    return {"tool": tool, "root": "/r", "home": "/h", "session": name, "pane": f"%{name}", "pid": 100,
            "cwd": f"/w/{name}", "project": f"/w/{name}", "identity": f"id-{name}", "env": {}, "argv": [tool]}


@pytest.fixture
def fake(monkeypatch):
    """a·d: 재시작 가능, b: 셸만(목록에서 빠짐), c: 대화 ID 모름(제외 + 이유)."""
    monkeypatch.setattr(restart, "_local_sessions", lambda: ["a", "b", "c", "d"])

    def identify(name):
        if name == "b":
            raise contexts.NoAgent("no agent")
        return _ctx(name, "codex" if name == "d" else "claude")
    monkeypatch.setattr(contexts, "identify", identify)

    def owner(ctx):
        if ctx["session"] == "c":
            raise ValueError("이어갈 대화 ID를 확인하지 못했습니다")
        return {"session_id": SID, "status": "idle"}
    monkeypatch.setattr(restart, "_owner", owner)
    monkeypatch.setattr(restart, "_argv", lambda ctx, sid: [ctx["tool"], "--resume", sid])
    runs = []

    def fake_run(job_id, plan, *, wait, gate=None):
        runs.append({"job": job_id, "session": plan["session"], "wait": wait, "gate": gate})
    monkeypatch.setattr(restart, "_run", fake_run)
    with restart._lock:
        restart._jobs.clear()
        restart._batches.clear()
    yield runs
    with restart._lock:
        restart._jobs.clear()
        restart._batches.clear()


def test_list_mode_shows_reasons_and_issues_no_token(fake):
    out = restart.preview_many()
    assert "token" not in out
    rows = {r["session"]: r for r in out["sessions"]}
    assert set(rows) == {"a", "c", "d"}, "셸만 있는 세션은 목록에서 빠진다"
    assert rows["a"]["eligible"] and rows["d"]["eligible"] and rows["d"]["tool"] == "codex"
    assert not rows["c"]["eligible"] and "대화 ID" in rows["c"]["reason"]
    assert out["wait_seconds"] == restart.BATCH_WAIT == 3600 and out["parallel"] == restart.BATCH_PARALLEL == 3


def test_chosen_sessions_get_one_token_for_exactly_that_list(fake):
    out = restart.preview_many(["d", "a"])
    assert out["token"] and [r["session"] for r in out["sessions"]] == ["a", "d"]
    assert "claude · a" in out["note"] and "codex · d" in out["note"], "원격 승인 화면이 보는 목록"
    with pytest.raises(ValueError):
        restart.preview_many(["a", "c"])          # 제외된 세션을 고르면 토큰을 내지 않는다
    with pytest.raises(ValueError):
        restart.preview_many([])
    with pytest.raises(ValueError):
        restart.preview_many(["../x"])


def test_start_many_uses_long_wait_and_shared_gate_and_token_once(fake):
    token = restart.preview_many(["a", "d"])["token"]
    status = restart.start_many(token)
    assert status["state"] == "running" and {j["session"] for j in status["jobs"]} == {"a", "d"}
    for _ in range(50):
        if len(fake) == 2:
            break
        time.sleep(.01)
    assert {r["session"] for r in fake} == {"a", "d"}
    assert all(r["wait"] == restart.BATCH_WAIT and r["gate"] is restart._batch_gate for r in fake)
    with pytest.raises(ValueError):
        restart.start_many(token)                 # 한 번 쓴 계획은 다시 못 쓴다
    with pytest.raises(ValueError):               # 이미 예약된 세션은 새 묶음에서 제외된다
        restart.preview_many(["a"])


def test_start_many_refuses_when_a_session_changed_after_review(fake, monkeypatch):
    token = restart.preview_many(["a", "d"])["token"]
    real = contexts.identify
    monkeypatch.setattr(contexts, "identify", lambda n: {**real(n), "identity": "other"} if n == "d" else real(n))
    with pytest.raises(ValueError):
        restart.start_many(token)
    assert not fake and not restart._jobs, "하나라도 바뀌면 아무것도 시작하지 않는다"


def test_cancel_batch_only_cancels_waiting(fake):
    status = restart.start_many(restart.preview_many(["a", "d"])["token"])
    first, second = (j["id"] for j in status["jobs"])
    restart._set(first, state="restarting")
    out = restart.cancel_batch(status["id"])
    states = {j["id"]: j["state"] for j in out["jobs"]}
    assert states == {first: "restarting", second: "cancelled"}
    assert out["state"] == "running"
    restart._set(first, state="resumed", finished_at=time.time())
    assert restart.batch_status(status["id"])["state"] == "finished"


def test_run_never_restarts_without_a_gate_slot(monkeypatch):
    """끄고 켜는 자리(동시 상한)를 못 잡으면 조건이 맞아도 칸에 손대지 않고 기다리다 시간 초과로 끝난다."""
    monkeypatch.setattr(contexts, "identify", lambda n: _ctx(n))
    monkeypatch.setattr(restart, "_owner", lambda ctx: {"session_id": SID, "status": "idle"})
    monkeypatch.setattr(restart, "_empty_prompt", lambda ctx: True)
    monkeypatch.setattr(restart.pane_input, "human_typing", lambda *a: False)
    touched = []
    monkeypatch.setattr(restart.pane_input, "lock", lambda pane: touched.append(pane) or threading.Lock())
    monkeypatch.setattr(restart.time, "sleep", lambda s: None)
    gate = threading.BoundedSemaphore(1)
    gate.acquire()
    with restart._lock:
        restart._jobs["j1"] = {"id": "j1", "session": "a", "state": "waiting", "created_at": time.time()}
    try:
        restart._run("j1", {"session": "a", "identity": "id-a", "sid": SID, "argv": ["claude"]}, wait=0.05, gate=gate)
        job = restart.status("j1")
        assert job["state"] == "failed" and "시간이 초과" in job["reason"]
        assert touched == [], "자리를 못 잡았으면 칸 잠금조차 잡지 않는다"
        assert gate.acquire(blocking=False) is False, "남이 잡은 자리를 풀지 않는다"
    finally:
        gate.release()
        with restart._lock:
            restart._jobs.pop("j1", None)


def test_remote_batch_needs_target_approval(fake):
    from routes import agent_config as routes
    plan = routes._remote("restart-batch-preview", {"sessions": ["a"]}, "peer-a")
    assert plan["token"]
    with pytest.raises(ValueError):
        routes._remote("restart-batch-start", {"token": plan["token"]}, "peer-a")   # 직접 시작은 못 한다
    pending = routes._remote("request", {"action": "restart-batch-start", "payload": {"token": plan["token"]}}, "peer-a")
    assert pending["status"] == "pending" and not fake
    assert any(r["action"] == "restart-batch-start" for r in routes.pending_requests())
