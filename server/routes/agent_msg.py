"""에이전트 간 메시지 — 이 맥에서 보내는 쪽 API (agent_msg.py 머리말 참고).

`fsh mcp`(에이전트가 쓰는 MCP 도구)와 `fsh msg`(CLI)가 부른다. 둘 다 이 서버의
평소 인증(기계 토큰 Bearer)을 지난다. 받는 쪽은 `routes/peer.py`의
`/api/peer/agent/message`다 — 다른 맥에서 오는 요청은 거기로만 들어온다.

보낸 세션은 호출자가 이름으로 주장하지 않고 **`$TMUX_PANE`으로 서버가 정한다**
(`pane_resolve`, 훅·`fsh pane report`와 같은 3단 해석). 답장 주소가 여기서 나오므로
에이전트가 아무 세션인 척 쓸 수 없어야 한다. tmux 밖에서 보내면 보낸 세션은 비어
있고, 받는 쪽은 답장할 곳이 없다는 것을 머리글로 안다.

`VT_AUTHZ_ENFORCE=msg`(이면 보낸 쪽은 **인증된 호출자**다(unix socket 의 peer pid 체인 또는
`X-Fsh-*` 헤더 + 소켓 소유 프로세스 확인). 본문의 pane/tmux/cwd 는 무시하고, 확인되지 않으면
403 `identity_unverified`, 관계·승인이 없는 세션 앞으로는 받는 세션의 정책이 정한다 —
받기면 그대로, 확인 후 받기면 메시지를 맡기고 202 `state: held`, 거부면 403 `inbound_refused`
(`authz/inbound.py`·`authz/msg_svc.py` 머리말). 꺼짐이면 위의 옛 동작 그대로다.

보낸 쪽 확인 여부(`senderVerified`, 2026-12 단계 1): 켜짐이면 언제나 true. 꺼짐이면 보낸 세션은 그대로 본문 주장으로
정하되, 소켓 peer pid 나 `X-Fsh-*` 헤더로 서버가 같은 세션을 확인했을 때만 true — 확인 실패는 전송을 막지 않고 표시만 바꾼다.

`requestId`(선택): MCP 기한(20초) 뒤 같은 호출을 다시 해도 한 번만 보낸다. 같은 보낸 세션 + 같은 값이면 처음 응답을
`duplicate: true` 로 돌려주고, 처리 중이면 409 `request_in_progress`. 다른 맥으로 보내다 실패했으면 같은 msg_id 로 다시
보낸다(상대가 받았는데 응답만 잃었으면 상대의 중복 제거가 잡는다).
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Optional
from urllib.parse import unquote

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

import agent_msg
import host_store
from authz import hooks as authz_hooks
from authz import msg_svc
from authz import principals as P
import pane_resolve
import peer_client
import share_identity
from i18n import tr

logger = logging.getLogger(__name__)

router = APIRouter()


def _err(code: str, reason: str, status: int) -> JSONResponse:
    return JSONResponse({"error": code, "reason": reason}, status_code=status)


def _find_peer(host: str) -> dict | None:
    """id로, 없으면 별명(대소문자 무시)으로 — 에이전트는 목록에서 본 이름을 그대로 쓴다."""
    peer = host_store.find_peer(host)
    if peer:
        return peer
    low = host.lower()
    for p in host_store.list_peers():
        if (p.get("label") or "").lower() == low:
            return host_store.find_peer(p["id"])
    return None


async def _has_exact(name: str) -> bool:
    import tmux_runner

    rc, _, _ = await tmux_runner.run_async(["has-session", "-t", f"={name}"], timeout=1.0)
    return rc == 0


@dataclass
class _Sender:
    key: str
    name: str
    pane: str


class _Unverified(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _rows_by_key(rows) -> dict:
    out: dict = {}
    for r in rows or []:
        out.setdefault(f"{r.sid}:{r.created}", r)
    return out


def _verify_sender_sync(request: Request, rows) -> _Sender:
    """보낸 쪽을 **인증된 호출자**로 확정한다. 소켓이면 서버가 커널에서 읽은 peer pid 가 닿는 pane 의 세션,
    아니면 `X-Fsh-*` 헤더를 `share_identity.verify_caller` 로(소켓 소유 프로세스 확인). 본문의 pane/tmux/cwd 는 보지 않는다."""
    if request.scope.get("fsh_sock") is True:
        p = getattr(request.state, "fsh_principal", None)
        key = (p.attrs.get("key") if p is not None and p.kind == "agent" and not P.is_hook(p) else "") or ""
        if not key:
            raise _Unverified("소켓 호출 프로세스가 FarShell 의 tmux pane 안에 있지 않습니다")
        row = _rows_by_key(rows).get(key)
        if row is None:
            raise _Unverified("FarShell 의 tmux 에 그런 세션이 없습니다")
        return _Sender(key, row.name, row.pane_id)
    h = request.headers
    pane, tmux_env, pid = (unquote(h.get(k, "")) for k in ("x-fsh-pane", "x-fsh-tmux", "x-fsh-pid"))
    server = request.scope.get("server")
    try:
        c = share_identity.verify_caller(
            pane, tmux_env, pid, client=tuple(request.client) if request.client else None,
            headers={k.lower(): v for k, v in h.items()}, server_port=server[1] if server else None,
            rows=rows, peer_pid=((request.scope.get("fsh_peer") or {}).get("pid")))
    except share_identity.IdentityError as e:
        raise _Unverified(e.reason) from None
    return _Sender(c.key, c.name, c.pane_id)


def _claim_mismatch(body: dict, sender: _Sender) -> Optional[dict]:
    """본문이 주장한 pane 이 확인된 보낸 쪽과 다르면 그 사실(내용 없음). 같거나 주장이 없으면 None."""
    claimed = body.get("pane")
    if isinstance(claimed, str) and claimed and claimed != sender.pane:
        return {"claimed_pane": claimed[:16], "actual_pane": sender.pane}
    return None


def _held(req: dict, msg: dict) -> dict:
    """받는 쪽이 사람 확인 후 받는다 — 메시지는 이미 맡겨졌으니 다시 보내면 안 된다(HTTP 202)."""
    return {"ok": True, "state": "held", "status": agent_msg.STATUS_HELD, "id": msg["id"], "conv": msg["conv"],
            "hop": msg["hop"], "requestId": req["id"].removeprefix("ap-"), "kind": "msg",
            "reason": tr("받는 세션이 사람 확인 후 받습니다 — 메시지는 맡겨졌으니 다시 보내지 마세요. "
                         "결과는 read_messages 의 상태(held → queued·delivered 또는 dropped·expired)로 확인하세요")}


async def _announce_request(rec: dict, names: dict) -> None:
    view = msg_svc.request_view(rec, names)
    try:
        from routes import agent_share as share_routes
        await share_routes.announce_view(view, tr("에이전트 메시지 승인이 필요합니다"))
    except Exception as e:  # noqa: BLE001 — 알림 실패가 호출을 막으면 안 된다
        logger.debug(f"메시지 요청 알림 실패: {e}")


def _has_identity_hint(request: Request) -> bool:
    return request.scope.get("fsh_sock") is True or bool(request.headers.get("x-fsh-pane"))


async def _opportunistic_verify(request: Request, claimed_session: str) -> bool:
    """강제 꺼짐(기본)에서 보낸 세션이 **주장과 같다고** 서버가 확인되면 True. 무엇이든 실패하면 False(전송은 막지 않는다)."""
    if not claimed_session or not _has_identity_hint(request):
        return False
    try:
        rows = await asyncio.to_thread(share_identity.list_pane_rows)
        if not rows:
            return False
        s = await asyncio.to_thread(_verify_sender_sync, request, rows)
    except Exception as e:  # noqa: BLE001 — 표시용 판정이다. 실패는 「미검증」일 뿐
        logger.debug(f"메시지 보낸 쪽 확인 실패(미검증으로 표시): {type(e).__name__}")
        return False
    return s.name == claimed_session


def _request_in_progress() -> JSONResponse:
    return _err("request_in_progress", "같은 request_id 요청을 아직 처리 중입니다 — 잠시 뒤 같은 호출을 다시 하세요", 409)


@router.post("/api/agent/message")
async def send_message(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    try:
        host, to_session = agent_msg.parse_to(str(body.get("to") or ""))
        text = agent_msg.check_text(str(body.get("text") or ""))
    except agent_msg.MessageError as e:
        return _err(e.code, e.reason, e.status)
    reply_to = str(body.get("replyTo") or "") or None
    request_id = str(body.get("requestId") or "")
    if request_id and not agent_msg.REQUEST_ID_RE.match(request_id):
        return _err("bad_request_id", "request_id 는 영문·숫자·-_ 8~64자여야 합니다", 400)
    enforced = msg_svc.enforced()
    sender: Optional[_Sender] = None
    rows = None
    me = await asyncio.to_thread(host_store.get_self)
    is_local = host in ("local", me["id"]) or host.lower() == (me.get("label") or "").lower()
    peer = None
    if is_local:
        authz_hooks.agent_msg_local(request, to_session)   # shadow — 응답은 바꾸지 않는다(켜짐에서도 차이를 센다)
    if enforced:
        # 존재하지 않는 대상은 보낸 쪽을 따지기 전에 404 — 호출자 확인은 그다음이다.
        if is_local:
            if not await _has_exact(to_session):
                return _err("session_not_found", f"이 맥에 '{to_session}' 세션이 없습니다", 404)
        else:
            peer = await asyncio.to_thread(_find_peer, host)
            if peer is None:
                return _err("host_not_found", f"등록되지 않은 호스트입니다: {host}", 404)
        # 보낸 쪽은 인증된 호출자. 본문의 pane/tmux/cwd 는 보지 않는다. 확인 못 하면 403.
        rows = await asyncio.to_thread(share_identity.list_pane_rows)
        try:
            sender = await asyncio.to_thread(_verify_sender_sync, request, rows)
        except _Unverified as e:
            await asyncio.to_thread(msg_svc.audit_op, "send", "unverified", reason="identity_unverified",
                                    resource=f"msg:{host}/{to_session}", **msg_svc.text_meta(text))
            return _err("identity_unverified", e.reason, 403)
        from_session = sender.name
        mismatch = _claim_mismatch(body, sender)
        if mismatch:
            await asyncio.to_thread(
                msg_svc.audit_op, "claim", "ignored", principal=f"agent:local/{sender.key}", decision="deny",
                reason="claim_mismatch", resource=f"msg:{host}/{to_session}", detail=mismatch)
    else:
        from_session, _how = await asyncio.to_thread(
            pane_resolve.resolve, body.get("pane"), body.get("tmux"), body.get("cwd"))
        from_session = from_session or ""
    verified = True if enforced else await _opportunistic_verify(request, from_session)

    req_key = ""
    if request_id:
        req_key = agent_msg.request_key(sender.key if sender is not None else (from_session or "-"), request_id)
        prior = await asyncio.to_thread(agent_msg.seen_get, req_key)
        if prior and prior.get("state") == "done":
            return {**(prior.get("result") or {}), "duplicate": True}
        if prior and prior.get("state") == "pending":
            return _request_in_progress()

    if is_local:
        if not enforced:
            if not await _has_exact(to_session):
                return _err("session_not_found", f"이 맥에 '{to_session}' 세션이 없습니다", 404)
        if to_session == from_session or (sender is not None and _key_of(rows, to_session) == sender.key):
            return _err("self", "자기 자신에게는 보낼 수 없습니다", 400)
        ticket = None
        hold = None
        if enforced:
            denied = await _authorize_local(sender, to_session, rows, text)
            if isinstance(denied, JSONResponse):
                return denied
            if isinstance(denied, _Hold):
                hold = denied
            else:
                ticket = denied
        if req_key:
            prior = await asyncio.to_thread(agent_msg.seen_reserve, req_key, {"state": "pending"})
            if prior is not None:
                if prior.get("state") == "done":
                    return {**(prior.get("result") or {}), "duplicate": True}
                return _request_in_progress()
        if hold is not None:
            return await _send_held(hold, sender, me, from_session, to_session, text, reply_to, verified, rows, req_key)
        try:
            msg = await asyncio.to_thread(
                agent_msg.receive, from_host="local", from_label=me["label"],
                from_session=from_session, to_session=to_session, text=text,
                reply_to=reply_to, authz=ticket, sender_verified=verified)
        except agent_msg.MessageError as e:
            if req_key:
                await asyncio.to_thread(agent_msg.seen_drop, req_key)   # 들어가지 않았다 — 다시 부르면 다시 시도
            if enforced:
                await asyncio.to_thread(
                    msg_svc.audit_op, "send", "rate_limited" if e.code == "rate_limited" else "denied",
                    principal=f"agent:local/{sender.key}", resource=f"msg:local/{_key_of(rows, to_session)}",
                    reason=e.code, **msg_svc.text_meta(text))
            return _err(e.code, e.reason, e.status)
        if enforced:
            await asyncio.to_thread(
                msg_svc.audit_op, "send", "ok", principal=f"agent:local/{sender.key}",
                resource=f"msg:local/{_key_of(rows, to_session)}", reason=ticket.ctx.get("via"),
                detail={"id": msg["id"], "hop": msg["hop"]}, **msg_svc.text_meta(text))
        immediate = agent_msg.maybe_drain(to_session)
        resp = {"ok": True, "id": msg["id"], "conv": msg["conv"], "hop": msg["hop"],
                "to": f"local/{to_session}", "status": msg["status"], "immediate": immediate,
                "senderVerified": verified}
        if req_key:
            await asyncio.to_thread(agent_msg.seen_update, req_key, state="done", result=resp)
        return resp

    if peer is None:
        peer = await asyncio.to_thread(_find_peer, host)
    if peer is None:
        return _err("host_not_found", f"등록되지 않은 호스트입니다: {host}", 404)
    try:
        conv, hop = await asyncio.to_thread(agent_msg.resolve_conv, reply_to)
    except agent_msg.MessageError as e:
        return _err(e.code, e.reason, e.status)
    msg_id = uuid.uuid4().hex[:12]
    if req_key:
        prior = await asyncio.to_thread(agent_msg.seen_reserve, req_key, {"state": "pending", "msgId": msg_id})
        if prior is not None:
            if prior.get("state") == "done":
                return {**(prior.get("result") or {}), "duplicate": True}
            if prior.get("state") == "pending":
                return _request_in_progress()
            # 지난번 전송이 실패했다 — 같은 msg_id 로 다시 보낸다(상대가 받았다면 상대가 중복으로 잡는다).
            msg_id = str(prior.get("msgId") or msg_id)
            await asyncio.to_thread(agent_msg.seen_update, req_key, state="pending", msgId=msg_id)
    from session_alias import alias_of
    payload = {"id": msg_id, "conv": conv, "hop": hop, "from": from_session,
               # 받는 맥이 머리 줄에 보일 이 세션의 별칭(표시용). 답장 주소는 `from`(ID) 그대로다.
               "fromAlias": (await asyncio.to_thread(alias_of, from_session))[:64],
               "to": to_session, "text": text, "replyTo": reply_to,
               # 이 맥이 보낸 세션을 확인했는가 — 받는 맥이 머리글·기록에 「미검증」을 밝힌다(옛 맥은 무시).
               "senderVerified": verified}
    try:
        result = await asyncio.to_thread(
            peer_client.send_bytes_sync, peer, "/api/peer/agent/message",
            json.dumps(payload).encode("utf-8"), {}, 15.0)
    except peer_client.PeerError as e:
        await asyncio.to_thread(
            agent_msg.record_outgoing, to_host=peer["id"], to_label=peer["label"],
            to_session=to_session, from_session=from_session, text=text,
            reply_to=reply_to, hop=hop, conv=conv, msg_id=msg_id,
            status=agent_msg.STATUS_FAILED, reason=e.reason, sender_verified=verified)
        if req_key:
            await asyncio.to_thread(agent_msg.seen_update, req_key, state="failed")
        status = e.status if 400 <= e.status < 600 else 502
        if e.status == 404 and "세션" not in e.reason:
            return _err("peer_outdated",
                        f"{peer['label']}의 FarShell이 에이전트 메시지를 모릅니다 — 그 맥을 업데이트하세요", 501)
        return _err("peer_error", f"{peer['label']}: {e.reason}", status)
    await asyncio.to_thread(
        agent_msg.record_outgoing, to_host=peer["id"], to_label=peer["label"],
        to_session=to_session, from_session=from_session, text=text,
        reply_to=reply_to, hop=int(result.get("hop", hop)),
        conv=str(result.get("conv") or conv), msg_id=msg_id, sender_verified=verified)
    if enforced:
        # 보내는 호스트의 허용은 받는 호스트의 사람이 정한다 — 여기서는 나간 사실만 남긴다.
        await asyncio.to_thread(
            msg_svc.audit_op, "send", "forwarded", principal=f"agent:local/{sender.key}",
            resource=f"msg:{peer['id']}/{to_session}", decision="allow", **msg_svc.text_meta(text))
    resp = {"ok": True, "id": msg_id, "conv": result.get("conv") or conv or msg_id,
            "hop": result.get("hop", hop), "to": f"{peer['id']}/{to_session}",
            "status": result.get("status", agent_msg.STATUS_QUEUED),
            "immediate": bool(result.get("immediate")), "senderVerified": verified}
    if req_key:
        await asyncio.to_thread(agent_msg.seen_update, req_key, state="done", result=resp)
    return resp


def _key_of(rows, session_name: str) -> str:
    row = next((r for r in rows or [] if r.name == session_name), None)
    return f"{row.sid}:{row.created}" if row else ""


@dataclass
class _Hold:
    """받는 쪽 정책이 「확인 후 받기」로 정했다 — 메시지를 맡기고 사람의 결정을 기다린다."""
    recv_key: str
    alive: set
    names: dict


async def _send_held(hold: _Hold, sender: _Sender, me: dict, from_session: str, to_session: str, text: str,
                     reply_to, verified: bool, rows, req_key: str):
    """메시지를 `held` 로 기록하고 승인 요청(같은 보낸→받는 쌍이면 하나로)에 붙인다. 응답은 202 `state: held`."""
    from authz.errors import ShareError
    principal = f"agent:local/{sender.key}"
    resource = f"msg:local/{hold.recv_key}"
    meta = msg_svc.text_meta(text)
    mid = uuid.uuid4().hex[:12]

    async def undo(resp: JSONResponse) -> JSONResponse:
        if req_key:
            await asyncio.to_thread(agent_msg.seen_drop, req_key)
        return resp

    try:
        rec, created = await asyncio.to_thread(msg_svc.request_access, sender.key, sender.name, hold.recv_key,
                                               to_session, hold.alive, mid)
    except ShareError as e:
        await asyncio.to_thread(msg_svc.audit_op, "send", "denied", principal=principal, reason=e.code,
                                resource=resource, **meta)
        return await undo(JSONResponse(e.body(), status_code=e.status))
    try:
        msg = await asyncio.to_thread(
            agent_msg.receive, from_host="local", from_label=me["label"], from_session=from_session,
            to_session=to_session, text=text, reply_to=reply_to, msg_id=mid, sender_verified=verified,
            hold=True, from_key=sender.key, to_key=hold.recv_key)
    except agent_msg.MessageError as e:
        await asyncio.to_thread(msg_svc.audit_op, "send", "rate_limited" if e.code == "rate_limited" else "denied",
                                principal=principal, resource=resource, reason=e.code, **meta)
        return await undo(_err(e.code, e.reason, e.status))
    if rec.get("_dropped"):
        await asyncio.to_thread(agent_msg.drop_held, rec["_dropped"], agent_msg.STATUS_DROPPED,
                                tr("보류 상한을 넘어 오래된 것부터 버림"))
    await asyncio.to_thread(msg_svc.audit_op, "request", "pending" if created else "pending_dup", principal=principal,
                            resource=resource, decision="pending", approval_id=rec["id"], reason=msg_svc.INBOUND_HOLD,
                            detail={"held": msg["id"], "hop": msg["hop"]}, **meta)
    if created:
        await _announce_request(rec, hold.names)
    else:
        await _announce_update(rec, hold.names)
    resp = _held(rec, msg)
    if req_key:
        await asyncio.to_thread(agent_msg.seen_update, req_key, state="done", result=resp)
    return JSONResponse(resp, status_code=202)


async def _announce_update(rec: dict, names: dict) -> None:
    """이미 떠 있는 요청에 메시지가 더 맡겨졌다 — 승인함이 미리보기를 새로 읽게 한다(알림 소리는 다시 내지 않는다)."""
    try:
        from authz import events as authz_events
        await authz_events.emit(authz_events.request_event(msg_svc.request_view(rec, names)["id"], "msg"))
    except Exception as e:  # noqa: BLE001
        logger.debug(f"메시지 요청 갱신 알림 실패: {e}")


async def _authorize_local(sender: _Sender, to_session: str, rows, text: str):
    """엔진 판정. 허용이면 `Ticket`, 받는 쪽이 보류면 `_Hold`, 아니면 보낼 응답(403 / 503)."""
    recv_key = _key_of(rows, to_session)
    meta = msg_svc.text_meta(text)
    principal = f"agent:local/{sender.key}"
    if rows is None or not recv_key:
        await asyncio.to_thread(msg_svc.audit_op, "send", "denied", principal=principal, reason="receiver_unresolved",
                                resource=f"msg:local/{to_session}", **meta)
        return _err("session_not_found", f"이 맥에 '{to_session}' 세션이 없습니다", 404)
    alive = {f"{r.sid}:{r.created}" for r in rows}
    try:
        v = await asyncio.to_thread(msg_svc.authorize_local, sender.key, sender.name, recv_key, alive, to_session)
    except agent_msg.MessageError as e:
        await asyncio.to_thread(msg_svc.audit_op, "send", "denied", principal=principal, reason=e.code,
                                resource=f"msg:local/{recv_key}", **meta)
        return _err(e.code, e.reason, e.status)
    if v.allow:
        v.ticket.ctx["via"] = v.relation or "grant"
        return v.ticket
    resource = f"msg:local/{recv_key}"
    if v.reason == msg_svc.INBOUND_HOLD:
        return _Hold(recv_key, alive, {f"{r.sid}:{r.created}": r.name for r in rows})
    if v.reason == msg_svc.INBOUND_REFUSE:
        await asyncio.to_thread(msg_svc.audit_op, "send", "denied", principal=principal, reason=v.reason,
                                resource=resource, **meta)
        return _err("inbound_refused", tr("받는 세션이 다른 세션의 메시지를 받지 않도록 설정돼 있습니다 — 다시 보내지 마세요"), 403)
    await asyncio.to_thread(msg_svc.audit_op, "send", "denied", principal=principal, reason=v.reason,
                            resource=resource, **meta)
    return _err("forbidden", "메시지를 보낼 권한이 없습니다", 403)


@router.get("/api/agent/messages")
async def list_messages(conv: str = Query(""), limit: int = Query(50)):
    items = await asyncio.to_thread(agent_msg.list_messages, conv, limit)
    return {"messages": items}


@router.get("/api/agent/directory")
async def directory(fresh: bool = Query(False)):
    """보낼 수 있는 곳 — 이 맥과 페어링된 맥의 tmux 세션. `/api/hosts`와 같은 데이터에
    "무엇이 돌고 있나"(command)와 상태만 남긴다."""
    from routes.hosts import list_hosts

    data = await list_hosts(fresh=fresh)
    out = []
    for h in data.get("hosts", []):
        out.append({
            "host": h["id"], "label": h.get("label") or h["id"], "online": h.get("online", False),
            "reason": h.get("reason"),
            "sessions": [{"name": s.get("name"), "alias": s.get("alias"), "command": s.get("command") or "",
                          "status": s.get("status") or "idle"} for s in h.get("sessions") or []],
        })
    return {"hosts": out}
