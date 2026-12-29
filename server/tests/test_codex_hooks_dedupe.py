"""~/.codex/hooks.json 에 복제된 FarShell 훅(Codex 앱 가져오기) 감지·제거."""

import json
import tomllib
import stat

import pytest

import codex_hooks as ch

S = "/x/server/agent_hook.sh"


def _data():
    return {
        "hooks": {
            "PreToolUse": [{"matcher": "*", "hooks": [
                {"type": "command", "command": f"{S} pre claude"},
                {"type": "command", "command": "/usr/bin/own-hook"},
            ]}],
            "Stop": [{"hooks": [{"type": "command", "command": f"{S} stop claude"}]}],
            "SessionEnd": [{"hooks": [{"type": "command", "command": f"{S} session_end"}]}],
            "Other": [{"hooks": [{"type": "command", "command": "/usr/bin/keep"}]}],
        }
    }


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.delenv("VT_CODEX_HOME", raising=False)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    return tmp_path


def _write(home, data, indent=2, nl=True):
    p = home / "hooks.json"
    p.write_text(json.dumps(data, indent=indent) + ("\n" if nl else ""))
    return p


def test_find_reports_event_args_tag(home):
    _write(home, _data())
    found = ch.find_foreign_farshell_hooks()
    assert sorted(found, key=lambda x: x[0]) == [
        ("PreToolUse", "pre claude", "claude"),
        ("SessionEnd", "session_end", None),
        ("Stop", "stop claude", "claude"),
    ]


def test_find_missing_and_broken_return_empty(home):
    assert ch.find_foreign_farshell_hooks() == []
    (home / "hooks.json").write_text("{nope")
    assert ch.find_foreign_farshell_hooks() == []
    (home / "hooks.json").write_text("[1]")
    assert ch.find_foreign_farshell_hooks() == []
    _write(home, {"hooks": {"Stop": "x", "Pre": [None, {"hooks": "bad"}, {"hooks": [1, {"command": 3}]}]}})
    assert ch.find_foreign_farshell_hooks() == []


def test_dedupe_removes_only_ours_and_prunes(home, capsys):
    p = _write(home, _data(), indent=4)
    assert ch._cmd_dedupe(False) == 0
    out = json.loads(p.read_text())
    assert out["hooks"] == {
        "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "/usr/bin/own-hook"}]}],
        "Other": [{"hooks": [{"type": "command", "command": "/usr/bin/keep"}]}],
    }
    assert ch.find_foreign_farshell_hooks() == []
    text = p.read_text()
    assert text.endswith("\n") and '\n    "hooks"' in text  # 들여쓰기 4칸 보존
    assert json.loads((home / "hooks.json.vtbak").read_text()) == _data()
    assert "3개 제거" in capsys.readouterr().out


def test_dedupe_idempotent(home, capsys):
    p = _write(home, _data())
    ch._cmd_dedupe(False)
    first = p.read_text()
    (home / "hooks.json.vtbak").unlink()
    assert ch._cmd_dedupe(False) == 0
    assert p.read_text() == first
    assert not (home / "hooks.json.vtbak").exists()
    assert "중복 없음" in capsys.readouterr().out


def test_dedupe_dry_run_touches_nothing(home, capsys):
    p = _write(home, _data())
    before = p.read_text()
    assert ch._cmd_dedupe(True) == 0
    assert p.read_text() == before
    assert not (home / "hooks.json.vtbak").exists()
    assert "제거 예정" in capsys.readouterr().out


def test_dedupe_tab_indent_and_no_trailing_newline(home):
    p = home / "hooks.json"
    p.write_text(json.dumps(_data(), indent="\t"))
    ch._cmd_dedupe(False)
    text = p.read_text()
    assert '\n\t"hooks"' in text and not text.endswith("\n")


def test_dedupe_preserves_mode(home):
    p = _write(home, _data())
    p.chmod(0o600)
    ch._cmd_dedupe(False)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


def test_dedupe_broken_json_untouched(home, capsys):
    p = home / "hooks.json"
    p.write_text("{nope")
    assert ch._cmd_dedupe(False) == 2
    assert p.read_text() == "{nope"
    assert not (home / "hooks.json.vtbak").exists()


def test_dedupe_missing_file(home, capsys):
    assert ch._cmd_dedupe(False) == 0
    assert not (home / "hooks.json").exists()
    assert "없습니다" in capsys.readouterr().out


def test_install_never_writes_hooks_json(home):
    ch._cmd_install()
    assert (home / "config.toml").exists()
    assert not (home / "hooks.json").exists()


