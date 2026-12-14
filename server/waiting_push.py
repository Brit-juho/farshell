"""승인 대기 Web Push — 대기에 들어간 순간 한 번, 보고 있는 사람이 없을 때만.

예전에는 화면 감지 경로(deps `_on_waiting_change`)에서만 보냈다. 그래서 (1) 훅이 만든 대기
(PermissionRequest·AskUserQuestion·ExitPlanMode·Codex request_user_input)는 푸시가 없었고,
(2) 브라우저가 떠나면 attach PTY가 풀려 화면 감지도 멈춰 폰을 닫은 사이엔 아무것도 안 왔으며,
(3) `/ws-notify` 연결이 하나라도 있으면(맥의 숨은 탭 하나) 모든 푸시가 막혔다.

이제 진입점은 `agent_status._set_status`의 waiting 진입 하나다(`agent_status.set_waiting_hook`).

  - **중복 제거**: `prompt_id`마다 한 번(대기 회차당 한 번). 같은 세션이 SESSION_GUARD_SEC 안에 다시 들어오면
    (화면 자리표시 → 훅 소유자 교대, 다시 그리기 깜빡임) 버린다.
  - **억제**: 설정 규칙(`notify_rules`, `notify.waitingPush`/`notify.waitingSkip`)을 따른다. 기본은 어떤 화면이 그 세션을
    보이는 채·초점을 가진 채 최근 WATCH_WINDOW_SEC 안에 입력이 있었다고 알렸을 때만 생략(`/ws-workspace` `visibility`
    메시지 — routes/system.py). 모르면 보낸다(중복이 유실보다 낫다).
  - **전달**: ttl·Urgency high·세션별 Topic/tag — 폰이 잠들어 있어도 보관되고, 같은 세션의 다음 알림이 앞 것을 덮는다.
  - **본문**: 세션 이름·경로·명령을 싣지 않는다(잠금화면). Topic/tag는 이름의 해시다.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections import OrderedDict
from typing import Optional

logger = logging.getLogger(__name__)

PUSH_TTL_SEC = 600
URGENCY = "high"
WATCH_WINDOW_SEC = 180.0
SESSION_GUARD_SEC = 5.0
_SEEN_MAX = 512
_SESSION_MAX = 256

_lock = threading.Lock()
_seen_prompts: "OrderedDict[str, float]" = OrderedDict()
_last_by_session: "OrderedDict[str, float]" = OrderedDict()
# 연결 키 → {"visible", "focused", "session", "active_at"}
_presence: dict[int, dict] = {}


# --- 보고 있는 화면 ----------------------------------------------------------


def note_presence(conn_key: int, msg: dict, now: Optional[float] = None) -> None:
    """`{"type":"visibility","hidden","focused","session","idle_ms"}`를 반영한다. 모르는 필드는 안전한 쪽(안 봄)으로."""
    now = time.time() if now is None else now
    if not isinstance(msg, dict):
        return
    session = msg.get("session")
    if not isinstance(session, str) or not session or len(session) > 256:
        session = None
    idle = msg.get("idle_ms")
    if isinstance(idle, bool) or not isinstance(idle, (int, float)) or idle != idle or idle < 0:
        active_at = None          # 입력 시각을 모른다 — 보고 있다고 치지 않는다
    else:
        active_at = now - min(float(idle), 86400_000.0) / 1000.0
    state = {
        "visible": msg.get("hidden") is False,
        "focused": msg.get("focused") is True,
        "session": session,
        "active_at": active_at,
    }
    with _lock:
        _presence[conn_key] = state


def forget(conn_key: int) -> None:
    with _lock:
        _presence.pop(conn_key, None)


def _present(st: dict, now: float) -> bool:
    at = st.get("active_at")
    return bool(st.get("visible") and st.get("focused") and at is not None and now - at <= WATCH_WINDOW_SEC)


def is_watched(session: Optional[str], now: Optional[float] = None) -> bool:
    if not session:
        return False
    now = time.time() if now is None else now
    with _lock:
        states = list(_presence.values())
    return any(st.get("session") == session and _present(st, now) for st in states)


def any_watched(now: Optional[float] = None) -> bool:
    """세션과 무관하게 보이는 채 · 초점을 가진 채 · 최근 입력이 있는 화면이 하나라도 있는가(세션에 묶이지 않은 알림용)."""
    now = time.time() if now is None else now
    with _lock:
        states = list(_presence.values())
    return any(_present(st, now) for st in states)


# --- 대기 진입 ---------------------------------------------------------------


def topic_for(host: str, key: str) -> str:
    """세션별 Topic/tag. 이름을 해시로만 내보낸다. Topic 헤더는 URL-safe 32자 이하."""
    digest = hashlib.sha256(f"{host}\0{key}".encode("utf-8", "replace")).hexdigest()
    return "w" + digest[:24]


def _remember(od: "OrderedDict[str, float]", key: str, now: float, cap: int) -> None:
    od[key] = now
    od.move_to_end(key)
    while len(od) > cap:
        od.popitem(last=False)


def should_push(ent: dict, now: Optional[float] = None) -> bool:
    """중복 제거 판정. 통과하면 기억해 둔다(같은 대기에 두 번 True가 나오지 않는다)."""
    now = time.time() if now is None else now
    if (ent.get("host") or "local") != "local":
        return False      # 원격 호스트의 대기는 그 맥 서버가 자기 구독자에게 보낸다
    pid = ent.get("prompt_id")
    skey = ent.get("tmux_session") or ent.get("session_id") or ""
    with _lock:
        if pid and pid in _seen_prompts:
            return False
        last = _last_by_session.get(skey)
        if last is not None and now - last < SESSION_GUARD_SEC:
            if pid:
                _remember(_seen_prompts, pid, now, _SEEN_MAX)
            return False
        if pid:
            _remember(_seen_prompts, pid, now, _SEEN_MAX)
        _remember(_last_by_session, skey, now, _SESSION_MAX)
    return True


def on_enter_waiting(ent: dict) -> None:
    """agent_status가 waiting 진입마다 부른다(이벤트 루프 또는 proc 풀 스레드). 막지 않는다."""
    if not should_push(ent):
        return
    t = threading.Thread(target=_deliver, args=(dict(ent),), name="waiting-push", daemon=True)
    t.start()


def _text(session: Optional[str]) -> tuple[str, str]:
    from i18n import tr
    if session:
        try:
            import delegation
            got = delegation.waiting_push_text(session)
            if got:
                return got
        except Exception as e:  # noqa: BLE001 — 위임 문구를 못 구하면 일반 문구
            logger.debug(f"위임 대기 문구 실패: {type(e).__name__}")
    return tr("승인 대기"), tr("세션에서 확인이 필요합니다")


def _notify_connected() -> bool:
    import deps
    return bool(deps.notify_clients)


def _deliver(ent: dict) -> None:
    session = ent.get("tmux_session")
    import notify_rules
    ok, why = notify_rules.decide("waiting", sessions=[session], connected=_notify_connected)
    if not ok:
        logger.info("승인 대기 푸시 생략 — %s", why)
        return
    try:
        import push
        if not push.available():
            return
        title, body = _text(session)
        tag = topic_for(ent.get("host") or "local", session or ent.get("session_id") or "")
        r = push.send(title, body, "/", ttl=PUSH_TTL_SEC, urgency=URGENCY, topic=tag, tag=tag)
        logger.info("승인 대기 푸시 시도 — 보냄 %s, 만료 %s", r.get("sent"), r.get("expired"))
    except Exception as e:  # noqa: BLE001 — 푸시는 부가 기능
        logger.warning(f"승인 대기 푸시 실패: {type(e).__name__}")


def _reset_for_tests() -> None:
    with _lock:
        _seen_prompts.clear()
        _last_by_session.clear()
        _presence.clear()
