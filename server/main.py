"""FastAPI 서버 진입점.

미들웨어 + 라우터 등록 + 정적 파일 + lifecycle.
비즈니스 로직은 routes/ 하위 모듈에 위치.
"""

import asyncio
import hmac
import logging
import os
import re
import shutil
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi import Request
from starlette.exceptions import HTTPException as StarletteHTTPException

# ⚠ **순서가 계약이다.** auth를 비롯한 몇몇 모듈은 import 시점에 VT_* 를 읽는다.
# 그래서 "설정 파일이 환경변수를 이기는" 경계값 정규화는 그 import들보다 **먼저**
# 일어나야 한다. 아래 두 줄을 내리면, 낡은 셸 export를 든 채 기동한 서버가
# 예전 경계(예: 홈 전체 열람)를 그대로 쓰게 된다 — 2026-09-17에 실제로 겪었다.
import vt_env as _vt_env

_VT_BOUNDARY_APPLIED = _vt_env.apply_boundary_overrides()

import auth
from authz import hooks as authz_hooks
from authz import legacy_gate as authz_legacy_gate
from authz import legacy_use as authz_legacy_use
from authz import preauth as authz_preauth
from authz import sock as authz_sock
import file_store
import i18n
import network_access
import port_proxy
import tunnel
import vt_paths
from host_guard import HostGuardMiddleware
import security_headers
from compress import CompressMiddleware
from security_headers import SecurityHeadersMiddleware
from deps import pty_mgr, output_watcher
from routes.pty import router as pty_router, on_task_complete
from routes.tmux import router as tmux_router
from routes.voice import router as voice_router
from routes.agents import router as agents_router, human_router as agents_human_router
from routes.system import router as system_router
from routes.clipboard import router as clipboard_router
from routes.files import router as files_router
from routes.fs_write import elevated_router as fs_write_elevated_router
from routes.git import router as git_router
from routes.checkpoints import router as checkpoints_router
from routes.client_log import router as client_log_router
from routes.ports import router as ports_router
from routes.ports import elevated_router as ports_elevated_router
from routes.push import router as push_router
from routes.queue import router as queue_router
from routes.snippets import router as snippets_router
from routes.search import router as search_router
from routes.mcp import router as mcp_router, elevated_router as mcp_elevated_router
from routes.agent_config import router as agent_config_router, elevated_router as agent_config_elevated_router, peer_router as agent_config_peer_router
from routes.agent_profiles import router as agent_profiles_router, elevated_router as agent_profiles_elevated_router
from routes.git_accounts import router as git_accounts_router, elevated_router as git_accounts_elevated_router
from routes.worktree import router as worktree_router
from routes.repos import router as repos_router
from routes.security import router as security_router
from routes.share import elevated_router as share_elevated_router, public_router as share_public_router
from routes.peer import router as peer_router
from routes.peer_v2 import router as peer_v2_router
from routes.hosts import router as hosts_router
from routes.peer_proxy import router as peer_proxy_router
from routes.peer_relay import router as peer_relay_router
from routes.host_relay import router as host_relay_router
from routes.agent_msg import router as agent_msg_router
from routes.agent_share import router as agent_share_router, human_router as agent_share_human_router
from routes.authz import human_router as authz_human_router, read_router as authz_read_router, router as authz_router
from routes.delegation import router as delegation_router, human_router as delegation_human_router
from routes.leases import router as leases_router
from routes.pairs import router as pairs_router
from routes.browser import router as browser_router
from routes.health import router as health_router
from routes.update import router as update_router, elevated_router as update_elevated_router
from resilience import pools as _res_pools, watch as _res_watch

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent.parent
FRONTEND_DIR = str(BASE_DIR / "frontend")


# ---------------------------------------------------------------------------
# 로그 마스킹
# ---------------------------------------------------------------------------

_SECRET_QS_RE = re.compile(r"((?:token|ticket|otp)=)[^&\s\"']+", re.IGNORECASE)
# `legacy` 강제 시: 이름에 token 이 들어간 모든 쿼리(access_token= …)와 secret/password/key 류도 가린다.
_SECRET_QS_WIDE_RE = re.compile(
    r"((?<=[?&])[\w.-]*(?:token|ticket|otp|secret|passw(?:or)?d|apikey|api_key|auth)[\w.-]*=)[^&\s\"']+", re.IGNORECASE)