def test_main_dedupe_args(home):
    _write(home, _data())
    assert ch.main(["x", "dedupe", "--bogus"]) == 64
    assert ch.main(["x", "dedupe", "--dry-run"]) == 0
    assert len(ch.find_foreign_farshell_hooks()) == 3



# ── config.toml 안, 관리 블록 밖의 FarShell 훅 사본 ─────────────────────────────

_STRAY = '''
[[hooks.PreToolUse]]
matcher = "*"

[[hooks.PreToolUse.hooks]]
type = "command"
command = "/old/farshell/server/agent_hook.sh pre codex"

[[hooks.Stop]]
[[hooks.Stop.hooks]]
type = "command"
command = "'/a b/server/agent_hook.sh' stop codex"

[[hooks.Stop]]
[[hooks.Stop.hooks]]
type = "command"
command = "/usr/bin/own-stop-hook"
'''


def test_config_duplicates_finds_copies_outside_the_managed_block():
    text, _ = ch.apply_install(_STRAY)
    found = ch.find_config_duplicates(text)
    # 관리 블록 안의 8개는 세지 않고, 밖의 FarShell 사본 둘만 센다(인용된 경로 포함). 남의 훅은 무시.
    assert found == [("PreToolUse", "pre codex", "codex"), ("Stop", "stop codex", "codex")]


def test_config_duplicates_empty_for_a_clean_install_and_for_codex_trust_state():
    text, _ = ch.apply_install("")
    text += '\n[hooks.state."/x/config.toml:stop:0:0"]\ntrusted_hash = "sha256:00"\n'
    assert ch.find_config_duplicates(text) == []
    assert ch.find_config_duplicates("") == []


def test_config_duplicates_cli_output(home, capsys):
    text, _ = ch.apply_install(_STRAY)
    (home / "config.toml").write_text(text)
    assert ch.main(["codex_hooks.py", "config-duplicates"]) == 0
    assert capsys.readouterr().out.splitlines() == ["PreToolUse\tpre codex\tcodex", "Stop\tstop codex\tcodex"]


def test_config_duplicates_cli_is_silent_without_a_file(home, capsys):
    assert ch.main(["codex_hooks.py", "config-duplicates"]) == 0
    assert capsys.readouterr().out == ""


def test_config_dedupe_removes_only_farshell_copies_outside_the_block():
    text, _ = ch.apply_install('model = "keep"\n' + _STRAY)
    merged, removed = ch.apply_config_dedupe(text)
    assert [(e, a) for e, a, _t in removed] == [("PreToolUse", "pre codex"), ("Stop", "stop codex")]
    assert ch.find_config_duplicates(merged) == []
    parsed = tomllib.loads(merged)
    assert parsed["model"] == "keep"
    stop_cmds = [h["command"] for g in parsed["hooks"]["Stop"] for h in g["hooks"]]
    assert "/usr/bin/own-stop-hook" in stop_cmds, "남의 훅은 남긴다"
    for event in ch.EVENTS:  # 관리 블록 안 8개는 그대로
        assert any(ch.SCRIPT_NAME in h["command"] for g in parsed["hooks"][event] for h in g["hooks"])
    assert ch.apply_config_dedupe(merged) == (merged, [])


def test_config_dedupe_mixed_group_keeps_the_other_hook():
    mixed = ('[[hooks.Stop]]\n[[hooks.Stop.hooks]]\ntype = "command"\ncommand = "/old/server/agent_hook.sh stop codex"\n\n'
             '[[hooks.Stop.hooks]]\ntype = "command"\ncommand = "/usr/bin/mine"\n\n')
    text, _ = ch.apply_install(mixed)
    merged, removed = ch.apply_config_dedupe(text)
    assert len(removed) == 1
    groups = tomllib.loads(merged)["hooks"]["Stop"]
    assert [h["command"] for h in groups[0]["hooks"]] == ["/usr/bin/mine"]


def test_dedupe_cli_handles_config_toml_with_backup(home, capsys):
    text, _ = ch.apply_install(_STRAY)
    (home / "config.toml").write_text(text)
    assert ch.main(["codex_hooks.py", "dedupe", "--dry-run"]) == 0
    assert (home / "config.toml").read_text() == text
    assert ch.main(["codex_hooks.py", "dedupe"]) == 0
    out = capsys.readouterr().out
    assert "2" in out and ch.find_config_duplicates((home / "config.toml").read_text()) == []
    assert (home / "config.toml.vtbak").read_text() == text
