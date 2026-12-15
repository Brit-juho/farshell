"""N8/N44 워크트리 — 30-worktree.md 수용 기준.

- porcelain 파싱 (main-only / 2 worktrees / detached)
- create 2단계 실패 시 롤백(`git worktree list`에 안 남음)
- lockfile 배너 판정
- `.env` 포트 치환(다른 키 불변)
"""

import pathlib
import subprocess

import pytest

import worktree

FIXTURE_MAIN_ONLY = """worktree /repo
HEAD abcdef1234567890abcdef1234567890abcdef12
branch refs/heads/main

"""

FIXTURE_TWO_WORKTREES = """worktree /repo
HEAD abcdef1234567890abcdef1234567890abcdef12
branch refs/heads/main

worktree /repo-wt
HEAD 1234567890abcdef1234567890abcdef12345678
branch refs/heads/feat/x

"""

FIXTURE_DETACHED = """worktree /repo
HEAD abcdef1234567890abcdef1234567890abcdef12
branch refs/heads/main

worktree /repo-wt2
HEAD fedcba0987654321fedcba0987654321fedcba09
detached

"""


def _git(args, cwd):
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True)


def _init_repo(path: pathlib.Path) -> pathlib.Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(["init", "-q"], path)
    _git(["config", "user.email", "t@example.com"], path)
    _git(["config", "user.name", "t"], path)
    (path / "README.md").write_text("hi")
    _git(["add", "."], path)
    _git(["commit", "-q", "-m", "init"], path)
    _git(["branch", "-M", "main"], path)
    return path


def _head_sha(path: pathlib.Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(path), capture_output=True, text=True, check=True,
    ).stdout.strip()


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setenv("VT_STATE_DIR", str(tmp_path / "vt-state"))
    monkeypatch.setenv("VT_BROWSE_ROOTS", str(tmp_path))
    monkeypatch.setattr(pathlib.Path, "home", lambda: tmp_path)
    worktree.invalidate_cache()
    yield
    worktree.invalidate_cache()


# --- porcelain 파싱 (픽스처 3종) ----------------------------------------------


def test_parse_main_only():
    blocks = worktree.parse_worktree_porcelain(FIXTURE_MAIN_ONLY)
    assert len(blocks) == 1
    assert blocks[0]["path"] == "/repo"
    assert worktree._branch_from_block(blocks[0]) == "main"
    assert blocks[0]["head"] == "abcdef1234567890abcdef1234567890abcdef12"


def test_parse_two_worktrees():
    blocks = worktree.parse_worktree_porcelain(FIXTURE_TWO_WORKTREES)
    assert [b["path"] for b in blocks] == ["/repo", "/repo-wt"]
    assert worktree._branch_from_block(blocks[0]) == "main"
    assert worktree._branch_from_block(blocks[1]) == "feat/x"


def test_parse_detached():
    blocks = worktree.parse_worktree_porcelain(FIXTURE_DETACHED)
    assert len(blocks) == 2
    assert blocks[1].get("detached") is True
    assert worktree._branch_from_block(blocks[1]) == "(detached)"


def test_parse_shortstat():
    text = " 3 files changed, 10 insertions(+), 2 deletions(-)\n"
    assert worktree.parse_shortstat(text) == {"files": 3, "add": 10, "del": 2}
    assert worktree.parse_shortstat("") == {"files": 0, "add": 0, "del": 0}


# --- create 롤백 ---------------------------------------------------------------


def test_create_rollback_on_node_modules_failure(tmp_path, monkeypatch):
    repo = _init_repo(tmp_path / "repo")
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "x.txt").write_text("x")

    def boom(*a, **k):
        raise OSError("disk full (simulated)")

    monkeypatch.setattr(worktree.shutil, "copytree", boom)

    body = {
        "repo": str(repo), "base": "main", "name": "t1", "branch": "feat/t1",
        "ports": {"enabled": False}, "nodeModules": "copy", "env": "none", "agent": None,
    }
    with pytest.raises(worktree.WorktreeError):
        worktree.create_worktree(body)

    rc, out, _ = worktree._git(["worktree", "list", "--porcelain"], cwd=repo)
    assert rc == 0
    listed_paths = [b["path"] for b in worktree.parse_worktree_porcelain(out.decode())]
    dest = str(tmp_path / ".worktrees" / "repo" / "t1")
    assert dest not in listed_paths
    assert not (tmp_path / ".worktrees" / "repo" / "t1").exists()
    # 브랜치도 남지 않는다.
    rc2, out2, _ = worktree._git(["branch", "--list", "feat/t1"], cwd=repo)
    assert out2.decode().strip() == ""


