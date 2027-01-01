"""Status output: real CLI isolation, readiness failures, alignment and terminal colors."""
import os
import pty
import re
import shlex
import socket
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CLI = (ROOT / "bin/fsh").read_text()
STATUS = CLI[CLI.index("_ui_init() {"):CLI.index("# --- Main ---")]


def env_for(tmp_path, lang="en"):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    return {
        "PATH": os.environ["PATH"], "HOME": str(tmp_path), "TERM": "dumb",
        "VT_CONFIG": str(tmp_path / "config"), "VT_STATE_DIR": str(tmp_path / "state"),
        "VT_RUN_DIR": str(tmp_path / "run"), "VT_WORKSPACE_PATH": str(tmp_path / "workspace"),
        "VT_TMUX_SOCKET": "fsh-status-test", "VT_UPDATE_CHECK": "0",
        "VT_PYTHON": sys.executable, "VT_LANG": lang, "VT_PORT": port,
        "VT_NETWORK_MODE": "localhost", "VT_TUNNEL_PROVIDER": "none",
        "VT_NGROK_API": f"http://127.0.0.1:{port}",
    }


def run(script, env):
    result = subprocess.run(["/bin/bash", "-uc", script], env=env, cwd=ROOT,
                            text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert not result.stderr, result.stderr
    return result.stdout


def setup_status():
    # Only definitions are loaded; no live runtime, tunnel, tmux or config is touched.
    return f'. {shlex.quote(str(ROOT / "lib/i18n.sh"))}\n' + STATUS


STUBS = r'''
VT_DIR=$PWD
TMUX_BASE=(_test_tmux)
_test_tmux() { return 1; }
_vt_legacy_pid_dir_ok() { return 1; }
_port_in_use() { return "${TEST_PORT_RC:-0}"; }
_server_health_summary() { printf '%s\n' "$TEST_HEALTH"; }
_stale_server_warning() { :; }
_current_network_mode() { printf '%s' "${TEST_MODE:-localhost}"; }
_tunnel_provider() { printf '%s' "${TEST_PROVIDER:-none}"; }
_main_tunnel_pids() { printf '%s' "${TEST_TUNNEL_PIDS:-}"; }
_registry_prune() { :; }
_tunnel_link_summary() { printf '%s\n' "${TEST_LINK:-}"; }
_mode_access_url() { printf '%s' "${TEST_URL:-http://127.0.0.1:7777}"; }
_ngrok_status() { [ -n "${TEST_NGROK:-}" ] && printf '%s\n' "$TEST_NGROK"; }
_is_running() { return 1; }
_update_summary() { printf '%s' "${TEST_UPDATE:-latest 2.15.2}"; }
_status_security_block() { _ui_sec "$(_t '보안')"; }
'''


@pytest.mark.parametrize("lang,section,stopped", [("ko", "서버", "중지"), ("en", "Server", "stopped")])
def test_real_cli_stopped_isolated(tmp_path, lang, section, stopped):
    output = run("exec /bin/bash bin/fsh status", env_for(tmp_path, lang))
    assert f"\n  {section}\n" in output
    assert stopped in output
    assert "fsh start" in output
    assert "\x1b[" not in output
    assert not re.search(r"[\U0001f000-\U0001faff]", output)
    assert not (tmp_path / ".vt.env").exists()
    if lang == "en":
        assert not re.search("[가-힣]", output)
        assert "0 devices" in output
        assert "0 files" not in output


@pytest.mark.parametrize("ready,word", [
    ("ok", "정상"), ("degraded", "일부 작업이 막혀 있음"),
    ("unready", "응답 없음"), ("down", "응답 없음"),
    ("stopped", "확인 불가"), ("", "확인 불가"),
])
def test_open_port_requires_verified_health(tmp_path, ready, word):
    env = env_for(tmp_path, "ko")
    env["TEST_HEALTH"] = f"READY {ready}\nWATCHDOG on fsh monitoring restarts=2"
    output = run(setup_status() + STUBS + "\ncmd_status", env)
    row = next(line for line in output.splitlines() if line.strip().startswith("상태 "))
    assert word in row
    if ready != "ok":
        assert "정상" not in row
        assert output.index("확인 필요") < output.index("\n  서버\n")
    assert "fsh / monitoring / 재시작 2회" in output


def test_missing_python_reports_unknown_auth_not_disabled(tmp_path):
    env = env_for(tmp_path)
    env["VT_PYTHON"] = "/bin/false"
    output = run("exec /bin/bash bin/fsh status", env)
    assert "Couldn't check authentication" in output
    assert "Couldn't check OTP" in output
    assert "Couldn't list registered devices" in output
    assert "Couldn't check the CLI socket" in output
    assert "a password alone" not in output


@pytest.mark.parametrize("lang,labels", [
    ("ko", ["상태", "URL 변경 훅", "등록 기기", "tmux 세션"]),
    ("en", ["Status", "URL change hook", "Registered devices", "tmux sessions"]),
])
def test_label_columns_use_display_width(tmp_path, lang, labels):
    script = setup_status() + "\n_ui_init\n" + "\n".join(
        f"_ui_row {shlex.quote(label)} VALUE" for label in labels
    ) + '\nprintf "%s" "$_UI_BUF"'
    output = run(script, env_for(tmp_path, lang))
    columns = {
        sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in line[:line.index("VALUE")])
        for line in output.splitlines()
    }
    assert len(columns) == 1, output


