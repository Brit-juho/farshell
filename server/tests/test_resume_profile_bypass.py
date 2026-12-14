"""이어서 시작: 계정(프로필) 고르기와 권한 확인 건너뛰기(bypass)."""
import pytest

import test_resume_execution_policy as base
from session_catalog import lifecycle
from session_catalog.db import Refused

NATIVE = base.NATIVE
private_policy = base.private_policy


def _claude_conversation(home):
    from session_history import archive, query
    root = home / 'claude'
    (root / 'projects' / 'sample').mkdir(parents=True)
    (root / 'projects' / 'sample' / 'sample.jsonl').write_bytes(base.encoded({'sessionId': NATIVE, 'cwd': str(home)}))
    archive.scan_source(base.register('claude', root))
    return root, query.listing()['items'][0]['id']


def _stub_cli(monkeypatch, calls):
    monkeypatch.setattr(base.cli_resolve, 'resolve', lambda *a, **k: '/bin/echo')
    monkeypatch.setattr(base.policies, 'require_cli', lambda binary: None)
    monkeypatch.setattr(lifecycle, '_launch_exec', lambda *a: calls.append(a) or False)


def test_bypass_overrides_a_missing_claude_mode_record(private_policy, monkeypatch):
    # 기록된 모드가 없으면 보통 거절하지만, 사람이 bypass를 명시하면 그 모드로 시작한다.
    _root, cid = _claude_conversation(private_policy)
    calls = []
    _stub_cli(monkeypatch, calls)
    with pytest.raises(Refused, match='launch_needs_review'):
        lifecycle.resume(cid, 'a' * 32, bypass=True)
    argv = calls[0][2]
    assert argv[argv.index('--permission-mode') + 1] == 'bypassPermissions'
    assert lifecycle.resume(cid, 'a' * 32, bypass=True)['bypass'] is True


def test_without_bypass_a_missing_claude_mode_is_still_refused(private_policy, monkeypatch):
    _root, cid = _claude_conversation(private_policy)
    _stub_cli(monkeypatch, [])
    with pytest.raises(Refused, match='execution_policy_unavailable'):
        lifecycle.resume(cid, 'b' * 32)


def test_codex_bypass_replaces_a_recorded_safe_policy(private_policy, monkeypatch):
    from session_history import archive, query
    root, path = base.native_file(private_policy)
    path.write_bytes(base.encoded({'type': 'session_meta', 'payload': {'id': NATIVE, 'cwd': str(private_policy)}}, base.context('on-request')))
    archive.scan_source(base.register('codex', root))
    cid = query.listing()['items'][0]['id']
    calls = []
    _stub_cli(monkeypatch, calls)
    with pytest.raises(Refused, match='launch_needs_review'):
        lifecycle.resume(cid, 'c' * 32, bypass=True)
    assert '--dangerously-bypass-approvals-and-sandbox' in calls[0][2]


def test_codex_cannot_switch_profile(private_policy, monkeypatch):
    from session_history import archive, query
    root, _path = base.native_file(private_policy)
    archive.scan_source(base.register('codex', root))
    cid = query.listing()['items'][0]['id']
    _stub_cli(monkeypatch, [])
    with pytest.raises(Refused, match='profile_switch_unsupported'):
        lifecycle.resume(cid, 'd' * 32, profile='0' * 32)


@pytest.mark.parametrize('profile', ['', 'not-an-id', '../x', 5, 'A' * 32])
def test_invalid_profile_values_are_refused(private_policy, profile):
    with pytest.raises(Refused, match='invalid_profile'):
        lifecycle.resume('e' * 32, 'e' * 32, profile=profile)


@pytest.mark.parametrize('bypass', ['true', 1, 'yes'])
def test_bypass_must_be_a_real_boolean(private_policy, bypass):
    with pytest.raises(Refused, match='invalid_request'):
        lifecycle.resume('e' * 32, 'e' * 32, bypass=bypass)


@pytest.fixture
def target(tmp_path, monkeypatch):
    import agent_profile_share
    import agent_profiles
    root = tmp_path / 'profile-root'
    root.mkdir(mode=0o700)
    monkeypatch.setattr(agent_profiles, 'root', lambda pid: root)
    monkeypatch.setattr(agent_profile_share, 'is_history_shared', lambda pid: False)
    return root


def test_import_copies_the_conversation_and_keeps_the_original(tmp_path, target):
    source = tmp_path / 'src'
    (source / 'projects' / 'p').mkdir(parents=True)
    original = source / 'projects' / 'p' / 'c.jsonl'
    original.write_text('{"a":1}\n')
    assert lifecycle._import_conversation(source, ['projects/p/c.jsonl'], '0' * 32) == target
    assert (target / 'projects' / 'p' / 'c.jsonl').read_text() == '{"a":1}\n'
    assert original.exists()
    # 같은 내용이 이미 있으면 그대로 둔다.
    lifecycle._import_conversation(source, ['projects/p/c.jsonl'], '0' * 32)


def test_import_never_overwrites_a_different_conversation(tmp_path, target):
    source = tmp_path / 'src'
    (source / 'projects' / 'p').mkdir(parents=True)
    (source / 'projects' / 'p' / 'c.jsonl').write_text('new\n')
    (target / 'projects' / 'p').mkdir(parents=True)
    (target / 'projects' / 'p' / 'c.jsonl').write_text('old\n')
    with pytest.raises(Refused, match='profile_conversation_conflict'):
        lifecycle._import_conversation(source, ['projects/p/c.jsonl'], '0' * 32)
    assert (target / 'projects' / 'p' / 'c.jsonl').read_text() == 'old\n'


def test_import_refuses_paths_outside_the_profile(tmp_path, target):
    source = tmp_path / 'src'
    source.mkdir()
    with pytest.raises(Refused):
        lifecycle._import_conversation(source, ['../escape.jsonl'], '0' * 32)
