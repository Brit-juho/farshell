"""터미널 WS 송신 큐 백프레셔 회귀 테스트."""

import asyncio

import routes.pty as pty_route


def test_drained_send_queue_resumes_paused_pty():
    """PTY가 멈춘 뒤에는 새 출력 콜백이 없으므로 send worker가 재개해야 한다."""
    queue = asyncio.Queue()
    resumed = []

    paused = pty_route._resume_queue_backpressure_if_drained(
        queue, True, lambda: resumed.append(True)
    )

    assert paused is False
    assert resumed == [True]


def test_queue_above_low_watermark_stays_paused():
    queue = asyncio.Queue()
    for _ in range(pty_route.WS_QUEUE_LOW):
        queue.put_nowait(b"x")
    resumed = []

    paused = pty_route._resume_queue_backpressure_if_drained(
        queue, True, lambda: resumed.append(True)
    )

    assert paused is True
    assert resumed == []


def test_unpaused_queue_does_not_emit_duplicate_resume():
    queue = asyncio.Queue()
    resumed = []

    paused = pty_route._resume_queue_backpressure_if_drained(
        queue, False, lambda: resumed.append(True)
    )

    assert paused is False
    assert resumed == []


def test_close_quietly_gives_up_on_blocked_close():
    """송신이 막힌 소켓에서는 close 프레임도 막힌다 — 기한 안에 포기해야 핸들러가 정리된다."""
    from resilience import wsutil

    class BlockedWS:
        async def close(self, code=1000, reason=""):
            await asyncio.Event().wait()

    async def run():
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        await wsutil.close_quietly(BlockedWS(), 4000, "lagging", timeout=0.05)
        return loop.time() - t0

    assert asyncio.run(run()) < 1.0


def test_stall_deadline_is_longer_than_lagging_deadline():
    from resilience import wsutil
    assert pty_route.WS_SEND_STALL_TIMEOUT > wsutil.SEND_TIMEOUT
    assert pty_route.WS_SEND_STALL_TIMEOUT < pty_route.WS_HEARTBEAT_TIMEOUT
    assert pty_route.WS_CLOSE_LAGGING not in (4001, 4004, 4005)   # 브라우저가 재연결하는 코드