def test_create_rollback_on_env_write_failure(tmp_path, monkeypatch):
    repo = _init_repo(tmp_path / "repo-env")
    (repo / ".env").write_text("PORT=3000\n")

    orig_write_text = pathlib.Path.write_text

    def boom(self, *a, **k):
        if self.name == ".env":
            raise OSError("simulated env write failure")
        return orig_write_text(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "write_text", boom)

    body = {
        "repo": str(repo), "base": "main", "name": "t2", "branch": "feat/t2",
        "ports": {"enabled": True, "base": 5400}, "nodeModules": "none", "env": "inherit", "agent": None,
    }
    with pytest.raises(worktree.WorktreeError):
        worktree.create_worktree(body)

    rc, out, _ = worktree._git(["worktree", "list", "--porcelain"], cwd=repo)
    listed_paths = [b["path"] for b in worktree.parse_worktree_porcelain(out.decode())]
    assert str(tmp_path / ".worktrees" / "repo-env" / "t2") not in listed_paths


# --- lockfile 배너 판정 --------------------------------------------------------


def test_lockfile_mismatch_detected(tmp_path):
    repo = _init_repo(tmp_path / "repo2")
    (repo / "package.json").write_text('{"name":"a","version":"1.0.0"}')
    _git(["add", "."], repo)
    _git(["commit", "-q", "-m", "add pkg"], repo)
    base_sha = _head_sha(repo)

    (repo / "package.json").write_text('{"name":"a","version":"2.0.0"}')
    assert worktree._lockfile_mismatch(repo, base_sha) is True


def test_lockfile_no_mismatch_when_identical(tmp_path):
    repo = _init_repo(tmp_path / "repo3")
    (repo / "package.json").write_text('{"name":"a"}')
    _git(["add", "."], repo)
    _git(["commit", "-q", "-m", "pkg"], repo)
    assert worktree._lockfile_mismatch(repo, "HEAD") is False


def test_lockfile_no_package_json_is_not_a_mismatch(tmp_path):
    repo = _init_repo(tmp_path / "repo3b")
    assert worktree._lockfile_mismatch(repo, "HEAD") is False


def test_precheck_endpoint_reports_warning(tmp_path):
    repo = _init_repo(tmp_path / "repo4")
    (repo / "package.json").write_text('{"v":1}')
    _git(["add", "."], repo)
    _git(["commit", "-q", "-m", "pkg"], repo)
    base_sha = _head_sha(repo)
    (repo / "package.json").write_text('{"v":2}')

    result = worktree.precheck(str(repo), base_sha)
    assert "lockfile_mismatch" in result["warnings"]


def test_precheck_no_warning_when_matching(tmp_path):
    repo = _init_repo(tmp_path / "repo4b")
    (repo / "package.json").write_text('{"v":1}')
    _git(["add", "."], repo)
    _git(["commit", "-q", "-m", "pkg"], repo)
    result = worktree.precheck(str(repo), "HEAD")
    assert result["warnings"] == []


# --- .env 포트 치환 -------------------------------------------------------------


def test_substitute_env_ports_only_known_keys():
    text = "PORT=3000\nAPI_KEY=abc\nVITE_PORT=3001\nOTHER=1\n"
    out = worktree.substitute_env_ports(text, 5200)
    lines = out.split("\n")
    assert "PORT=5200" in lines
    assert "VITE_PORT=5200" in lines
    assert "API_KEY=abc" in lines
    assert "OTHER=1" in lines


def test_substitute_env_ports_all_four_keys():
    text = "PORT=1\nVITE_PORT=2\nDEV_PORT=3\nNEXT_PUBLIC_PORT=4\n"
    out = worktree.substitute_env_ports(text, 9999)
    for key in ("PORT", "VITE_PORT", "DEV_PORT", "NEXT_PUBLIC_PORT"):
        assert f"{key}=9999" in out.split("\n")


