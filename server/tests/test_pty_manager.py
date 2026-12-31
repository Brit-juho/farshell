"""D7: pty_manager.py 단위 테스트 (pause/resume, scrollback)."""

import asyncio

import pytest


@pytest.fixture
def loop():
    """asyncio event loop — create_session이 loop 안에서 실행돼야 함."""
    _loop = asyncio.new_event_loop()
    yield _loop
    # _read_loop 등 pending task를 취소하고 정리한다. 이렇게 하지 않으면
    # read 스레드(select 기반)가 닫힌 loop에 결과를 전달하려다 인터프리터가
    # 크래시할 수 있다.
    pending = asyncio.all_tasks(_loop)
    for t in pending:
        t.cancel()
    if pending:
        _loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
    # 기본 executor의 read 스레드를 join한 뒤 loop을 닫는다.
    _loop.run_until_complete(_loop.shutdown_default_executor())
    _loop.close()


def make_manager_with_session(loop, session_id="test-sess"):
    """event loop 안에서 세션 생성 후 반환."""
    from pty_manager import PTYManager

    async def _setup():
        mgr = PTYManager()
        mgr.create_session(session_id, cmd="/bin/sh")
        return mgr

    return loop.run_until_complete(_setup())


def test_pause_resume_flag(loop):
    from pty_manager import PTYManager
    mgr = make_manager_with_session(loop, "test-pr")
    session = mgr._sessions["test-pr"]
    assert session._paused is False

    mgr.pause_read("test-pr", requester_id=1)
    assert session._paused is True

    mgr.resume_read("test-pr", requester_id=1)
    assert session._paused is False

    mgr.destroy_session("test-pr")


def test_multiple_pausers_need_all_to_resume(loop):
    """Codex: WS A + WS B 둘 다 pause한 경우 하나만 resume해도 여전히 paused."""
    mgr = make_manager_with_session(loop, "test-multi")
    mgr.pause_read("test-multi", requester_id=1)
    mgr.pause_read("test-multi", requester_id=2)
    mgr.resume_read("test-multi", requester_id=1)
    assert mgr._sessions["test-multi"]._paused is True  # 아직 paused
    mgr.resume_read("test-multi", requester_id=2)
    assert mgr._sessions["test-multi"]._paused is False  # 이제 해제
    mgr.destroy_session("test-multi")


def test_pause_nonexistent_session_no_crash():
    """존재하지 않는 세션에 pause/resume 호출해도 예외 없음."""
    from pty_manager import PTYManager
    mgr = PTYManager()
    mgr.pause_read("ghost-session", requester_id=99)
    mgr.resume_read("ghost-session", requester_id=99)
    assert "ghost-session" not in mgr.sessions         # 없는 세션을 만들어 내지 않는다


def test_scrollback_returned_on_get(loop):
    mgr = make_manager_with_session(loop, "test-sb")
    mgr._sessions["test-sb"]._scrollback.append(b"hello\n")
    chunks = mgr.get_scrollback("test-sb")
    assert chunks == [b"hello\n"]
    mgr.destroy_session("test-sb")


