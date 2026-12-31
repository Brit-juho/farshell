"""Codex native managed trees share the rail hierarchy without opening credential storage."""
import subprocess

import pytest
import fsguard


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def managed(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    repo = home / 'code' / 'sample'
    repo.mkdir(parents=True)
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('VT_BROWSE_ROOTS', str(home / 'code'))
    git(repo, 'init', '-q')
    git(repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '--allow-empty', '-qm', 'initial')
    tree = home / '.codex' / 'worktrees' / 'abcd' / 'sample'
    git(repo, 'worktree', 'add', '--detach', str(tree))
    return home.resolve(), repo.resolve(), tree.resolve()


def test_registered_tree_outside_browse_roots_has_context_and_catalog_home(managed):
    from session_catalog import inventory
    import session_context
    _, repo, tree = managed
    (tree / 'src').mkdir()
    assert fsguard.resolve_under_roots(str(tree / 'src'), git_meta=True) == tree / 'src'
    context = session_context._context(str(tree))
    assert context['status'] == 'ready'
    assert context['worktree']['kind'] == 'linked'
    assert context['worktree']['repositoryRoot'] == str(repo)
    placement = inventory.inspect_workspace(str(tree))
    # 워크트리는 저장소 기록에 따로 남기지 않고 본 체크아웃 자리로 모은다(inventory.inspect_workspace).
    assert placement['project_kind'] == 'git' and placement['project_path'] == placement['path'] == str(repo)


@pytest.mark.parametrize('suffix', ['', '/README', '/.git', '/.ssh', '/.codex', '/.secret'])
def test_browsing_and_nested_private_paths_remain_denied(managed, monkeypatch, suffix):
    home, _, tree = managed
    monkeypatch.setenv('VT_BROWSE_ROOTS', str(home))
    path = str(tree) + suffix
    with pytest.raises(fsguard.FsDenied):
        fsguard.resolve_under_roots(path)
    if suffix.startswith('/.') and suffix != '/.git':
        if suffix != '/.git':
            (tree / suffix[1:]).mkdir()
        with pytest.raises(fsguard.FsDenied):
            fsguard.resolve_under_roots(path, git_meta=True)


@pytest.mark.parametrize('case', ['auth', 'container', 'plain', 'main_outside', 'broken_backlink', 'symlink_marker', 'symlink_base'])
def test_only_registered_trees_of_allowed_repositories_are_excepted(managed, monkeypatch, case):
    home, repo, tree = managed
    target = tree
    if case == 'auth':
        target = home / '.codex' / 'auth.json'
    elif case == 'container':
        target = tree.parent
    elif case == 'plain':
        target = tree.parent / 'fake'
        target.mkdir()
    elif case == 'main_outside':
        monkeypatch.setenv('VT_BROWSE_ROOTS', str(home / 'other'))
    elif case == 'broken_backlink':
        gd = (tree / '.git').read_text().strip()[8:]
        from pathlib import Path
        (Path(gd) / 'gitdir').write_text(str(repo / '.git'))
    elif case == 'symlink_marker':
        marker = tree / '.git'
        saved = tree / 'saved'
        marker.rename(saved)
        marker.symlink_to(saved)
    elif case == 'symlink_base':
        base = home / '.codex' / 'worktrees'
        saved = home / 'moved'
        base.rename(saved)
        base.symlink_to(saved, target_is_directory=True)
    with pytest.raises(fsguard.FsDenied):
        fsguard.resolve_under_roots(str(target), git_meta=True)