def test_substitute_env_ports_does_not_add_missing_keys():
    text = "API_KEY=abc\n"
    out = worktree.substitute_env_ports(text, 5200)
    assert "PORT" not in out
    assert out == text


# --- 생성 통합 흐름 -------------------------------------------------------------


def test_create_worktree_full_flow_with_env_and_ports(tmp_path):
    repo = _init_repo(tmp_path / "repo5")
    (repo / ".env").write_text("PORT=3000\nFOO=bar\n")
    body = {
        "repo": str(repo), "base": "main", "name": "feat-x", "branch": "feat/x",
        "ports": {"enabled": True, "base": 5300}, "nodeModules": "none", "env": "inherit", "agent": None,
    }
    result = worktree.create_worktree(body)
    assert result["ok"] is True
    dest = pathlib.Path(result["worktree"]["path"])
    assert dest.is_dir()
    env_text = (dest / ".env").read_text()
    assert "PORT=5300" in env_text
    assert "FOO=bar" in env_text

    items = worktree.list_worktrees(force=True)
    assert any(w["path"] == str(dest) for w in items)


def test_create_worktree_env_inherit_skips_when_source_missing(tmp_path):
    repo = _init_repo(tmp_path / "repo6")  # .env 없음
    body = {
        "repo": str(repo), "base": "main", "name": "t3", "branch": "feat/t3",
        "ports": {"enabled": False}, "nodeModules": "none", "env": "inherit", "agent": None,
    }
    result = worktree.create_worktree(body)
    dest = pathlib.Path(result["worktree"]["path"])
    assert not (dest / ".env").exists()


def test_create_worktree_env_empty_always_creates_file(tmp_path):
    repo = _init_repo(tmp_path / "repo6b")
    body = {
        "repo": str(repo), "base": "main", "name": "t4", "branch": "feat/t4",
        "ports": {"enabled": False}, "nodeModules": "none", "env": "empty", "agent": None,
    }
    result = worktree.create_worktree(body)
    dest = pathlib.Path(result["worktree"]["path"])
    assert (dest / ".env").is_file()
    assert (dest / ".env").read_text() == ""


def test_create_worktree_default_branch_from_name(tmp_path):
    repo = _init_repo(tmp_path / "repo9")
    body = {
        "repo": str(repo), "base": "main", "name": "myname",
        "ports": {"enabled": False}, "nodeModules": "none", "env": "none", "agent": None,
    }
    r = worktree.create_worktree(body)
    assert r["worktree"]["branch"] == "feat/myname"


def test_create_worktree_rejects_bad_name(tmp_path):
    repo = _init_repo(tmp_path / "repoA")
    body = {
        "repo": str(repo), "base": "main", "name": "../evil",
        "ports": {}, "nodeModules": "none", "env": "none", "agent": None,
    }
    with pytest.raises(worktree.WorktreeError):
        worktree.create_worktree(body)


def test_create_worktree_rejects_unknown_agent(tmp_path):
    repo = _init_repo(tmp_path / "repoB")
    body = {
        "repo": str(repo), "base": "main", "name": "t5",
        "ports": {}, "nodeModules": "none", "env": "none", "agent": "notarealcli",
    }
    with pytest.raises(worktree.WorktreeError):
        worktree.create_worktree(body)


def test_create_worktree_duplicate_path_conflicts(tmp_path):
    repo = _init_repo(tmp_path / "repoC")
    body = {
        "repo": str(repo), "base": "main", "name": "dup",
        "ports": {}, "nodeModules": "none", "env": "none", "agent": None,
    }
    worktree.create_worktree(body)
    with pytest.raises(worktree.WorktreeError) as exc:
        worktree.create_worktree(body)
    assert exc.value.status == 409


# --- 삭제/열기 -------------------------------------------------------------------


def test_delete_worktree_removes_from_list(tmp_path):
    repo = _init_repo(tmp_path / "repo7")
    body = {
        "repo": str(repo), "base": "main", "name": "t6", "branch": "feat/t6",
        "ports": {"enabled": False}, "nodeModules": "none", "env": "none", "agent": None,
    }
    r = worktree.create_worktree(body)
    wt_id = r["worktree"]["id"]

    result = worktree.delete_worktree(wt_id, force=True)
    assert result["ok"] is True
    items = worktree.list_worktrees(force=True)
    assert all(w["id"] != wt_id for w in items)