def test_output_batching_coalesces_rapid_reads(loop):
    """R3: BATCH_WINDOW_SEC 안에 들어온 여러 _on_readable 호출이 broadcast 1번으로 합쳐지는지."""
    mgr = make_manager_with_session(loop, "test-batch")
    session = mgr._sessions["test-batch"]

    received = []
    session._subscribers.add(received.append)

    async def _run():
        # os.read를 실제로 하면 fd에 데이터가 없어 BlockingIOError로 조기 반환하니,
        # _on_readable 내부의 os.read 호출 지점만 우회해 배치 로직 자체를 검증한다.
        import pty_manager as pm
        orig_read = pm.os.read
        pm.os.read = lambda fd, n: b"chunk"
        try:
            mgr._on_readable("test-batch")
            mgr._on_readable("test-batch")
            mgr._on_readable("test-batch")
        finally:
            pm.os.read = orig_read
        # flush 전이므로 아직 구독자에게 아무것도 안 갔어야 한다.
        assert received == []
        await asyncio.sleep(mgr.BATCH_WINDOW_SEC * 3)

    loop.run_until_complete(_run())
    # 3번의 read가 한 번의 broadcast로 합쳐졌는가 — 그게 이 테스트의 전부다.
    #
    # **received 전체를 비교하면 안 된다.** 이 세션은 진짜 PTY라 그 안의 셸이
    # 프롬프트를 뱉는데, 그게 언제 어디로 갈지는 환경마다 다르다(2026-09-19
    # 실측: macOS는 아예 안 옴 · 리눅스 컨테이너는 같은 배치에 합류해
    # `b'chunkchunkchunk# '` · CI는 별도 broadcast로 `[b'chunkchunkchunk', b'$ ']`).
    # 셋 다 배치가 올바로 동작한 모습이다.
    #
    # 환경과 무관하게 성립하는 불변식만 본다: **우리가 넣은 3개가 한 덩어리로
    # 뭉쳐 단 하나의 broadcast에만 나타난다.** 배치가 깨지면 `chunk`를 담은
    # broadcast가 3개가 되므로 이 단언이 바로 잡는다.
    with_chunk = [b for b in received if b"chunk" in b]
    assert len(with_chunk) == 1, f"chunk가 여러 broadcast로 쪼개졌다: {received}"
    assert b"chunkchunkchunk" in with_chunk[0], received
    mgr.destroy_session("test-batch")


# ── N27: 붙여넣기 페이로드가 키 입력용 필터를 타면 안 된다 ──────────────────
# 두 필터(자동응답 제거 · 부팅 0.5초 ESC 드롭)는 사용자가 친 키를 방어하려고
# 있는 것이다. bracketed paste 사이의 바이트는 키가 아니라 **내용**이라,
# 여기에 적용하면 붙여넣은 텍스트가 조용히 변조되거나 통째로 사라진다.

PS = b"\x1b[200~"
PE = b"\x1b[201~"


def test_split_paste_segments_marks_paste_region():
    from pty_manager import split_paste_segments

    segs, in_paste = split_paste_segments(b"ab" + PS + b"xy" + PE + b"cd", False)
    assert segs == [(False, b"ab"), (True, PS + b"xy" + PE), (False, b"cd")]
    assert in_paste is False


def test_split_paste_segments_carries_state_across_chunks():
    """붙여넣기는 WS 한 프레임에 다 안 들어온다 — 마커가 갈라지면 뒷조각
    전체가 키 입력으로 오인된다."""
    from pty_manager import split_paste_segments

    segs, in_paste = split_paste_segments(b"ab" + PS + b"xy", False)
    assert segs == [(False, b"ab"), (True, PS + b"xy")]
    assert in_paste is True

    segs2, in_paste2 = split_paste_segments(b"zw" + PE + b"q", True)
    assert segs2 == [(True, b"zw" + PE), (False, b"q")]
    assert in_paste2 is False


def test_paste_payload_keeps_bytes_that_look_like_auto_replies(loop):
    """붙여넣는 텍스트 안의 `ESC[...c`/`ESC[...R`가 삭제되던 버그."""
    mgr = make_manager_with_session(loop, "test-paste-filter")
    session = mgr._sessions["test-paste-filter"]
    written = []
    mgr._write_raw = lambda s, d: written.append(d)

    payload = PS + b"echo \x1b[0c and \x1b[1;1R done" + PE
    mgr.write("test-paste-filter", payload)
    assert written == [payload], "붙여넣기 내용은 한 바이트도 바뀌면 안 된다"

    # 같은 바이트를 키 입력으로 보내면 예전대로 걸러낸다(방어선은 그대로다).
    written.clear()
    mgr.write("test-paste-filter", b"echo \x1b[0c hi")
    assert written == [b"echo  hi"]
    assert session is not None


def test_paste_survives_boot_grace_period(loop):
    """bracketed paste는 ESC로 시작한다 — 세션이 붙자마자 붙여넣으면 부팅
    grace(0.5초)에 걸려 통째로 사라지던 버그."""
    import time

    mgr = make_manager_with_session(loop, "test-paste-boot")
    session = mgr._sessions["test-paste-boot"]
    session._start_monotonic = time.monotonic()   # 방금 부팅한 상태로
    written = []
    mgr._write_raw = lambda s, d: written.append(d)

    payload = PS + b"hello" + PE
    mgr.write("test-paste-boot", payload)
    assert written == [payload]

    # 붙여넣기가 아닌 ESC 시퀀스는 여전히 막는다.
    written.clear()
    mgr.write("test-paste-boot", b"\x1b[>0;95;0c")
    assert written == []


