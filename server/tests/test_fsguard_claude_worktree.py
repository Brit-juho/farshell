"""Claude Code가 만든 워크트리(`<저장소>/.claude/worktrees/<이름>`)의 좁은 예외(세션 로직 점검 단계 4, D3).

- Git 위치 정보 호출(`git_meta=True`)만 등록을 확인한 `.claude` 구성요소를 거부에서 뺀다. 파일 열람 경로는 그대로 막힌다.
- 부모·자식이 같은 Git 공통 디렉터리를 쓰고, 등록의 역방향 경로도 맞아야 한다.
"""

import os
import subprocess
from pathlib import Path

import pytest

import fsguard


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "code"
    repo = root / "app"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x")
    tree = repo / ".claude" / "worktrees" / "fix-x"
    _git(repo, "worktree", "add", "-q", "-b", "fix-x", str(tree))
    monkeypatch.setenv("VT_BROWSE_ROOTS", str(root))
    return repo.resolve(), tree.resolve()


def test_git_metadata_calls_see_a_claude_worktree(repo):
    _, tree = repo
    (tree / "src").mkdir()
    assert fsguard.resolve_under_roots(str(tree), git_meta=True) == tree
    assert fsguard.resolve_under_roots(str(tree / "src"), git_meta=True) == tree / "src"


def test_file_browsing_stays_denied(repo):
    _, tree = repo
    with pytest.raises(fsguard.FsDenied):
        fsguard.resolve_under_roots(str(tree))
    with pytest.raises(fsguard.FsDenied):
        fsguard.resolve_under_roots(str(tree / "README"))


def test_other_hidden_or_denied_parts_inside_stay_denied(repo):
    _, tree = repo
    for sub in (".ssh", ".codex", ".secret"):
        (tree / sub).mkdir()
        with pytest.raises(fsguard.FsDenied):
            fsguard.resolve_under_roots(str(tree / sub), git_meta=True)


@pytest.mark.parametrize("case", ["plain_folder", "foreign_gitdir", "settings_folder"])
def test_only_a_verified_worktree_is_excepted(repo, tmp_path, case):
    main, _ = repo
    if case == "plain_folder":
        target = main / ".claude" / "worktrees" / "fake"
        target.mkdir()
    elif case == "foreign_gitdir":
        target = main / ".claude" / "worktrees" / "spoof"
        target.mkdir()
        other = tmp_path / "elsewhere" / ".git" / "worktrees" / "spoof"
        other.mkdir(parents=True)
        (target / ".git").write_text(f"gitdir: {other}\n")
    else:
        target = main / ".claude" / "settings"
        target.mkdir()
    with pytest.raises(fsguard.FsDenied):
        fsguard.resolve_under_roots(str(target), git_meta=True)


def test_session_context_reads_a_claude_worktree(repo):
    import session_context
    main, tree = repo
    data = session_context._context(str(tree))
    assert data["status"] == "ready" and data["branch"] == "fix-x"
    assert data["worktree"]["kind"] == "linked" and data["worktree"]["repositoryRoot"] == str(main)


def test_catalog_places_a_claude_worktree_under_its_repository(repo):
    from session_catalog import inventory
    main, tree = repo
    placement = inventory.inspect_workspace(str(tree))
    # 워크트리는 저장소의 하위 — 작업 공간도 본 체크아웃 자리로 모인다(워크트리 행을 따로 만들지 않는다).
    assert placement and placement["kind"] == "checkout" and placement["project_path"] == str(main)
    assert placement["path"] == str(main)