@pytest.mark.parametrize("term,no_color,colored", [
    ("xterm-256color", None, True), ("xterm-256color", "", False),
    ("xterm-256color", "1", False), ("dumb", None, False),
])
def test_terminal_color_respects_no_color(tmp_path, term, no_color, colored):
    env = env_for(tmp_path)
    env["TERM"] = term
    if no_color is not None:
        env["NO_COLOR"] = no_color
    script = setup_status() + '\n_ui_init; _ui_srow Status ok Ready; printf "%s" "$_UI_BUF"'
    master, slave = pty.openpty()
    try:
        result = subprocess.run(["/bin/bash", "-uc", script], env=env, cwd=ROOT,
                                stdout=slave, stderr=subprocess.PIPE, timeout=10)
        assert result.returncode == 0, result.stderr
        output = os.read(master, 4096)
        assert (b"\x1b[" in output) == colored
    finally:
        os.close(slave)
        os.close(master)


def test_ngrok_address_shown_once_and_external_ownership_preserved(tmp_path):
    env = env_for(tmp_path)
    env["VT_PORT"] = "7777"
    env.update(TEST_HEALTH="READY ok\nWATCHDOG on fsh monitoring restarts=0",
               TEST_MODE="all", TEST_URL="https://example.ngrok-free.dev",
               TEST_NGROK="ok\thttps://example.ngrok-free.dev → :7777  (not managed by fsh)")
    output = run(setup_status() + STUBS + "\ncmd_status", env)
    assert output.count("https://example.ngrok-free.dev") == 1
    assert "not managed by fsh" in output
    assert "fsh tunnel restart" not in output


def test_none_does_not_warn_about_missing_public_tunnel(tmp_path):
    env = env_for(tmp_path)
    env.update(TEST_HEALTH="READY ok\nWATCHDOG on fsh monitoring restarts=0", TEST_MODE="all")
    output = run(setup_status() + STUBS + "\n_mode_access_url() { :; }; cmd_status", env)
    assert "No issues detected" in output
    assert "fsh tunnel status" not in output


def test_local_mode_does_not_require_cloudflared(tmp_path):
    env = env_for(tmp_path)
    env.update(TEST_HEALTH="READY ok\nWATCHDOG on fsh monitoring restarts=0",
               TEST_PROVIDER="cloudflare", TUNNEL_REGISTRY=str(tmp_path / "tunnels"))
    script = setup_status() + STUBS + r'''
command() {
  if [ "$*" = '-v cloudflared' ]; then return 1; fi
  builtin command "$@"
}
cmd_status
'''
    output = run(script, env)
    assert "No issues detected" in output
    assert "cloudflared" in output