def test_keystrokes_around_a_paste_are_still_filtered(loop):
    """한 프레임에 키 입력과 붙여넣기가 섞여 와도 각자 규칙을 받는다."""
    import time

    mgr = make_manager_with_session(loop, "test-paste-mixed")
    mgr._sessions["test-paste-mixed"]._start_monotonic = time.monotonic() - 10  # grace 지남
    written = []
    mgr._write_raw = lambda s, d: written.append(d)

    mgr.write("test-paste-mixed", b"a\x1b[0c" + PS + b"\x1b[0c" + PE + b"b")
    assert written == [b"a" + PS + b"\x1b[0c" + PE + b"b"]


# ── destroy_session 이 시스템 프로세스·표준 스트림을 건드리지 않는가 ──────────
#
# 2026-09-19 사고의 회귀 가드. 가짜 세션이 `pid=1, fd=1`로 만들어진 채 앱
# lifespan 종료의 `destroy_all()`을 타자, `os.getpgid(1)`이 1이고 그게 우리
# 프로세스 그룹과 달라 group kill이 "안전"으로 판정돼 **`killpg(1, SIGKILL)`**
# 이 나갔다. GitHub 러너 VM이 그대로 죽어 2026-09-07부터 server 잡이 매번
# 45분을 돌다 사라졌고, 그렇게 죽은 잡은 로그조차 업로드되지 않아 원인이
# 10일 넘게 보이지 않았다. macOS(EPERM)와 컨테이너(pytest 자신이 pgid 1)에서는
# 재현되지 않는다 — 그래서 실측이 아니라 **불변식**으로 고정한다.

@pytest.mark.parametrize("pid", [0, 1, -1])
def test_destroy_session_never_signals_system_pids(loop, monkeypatch, pid):
    from pty_manager import PTYManager, PTYSession

    mgr = PTYManager()
    mgr._sessions["fake"] = PTYSession(session_id="fake", pid=pid, fd=-1)

    killed: list = []
    monkeypatch.setattr("pty_manager.os.kill", lambda *a: killed.append(("kill", a)))
    monkeypatch.setattr("pty_manager.os.killpg", lambda *a: killed.append(("killpg", a)))
    monkeypatch.setattr("pty_manager.os.waitpid", lambda *a: killed.append(("waitpid", a)))

    mgr.destroy_session("fake")

    assert killed == [], f"pid={pid}에 시그널이 나갔다: {killed}"


@pytest.mark.parametrize("fd", [0, 1, 2])
def test_destroy_session_never_closes_standard_streams(loop, monkeypatch, fd):
    """fd 1을 닫으면 서버가 자기 stdout을 잃는다 — 로그가 그 자리에서 끊긴다."""
    from pty_manager import PTYManager, PTYSession

    mgr = PTYManager()
    mgr._sessions["fake"] = PTYSession(session_id="fake", pid=0, fd=fd)

    closed: list = []
    monkeypatch.setattr("pty_manager.os.close", lambda f: closed.append(f))

    mgr.destroy_session("fake")

    assert closed == [], f"표준 스트림 fd={fd}를 닫았다"


# ------------------------------------------------- P3-3(60-observability.md §1)

def test_flush_session_counts_and_drops_a_raising_subscriber(loop):
    """예외를 던지는 구독자를 붙이고 flush → 카운터 1, 구독자 집합에서 제거,
    남은 구독자는 정상 수신."""
    mgr = make_manager_with_session(loop, "test-drop")
    session = mgr._sessions["test-drop"]

    good_received = []
    def bad(_data):
        raise RuntimeError("boom")
    session._subscribers.add(bad)
    session._subscribers.add(good_received.append)

    session._out_buf.extend(b"hello")
    mgr._flush_session("test-drop")

    assert session.dropped_subscribers == 1
    assert session.last_drop_at > 0
    assert bad not in session._subscribers
    assert good_received.append in session._subscribers
    # 실제 셸이 띄운 프롬프트가 먼저 버퍼에 들어올 수 있다(부하가 있으면) — 넣은 데이터가 끝에 그대로 왔는지만 본다.
    assert len(good_received) == 1 and good_received[0].endswith(b"hello"), "정상 구독자는 그대로 데이터를 받아야 한다"
    mgr.destroy_session("test-drop")