@pytest.mark.parametrize("parent_kind", ["external", "claude"])
def test_nested_worktree_context_and_catalog_follow_registered_git_links(repo, parent_kind):
    import session_context
    from session_catalog import inventory
    main, native = repo
    parent = main.parent / "outer" if parent_kind == "external" else native
    if parent_kind == "external":
        _git(main, "worktree", "add", "-q", "-b", "outer", str(parent))
    tree = parent / ".claude" / "worktrees" / "child"
    _git(parent, "worktree", "add", "-q", "-b", "child", str(tree))
    tree = tree.resolve()
    assert fsguard.resolve_under_roots(str(tree), git_meta=True) == tree
    data = session_context._context(str(tree))
    assert data["status"] == "ready" and data["branch"] == "child"
    assert data["worktree"]["repositoryRoot"] == str(main)
    placement = inventory.inspect_workspace(str(tree))
    assert placement and placement["kind"] == "checkout" and placement["path"] == str(main)
    assert placement["project_path"] == str(main)
    for raw in (tree, tree / "source.txt"):
        with pytest.raises(fsguard.FsDenied):
            fsguard.resolve_under_roots(str(raw))
    for name in (".ssh", ".codex", ".secret", ".claude"):
        private = tree / name
        private.mkdir()
        with pytest.raises(fsguard.FsDenied):
            fsguard.resolve_under_roots(str(private), git_meta=True)


@pytest.mark.parametrize("corruption", ["backlink", "common", "oversized", "symlink"])
def test_forged_or_broken_registration_is_not_excepted(repo, corruption):
    main, tree = repo
    marker = tree / ".git"
    target = Path(marker.read_text().split(": ", 1)[1].strip())
    if corruption == "backlink":
        (target / "gitdir").write_text(str(main / ".git") + "\n")
    elif corruption == "common":
        (target / "commondir").write_text("../foreign\n")
    elif corruption == "oversized":
        marker.write_text("gitdir: " + "x" * 5000)
    else:
        copy = tree / "marker"
        marker.rename(copy)
        marker.symlink_to(copy)
    with pytest.raises(fsguard.FsDenied):
        fsguard.resolve_under_roots(str(tree), git_meta=True)


def test_a_worktree_from_another_repository_is_not_excepted(repo):
    main, _ = repo
    other = main.parent / "foreign"
    other.mkdir()
    _git(other, "init", "-q")
    _git(other, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x")
    tree = main / ".claude" / "worktrees" / "foreign"
    _git(other, "worktree", "add", "-q", "-b", "foreign", str(tree))
    with pytest.raises(fsguard.FsDenied):
        fsguard.resolve_under_roots(str(tree), git_meta=True)


@pytest.mark.parametrize("name", ["한글 작업", "line\nbreak"])
def test_registered_paths_preserve_whitespace_and_unicode(repo, name):
    main, _ = repo
    tree = main / ".claude" / "worktrees" / name
    _git(main, "worktree", "add", "-q", "-b", "named", str(tree))
    assert fsguard.resolve_under_roots(str(tree), git_meta=True) == tree


def test_parent_with_a_separate_git_directory_is_supported(repo):
    main, _ = repo
    parent = main.parent / "separate"
    parent.mkdir()
    _git(parent, "init", "-q", "--separate-git-dir", str(main.parent / "git-store"))
    _git(parent, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x")
    tree = parent / ".claude/worktrees/child"
    _git(parent, "worktree", "add", "-q", "-b", "child", str(tree))
    assert fsguard.resolve_under_roots(str(tree), git_meta=True) == tree


@pytest.mark.parametrize("connection", ["gitdir", "commondir", "backlink"])
def test_git_connection_paths_accept_relative_and_absolute_forms(repo, connection):
    main, tree = repo
    marker = tree / ".git"
    target = Path(marker.read_text().split(": ", 1)[1].removesuffix("\n"))
    if connection == "gitdir":
        marker.write_text("gitdir: " + os.path.relpath(target, tree) + "\n")
    elif connection == "commondir":
        (target / "commondir").write_text(str(main / ".git") + "\n")
    else:
        (target / "gitdir").write_text(os.path.relpath(marker, target) + "\n")
    assert fsguard.resolve_under_roots(str(tree), git_meta=True) == tree


def test_invalidated_registration_removes_cached_git_metadata(repo):
    import session_context
    _, tree = repo
    assert session_context._context(str(tree))["status"] == "ready"
    target = Path((tree / ".git").read_text().split(": ", 1)[1].removesuffix("\n"))
    (target / "gitdir").write_text(str(tree / "wrong-marker") + "\n")
    data = session_context._context(str(tree))
    assert data["status"] == "unavailable"
    assert data["root"] is None and data["branch"] is None and data["changed"] is None
