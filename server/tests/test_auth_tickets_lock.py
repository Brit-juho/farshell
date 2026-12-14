"""tickets.json 동시 수정 — 발급은 잃어버리지 않고, 한 장은 한 번만 소비된다.

노출 포트 입장(`routes/port_proxy_app.py`)은 스레드에서 `consume_ticket`을 부르고, `fsh mobile`(CLI)은 다른
프로세스에서 `issue_ticket`을 부른다. 락 없이 "읽기 → (그 사이 상대가 고침) → 읽어 둔 목록 저장"이면 막 발급한
티켓이 사라지고, 두 쪽이 같은 티켓을 함께 읽으면 한 장으로 두 번 입장한다.

경쟁 창을 확실히 열기 위해 양쪽 모두 tickets.json을 읽은 **직후** 잠깐 멈추게 한다(같은 프로세스의 스레드 +
별도 파이썬 프로세스 하나). 락이 있으면 그 멈춤도 락 안이라 서로 기다리기만 한다.
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
import textwrap
import threading
import time

import pytest

import auth as auth_mod
from auth import fileio, tickets

SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAUSE = 0.05   # 읽은 직후 멈추는 시간 — 경쟁 창


@pytest.fixture
def auth(tmp_path, monkeypatch):
    importlib.reload(auth_mod)
    importlib.reload(tickets)
    state_dir = tmp_path / "vt"
    monkeypatch.setattr(auth_mod, "STATE_DIR", state_dir)
    monkeypatch.setattr(auth_mod, "TICKETS_PATH", state_dir / "tickets.json")
    real = tickets._load_tickets

    def slow_load():
        out = real()
        time.sleep(PAUSE)
        return out

    monkeypatch.setattr(tickets, "_load_tickets", slow_load)
    yield auth_mod


# 다른 프로세스(=CLI 자리). 준비되면 "ready"를 찍고 표준 입력의 "go"를 기다렸다가 일한다.
_CHILD = textwrap.dedent("""
    import json, sys, time
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import auth
    from auth import tickets
    auth.STATE_DIR = Path(sys.argv[2])
    auth.TICKETS_PATH = auth.STATE_DIR / "tickets.json"
    real = tickets._load_tickets
    def slow_load():
        out = real()
        time.sleep(float(sys.argv[3]))
        return out
    tickets._load_tickets = slow_load
    print("ready", flush=True)
    sys.stdin.readline()
    if sys.argv[4] == "issue":
        out = [auth.issue_ticket(label="cli") for _ in range(int(sys.argv[5]))]
    else:
        out = [bool(auth.consume_ticket(sys.argv[5], auth.PURPOSE_DEVICE))]
    print(json.dumps(out), flush=True)
""")


def _spawn_child(auth, *args):
    p = subprocess.Popen(
        [sys.executable, "-c", _CHILD, SERVER_DIR, str(auth.STATE_DIR), str(PAUSE), *map(str, args)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    line = p.stdout.readline().strip()
    if line != "ready":
        p.kill()
        pytest.fail(f"child did not start: {line!r} {p.stderr.read()[-800:]}")
    return p


def _finish_child(p):
    import json

    out, err = p.communicate(timeout=60)
    assert p.returncode == 0, err[-800:]
    return json.loads(out.strip().splitlines()[-1])


def _run_threads(n, fn):
    barrier = threading.Barrier(n + 1)
    results, errors = [], []

    def worker(i):
        barrier.wait()
        try:
            results.append(fn(i))
        except Exception as e:  # noqa: BLE001 — 시험이 그대로 보여 준다
            errors.append(e)

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in ts:
        t.start()
    return barrier, ts, results, errors


def test_concurrent_issue_from_threads_and_another_process_loses_nothing(auth):
    per_thread, threads, cli_count = 3, 4, 4
    child = _spawn_child(auth, "issue", cli_count)
    barrier, ts, results, errors = _run_threads(
        threads, lambda i: [auth.issue_ticket(label=f"t{i}") for _ in range(per_thread)])
    barrier.wait()
    child.stdin.write("go\n")
    child.stdin.flush()
    for t in ts:
        t.join(60)
    raws = [r for batch in results for r in batch] + _finish_child(child)
    assert not errors
    assert len(raws) == threads * per_thread + cli_count
    stored = fileio._read_json(auth.TICKETS_PATH, {})["tickets"]
    assert len(stored) == len(raws), "발급한 티켓 일부가 저장소에서 사라졌다"
    # 발급한 모든 티켓이 정확히 한 번 쓰인다.
    assert all(auth.consume_ticket(r, auth.PURPOSE_DEVICE) for r in raws)
    assert not any(auth.consume_ticket(r, auth.PURPOSE_DEVICE) for r in raws)


def test_one_ticket_is_consumed_once_across_threads_and_another_process(auth):
    raw = auth.issue_ticket(label="once")
    child = _spawn_child(auth, "consume", raw)
    barrier, ts, results, errors = _run_threads(
        4, lambda i: bool(auth.consume_ticket(raw, auth.PURPOSE_DEVICE)))
    barrier.wait()
    child.stdin.write("go\n")
    child.stdin.flush()
    for t in ts:
        t.join(60)
    wins = results + _finish_child(child)
    assert not errors
    assert len(wins) == 5
    assert sum(wins) == 1, f"티켓 한 장이 {sum(wins)}번 소비됐다"


def test_lock_file_sits_next_to_tickets_and_is_kept(auth):
    auth.issue_ticket(label="x")
    lock = auth.TICKETS_PATH.with_name("tickets.json.lock")
    assert lock.exists()
    raw = auth.issue_ticket(label="y")
    assert auth.consume_ticket(raw, auth.PURPOSE_DEVICE)
    assert lock.exists()   # flock 은 inode 기준 — 락 파일을 지우면 상호배제가 깨진다
