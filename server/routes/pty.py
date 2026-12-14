"""PTY 세션 CRUD + WebSocket 터미널 + 파일 업로드/다운로드."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import uuid
from pathlib import Path
from typing import Callable, Optional

from fastapi import APIRouter, File, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

import agent_status
import auth
import crypto_channel
from authz import leases as authz_leases
from authz import legacy_gate as authz_legacy_gate
from authz import legacy_use as authz_legacy_use
import deps as _deps  # 전역 카운터 직접 수정용
import file_store
import paste_prepare
import tmux_runner
from deps import (
    pty_mgr, session_store, output_watcher, _auto_responder, _prompt_detector,
    on_terminal_input,
)
from session_store import new_session_id
from i18n import tr
from resilience import wsutil

logger = logging.getLogger(__name__)

router = APIRouter()

# Phase 8 G2: 연결 한도 + 백프레셔 + 하트비트
WS_MAX_PER_SESSION = int(os.environ.get("VT_WS_MAX_PER_SESSION", "8"))
WS_MAX_TOTAL = int(os.environ.get("VT_WS_MAX_TOTAL", "32"))
WS_HEARTBEAT_INTERVAL = float(os.environ.get("VT_WS_HEARTBEAT_INTERVAL", "15.0"))
WS_HEARTBEAT_TIMEOUT = float(os.environ.get("VT_WS_HEARTBEAT_TIMEOUT", "45.0"))
WS_QUEUE_HIGH = 200
WS_QUEUE_LOW = 50
# 혼자이거나 모두 느린(=OS 역압이 걸린) 연결의 데이터·ping 송신 기한. uvicorn의 send는 전송 버퍼가
# low-water로 빠질 때까지 기다리고 배치 프레임은 최대 512KB라, 느린 폰 회선에서는 정상이어도 몇 초를
# 기다린다 — 여기에 2초를 걸면 끊김→재생→끊김이 반복된다. 이 값은 「영원히 막힘」만 막는다(하트비트
# 간격과 같고 브라우저 워치독 45초보다 짧다). 남들 사이에서 뒤처진 연결은 wsutil.SEND_TIMEOUT(2초).
WS_SEND_STALL_TIMEOUT = 15.0
# 서버가 이 연결만 끊을 때의 코드. 4001/4004/4005가 아니므로 브라우저는 일반 재연결 + 재생본으로 다시 그린다.
WS_CLOSE_LAGGING = 4000

_screen_cleanup_tasks: dict[str, asyncio.Task] = {}
SCREEN_DISCONNECT_GRACE = 5.0


async def _release_idle_screen(session_id: str) -> None:
    """브라우저가 떠난 attach만 끊는다. tmux 세션과 복구용 메타는 남긴다."""
    try:
        await asyncio.sleep(SCREEN_DISCONNECT_GRACE)
        if _deps.ws_count_per_session.get(session_id, 0):
            return
        info = session_store.get(session_id)
        if info and info.screen_id and info.tmux_name:
            pty_mgr.destroy_session(session_id)
            output_watcher.remove_session(session_id)
    finally:
        if _screen_cleanup_tasks.get(session_id) is asyncio.current_task():
            _screen_cleanup_tasks.pop(session_id, None)


def _resume_queue_backpressure_if_drained(
    send_queue: asyncio.Queue,
    pty_paused: bool,
    resume: Callable[[], None],
) -> bool:
    """송신 큐가 충분히 비었으면 큐 기반 PTY pause를 해제한다.

    이 판정은 새 PTY 출력이 들어오는 ``_on_data``가 아니라 큐를 실제로
    비우는 send worker에서 호출해야 한다. pause_read() 뒤에는 PTY reader가
    등록 해제되므로 새 ``_on_data`` 자체가 오지 않아, 그쪽에서만 LOW를
    검사하면 연결이 영구 정지한다.

    반환값은 갱신된 ``pty_paused`` 상태다. render pause는 별도 requester를
    사용하므로 여기서는 큐 requester만 해제한다.
    """
    if pty_paused and send_queue.qsize() < WS_QUEUE_LOW:
        resume()
        return False
    return pty_paused


def _ws_auth_token(ws: WebSocket) -> Optional[str]:
    """WS 인증: HTTP 미들웨어와 동일한 다중 소스(cookie/query/Bearer)를 수용.

    서명 세션 쿠키(사람) 또는 기계 토큰(데몬)을 auth.check_request로 판정한다.
    통과한 실제 토큰 문자열을 반환한다(호출부가 연결 유지 중 재검사할 수
    있도록 — `auth._ws_session_watchdog` 참고). 인증이 아예 꺼져 있으면(비밀번호도
    기계 토큰도 없는 로컬 전용 환경) 빈 문자열 ""을 반환한다 — 재검사할 대상이
    없다는 뜻. 실패하면 None.
    """
    if not auth.is_protected():
        return ""
    # 0) 호스트 전환 중계(routes/peer_relay.py)가 peer 서명을 검증한 뒤 넘긴
    #    소켓. `vt_relay`는 서버 코드만 scope에 심을 수 있는 키다. 재검사할 세션
    #    토큰이 없으므로 ""(인증 꺼짐과 같은 뜻)를 돌려준다.
    if ws.scope.get("vt_relay"):
        return ""
    if authz_legacy_gate.active():
        return _ws_auth_token_legacy(ws)
    # 1) HttpOnly 세션 쿠키 (/api/auth 후)
    cookie = ws.cookies.get("vt_session", "")
    if auth.check_request(cookie):
        return cookie
    # 2) query string (QR/URL 기계 토큰)
    q = ws.query_params.get("token", "")
    if auth.check_request(q):
        return q
    # 3) Authorization: Bearer (데몬)
    auth_hdr = ws.headers.get("authorization", "")
    if auth_hdr.startswith("Bearer "):
        bearer = auth_hdr[7:]
        if auth.check_request(bearer):
            return bearer
    return None


def _ws_auth_token_legacy(ws: WebSocket) -> Optional[str]:
    """`VT_AUTHZ_ENFORCE=legacy` — WS 는 서명 세션 쿠키(로그인한 브라우저)만. 기계 토큰은 Bearer 든 `?token=` 이든 쿠키 값이든
    받지 않는다(WS 는 unix socket 허용표에도 없다). 거절한 시도는 `legacy_token_denied` 로 센다."""
    cookie = ws.cookies.get("vt_session", "")
    if cookie and not (auth.VT_AUTH_TOKEN and hmac.compare_digest(cookie, auth.VT_AUTH_TOKEN)) and auth.verify_session(cookie):
        return cookie
    hdr = ws.headers.get("authorization", "")
    used_token = ws.query_params.get("token", "") or (hdr[7:] if hdr.startswith("Bearer ") else "") or (
        cookie if auth.VT_AUTH_TOKEN and cookie and hmac.compare_digest(cookie, auth.VT_AUTH_TOKEN) else "")
    if used_token and auth.VT_AUTH_TOKEN and hmac.compare_digest(used_token, auth.VT_AUTH_TOKEN):
        authz_legacy_use.record(ws.scope.get("path", ""), ws.headers.get("user-agent", ""), denied=True)
    return None


def _ws_auth(ws: WebSocket) -> bool:
    """`_ws_auth_token`의 불리언 판정만 필요한 호출부용."""
    return _ws_auth_token(ws) is not None


# --------------------------------------------------------------------------
# PTY 세션 CRUD
# --------------------------------------------------------------------------

@router.api_route("/api/sessions", methods=["GET", "HEAD"])
async def list_sessions(screen: str | None = None):
    # tmux가 `detach-on-destroy off`면 세션이 kill돼도 web의 attach 클라이언트가 다른
    # 세션으로 전환되어 살아남아 PTY가 EOF되지 않는다 → 죽은 tmux를 가리키는 web 세션이
    # 목록·메모리(PTY·scrollback)·클라이언트 터미널로 계속 쌓인다. 여기서 실제 tmux 존재를
    # 검증해 좀비 세션을 정리하고, 살아있는 것만 반환한다.
    panes = await tmux_runner.get_all_panes_async()
    live_tmux_names = {p.session for p in panes}
    if panes and any((info := session_store.get(sid)) and info.tmux_name and info.tmux_name not in live_tmux_names
                     for sid in list(pty_mgr.sessions)):
        # 목록에 없는 이름이 있다 — 끝난 세션일 수도, 터미널 안에서 이름만 바뀐 세션일 수도 있다. 지우기 전에 tmux 상태를
        # 한 번 반영해 개명을 따라간다(deps._follow_rename). 그래도 없는 이름만 좀비로 정리한다.
        from deps import on_tmux_change
        await on_tmux_change()
    origin_by_tmux = {p.session: p.origin for p in panes}
    result = []
    for s in list(pty_mgr.sessions.values()):
        info = session_store.get(s.session_id)
        tmux_name = info.tmux_name if info else None
        if screen and tmux_name and info.screen_id != screen:
            continue
        if tmux_name and tmux_name not in live_tmux_names:
            pty_mgr.destroy_session(s.session_id)
            session_store.remove(s.session_id)
            output_watcher.remove_session(s.session_id)
            continue
        result.append({
            "id": s.session_id,
            "name": info.name if info else s.session_id,
            "cols": s.cols,
            "rows": s.rows,
            # 클라이언트가 "이 세션 맥에서 열기" 등 tmux 전용 기능을 판단하는 데 필요.
            # 예전엔 이 필드가 없어서 페이지 로드 시 복원된 세션은 항상 "tmux 아님"으로
            # 오판됐다(sessions[id].tmuxName을 채울 소스 자체가 없었음).
            "tmux_name": tmux_name,
            # 만든 곳(local/peer/agent/external) — 같은 list-panes 호출에서 읽는다.
            "origin": origin_by_tmux.get(tmux_name, "external") if tmux_name else "external",
        })
    return result


@router.post("/api/sessions")
async def create_session(request: Request):
    body = {}
    try:
        body = await request.json()
    except Exception:
        pass
    cols = body.get("cols", 80)
    rows = body.get("rows", 24)
    name = body.get("name", "")
    session_id = new_session_id()
    pty_mgr.create_session(session_id, cols=cols, rows=rows)
    session_store.add(session_id, name=name)
    output_watcher.add_session(session_id)
    return {"id": session_id, "name": name or session_id}


@router.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str):
    info = session_store.get(session_id)
    tmux_name = info.tmux_name if info else None
    pty_mgr.destroy_session(session_id)
    session_store.remove(session_id)
    output_watcher.remove_session(session_id)
    _auto_responder.remove(session_id)  # 세션별 윈도우 dict 정리 (누수 방지)
    _prompt_detector.remove(session_id)
    return {"ok": True, "tmux_detached": tmux_name}


@router.post("/api/sessions/{session_id}/keys")
async def send_keys(session_id: str, request: Request):
    """N38(70-mobile.md §2) — 모바일 플릿 홈의 인라인 승인 버튼이 부르는 경로.

    `{"text": "1\\r"}` 형태로 받아 그대로 PTY에 쓴다 — WS 입력 경로(위 ws_pty의
    bytes 분기)와 동급 권한이라 신규 엔드포인트지만 승격은 요구하지 않는다
    (터미널에 타이핑하는 것과 다를 바 없다, ADR-22의 승격 요구는 git 쓰기
    한정). 인증은 TokenAuthMiddleware가 이 경로도 이미 보호한다(예외 목록에
    없음) — 여기서 별도 처리 없음.
    """
    if session_id not in pty_mgr.sessions:
        return JSONResponse({"error": "not_found"}, status_code=404)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad_request"}, status_code=400)
    text = body.get("text")
    if not isinstance(text, str) or not text:
        return JSONResponse({"error": "bad_request", "reason": "text required"}, status_code=400)

    # P1-1(ADR-33) — 승인 응답 경쟁. `prompt_id`가 실려 오면 이 요청이 그
    # 토큰을 소비했을 때만 아래로 내려간다 — 부수효과(PTY 쓰기)는 경쟁을
    # 이긴 뒤에만 일어난다.
    # `prompt_id`가 없으면(터미널 직접 타이핑, WS 입력, 구버전 클라이언트)
    # 기존 동작 그대로 통과한다.
    prompt_id = body.get("prompt_id")
    if prompt_id is not None:
        # 토큰은 이 PTY가 지금 보여 주는 세션의 것이다(클라이언트가 옮겨 갔을 수 있다, deps).
        tmux_name = _deps.tmux_for_pty(session_id)
        if not tmux_name or not agent_status.consume_prompt(tmux_name, str(prompt_id)):
            return JSONResponse({"error": "stale_prompt"}, status_code=409)
    try:
        # WS 입력 경로와 같은 해제 판정: 이 세션에 뭔가 써 넣는 것 자체가
        # "사람이 답했다"는 가장 확실한 신호다(§2: 버튼도 답이다).
        on_terminal_input(session_id, text)
        pty_mgr.write(session_id, text.encode())
    except ValueError:
        return JSONResponse({"error": "not_found"}, status_code=404)
    return {"ok": True}


@router.post("/api/sessions/{session_id}/paste")
async def paste_session(session_id: str, request: Request):
    """N24(2.1.5 2/n) — 붙여넣기 전용 HTTP 경로. WS의 `{"type":"paste"}`와
    같은 함수를 부른다(`/keys`가 WS bytes 프레임과 짝인 것과 같은 관계).
    WS가 닫힌 사이 붙여넣는 경우(모바일 백그라운드 복귀 등)를 위한 대체 경로.
    """
    if session_id not in pty_mgr.sessions:
        return JSONResponse({"error": "not_found"}, status_code=404)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad_request"}, status_code=400)
    text = body.get("text")
    if not isinstance(text, str) or not text:
        return JSONResponse({"error": "bad_request", "reason": "text required"}, status_code=400)
    try:
        on_terminal_input(session_id, text)
        info = session_store.get(session_id)
        pty_mgr.paste(session_id, text, is_tmux=bool(info and info.tmux_name),
                      tmux_name=info.tmux_name if info else None)
    except ValueError:
        return JSONResponse({"error": "not_found"}, status_code=404)
    except paste_prepare.LineTooLong as e:
        # N26 — 정규 모드 한 줄 한계 초과. 413(Payload Too Large)이 뜻에 맞다.
        return JSONResponse(
            {"error": "line_too_long", "max_line": e.max_line, "reason": str(e)},
            status_code=413,
        )
    except RuntimeError as e:
        # tmux paste-buffer 실패 — 조용히 삼키지 않는다(계획서 4-4 위험 3).
        return JSONResponse({"error": "paste_failed", "reason": str(e)}, status_code=502)
    return {"ok": True}


@router.patch("/api/sessions/{session_id}")
async def rename_session(session_id: str, request: Request):
    body = await request.json()
    name = body.get("name", "").strip()
    info = session_store.get(session_id)
    if not info:
        return JSONResponse({"error": "Session not found"}, status_code=404)
    if not name:
        return {"id": session_id, "name": info.name, "tmux_name": info.tmux_name}

    # 별칭(2026-11 설계) — tmux 세션의 이름 바꾸기는 tmux 이름(ID)이 아니라 세션 기록의 별칭을 바꾼다. 한글을 쓸 수 있고 살아 있는
    # 다른 세션과 겹치면 거절한다. 기록에 아직 없으면(만든 직후) 한 번 관측해 올린 뒤 다시 찾는다. tmux 이름 바꾸기 폴백은 없다.
    if info.tmux_name:
        from session_catalog import db as catalog, inventory
        try:
            found = await asyncio.to_thread(catalog.alias_session_for_tmux_name, info.tmux_name)
            if not found:
                await asyncio.to_thread(inventory.reconcile)
                found = await asyncio.to_thread(catalog.alias_session_for_tmux_name, info.tmux_name)
            if not found:
                return JSONResponse({"error": "alias_unavailable", "name": name}, status_code=503)
            for attempt in (0, 1):
                try:
                    await asyncio.to_thread(catalog.edit_session, found[0], found[1], title=name)
                    break
                except catalog.Refused as error:
                    if error.code != "revision_conflict" or attempt:
                        raise
                    found = await asyncio.to_thread(catalog.alias_session_for_tmux_name, info.tmux_name) or found
        except catalog.Refused as error:
            return JSONResponse({"error": error.code, "name": name}, status_code=error.status)
        import tmux_runner
        await tmux_runner.set_option_async(f"={info.tmux_name}:", "@fsh_alias", name.strip())   # 창 제목 — 실패하면 다음 관측이 맞춘다
        info.name = name.strip()
        return {"id": session_id, "name": info.name, "alias": info.name, "tmux_name": info.tmux_name, "tmux_renamed": False}
    info.name = name   # tmux가 아닌 일반 터미널 — 이 화면의 이름만
    return {"id": session_id, "name": info.name, "tmux_name": info.tmux_name, "tmux_renamed": False}


# --------------------------------------------------------------------------
# 파일 업로드 (다운로드는 routes/files.py의 /api/files/{id}/download — N19)
# --------------------------------------------------------------------------

@router.post("/api/upload")
async def upload_file(request: Request, file: UploadFile = File(...), session_id: str = Query("")):
    # 저장소는 file_store가 관리(0700 디렉토리 + id 기반 실경로). 여기서는 스트리밍
    # 수신 + 크기 상한만 담당하고, 다 받은 뒤 file_store.add_from_upload로 편입한다.
    if authz_leases.enforced() and session_id:        # 그 세션 작업 폴더로 넘어가는 파일 — 남의 lease 폴더면 막는다
        cwd = await asyncio.to_thread(authz_leases.session_cwd, session_id)
        blocked = await authz_leases.enforce_write(request, [cwd] if cwd else [], op="upload")
        if blocked is not None:
            return blocked
    # 디스크 쓰기와 저장소 편입(flock, 최대 5초 대기)은 스레드에서 한다. 이벤트 루프 위에서 하면 큰 파일 복사나
    # CLI가 쥔 잠금 동안 터미널 WebSocket까지 서버 전체가 멈춘다.
    try:
        result = await asyncio.to_thread(_store_upload, file.file, file.filename or "", session_id or None)
    except OSError as e:
        logger.warning(f"upload 실패: {e}")
        return JSONResponse({"error": "write failed"}, status_code=500)
    if result is None:
        return JSONResponse(
            {"error": "file too large", "max_mb": file_store.MAX_UPLOAD_BYTES // (1024 * 1024)},
            status_code=413,
        )
    item, path, size = result
    return {"ok": True, "id": item["id"], "path": path, "size": size}


def _store_upload(src, filename: str, session: str | None):
    """받아 둔 업로드(`UploadFile.file`)를 저장소로 옮긴다. blocking — to_thread로 부른다.

    상한을 넘으면 None, 아니면 (항목, 실경로, 크기). 청크 단위로 복사하며 상한을 건다 — 예전엔 await file.read()로
    전체를 메모리에 올려서 큰 파일 하나로 서버(=내 맥)를 OOM으로 밀어낼 수 있었다."""
    file_store.files_dir().mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(file_store.files_dir(), 0o700)
    except OSError:
        pass
    tmp = file_store.files_dir() / f".tmp-{uuid.uuid4().hex}"
    size = 0
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as out:
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > file_store.MAX_UPLOAD_BYTES:
                    out.close()
                    tmp.unlink(missing_ok=True)
                    return None
                out.write(chunk)
        item = file_store.add_from_upload(tmp, filename, size, session=session)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return item, str(file_store.real_path_for(item["id"])), size


# --------------------------------------------------------------------------
# WebSocket 터미널
# --------------------------------------------------------------------------

async def _safe_send(ws: WebSocket, data: bytes) -> None:
    try:
        await ws.send_bytes(data)
    except Exception:
        pass


@router.websocket("/ws/{session_id}")
async def ws_terminal(ws: WebSocket, session_id: str):
    _auth_token = _ws_auth_token(ws)
    if _auth_token is None:
        await ws.close(code=4001, reason="Unauthorized")
        return
    await ws.accept()

    info = session_store.get(session_id)
    if info and info.screen_id:
        supplied_screen = ws.query_params.get("screen")
        if supplied_screen != info.screen_id:
            await wsutil.close_quietly(ws, 4001, "Screen mismatch")
            return

    pending_cleanup = _screen_cleanup_tasks.pop(session_id, None)
    if pending_cleanup:
        pending_cleanup.cancel()

    if session_id not in pty_mgr.sessions:
        if info and info.screen_id and info.tmux_name:
            from routes.tmux import _get_attach_lock, revive_tmux_attach
            async with _get_attach_lock(info.tmux_name):
                await revive_tmux_attach(info)

    if session_id not in pty_mgr.sessions:
        await wsutil.close_quietly(ws, 4004, "Session not found")
        return

    # 연결 한도 검사
    if _deps.ws_total_count >= WS_MAX_TOTAL:
        await wsutil.close_quietly(ws, 1013, "Max total connections")
        return
    per_session = _deps.ws_count_per_session.get(session_id, 0)
    if per_session >= WS_MAX_PER_SESSION:
        await wsutil.close_quietly(ws, 1013, "Max per-session connections")
        return

    # A2: 한도 검사 통과 직후 카운터를 즉시 증가시킨다. 예전엔(A1) 증가를 E2E 협상
    # 성공 이후로 미뤘는데, E2E 핸드셰이크에는 실제 await(최대 10초 receive_text)가
    # 있어 그 사이 동시에 들어온 여러 ?e2e=1 연결이 전부 한도 검사를 통과해버리는
    # TOCTOU 레이스가 있었다 — WS_MAX_PER_SESSION/WS_MAX_TOTAL을 넘겨 연결이 쌓였다.
    # 이제는 한도 검사 직후(await 없는 구간)에 증가시키고, 아래 try/finally가
    # 핸드셰이크 실패를 포함한 모든 종료 경로에서 감소를 보장한다.
    _deps.ws_count_per_session[session_id] = _deps.ws_count_per_session.get(session_id, 0) + 1
    _deps.ws_total_count += 1

    loop = asyncio.get_running_loop()
    last_pong = loop.time()
    send_queue: asyncio.Queue = asyncio.Queue(maxsize=WS_QUEUE_HIGH * 2)
    pty_paused = False
    render_paused = False
    ws_id = id(ws)
    send_task: Optional[asyncio.Task] = None
    hb_task: Optional[asyncio.Task] = None
    recv_task: Optional[asyncio.Task] = None
    drop_wait: Optional[asyncio.Task] = None
    # 이 연결만 끊기로 했다(뒤처짐·송신 기한·하트비트). 막힌 소켓은 receive()도 안 돌아오므로 수신 루프를
    # 따로 돌리고, 이 이벤트가 서면 그 태스크를 취소해 finally 정리를 반드시 돌린다.
    drop_event = asyncio.Event()
    drop_close: tuple[int, str] = (WS_CLOSE_LAGGING, "")
    on_data = None  # subscribe() 여부의 표식 겸 finally에서 쓸 콜백 레퍼런스
    # 실사용 중 발견 — 세션 쿠키가 24시간 뒤 만료돼도 이미 열린 WS는 계속
    # 살아있었다(auth.py의 `_ws_session_watchdog` 설명 참고). 핸드셰이크 인증에
    # 쓰인 토큰을 들고 연결 내내 주기적으로 재검사한다.
    session_watchdog = auth.spawn_session_watchdog(ws, _auth_token)

    async def _watch_pty_exit():
        # tmux detach는 PTY만 끝내고 브라우저 WS는 남길 수 있다. 현재 소켓에
        # 종료 이유를 전달해 자동 재연결이 잘린 화면을 즉시 되살리지 않게 한다.
        while True:
            await asyncio.sleep(0.5)
            if session_id in pty_mgr.sessions:
                continue
            info = session_store.get(session_id)
            still_exists = bool(info and info.tmux_name
                                and await tmux_runner.has_session_async(info.tmux_name))
            await wsutil.close_quietly(ws, 4005 if still_exists else 4004,
                                       "Screen detached" if still_exists else "Session destroyed")
            return

    pty_exit_watch = asyncio.create_task(_watch_pty_exit())

    try:
        # E2E 협상
        e2e_requested = (
            ws.query_params.get("e2e", "") in ("1", "true", "yes")
            or crypto_channel.is_enabled()
        )
        channel = None
        if e2e_requested and crypto_channel.is_available():
            server_kp = crypto_channel.new_server_keypair()
            if server_kp is None:
                await wsutil.close_quietly(ws, 4500, "E2E unavailable")
                return
            try:
                await asyncio.wait_for(ws.send_text(json.dumps({
                    "type": "e2e-hello",
                    "pub": server_kp.public_b64,
                    "identity_pub": server_kp.identity_pub_b64,
                    "sig": server_kp.sig_b64,
                })), wsutil.SEND_TIMEOUT)
            except asyncio.TimeoutError:
                await wsutil.close_quietly(ws, 4400, "E2E handshake failed")
                return
            try:
                first = await asyncio.wait_for(ws.receive_text(), timeout=10.0)
                handshake = json.loads(first)
                if handshake.get("type") == "e2e-ack" and handshake.get("pub"):
                    channel = crypto_channel.Channel.derive(server_kp.private, handshake["pub"])
                    logger.info(f"[E2E] 핸드셰이크 성공 sid={session_id}")
                else:
                    await wsutil.close_quietly(ws, 4400, "E2E handshake invalid")
                    return
            except (asyncio.TimeoutError, Exception) as e:
                logger.warning(f"[E2E] 핸드셰이크 실패: {e}")
                await wsutil.close_quietly(ws, 4400, "E2E handshake failed")
                return

        def _drop(code: int, reason: str) -> None:
            nonlocal drop_close
            if drop_event.is_set():
                return
            drop_close = (code, reason)
            drop_event.set()
            logger.info(f"[ws] 이 연결만 끊음 sid={session_id}: {reason}")

        def _lagging() -> bool:
            # pause를 요청했는데 세션 reader는 돌고 있다 = 다른 구독자는 받고 있고 이 연결만 뒤처졌다.
            return (pty_paused or render_paused) and not pty_mgr.is_paused(session_id)

        def _send_deadline() -> float:
            return wsutil.SEND_TIMEOUT if _lagging() else WS_SEND_STALL_TIMEOUT

        def _on_data(data: bytes):
            nonlocal pty_paused
            # 출력 감시·자동 응답·프롬프트 감지는 여기(연결마다)가 아니라 세션당 한 번 돈다
            # (deps._observe_pty_output, PTYManager.output_observers).
            if drop_event.is_set():
                return
            out = channel.encrypt_simple(data) if channel else data
            try:
                send_queue.put_nowait(out)
            except asyncio.QueueFull:
                # 큐가 찼다는 건 이 연결의 pause가 reader를 못 세웠다는 뜻이다(다른 구독자가 받고 있다).
                # 예전엔 오래된 프레임을 버렸는데, 중간이 빠진 스트림은 화면을 깨뜨린다. 더 넣지 않고
                # 이 연결만 끊는다 — 브라우저가 다시 붙어 재생본으로 화면을 새로 그린다.
                _drop(WS_CLOSE_LAGGING, "lagging")
                return
            qs = send_queue.qsize()
            if qs > WS_QUEUE_HIGH and not pty_paused:
                pty_paused = True
                pty_mgr.pause_read(session_id, ws_id, owner=ws_id)

        async def _send_worker():
            nonlocal pty_paused
            while True:
                try:
                    data = await send_queue.get()
                    await asyncio.wait_for(ws.send_bytes(data), _send_deadline())
                    # 큐를 비우는 주체가 재개도 책임진다. PTY reader가 pause된 뒤엔
                    # _on_data가 더 호출되지 않으므로 그 경로에서는 LOW 도달을
                    # 관찰할 수 없다.
                    pty_paused = _resume_queue_backpressure_if_drained(
                        send_queue,
                        pty_paused,
                        lambda: pty_mgr.resume_read(session_id, ws_id),
                    )
                except asyncio.TimeoutError:
                    # 송신 가능 대기에서 기한을 넘겼다(취소돼도 프레임은 반쯤 쓰이지 않는다 — uvicorn은
                    # 대기 뒤에 한 번에 쓴다). 반쯤 열린 소켓이 PTY를 붙잡지 않게 이 연결을 끝낸다.
                    _drop(WS_CLOSE_LAGGING, "send timeout")
                    return
                except (WebSocketDisconnect, RuntimeError):
                    return
                except Exception as e:
                    logger.debug(f"[ws] send error: {e}")
                    return

        async def _heartbeat_loop():
            while True:
                await asyncio.sleep(WS_HEARTBEAT_INTERVAL)
                if loop.time() - last_pong > WS_HEARTBEAT_TIMEOUT:
                    logger.info(f"[ws] heartbeat timeout sid={session_id}")
                    _drop(1001, "heartbeat timeout")
                    return
                try:
                    await asyncio.wait_for(ws.send_text(json.dumps({"type": "ping"})), _send_deadline())
                except asyncio.TimeoutError:
                    _drop(WS_CLOSE_LAGGING, "send timeout")
                    return
                except Exception:
                    return

        # C3: scrollback을 live 데이터와 같은 send_queue로 흘려보낸다. 예전엔 subscribe로
        # live 데이터가 큐에 쌓이는 동안 scrollback을 직접 보내 두 전송 경로가
        # 경쟁했다(재접속 tail 중복/역전). scrollback을 먼저 큐에 넣고 subscribe하면 단일
        # FIFO 경로로 순서가 보장된다.
        # S1: 재생본은 바이트로 합쳐 64KB 프레임 몇 개로 보낸다(get_replay_frames, 최대 4개).
        # 예전엔 저장 조각을 하나씩 큐에 넣어 256KB가 수천 프레임이 됐고, 큐(maxsize 400) 여유에
        # 맞춰 앞(오래된 쪽)을 버려 재생이 짧아졌다(2026-11-28).
        # _send_worker를 먼저 띄워 큐를 동시에 비우게 한다.
        # 재생본은 저장할 때 이미 질의·OSC 52·BEL을 뺀 사본이라(server/replay_filter.py)
        # 「여기까지가 재생분」 표식(옛 scrollback_end)을 따로 보내지 않는다.
        send_task = asyncio.create_task(_send_worker())

        replay_frames = pty_mgr.get_replay_frames(session_id)
        available = send_queue.maxsize - send_queue.qsize()
        if 0 <= available < len(replay_frames):
            replay_frames = replay_frames[-available:] if available > 0 else []
        for chunk in replay_frames:
            out = channel.encrypt_simple(chunk) if channel else chunk
            try:
                send_queue.put_nowait(out)
            except asyncio.QueueFull:
                break
        on_data = _on_data
        pty_mgr.subscribe(session_id, on_data, owner=ws_id)

        hb_task = asyncio.create_task(_heartbeat_loop())
        prober = wsutil.Prober()

        async def _receive_loop():
            nonlocal last_pong, render_paused
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.receive":
                    if "text" in msg:
                        data = json.loads(msg["text"])
                        msg_type = data.get("type")
                        if msg_type == "resize":
                            try:
                                pty_mgr.resize(session_id, data["cols"], data["rows"])
                            except ValueError:
                                # 세션이 이미 kill/destroy된 뒤 도착한 지연 메시지 — 클라이언트가
                                # 이미 아는 상황(4004)으로 정리해서 재연결 스톰 대신 깔끔히 중단시킨다.
                                await wsutil.close_quietly(ws, 4004, "Session destroyed")
                                return
                        elif msg_type == "pong":
                            last_pong = loop.time()
                        elif msg_type == "probe":
                            # 화면 복귀 뒤 생존 확인(resilience/wsutil.py). 살아 있다는 증거라 last_pong도 갱신한다.
                            last_pong = loop.time()
                            await wsutil.send_probe_ack(ws, prober.ack_for(data))
                        elif msg_type == "render_pause":
                            # R2: WS 송신 큐(_on_data)만으로는 "네트워크로는 다 나갔는데
                            # 클라이언트 xterm.js 렌더링이 못 따라가는" 상황을 못 잡는다.
                            # 클라이언트가 xterm write() 완료 콜백 기준으로 직접 신호를
                            # 보낸다 — pause_read는 requester별 카운트라 _on_data의
                            # 큐 기반 pause와 독립적으로 겹쳐도 안전하다(둘 다 resume해야
                            # 재개).
                            render_paused = True
                            pty_mgr.pause_read(session_id, f"{ws_id}-render", owner=ws_id)
                        elif msg_type == "render_resume":
                            render_paused = False
                            pty_mgr.resume_read(session_id, f"{ws_id}-render")
                        elif msg_type == "paste":
                            # N24(2.1.5 2/n) — 붙여넣기 전용 경로. 클라이언트는
                            # 원문만 보내고 마커·개행·제어문자 처리는 서버가
                            # 한다(input_mode.py의 판정을 따른다). tmux 세션은
                            # N25(3/n)가 tmux 자신에게 위임한다.
                            text = data.get("text")
                            if isinstance(text, str) and text:
                                on_terminal_input(session_id, text)
                                info = session_store.get(session_id)
                                try:
                                    pty_mgr.paste(session_id, text, is_tmux=bool(info and info.tmux_name),
                                                  tmux_name=info.tmux_name if info else None)
                                except ValueError:
                                    await wsutil.close_quietly(ws, 4004, "Session destroyed")
                                    return
                                except paste_prepare.LineTooLong as e:
                                    # N26 — 정규 모드 한 줄 한계 초과. 이미 안
                                    # 보냈다(pty_manager가 write 전에 거절) —
                                    # 알리기만 한다.
                                    try:
                                        await asyncio.wait_for(ws.send_json({
                                            "type": "paste_line_too_long",
                                            "max_line": e.max_line,
                                            "reason": str(e),
                                        }), wsutil.SEND_TIMEOUT)
                                    except Exception:
                                        pass
                                except RuntimeError as e:
                                    # tmux paste-buffer 실패(죽은 pane 등) — 조용히
                                    # 삼키지 않는다. 세션 자체는 살아있으니 WS는
                                    # 안 끊고 클라이언트에 알리기만 한다.
                                    try:
                                        await asyncio.wait_for(ws.send_json({"type": "paste_failed", "reason": str(e)}), wsutil.SEND_TIMEOUT)
                                    except Exception:
                                        pass
                    elif "bytes" in msg:
                        payload = msg["bytes"]
                        if channel:
                            try:
                                payload = channel.decrypt(payload)
                            except Exception as e:
                                logger.warning(f"[E2E] 복호화 실패: {e}")
                                continue
                        try:
                            # A3 해제 판정: 사용자가 이 pane에 직접 입력했다면 승인
                            # 대기는 끝났다(사람이 실제로 답한 가장 확실한 신호).
                            on_terminal_input(session_id, payload)
                            pty_mgr.write(session_id, payload)
                        except ValueError:
                            # kill 버튼으로 세션이 방금 destroy된 것과 클라이언트의 마지막 입력이
                            # 경쟁하면 여기서 터진다 — 예전엔 이게 잡히지 않아 전체 핸들러가
                            # traceback과 함께 죽고 "서버 연결 끊김"으로 보였다.
                            await wsutil.close_quietly(ws, 4004, "Session destroyed")
                            return
                elif msg["type"] == "websocket.disconnect":
                    break

        recv_task = asyncio.create_task(_receive_loop())
        drop_wait = asyncio.create_task(drop_event.wait())
        await asyncio.wait({recv_task, drop_wait}, return_when=asyncio.FIRST_COMPLETED)
        if recv_task.done():
            recv_task.result()   # WebSocketDisconnect 등은 아래 except/finally로
        else:
            recv_task.cancel()
            await wsutil.close_quietly(ws, *drop_close)
    except WebSocketDisconnect:
        pass
    finally:
        # E2E 핸드셰이크 실패 등으로 subscribe()에 도달하지 못했으면 on_data는 None —
        # 그 경우 unsubscribe할 대상이 없으므로 건너뛴다.
        if on_data is not None:
            pty_mgr.unsubscribe(session_id, on_data)
        for task in (send_task, hb_task, recv_task, drop_wait):
            if task is not None:
                task.cancel()
        session_watchdog.cancel()
        pty_exit_watch.cancel()
        if pty_paused:
            pty_mgr.resume_read(session_id, ws_id)
        # R2: 클라이언트가 render_pause만 보내고 render_resume 전에 끊긴 경우
        # _pause_requesters에 requester가 영영 남아 read loop이 계속 막힌다 —
        # resume_read는 없는 requester를 지워도 안전(discard)하므로 무조건 호출.
        pty_mgr.resume_read(session_id, f"{ws_id}-render")
        # A2: 핸드셰이크 실패를 포함한 모든 종료 경로에서 위에서 올린 카운터를 되돌린다.
        _deps.ws_count_per_session[session_id] = max(0, _deps.ws_count_per_session.get(session_id, 1) - 1)
        if _deps.ws_count_per_session[session_id] == 0:
            _deps.ws_count_per_session.pop(session_id, None)
            info = session_store.get(session_id)
            if info and info.screen_id and info.tmux_name:
                _screen_cleanup_tasks[session_id] = asyncio.create_task(_release_idle_screen(session_id))
        _deps.ws_total_count = max(0, _deps.ws_total_count - 1)


# --------------------------------------------------------------------------
# 알림 WebSocket + on_task_complete 콜백
# --------------------------------------------------------------------------

import platform_utils as _platform_utils


async def on_task_complete(session_id: str, summary: str, audio: bytes):
    from deps import notify_clients
    meta = json.dumps({
        "type": "task_complete",
        "session_id": session_id,
        "summary": summary,
        "has_audio": len(audio) > 0,
    })
    dead = set()
    # 출력 idle 감시는 완료 표시·외부 알림만 맡는다. 훅 기반 음성과 중복 재생하지 않는다.
    for ws in list(notify_clients):
        try:
            await ws.send_text(meta)
        except Exception:
            dead.add(ws)
    notify_clients -= dead
    # 푸시 생략 조건은 설정 규칙(notify_rules, `notify.donePush`/`notify.doneSkip`)을 따른다 — 기본은 그 세션을
    # 보고 있는 화면이 있을 때만 생략. 예전처럼 `/ws-notify` 연결 하나(숨은 탭)가 모든 푸시를 막지 않는다.
    try:
        import notify_rules
        import push
        info = session_store.get(session_id)
        tmux_name = info.tmux_name if info else None
        rule = await asyncio.to_thread(notify_rules.read, "done")
        ok, why = notify_rules.decide("done", sessions=[tmux_name], connected=lambda: bool(notify_clients), rule=rule)
        if not ok:
            logger.info("작업 완료 푸시 생략 — %s", why)
        elif push.available():
            await asyncio.to_thread(push.send, tr("작업 완료"), tr("터미널에서 확인하세요"), "/")
    except Exception as e:
        logger.warning("web push 발송 실패: %s", e)


@router.websocket("/ws-notify")
async def ws_notify(ws: WebSocket):
    from deps import notify_clients
    token = _ws_auth_token(ws)
    if token is None:
        await ws.close(code=4001, reason="Unauthorized")
        return
    await ws.accept()
    notify_clients.add(ws)
    session_watchdog = auth.spawn_session_watchdog(ws, token)
    prober = wsutil.Prober()
    try:
        while True:
            msg = await ws.receive_text()
            data = json.loads(msg)
            if wsutil.is_probe(data):
                await wsutil.send_probe_ack(ws, prober.ack_for(data))
            elif data.get("type") == "set_watch":
                sid = data.get("session_id")
                output_watcher.set_enabled(sid, data.get("enabled", True))
            elif data.get("type") == "set_timeout":
                sid = data.get("session_id")
                output_watcher.set_idle_timeout(sid, data.get("timeout", 3.0))
    except WebSocketDisconnect:
        pass
    finally:
        session_watchdog.cancel()
        notify_clients.discard(ws)
