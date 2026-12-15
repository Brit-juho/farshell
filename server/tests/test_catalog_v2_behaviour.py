"""카탈로그 v2 동작(세션 로직 점검 단계 2): 목록 정렬·검색, 보이는 이름(별칭), 자동 보관, 종료로 표시, 자동 별칭."""

import time

import pytest


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("VT_STATE_DIR", str(home / "state"))
    monkeypatch.setenv("VT_BROWSE_ROOTS", str(home))
    from session_catalog import db
    db.snapshot()
    return db


def _item(key, name, cwd=""):
    return {"physical_key": key, "tmux_id": key.split(":")[0], "name": name, "origin": "local", "cwd": cwd, "panes": []}


def _reconcile(*items, epoch="e"):
    from session_catalog import inventory
    inventory.reconcile({"complete": True, "epoch": epoch, "sessions": list(items)})


def _sessions(db, **kw):
    return {r["name"]: r for r in db.snapshot(**kw)["sessions"]}


def test_activity_order_cursor_and_search(catalog):
    db = catalog
    for i in range(5):
        _reconcile(_item(f"${i}:{i}", f"s{i}"))
    _reconcile()   # 모두 종료
    from session_catalog.db import database
    with database(write=True) as con:
        for i in range(5):
            con.execute("UPDATE sessions SET last_activity=? WHERE title=?", (1000 + i, f"s{i}"))
    first = db.snapshot(order="activity", limit=2, meta=False)
    assert [r["name"] for r in first["sessions"]] == ["s4", "s3"]
    assert "projects" not in first
    second = db.snapshot(order="activity", limit=2, cursor=first["next"], meta=False)
    assert [r["name"] for r in second["sessions"]] == ["s2", "s1"]
    third = db.snapshot(order="activity", limit=2, cursor=second["next"], meta=False)
    assert [r["name"] for r in third["sessions"]] == ["s0"] and third["next"] is None
    assert [r["name"] for r in db.snapshot(order="activity", q="s3")["sessions"]] == ["s3"]
    assert db.snapshot(order="activity", q="100%")["sessions"] == []   # % 는 글자 그대로


@pytest.mark.parametrize("kw", [{"order": "x"}, {"order": "activity", "cursor": "bad"}, {"order": "id", "cursor": "1:" + "a" * 32},
                                {"project": "nope"}, {"q": "x" * 201}])
def test_bad_list_arguments_are_refused(catalog, kw):
    with pytest.raises(catalog.Refused):
        catalog.snapshot(**kw)


def test_last_user_text_only_for_local(catalog):
    from session_catalog.db import database
    _reconcile(_item("$1:1", "w"))
    with database(write=True) as con:
        con.execute("INSERT INTO sources(id,provider,root,scope,enabled,created) VALUES('s','claude','/x','l',1,1)")
        con.execute("INSERT INTO conversations(id,host,provider,scope,native_id,title,created,updated) VALUES(?,'h','claude','l','n','제목',1,1)", ("c" * 32,))
        rid = con.execute("SELECT id FROM runtimes").fetchone()[0]
        con.execute("INSERT INTO conversation_executions VALUES(?,?,'%1',1)", ("c" * 32, rid))
        con.execute("INSERT INTO conversation_local(conversation_id,last_user_text,user_message_count,updated) VALUES(?,'고쳐줘',3,1)", ("c" * 32,))
    row = _sessions(catalog)["w"]
    assert (row["provider"], row["conversation_title"], row["conversation_count"], row["last_user_text"]) == ("claude", "제목", 1, "고쳐줘")
    assert "last_user_text" not in _sessions(catalog, local=False)["w"]


