"""에이전트 간 메시지 (2026-09-28, 1차) — 한 에이전트가 다른 세션(같은 맥 또는
페어링된 다른 맥)의 에이전트에게 말을 건다.

## 왜 프롬프트 큐 위에 얹는가
받는 쪽 에이전트에게 메시지를 "보여주는" 방법은 결국 그 pane에 입력하는 것뿐이다.
그런데 아무 때나 치면 두 가지 사고가 난다: 작업 중인 에이전트의 입력 한가운데에
끼어들거나, 승인 프롬프트가 떠 있으면 메시지가 **승인 답변으로 소비된다.** 큐
(`queue_runner.py`)가 이미 그 둘을 막는 관문(stop 훅 뒤에만·waiting 금지·safe_mode·
한 번에 한 건)을 갖고 있으므로, 메시지는 큐 항목이 된다. 전달 시점을 여기서 새로
판단하지 않는다.

한 가지만 보탠다: 받는 세션이 **이미 쉬고 있으면** stop 훅이 다시 올 일이 없어
메시지가 영영 안 간다. 그래서 상태를 **확실히 아는** 경우(idle/done 엔트리가
있다)에만 유예 뒤 바로 흘려보낸다. 모르는 경우(훅 없는 에이전트, 오래돼 지워진
엔트리)는 추측하지 않고 큐에 남긴다 — `fsh queue run`/웹 "지금 실행"이 수동 경로다.

## 안전장치 — 전부 받는 쪽이 건다
- 다른 맥에서 온 메시지는 peer 서명 + control 등급 + **별도 스위치**
  (`fsh host allow-agent`)가 있어야 받는다(routes/peer.py). 에이전트에게 일을
  시키는 것은 원격 명령 실행과 같다 — control이 켜져 있다고 저절로 열리면 안 된다.
- 대화 하나당 hop 상한(`MAX_HOPS`) — 두 에이전트가 서로 끝없이 답장하는 핑퐁을
  끊는다. 보낸 쪽이 hop을 속여도 받는 쪽이 대화 기록으로 다시 센다.
- 보낸 호스트별 분당 상한(`RATE_PER_MIN`).
- 받는 에이전트에게 입력되는 글은 "다른 에이전트가 보낸 것"임을 머리글로 밝힌다.
  사람의 지시와 구분할 근거다. 권한 경계는 그대로다 — 받는 쪽의 승인 프롬프트는
  여전히 사람이 답한다.

## 보낸 쪽 신원 표시(2026-12, 단계 1)
`VT_AUTHZ_ENFORCE`에 `msg`가 없으면(기본) 보낸 세션은 본문의 pane 주장으로 정해진다 — 자기 신고다. 기록마다
`senderVerified`를 남겨, 서버가 호출자를 확인한 경우(엔진 강제·소켓 peer pid·`X-Fsh-*` 검증이 주장과 일치)만 true다.
받는 에이전트의 머리글과 사람이 보는 기록·큐에는 false일 때 「미검증」을 밝힌다. 기본 강제는 바꾸지 않는다.

## 중복 제거(2026-12)
다른 맥이 같은 `msg_id`를 다시 보내면(재시도) 처음 결과를 돌려주고 큐에 다시 넣지 않는다. 로컬 `send_message`의
`request_id`도 같은 저장소를 쓴다. 보존: `SEEN_TTL`(24시간)·`SEEN_MAX`건.

## 받는 쪽 정책과 보류(2026-12)
`VT_AUTHZ_ENFORCE=msg` 에서 관계도 승인도 없는 세션이 보낸 메시지는 받는 세션의 정책(`authz/inbound.py`)이 정한다. 「확인 후
받기」면 메시지를 큐에 넣지 않고 여기 기록에 `held` 로 맡아 두고, 사람이 승인함에서 결정하면 `release`(큐로) 또는
`drop_held`(버림)로 끝난다. 보낸 에이전트는 다시 보낼 필요가 없다 — 결과는 `read_messages` 의 상태로 안다
(`held` → `queued`/`delivered` 또는 `dropped`/`expired`). 보류는 `HELD_TTL`(24시간)이 지나거나 받는 세션이 사라지면 `expired`.

저장: `~/.vt/agent_messages.json` (0600 + flock, 최근 `MAX_KEEP`건 — 보류 중인 것은 밀어내지 않는다), 중복 기록
`~/.vt/agent_messages_seen.json`(같은 락).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import store_lock
import vt_paths

logger = logging.getLogger(__name__)

MAX_TEXT_LEN = 4000
MAX_HOPS = 10
RATE_PER_MIN = 20
MAX_KEEP = 500
SEEN_TTL = 24 * 3600   # 다른 맥 위임 outbox가 재시도를 포기하는 시간과 같다
SEEN_MAX = 2000
# 처리 중(`state: pending`) 예약이 이보다 오래되면 버려진 것으로 본다(서버가 처리 도중 죽음) — 영영 409 가 되지 않게.
# 원격 전송 기한(15초)·큐 넣기보다 넉넉하다.
PENDING_STALE = 120
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

STATUS_QUEUED = "queued"        # 받는 쪽 큐에 들어감(아직 입력 전)
STATUS_DELIVERED = "delivered"  # 받는 에이전트의 pane에 입력됨
STATUS_BLOCKED = "blocked"      # 큐 관문(safe_mode·waiting·세션 없음)에 막힘
STATUS_SENT = "sent"            # 보낸 쪽 기록 — 상대가 받아 큐에 넣었다
STATUS_FAILED = "failed"        # 보낸 쪽 기록 — 상대가 거절했거나 닿지 않았다
# 받는 쪽 정책(`authz/inbound.py`)이 맡아 둔 메시지 — 큐에 넣지 않고 기록에만 둔다. 사람이 결정하면 큐로 가거나 버려진다.
STATUS_HELD = "held"
STATUS_DROPPED = "dropped"      # 사람이 버렸거나(거부) 보류 상한에 밀려났다
STATUS_EXPIRED = "expired"      # 보류한 채 `HELD_TTL` 이 지났다(받는 세션이 사라진 경우 포함)
HELD_TTL = 24 * 3600            # 승인 요청의 대기 시간(authz.limits.PENDING_TTL)과 같다

# tmux 세션 이름과 같은 규칙(routes/peer.py의 세션 이름 규칙). `호스트/세션`의
# 세션 부분이 이 모양이 아니면 받지 않는다.
SESSION_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$")
ID_RE = re.compile(r"^[a-f0-9]{12}$")
# 호스트 id 또는 별명. 별명은 사람이 지은 것이라 공백·한글도 허용한다(슬래시만 금지).
HOST_RE = re.compile(r"^[^/\\\x00-\x1f]{1,40}$")

_rate_lock = threading.Lock()
_rate: dict[str, list[float]] = {}


def _path() -> Path:
    return vt_paths.state_dir() / "agent_messages.json"


@contextmanager
def _locked():
    d = vt_paths.state_dir()
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    with store_lock.exclusive(d / "agent_messages.lock"):
        yield


def _read_unlocked() -> list[dict]:
    p = _path()
    if not p.is_file():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        logger.warning(f"에이전트 메시지 파일 읽기 실패({e}) — 빈 기록으로 시작")
        return []
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def _write_unlocked(items: list[dict]) -> None:
    p = _path()
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(_trim(items), f, indent=2, ensure_ascii=False)
    os.replace(str(tmp), str(p))


def _trim(items: list[dict]) -> list[dict]:
    """최근 `MAX_KEEP` 건. 맡아 둔(held) 메시지는 사람이 결정하기 전에 밀려나면 안 되므로 개수에서 빼고 남긴다."""
    if len(items) <= MAX_KEEP:
        return items
    extra = len(items) - MAX_KEEP
    out = []
    for x in items:
        if extra > 0 and x.get("status") != STATUS_HELD:
            extra -= 1
            continue
        out.append(x)
    return out


# --- 중복 기록 -----------------------------------------------------------------------
# 열쇠 → 처음 결과. `peer:<보낸 호스트>:<보낸 쪽 id>`(원격 수신), `req:<보낸 세션>:<request_id>`(로컬 송신 재시도).
# 항목은 `ts`(처음 본 시각)를 갖고, 쓸 때마다 `SEEN_TTL`·`SEEN_MAX`로 줄인다. 호출부는 `_locked()` 안에서 부른다.


def _seen_path() -> Path:
    return vt_paths.state_dir() / "agent_messages_seen.json"


def _seen_read_unlocked(now: float | None = None) -> dict:
    p = _seen_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        logger.warning(f"에이전트 메시지 중복 기록 읽기 실패({e}) — 빈 기록으로 시작")
        return {}
    if not isinstance(data, dict):
        return {}
    now = time.time() if now is None else now
    return {k: v for k, v in data.items()
            if isinstance(v, dict) and now - float(v.get("ts") or 0) < SEEN_TTL}


def _seen_write_unlocked(seen: dict) -> None:
    if len(seen) > SEEN_MAX:
        keep = sorted(seen.items(), key=lambda kv: float(kv[1].get("ts") or 0))[-SEEN_MAX:]
        seen = dict(keep)
    p = _seen_path()
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(seen, f, ensure_ascii=False)
    os.replace(str(tmp), str(p))


def _live(entry: dict | None, now: float) -> dict | None:
    if entry and entry.get("state") == "pending" and now - float(entry.get("pts") or entry.get("ts") or 0) > PENDING_STALE:
        return None
    return entry


def seen_get(key: str) -> dict | None:
    now = time.time()
    with _locked():
        return _live(_seen_read_unlocked(now).get(key), now)


def seen_reserve(key: str, entry: dict) -> dict | None:
    """열쇠가 없으면 `entry`를 적고 None, 이미 있으면 그 항목(아무것도 쓰지 않는다). 확인과 예약이 한 락 안이다.
    버려진 처리 중 예약(`PENDING_STALE`)은 없는 것으로 보되, 원격 전송(`msgId`)이면 `state: failed` 로 돌려준다."""
    now = time.time()
    with _locked():
        seen = _seen_read_unlocked(now)
        old = seen.get(key)
        cur = _live(old, now)
        if cur is not None:
            return cur
        if old and old.get("msgId"):
            # 버려진 원격 전송 예약 — 결과를 모르니 실패처럼 다룬다: 같은 msg_id 로 다시 보내게(상대의 중복 제거가 잡는다).
            seen[key] = {**old, "state": "pending", "pts": now}
            _seen_write_unlocked(seen)
            return {**old, "state": "failed"}
        seen[key] = {**entry, "ts": now, "pts": now}
        _seen_write_unlocked(seen)
        return None


def seen_update(key: str, **fields) -> None:
    with _locked():
        seen = _seen_read_unlocked()
        if key in seen:
            seen[key].update(fields)
            if fields.get("state") == "pending":
                seen[key]["pts"] = time.time()
            _seen_write_unlocked(seen)


def seen_drop(key: str) -> None:
    with _locked():
        seen = _seen_read_unlocked()
        if seen.pop(key, None) is not None:
            _seen_write_unlocked(seen)


def _peer_key(host: str, msg_id: str) -> str:
    return f"peer:{host}:{msg_id}"


def request_key(sender: str, request_id: str) -> str:
    return f"req:{sender}:{request_id}"


def _duplicate_of(from_host: str, msg_id: str) -> dict | None:
    """같은 호스트가 이미 보낸 id면 처음 기록(없으면 중복 기록의 예약으로 만든 영수증). 아니면 None."""
    if from_host == "local" or not msg_id or not ID_RE.match(msg_id):
        return None
    with _locked():
        hit = _seen_read_unlocked().get(_peer_key(from_host, msg_id))
        items = _read_unlocked()
    local_id = hit.get("id") if hit else None
    for x in reversed(items):
        if x.get("dir") != "in" or (x.get("from") or {}).get("host") != from_host:
            continue
        if (local_id and x.get("id") == local_id) or x.get("originId", x.get("id")) == msg_id:
            return x
    if hit:
        return {"id": hit.get("id"), "conv": hit.get("conv"), "hop": hit.get("hop", 0), "status": STATUS_QUEUED}
    return None


def list_messages(conv: str = "", limit: int = 50) -> list[dict]:
    expire_held()
    with _locked():
        items = _read_unlocked()
    if conv:
        items = [x for x in items if x.get("conv") == conv]
    return items[-max(1, min(limit, MAX_KEEP)):]


def get(msg_id: str) -> dict | None:
    with _locked():
        return next((x for x in _read_unlocked() if x.get("id") == msg_id), None)


def _append(msg: dict) -> None:
    with _locked():
        items = _read_unlocked()
        items.append(msg)
        _write_unlocked(items)


def set_status(msg_id: str, status: str, reason: str = "") -> None:
    with _locked():
        items = _read_unlocked()
        for x in items:
            if x.get("id") == msg_id:
                x["status"] = status
                x["updated"] = time.time()
                if reason:
                    x["reason"] = reason[:200]
                else:
                    x.pop("reason", None)
                _write_unlocked(items)
                return


# --- 검증 ---------------------------------------------------------------------


class MessageError(Exception):
    def __init__(self, code: str, reason: str, status: int = 400):
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.status = status


def parse_to(to: str) -> tuple[str, str]:
    """`세션` 또는 `호스트/세션` → (host, session). host 생략은 로컬."""
    to = (to or "").strip()
    host, _, session = to.rpartition("/")
    host = host.strip() or "local"
    session = session.strip()
    if not HOST_RE.match(host) or ".." in host:
        raise MessageError("bad_target", f"호스트 이름이 올바르지 않습니다: {to!r}")
    if not SESSION_RE.match(session):
        raise MessageError("bad_target", f"받는 세션 이름이 올바르지 않습니다: {to!r}")
    return host, session


def check_text(text: str) -> str:
    text = (text or "").strip()
    if not text:
        raise MessageError("empty", "빈 메시지는 보낼 수 없습니다")
    if len(text) > MAX_TEXT_LEN:
        raise MessageError("too_long", f"메시지가 너무 깁니다 (최대 {MAX_TEXT_LEN}자)")
    return text


def check_rate(sender_host: str, now: float | None = None) -> None:
    now = time.time() if now is None else now
    with _rate_lock:
        hits = [t for t in _rate.get(sender_host, []) if now - t < 60]
        if len(hits) >= RATE_PER_MIN:
            _rate[sender_host] = hits
            raise MessageError("rate_limited",
                               f"{sender_host}에서 온 메시지가 너무 많습니다 (분당 {RATE_PER_MIN}건)", 429)
        hits.append(now)
        _rate[sender_host] = hits


def resolve_conv(reply_to: str | None, claimed_hop: int = 0) -> tuple[str, int]:
    """답장이면 그 대화에 잇고 hop을 센다. 보낸 쪽이 주장한 hop과 **내 기록으로 센
    hop 중 큰 쪽**을 쓴다 — 어느 한쪽이 속이거나 기록이 없어도 상한이 뚫리지 않게."""
    conv, hop = "", 0
    if reply_to:
        prev = get(reply_to) if ID_RE.match(reply_to) else None
        if prev:
            conv = prev.get("conv") or prev["id"]
            hop = int(prev.get("hop", 0)) + 1
    hop = max(hop, int(claimed_hop or 0))
    if hop >= MAX_HOPS:
        raise MessageError(
            "hop_limit",
            f"이 대화가 {MAX_HOPS}번 오갔습니다 — 에이전트끼리 끝없이 주고받는 것을 막기 위해 "
            "멈췄습니다. 사람이 확인한 뒤 새 대화로 시작하세요", 429)
    return conv, hop


# --- 전달 ---------------------------------------------------------------------


def _sender_label(frm: dict) -> str:
    """머리글에 보일 보낸 쪽 세션 이름. 이 맥 세션이면 별칭(사람이 붙인 이름), 다른 맥이면 받은 이름 그대로 —
    그 맥의 별칭은 여기 기록에 없다. 답장 주소(`to=`)는 언제나 ID다."""
    session = str(frm.get("session") or "")
    if not session:
        return "?"
    if (frm.get("host") or "local") != "local":
        # 다른 맥의 별칭은 보낸 맥이 실어 보낸 값(`fromAlias`)을 다듬어 쓴다. 옛 맥은 안 보낸다 — 그때는 ID.
        from session_alias import clean_peer_alias
        return clean_peer_alias(frm.get("alias")) or session
    from session_alias import alias_of
    # 별칭은 사람이 친 글이다 — 머리글의 `[ … ]` 틀을 흉내 내지 못하게 대괄호를 바꾼다.
    label = " ".join(str(alias_of(session) or session).split())[:64].replace("[", "(").replace("]", ")")
    return label or session


_FAKE_HEAD_RE = re.compile(r"\[(\s*FarShell)", re.IGNORECASE)


def _neutralize_body(body: str) -> str:
    """본문 안의 `[FarShell …` 을 `(FarShell …` 로 — 둘째 머리글(예: 미검증 표시가 없는 가짜 머리글)을 흉내 내지 못하게."""
    return _FAKE_HEAD_RE.sub(r"(\1", body)


def envelope(msg: dict) -> str:
    """받는 에이전트의 pane에 실제로 입력되는 글. 한 줄 머리글 + 본문 + 안내.

    본문 줄바꿈은 공백으로 편다 — 큐는 Enter를 붙여 한 번에 입력하므로, 여러 줄이면
    에이전트 CLI가 첫 줄에서 제출해 나머지가 다음 입력으로 쪼개진다.

    **요청과 답장의 머리글을 가른다**(2026-09-28, M1↔M5 실측). 예전엔 모든 메시지가
    "요청"이고 끝에 답장 방법을 안내했더니, 답장을 받은 에이전트가 그걸 다시 요청으로
    읽고 또 답장했다(hop 2까지 실제로 갔다). 답장에는 "더 답할 필요 없다"를 밝히고
    답장 방법은 "이어서 물을 게 있을 때만"으로 낮춘다. hop 상한은 그대로 최후 방어선이다.
    """
    frm = msg.get("from") or {}
    who = f"{frm.get('hostLabel') or frm.get('host') or '?'}/{_sender_label(frm)}"
    if msg.get("senderVerified") is not True:
        # 머리글은 서버가 만들고 본문보다 앞이다. 확인했을 때는 아무것도 붙이지 않는다 — 본문은 아래에서 머리글 흉내를 못 낸다.
        who += "(미검증: 서버가 확인하지 못한 자기 신고)"
    to = f"{frm.get('host') or 'local'}/{frm.get('session') or ''}"
    body = _neutralize_body(" ".join(str(msg.get("text", "")).split()))
    if msg.get("replyTo"):
        return (f"[FarShell 에이전트 답장 #{msg['id']} · {who}가 내 메시지 #{msg['replyTo']}에 답함 · "
                f"사람이 아니라 다른 에이전트의 답장입니다] {body} "
                f"(이건 답장이라 다시 답할 필요가 없습니다. 이어서 물어볼 게 있을 때만 "
                f"farshell send_message에 reply_to=\"{msg['id']}\", to=\"{to}\")")
    if not frm.get("session"):
        tail = "(보낸 쪽 세션을 알 수 없어 답장할 수 없습니다)"
    else:
        tail = (f"(요청을 처리한 뒤 결과를 farshell send_message로 답장하세요: "
                f"reply_to=\"{msg['id']}\", to=\"{to}\")")
    return (f"[FarShell 에이전트 요청 #{msg['id']} · 보낸 쪽 {who} · 사람이 아니라 다른 "
            f"에이전트가 보낸 요청입니다] {body} {tail}")


def receive(*, from_host: str, from_label: str, from_session: str, to_session: str,
            text: str, reply_to: str | None = None, claimed_hop: int = 0,
            msg_id: str | None = None, conv: str | None = None, authz=None, from_alias: str = "",
            sender_verified: bool = False, hold: bool = False, from_key: str = "", to_key: str = "") -> dict:
    """이 맥의 세션 앞으로 온 메시지를 기록하고 큐에 넣는다. 로컬 발신도 여기로 온다.

    `sender_verified`: 서버가 보낸 세션을 확인했는가(모듈 머리말 「보낸 쪽 신원 표시」). 기록·큐 항목·머리글에 남는다.
    다른 맥이 이미 보낸 `msg_id`를 다시 보내면 처음 기록에 `duplicate: True`를 붙여 돌려주고 큐에 넣지 않는다.

    `authz`: 엔진(`VT_AUTHZ_ENFORCE=msg`)이 이미 허용한 판정의 `msg_svc.Ticket`. 있으면 분당 한도를 엔진이 센다
    (카운터·오류 모양은 `check_rate` 와 같다). 없으면 옛 경로 그대로.

    `hold`: 받는 쪽 정책이 맡아 두라고 했다 — 분당 한도·hop 은 똑같이 세고 기록만 남긴다(status `held`, 큐에 넣지 않음).
    `from_key`·`to_key`(세션 key)를 함께 남겨 꺼낼 때(`release`) 큐 재판정이 그 결정을 확인한다."""
    import queue_store

    text = check_text(text)
    if not SESSION_RE.match(to_session or ""):
        raise MessageError("bad_target", f"받는 세션 이름이 올바르지 않습니다: {to_session!r}")
    origin = msg_id if (from_host != "local" and msg_id and ID_RE.match(msg_id)) else ""
    dup = _duplicate_of(from_host, origin) if origin else None
    if dup is not None:
        # 재시도 — 분당 한도·hop 을 다시 세지 않고, 큐에도 다시 넣지 않는다.
        return {**dup, "duplicate": True}
    if authz is not None:
        from authz import msg_svc
        msg_svc.check_rate(authz, from_host)
    else:
        check_rate(from_host)
    my_conv, hop = resolve_conv(reply_to, claimed_hop)
    mid = msg_id if msg_id and ID_RE.match(msg_id) and not get(msg_id) else uuid.uuid4().hex[:12]
    final_conv = my_conv or (conv if conv and ID_RE.match(conv) else mid)
    if origin:
        # 확인과 예약을 한 락 안에서 — 동시에 온 같은 메시지 두 건 중 하나만 큐에 들어간다.
        prior = seen_reserve(_peer_key(from_host, origin), {"id": mid, "conv": final_conv, "hop": hop})
        if prior is not None:
            return {"id": prior.get("id"), "conv": prior.get("conv"), "hop": prior.get("hop", 0),
                    "status": STATUS_QUEUED, "duplicate": True}
    msg = {
        "id": mid,
        "conv": final_conv,
        "dir": "in",
        "from": {"host": from_host, "hostLabel": from_label[:40], "session": from_session[:64]},
        "to": {"host": "local", "session": to_session},
        "text": text,
        "replyTo": reply_to or None,
        "hop": hop,
        "status": STATUS_QUEUED,
        "senderVerified": bool(sender_verified),
        "created": time.time(),
    }
    if origin:
        msg["originId"] = origin
    if hold:
        msg["status"] = STATUS_HELD
        msg["fromKey"], msg["toKey"] = from_key[:80], to_key[:80]
        _append(msg)
        return msg
    source = {"agentMsg": mid, "senderVerified": bool(sender_verified)}
    if authz is not None:
        # 엔진이 허용한 메시지는 입력 직전에 큐가 다시 판정한다(queue_runner) — 보낸 쪽의 신원 단서를 싣는다.
        from authz import msg_svc
        clue = msg_svc.queue_authz(authz)
        if clue:
            source["authz"] = clue
    if from_alias and from_host != "local":
        from session_alias import clean_peer_alias
        alias = clean_peer_alias(from_alias)
        if alias:
            msg["from"]["alias"] = alias
    r = queue_store.add(envelope(msg), {"session": to_session}, source=source)
    if not r.get("ok"):
        if origin:
            seen_drop(_peer_key(from_host, origin))   # 들어가지 않았으니 재시도가 다시 넣을 수 있어야 한다
        raise MessageError(r.get("error", "queue_failed"),
                           f"받는 쪽 큐에 넣지 못했습니다: {r.get('reason', '')}", 503)
    msg["queueItem"] = r["item"]["id"]
    _append(msg)
    return msg


def record_outgoing(*, to_host: str, to_label: str, to_session: str, from_session: str,
                    text: str, reply_to: str | None, hop: int, conv: str,
                    msg_id: str, status: str = STATUS_SENT, reason: str = "",
                    sender_verified: bool = False) -> dict:
    msg = {
        "id": msg_id,
        "conv": conv or msg_id,
        "dir": "out",
        "from": {"host": "local", "session": from_session},
        "to": {"host": to_host, "hostLabel": to_label, "session": to_session},
        "text": text,
        "replyTo": reply_to or None,
        "hop": hop,
        "status": status,
        "senderVerified": bool(sender_verified),
        "created": time.time(),
    }
    if reason:
        msg["reason"] = reason[:200]
    _append(msg)
    return msg


# --- 보류(held) -----------------------------------------------------------------------


def release(ids, request_id: str, released_by: str = "") -> list[dict]:
    """사람이 「전달」한 맡아 둔 메시지를 큐에 넣는다. 결과는 메시지마다 `{id, status, reason?}`.

    큐 항목의 재판정 단서에 `released`(결정한 요청 id)를 실어, 입력 직전 재판정이 받는 쪽 정책 대신 이 결정을 근거로 삼는다
    (`msg_svc.recheck_queued`). 이미 결정됐거나(held 아님)·만료된 메시지는 건너뛴다 — 같은 결정의 재전송이 두 번 넣지 않는다."""
    import queue_store
    want = [i for i in (ids or []) if isinstance(i, str) and ID_RE.match(i)]
    out: list[dict] = []
    now = time.time()
    for mid in want:
        with _locked():
            items = _read_unlocked()
            m = next((x for x in items if x.get("id") == mid), None)
            if m is None or m.get("status") != STATUS_HELD:
                out.append({"id": mid, "status": (m or {}).get("status", "missing")})
                continue
            if now - float(m.get("created") or 0) >= HELD_TTL:
                m["status"], m["updated"], m["reason"] = STATUS_EXPIRED, now, "보류 시간 초과"
                _write_unlocked(items)
                out.append({"id": mid, "status": STATUS_EXPIRED})
                continue
            m["status"], m["updated"] = STATUS_QUEUED, now
            m["releasedBy"] = request_id
            if released_by:
                m["releasedByWho"] = released_by[:120]
            _write_unlocked(items)
        source = {"agentMsg": mid, "senderVerified": bool(m.get("senderVerified")),
                  "authz": {"from": m.get("fromKey", ""), "to": m.get("toKey", ""), "released": request_id}}
        r = queue_store.add(envelope(m), {"session": m["to"]["session"]}, source=source)
        if not r.get("ok"):
            set_status(mid, STATUS_BLOCKED, f"받는 쪽 큐에 넣지 못했습니다: {r.get('reason', '')}")
            out.append({"id": mid, "status": STATUS_BLOCKED})
            continue
        with _locked():
            items = _read_unlocked()
            for x in items:
                if x.get("id") == mid:
                    x["queueItem"] = r["item"]["id"]
            _write_unlocked(items)
        out.append({"id": mid, "status": STATUS_QUEUED, "session": m["to"]["session"]})
    return out


def drop_held(ids, status: str = STATUS_DROPPED, reason: str = "") -> int:
    """맡아 둔 메시지를 버린다(사람의 거부·보류 상한). 이미 결정된 것은 건드리지 않는다."""
    want = {i for i in (ids or []) if isinstance(i, str)}
    if not want:
        return 0
    n = 0
    now = time.time()
    with _locked():
        items = _read_unlocked()
        for x in items:
            if x.get("id") in want and x.get("status") == STATUS_HELD:
                x["status"], x["updated"] = status, now
                if reason:
                    x["reason"] = reason[:200]
                n += 1
        if n:
            _write_unlocked(items)
    return n


def expire_held(alive_keys=None, now: float | None = None) -> int:
    """오래된(`HELD_TTL`) 보류, 받는 세션이 사라진 보류를 `expired` 로 바꾼다. alive_keys=None 이면 시간만 본다."""
    now = time.time() if now is None else now
    live = None if alive_keys is None else set(alive_keys)
    n = 0
    with _locked():
        items = _read_unlocked()
        for x in items:
            if x.get("status") != STATUS_HELD:
                continue
            old = now - float(x.get("created") or 0) >= HELD_TTL
            gone = live is not None and x.get("toKey") and x.get("toKey") not in live
            if old or gone:
                x["status"], x["updated"] = STATUS_EXPIRED, now
                x["reason"] = "보류 시간 초과" if old else "받는 세션이 사라짐"
                n += 1
        if n:
            _write_unlocked(items)
    return n


def maybe_drain(session: str) -> bool:
    """받는 세션이 **확실히** 쉬고 있을 때만 바로 흘려보낸다(모듈 머리말).

    어느 스레드에서 불러도 된다 — 워커 스레드면 서버 루프로 넘긴다(queue_runner.schedule_drain_threadsafe).
    (`receive`는 파일 락 때문에 to_thread로 돌므로 거기서 부르지 않는다)."""
    try:
        import agent_status
        import queue_runner
    except ImportError:
        return False
    known = agent_status.known_status_for_session(session)
    if known not in (agent_status.IDLE, agent_status.DONE):
        return False
    return queue_runner.schedule_drain_threadsafe(session=session, session_scoped=True, targeted_only=True)


def on_queue_result(item: dict, delivered: bool, reason: str = "") -> None:
    """큐가 메시지 항목을 입력했거나 막았을 때 불린다(queue_runner.drain_once)."""
    src = item.get("source") if isinstance(item, dict) else None
    mid = src.get("agentMsg") if isinstance(src, dict) else None
    if not mid:
        return
    set_status(mid, STATUS_DELIVERED if delivered else STATUS_BLOCKED, reason)
