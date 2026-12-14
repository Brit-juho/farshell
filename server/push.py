"""Web Push (VAPID) — 앱이 닫혀 있어도 알림을 받는다 (P5).

기존 알림(`/ws-notify` → Notification API)은 **PWA 탭이 살아 있어야만** 동작한다.
폰 화면을 끄면 "Claude가 승인 대기 중"을 놓친다. 그 마지막 격차를 메운다.

## 이 기능이 성립하는 조건 (하나라도 빠지면 조용히 안 온다)

  - **secure context.** https 또는 localhost 여야 Service Worker 가 등록된다.
    지금은 cloudflared 가 https 를 주므로 성립한다. 평문 http(예: tailnet IP 직결)로
    바꾸면 이 기능은 통째로 죽는다.
  - **iOS 는 홈 화면에 PWA 로 설치해야 한다** (iOS 16.4+). 사파리 탭에서는 구독이
    아예 안 만들어진다. 우회 방법은 없다 — UI에서 안내만 한다.

## origin 이 바뀌면 구독은 죽는다

Push 구독은 origin 에 묶인다. trycloudflare quick tunnel 은 URL 이 임시라서
터널이 재시작되면(워치독 작동·재부팅) 기존 구독이 전부 무효가 된다. 그래서
구독마다 origin 을 같이 저장하고, 현재 origin 과 다른 것은 발송 대상에서 제외한다.
푸시 서버가 404/410 을 주면 그 자리에서 삭제한다.

## 알림 본문에 무엇을 넣지 않는가

잠금화면에 뜨는 내용이다. 명령어·파일 경로·코드를 넣지 않는다. "작업 완료" 수준의
사실만 싣고, 자세한 내용은 앱을 열어서 보게 한다.
"""

from __future__ import annotations

import json
import logging
import os
import time
from contextlib import contextmanager
from pathlib import Path

import store_lock
import vt_paths
from i18n import tr

logger = logging.getLogger(__name__)

# 알림 본문 상한 — 잠금화면에 길게 뜰 이유가 없고, 길수록 유출 표면만 넓어진다.
MAX_BODY = 120

_SUBJECT = os.environ.get("VT_PUSH_SUBJECT", "mailto:vt@localhost")


def _state_dir() -> Path:
    # P2-4(ADR-41) — 예전엔 `Path(os.environ.get("VT_STATE_DIR", "~/.vt")).expanduser()`.
    # `VT_STATE_DIR=""`은 폴백이 안 걸려 서버 CWD가 됐고 공백 패딩은 안 잘렸다. 단일 해석기로 교체한다.
    return vt_paths.state_dir()


def _subs_path() -> Path:
    return _state_dir() / "push-subs.json"


def _vapid_path() -> Path:
    return _state_dir() / "vapid.json"


def _subs_lock_path() -> Path:
    return _state_dir() / "push-subs.lock"


@contextmanager
def _locked():
    """파일 락 — add_sub/remove_sub/send 의 stale 정리가 겹쳐도 항목이 유실되지 않게
    직렬화한다 (queue_store._locked 와 동일 패턴. atomic replace 만으로는
    read-modify-write 사이에 lost update 가 난다)."""
    d = _state_dir()
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    with store_lock.exclusive(_subs_lock_path()):
        yield


def available() -> bool:
    try:
        import pywebpush  # noqa: F401
        import py_vapid    # noqa: F401
        return True
    except ImportError:
        return False