def test_alias_does_not_follow_tmux_rename_and_auto_name_uses_the_place(catalog):
    """2026-11 설계: tmux 이름은 ID라 별칭이 따라가지 않는다. 자동으로 되돌리면 자리(저장소) 기준 이름, 자리가 없으면 그대로."""
    db = catalog
    _reconcile(_item("$1:1", "app"))
    sid = db.snapshot()["sessions"][0]["id"]
    _reconcile(_item("$1:1", "app-renamed"))
    row = db.snapshot()["sessions"][0]
    assert (row["title"], row["name_source"]) == ("app", "auto")
    db.edit_session(sid, row["revision"], title="결제 버그")
    row = db.snapshot()["sessions"][0]
    assert (row["title"], row["name_source"]) == ("결제 버그", "human")
    db.edit_session(sid, row["revision"], auto_name=True)
    row = db.snapshot()["sessions"][0]
    assert (row["title"], row["name_source"]) == ("결제 버그", "auto")


def test_new_random_id_session_gets_its_alias_from_the_request_or_the_folder(catalog, tmp_path):
    import session_names
    db = catalog
    session_names.request_alias("s-0000aaaa", "결제 화면")
    repo = _git_repo(tmp_path / "home" / "farshell")
    _reconcile(_item("$1:1", "s-0000aaaa"), _item("$2:2", "s-0000bbbb", str(repo)), _item("$3:3", "s-0000cccc", str(repo)))
    titles = {r["name"]: r["title"] for r in db.snapshot()["sessions"]}
    assert titles["s-0000aaaa"] == "결제 화면"
    assert sorted([titles["s-0000bbbb"], titles["s-0000cccc"]]) == ["farshell", "farshell-1"]


def test_auto_archive_uses_last_activity_and_cleans_orphans(catalog):
    db = catalog
    from session_catalog.db import database
    _reconcile(_item("$1:1", "old"), _item("$2:2", "live"))
    _reconcile(_item("$2:2", "live"))
    now = time.time()
    with database(write=True) as con:
        con.execute("UPDATE sessions SET last_activity=? WHERE title='old'", (now - 40 * 86400,))
        con.execute("UPDATE sessions SET last_activity=? WHERE title='live'", (now - 40 * 86400,))
        con.execute("INSERT INTO sessions(id,host,title,origin,created,updated) VALUES(?,'h','orphan','local',?,?)", ("f" * 32, now - 2 * 86400, now - 2 * 86400))
    assert db.auto_archive(now) == 2   # old(종료 + 40일) + orphan(실행 기록 없음 + 하루 넘음). live는 실행 중
    archived = {r["title"] for r in db.snapshot(archived=True)["sessions"]}
    assert archived == {"old", "orphan"}


def test_dismiss_marks_an_unknown_run_ended_and_a_return_revives_it(catalog):
    db = catalog
    from session_catalog.db import database
    _reconcile(_item("$1:1", "w"))
    from session_catalog import inventory
    inventory.reconcile({"complete": False, "sessions": []})   # 상태 모름
    row = db.snapshot()["sessions"][0]
    with pytest.raises(db.Refused, match="runtime_state_known"):
        db.dismiss_runtime(row["id"], row["revision"])          # 아직 10분 안 됨
    with database(write=True) as con:
        con.execute("UPDATE runtimes SET observed=?", (time.time() - 3600,))
    db.dismiss_runtime(row["id"], row["revision"])
    assert db.snapshot()["sessions"][0]["execution_state"] == "dismissed"
    _reconcile(_item("$1:1", "w"))                               # 사실 살아 있었다 → 되살아난다(충돌 아님)
    row = db.snapshot()["sessions"][0]
    assert row["execution_state"] == "running" and row["dismissed_at"] is None


def test_cli_start_names_an_auto_session_after_its_repository(catalog, tmp_path, monkeypatch):
    import subprocess
    import agent_status
    from session_history import worker
    repo = tmp_path / "home" / "farshell"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    _reconcile(_item("$1:1", "home"))
    entry = {"session_id": "n", "tmux_session": "home", "agent": "claude", "_tmux_uid": "$1", "cwd": str(repo),
             "_session_start_at": 5.0, "updated_at": time.time()}
    monkeypatch.setattr(agent_status, "visible_state", lambda: {"x": entry})
    monkeypatch.setattr(worker, "_NAMED", {})
    worker.Collector.track_sessions()
    row = catalog.snapshot()["sessions"][0]
    assert (row["title"], row["name"]) == ("farshell", "home"), "보이는 이름만 바뀌고 tmux 이름은 그대로"
    assert row["last_activity"] >= entry["updated_at"] - 1
    # 사람이 이름을 붙이면 다음 CLI 시작에도 건드리지 않는다.
    catalog.edit_session(row["id"], row["revision"], title="내 이름")
    entry["_session_start_at"] = 6.0
    worker.Collector.track_sessions()
    assert catalog.snapshot()["sessions"][0]["title"] == "내 이름"