class _RedactSecretsFilter(logging.Filter):
    """access log의 쿼리스트링에서 자격증명을 지운다.

    uvicorn access log는 요청 라인을 그대로 남기므로 `?token=...`이 평문으로 디스크에
    박힌다(로그 파일은 세션보다 오래 살아남고, 백업·공유 경로로도 퍼진다).
    포맷 인자 단위로 치환해 두면 서버를 어떻게 기동하든 항상 적용된다.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        wide = authz_legacy_gate.active()
        if isinstance(record.args, tuple):
            record.args = tuple(
                _redact(a, wide) if isinstance(a, str) else a
                for a in record.args
            )
        if isinstance(record.msg, str):
            record.msg = _redact(record.msg, wide)
        return True


def _redact(text: str, wide: bool) -> str:
    text = _SECRET_QS_RE.sub(r"\1***", text)
    return _SECRET_QS_WIDE_RE.sub(r"\1***", text) if wide else text


for _name in ("uvicorn.access", "uvicorn.error"):
    logging.getLogger(_name).addFilter(_RedactSecretsFilter())


# ---------------------------------------------------------------------------
# 미들웨어
# ---------------------------------------------------------------------------

# 토큰 인증(층 3)을 건너뛰는 경로 — 이 목록이 문서의 「Exceptions」 표와 `authz/route_table.py` 의 `public`/`peer` 분류의 근거다.
AUTH_EXEMPT_PATHS = (
    "/", "/sw.js", "/manifest.json", "/favicon.ico",
    "/api/auth", "/api/auth/status", "/api/auth/logout",
    "/api/tmux/kick", "/p/authorize",
    "/api/health/live",
)
AUTH_EXEMPT_PREFIXES = ("/static", "/s/", "/api/peer/")


def auth_exempt(path: str) -> bool:
    return path in AUTH_EXEMPT_PATHS or path.startswith(AUTH_EXEMPT_PREFIXES)


class TokenAuthMiddleware:
    """인증: 서명 세션 쿠키(사람) 또는 기계 토큰(데몬/QR)을 받는다.

    - 사람: `/api/auth`에 비밀번호 제출 → 검증 성공 시 만료 서명 세션 쿠키 발급.
      이후 요청은 `vt_session` 쿠키로 통과(원문 비밀번호 아님).
    - 기계: clipboard_daemon·tui·hook은 Bearer/query로 VT_TOKEN 직접 전달.
    자세한 판정 로직은 auth 모듈(비밀번호 해시 + HMAC 서명) 참조.

    S3: BaseHTTPMiddleware 대신 순수 ASGI로 작성 — call_next()가 매 요청마다
    응답을 별도 태스크로 스트리밍 재포장하는 오버헤드(Starlette 자체 이슈로
    잘 알려진 지연·취소 전파 문제의 근원)가 없다. WS는 원래도 BaseHTTPMiddleware의
    dispatch()를 안 타고 그냥 통과했다(스코프 타입이 http가 아니면 dispatch 자체를
    건너뜀) — 그 동작을 scope["type"] 분기로 그대로 유지한다.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        # HTTP만 본다(P2-5 표 #3) — WS는 라우트가 핸드셰이크에서 직접 검사한다
        # (#3′, docs/ref/auth.md). 전송 범위를 바꾸면 그 표도 고칠 것.
        if scope["type"] != "http" or not auth.is_protected():
            return await self.app(scope, receive, send)
        # unix socket 서버(authz/sock.py Gate)가 peer uid/pid 로 호출자를 확인하고 허용표를 통과시킨 요청.
        # `fsh_sock` 키는 그 게이트만 세운다 — TCP 쪽 uvicorn 이 만드는 scope 에는 이 키가 없고 클라이언트가
        # 넣을 방법도 없다. 토큰이 없는 요청이므로 `request_kind` 는 none 이다(사람 전용 라우트는 그대로 거부).
        if scope.get("fsh_sock") is True:
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if auth_exempt(path):
            # 이 예외들이 각각 어느 층을 끄고 무엇이 그 자리를 대신하는지는
            # docs/ref/auth.md 「Authorization order」 §Exceptions 표. 여기 목록을
            # 고치면 그 표도 고친다(scripts/check_docs.py는 층 순서만 검사하고
            # 이 표는 검사하지 않는다 — 사람이 맞춰야 한다).
            return await self.app(scope, receive, send)
        request = Request(scope, receive)
        legacy_on = authz_legacy_gate.active()      # VT_AUTHZ_ENFORCE=legacy — 꺼짐이면 아래 분기는 전부 건너뛴다
        if legacy_on:
            rejected = self._legacy_transport_reject(request)
            if rejected is not None:
                await rejected(scope, receive, send)
                return
        cookie_token = request.cookies.get("vt_session", "")
        token = cookie_token or request.query_params.get("token", "")
        from_cookie = bool(cookie_token)
        if not token:
            authz = request.headers.get("authorization", "")
            if authz.startswith("Bearer "):
                token = authz[7:]
        authenticated = auth.check_request(token)
        authz_hooks.middleware(request, authenticated)   # shadow — 응답 불변
        if not authenticated:
            # 제시했는데 틀린 자격만 센다(자격 없음·서명은 맞는데 만료된 쿠키는 추측이 아니다).
            # 같은 틀린 값은 60초 안에 한 번만 센다 — 다른 포트 FarShell 이 준 쿠키로 페이지를 열면 API 가 수십 번 나간다.
            unsigned = bool(token) and not auth.session_signed(token)
            if unsigned:
                authz_preauth.fail_once(authz_preauth.source_of(request), "credential", token)
            response = JSONResponse({"error": "unauthorized"}, status_code=401)
            if unsigned and from_cookie:
                # 서명이 안 맞는 vt_session 은 이 서버가 준 적 없는 값이라 지운다(로그아웃과 같은 속성). 만료된 서명 쿠키는 그대로.
                response.delete_cookie("vt_session", path="/")
            await response(scope, receive, send)
            return
        # 호출자 종류를 라우트가 볼 수 있게 남긴다(`request.state.auth_kind`). 사람 전용 라우트는
        # 이 값을 믿지 않고 auth.require_human_session 이 다시 판정한다 — 이 값은 로깅·진단용.
        kind = auth.request_kind(request)
        scope.setdefault("state", {})["auth_kind"] = kind
        if kind == auth.AUTH_MACHINE:       # 기계 토큰 사용 기록(경로·UA·횟수만)
            if legacy_on and not authz_legacy_gate.scope_allowed(scope.get("method", "GET"), path):
                # H1 — 기계 토큰은 소켓 허용표의 (메서드, 경로)만. 거절도 세어 어느 외부 스크립트를 옮길지 보이게 한다.
                authz_legacy_use.record(path, request.headers.get("user-agent", ""), denied=True)
                response = JSONResponse(authz_legacy_gate.scope_denied_body(), status_code=403)
                await response(scope, receive, send)
                return
            authz_legacy_use.record(path, request.headers.get("user-agent", ""))
        await self.app(scope, receive, send)

    @staticmethod
    def _legacy_transport_reject(request: Request):
        """H4 — `legacy` 가 켜지면 `?token=` 과 「쿠키 값 = 기계 토큰」은 받지 않는다(유효 여부와 무관하게 같은 답)."""
        if request.query_params.get("token", ""):
            return JSONResponse(authz_legacy_gate.token_url_body(), status_code=400)
        cookie = request.cookies.get("vt_session", "")
        if cookie and auth.VT_AUTH_TOKEN and hmac.compare_digest(cookie, auth.VT_AUTH_TOKEN):
            return JSONResponse(authz_legacy_gate.token_cookie_body(), status_code=401)
        return None


