"""같은 폴더의 Codex 여러 개를 칸 제목의 대화 이름으로 가르는 규칙(codex_threads)과 그 결과를 쓰는 훅 라우트."""

import json
import time

import pytest
from starlette.testclient import TestClient

import agent_status as A
import codex_threads as T
import fsguard
import main
import pane_resolve
import tmux_runner
import vt_paths
from routes import agents as R
from tmux_runner import PaneInfo


def pane(session, title="", command="codex", path="/w/proj", pid=1):
    return PaneInfo(session=session, command=command, pid=pid, path=path, pane_id="%" + session[-1], title=title)


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    A._state.clear()
    T._index_cache.clear()
    R._attribution_log.clear()
    monkeypatch.setattr(T, "_argv_cache", (time.monotonic() + 3600, {1: 0}, []))   # 실제 ps를 읽지 않는다
    yield
    A._state.clear()


KNOWN = {"a": "fix login", "b": "write docs"}


# ── 제목 ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("title", [
    "fix login | proj", "⠸ fix login | proj", "[ ! ] Action Required | fix login | proj",
    "[ . ] Action Required | fix login | proj", "proj | fix login", "fix login", "⠙  fix   login | proj"])
def test_title_shows_the_name(title):
    assert T.shows(pane("p1", title), "fix login")


@pytest.mark.parametrize("title", ["fix login page | proj", "prefix login | proj", "proj", "", "fix log… | proj"])
def test_partial_names_do_not_match(title):
    assert not T.shows(pane("p1", title), "fix login")


LONG = "Terminal window title truncation behaviour for very long conversation names in Codex"


def test_long_name_cut_by_codex_matches():
    """0.180.0 실측 제목. 짧게 잘린 조각은 다른 대화와 구분되지 않아 믿지 않는다."""
    assert T.shows(pane("p1", "⠸ Terminal window title truncation behaviour fo... | proj"), LONG)
    assert not T.shows(pane("p1", "Terminal window... | proj"), LONG)
    assert not T.shows(pane("p1", "Terminal window title truncation behaviour of... | proj"), LONG)


def test_long_names_with_the_same_beginning_are_not_evidence():
    known = {"a": LONG, "b": LONG + " (2)"}
    panes = [pane("p1", LONG[:45] + "... | proj"), pane("p2", "proj")]
    assert T.locate(panes, "a", "/w/proj", known) == (None, None)


def test_name_equal_to_the_folder_is_no_evidence():
    assert not T.shows(pane("p1", "proj"), "proj")


def test_name_containing_the_separator():
    assert T.shows(pane("p1", "⠸ a | b | proj"), "a | b")


# ── 판정 순서 ──────────────────────────────────────────────────────────────
def test_title_separates_two_sessions_in_one_folder():
    panes = [pane("p1", "⠸ fix login | proj"), pane("p2", "write docs | proj")]
    assert T.locate(panes, "a", "/w/proj", KNOWN) == ("p1", "thread-title")
    assert T.locate(panes, "b", "/w/proj", KNOWN) == ("p2", "thread-title")


def test_title_beats_an_old_binding():
    panes = [pane("p1", "write docs | proj"), pane("p2", "fix login | proj")]
    assert T.locate(panes, "a", "/w/proj", KNOWN, bound="p1") == ("p2", "thread-title")


def test_binding_to_a_pane_showing_another_conversation_is_dropped():
    panes = [pane("p1", "write docs | proj"), pane("p2", "proj"), pane("p3", "proj")]
    assert T.locate(panes, "x", "/w/proj", KNOWN, bound="p1") == (None, None)
    assert T.locate(panes, "x", "/w/proj", KNOWN, bound="p2") == ("p2", "bound")


def test_same_name_twice_is_not_title_evidence():
    known = {"a": "fix login", "z": "fix login"}
    panes = [pane("p1", "fix login | proj"), pane("p2", "proj")]
    assert T.locate(panes, "a", "/w/proj", known) == (None, None)
    assert T.locate(panes, "a", "/w/proj", known, bound="p1") == ("p1", "bound")


def test_elimination_only_when_the_others_are_proven_by_title():
    panes = [pane("p1", "fix login | proj"), pane("p2", "proj")]
    assert T.locate(panes, "new", "/w/proj", KNOWN) == ("p2", T.WEAK)
    assert T.locate([pane("p1", "proj"), pane("p2", "proj")], "new", "/w/proj", KNOWN) == (None, None)


def test_guess_stays_a_guess_while_only_bound():
    panes = [pane("p1", "proj"), pane("p2", "proj")]
    assert T.locate(panes, "new", "/w/proj", {}, bound="p1", bound_weak=True) == ("p1", T.WEAK)