def test_cli_start_rename_can_be_turned_off(catalog, tmp_path, monkeypatch):
    import agent_status
    from session_history import worker
    catalog.configure({"auto_name": False})
    _reconcile(_item("$1:1", "home"))
    monkeypatch.setattr(agent_status, "visible_state", lambda: {"x": {"session_id": "n", "tmux_session": "home", "agent": "claude",
                                                                      "_tmux_uid": "$1", "cwd": str(tmp_path), "_session_start_at": 1.0}})
    monkeypatch.setattr(worker, "_NAMED", {})
    worker.Collector.track_sessions()
    assert catalog.snapshot()["sessions"][0]["title"] == "home"
    assert catalog.snapshot()["auto_name"] is False


def test_branch_at_end_is_recorded_when_a_run_stops(catalog):
    from session_catalog.db import database
    _reconcile(_item("$1:1", "w"))
    with database(write=True) as con:
        con.execute("INSERT INTO workspaces(id,project_id,path,kind,branch,incarnation) VALUES(?,NULL,'/r','checkout','feat/x','1:1')", ("9" * 32,))
        con.execute("UPDATE sessions SET workspace_id=?", ("9" * 32,))
    _reconcile()
    assert catalog.snapshot()["sessions"][0]["branch_at_end"] == "feat/x"


# --- 세션 로직 점검 단계 4: 배치 재시도·승격(L3) ---------------------------------------------------

def _git_repo(path):
    import subprocess
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    return path


def _placement(db_module, name):
    from session_catalog.db import database
    with database() as con:
        return con.execute("SELECT w.kind, p.kind AS pk, p.name FROM sessions s LEFT JOIN workspaces w ON w.id=s.workspace_id"
                           " LEFT JOIN projects p ON p.id=w.project_id WHERE s.title=?", (name,)).fetchone()


def _fresh_places(monkeypatch, settle=0.0):
    from session_catalog import inventory
    monkeypatch.setattr(inventory, "_place_cache", {})
    monkeypatch.setattr(inventory, "_pending", {})
    monkeypatch.setattr(inventory, "SETTLE", settle)
    monkeypatch.setattr(inventory, "_agent_cli", lambda name: None)
    return inventory


def test_a_shell_session_follows_its_folder_after_it_settles(catalog, tmp_path, monkeypatch):
    """저장소 2차(설계 §3.3): 셸만 있는 세션은 지금 위치를 따른다 — 같은 자리가 SETTLE초 이어질 때."""
    inventory = _fresh_places(monkeypatch, settle=3600.0)
    home = tmp_path / "home"
    repo = _git_repo(home / "farshell")
    other = _git_repo(home / "other")
    _reconcile(_item("$1:1", "w", str(home)))
    assert tuple(_placement(catalog, "w"))[:2] == ("directory", "directory")
    _reconcile(_item("$1:1", "w", str(repo)))                       # 처음 본 새 자리 — 아직 안 옮긴다
    assert tuple(_placement(catalog, "w"))[:2] == ("directory", "directory")
    monkeypatch.setattr(inventory, "SETTLE", 0.0)
    _reconcile(_item("$1:1", "w", str(repo)))
    assert tuple(_placement(catalog, "w")) == ("checkout", "git", "farshell")
    _reconcile(_item("$1:1", "w", str(other)))
    assert tuple(_placement(catalog, "w")) == ("checkout", "git", "other"), "다른 저장소로 가면 따라간다(고정 없음)"


