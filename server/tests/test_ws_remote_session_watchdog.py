"""원격 터미널 프록시(`/ws/remote/*`)와 호스트 중계 WS(`/ws/hosts/*/relay/*`)의 세션 재검사.

두 라우트는 핸드셰이크 때 한 번만 인증을 보고 `auth.spawn_session_watchdog`를 걸지 않아서, 이 맥에서
기기를 회수하거나 로그인 세션이 만료돼도 이미 열린 원격 터미널이 그대로 살아 있었다(로컬 칸
`routes/pty.py`는 4001 로 닫는다). 진짜 서명 세션 쿠키 + 진짜 기기 목록으로 «연결 중 회수 → 4001 로 닫고
상류도 끊는다»를 확인한다. 상류(B)와 네트워크는 가짜다.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from shared_testkit import auth_mod  # noqa: F401  (fixture)
from routes import host_relay, peer_proxy


class FakeBrowser:
    def __init__(self, cookie: str = ""):
        self.sent: list = []
        self.closed: list = []
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.cookies = {"vt_session": cookie} if cookie else {}
        self.query_params: dict = {}
        self.headers: dict = {}
        self.scope: dict = {"path": "/ws/remote/h/dev"}
        self.url = SimpleNamespace(query="")

    async def accept(self): ...

    async def send_text(self, t):
        self.sent.append(t)

    async def send_bytes(self, b):
        self.sent.append(b)

    async def receive(self):
        return await self.inbox.get()

    async def close(self, code=1000, reason=""):
        if self.closed:
            # 실제 WebSocket 도 두 번째 close 에서 예외를 낸다 — 라우트의 finally 가 삼키는지 같이 본다.
            raise RuntimeError("already closed")
        self.closed.append((code, reason))


class FakeUpstream:
    def __init__(self):
        self.close_code = None
        self.close_reason = ""
        self.sent: list = []
        self._closed = asyncio.Event()

    def __aiter__(self):
        return self

    async def __anext__(self):
        await self._closed.wait()
        raise StopAsyncIteration

    async def send(self, m):
        self.sent.append(m)

    async def close(self):
        self.close_code = self.close_code or 1000
        self._closed.set()


@pytest.fixture
def world(auth_mod, monkeypatch):
    """비밀번호가 걸린 서버 + 등록된 기기 하나 + 그 기기에 묶인 세션 쿠키. 재검사 간격만 짧게."""
    import websockets

    monkeypatch.setattr(auth_mod, "VT_AUTH_PASSWORD_HASH", "scrypt$dummy")
    _secret, device_id = auth_mod.register_device("phone")
    cookie = auth_mod.make_session(device_id)
    assert auth_mod.check_request(cookie)

    real_spawn = auth_mod.spawn_session_watchdog
    monkeypatch.setattr(auth_mod, "spawn_session_watchdog",
                        lambda ws, token, interval=60.0: real_spawn(ws, token, interval=0.02))
    peer = {"id": "h", "url": "http://x:1", "label": "B"}
    import sys
    assert sys.modules["auth"] is auth_mod   # 라우트가 부르는 auth 가 fixture 가 다시 읽은 바로 그 모듈
    for mod in (peer_proxy, host_relay):
        monkeypatch.setattr(mod.host_gate, "enforced", lambda: False)
        monkeypatch.setattr(mod.host_store, "find_peer", lambda hid: peer)
        monkeypatch.setattr(mod.peer_client, "_signed_headers", lambda *a, **k: {})
    ups: list = []

    async def fake_connect(url, **kw):
        ups.append(FakeUpstream())
        return ups[-1]

    monkeypatch.setattr(websockets, "connect", fake_connect)
    return SimpleNamespace(auth=auth_mod, device_id=device_id, cookie=cookie, ups=ups)


def _routes():
    return [
        ("remote", lambda ws: peer_proxy.ws_remote(ws, "h", "dev")),
        ("relay", lambda ws: host_relay.host_relay_ws(ws, "h", "ws/dev")),
    ]


@pytest.mark.parametrize("name,route", _routes())
def test_device_revoke_closes_open_remote_socket(world, name, route):
    async def main():
        ws = FakeBrowser(world.cookie)
        task = asyncio.create_task(route(ws))
        await asyncio.sleep(0.1)
        assert not task.done(), "유효한 세션인데 열리자마자 닫혔다"
        assert ws.closed == []
        world.auth.revoke_device(world.device_id)
        await asyncio.wait_for(task, 2)   # 브라우저가 아무것도 안 보내도 프록시가 스스로 끝난다
        return ws

    ws = asyncio.run(main())
    assert ws.closed[0] == (4001, "session_expired")
    assert world.ups and world.ups[0]._closed.is_set()   # 상류(B) 연결도 끊었다


@pytest.mark.parametrize("name,route", _routes())
def test_session_expiry_closes_open_remote_socket(world, name, route):
    async def main():
        ws = FakeBrowser(world.auth.make_session(world.device_id, ttl=2))
        task = asyncio.create_task(route(ws))
        await asyncio.sleep(0.1)
        assert not task.done()
        await asyncio.wait_for(task, 4)   # 쿠키 exp(1~2초 뒤) 를 넘기면 닫힌다
        return ws

    ws = asyncio.run(main())
    assert ws.closed[0] == (4001, "session_expired")
    assert world.ups[0]._closed.is_set()


@pytest.mark.parametrize("name,route", _routes())
def test_valid_session_stays_open_until_browser_leaves(world, name, route):
    async def main():
        ws = FakeBrowser(world.cookie)
        task = asyncio.create_task(route(ws))
        await asyncio.sleep(0.2)           # 재검사가 여러 번 돈다
        assert not task.done()
        await ws.inbox.put({"type": "websocket.disconnect"})
        await asyncio.wait_for(task, 2)
        return ws

    ws = asyncio.run(main())
    assert all(code != 4001 for code, _ in ws.closed)


@pytest.mark.parametrize("name,route", _routes())
def test_unprotected_server_has_nothing_to_recheck(world, name, route, monkeypatch):
    """인증이 꺼진 서버(토큰 "")에서는 감시 태스크가 바로 끝난다 — 그걸로 프록시가 끝나면 안 된다."""
    monkeypatch.setattr(world.auth, "VT_AUTH_PASSWORD_HASH", "")

    async def main():
        ws = FakeBrowser()
        task = asyncio.create_task(route(ws))
        await asyncio.sleep(0.15)
        assert not task.done()
        await ws.inbox.put({"type": "websocket.disconnect"})
        await asyncio.wait_for(task, 2)
        return ws

    ws = asyncio.run(main())
    assert all(code != 4001 for code, _ in ws.closed)


@pytest.mark.parametrize("name,route", _routes())
def test_relayed_socket_is_not_session_checked(world, name, route):
    """peer 서명으로 들어온 중계 소켓(`vt_relay`)은 세션 쿠키가 없다 — 회수 감시는 peer_relay 의 몫이다."""
    async def main():
        ws = FakeBrowser()
        ws.scope["vt_relay"] = "peer-1"
        task = asyncio.create_task(route(ws))
        await asyncio.sleep(0.15)
        assert not task.done()
        await ws.inbox.put({"type": "websocket.disconnect"})
        await asyncio.wait_for(task, 2)

    asyncio.run(main())