def _write_secure(path: Path, data) -> None:
    """0700 디렉토리 + 0600 파일 + atomic replace (auth._write_json_secure 와 동일)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(str(tmp), str(path))


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        logger.warning(f"{path.name} 읽기 실패({e})")
        return default


# --- VAPID 키 --------------------------------------------------------------


def get_keys() -> dict | None:
    """VAPID 키쌍. 없으면 생성한다.

    개인키를 잃어버리면 기존 구독이 전부 무효가 되므로 파일을 지우지 말 것.
    """
    if not available():
        return None
    keys = _read_json(_vapid_path(), None)
    if keys and keys.get("private") and keys.get("public"):
        return keys

    from py_vapid import Vapid01
    v = Vapid01()
    v.generate_keys()
    # application server key는 URL-safe base64 (브라우저가 그대로 쓴다)
    keys = {
        "private": v.private_pem().decode("utf-8"),
        "public": _public_key_b64(v),
        "created_at": time.time(),
    }
    _write_secure(_vapid_path(), keys)
    logger.info("VAPID 키쌍 생성 — ~/.vt/vapid.json (0600). 지우면 기존 구독이 무효화된다")
    return keys


def _public_key_b64(vapid) -> str:
    import base64
    from cryptography.hazmat.primitives import serialization
    raw = vapid.public_key.public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    return base64.urlsafe_b64encode(raw).decode("utf-8").rstrip("=")


def public_key() -> str | None:
    keys = get_keys()
    return keys["public"] if keys else None


# 서명용 Vapid 인스턴스 캐시. 발송마다 PEM을 다시 파싱할 이유가 없다.
_vapid_obj = None
_vapid_pem = None


def _vapid() -> object | None:
    """서명에 쓸 Vapid 인스턴스.

    ⚠ pywebpush 의 `vapid_private_key` 에 **PEM 원문 문자열을 넘기면 안 된다.**
    pywebpush 는 문자열을 받으면 (1) 파일 경로인지 보고 (2) 아니면
    `Vapid.from_string()`(base64 DER 기대)으로 넘긴다. PEM 본문은 둘 다 아니라서
    "Could not deserialize key data ... ASN.1 parsing error" 로 죽는다.
    실기기 테스트에서 이걸로 물렸다 — 단위 테스트는 webpush 를 모킹해서
    이 경로를 타지 않았다. 그래서 인스턴스를 직접 만들어 넘긴다.
    """
    global _vapid_obj, _vapid_pem
    keys = get_keys()
    if not keys:
        return None
    if _vapid_obj is not None and _vapid_pem == keys["private"]:
        return _vapid_obj
    from py_vapid import Vapid01
    _vapid_obj = Vapid01.from_pem(keys["private"].encode("utf-8"))
    _vapid_pem = keys["private"]
    return _vapid_obj


# --- 구독 -------------------------------------------------------------------


def list_subs() -> list[dict]:
    subs = _read_json(_subs_path(), [])
    return subs if isinstance(subs, list) else []


def add_sub(subscription: dict, origin: str = "", label: str = "") -> dict:
    ep = (subscription or {}).get("endpoint")
    if not ep:
        return {"ok": False, "error": "bad_subscription"}
    with _locked():
        subs = list_subs()
        # endpoint 기준 dedup — 같은 기기가 재구독하면 갱신이지 추가가 아니다.
        subs = [s for s in subs if s.get("subscription", {}).get("endpoint") != ep]
        subs.append({
            "subscription": subscription,
            "origin": origin,
            "label": label[:40],
            "added_at": time.time(),
        })
        _write_secure(_subs_path(), subs)
    return {"ok": True, "count": len(subs)}


def remove_sub(endpoint: str) -> dict:
    with _locked():
        subs = list_subs()
        rest = [s for s in subs if s.get("subscription", {}).get("endpoint") != endpoint]
        _write_secure(_subs_path(), rest)
    return {"ok": True, "removed": len(subs) - len(rest), "count": len(rest)}


def _current_origin() -> str:
    """지금 유효한 origin(터널 URL). 못 구하면 빈 문자열 → origin 필터를 끈다."""
    try:
        import tunnel
        st = tunnel.get_tunnel_status()
        return (st.get("url") or "").rstrip("/")
    except Exception:
        return ""


# --- 발송 -------------------------------------------------------------------


_URGENCIES = ("very-low", "low", "normal", "high")


def _delivery_options(ttl, urgency, topic) -> tuple[int, dict]:
    """(ttl, 추가 헤더). 잘못된 값은 버린다 — 푸시 서버가 헤더 하나 때문에 요청 전체를 거절하지 않게.

    ttl 기본 0은 pywebpush 기본값 그대로다: 푸시 서버가 지금 기기에 못 주면 바로 버린다(폰이 잠들어
    있으면 사라진다). 사람 답을 기다리는 알림은 호출부가 ttl을 준다. Topic은 RFC 8030: URL-safe base64
    알파벳 32자 이하 — 같은 Topic의 보관 중인 메시지를 새 것이 덮는다."""
    headers: dict = {}
    try:
        t = int(ttl) if ttl is not None else 0
    except (TypeError, ValueError):
        t = 0
    t = max(0, min(t, 28 * 24 * 3600))
    if urgency in _URGENCIES:
        headers["Urgency"] = urgency
    if isinstance(topic, str) and 0 < len(topic) <= 32 and all(
            c.isascii() and (c.isalnum() or c in "-_") for c in topic):
        headers["Topic"] = topic
    return t, headers


def send(title: str, body: str = "", url: str = "/", *, ttl: int | None = None,
         urgency: str | None = None, topic: str | None = None, tag: str | None = None) -> dict:
    """모든 유효 구독에 발송. blocking — 호출부가 to_thread 로 감싼다.

    `tag`는 기기 알림 태그(sw.js가 읽는다 — 같은 태그는 덮는다). 이름·경로를 넣지 말 것(해시만)."""
    if not available():
        return {"ok": False, "error": "unavailable", "sent": 0}
    signer = _vapid()
    if signer is None:
        return {"ok": False, "error": "no_keys", "sent": 0}

    subs = list_subs()
    if not subs:
        return {"ok": True, "sent": 0, "reason": tr("구독 없음")}

    cur = _current_origin()
    data = {
        "title": title[:MAX_BODY],
        "body": (body or "")[:MAX_BODY],
        "url": url,
    }
    if isinstance(tag, str) and tag:
        data["tag"] = tag[:64]
    payload = json.dumps(data, ensure_ascii=False)
    ttl_sec, headers = _delivery_options(ttl, urgency, topic)

    from pywebpush import WebPushException, webpush

    sent = 0
    stale: list[str] = []
    skipped = 0
    for s in subs:
        sub = s.get("subscription") or {}
        ep = sub.get("endpoint", "")
        # origin 이 바뀌었으면(터널 URL 변경) 이 구독은 더 이상 유효하지 않다.
        if cur and s.get("origin") and s["origin"] != cur:
            skipped += 1
            continue
        try:
            webpush(
                subscription_info=sub,
                data=payload,
                vapid_private_key=signer,
                # sign()이 claims 를 변형하므로 매 호출 새 dict 를 준다.
                vapid_claims={"sub": _SUBJECT},
                timeout=10,
                ttl=ttl_sec,
                headers=dict(headers) if headers else None,
            )
            sent += 1
        except WebPushException as e:
            code = getattr(e.response, "status_code", None)
            if code in (404, 410):
                stale.append(ep)          # 구독 만료 — 그 자리에서 청소
            else:
                logger.warning(f"web push 실패({code}): {e}")
        except Exception as e:
            logger.warning(f"web push 오류: {e}")

    if stale:
        with _locked():
            rest = [x for x in list_subs()
                    if x.get("subscription", {}).get("endpoint") not in stale]
            _write_secure(_subs_path(), rest)
        logger.info(f"만료된 push 구독 {len(stale)}건 정리")

    return {"ok": True, "sent": sent, "expired": len(stale), "skipped_origin": skipped}


def status() -> dict:
    subs = list_subs()
    cur = _current_origin()
    return {
        "available": available(),
        "configured": bool(get_keys()) if available() else False,
        "subscriptions": len(subs),
        "current_origin": cur,
        # origin 이 어긋난 구독 수 — UI가 "재구독 필요"를 안내할 근거
        "stale_origin": sum(1 for s in subs if cur and s.get("origin") and s["origin"] != cur),
    }