def test_session_list_carries_the_runtime_that_attach_checks(catalog, tmp_path):
    """세션 목록(`/api/tmux/sessions`의 catalog)이 attach가 요구하는 짝(catalog_id + runtime_id)을 함께 싣는다.
    runtime_id가 빠지면 목록에서 아직 안 연 세션을 누를 때 attach가 400(invalid_id)으로 거절했다(2.12.0~2.12.1)."""
    from session_catalog.db import database
    _reconcile(_item("$1:1", "w", str(tmp_path)))
    row = catalog.homes(["$1:1"])["$1:1"]
    with database() as con:
        live = con.execute("SELECT id FROM runtimes WHERE session_id=? AND ended IS NULL", (row["catalog_id"],)).fetchone()
    assert row["runtime_id"] == live["id"], "attach의 runtime_changed 검사(resolve_runtime)가 보는 그 실행 회차"


def test_a_running_cli_places_the_session_at_once_and_registers_the_project(catalog, tmp_path, monkeypatch):
    inventory = _fresh_places(monkeypatch, settle=3600.0)
    home = tmp_path / "home"
    repo = _git_repo(home / "farshell")
    _reconcile(_item("$1:1", "w", str(home)))
    monkeypatch.setattr(inventory, "_agent_cli", lambda name: {"cwd": str(repo), "started": time.time()})
    # CLI를 저장소에서 켰다 — pane의 위치는 전면 프로세스(CLI)의 작업 폴더라 저장소다. 셸 기다림 없이 바로 따른다.
    _reconcile(_item("$1:1", "w", str(repo)))
    assert tuple(_placement(catalog, "w")) == ("checkout", "git", "farshell")
    from session_catalog.db import database
    with database() as con:
        p = con.execute("SELECT registered,removed FROM projects WHERE name='farshell'").fetchone()
    assert p["registered"] is not None and p["removed"] is None
    home_of = catalog.homes(["$1:1"])["$1:1"]["home"]
    assert home_of["registered"] is True and home_of["name"] == "farshell"


def test_a_removed_project_is_revived_only_by_a_cli_started_after_removal(catalog, tmp_path, monkeypatch):
    inventory = _fresh_places(monkeypatch)
    repo = _git_repo(tmp_path / "home" / "farshell")
    started = time.time() - 100
    monkeypatch.setattr(inventory, "_agent_cli", lambda name: {"cwd": str(repo), "started": started})
    _reconcile(_item("$1:1", "w", str(repo)))
    from session_catalog.db import database
    with database(write=True) as con:
        con.execute("UPDATE projects SET removed=? WHERE name='farshell'", (time.time() - 10,))
    _reconcile(_item("$1:1", "w", str(repo)))
    assert catalog.homes(["$1:1"])["$1:1"]["home"]["registered"] is False, "제거 전에 켠 CLI가 돌고 있어도 되살리지 않는다"
    monkeypatch.setattr(inventory, "_agent_cli", lambda name: {"cwd": str(repo), "started": time.time()})
    _reconcile(_item("$1:1", "w", str(repo)))
    assert catalog.homes(["$1:1"])["$1:1"]["home"]["registered"] is True


def test_a_shell_in_an_unregistered_repository_is_not_a_listed_project(catalog, tmp_path, monkeypatch):
    _fresh_places(monkeypatch)
    repo = _git_repo(tmp_path / "home" / "farshell")
    _reconcile(_item("$1:1", "w", str(repo)))
    home_of = catalog.homes(["$1:1"])["$1:1"]["home"]
    assert home_of["name"] == "farshell" and home_of["registered"] is False, "셸로 들어간 것만으로는 저장소가 생기지 않는다"


