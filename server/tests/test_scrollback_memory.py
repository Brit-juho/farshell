"""scrollback 메모리 회귀: 세션당 저장량이 바이트 예산으로 제한돼야 한다.

예전엔 deque(maxlen=5000) × 4KB = 세션당 최대 19.5MB를 저장했는데, 재접속 시 실제
전송은 SCROLLBACK_MAX_BYTES(256KB)뿐이라 78배 과다 저장 → 세션 몇 개만 열려도
수백 MB로 폭증했다. 이제 SCROLLBACK_STORE_BYTES(512KB) + 청크 수 상한으로 제한한다.
"""

import pty_manager
from pty_manager import PTYManager, PTYSession


def _session():
    # 이 파일은 TestClient를 쓰지 않아 `destroy_all()`이 안 돌았을 뿐,
    # 값 자체는 같은 지뢰였다(pid 1=init, fd 1=stdout). 같이 치운다.
    return PTYSession(session_id="t", pid=0, fd=-1)


def test_scrollback_capped_by_bytes():
    mgr = PTYManager()
    s = _session()
    # 예전 같으면 19.5MB가 쌓일 입력
    for _ in range(5000):
        mgr._append_scrollback(s, b"x" * 4096)
    assert s._scrollback_bytes <= PTYManager.SCROLLBACK_STORE_BYTES
    # 저장 바이트 카운터와 실제 deque 합계가 일치해야 함(누적 트리밍 정확성)
    assert s._scrollback_bytes == sum(len(c) for c in s._scrollback)


def test_scrollback_capped_by_chunk_count_on_tiny_chunks():
    mgr = PTYManager()
    s = _session()
    # 1바이트 청크 폭주 — 바이트 예산엔 한참 못 미치지만 항목 수가 폭발할 수 있다.
    for _ in range(200_000):
        mgr._append_scrollback(s, b"z")
    assert len(s._scrollback) <= PTYManager.SCROLLBACK_MAX_CHUNKS
    assert s._scrollback_bytes == sum(len(c) for c in s._scrollback)


def test_store_cap_covers_send_cap():
    # 저장 상한은 전송 상한보다 커야 재접속 시 항상 꽉 찬 256KB를 보낼 수 있다.
    assert PTYManager.SCROLLBACK_STORE_BYTES >= PTYManager.SCROLLBACK_MAX_BYTES


def test_get_scrollback_returns_within_send_cap():
    mgr = PTYManager()
    # get_scrollback은 _get으로 세션을 조회하므로 등록이 필요 — 내부 dict에 직접 넣는다.
    s = _session()
    s.session_id = "reg"
    mgr._sessions["reg"] = s
    for _ in range(5000):
        mgr._append_scrollback(s, b"x" * 4096)
    out = mgr.get_scrollback("reg")
    assert sum(len(c) for c in out) <= PTYManager.SCROLLBACK_MAX_BYTES

def test_replay_frames_keep_the_whole_replay_in_a_few_frames():
    """작은 조각 수천 개도 64KB 프레임 몇 개로 — 예전엔 조각마다 프레임이라 큐 400칸에서 잘렸다."""
    mgr = PTYManager()
    s = PTYSession(session_id="rp", pid=0, fd=-1)
    mgr._sessions["rp"] = s
    try:
        for i in range(4000):
            mgr._append_scrollback(s, b"%05d\r\n" % i)   # 7바이트 조각 4000개 = 28KB
        frames = mgr.get_replay_frames("rp")
        assert len(frames) == 1
        assert b"".join(frames) == b"".join(mgr.get_scrollback("rp"))
        assert frames[0].startswith(b"00000") and frames[0].endswith(b"03999\r\n"), "오래된 쪽도 잘리지 않는다"

        for _ in range(5000):
            mgr._append_scrollback(s, b"y" * 100)
        frames = mgr.get_replay_frames("rp")
        assert b"".join(frames) == b"".join(mgr.get_scrollback("rp"))
        assert sum(map(len, frames)) <= PTYManager.SCROLLBACK_MAX_BYTES
        assert len(frames) <= PTYManager.SCROLLBACK_MAX_BYTES // PTYManager.REPLAY_FRAME_BYTES
        assert all(len(f) <= PTYManager.REPLAY_FRAME_BYTES for f in frames)
    finally:
        mgr._sessions.pop("rp", None)


def test_replay_frames_empty_when_nothing_stored():
    mgr = PTYManager()
    mgr._sessions["rp0"] = PTYSession(session_id="rp0", pid=0, fd=-1)
    try:
        assert mgr.get_replay_frames("rp0") == []
    finally:
        mgr._sessions.pop("rp0", None)