class PreauthMiddleware:
    """사전 인증 실패 한도 — 출처가 잠겼거나 자격 교환 엔드포인트가 전역 상한을 넘었으면 429 + Retry-After.

    HTTP 만 본다. unix socket 요청(`fsh_sock`)은 지나지 않는다 — 커널이 확인한 peer 라 추측할 자격이 없고, 소켓은 잠기지 않는다.
    실패를 세는 곳은 각 인증 지점이다(TokenAuth·로그인·peer 서명·페어링). 규칙과 근거는 `authz/preauth.py`."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("fsh_sock") is True:
            return await self.app(scope, receive, send)
        headers = _scope_headers(scope)
        client = scope.get("client")
        source = authz_preauth.source_key(client[0] if client else None, headers)
        hit = authz_preauth.blocked(source, scope.get("path", ""))
        if hit is not None:
            retry, why = hit
            response = JSONResponse({"error": "rate_limited", "reason": why, "retry_after": retry},
                                    status_code=429, headers={"Retry-After": str(retry)})
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _allowed_origins() -> set:
    """추가로 허용할 출처 — 기본은 비어 있음(동일 출처만)."""
    raw = os.environ.get("VT_ALLOWED_ORIGINS", "")
    return {o.strip().rstrip("/").lower() for o in raw.split(",") if o.strip()}


def _origin_ok(origin: "str | None", host_header: str) -> bool:
    """요청 Origin이 이 서버 자신인지 판정.

    origin이 None(헤더 자체가 없음)인 경우만 비브라우저 클라이언트로 간주해 통과시킨다.
    문자열 "null"은 브라우저가 sandboxed iframe·data: URL 등 opaque origin에서
    실제로 보내는 값이라 별개다 — 이를 "헤더 없음"과 같이 취급하면 우회로가 열린다.
    """
    if origin is None:
        return True  # curl/데몬/네이티브 앱 — Origin 헤더 자체가 없음(브라우저 아님)
    if not origin or origin == "null":
        return False  # 빈 문자열/명시적 "null" — 브라우저의 opaque origin, 거부
    origin = origin.rstrip("/").lower()
    if origin in _allowed_origins():
        return True
    try:
        origin_host = urlsplit(origin).netloc
    except ValueError:
        return False
    return bool(origin_host) and origin_host.lower() == (host_header or "").lower()


class OriginGuardMiddleware:
    """크로스 사이트 접근 차단 (HTTP + WebSocket).

    OTP·비밀번호로는 막을 수 없는 유일한 경로다. 사용자가 아무 웹사이트나 방문하면
    그 페이지의 JS가 localhost:7777(주소가 뻔하다)로 붙어 명령을 실행할 수 있고,
    브라우저에 이미 세션 쿠키가 있으면 인증은 그대로 통과한다.
    - HTTP: Origin 헤더가 자기 자신이 아니면 403.
    - WebSocket: CORS가 적용되지 않는 경로라 여기서 직접 막아야 한다.
      브라우저는 WS 핸드셰이크에 Origin을 항상 붙이므로 판정이 가능하다.
    비브라우저 클라이언트(curl·clipboard_daemon·훅)는 Origin이 없어 그대로 통과한다.

    S3: 순수 ASGI로 작성 — HTTP/WS 둘 다 같은 판정 로직(`_origin_ok`)을 한
    분기 안에서 쓴다. 예전엔 BaseHTTPMiddleware를 상속해 HTTP는 dispatch(),
    WS는 __call__ 오버라이드로 경로가 둘로 갈라져 있었다.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        # HTTP + WS 둘 다(P2-5 표 #1). 전송 범위를 바꾸면 docs/ref/auth.md도 고칠 것.
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = _scope_headers(scope)
        if not _origin_ok(headers.get("origin"), headers.get("host", "")):
            response = JSONResponse(
                {"error": "forbidden", "reason": "cross_origin"}, status_code=403
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _effective_client_ip(raw_host, headers) -> "str | None":
    """VT_TRUST_PROXY=1일 때만 프록시 헤더로 실 클라이언트 IP를 도출.

    A3: 예전엔 X-Forwarded-For 최좌측 값을 신뢰했는데, 그건 클라이언트가 임의로
    넣는 값이라 `X-Forwarded-For: 127.0.0.1` 한 줄로 IP 화이트리스트를 우회했다.
    - 신뢰 프록시가 붙인 값만 믿는다: Cloudflare는 `CF-Connecting-IP`가 신뢰 가능.
    - 일반 프록시는 XFF의 **최우측**(우리 바로 앞 신뢰 홉이 추가한 값)을 쓴다.
    `headers`는 dict-like(get 지원) — Request.headers / WebSocket scope headers 모두 수용.
    """
    if os.environ.get("VT_TRUST_PROXY", "").strip() != "1":
        return raw_host
    cf = (headers.get("cf-connecting-ip") or "").strip()
    if cf:
        return cf
    xff = (headers.get("x-forwarded-for") or "").strip()
    if xff:
        return xff.split(",")[-1].strip()
    return raw_host


def _scope_headers(scope) -> dict:
    """ASGI scope headers(list[tuple[bytes,bytes]])를 소문자 dict로."""
    out = {}
    for k, v in scope.get("headers", []):
        try:
            out[k.decode("latin-1").lower()] = v.decode("latin-1")
        except Exception:
            continue
    return out


class NetworkAccessMiddleware:
    """Phase 8 G1 + Codex: CIDR 기반 IP 화이트리스트 (HTTP + WebSocket).

    S3: 순수 ASGI로 작성 — HTTP/WS 둘 다 같은 분기 안에서 처리한다(예전엔
    BaseHTTPMiddleware dispatch()/__call__ 오버라이드로 갈라져 있었음).
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        # HTTP + WS 둘 다(P2-5 표 #4). 전송 범위를 바꾸면 docs/ref/auth.md도 고칠 것.
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        if scope.get("fsh_sock") is True:    # 소켓 요청은 IP 가 없다 — 파일 권한 0600 + peer uid 가 접근 제어
            return await self.app(scope, receive, send)
        spec = network_access.get_current_spec()
        if spec.allow_all:
            return await self.app(scope, receive, send)
        headers = _scope_headers(scope)
        if scope["type"] == "http":
            path = scope.get("path", "")
            if path in ("/", "/sw.js", "/manifest.json", "/favicon.ico") or path.startswith("/static"):
                return await self.app(scope, receive, send)
        client = scope.get("client")
        raw = client[0] if client else None
        client_host = _effective_client_ip(raw, headers)
        if not spec.is_allowed(client_host):
            response = JSONResponse(
                {"error": "forbidden", "reason": "ip_not_allowed", "ip": client_host},
                status_code=403,
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


# ---------------------------------------------------------------------------
# 앱 lifecycle
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(_app: FastAPI):
    """서버 전역 리소스를 한 곳에서 시작·정리한다.

    FastAPI의 ``on_event`` API는 deprecated 상태다. lifespan으로 옮기면 startup과
    shutdown의 짝이 같은 스코프에 놓여, 백그라운드 task를 확실히 취소할 수 있다.
    """
    # 런타임 폴더(pid·터널 로그·레지스트리)가 남의 것이면 기동하지 않는다 — 터널 주소와 노출 포트 티켓의
    # 목적지를 그 파일에서 읽기 때문이다(vt_paths.check_private_dir). bin/fsh 도 같은 검사를 먼저 한다.
    vt_paths.check_private_dir(vt_paths.run_dir())
    # 멈춤 내성(resilience/) — 기본 실행기를 계측판으로 바꾸고(이름 없는 to_thread 도 장부에 남는다),
    # 감시 스레드와 SIGUSR1 스택 덤프를 켠다. 무엇보다 먼저 해야 이후 기동 작업도 장부에 잡힌다.
    _loop = asyncio.get_running_loop()
    _res_pools.install_default_executor(_loop)
    _res_watch.start(_loop)
    # A5: 기본 자세가 open이면(인증 없음 + IP 필터 없음) 명시적으로 경고. LAN 노출 시
    # 인증 없는 터미널 = 원격 코드 실행이므로 사용자가 인지하도록 한다.
    spec = network_access.get_current_spec()
    if spec.allow_all and not auth.is_protected():
        logger.warning(
            "[보안] 인증(비밀번호/VT_AUTH_TOKEN) 없음 + IP 필터 없음(VT_NETWORK_MODE=all). "
            "이 서버에 도달할 수 있는 누구나 터미널을 실행할 수 있습니다. "
            "원격 노출 시 'vt password' 또는 VT_AUTH_TOKEN 설정, VT_NETWORK_MODE=localhost/lan/tailscale 권장."
        )
    # A4: cloudflare 터널 뒤에서는 cloudflared가 localhost에서 접속하므로 client IP가
    # 항상 127.0.0.1 → IP 화이트리스트가 원격 요청을 걸러내지 못한다. 실질 방어는 VT_TOKEN.
    # 기동 중이라 아직 아무것도 서빙하지 않지만, 가드 테스트가 요구하는 규칙을
    # 예외 없이 지킨다 — "여긴 괜찮다"는 판단이 하나 생기면 다음 사람이 따라 한다.
    if not spec.allow_all and await asyncio.to_thread(tunnel.find_active_pids):
        logger.warning(
            "[보안] cloudflare 터널 활성 + IP 필터 모드. 터널 경유 요청은 모두 127.0.0.1로 "
            "보여 IP 필터가 무력화됩니다. 원격 인증은 'vt password'/VT_AUTH_TOKEN으로 하세요 "
            "(VT_TRUST_PROXY=1 + CF-Connecting-IP 신뢰 시에만 IP 필터가 의미 있음)."
        )
    notice = authz_legacy_gate.notice_for_start()
    if notice:
        logger.warning(notice)
    if auth.is_protected():
        n_dev = sum(1 for d in auth.list_devices() if not d.get("expired"))
        if auth.totp_enabled():
            logger.info(f"[보안] OTP 활성 — 새 기기 등록 시 6자리 요구. 등록 기기 {n_dev}개")
        else:
            logger.info(
                f"[보안] OTP 미연동 — 비밀번호만으로 동작(기존과 동일). 등록 기기 {n_dev}개. "
                "'fsh otp setup'으로 연동하면 그 시점부터 '새' 기기에만 OTP를 요구합니다."
            )

    output_watcher.on_notify(on_task_complete)
    output_watcher.start()
    import voice_handler
    stt_idle_task = asyncio.create_task(voice_handler.stt_idle_monitor())
    import voice_chunks
    voice_chunks_task = asyncio.create_task(voice_chunks.sweep_loop())   # 30초 무응답 청크 녹음 정리

    # N19 — 레거시 업로드(/tmp/vt-uploads)를 ~/.vt/files/로 편입 + 고아 정리 +
    # TTL/용량 정리를 기동 시 1회, 그 뒤 6시간마다 반복. 블로킹 I/O라 to_thread.
    #
    # P2-4(ADR-41) §2.4 — 격리를 선언한 프로세스(VT_STATE_DIR·VT_RUN_DIR 중
    # 하나라도 명시)는 레거시 편입을 건너뛴다. `LEGACY_UPLOAD_DIR`이 이미
    # `VT_RUN_DIR`을 따라가므로 지금 당장 사고가 나는 건 아니지만, 그건 우연이지 규칙이 아니었다 —
    # 다음에 레거시 마이그레이션이 하나 더 생기면 같은 판단을 처음부터 다시
    # 해야 한다. 여기서 명문화한다.
    if vt_paths.is_isolated():
        logger.info("[vt_paths] 격리된 프로세스 — 레거시 업로드 편입을 건너뛴다")
    else:
        await asyncio.to_thread(file_store.migrate_legacy)
    await asyncio.to_thread(file_store.reconcile_orphans)
    await asyncio.to_thread(file_store.cleanup)
    files_cleanup_task = asyncio.create_task(_file_store_cleanup_loop())
    # ADR-43(2.3.0) — 스크롤백 영속화 기능 자체를 없앴다(옵트인 토글이 한
    # 번도 켜진 적이 없어 위험만 있고 값어치는 없었다). 기능과 함께 7일 보관
    # 정리 루프도 사라지므로, 남은 로그를 여기서 1회 청소하지 않으면
    # **영원히 남는다** — 비밀값 노출을 줄이려다 오히려 회수 불가로 만드는
    # 셈이다.
    await asyncio.to_thread(_purge_legacy_scrollback)

    # 2.2 — 노출 포트 프록시 리스너 복구(ADR-31). `fsh stop --keep-tunnel`은 추가
    # 포트 터널을 일부러 살려두므로, 재기동한 우리가 **같은 proxyPort**에 다시
    # 붙어야 살아남은 cloudflared가 길을 찾는다. 실패해도 서버 기동 자체는
    # 막지 않는다 — 터미널이 안 뜨는 것이 공유가 안 되는 것보다 훨씬 나쁘다.
    try:
        restored = await port_proxy.sync()
        if restored["active"]:
            logger.info(f"[port-proxy] 노출 포트 리스너 복구: {restored['active']}")
        if restored["failed"]:
            logger.warning(
                f"[port-proxy] 리스너 복구 실패: {restored['failed']} — "
                "해당 포트 공유는 동작하지 않습니다(포트 대시보드에 표시됨)."
            )
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[port-proxy] 리스너 복구 중 오류: {e}")
    # 만료된 노출은 터널까지 내린다(routes/ports.py). 기동 직후 한 번 돌고 이후 1분마다.
    import routes.ports as _ports_routes
    port_expiry_task = asyncio.create_task(_ports_routes.expiry_sweep_loop())
    # 큐 재시도·멈춤 점검. 기동 시 지난 프로세스가 남긴 sending 항목부터 정리한다.
    import queue_runner
    queue_sweep_task = asyncio.create_task(queue_runner.sweep_loop())
    # 소유자 셸에서 띄운 프로필 세션의 SessionStart 확인은 이 프로세스의 메모리에서만 가능하다.
    import agent_profile_runtime
    profile_session_task = asyncio.create_task(agent_profile_runtime.reconcile_loop())
    # 위임 점검 — 세션이 사라진 위임 정리, 재시작 전에 못 보낸 결과 재전송.
    import delegation
    delegation_sweep_task = asyncio.create_task(delegation.sweep_loop())
    # 에이전트 훅 건강 점검(읽기 전용) — 기동 시 1회 + 10분 + 설정 파일 변화 시. 서버는 설정 파일을 쓰지 않는다.
    import hook_health
    hook_health_task = asyncio.create_task(hook_health.run_loop())
    # 체크포인트 ref 기한 정리 — 캡처가 더는 안 오는 곳(끈 저장소·지운 worktree·끝난 세션)용. 기동 5분 뒤, 이후 6시간마다.
    import checkpoint_jobs as _ckpt_jobs
    ckpt_sweep_task = asyncio.create_task(_ckpt_jobs.sweep_loop())
    # 폴더 lease 정리(수명이 끝난 것)와, 서버가 도중에 죽어 멈춘 회수 saga 이어하기.
    from authz import leases as authz_leases, saga as authz_saga
    lease_sweep_task = asyncio.create_task(authz_leases.sweep_loop())
    # pair 점검(제안 만료·유휴·구성원 세션 소멸·최대 수명). 마스터 스위치가 꺼져 있으면 매 주기 아무것도 하지 않는다.
    from authz import pairs as authz_pairs
    pair_sweep_task = asyncio.create_task(authz_pairs.sweep_loop())
    saga_sweep_task = asyncio.create_task(authz_saga.sweep_loop())
    # 다른 Mac 에 못 보낸 회수 알림 재시도(`VT_AUTHZ_ENFORCE=peer` 일 때만 일한다).
    from authz import remote as authz_remote
    remote_outbox_task = asyncio.create_task(authz_remote.outbox_loop())
    # 업데이트 확인(읽기 전용, 24시간마다)과 자동 적용(기본 꺼짐) — update_check.py. 점검은 `net` 풀·기한 안에서만 돈다.
    # 시험은 conftest 가 VT_UPDATE_CHECK=0 으로 고정한다(실제 원격에 fetch 하면 안 된다).
    from routes import update as _update_routes
    import update_check
    update_task = asyncio.create_task(update_check.run_loop(_update_routes.root(), _update_routes.notify))
    # 브라우저 broker(`VT_AUTHZ_ENFORCE` 의 `browser`) — 호스트 임대·세대를 잡고(옛 탭은 orphaned) 회수 saga 에 탭 단계를 끼운다. 꺼져 있으면 아무것도 하지 않는다.
    from browser import broker as browser_broker
    if browser_broker.enabled():
        await asyncio.to_thread(browser_broker.startup)

    # tmux 훅(tmux_hooks.py) — 이 프로세스의 비밀값으로 우리 칸을 덮어쓴다. tmux
    # 서버가 아직 없으면 실패하고, 첫 화면이 붙을 때 routes/system.py가 다시 건다.
    import tmux_hooks
    import routes.system as _system_routes
    try:
        _system_routes._hooks_installed = await asyncio.to_thread(tmux_hooks.install)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"tmux 훅 설치 실패: {e}")

    from session_history import worker as history_worker
    await history_worker.initialize()

    # unix socket 두 번째 서버. 실패해도(건너뜀·자가 시험 실패) 서버 기동은 막지 않는다:
    # 소켓이 없으면 클라이언트는 토큰으로 내려간다.
    sock_service = authz_sock.SockService(_app)
    try:
        await sock_service.start()
    except Exception as e:  # noqa: BLE001
        logger.error(f"[authz-sock] 시작 실패: {e}")

    history_task = asyncio.create_task(history_worker.run())
    history_replica_task = asyncio.create_task(history_worker.replicate())
    history_discovery_task = asyncio.create_task(history_worker.discover())
    history_index_task = asyncio.create_task(history_worker.index_history())
    history_place_task = asyncio.create_task(history_worker.place_projects())
    history_titles_task = asyncio.create_task(history_worker.backfill_titles())
    try:
        yield
    finally:
        history_task.cancel()
        history_replica_task.cancel()
        history_index_task.cancel()
        with suppress(asyncio.CancelledError):
            await history_index_task
        history_discovery_task.cancel()
        with suppress(asyncio.CancelledError):
            await history_discovery_task
        history_place_task.cancel()
        with suppress(asyncio.CancelledError):
            await history_place_task
        history_titles_task.cancel()
        with suppress(asyncio.CancelledError):
            await history_titles_task
        with suppress(asyncio.CancelledError):
            await history_task
        with suppress(asyncio.CancelledError):
            await history_replica_task
        with suppress(Exception):
            history_worker.shutdown()
        with suppress(Exception):
            await sock_service.stop()
        authz_legacy_use.flush()
        if browser_broker.enabled():
            with suppress(Exception):
                await asyncio.to_thread(browser_broker.shutdown)
        with suppress(Exception):
            await asyncio.to_thread(tmux_hooks.uninstall)
        port_expiry_task.cancel()
        with suppress(asyncio.CancelledError):
            await port_expiry_task
        queue_sweep_task.cancel()
        with suppress(asyncio.CancelledError):
            await queue_sweep_task
        profile_session_task.cancel()
        with suppress(asyncio.CancelledError):
            await profile_session_task
        delegation_sweep_task.cancel()
        with suppress(asyncio.CancelledError):
            await delegation_sweep_task
        hook_health_task.cancel()
        with suppress(asyncio.CancelledError):
            await hook_health_task
        for _t in (lease_sweep_task, saga_sweep_task, pair_sweep_task, remote_outbox_task, update_task, ckpt_sweep_task):
            _t.cancel()
            with suppress(asyncio.CancelledError):
                await _t
        await port_proxy.shutdown_all()
        from voice_sessions import coordinator
        await coordinator.close()
        stt_idle_task.cancel()
        voice_chunks_task.cancel()
        voice_chunks.reset()            # 녹음 중 부분 인식 작업까지 취소한다
        files_cleanup_task.cancel()
        with suppress(asyncio.CancelledError):
            await stt_idle_task
        with suppress(asyncio.CancelledError):
            await voice_chunks_task
        with suppress(asyncio.CancelledError):
            await files_cleanup_task
        output_watcher.stop()
        pty_mgr.destroy_all()
        _res_watch.stop()


async def _file_store_cleanup_loop() -> None:
    while True:
        await asyncio.sleep(file_store.CLEANUP_INTERVAL_SECONDS)
        try:
            await asyncio.to_thread(file_store.cleanup)
        except Exception as e:
            logger.warning(f"file_store 주기 정리 실패: {e}")


def _purge_legacy_scrollback() -> None:
    """2.3.0 — 스크롤백 영속화 제거(ADR-43)에 따른 잔여 로그 1회성 정리.

    기능과 함께 7일 정리 태스크도 사라지므로, 남은 파일을 여기서 치우지
    않으면 영원히 남는다. `scrollback` **하위 디렉터리만** 지운다 —
    상태 디렉터리 자체(`vt_paths.state_dir()`)는 절대 안 건드린다.

    실패를 조용히 삼키지 않는다 — 정리가 안 됐으면 경로를 로그에 남겨
    사용자가 직접 지울 수 있게 한다(서버 기동 자체는 막지 않는다).
    """
    d = vt_paths.state_dir() / "scrollback"
    if not d.is_dir():
        return
    try:
        n = sum(1 for _ in d.glob("*.log*"))
        shutil.rmtree(d)
        logger.info(f"[migrate] 스크롤백 영속 로그 {n}개 제거 (기능 폐지, ADR-43)")
    except OSError as e:
        logger.warning(f"[migrate] 스크롤백 로그 정리 실패 — 수동 삭제 필요: {d} ({e})")


# ---------------------------------------------------------------------------
# 앱 구성
# ---------------------------------------------------------------------------

# P2-3(ADR-38) — Swagger UI(/docs)·ReDoc(/redoc)·원문 스펙(/openapi.json)을
# 끈다. FarShell은 공개 터널 뒤에 있고, 전체 API 표면을 그려주는 것은
# 접근 제어 사상(ADR-30~32 계열)과 어긋난다. `TokenAuthMiddleware` 예외
# 목록에 이 경로들이 없어 인증이 켜진 배포에서는 로그인 뒤였지만(단독
# 취약점은 아니었다), 인증을 끈 구성에서는 그대로 열려 있었다. 스펙 자체는
# `app.openapi()`를 프로세스 안에서 호출해 CI에서만 꺼낸다 — 엔드포인트가
# 필요 없다.
app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(NetworkAccessMiddleware)
app.add_middleware(TokenAuthMiddleware)
app.add_middleware(PreauthMiddleware)       # TokenAuth 바깥 — 잠긴 출처는 인증 판정 전에 429
# 프론트엔드는 이 서버가 직접 서빙하므로(동일 출처) CORS가 필요 없다. 예전엔 `*`로
# 열려 있어서 임의의 웹사이트가 응답 본문까지 읽을 수 있었다 — 인증이 꺼진 기본
# 구성에서는 그대로 원격 코드 실행이었다. 외부 클라이언트가 필요한 경우에만 옵트인.
_cors = _allowed_origins()
if _cors:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(_cors),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
# Origin 검사 — 인증 여부와 무관하게 크로스 사이트 접근을 먼저 끊는다.
app.add_middleware(OriginGuardMiddleware)
# Host 허용 목록이 가장 바깥 — DNS rebinding이면 Origin과 Host가 둘 다 공격자 이름이라 Origin 검사가
# 통과시킨다. 그 이름 자체를 받지 않는다(host_guard.py).
app.add_middleware(HostGuardMiddleware)
# 보안 헤더는 그보다도 바깥 — Host/Origin/인증이 403·401 로 끊은 응답에도 붙는다(security_headers.py).
app.add_middleware(SecurityHeadersMiddleware)
# 응답 압축은 맨 바깥 — 안쪽이 만든 응답(보안 헤더가 붙은 것 포함)을 마지막에 줄인다(compress.py).
app.add_middleware(CompressMiddleware)

# 정적 파일
#
# 우리 앱 코드(js/css)에는 Cache-Control: no-cache 를 명시한다.
# 예전엔 ETag/Last-Modified 만 보냈는데, Cache-Control 이 없으면 브라우저가
# **휴리스틱 캐싱**(Last-Modified 경과 시간의 10%)으로 마음대로 캐시한다.
# 그 결과 코드를 고치고 새로고침해도 옛 js 가 계속 돌았다(실제로 물렸다:
# terminal.js 를 고쳤는데 브라우저는 51KB 짜리 구버전을 들고 있었다).
# sw.js 의 network-first 가 평소엔 가려주지만, SW 가 아직 활성화되기 전이나
# SW 가 없는 상황(http 접속 등)에서는 그대로 노출된다.
# no-cache 는 "캐시하되 매번 재검증" — ETag 가 같으면 304 라 비용은 거의 없다.
# vendor/* 는 immutable 이므로 손대지 않는다(SWR 캐시 이득 유지).
class _AppCodeStatic(StaticFiles):
    async def get_response(self, path: str, scope):
        resp = await super().get_response(path, scope)
        # F1: frontend/dist/ (Vite 산출물)도 같은 이유로 no-cache가 필요하다 —
        # 그대로 두면 옛 terminal.js가 51KB로 물렸던 사고가 app.js/app.css에서도 재현된다.
        # F4: voice.js(최상위 파일)는 js/voice/ 아래 ES 모듈로 옮겨가 js/ 규칙에
        # 자동으로 포함된다 — 최상위 특례(`path == "voice.js"`)는 삭제.
        if path.startswith(("js/", "css/", "dist/")):
            resp.headers["Cache-Control"] = "no-cache"
        return resp


app.mount("/static", _AppCodeStatic(directory=FRONTEND_DIR), name="static")

# 라우터 등록
app.include_router(pty_router)
app.include_router(tmux_router)
app.include_router(voice_router)
app.include_router(agents_router)
app.include_router(agents_human_router)
app.include_router(system_router)
app.include_router(clipboard_router)
app.include_router(files_router)
app.include_router(fs_write_elevated_router)
app.include_router(git_router)
app.include_router(checkpoints_router)
app.include_router(client_log_router)
app.include_router(ports_router)
app.include_router(ports_elevated_router)
app.include_router(queue_router)
app.include_router(snippets_router)
app.include_router(push_router)
app.include_router(search_router)
app.include_router(git_accounts_router)
app.include_router(git_accounts_elevated_router)
app.include_router(worktree_router)
app.include_router(repos_router)
app.include_router(security_router)
app.include_router(authz_human_router)
app.include_router(authz_read_router)
app.include_router(authz_router)
app.include_router(leases_router)
app.include_router(pairs_router)
app.include_router(browser_router)
app.include_router(health_router)
app.include_router(update_router)
app.include_router(update_elevated_router)
app.include_router(share_elevated_router)
app.include_router(share_public_router)
app.include_router(peer_router)
app.include_router(peer_v2_router)
app.include_router(hosts_router)
app.include_router(peer_proxy_router)
app.include_router(peer_relay_router)
app.include_router(host_relay_router)
app.include_router(agent_msg_router)
app.include_router(agent_share_router)
app.include_router(agent_share_human_router)
app.include_router(delegation_router)
app.include_router(delegation_human_router)
app.include_router(mcp_router)
app.include_router(mcp_elevated_router)
app.include_router(agent_config_router)
app.include_router(agent_config_elevated_router)
app.include_router(agent_config_peer_router)
app.include_router(agent_profiles_router)
app.include_router(agent_profiles_elevated_router)

from routes.session_catalog import router as session_catalog_router, elevated_router as session_history_elevated_router, peer_router as session_history_peer_router
app.include_router(session_catalog_router)
app.include_router(session_history_elevated_router)
app.include_router(session_history_peer_router)


@app.exception_handler(StarletteHTTPException)
async def _http_exception_handler(request: Request, exc: StarletteHTTPException):
    """`auth.require_elevated`가 던지는 `HTTPException(detail={"error": ...})`을
    FastAPI 기본값(`{"detail": {...}}`)이 아니라 dict를 그대로 펼친 응답으로 낸다.
    이 저장소의 다른 곳은 전부 라우트 핸들러가 직접 JSONResponse를 반환하므로
    (main.py 상단 참고), 이 핸들러가 걸리는 건 사실상 require_elevated 계열뿐이다.
    detail이 dict가 아니면(향후 다른 HTTPException 사용처가 생기면) 원래 동작을 보존한다.
    """
    if isinstance(exc.detail, dict):
        return JSONResponse(exc.detail, status_code=exc.status_code)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


# ---------------------------------------------------------------------------
# 정적 파일 직접 서빙 (SW, manifest는 루트 경로 필요)
# ---------------------------------------------------------------------------

@app.get("/")
async def index():
    # 언어는 서버가 정해 HTML에 박는다(server/i18n.py) — 그래서 FileResponse가 아니다.
    p = Path(FRONTEND_DIR) / "index.html"
    lang = i18n.current()
    dict_file = Path(FRONTEND_DIR) / "js" / "locales" / f"{lang}.js"
    version, dictionary = "", None
    if lang != "ko" and dict_file.exists():
        version = str(int(dict_file.stat().st_mtime))
        dictionary = i18n.load_dict(dict_file)
    # 앱 문서만 전체 CSP(script-src 'self')를 받는다 — 정책 문자열은 security_headers.APP_CSP 한 곳.
    return HTMLResponse(
        i18n.render_index(p.read_text(encoding="utf-8"), lang, version, dictionary),
        headers={"Content-Security-Policy": security_headers.APP_CSP},
    )


@app.get("/sw.js")
async def service_worker():
    return FileResponse(
        str(Path(FRONTEND_DIR) / "sw.js"),
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )


@app.get("/manifest.json")
async def manifest():
    return FileResponse(str(Path(FRONTEND_DIR) / "manifest.json"))


def _device_label(request: Request) -> str:
    """UA에서 사람이 알아볼 만한 짧은 라벨만 뽑는다 (vt device list 표시용)."""
    ua = request.headers.get("user-agent", "")
    for needle, label in (
        ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
        ("Macintosh", "Mac"), ("Windows", "Windows"), ("Linux", "Linux"),
    ):
        if needle in ua:
            return label
    return "기기"


@app.post("/api/auth")
async def auth_login(request: Request):
    """로그인 — 비밀번호(항상) + 처음 보는 기기면 OTP(연동된 경우에만).

    흐름:
      1. 1회용 등록 티켓(QR)이면 → 그것만으로 기기 등록 (맥 물리 접근이 이미 증명됨)
      2. 비밀번호/기계 토큰 검증
      3. vt_device 쿠키가 등록된 기기면 → 바로 세션 발급
      4. 처음 보는 기기면 → OTP 연동 시에만 6자리 요구, 통과하면 기기 등록

    OTP 미연동(`vt otp setup` 전) 상태에서는 3~4가 조용히 기기 등록만 하고 넘어가므로
    동작이 기존과 완전히 같다. 그래서 나중에 OTP를 켜도 쓰던 기기는 잠기지 않는다.
    쿠키에는 비밀번호 원문이 아니라 HMAC 서명된 세션표가 실린다(auth.make_session).

    기기 수명(2026-10): 4번에서만 `remember`(auth.REMEMBER_TTLS의 키)를 본다. 이미
    등록된 기기(3번)는 그 값을 **무시**한다 — 등록된 기기의 수명을 로그인으로 바꾸는
    경로를 두지 않는다. 티켓(1번)은 티켓에 묶인 `device_ttl`만 따른다. 세션은 기기보다
    오래 살지 못하게 `min(SESSION_TTL, 기기 남은 수명)`으로 발급한다.
    """
    if not auth.is_protected():
        return JSONResponse({"ok": True, "no_token": True})
    body = {}
    try:
        body = await request.json()
    except Exception:
        pass
    if not isinstance(body, dict):
        body = {}
    qp = request.query_params
    cred = body.get("token", "") or qp.get("token", "")
    ticket = body.get("ticket", "") or qp.get("ticket", "")
    otp = str(body.get("otp", "") or "")
    remember = body.get("remember")
    if remember in (None, ""):
        remember = auth.REMEMBER_DEFAULT
    if not isinstance(remember, str) or remember not in auth.REMEMBER_TTLS:
        return JSONResponse({"error": "invalid_remember"}, status_code=400)
    meta = auth.request_meta(request)

    device_secret = ""
    device_id = ""
    device_life = 0  # 이 응답 시점의 기기 남은 수명(초) — 세션·쿠키 수명 상한
    # D14/D15: 잠금은 출처 단위로 건다 — 한 클라이언트의 실패가 다른 클라이언트의 로그인·기기 등록까지 막지
    # 않도록. 출처 키는 preauth와 같다(`authz_preauth.source_of`): 터널로 들어온 요청은 전부 loopback이라
    # 예전처럼 접속 IP를 키로 쓰면 인터넷의 모든 방문자가 `127.0.0.1` 키 하나를 나눠 써서, URL을 아는 누구나
    # 10분마다 5번 틀려 주인을 계속 잠갔다. 그 대신 출처를 바꿔 가며 때리는 것은 등록되지 않은 기기 전체
    # 상한(`auth.new_device_lock_remaining`)이 막는다. 헤더를 위조하는 로컬 프로세스는 잠금 키만 바꿀 뿐이다.
    client_key = authz_preauth.source_of(request)

    if ticket:
        hit = auth.consume_ticket(ticket, auth.PURPOSE_DEVICE)
        if not hit:
            authz_preauth.fail(authz_preauth.source_of(request), "ticket")
            return JSONResponse({"error": "ticket_invalid"}, status_code=401)
        device_life = _ticket_device_ttl(hit)
        device_secret, device_id = auth.register_device(
            _device_label(request), ttl=device_life, method="ticket", meta=meta,
        )
        logger.info(
            f"[auth] 티켓으로 기기 등록: {device_id} ({_device_label(request)}, "
            f"{meta.get('via') or '?'} {meta.get('ip') or '?'}, {device_life}s)"
        )
    else:
        locked = auth.password_lock_remaining(client_key)
        if locked:
            return JSONResponse(
                {"error": "password_locked", "retry_after": locked}, status_code=429
            )
        # 등록된 기기는 전체 상한에서 빠진다 — 낯선 출처들이 실패를 채워도 주인의 폰은 로그인된다.
        registered = auth.verify_device(request.cookies.get("vt_device", "")) is not None
        if not registered:
            locked = auth.new_device_lock_remaining()
            if locked:
                return JSONResponse(
                    {"error": "password_locked", "retry_after": locked, "scope": "new_device"},
                    status_code=429,
                )

        kind = auth.credential_kind(cred)
        if kind is None:
            auth.password_note_failure(client_key)
            if not registered:
                auth.new_device_note_failure()
            authz_preauth.fail(authz_preauth.source_of(request), "login")
            return JSONResponse({"error": "invalid"}, status_code=401)
        auth.password_reset_failures(client_key)

        if kind == "password":
            known = auth.verify_device(request.cookies.get("vt_device", ""), meta=meta)
            if known:
                device_id = known["id"]
                device_life = auth.device_remaining(known)
            else:
                if auth.totp_enabled():
                    otp_locked = auth.otp_lock_remaining(client_key)
                    if otp_locked:
                        return JSONResponse(
                            {"error": "otp_locked", "retry_after": otp_locked}, status_code=429
                        )
                    if not otp:
                        return JSONResponse({"error": "otp_required"}, status_code=401)
                    if not auth.verify_totp(otp):
                        auth.otp_note_failure(client_key)
                        auth.new_device_note_failure()  # 이 분기는 등록되지 않은 기기뿐이다
                        authz_preauth.fail(authz_preauth.source_of(request), "otp")
                        return JSONResponse(
                            {"error": "otp_invalid",
                             "remaining": max(0, auth.OTP_MAX_FAILS - auth.otp_failure_count(client_key))},
                            status_code=401,
                        )
                    auth.otp_reset_failures(client_key)
                device_life = auth.REMEMBER_TTLS[remember]
                device_secret, device_id = auth.register_device(
                    _device_label(request),
                    ttl=device_life,
                    method="password+otp" if auth.totp_enabled() else "password",
                    meta=meta,
                )
                logger.info(
                    f"[auth] 새 기기 등록: {device_id} ({_device_label(request)}, "
                    f"{meta.get('via') or '?'} {meta.get('ip') or '?'}, {remember})"
                )
        # kind는 이제 "password"만 가능하다 — 기계 토큰은 로그인 폼에서 받지 않는다
        # (credential_kind 주석 참조). 데몬은 Bearer/?token= 로 각 API를 직접 부른다.

    secure = auth.is_https(request)
    session_ttl = auth.SESSION_TTL
    if device_id and device_life > 0:
        session_ttl = min(session_ttl, device_life)
    resp = JSONResponse({"ok": True, "device_id": device_id or None})
    resp.set_cookie(
        "vt_session",
        auth.make_session(device_id, ttl=session_ttl),
        httponly=True,
        samesite="strict",
        secure=secure,
        max_age=session_ttl,
        path="/",
    )
    if device_secret:
        resp.set_cookie(
            "vt_device",
            device_secret,
            httponly=True,
            samesite="strict",
            secure=secure,
            max_age=device_life or auth.DEVICE_TTL,
            path="/",
        )
    return resp


def _ticket_device_ttl(ticket_rec: dict) -> int:
    """티켓에 묶인 기기 수명. 없거나 이상한 값이면 기본 수명(DEVICE_TTL).

    티켓은 `python -m auth ticket-new`(맥 로컬)만 만들지만, 파일에서 읽는 값이라
    형식과 범위를 다시 본다 — DEVICE_TTL보다 긴 값은 register_device도 자른다.
    """
    raw = ticket_rec.get("device_ttl") if isinstance(ticket_rec, dict) else None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        return auth.DEVICE_TTL
    return min(raw, auth.DEVICE_TTL)


@app.get("/api/auth/status")
async def auth_status(request: Request):
    """로그인 화면이 OTP 단계를 미리 준비할 수 있도록 하는 최소 정보.

    미인증 상태에서도 접근 가능해야 하므로 비밀 정보는 담지 않는다.
    """
    return {
        "lang": i18n.current(),
        "protected": auth.is_protected(),
        # 비밀번호와 기계 토큰은 별개다 — 토큰만 설정된 환경은 protected=True인데도
        # 사람이 쓸 비밀번호는 없다. 설정 「보안」 탭이 그 둘을 구분해 보여준다.
        "password_set": bool(auth.VT_AUTH_PASSWORD_HASH),
        "otp_enabled": auth.totp_enabled(),
        # 로그인 화면은 이 값이 false일 때만 "기기 기억" 선택을 보여 준다(등록된 기기는
        # 수명을 바꾸지 않는다 — auth_login 참조). 마지막 접속 IP도 여기서 하루 단위로 갱신된다.
        "device_known": bool(auth.verify_device(
            request.cookies.get("vt_device", ""), meta=auth.request_meta(request)
        )),
    }


@app.post("/api/auth/elevate")
async def auth_elevate(request: Request):
    """승격 세션 발급(N31, 40-dock-git.md §2) — git 계정 등록/삭제·바인딩 변경 등
    위험한 조작 직전에 비밀번호(+OTP 연동 시 OTP)를 다시 확인하고, 세션 쿠키에
    15분짜리 elev 클레임을 추가해 재발급한다.

    이미 로그인된 세션이 전제다 — 이 경로는 AuthMiddleware의 인증 예외 목록에
    없으므로, 여기 도달했다는 것 자체가 유효한 vt_session/토큰이 있다는 뜻이다.
    기존 세션의 device 귀속과 만료(exp)는 그대로 유지한 채 elev만 얹는다.

    비밀번호 자체가 설정 안 된 로컬 전용 환경에서는 승격 개념이 없어 그냥 통과시킨다
    (require_elevated가 같은 조건에서 어차피 통과시키므로 대칭을 맞춘다).
    """
    if not auth.VT_AUTH_PASSWORD_HASH:
        return {"ok": True, "elevated": True, "no_password": True}

    body = {}
    try:
        body = await request.json()
    except Exception:
        pass
    password = str(body.get("password", "") or "")
    otp = str(body.get("otp", "") or "")

    client_key = authz_preauth.source_of(request)  # 로그인과 같은 출처 키(auth_login 주석)

    locked = auth.password_lock_remaining(client_key)
    if locked:
        return JSONResponse({"error": "password_locked", "retry_after": locked}, status_code=429)

    if not auth.verify_password(password, auth.VT_AUTH_PASSWORD_HASH):
        auth.password_note_failure(client_key)
        return JSONResponse({"error": "invalid"}, status_code=401)
    auth.password_reset_failures(client_key)

    if auth.totp_enabled():
        otp_locked = auth.otp_lock_remaining(client_key)
        if otp_locked:
            return JSONResponse({"error": "otp_locked", "retry_after": otp_locked}, status_code=429)
        if not otp:
            return JSONResponse({"error": "otp_required"}, status_code=401)
        if not auth.verify_totp(otp):
            auth.otp_note_failure(client_key)
            return JSONResponse(
                {"error": "otp_invalid",
                 "remaining": max(0, auth.OTP_MAX_FAILS - auth.otp_failure_count(client_key))},
                status_code=401,
            )
        auth.otp_reset_failures(client_key)

    existing = request.cookies.get("vt_session", "")
    device_id = auth.session_device(existing) or ""
    if device_id == "-":
        device_id = ""
    elev_exp = int(time.time()) + auth.ELEVATION_TTL
    resp = JSONResponse({"ok": True, "elevated_until": elev_exp})
    resp.set_cookie(
        "vt_session",
        auth.make_session(device_id, elev_exp=elev_exp),
        httponly=True,
        samesite="strict",
        secure=auth.is_https(request),
        max_age=auth.SESSION_TTL,
        path="/",
    )
    return resp


@app.post("/api/auth/logout")
async def auth_logout(request: Request):
    """로그아웃 — 세션만 끊는다.

    기기 등록(vt_device)은 유지한다. 재로그인 시 OTP를 다시 치지 않기 위해서다.
    기기 자체를 끊으려면 `vt device revoke <id>`(폰 분실 시).
    """
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("vt_session", path="/")
    return resp


@app.get("/favicon.ico")
async def favicon():
    """브라우저 자동 favicon 요청 — 별도 ico 없이 PNG 아이콘 재사용 (TEST_REPORT.md Bug #6)."""
    return FileResponse(
        str(Path(FRONTEND_DIR) / "icon-192.png"),
        media_type="image/png",
    )
