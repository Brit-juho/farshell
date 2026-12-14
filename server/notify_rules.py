"""푸시 알림 규칙 — 종류별 켜기/끄기와 생략 조건(설정 「음성 및 알림」 › 「알림」 › 「푸시 알림 규칙」).

종류: `waiting`(승인 대기 — waiting_push.py) · `done`(작업 완료 — routes/pty.py) · `access`(에이전트 접근 요청 —
routes/agent_share.py). 값은 `workspace.json` `settings`의 전역 키(`notify.<kind>Push` bool, `notify.<kind>Skip` enum)이고
프런트 스키마(core/settings.js)가 같은 키를 쓴다. 서버는 저장된 값을 믿지 않고 여기서 다시 정규화한다 — 모르는 값·
읽기 실패는 기본값(켜짐 · 보고 있는 세션이면 생략)이다. 알림을 잃는 쪽보다 한 번 더 받는 쪽이 낫다.

생략 조건:
  - `watching`  어떤 화면이 그 세션을 보이는 채 · 초점을 가진 채 · 최근 180초 안에 입력하며 보고 있으면 생략
                (`waiting_push.is_watched`). 세션에 묶이지 않은 요청은 그런 화면이 하나라도 있으면 생략
                (`waiting_push.any_watched`). 모르면 보낸다.
  - `never`     항상 보낸다.
  - `connected` 연결된 화면이 하나라도 있으면 생략(예전 동작). 어느 연결을 세는지는 호출자가 준다.
"""

from __future__ import annotations

import logging
from typing import Callable, Iterable, Optional

logger = logging.getLogger(__name__)

KINDS = ("waiting", "done", "access")
SKIP_MODES = ("watching", "never", "connected")
DEFAULT_SKIP = "watching"


def keys(kind: str) -> tuple[str, str]:
    return f"notify.{kind}Push", f"notify.{kind}Skip"


def normalize(kind: str, settings: Optional[dict]) -> dict:
    if kind not in KINDS:
        raise ValueError(f"unknown notify kind: {kind}")
    s = settings if isinstance(settings, dict) else {}
    on_key, skip_key = keys(kind)
    skip = s.get(skip_key)
    return {
        "enabled": s.get(on_key, True) is not False,   # 명시적 false만 끈다
        "skip": skip if skip in SKIP_MODES else DEFAULT_SKIP,
    }


def read(kind: str) -> dict:
    try:
        import workspace
        settings = (workspace.load() or {}).get("settings") or {}
    except Exception as e:  # noqa: BLE001 — 설정을 못 읽으면 기본값(보내는 쪽)
        logger.debug(f"알림 규칙 읽기 실패: {type(e).__name__}")
        settings = {}
    return normalize(kind, settings)


def decide(kind: str, *, sessions: Iterable[Optional[str]] = (), any_session: bool = False,
           connected: Optional[Callable[[], bool]] = None, rule: Optional[dict] = None) -> tuple[bool, str]:
    """(보낼지, 이유). 이유는 로그용 짧은 코드 — 세션 이름은 담지 않는다."""
    rule = rule or read(kind)
    if not rule["enabled"]:
        return False, "off"
    mode = rule["skip"]
    if mode == "never":
        return True, "always"
    if mode == "connected":
        try:
            busy = bool(connected()) if connected else False
        except Exception:  # noqa: BLE001 — 모르면 보낸다
            busy = False
        return (False, "connected") if busy else (True, "no_screen")
    import waiting_push
    if any_session:
        return (False, "watching_any") if waiting_push.any_watched() else (True, "not_watching")
    for name in sessions:
        if name and waiting_push.is_watched(name):
            return False, "watching"
    return True, "not_watching"