def test_delete_main_worktree_blocked(tmp_path):
    repo = _init_repo(tmp_path / "repo8")
    items = worktree.list_worktrees(force=True)
    main_wt = next(w for w in items if pathlib.Path(w["repo"]) == repo.resolve() and w["isMain"])
    with pytest.raises(worktree.WorktreeError):
        worktree.delete_worktree(main_wt["id"])


def test_delete_dirty_worktree_requires_force(tmp_path):
    repo = _init_repo(tmp_path / "repo10")
    body = {
        "repo": str(repo), "base": "main", "name": "t7", "branch": "feat/t7",
        "ports": {"enabled": False}, "nodeModules": "none", "env": "none", "agent": None,
    }
    r = worktree.create_worktree(body)
    wt_id = r["worktree"]["id"]
    dest = pathlib.Path(r["worktree"]["path"])
    (dest / "dirty.txt").write_text("uncommitted")

    with pytest.raises(worktree.WorktreeError) as exc:
        worktree.delete_worktree(wt_id, force=False)
    assert exc.value.status == 409
    assert exc.value.payload.get("dirty") is True

    # force면 지워진다.
    result = worktree.delete_worktree(wt_id, force=True)
    assert result["ok"] is True


# --- 2026-12 작은 결함(fix/worktree-small) ------------------------------------------


def _porcelain_paths(repo) -> list[str]:
    rc, out, _ = worktree._git(["worktree", "list", "--porcelain"], cwd=repo)
    assert rc == 0
    return [b["path"] for b in worktree.parse_worktree_porcelain(out.decode())]


def test_corrupt_ports_file_does_not_break_list(tmp_path):
    """깨진 `worktrees.json`이 목록 전체를 NameError로 죽이던 결함(worktree_ports에 logger 미정의)."""
    _init_repo(tmp_path / "repoP")
    state = tmp_path / "vt-state"
    state.mkdir(parents=True, exist_ok=True)
    (state / "worktrees.json").write_text("{broken")
    items = worktree.list_worktrees(force=True)
    assert any(w["repoName"] == "repoP" for w in items)
    assert all(w["ports"] is None for w in items)


def test_create_from_linked_worktree_normalizes_to_main_repo(tmp_path):
    """연결된 워크트리 경로로 만들어도 id·폴더·포트 기록이 메인 저장소 기준이어야 목록에 보이고 지워진다."""
    repo = _init_repo(tmp_path / "repoL")
    link = tmp_path / "repoL-link"
    _git(["worktree", "add", "-q", "-b", "link", str(link)], repo)
    r = worktree.create_worktree({
        "repo": str(link), "base": "main", "name": "fromlink",
        "ports": {"enabled": True, "base": 5600}, "nodeModules": "none", "env": "none", "agent": None,
    })
    entry = r["worktree"]
    assert entry is not None
    assert pathlib.Path(entry["repo"]) == repo.resolve()
    assert pathlib.Path(entry["path"]) == (tmp_path / ".worktrees" / "repoL" / "fromlink").resolve()
    assert entry["ports"] == {"base": 5600}
    worktree.delete_worktree(entry["id"])
    assert worktree._load_ports_map() == {}


def test_delegation_worktree_from_linked_parent(tmp_path):
    """위임: 부모가 연결된 워크트리에 있어도 경로를 돌려준다(예전엔 만들어 놓고 500 worktree_failed)."""
    import delegation
    repo = _init_repo(tmp_path / "repoD")
    link = tmp_path / "repoD-link"
    _git(["worktree", "add", "-q", "-b", "link", str(link)], repo)
    path = delegation._prepare_worktree(str(link), "feat/child", "child")
    assert pathlib.Path(path) == (tmp_path / ".worktrees" / "repoD" / "child").resolve()
    assert path in _porcelain_paths(repo)


def _repo_with_ignored_node_modules(path):
    repo = _init_repo(path)
    (repo / ".gitignore").write_text("node_modules/\n")
    _git(["add", ".gitignore"], repo)
    _git(["commit", "-q", "-m", "ignore"], repo)
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "x.js").write_text("x")
    return repo


