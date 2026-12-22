"""받는 쪽 메시지 정책(2026-12) — 관계도 승인도 없는 세션이 보낸 에이전트 메시지를 받는 세션이 어떻게 다룰지.

`VT_AUTHZ_ENFORCE=msg` 일 때만 쓰인다. 판정 순서(`msg_svc.authorize_local`):
  1. 위임 부모·자식·형제, 같은 pair → 바로 전달(엔진 규칙 그대로).
  2. 보내는→받는 세션 grant 가 있으면 바로 전달(옛 쌍별 승인, 「이 상대는 이 세션 동안 바로 받기」로도 생긴다).
  3. 그 밖은 여기 — 받는 세션의 정책:
       `accept` 전달 · `hold` 사람이 확인할 때까지 맡아 둠 · `refuse` 버림 · `auto`(기본) 아래 규칙.

## auto (Claude Code 「cross-session messaging」의 기본 규칙과 같다)
세션을 **권한 확인을 하는 쪽(prompt)** 과 **건너뛰는 쪽(bypass)** 으로 나눈다. 근거는 훅이 알려 준 마지막 권한 모드뿐이다
(`agent_status` 엔트리의 `_permission_mode`): `bypassPermissions` 는 bypass, `default`·`acceptEdits`·`plan`·`auto`·`dontAsk` 는 prompt,
그 밖·기록 없음(훅 없는 셸, 모드를 싣지 않는 CLI)은 **모름**.
  - 받는 쪽이 모름 → hold(사람 확인). 승인 없이 지시가 들어갈 수 있는 세션을 추측으로 열지 않는다.
  - 받는 쪽이 prompt → accept. 다만 보낸 쪽이 bypass 면 hold.
  - 받는 쪽이 bypass → hold. 보낸 쪽도 bypass 일 때만 accept.

메시지는 큐 항목으로만 들어가고(승인 프롬프트에는 치지 않는다, `agent_msg` 머리말) 받은 에이전트의 권한 확인은 그대로 뜬다 —
그래서 prompt 쪽 세션은 승인 없이 받아도 된다. bypass 쪽은 받은 지시를 확인 없이 실행할 수 있어 사람이 먼저 본다.

## 저장
`~/.vt/authz/inbound.json`(authz 저장소의 사전 문서) — 세션 key(`#{session_id}:#{session_created}`) → `{policy, name, by, updated}`.
`auto` 는 저장하지 않는다(항목을 지운다). 세션이 사라지면 함께 걷는다(`purge`). 바꿀 수 있는 것은 사람뿐이다(라우트가
`human_router`) — 바꾼 기록은 감사 체인에 먼저 쓰고, 못 쓰면 바꾸지 않는다.
"""

from __future__ import annotations

import time
from typing import Iterable, Optional

from i18n import tr

from . import audit, store
from .errors import ShareError

AUTO, ACCEPT, HOLD, REFUSE = "auto", "accept", "hold", "refuse"
POLICIES = (AUTO, ACCEPT, HOLD, REFUSE)
DEFAULT = AUTO

PROMPT, BYPASS = "prompt", "bypass"
_PROMPT_MODES = frozenset({"default", "acceptEdits", "plan", "auto", "dontAsk"})
_BYPASS_MODES = frozenset({"bypassPermissions"})


def _safe_key(k: str) -> bool:
    from . import migrate
    return isinstance(k, str) and migrate._SAFE.fullmatch(k) is not None


def class_of_mode(mode) -> Optional[str]:
    """권한 모드 문자열 → prompt | bypass | None(모름)."""
    if not isinstance(mode, str):
        return None
    if mode in _BYPASS_MODES:
        return BYPASS
    if mode in _PROMPT_MODES:
        return PROMPT
    return None


def session_class(name: str) -> Optional[str]:
    """tmux 세션 이름 → 그 세션 에이전트의 권한 확인 부류. 훅이 모드를 알려 주지 않았으면 None."""
    if not name:
        return None
    try:
        import agent_status
        return class_of_mode(agent_status.permission_mode_for_session(name))
    except Exception:  # noqa: BLE001 — 모르면 모른다(보수적으로 hold 쪽)
        return None