def test_a_failed_first_placement_is_retried(catalog, tmp_path, monkeypatch):
    inventory = _fresh_places(monkeypatch)
    repo = _git_repo(tmp_path / "home" / "farshell")
    real = inventory.inspect_workspace
    monkeypatch.setattr(inventory, "inspect_workspace", lambda cwd: None)    # Git 일시 실패
    _reconcile(_item("$1:1", "w", str(repo)))
    assert _placement(catalog, "w")["kind"] is None
    monkeypatch.setattr(inventory, "inspect_workspace", real)
    inventory._place_cache.clear()          # 실패 기억(_FAIL_TTL)이 지난 뒤
    _reconcile(_item("$1:1", "w", str(repo)))
    assert tuple(_placement(catalog, "w")) == ("checkout", "git", "farshell")


def test_a_git_error_is_not_mistaken_for_outside_a_repository(catalog, tmp_path, monkeypatch):
    import subprocess
    from session_catalog import inventory
    repo = _git_repo(tmp_path / "home" / "farshell")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 128, b"", b"fatal: unable to read index"))
    assert inventory.inspect_workspace(str(repo)) is None
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 128, b"", b"fatal: not a git repository"))
    assert inventory.inspect_workspace(str(repo))["kind"] == "directory"


def test_a_folder_that_becomes_a_repository_in_place_is_followed(catalog, tmp_path, monkeypatch):
    """빈 폴더에서 시작해 그 자리에서 `git init`을 한 세션 — 「저장소 밖」 결과는 _DIR_TTL 뒤 다시 본다."""
    import subprocess
    inventory = _fresh_places(monkeypatch)
    folder = tmp_path / "home" / "newproj"
    folder.mkdir(parents=True)
    _reconcile(_item("$1:1", "w", str(folder)))
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    _reconcile(_item("$1:1", "w", str(folder)))
    assert _placement(catalog, "w")["pk"] == "directory", "캐시 동안은 다시 보지 않는다"
    inventory._place_cache.clear()
    _reconcile(_item("$1:1", "w", str(folder)))
    assert tuple(_placement(catalog, "w")) == ("checkout", "git", "newproj")


# --- 세션 로직 점검 단계 5: 이어서 시작 미리보기 ----------------------------------------------------

def test_resume_preview_names_the_folder_and_next_free_name_without_creating(catalog, tmp_path, monkeypatch):
    import tmux_runner
    from session_catalog import lifecycle
    from session_catalog.db import database
    repo = _git_repo(tmp_path / "home" / "farshell")
    _reconcile(_item("$1:1", "farshell", str(repo)))
    _reconcile()                                            # 끝났다
    sid = catalog.snapshot()["sessions"][0]["id"]
    with database(write=True) as con:
        con.execute("INSERT INTO sources(id,provider,root,scope,enabled,created) VALUES('s','claude','/x','l',1,1)")
        con.execute("INSERT INTO conversations(id,host,provider,scope,native_id,title,created,updated,cwd) VALUES(?,'h','claude','l','n','결제 버그',1,1,?)",
                    ("c" * 32, str(repo)))
        rid = con.execute("SELECT id FROM runtimes").fetchone()[0]
        con.execute("INSERT INTO conversation_executions VALUES(?,?,'%1',1)", ("c" * 32, rid))
    monkeypatch.setattr(lifecycle, "resume_target", lambda db, s: "c" * 32)
    created = []
    monkeypatch.setattr(tmux_runner, "has_session", lambda name: name == "farshell")   # farshell은 이미 있다
    monkeypatch.setattr(tmux_runner, "run", lambda *a, **k: created.append(a) or (0, b"", b""))
    out = lifecycle.resume_preview(sid)
    # 미리보기는 새 세션이 받을 **별칭**이다(ID는 랜덤). 살아 있는 세션이 `farshell`을 쓰고 있으면 번호가 붙는다.
    assert out == {"resumable": True, "conversation_id": "c" * 32, "conversation_title": "결제 버그", "provider": "claude",
                   "folder": "farshell", "name": "farshell"}
    _reconcile(_item("$9:9", "farshell", str(repo)))
    assert lifecycle.resume_preview(sid)["name"] == "farshell-1"
    assert created == [], "미리보기는 아무것도 만들지 않는다"