def test_resume_argv_names_the_pane(monkeypatch):
    monkeypatch.setattr(T, "_argv_cache", (time.monotonic() + 3600, {50: 20, 20: 1}, [
        (50, ["/x/codex", "--yolo", "resume", "a"])]))
    panes = [pane("p1", "proj", pid=10), pane("p2", "proj", pid=20)]
    assert T.locate(panes, "a", "/w/proj", {}) == ("p2", "thread-argv")
    assert T.locate(panes, "b", "/w/proj", {}) == (None, None)


def test_shell_panes_are_ignored_and_unique_folder_still_works():
    panes = [pane("p1", "", command="zsh"), pane("p2", "")]
    assert T.locate(panes, "a", "/w/proj", {}) == ("p2", "cwd")
    assert T.locate([pane("p1", "fix login | proj", command="zsh")], "a", "/w/proj", KNOWN) == (None, None)


# ── 이름 파일 ──────────────────────────────────────────────────────────────
@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path / "codex"
    (root / "sessions").mkdir(parents=True)
    monkeypatch.setenv("VT_CODEX_HOME", str(root))
    return root


def write(home, *rows):
    (home / "session_index.jsonl").write_text(
        "".join((r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)) + "\n" for r in rows), encoding="utf-8")


def test_names_last_line_wins_and_bad_lines_are_skipped(home):
    write(home, {"id": "a", "thread_name": "old"}, "{broken", "[]", {"id": 3, "thread_name": "x"},
          {"id": "b", "thread_name": None}, {"id": "a", "thread_name": "새  이름"})
    assert T.names(None) == {"a": "새 이름"}
    assert T.names(str(home / "sessions" / "2026" / "r.jsonl")) == {"a": "새 이름"}


def test_names_follow_file_changes_and_missing_file_is_empty(home):
    assert T.names(None) == {}
    write(home, {"id": "a", "thread_name": "one"})
    assert T.names(None) == {"a": "one"}
    write(home, {"id": "a", "thread_name": "longer"})
    assert T.names(None) == {"a": "longer"}


def test_only_known_codex_homes_are_read(home, tmp_path):
    other = tmp_path / "other"
    (other / "sessions").mkdir(parents=True)
    write(other, {"id": "a", "thread_name": "x"})
    assert T.names(str(other / "sessions" / "r.jsonl")) == {}
    with pytest.raises(fsguard.FsDenied):
        fsguard.codex_index_path(str(home / "elsewhere" / "r.jsonl"))
    (home / "session_index.jsonl").symlink_to(other / "session_index.jsonl")
    assert T.names(None) == {}


def test_managed_profile_home_is_read(home):
    prof = vt_paths.state_dir() / "agent-profiles" / "0f" / "codex"
    (prof / "sessions").mkdir(parents=True, exist_ok=True)
    write(prof, {"id": "p", "thread_name": "in profile"})
    assert T.names(str(prof / "sessions" / "r.jsonl")) == {"p": "in profile"}


def test_oversized_index_reads_the_tail(home, monkeypatch):
    monkeypatch.setattr(T, "_MAX_INDEX", 120)
    write(home, *({"id": f"i{n}", "thread_name": f"name {n}"} for n in range(20)))
    got = T.names(None)
    assert got["i19"] == "name 19" and "i0" not in got


def test_get_all_panes_reads_the_title(monkeypatch):
    line = "s\tcodex\t7\t/w\t%1\t\t\t11\tfix\tlogin | w"
    monkeypatch.setattr(tmux_runner, "run_text", lambda *a, **k: line + "\n" + "t\tzsh\t8\t/w\t%2\t\t\t11\t\n")
    a, b = tmux_runner.get_all_panes()
    assert (a.title, a.active, b.title, b.active) == ("fix\tlogin | w", True, "", True)


# ── 훅 라우트 ──────────────────────────────────────────────────────────────
@pytest.fixture
def live(home, monkeypatch):
    """탭 둘이 같은 폴더에 있는 Codex. `panes`와 이름 파일을 시험이 바꾼다."""
    panes = [pane("p1", "fix login | proj"), pane("p2", "proj")]
    monkeypatch.setattr(tmux_runner, "get_all_panes", lambda: list(panes))
    monkeypatch.setattr(tmux_runner, "VT_TMUX_SOCKET", "fsh")
    monkeypatch.setattr(R, "CODEX_RECHECK_AT", (0.05, 0.1, 0.2))
    write(home, {"id": "a", "thread_name": "fix login"})
    with TestClient(main.app) as client:
        def send(event, sid, **payload):
            return client.post("/api/agent/event", json={
                "event": event, "agent": "codex", "pane": "%5", "tmux": "/tmp/tmux-501/fsh,1,0", "ts": time.time_ns(),
                "payload": {"session_id": sid, "cwd": "/w/proj", **payload}}).json()
        yield panes, home, send, client