def test_tailscale_mode_warns_when_no_address(tmp_path):
    env = env_for(tmp_path)
    env.update(TEST_HEALTH="READY ok\nWATCHDOG on fsh monitoring restarts=0", TEST_MODE="tailscale")
    output = run(setup_status() + STUBS + "\n_mode_access_url() { :; }; cmd_status", env)
    assert "Couldn't determine the Tailscale URL" in output
    assert output.index("tailscale status") < output.index("\n  Server\n")


def test_incident_history_visible_when_server_stopped(tmp_path):
    env = env_for(tmp_path)
    env.update(TEST_PORT_RC="1", TEST_HEALTH=f"READY stopped\nWATCHDOG off\nINCIDENTS 3 {tmp_path}/run/incidents/latest")
    output = run(setup_status() + STUBS + "\ncmd_status", env)
    assert "~/run/incidents/latest" in output
    assert "3" in output


def test_update_notice_joins_attention_summary(tmp_path):
    env = env_for(tmp_path)
    env.update(TEST_HEALTH="READY ok\nWATCHDOG on fsh monitoring restarts=0", TEST_UPDATE="available 2.15.3")
    output = run(setup_status() + STUBS + "\ncmd_status", env)
    assert output.index("New version 2.15.3 available") < output.index("\n  Server\n")


def tunnel_status(tmp_path, link, provider="cloudflare", lang="en"):
    env = env_for(tmp_path, lang)
    env.update(TEST_HEALTH="READY ok\nWATCHDOG on fsh monitoring restarts=0", TEST_MODE="all",
               TEST_URL="https://demo.trycloudflare.com", TEST_PROVIDER=provider,
               TEST_TUNNEL_PIDS="4242", TEST_LINK=link, TUNNEL_REGISTRY=str(tmp_path / "tunnels"))
    script = setup_status() + STUBS + r'''
_is_running() { [ "$1" = tunnel-watchdog ]; }
command() {
  if [ "$*" = '-v cloudflared' ]; then return 0; fi
  builtin command "$@"
}
cmd_status
'''
    return run(script, env)


def test_connected_tunnel_shows_link_without_attention(tmp_path):
    output = tunnel_status(tmp_path, "READY 4")
    assert "connected to Cloudflare (4)" in output
    assert "No issues detected" in output


@pytest.mark.parametrize("extra,hint", [
    ("", "fsh tunnel restart"), ("\nNAMED_MISSING", "fsh tunnel setup"),
    ("\nWAIT network_down", "인터넷이 연결되지 않아"), ("\nWAIT backoff", "잠시 기다리는 중"),
])
def test_disconnected_tunnel_is_reported_first_with_reason(tmp_path, extra, hint):
    output = tunnel_status(tmp_path, f"READY 0\nDOWN 185{extra}", lang="ko")
    attention = output[:output.index("\n  서버\n")]
    assert "Cloudflare와 끊김 (3분째)" in attention
    assert hint in attention
    row = next(line for line in output.splitlines() if line.strip().startswith("연결 "))
    assert "끊김" in row


@pytest.mark.parametrize("link,provider", [("READY unknown", "cloudflare"), ("", "cloudflare"), ("READY 0", "ngrok")])
def test_unknown_link_or_other_provider_adds_no_link_row(tmp_path, link, provider):
    output = tunnel_status(tmp_path, link, provider, "ko")
    assert not any(line.strip().startswith("연결 ") for line in output.splitlines())
    assert "끊김" not in output


def test_first_https_in_output_is_the_access_url(tmp_path):
    # .claude/skills/fsh-mobile 이 이 순서에 기대어 주소를 꺼낸다.
    output = tunnel_status(tmp_path, "READY 0\nDOWN 60")
    assert re.search(r"https://[^ \n]+", output).group() == "https://demo.trycloudflare.com"