def test_resume_preview_without_a_conversation_or_session(catalog, monkeypatch):
    from session_catalog import lifecycle
    _reconcile(_item("$1:1", "w"))
    _reconcile()
    sid = catalog.snapshot()["sessions"][0]["id"]
    monkeypatch.setattr(lifecycle, "resume_target", lambda db, s: None)
    assert lifecycle.resume_preview(sid) == {"resumable": False, "conversation_id": None}
    with pytest.raises(catalog.Refused, match="session_not_found"):
        lifecycle.resume_preview("f" * 32)


def test_archive_search_by_folder_and_counts_per_repository(catalog, tmp_path, monkeypatch):
    """보관함: 폴더 경로로도 찾고, 저장소별 개수(칩)를 함께 준다(세션 로직 점검 단계 6)."""
    from session_catalog.db import database
    from session_catalog import inventory
    _fresh_places(monkeypatch)
    a = _git_repo(tmp_path / "home" / "alpha")
    b = _git_repo(tmp_path / "home" / "beta")
    _reconcile(_item("$1:1", "s1", str(a)), _item("$2:2", "s2", str(a)), _item("$3:3", "s3", str(b)), _item("$4:4", "s4", str(tmp_path / "home")))
    _reconcile()
    with database(write=True) as con:
        con.execute("UPDATE sessions SET archived=1")
    snap = catalog.snapshot(archived=True, order="activity")
    pid = {p["name"]: p["id"] for p in snap["projects"] if p["kind"] == "git"}
    assert snap["project_counts"] == {pid["alpha"]: 2, pid["beta"]: 1, "_none": 1}
    assert {r["name"] for r in catalog.snapshot(archived=True, order="activity", q=str(b))["sessions"]} == {"s3"}
    assert {r["name"] for r in catalog.snapshot(archived=True, order="activity", project=pid["alpha"])["sessions"]} == {"s1", "s2"}


def test_a_cli_in_an_auto_hidden_project_lifts_it(catalog, tmp_path, monkeypatch):
    inventory = _fresh_places(monkeypatch)
    repo = _git_repo(tmp_path / "home" / "farshell")
    monkeypatch.setattr(inventory, "_agent_cli", lambda name: {"cwd": str(repo), "started": time.time()})
    _reconcile(_item("$1:1", "w", str(repo)))
    from session_catalog.db import database
    with database(write=True) as con:
        con.execute("UPDATE projects SET hidden=2 WHERE name='farshell'")
    _reconcile(_item("$1:1", "w", str(repo)))
    assert catalog.homes(["$1:1"])["$1:1"]["home"]["hidden"] is False


def test_git_calls_per_reconcile_are_bounded_and_failures_are_remembered(catalog, tmp_path, monkeypatch):
    inventory = _fresh_places(monkeypatch)
    calls = []
    monkeypatch.setattr(inventory, "inspect_workspace", lambda cwd: calls.append(cwd))   # 늘 실패
    monkeypatch.setattr(inventory, "GIT_PER_RECONCILE", 2)
    items = [_item(f"${i}:{i}", f"s{i}", str(tmp_path / f"d{i}")) for i in range(5)]
    _reconcile(*items)                           # 새 세션 5개 — 첫 자리는 상한 밖(만들 때 한 번씩)
    calls.clear()
    _reconcile(*items)
    assert calls == [], "실패한 폴더는 잠깐 기억한다 — 다시 부르지 않는다"
    inventory._place_cache.clear()
    _reconcile(*items)
    assert len(calls) == 2, "관측 한 번에 새로 부르는 git은 상한까지만"


# ── 별칭은 살아 있는 세션끼리 겹치지 않는다 ──────────────────────────────────

