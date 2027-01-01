"""메인 터널 PID 찾기가 다른 프로젝트의 명명 터널을 세지 않는지, 첫 시작 실패에도 워치독이 뜨는지(2026-12-31).

bin/fsh를 통째로 돌리지 않고 함수만 떼어 가짜 pgrep으로 시험한다(test_tunnel_pid_adopt.py와 같은 방식).
"""
import os
import subprocess

import pytest

from test_tunnel_pid_adopt import FAKE_PGREP, _func

ANON = "cloudflared tunnel --url http://localhost:7777"
MINE = "cloudflared tunnel run my.tunnel"
OTHER = "cloudflared tunnel run other-app"


def _bash(tmp_path, script, **env):
    pg = tmp_path / "pgrep"
    pg.write_text(FAKE_PGREP)
    pg.chmod(0o755)
    cf = tmp_path / "cloudflared"
    cf.write_text("#!/bin/sh\n")
    cf.chmod(0o755)
    ps = tmp_path / "ps.tsv"
    ps.write_text(f"1\t{ANON}\n2\t{MINE}\n3\t{OTHER}\n")
    r = subprocess.run(["bash", "-c", "set -uo pipefail\n" + script], capture_output=True, text=True,
                       timeout=30, env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "FAKE_PS": str(ps),
                                        "VT_PORT": "7777", **env})
    return r


@pytest.mark.parametrize("env,pids", [
    ({}, "1"),
    ({"VT_TUNNEL_NAME": "my.tunnel", "VT_TUNNEL_HOSTNAME": "h.example"}, "2 1"),
    ({"VT_TUNNEL_HOSTNAME": "h.example"}, "2 3 1"),
])
def test_main_pids_only_count_this_instance(tmp_path, env, pids):
    r = _bash(tmp_path, "_tunnel_provider() { echo cloudflare; }\n" + _func("_named_tunnel_pids")
              + _func("_main_tunnel_pids") + "_main_tunnel_pids", **env)
    assert r.returncode == 0, r.stderr
    assert r.stdout == pids


@pytest.mark.parametrize("provider,rc,started", [("cloudflare", 1, True), ("cloudflare", 0, True), ("ngrok", 1, False)])
def test_failed_first_start_still_brings_up_watchdog(tmp_path, provider, rc, started):
    r = _bash(tmp_path, f"_tunnel_provider() {{ echo {provider}; }}\n_start_tunnel_impl() {{ return {rc}; }}\n"
              "_run_tunnel_hook() { :; }\n_start_tunnel_watchdog() { echo WATCHDOG; }\n"
              + _func("_start_tunnel") + "_start_tunnel")
    assert r.returncode == rc
    assert ("WATCHDOG" in r.stdout) is started


@pytest.mark.parametrize("rc", [0, 1])
def test_restart_command_reports_failure(tmp_path, rc):
    # 워치독은 종료 코드로 재시도를 정한다. 뒤따르는 echo가 실패를 0으로 덮고 있었다
    r = _bash(tmp_path, f"_tunnel_restart() {{ return {rc}; }}\n" + _func("cmd_tunnel") + "cmd_tunnel restart")
    assert r.returncode == rc, r.stderr