def test_flush_session_repeated_failures_accumulate(loop):
    mgr = make_manager_with_session(loop, "test-drop2")
    session = mgr._sessions["test-drop2"]

    def bad(_data):
        raise ValueError("nope")
    session._subscribers.add(bad)

    for chunk in (b"a", b"b", b"c"):
        session._subscribers.add(bad)  # 매번 다시 끊기므로 다시 붙인다
        session._out_buf.extend(chunk)
        mgr._flush_session("test-drop2")

    assert session.dropped_subscribers == 3
    mgr.destroy_session("test-drop2")


def test_new_session_starts_with_zero_drops(loop):
    mgr = make_manager_with_session(loop, "test-drop3")
    session = mgr._sessions["test-drop3"]
    assert session.dropped_subscribers == 0
    assert session.last_drop_at == 0.0
    mgr.destroy_session("test-drop3")


# ---------------------------------------------- /api/capabilities exposure

def test_capabilities_reports_the_dropped_subscriber_total():
    """P3-3 노출 — /api/capabilities가 세션별 dropped_subscribers 합계를 낸다."""
    from starlette.testclient import TestClient

    import main
    from deps import pty_mgr

    with TestClient(main.app) as client:
        r = client.post("/api/sessions", json={})
        sid = r.json()["id"]
        try:
            session = pty_mgr._sessions[sid]
            session.dropped_subscribers = 3
            body = client.get("/api/capabilities").json()
            assert body["dropped_subscribers"] >= 3
        finally:
            client.delete(f"/api/sessions/{sid}")


# ------------------------------------------------- 출력 관찰자(2026-11-26)
# 출력 감시·자동 응답·프롬프트 감지는 WS 연결마다가 아니라 세션당 한 번 출력을 본다.

def test_observers_see_each_flush_once_regardless_of_subscriber_count(loop):
    mgr = make_manager_with_session(loop, "test-obs")
    session = mgr._sessions["test-obs"]
    seen = []
    mgr.output_observers.append(lambda sid, data: seen.append((sid, data)))
    a, b = [], []
    session._subscribers.add(a.append)
    session._subscribers.add(b.append)

    session._out_buf.extend(b"hello")
    mgr._flush_session("test-obs")

    assert len(seen) == 1 and seen[0][0] == "test-obs" and seen[0][1].endswith(b"hello")
    assert len(a) == 1 and len(b) == 1, "두 화면은 각자 받는다"
    mgr.destroy_session("test-obs")


def test_observers_run_without_any_subscriber(loop):
    mgr = make_manager_with_session(loop, "test-obs0")
    session = mgr._sessions["test-obs0"]
    seen = []
    mgr.output_observers.append(lambda sid, data: seen.append(data))
    session._out_buf.extend(b"x")
    mgr._flush_session("test-obs0")
    assert len(seen) == 1
    mgr.destroy_session("test-obs0")


def test_raising_observer_does_not_block_screens_or_other_observers(loop):
    mgr = make_manager_with_session(loop, "test-obs-err")
    session = mgr._sessions["test-obs-err"]

    def bad(_sid, _data):
        raise RuntimeError("boom")

    after = []
    mgr.output_observers.extend([bad, lambda sid, data: after.append(data)])
    screen = []
    session._subscribers.add(screen.append)
    session._out_buf.extend(b"y")
    mgr._flush_session("test-obs-err")
    assert len(after) == 1 and len(screen) == 1
    assert screen.append in session._subscribers and session.dropped_subscribers == 0
    mgr.destroy_session("test-obs-err")


def test_deps_registers_the_three_consumers_once():
    import deps
    assert deps.pty_mgr.output_observers.count(deps._observe_pty_output) == 1