def test_alias_must_be_unique_among_live_sessions(catalog):
    db = catalog
    _reconcile(_item("$1:1", "alpha"), _item("$2:2", "beta"))
    rows = _sessions(db)
    # 같은 별칭 거절(대소문자·공백 무시) — 다른 살아 있는 세션의 자동 별칭(tmux 이름)과도 겹치면 안 된다.
    with pytest.raises(db.Refused) as err:
        db.edit_session(rows["beta"]["id"], rows["beta"]["revision"], title="  ALPHA ")
    assert err.value.code == "alias_taken"
    db.edit_session(rows["beta"]["id"], rows["beta"]["revision"], title="결제 버그")
    with pytest.raises(db.Refused) as err:
        db.edit_session(rows["alpha"]["id"], rows["alpha"]["revision"], title="결제 버그")
    assert err.value.code == "alias_taken"
    # 살아 있는 다른 세션의 ID(tmux 이름)와 ID 모양, 제어·서식 문자도 거절한다.
    for bad in ("alpha", "s-0123abcd", "a\u202eb", "a\x7fb"):
        with pytest.raises(db.Refused):
            db.edit_session(rows["beta"]["id"], [r for r in db.snapshot()["sessions"] if r["name"] == "beta"][0]["revision"], title=bad)


def test_dead_session_may_share_alias_and_revival_gets_a_new_one(catalog):
    from session_catalog.db import database, unique_alias, live_alias_keys, alias_key
    db = catalog
    _reconcile(_item("$1:1", "alpha"), _item("$2:2", "beta"))
    rows = _sessions(db)
    db.edit_session(rows["alpha"]["id"], rows["alpha"]["revision"], title="작업")
    _reconcile(_item("$2:2", "beta"))   # alpha 종료
    dead = [r for r in db.snapshot()["sessions"] if r["name"] == "alpha"][0]
    # 끝난 세션끼리·살아 있는 세션과는 겹쳐도 된다.
    b = _sessions(db)["beta"]
    db.edit_session(b["id"], b["revision"], title="작업")
    with database() as con:
        assert alias_key("작업") in live_alias_keys(con)
        # 되살릴 때 쓰는 규칙: 겹치면 저장소 이름에 -@번호.
        assert unique_alias(con, "작업", dead["id"]) == "작업-1"
        assert unique_alias(con, "free", dead["id"]) == "free"


def test_new_session_alias_avoids_live_human_alias(catalog):
    db = catalog
    _reconcile(_item("$1:1", "alpha"))
    a = _sessions(db)["alpha"]
    db.edit_session(a["id"], a["revision"], title="gamma")
    _reconcile(_item("$1:1", "alpha"), _item("$3:3", "gamma"))
    titles = sorted(r["title"] if "title" in r else r["name"] for r in db.snapshot()["sessions"])
    assert len(set(t.casefold() for t in titles)) == len(titles)


