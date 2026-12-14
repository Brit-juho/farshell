"""Direct-host human archive surface. Never reachable through the broad relay."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, FileResponse, Response
from starlette.background import BackgroundTask

import auth
import fsguard
import mcp_plans
from session_catalog import db, inventory, lifecycle, identity, projects_view
from session_history import archive, query, restore, replication, backup

router = APIRouter(dependencies=[Depends(auth.require_human_session)])
elevated_router = APIRouter(dependencies=[Depends(auth.require_human_session), Depends(auth.require_elevated)])
peer_router = APIRouter()


def _actor(request):
    return hashlib.sha256(request.cookies.get('vt_session', '').encode()).hexdigest()


async def _body(request, allowed):
    data = bytearray()
    async for part in request.stream():
        data.extend(part)
        if len(data) > 32768:
            raise db.Refused('request_too_large', 413)
    try:
        value = json.loads(data)
    except (ValueError, UnicodeError, RecursionError):
        raise db.Refused('invalid_request', 400) from None
    if not isinstance(value, dict) or set(value) - set(allowed):
        raise db.Refused('invalid_request', 400)
    return value


def _etag(body: bytes) -> str:
    """응답 내용의 해시 — 내용이 같으면 같고 다르면 다르다(약한 ETag: 압축 여부와 무관하게 같은 내용)."""
    return 'W/"' + hashlib.sha256(body).hexdigest()[:20] + '"'


def _etag_matches(header: str | None, etag: str) -> bool:
    """`If-None-Match` 값(쉼표 목록·`W/` 접두·`*`)이 이 ETag와 같은가 — 약한 비교."""
    if not header:
        return False
    want = etag.removeprefix('W/')
    for part in header.split(','):
        part = part.strip()
        if part == '*' or part.removeprefix('W/') == want:
            return True
    return False


async def _call(fn, *args, _request=None, **kwargs):
    """`_request`를 주면 GET 응답에 내용 해시 ETag를 달고, 상대가 이미 같은 내용을 갖고 있으면(`If-None-Match`) 본문 없는
    304로 답한다. 5초마다 같은 목록 48KB를 다시 보내던 것을 바뀐 때만 보내려는 것이다. `Cache-Control: no-store`는 그대로다 —
    브라우저가 이 사람 전용 기록을 디스크에 두지 못하게, 상대(화면)가 마지막 응답을 메모리에 들고 직접 `If-None-Match`를 보낸다."""
    try:
        result = await asyncio.to_thread(fn, *args, **kwargs)
        response = JSONResponse(result, headers={'Cache-Control': 'no-store'})
        if _request is not None and _request.method == 'GET':
            etag = _etag(response.body)
            if _etag_matches(_request.headers.get('if-none-match'), etag):
                return Response(status_code=304, headers={'ETag': etag, 'Cache-Control': 'no-store'})
            response.headers['ETag'] = etag
        return response
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    except (OSError, fsguard.FsDenied):
        return JSONResponse({'error': 'history_access_denied'}, status_code=403)


@router.get('/api/session-catalog')
async def catalog(request: Request, limit: int = 50, after: str | None = None, archived: bool = False, order: str = 'id',
                  cursor: str | None = None, q: str | None = None, project: str | None = None, meta: bool = True):
    # 이 라우터는 이 맥의 사람 세션 전용이고 중계되지 않는다 — 마지막 지시(이 맥 전용)를 싣는다.
    return await _call(db.snapshot, limit=limit, after=after, archived=archived, order=order, cursor=cursor,
                       q=q, project=project, meta=meta, local=True, _request=request)


@router.get('/api/session-history')
async def history(search: str = '', provider: str = '', limit: int = 50, after: str | None = None, archived: bool = False, mode: str = 'phrase'):
    return await _call(query.listing, search=search, provider=provider, limit=limit, after=after, archived=archived, mode=mode)


@router.get('/api/session-history/status')
async def history_status():
    return await _call(query.status)


@router.get('/api/session-catalog/sessions/{session_id}')
async def session_detail(session_id: str):
    return await _call(db.session_detail, session_id)


# 저장소 = CLI를 켠 곳(session_catalog/projects_view.py). 목록의 저장소, 「종료 N」·보관함의 대화, 숨김·제거.
@router.get('/api/session-catalog/projects')
async def projects(request: Request, include_hidden: bool = False):
    return await _call(projects_view.project_list, include_hidden, _request=request)


@router.get('/api/session-catalog/conversations')
async def conversations(project: str | None = None, archived: bool = False, q: str | None = None,
                        cursor: str | None = None, limit: int = 20):
    return await _call(projects_view.conversation_list, project=project, archived=archived, q=q, cursor=cursor, limit=limit)


@router.post('/api/session-catalog/projects/{project_id}')
async def update_project(project_id: str, request: Request):
    try:
        value = await _body(request, ('hidden', 'removed'))
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    return await _call(projects_view.update_project, project_id, value)


@router.post('/api/session-catalog/conversations/archive-ended')
async def archive_ended(request: Request):
    """「종료 N」 정리 — {project?: 저장소 id(없으면 전부), older_than_days?: N(없거나 0이면 전부)}."""
    try:
        value = await _body(request, ('project', 'older_than_days'))
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    return await _call(projects_view.archive_ended, value.get('project'), value.get('older_than_days'))


@router.post('/api/session-catalog/conversations/unarchive')
async def unarchive_conversations(request: Request):
    """정리 되돌리기 — {ids: [대화 id…]}."""
    try:
        value = await _body(request, ('ids',))
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    return await _call(projects_view.unarchive_many, value.get('ids'))


@router.get('/api/session-history/conversations/{conversation_id}/resume-preview')
async def conversation_resume_preview(conversation_id: str):
    return await _call(projects_view.conversation_resume_preview, conversation_id)


@router.get('/api/session-catalog/sessions/{session_id}/resume-preview')
async def resume_preview(session_id: str):
    return await _call(lifecycle.resume_preview, session_id)


@router.get('/api/session-history/replicas/{origin}/{conversation_id}')
async def replica_detail(origin: str, conversation_id: str, after: int = 0, limit: int = 100):
    return await _call(query.replica_detail, origin, conversation_id, after=after, limit=limit)


@router.get('/api/session-history/conversations/{conversation_id}')
async def conversation(conversation_id: str, after: int = 0, limit: int = 100):
    return await _call(query.detail, conversation_id, after=after, limit=limit)


@router.post('/api/session-catalog/sessions/{session_id}')
async def edit_session(session_id: str, request: Request):
    try:
        body = await _body(request, {'revision', 'title', 'archived', 'auto_name'})
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    return await _call(db.edit_session, session_id, body.get('revision'), title=body.get('title'), archived=body.get('archived'),
                       auto_name=body.get('auto_name'))


@router.post('/api/session-catalog/sessions/{session_id}/dismiss')
async def dismiss_runtime(session_id: str, request: Request):
    try:
        body = await _body(request, {'revision'})
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    return await _call(db.dismiss_runtime, session_id, body.get('revision'))


@router.delete('/api/session-catalog/sessions/{session_id}')
async def delete_session(session_id: str, request: Request):
    try:
        body = await _body(request, {'revision'})
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    return await _call(db.delete_session, session_id, body.get('revision'))


@elevated_router.post('/api/session-catalog/settings')
async def catalog_settings(request: Request):
    try:
        body = await _body(request, {'auto_archive_days', 'ended_cleanup_days', 'auto_name', 'resume_ends_session'})
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    return await _call(db.configure, body)


@router.post('/api/session-catalog/sessions/{session_id}/stop')
async def stop_session(session_id: str, request: Request):
    try:
        body = await _body(request, {'operation_id', 'force'})
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    return await _call(lifecycle.stop, session_id, body.get('operation_id'), force=body.get('force'))


@router.post('/api/session-catalog/reconcile')
async def reconcile_catalog():
    """Re-observe tmux now instead of waiting for the background worker (used by "다시 확인")."""
    return await _call(lambda: {'complete': bool(inventory.reconcile()['complete'])})


@router.post('/api/session-catalog/sessions/{session_id}/resume')
async def resume_session(session_id: str, request: Request):
    try:
        body = await _body(request, {'operation_id', 'profile', 'bypass'})
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    if body.get('profile') is not None or body.get('bypass') is not None:
        auth.require_human_session(request)
    return await _call(lifecycle.resume_session, session_id, body.get('operation_id'),
                       profile=body.get('profile'), bypass=body.get('bypass') or False)


@router.post('/api/session-history/conversations/{conversation_id}')
async def edit_conversation(conversation_id: str, request: Request):
    try:
        body = await _body(request, {'archived', 'deleted','delete_scope'})
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    return await _call(query.mutate, conversation_id, archived=body.get('archived'), deleted=body.get('deleted', False),delete_scope=body.get('delete_scope','local'))


@router.post('/api/session-history/conversations/{conversation_id}/resume')
async def resume_conversation(conversation_id: str, request: Request):
    try:
        body = await _body(request, {'operation_id', 'session_id', 'profile', 'bypass'})
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    if body.get('profile') is not None or body.get('bypass') is not None:
        # 계정 고르기·권한 확인 건너뛰기는 사람이 로그인한 화면만 — 기계 토큰·peer·에이전트는 거절한다.
        auth.require_human_session(request)
    return await _call(lifecycle.resume, conversation_id, body.get('operation_id'), sid=body.get('session_id'),
                       profile=body.get('profile'), bypass=body.get('bypass') or False)


@elevated_router.post('/api/session-history/preview/{action}')
async def preview(action: str, request: Request):
    try:
        body = await _body(request, {'provider', 'root', 'manifest_id'})
        if action == 'source':
            value = await asyncio.to_thread(archive.preview_source, body.get('provider'), body.get('root'))
        elif action == 'identity':
            value = await asyncio.to_thread(identity.preview)
        elif action == 'restore':
            value = await asyncio.to_thread(restore.plan, body.get('manifest_id'))
        else:
            raise db.Refused('unsupported_action', 400)
        token = mcp_plans.issue('history-' + action, {'actor': _actor(request), 'value': value})
        return {'preview': value, **token}
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    except (OSError, fsguard.FsDenied):
        return JSONResponse({'error': 'history_access_denied'}, status_code=403)


def _apply(action, token, actor, selected=None):
    if not isinstance(token, str) or len(token) > 128:
        raise db.Refused('invalid_plan', 400)
    plan = mcp_plans.take(token, 'history-' + action)
    if not plan or plan.get('actor') != actor:
        raise db.Refused('plan_expired')
    if action == 'source':
        value = plan['value']
        current = archive.preview_source(value['provider'], value['root'])
        if current['root_identity'] != value['root_identity']:
            raise db.Refused('source_changed')
        return archive.register_source(value['provider'], value['root'])
    if action == 'identity':
        return identity.apply(plan['value'],selected)
    if action == 'restore':
        return restore.apply(plan['value'])
    raise db.Refused('unsupported_action', 400)


@elevated_router.post('/api/session-history/apply/{action}')
async def apply(action: str, request: Request):
    try:
        body = await _body(request, {'token','selected'})
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    return await _call(_apply, action, body.get('token'), _actor(request),body.get('selected'))


@elevated_router.post('/api/session-history/settings')
async def configure(request: Request):
    try:
        body = await _body(request, {'quota_bytes','replica_quota_bytes', 'source_id', 'enabled', 'revision'})
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    return await _call(query.configure, body)


def _export(mid, origin=None):
    manifest = query.manifest(mid, origin)
    path = db.private_dir(db.directory() / 'exports') / db.uid()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            archive.restore_stream(manifest, stream)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


@elevated_router.post('/api/session-history/manifests/{manifest_id}/export')
async def export_raw(manifest_id: str):
    try:
        path = await asyncio.to_thread(_export, manifest_id)
        return FileResponse(path, filename='conversation-' + manifest_id + '.bin', media_type='application/octet-stream',
                            headers={'Cache-Control': 'no-store'}, background=BackgroundTask(path.unlink, missing_ok=True))
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)


@elevated_router.post('/api/session-history/download')
async def prepare_download(request: Request):
    try:
        body = await _body(request, {'manifest_id', 'origin', 'backup'})
        if body.get('backup') is True:
            if body.get('manifest_id') or body.get('origin'):
                raise db.Refused('invalid_request',400)
            filename = 'conversation-backup.tar'
        else:
            await asyncio.to_thread(query.manifest, body.get('manifest_id'), body.get('origin'))
            filename = 'conversation-' + body['manifest_id'] + '.bin'
        plan = mcp_plans.issue('history-download', {'actor':_actor(request), 'body':body})
        return {'url':'/api/session-history/download/' + plan['token'], 'filename':filename, 'expires_at':plan['expires_at']}
    except db.Refused as error:
        return JSONResponse({'error':error.code},status_code=error.status)


@elevated_router.get('/api/session-history/download/{ticket}')
async def download(ticket: str, request: Request):
    try:
        if len(ticket) > 64:
            raise db.Refused('invalid_plan',400)
        plan = mcp_plans.take(ticket,'history-download')
        if not plan or plan['actor'] != _actor(request):
            raise db.Refused('plan_expired')
        body = plan['body']
        if body.get('backup') is True:
            path = await asyncio.to_thread(backup.export_package)
            filename = 'conversation-backup.tar'
        else:
            path = await asyncio.to_thread(_export,body['manifest_id'],body.get('origin'))
            filename = 'conversation-' + body['manifest_id'] + '.bin'
        return FileResponse(path,filename=filename,media_type='application/octet-stream',headers={'Cache-Control':'no-store'},
                            background=BackgroundTask(path.unlink,missing_ok=True))
    except db.Refused as error:
        return JSONResponse({'error':error.code},status_code=error.status)


@elevated_router.post('/api/session-history/replication/identity')
async def replication_identity():
    return await _call(replication.public_identity)


@elevated_router.post('/api/session-history/replication/settings')
async def replication_settings(request: Request):
    try:
        body = await _body(request, {'peer', 'direction', 'origin', 'public_key', 'enabled', 'revision','sources','rotate_key'})
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    if set(body)=={'rotate_key'} and body['rotate_key'] is True:
        return await _call(replication.rotate_key)
    return await _call(replication.configure, body)


@elevated_router.post('/api/session-history/backup')
async def export_backup():
    try:
        path = await asyncio.to_thread(backup.export_package)
        return FileResponse(path, filename='conversation-backup.tar', media_type='application/x-tar',
                            headers={'Cache-Control': 'no-store'}, background=BackgroundTask(path.unlink, missing_ok=True))
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)


@peer_router.post('/api/peer/session-history/receive')
async def history_receive(request: Request):
    from routes.peer_protocol import _guarded, PeerDenied
    import host_store
    try:
        raw = bytearray()
        async for part in request.stream():
            raw.extend(part)
            if len(raw) > replication.MAX_WIRE:
                raise db.Refused('request_too_large', 413)
        if not request.headers.get('x-peer-body') or request.headers.get('x-peer-obo'):
            raise db.Refused('history_peer_only', 403)
        grant = _guarded(request, request.method, request.url.path, request.headers, hashlib.sha256(raw).hexdigest())
        payload = json.loads(raw)
        result = await asyncio.to_thread(replication.receive, grant['id'], payload)
        host_store.audit(grant['id'], 'history.replicate', True, 'committed')
        return result
    except PeerDenied as error:
        return JSONResponse({'error': 'peer_denied'}, status_code=error.status)
    except db.Refused as error:
        return JSONResponse({'error': error.code}, status_code=error.status)
    except (ValueError, UnicodeError, RecursionError):
        return JSONResponse({'error': 'invalid_request'}, status_code=400)