def until(fn, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.02)
    return False


def test_server_restart_reconnects_by_title(live):
    _, _, send, _ = live
    out = send("pre", "a", tool_name="Bash")
    assert (out["resolved_by"], out["state"]["tmux_session"]) == ("thread-title", "p1")


def test_new_conversation_in_the_same_pane_takes_over(live):
    """`/new` — 옛 대화의 SessionEnd는 30분 뒤에야 온다."""
    panes, home, send, _ = live
    panes[1].command = "zsh"
    send("prompt", "a")
    send("stop", "a")
    panes[0].title = "proj"
    assert send("prompt", "b")["resolved_by"] == "ignored", "이름이 생기기 전에는 누구의 칸인지 모른다"
    write(home, {"id": "a", "thread_name": "fix login"}, {"id": "b", "thread_name": "write docs"})
    panes[0].title = "⠸ write docs | proj"
    assert until(lambda: A.status_for_session("p1") == A.WORKING), "다음 훅이 없어도 다시 판정한다"
    assert A._owner_entry("p1")["session_id"] == "b"
    # 옛 대화로 돌아가면 다시 넘겨받는다.
    panes[0].title = "fix login | proj"
    assert send("prompt", "a")["state"]["tmux_session"] == "p1"
    assert A._owner_entry("p1")["session_id"] == "a"


def test_background_conversation_cannot_take_the_pane_back(live):
    panes, home, send, _ = live
    panes[1].command = "zsh"
    write(home, {"id": "a", "thread_name": "fix login"}, {"id": "b", "thread_name": "write docs"})
    send("prompt", "a")
    panes[0].title = "write docs | proj"
    send("prompt", "b")
    assert send("pre", "a", tool_name="Bash")["resolved_by"] == "ignored"
    assert A._owner_entry("p1")["session_id"] == "b"


def test_ambiguous_conversation_and_its_subagents_attach_once_named(live):
    panes, home, send, _ = live
    panes[0].title = "proj"
    first = send("prompt", "b")
    assert first["resolved_by"] == "ambiguous" and not first["state"].get("tmux_session")
    send("subagent_start", "b", agent_id="c1")
    write(home, {"id": "b", "thread_name": "write docs"})
    panes[1].title = "write docs | proj"
    assert until(lambda: A.status_for_session("p2") == A.WORKING)
    assert list(A._owner_entry("p2")["_subagents"]) == ["c1"]
    assert "b" not in R._codex_pending


def test_guessed_pane_is_shown_but_never_drives_the_queue(live, monkeypatch):
    import queue_runner
    calls = []
    monkeypatch.setattr(queue_runner, "schedule_drain", lambda **kw: calls.append(kw) or True)
    panes, home, send, _ = live
    assert send("prompt", "b")["resolved_by"] == T.WEAK
    assert A.status_for_session("p2") == A.WORKING
    out = send("stop", "b")
    assert out["resolved_by"] == T.WEAK and out["queue_scheduled"] is False and calls == []
    write(home, {"id": "a", "thread_name": "fix login"}, {"id": "b", "thread_name": "write docs"})
    panes[1].title = "write docs | proj"
    send("prompt", "b")
    assert send("stop", "b")["queue_scheduled"] is True
    assert [c["session"] for c in calls] == ["p2"]


def test_attribution_is_logged_only_when_it_changes(live, caplog, monkeypatch):
    monkeypatch.setattr(R.hook_identity, "classify", lambda *a, **k: (R.hook_identity.FOREIGN, None))
    _, _, send, _ = live
    with caplog.at_level("INFO", logger="routes.agents"):
        for _ in range(3):
            send("pre", "a", tool_name="Bash")
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("훅 ")]
    assert len(lines) == 1 and "fix login" not in lines[0]


def test_claude_pane_evidence_does_not_bypass_the_owner_rule():
    """`how="pane"`은 프로세스 확인이 아니다 — 같은 pane을 물려받은 자식도 pane을 보낸다."""
    A.on_event("pre", {"session_id": "main"}, session="p1", agent="claude", how="pane")
    assert A.on_event("pre", {"session_id": "child"}, session="p1", agent="claude", how="pane") is None


def test_resolve_without_codex_index_keeps_the_folder_rule(home, monkeypatch):
    monkeypatch.setattr(tmux_runner, "get_all_panes", lambda: [pane("p1"), pane("p2", path="/w/other")])
    assert pane_resolve.resolve(None, None, "/w/other", agent="codex", sid="z") == ("p2", "cwd")