def test_delete_ignores_own_node_modules_symlink(tmp_path):
    """`node_modules/`(끝 슬래시)는 링크에 안 맞아 `?? node_modules`가 되던 것 — FarShell이 건 링크면 409가 아니다.
    대상(메인 저장소의 node_modules)은 그대로 남는다."""
    repo = _repo_with_ignored_node_modules(tmp_path / "repoN")
    r = worktree.create_worktree({
        "repo": str(repo), "base": "main", "name": "nm", "nodeModules": "symlink", "env": "none", "agent": None,
    })
    dest = pathlib.Path(r["worktree"]["path"])
    assert (dest / "node_modules").is_symlink()
    out = worktree.delete_worktree(r["worktree"]["id"])
    assert out["ok"] is True
    assert not dest.exists()
    assert (repo / "node_modules" / "x.js").read_text() == "x"


def test_delete_still_refuses_real_changes_next_to_own_link(tmp_path):
    repo = _repo_with_ignored_node_modules(tmp_path / "repoN2")
    r = worktree.create_worktree({
        "repo": str(repo), "base": "main", "name": "nm2", "nodeModules": "symlink", "env": "none", "agent": None,
    })
    dest = pathlib.Path(r["worktree"]["path"])
    (dest / "work.txt").write_text("uncommitted")
    with pytest.raises(worktree.WorktreeError) as exc:
        worktree.delete_worktree(r["worktree"]["id"])
    assert exc.value.status == 409
    assert (dest / "node_modules").is_symlink()   # 거부했으면 링크도 그대로


def test_delete_refuses_foreign_node_modules_symlink(tmp_path):
    """다른 곳을 가리키는 링크(사람이 바꾼 것)는 FarShell 것이 아니므로 변경사항으로 본다."""
    repo = _repo_with_ignored_node_modules(tmp_path / "repoN3")
    other = tmp_path / "elsewhere"
    other.mkdir()
    r = worktree.create_worktree({
        "repo": str(repo), "base": "main", "name": "nm3", "nodeModules": "none", "env": "none", "agent": None,
    })
    dest = pathlib.Path(r["worktree"]["path"])
    (dest / "node_modules").symlink_to(other)
    with pytest.raises(worktree.WorktreeError) as exc:
        worktree.delete_worktree(r["worktree"]["id"])
    assert exc.value.status == 409
    assert (dest / "node_modules").is_symlink()


def _slow_hook(repo, seconds=3):
    hook = repo / ".git" / "hooks" / "post-checkout"
    hook.write_text(f"#!/bin/sh\nsleep {seconds}\n")
    hook.chmod(0o755)


def test_worktree_add_timeout_rolls_back(tmp_path, monkeypatch):
    """`git worktree add` 기한 초과 — 폴더·등록·새 브랜치가 남지 않는다."""
    repo = _init_repo(tmp_path / "repoT")
    _slow_hook(repo)
    monkeypatch.setattr(worktree, "WORKTREE_ADD_TIMEOUT", 1.0)
    with pytest.raises(worktree.WorktreeError) as exc:
        worktree.create_worktree({
            "repo": str(repo), "base": "main", "name": "slow", "nodeModules": "none", "env": "none", "agent": None,
        })
    assert exc.value.status == 400
    dest = tmp_path / ".worktrees" / "repoT" / "slow"
    assert not dest.exists()
    assert str(dest.resolve()) not in _porcelain_paths(repo)
    assert worktree._branch_sha(repo, "feat/slow") is None


def test_worktree_add_failure_keeps_existing_branch(tmp_path):
    """이미 있던 브랜치 이름으로 실패하면 그 브랜치는 건드리지 않는다."""
    repo = _init_repo(tmp_path / "repoE")
    _git(["branch", "feat/taken"], repo)
    before = worktree._branch_sha(repo, "feat/taken")
    with pytest.raises(worktree.WorktreeError):
        worktree.create_worktree({
            "repo": str(repo), "base": "main", "name": "taken", "nodeModules": "none", "env": "none", "agent": None,
        })
    assert worktree._branch_sha(repo, "feat/taken") == before