def test_a_cli_session_stays_in_the_repository_it_was_launched_from(catalog, tmp_path, monkeypatch):
    """사용자 결정 5: 묶이는 저장소는 CLI를 실행한 곳(pane = CLI 프로세스의 작업 폴더). AI가 CLI 안에서 다른 저장소로 `cd`해
    훅 cwd가 바뀌어도 옮겨 가지 않고, 같은 저장소의 워크트리로 가면 그 갈래를 따른다. 지금 위치를 모르면 그대로 둔다."""
    import subprocess
    inventory = _fresh_places(monkeypatch)
    home = tmp_path / "home"
    repo = _git_repo(home / "farshell")
    other = _git_repo(home / "other")
    subprocess.run(["git", "-c", "user.email=a@acme", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x"], cwd=repo, check=True)
    lane = home / "farshell-lane"
    subprocess.run(["git", "worktree", "add", "-q", "-b", "lane", str(lane)], cwd=repo, check=True)
    hook = {"cwd": str(repo)}
    monkeypatch.setattr(inventory, "_agent_cli", lambda name: {"cwd": hook["cwd"], "started": time.time()})
    _reconcile(_item("$1:1", "w", str(repo)))
    assert tuple(_placement(catalog, "w")) == ("checkout", "git", "farshell")
    hook["cwd"] = str(other)                         # AI가 다른 저장소로 cd
    _reconcile(_item("$1:1", "w", str(repo)))
    assert tuple(_placement(catalog, "w")) == ("checkout", "git", "farshell")
    hook["cwd"] = str(lane)                          # 같은 저장소의 워크트리 — 작업 공간 행은 본 체크아웃 하나뿐이다
    _reconcile(_item("$1:1", "w", str(repo)))
    assert tuple(_placement(catalog, "w")) == ("checkout", "git", "farshell")
    with catalog.database() as db:
        assert db.execute("SELECT count(*) FROM workspaces WHERE kind='worktree'").fetchone()[0] == 0
    hook["cwd"] = "/nonexistent/place"               # 지금 위치를 못 읽음 — 실행 저장소에 둔다
    _reconcile(_item("$1:1", "w", str(repo)))
    assert _placement(catalog, "w")["name"] == "farshell"


def test_a_stale_running_operation_does_not_hold_an_alias(catalog):
    """끝나지 못하고 「진행 중」으로 남은 옛 만들기 작업(10월 실측)이 끝난 세션의 별칭을 붙잡아 새 세션에 번호가 붙던 문제.
    10분 안의 진행 중 작업만 별칭을 잡는다."""
    from session_catalog.db import database, live_alias_keys, unique_alias, alias_key, PENDING_OP_SECONDS
    db = catalog
    _reconcile(_item("$1:1", "old"))
    sid = db.snapshot()["sessions"][0]["id"]
    _reconcile()                                            # 끝났다
    now = time.time()
    with database(write=True) as con:
        con.execute("INSERT INTO operations(id,kind,resource,fingerprint,state,result,created,updated) VALUES('stale','create',?,'f','running','{}',?,?)",
                    (sid, now - 3 * 86400, now - 3 * 86400))
    with database() as con:
        assert alias_key("old") not in live_alias_keys(con)
        assert unique_alias(con, "old") == "old"
    with database(write=True) as con:
        con.execute("UPDATE operations SET created=?,updated=? WHERE id='stale'", (now - PENDING_OP_SECONDS + 30, now))
    with database() as con:
        assert alias_key("old") in live_alias_keys(con)     # 방금 시작한 작업은 그 세션이 막 만들어지는 중이다
        assert unique_alias(con, "old") == "old-1"


def test_worktree_folders_never_get_workspace_rows_and_old_rows_fold_into_the_main_checkout(catalog, tmp_path, monkeypatch):
    """워크트리는 저장소 하위 개념이다 — 작업 공간 행을 만들지 않고, 예전에 쌓인 worktree 행은 본 체크아웃으로 접는다(대화는 보존)."""
    import subprocess
    from session_catalog import inventory
    home = tmp_path / "home"
    repo = _git_repo(home / "farshell")
    subprocess.run(["git", "-c", "user.email=a@acme", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x"], cwd=repo, check=True)
    lane = home / "farshell-lane"
    subprocess.run(["git", "worktree", "add", "-q", "-b", "lane", str(lane)], cwd=repo, check=True)
    placement = inventory.inspect_workspace(str(lane))
    assert placement["kind"] == "checkout" and placement["path"] == str(repo.resolve())
    with catalog.database(write=True) as db:
        main = inventory.workspace(db, inventory.inspect_workspace(str(repo)))
        project = db.execute("SELECT project_id FROM workspaces WHERE id=?", (main,)).fetchone()[0]
        db.execute("INSERT INTO workspaces(id,project_id,path,kind,incarnation) VALUES('old1',?,?, 'worktree','1')", (project, str(lane)))
        db.execute("INSERT INTO workspaces(id,project_id,path,kind,incarnation) VALUES('old2',?,?, 'worktree','2')", (project, str(lane) + "x"))
        db.execute("INSERT INTO sessions(id,host,workspace_id,title,origin,created,updated) VALUES('s1','h','old1','t','o',1,1)")
        assert inventory.fold_worktree_workspaces(db) == 2
        assert db.execute("SELECT count(*) FROM workspaces WHERE kind='worktree'").fetchone()[0] == 0
        assert db.execute("SELECT workspace_id FROM sessions WHERE id='s1'").fetchone()[0] == main
        assert inventory.fold_worktree_workspaces(db) == 0