def auto_decision(receiver: Optional[str], sender: Optional[str]) -> tuple[str, str]:
    """(accept|hold, 이유 코드). 인자는 `session_class` 결과."""
    if receiver is None:
        return HOLD, "receiver_unknown"
    if receiver == PROMPT:
        return (HOLD, "sender_bypass") if sender == BYPASS else (ACCEPT, "receiver_prompts")
    return (ACCEPT, "both_bypass") if sender == BYPASS else (HOLD, "receiver_bypass")


def stored(key: str) -> Optional[dict]:
    if not _safe_key(key):
        return None
    doc, _bad = store._read("inbound")
    rec = doc["items"].get(key)
    return rec if isinstance(rec, dict) and rec.get("policy") in POLICIES else None


def policy_of(key: str) -> str:
    rec = stored(key)
    return rec["policy"] if rec else DEFAULT


def decide(sender_name: str, recv_key: str, recv_name: str) -> dict:
    """받는 세션의 정책으로 정한다 → `{action: accept|hold|refuse, policy, why}`."""
    policy = policy_of(recv_key)
    if policy != AUTO:
        return {"action": policy, "policy": policy, "why": "policy"}
    action, why = auto_decision(session_class(recv_name), session_class(sender_name))
    return {"action": action, "policy": AUTO, "why": why}


def describe(recv_key: str, recv_name: str) -> dict:
    """화면용 — 저장된 정책과, auto 일 때 이 세션이 지금 어떻게 받는지(보낸 쪽이 권한 확인을 하는 세션이라고 할 때)."""
    policy = policy_of(recv_key)
    cls = session_class(recv_name)
    out = {"policy": policy, "sessionClass": cls}
    if policy == AUTO:
        out["effective"], out["why"] = auto_decision(cls, PROMPT)
    else:
        out["effective"], out["why"] = policy, "policy"
    return out


def set_policy(recv_key: str, recv_name: str, policy: str, actor_id: str) -> dict:
    """사람이 정책을 바꾼다. 감사 기록을 먼저 쓰고(못 쓰면 503) 저장한다."""
    if policy not in POLICIES:
        raise ShareError("bad_policy", tr("policy 는 auto, accept, hold, refuse 중 하나입니다"), 400)
    if not _safe_key(recv_key):
        raise ShareError("bad_target", tr("세션 key 가 올바르지 않습니다"), 400)
    with store.txn() as docs:
        items = docs["inbound"]["items"]
        before = (items.get(recv_key) or {}).get("policy", DEFAULT)
        try:
            audit.append({"principal": actor_id, "action": "msg.inbound", "resource": f"msg:local/{recv_key}",
                          "scopes": [], "decision": "allow", "result": "ok",
                          "reason": f"{before}->{policy}", "detail": {"session": recv_name[:64]}})
        except Exception as e:  # noqa: BLE001
            raise ShareError("audit_unavailable", tr("감사 기록을 쓰지 못해 변경을 중단했습니다"), 503) from e
        if policy == DEFAULT:
            items.pop(recv_key, None)
        else:
            items[recv_key] = {"policy": policy, "name": recv_name[:64], "by": actor_id[:120], "updated": time.time()}
    return {"policy": policy, "previous": before}


def purge(alive: Optional[Iterable[str]]) -> int:
    """사라진 세션의 정책을 걷는다. alive=None(tmux 를 못 읽음)이면 아무것도 하지 않는다."""
    if alive is None:
        return 0
    live = set(alive)
    doc, _bad = store._read("inbound")
    if not any(k not in live for k in doc["items"]):
        return 0
    with store.txn() as docs:
        items = docs["inbound"]["items"]
        gone = [k for k in items if k not in live]
        for k in gone:
            del items[k]
        return len(gone)