def test_slow_subscriber_among_others_does_not_stop_reader(loop):
    """2026-12: 한 연결의 pause가 같은 PTY를 보는 다른 연결의 출력을 세우면 안 된다."""
    mgr = make_manager_with_session(loop, "test-own")
    session = mgr._sessions["test-own"]
    fast, slow = (lambda d: None), (lambda d: None)
    mgr.subscribe("test-own", fast, owner="A")
    mgr.subscribe("test-own", slow, owner="B")
    mgr.pause_read("test-own", "B", owner="B")
    mgr.pause_read("test-own", "B-render", owner="B")
    assert session._paused is False and session._reader_registered is True
    assert mgr.is_paused("test-own") is False
    mgr.pause_read("test-own", "A", owner="A")          # 모두 느리면 OS 역압
    assert session._paused is True and session._reader_registered is False
    mgr.resume_read("test-own", "A")
    assert session._paused is False and session._reader_registered is True
    mgr.destroy_session("test-own")


def test_sole_subscriber_pause_still_applies_os_backpressure(loop):
    mgr = make_manager_with_session(loop, "test-sole")
    session = mgr._sessions["test-sole"]
    cb = lambda d: None  # noqa: E731
    mgr.subscribe("test-sole", cb, owner="A")
    mgr.pause_read("test-sole", "A-render", owner="A")
    assert session._paused is True and session._reader_registered is False
    mgr.resume_read("test-sole", "A-render")
    assert session._paused is False and session._reader_registered is True
    mgr.destroy_session("test-sole")


def test_unowned_subscriber_keeps_reader_running(loop):
    """소유자 없는 구독자(peer 등 스스로 버리기 큐)는 멈추지 않는 구독자로 친다."""
    mgr = make_manager_with_session(loop, "test-unowned")
    session = mgr._sessions["test-unowned"]
    mgr.subscribe("test-unowned", lambda d: None)
    mgr.subscribe("test-unowned", lambda d: None, owner="A")
    mgr.pause_read("test-unowned", "A", owner="A")
    assert session._paused is False
    mgr.destroy_session("test-unowned")


def test_unsubscribe_drops_owner_pauses_and_new_subscriber_resumes(loop):
    mgr = make_manager_with_session(loop, "test-unsub")
    session = mgr._sessions["test-unsub"]
    old = lambda d: None  # noqa: E731
    mgr.subscribe("test-unsub", old, owner="old")
    mgr.pause_read("test-unsub", "old", owner="old")
    assert session._paused is True
    # 같은 탭의 새 소켓이 붙으면(재연결 겹침) 반쯤 열린 옛 소켓의 pause가 새 소켓을 세우지 않는다
    new = lambda d: None  # noqa: E731
    mgr.subscribe("test-unsub", new, owner="new")
    assert session._paused is False and session._reader_registered is True
    mgr.unsubscribe("test-unsub", old)
    assert session._pause_requesters == {}
    assert session._paused is False
    mgr.destroy_session("test-unsub")


def test_pause_after_destroy_does_not_reregister(loop):
    mgr = make_manager_with_session(loop, "test-gone")
    session = mgr._sessions["test-gone"]
    mgr.destroy_session("test-gone")
    mgr._update_reader(session)
    assert session._reader_registered is False


def test_child_does_not_keep_descriptors_of_the_server(loop):
    """다른 스레드가 막 만든 파이프(macOS는 만든 뒤에 close-on-exec를 켠다)를 터미널 자식이 물려받으면, 그 파이프의
    끝을 기다리는 Popen이 터미널이 닫힐 때까지 멈춘다(2026-12-31 실서버: tmux 상태 읽기가 9시간 멈춤)."""
    import os
    import select
    r, w = os.pipe()
    os.set_inheritable(w, True)
    mgr = None
    try:
        mgr = make_manager_with_session(loop, "test-fds")
        os.close(w)
        w = -1
        ready, _, _ = select.select([r], [], [], 5)
        assert ready and os.read(r, 1) == b"", "터미널 자식이 서버의 파이프를 쥐고 있다"
    finally:
        if mgr is not None:
            mgr.destroy_session("test-fds")
        os.close(r)
        if w != -1:
            os.close(w)