def test_delete_new_branch_keeps_branch_with_new_commits(tmp_path):
    repo = _init_repo(tmp_path / "repoK")
    base = _head_sha(repo)
    _git(["checkout", "-q", "-b", "feat/k"], repo)
    (repo / "k.txt").write_text("k")
    _git(["add", "k.txt"], repo)
    _git(["commit", "-q", "-m", "k"], repo)
    _git(["checkout", "-q", "main"], repo)
    worktree._delete_new_branch(repo, "feat/k", base)
    assert worktree._branch_sha(repo, "feat/k") is not None


def _changed_counts(dest):
    """레일(_status_summary 경유 목록)과 세션 위치 표시(session_context)의 바뀐 파일 수."""
    import session_context
    worktree.invalidate_cache()
    rail = next(w for w in worktree.list_worktrees(force=True) if w["path"] == str(dest))["changed"]["files"]
    return rail, session_context._read(str(dest))["changed"]["files"]


def test_change_count_skips_own_node_modules_link(tmp_path):
    """FarShell이 건 링크는 변경 수에 안 잡힌다. 진짜 변경은 그대로, 남의 링크는 센다."""
    repo = _repo_with_ignored_node_modules(tmp_path / "repoCnt")
    r = worktree.create_worktree({
        "repo": str(repo), "base": "main", "name": "cnt", "nodeModules": "symlink", "env": "none", "agent": None,
    })
    dest = pathlib.Path(r["worktree"]["path"])
    assert _changed_counts(dest) == (0, 0)

    (dest / "work.txt").write_text("x")
    assert _changed_counts(dest) == (1, 1)
    (dest / "work.txt").unlink()

    other = tmp_path / "elsewhere"
    other.mkdir()
    (dest / "node_modules").unlink()
    (dest / "node_modules").symlink_to(other)
    assert _changed_counts(dest) == (1, 1)


def test_change_count_main_repo_unaffected(tmp_path):
    """메인 워크트리의 `?? node_modules`(링크)는 FarShell 것이 아니므로 센다."""
    repo = _init_repo(tmp_path / "repoMain")
    other = tmp_path / "nm-elsewhere"
    other.mkdir()
    (repo / "node_modules").symlink_to(other)
    assert _changed_counts(repo.resolve()) == (1, 1)


def test_external_worktree_is_not_owned_and_missing_folder_is_prunable(tmp_path):
    """저장소 시트가 외부 워크트리를 접고 폴더 없는 등록을 정리하는 근거 — `owned`와 메인 항목의 `prunable`."""
    import shutil
    repo = _init_repo(tmp_path / "repo-ext")
    made = worktree.create_worktree({
        "repo": str(repo), "base": "main", "name": "mine", "branch": "feat/mine",
        "ports": {"enabled": False}, "nodeModules": "none", "env": "none", "agent": None,
    })["worktree"]
    outside = tmp_path / "repo-ext-outside"
    gone = tmp_path / "repo-ext-gone"
    _git(["worktree", "add", "-q", "-b", "outside", str(outside)], repo)
    _git(["worktree", "add", "-q", "-b", "gone", str(gone)], repo)
    shutil.rmtree(gone)

    items = [w for w in worktree.list_worktrees(force=True) if pathlib.Path(w["repo"]) == repo.resolve()]
    by_path = {pathlib.Path(w["path"]): w for w in items}
    main = by_path[repo.resolve()]
    assert main["owned"] is True and main["prunable"] == 1
    assert by_path[pathlib.Path(made["path"])]["owned"] is True
    assert by_path[outside.resolve()]["owned"] is False
    assert gone.resolve() not in by_path

    assert worktree.prune_worktrees(str(repo.resolve())) == {"ok": True, "pruned": 1}
    main = next(w for w in worktree.list_worktrees(force=True) if w["isMain"] and pathlib.Path(w["repo"]) == repo.resolve())
    assert main["prunable"] == 0
    assert outside.is_dir()                          # 폴더가 있는 워크트리는 그대로


def test_prune_refuses_a_path_that_is_not_a_listed_main_repo(tmp_path):
    repo = _init_repo(tmp_path / "repo-prune")
    with pytest.raises(worktree.WorktreeError) as e:
        worktree.prune_worktrees(str(tmp_path / "elsewhere"))
    assert e.value.status == 404
    with pytest.raises(worktree.WorktreeError) as e:
        worktree.prune_worktrees("")
    assert e.value.status == 400
    assert worktree.prune_worktrees(str(repo.resolve()))["ok"] is True
