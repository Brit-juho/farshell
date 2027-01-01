#!/usr/bin/env python3
"""메인 cloudflared 터널 감시 → 끊긴 채 회복하지 못하면 자동 재시작.

cloudflared는 프로세스가 살아 있어도(kill -0 성공) Cloudflare 엣지와의 연결을 잃고
재연결만 반복할 수 있다. `fsh status`/`_is_running`은 PID 생존만 보므로 이 상태를 못 잡는다.

판정 (우선순위 순)
1. **연결 상태** — cloudflared가 로컬에 여는 상태 주소(`Starting metrics server on
   127.0.0.1:2024x/metrics`, 메인 터널 로그에서 읽음)의 `/ready`가 주는 `readyConnections`.
   0이 `VT_TUNNEL_WATCHDOG_NOT_READY_SEC`(기본 300초) 넘게 이어지면 재시작한다. 평소의
   재연결은 몇 초 안에 끝나므로 이 정도면 일시적인 끊김과 구분된다.
2. **`Tunnel not found`** — Cloudflare가 터널을 지웠다는 뜻이다. 익명(quick) 터널이면
   기다려도 같은 주소로 돌아오지 않으므로 바로 재시작한다. 명명 터널이면 계정 쪽 터널이 지워진
   것이라 재시작해도 소용없어 기록만 남기고 재시작하지 않는다.
3. **로그 문구(대체 판정)** — 상태 주소를 못 찾거나 응답이 없을 때만, 예전처럼 짧은 시간에
   몰린 재연결 실패 문구를 센다.

4. **프로세스 없음·재시작 실패** — cloudflared가 아예 없는 상태가 60초 이어지거나 직전 재시작이
   실패했으면 다시 띄운다. 새 터널 발급이 실패하면 cloudflared가 바로 끝나 상태 주소도 실패 문구도
   남지 않아서, 위 셋만으로는 한 번 실패한 뒤 영영 다시 시도하지 않았다(2026-12-31).
   `fsh stop`은 워치독을 먼저 내리므로 여기 걸리지 않고, 접근 범위를 좁혀 띄운 서버
   (`network_mode`가 all이 아님)의 터널은 되살리지 않는다.

재시작 전에 새 터널을 만드는 주소(`api.trycloudflare.com:443`)에 닿는지 본다. 닿지 않으면
맥의 인터넷이 끊긴 것이라 재시작하지 않고 기다린다 — 그 상태에서 재시작하면 새 터널은 못
만들고 기존 주소만 버린다(기존 터널은 짧은 장애 뒤 같은 주소로 돌아온다). 재시작이 거듭되면
간격을 2분 → 4분 → … 최대 30분으로 늘린다(빠른 터널 발급 제한 보호). 끊겼던 인터넷이 돌아오면
늘어난 간격을 기다리지 않고, 직전 재시작에서 2분만 지났으면 바로 다시 시도한다.

연결은 됐는데 새 주소가 아직 게시되지 않았으면(`VT_TUNNEL_HOOK`) `fsh tunnel __publish`로 다시 맡긴다.

2026-12-03 — 예전 판정은 `control stream encountered a failure` 같은 문구만 셌는데,
cloudflared 2026.x는 그 문구를 쓰지 않아 실제 장애 로그 수백 줄 중 한 줄도 맞지 않았다.
M1·M5 터널이 몇 시간 죽어 있었다. 그래서 문구가 아니라 cloudflared가 직접 알려 주는
연결 수를 주 판정으로 삼는다.

실행: "$VT_PYTHON" server/tunnel_watchdog.py (fsh start/voice/mobile·tunnel restart가 기동)
요약: "$VT_PYTHON" server/tunnel_watchdog.py --summary  (fsh status가 읽는다)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import vt_env  # noqa: E402
import vt_paths  # noqa: E402

logger = logging.getLogger("tunnel-watchdog")

_VT_ENV = vt_env.load()


def _vt_getenv(key: str, default: str = "") -> str:
    return vt_env.getenv(key, default, file_env=_VT_ENV)


def _num(key: str, default: float, minimum: float) -> float:
    """설정 숫자. 잘못된 값은 기본값, 너무 작은 값은 하한으로 — 0초 재시작 폭주를 막는다."""
    try:
        value = float(_vt_getenv(key, str(default)))
    except ValueError:
        return default
    if value != value:  # NaN
        return default
    return max(value, minimum)


POLL_SEC = _num("VT_TUNNEL_WATCHDOG_POLL_SEC", 20, 5)
NOT_READY_SEC = _num("VT_TUNNEL_WATCHDOG_NOT_READY_SEC", 300, 60)
BACKOFF_BASE_SEC = _num("VT_TUNNEL_WATCHDOG_COOLDOWN_SEC", 120, 30)
BACKOFF_MAX_SEC = max(_num("VT_TUNNEL_WATCHDOG_BACKOFF_MAX_SEC", 1800, 60), BACKOFF_BASE_SEC)
# cloudflared가 없다고 볼 때까지. `fsh tunnel restart`가 죽이고 다시 띄우는 사이를 넘긴다.
GONE_SEC = 60.0
# 게시 안 된 주소를 다시 맡기는 간격(실패가 이어지면 두 배씩, 상한까지)
PUBLISH_RETRY_SEC = 600.0
PUBLISH_RETRY_MAX_SEC = 3600.0
# 대체 판정(상태 주소를 모를 때만): WINDOW_SEC 안에 실패 문구가 THRESHOLD회 이상
WINDOW_SEC = _num("VT_TUNNEL_WATCHDOG_WINDOW_SEC", 90, 10)
FAILURE_THRESHOLD = int(_num("VT_TUNNEL_WATCHDOG_THRESHOLD", 4, 1))
# `fsh tunnel restart`는 새 주소가 응답할 때까지 최대 약 60초 기다린 뒤 훅을 넘긴다.
# 60초 기한이면 그 대기 도중에 죽여 배경 게시(__hook-retry)를 못 넘길 수 있었다.
RESTART_TIMEOUT_SEC = 240
NET_PROBE = ("api.trycloudflare.com", 443)
NET_PROBE_TIMEOUT = 5.0
READY_TIMEOUT = 3.0

TUNNEL_LOG = vt_paths.tunnel_log()
PID_DIR = vt_paths.run_dir() / "vt-pids"
NETWORK_MODE_FILE = PID_DIR / "network_mode"
PUBLISHED_FILE = PID_DIR / "tunnel-hook-last-url"
STATE_FILE = vt_paths.run_dir() / "tunnel-watchdog.json"
# 구 `bin/vt`는 2026-09-10(b71a8637)에 지워졌는데 여기만 남아, 그 뒤로는 감지해도 재시작이
# FileNotFoundError로 실패했다.
FSH_BIN = _HERE.parent / "bin" / "fsh"

METRICS_RE = re.compile(r"Starting metrics server on (\S+?)/metrics")
QUICK_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
NOT_FOUND_RE = re.compile(r"Tunnel not found")
# 대체 판정용. 앞의 둘은 예전 cloudflared, 뒤는 2026.x의 재연결 실패 문구다.
FAILURE_RE = re.compile(
    r"control stream encountered a failure|failed to serve tunnel connection"
    r"|Failed to dial a quic connection|Serve tunnel error|Connection terminated"
)
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
_HEAD_BYTES = 256


# ── 로그 읽기 ────────────────────────────────────────────────────────────────


@dataclass
class LogInfo:
    """로그 조각에서 뽑은 사실."""

    metrics_addr: Optional[str] = None  # 마지막으로 본 상태 주소
    quick: bool = False  # 익명 터널 주소를 봤는가
    quick_url: str = ""  # 마지막으로 본 익명 터널 주소
    not_found: int = 0
    failures: int = 0


def safe_metrics_addr(addr: str) -> Optional[str]:
    """`127.0.0.1:20241` 같은 루프백 주소만 받는다. 로그 내용을 믿고 밖으로 요청하지 않는다."""
    host, sep, port = addr.rpartition(":")
    if not sep or host not in _LOOPBACK_HOSTS or not port.isdigit():
        return None
    if not 0 < int(port) < 65536:
        return None
    return addr


def parse_log(text: str) -> LogInfo:
    info = LogInfo()
    for m in METRICS_RE.finditer(text):
        addr = safe_metrics_addr(m.group(1))
        if addr:
            info.metrics_addr = addr
    urls = QUICK_URL_RE.findall(text)
    info.quick = bool(urls)
    info.quick_url = urls[-1] if urls else ""
    info.not_found = len(NOT_FOUND_RE.findall(text))
    info.failures = len(FAILURE_RE.findall(text))
    return info


class LogTail:
    """로그를 이어 읽는다. 처음엔 파일 전체에서 상태 주소·터널 종류만 읽고, 그 뒤 새 줄만 센다.

    `fsh tunnel restart`는 로그를 `: >`로 비우고 새로 쓴다(같은 inode). 크기가 줄었거나 머리
    부분이 바뀌었으면 새 터널로 보고 처음부터 다시 읽는다.
    """

    def __init__(self, path: Path):
        self.path = path
        self.offset = 0
        self.head = b""
        self.metrics_addr: Optional[str] = None
        self.quick = False
        self.quick_url = ""

    def _read_head(self) -> bytes:
        try:
            with self.path.open("rb") as f:
                return f.read(_HEAD_BYTES)
        except OSError:
            return b""

    def prime(self) -> None:
        """기동 시: 지난 일은 세지 않고 지금 터널의 사실만 익힌다."""
        self.offset = 0
        self.head = b""
        self.metrics_addr = None
        self.quick = False
        self.quick_url = ""
        self.poll()

    def poll(self) -> tuple[LogInfo, bool]:
        """(새 줄의 사실, 로그가 새로 시작됐는가)."""
        try:
            size = self.path.stat().st_size
        except OSError:
            return LogInfo(), False
        head = self._read_head()
        reset = False
        if size < self.offset or (self.head and head[: len(self.head)] != self.head):
            reset = True
            self.offset = 0
            self.head = b""  # 새 로그의 머리를 다시 잡는다 — 안 비우면 매번 "새 로그"로 보인다
            self.metrics_addr = None
            self.quick = False
            self.quick_url = ""
        if len(self.head) < _HEAD_BYTES:
            self.head = head
        if size <= self.offset:
            return LogInfo(), reset
        with self.path.open("r", errors="ignore") as f:
            f.seek(self.offset)
            text = f.read()
        self.offset = size
        info = parse_log(text)
        if info.metrics_addr:
            self.metrics_addr = info.metrics_addr
        if info.quick:
            self.quick = True
            self.quick_url = info.quick_url
        return info, reset


# ── 바깥 확인 ────────────────────────────────────────────────────────────────


def probe_ready(addr: Optional[str], timeout: float = READY_TIMEOUT) -> Optional[int]:
    """`/ready`의 readyConnections. 주소를 모르거나 응답이 없으면 None(판정 불가)."""
    if not addr or not safe_metrics_addr(addr):
        return None
    try:
        # 503도 본문에 readyConnections가 있다 — 상태 코드가 아니라 본문으로 판정한다.
        req = urllib.request.Request(f"http://{addr}/ready")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=timeout) as resp:
                body = resp.read(4096)
        except urllib.error.HTTPError as e:
            body = e.read(4096)
        n = json.loads(body.decode("utf-8", "replace")).get("readyConnections")
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            return None
        return n
    except Exception:
        return None


def network_up(target: tuple[str, int] = NET_PROBE, timeout: float = NET_PROBE_TIMEOUT) -> bool:
    """새 터널을 만들 수 있을 만큼 인터넷이 되는가(이름 풀이 + TCP 연결)."""
    try:
        with socket.create_connection(target, timeout=timeout):
            return True
    except OSError:
        return False


def tunnel_patterns(port: str, name: str, hostname: str) -> list[str]:
    """이 인스턴스의 메인 cloudflared를 찾는 pgrep 패턴. bin/fsh `_main_tunnel_pids`와 같은 기준."""
    head = r"^([^ ]*/)?cloudflared[[:space:]].*"
    out = [head + f"--url http://localhost:{port}$"]
    if name:
        if re.fullmatch(r"[A-Za-z0-9._-]+", name):
            out.append(head + "tunnel run " + name.replace(".", r"\.") + "$")
        else:
            out.append(head + "tunnel run")
    elif hostname:
        out.append(head + "tunnel run")
    return out


def tunnel_process_alive() -> Optional[bool]:
    """메인 cloudflared 프로세스가 있는가. 확인할 수 없으면 None(판정에 쓰지 않는다)."""
    port = _vt_getenv("VT_PORT", "7777") or "7777"
    if not port.isdigit():
        return None
    patterns = tunnel_patterns(port, _vt_getenv("VT_TUNNEL_NAME"), _vt_getenv("VT_TUNNEL_HOSTNAME"))
    for pattern in patterns:
        try:
            rc = subprocess.run(["pgrep", "-f", pattern], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=5).returncode
        except (OSError, subprocess.SubprocessError):
            return None
        if rc == 0:
            return True
        if rc != 1:
            return None
    return False


def tunnel_wanted(path: Path = NETWORK_MODE_FILE) -> bool:
    """공개 터널을 써야 하는 접근 범위인가. 좁힌 범위면 자동으로 다시 공개하지 않는다.

    기록이 없으면 True — `fsh voice`·`fsh tunnel restart`처럼 범위를 적지 않는 경로가 있다.
    """
    try:
        mode = path.read_text().strip()
    except FileNotFoundError:
        return True
    except (OSError, UnicodeDecodeError):
        return False
    return mode in ("", "all")


# ── 판정 ────────────────────────────────────────────────────────────────────


@dataclass
class Decision:
    action: str  # "restart" | "wait" | "none"
    reason: str = ""


@dataclass
class Watch:
    """입출력 없는 판정 상태. 시각은 호출자가 넣는다(시험에서 시계를 바꿀 수 있게)."""

    not_ready_sec: float = NOT_READY_SEC
    backoff_base: float = BACKOFF_BASE_SEC
    backoff_max: float = BACKOFF_MAX_SEC
    window_sec: float = WINDOW_SEC
    threshold: int = FAILURE_THRESHOLD

    ready: Optional[int] = None
    not_ready_since: Optional[float] = None
    not_found: bool = False
    named_missing: bool = False
    gone_since: Optional[float] = None  # cloudflared 프로세스가 없던 시점
    restart_failed: bool = False  # 직전 재시작이 실패했고 아직 연결된 적 없음
    net_was_down: bool = False
    failure_times: list = field(default_factory=list)
    attempts: int = 0  # 회복 없이 이어진 재시작 횟수
    next_allowed: float = 0.0
    last_restart: Optional[float] = None
    last_reason: str = ""

    def new_tunnel(self) -> None:
        """로그가 새로 시작됨(재시작). 이전 터널의 관찰은 버린다. 재시작 횟수·간격은 유지."""
        self.ready = None
        self.not_ready_since = None
        self.not_found = False
        self.named_missing = False
        self.gone_since = None
        self.restart_failed = False
        self.failure_times.clear()

    def observe(self, now: float, info: LogInfo, quick: bool, ready: Optional[int],
                alive: Optional[bool] = None) -> None:
        if info.not_found:
            if quick:
                self.not_found = True
            else:
                self.named_missing = True
        if info.failures:
            self.failure_times.extend([now] * info.failures)
        self.failure_times[:] = [t for t in self.failure_times if now - t <= self.window_sec]

        if alive is False and not ready:
            if self.gone_since is None:
                self.gone_since = now
        elif alive or ready:
            self.gone_since = None

        self.ready = ready
        if ready is None:
            return
        if ready > 0:
            self.not_ready_since = None
            self.not_found = False
            self.named_missing = False
            self.restart_failed = False
            self.net_was_down = False
            self.failure_times.clear()
            self.attempts = 0
            self.next_allowed = 0.0
        elif self.not_ready_since is None:
            self.not_ready_since = now

    def down_sec(self, now: float) -> Optional[float]:
        return None if self.not_ready_since is None else now - self.not_ready_since

    def wanted(self, now: float) -> str:
        """재시작이 필요한 이유(없으면 빈 문자열). 간격·인터넷 조건은 보지 않는다."""
        if self.named_missing:
            return ""  # 계정 쪽 터널이 없다 — 재시작으로 고칠 수 없다
        if self.not_found:
            return "tunnel_not_found"
        down = self.down_sec(now)
        if down is not None and down >= self.not_ready_sec:
            return "not_ready"
        if self.ready is None and len(self.failure_times) >= self.threshold:
            return "log_failures"
        if self.restart_failed:
            return "restart_failed"
        if self.gone_since is not None and now - self.gone_since >= GONE_SEC:
            return "process_gone"
        return ""

    def decide(self, now: float, net_ok: Callable[[], bool]) -> Decision:
        reason = self.wanted(now)
        if not reason:
            return Decision("none")
        if not net_ok():
            self.net_was_down = True
            return Decision("wait", "network_down")
        if self.net_was_down:
            # 늘어난 간격은 인터넷이 끊긴 동안의 실패로 생긴 것이다. 기본 간격만 지킨다.
            self.net_was_down = False
            if self.last_restart is not None:
                self.next_allowed = min(self.next_allowed, self.last_restart + self.backoff_base)
        if now < self.next_allowed:
            return Decision("wait", "backoff")
        return Decision("restart", reason)

    def restarted(self, now: float, reason: str, ok: bool = True) -> None:
        self.attempts += 1
        delay = min(self.backoff_base * (2 ** (self.attempts - 1)), self.backoff_max)
        self.next_allowed = now + delay
        self.last_restart = now
        self.last_reason = reason
        self.new_tunnel()
        self.restart_failed = not ok


@dataclass
class Publisher:
    """연결됐는데 게시 안 된 주소가 있으면 다시 맡길 때를 정한다(입출력 없음)."""

    url: str = ""
    next_try: float = 0.0
    delay: float = PUBLISH_RETRY_SEC

    def due(self, now: float, url: str, published: str, up: bool) -> bool:
        if not url or url == published:
            self.url = ""
            return False
        if url != self.url:
            # 새 주소는 `fsh tunnel restart`가 띄운 __hook-retry(약 10분)가 먼저 맡는다
            self.url, self.delay = url, PUBLISH_RETRY_SEC
            self.next_try = now + self.delay
            return False
        if not up or now < self.next_try:
            return False
        self.delay = min(self.delay * 2, PUBLISH_RETRY_MAX_SEC)
        self.next_try = now + self.delay
        return True


# ── 상태 파일 (fsh status가 읽는다) ─────────────────────────────────────────


def write_state(watch: Watch, now: float, wait: str, path: Path = STATE_FILE) -> None:
    data = {
        "pid": os.getpid(),
        "updated": now,
        "ready": watch.ready,
        "notReadySince": watch.not_ready_since,
        "namedMissing": watch.named_missing,
        "wait": wait,
        "nextAllowed": watch.next_allowed or None,
        "attempts": watch.attempts,
        "lastRestart": watch.last_restart,
        "lastReason": watch.last_reason,
    }
    try:
        fd, tmp = tempfile.mkstemp(prefix=".tunnel-watchdog.", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(data, f)
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except Exception as e:
        logger.debug(f"상태 파일 기록 실패(무시): {e}")


def read_state(path: Path = STATE_FILE) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def summary(now: Optional[float] = None, log_path: Path = TUNNEL_LOG,
            state_path: Path = STATE_FILE) -> list[str]:
    """`fsh status`용 줄들. READY <n|unknown> / DOWN <초> / WAIT <이유> / NAMED_MISSING."""
    now = time.time() if now is None else now
    tail = LogTail(log_path)
    tail.prime()
    ready = probe_ready(tail.metrics_addr, timeout=2.0)
    lines = [f"READY {ready if ready is not None else 'unknown'}"]
    if ready is not None and ready > 0:
        return lines
    st = read_state(state_path)
    if st.get("namedMissing"):
        lines.append("NAMED_MISSING")
    since = st.get("notReadySince")
    if ready == 0 and isinstance(since, (int, float)) and 0 <= now - since < 7 * 86400:
        lines.append(f"DOWN {int(now - since)}")
    wait = st.get("wait")
    if ready == 0 and wait in ("backoff", "network_down"):
        lines.append(f"WAIT {wait}")
    return lines


# ── 실행 ────────────────────────────────────────────────────────────────────


def _restart_tunnel(reason: str) -> bool:
    try:
        result = subprocess.run(
            [str(FSH_BIN), "tunnel", "restart"],
            capture_output=True, text=True, timeout=RESTART_TIMEOUT_SEC,
            # 재시작이 워치독을 또 띄우지 않게 한다(bin/fsh _tunnel_restart 참고)
            env=dict(os.environ, VT_TUNNEL_WATCHDOG_CHILD="1"),
        )
        if result.returncode == 0:
            logger.info(f"재시작 성공 ({reason})")
            return True
        logger.error(f"재시작 실패 (rc={result.returncode}): {result.stderr.strip()[-500:]}")
        return False
    except Exception as e:
        logger.error(f"재시작 중 오류: {e}")
        return False


def _published_url(path: Path = PUBLISHED_FILE) -> str:
    try:
        return path.read_text().strip()
    except (OSError, UnicodeDecodeError):
        return ""


def _republish() -> None:
    """게시를 배경 재시도에 다시 맡긴다. 게시할지는 fsh가 다시 판단한다(중복 실행·같은 주소 제외)."""
    try:
        r = subprocess.run([str(FSH_BIN), "tunnel", "__publish"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30)
        if r.returncode != 0:
            logger.warning(f"주소 게시 재시도 실패 (rc={r.returncode})")
    except Exception as e:
        logger.warning(f"주소 게시 재시도 중 오류: {e}")


_REASON_TEXT = {
    "tunnel_not_found": "Cloudflare가 터널을 지움(Tunnel not found)",
    "not_ready": "연결 없음이 기준 시간을 넘김",
    "restart_failed": "직전 재시작이 실패함",
    "process_gone": "cloudflared 프로세스가 없음",
    "log_failures": "재연결 실패 문구가 몰림(상태 주소 없음)",
}


def main() -> None:
    if not logger.handlers:
        logging.basicConfig(level=logging.INFO, format="[tunnel-watchdog] %(asctime)s %(message)s",
                            datefmt="%Y-%m-%d %H:%M:%S")
    logger.info(
        f"감시 시작 — {POLL_SEC:.0f}s 간격, 연결 없음 {NOT_READY_SEC:.0f}s 넘으면 재시작"
        f"(Tunnel not found는 즉시), 재시작 간격 {BACKOFF_BASE_SEC:.0f}s~{BACKOFF_MAX_SEC:.0f}s"
    )
    tail = LogTail(TUNNEL_LOG)
    tail.prime()
    watch = Watch()
    prev_ready_state: Optional[str] = None
    prev_wait = ""
    named_logged = False
    publisher = Publisher()
    has_hook = bool(_vt_getenv("VT_TUNNEL_HOOK")) and not _vt_getenv("VT_TUNNEL_HOSTNAME")

    while True:
        try:
            info, reset = tail.poll()
            if reset:
                logger.info("터널 로그가 새로 시작됨 — 새 터널 기준으로 다시 감시")
                watch.new_tunnel()
                named_logged = False
            now = time.time()
            ready = probe_ready(tail.metrics_addr)
            # 상태 주소가 응답하면 프로세스는 있는 것이라 찾지 않는다
            alive = True if ready is not None else tunnel_process_alive()
            watch.observe(now, info, tail.quick, ready, alive)

            state = "unknown" if ready is None else ("up" if ready > 0 else "down")
            if state != prev_ready_state:
                if state == "up":
                    logger.info(f"연결됨 (readyConnections={ready})")
                elif state == "down":
                    logger.warning("연결 없음 (readyConnections=0)")
                elif tail.metrics_addr:
                    logger.warning(f"상태 주소 응답 없음({tail.metrics_addr}) — 로그 문구로 판정")
                else:
                    logger.info("상태 주소를 아직 모름 — 로그 문구로 판정")
                prev_ready_state = state
            if watch.named_missing and not named_logged:
                logger.error("명명 터널이 Cloudflare 계정에 없음(Tunnel not found) — 재시작으로 고칠 수 "
                             "없어 재시작하지 않음. `fsh tunnel setup`으로 다시 만드세요")
                named_logged = True

            d = watch.decide(now, network_up) if tunnel_wanted() else Decision("none")
            wait = d.reason if d.action == "wait" else ""
            if wait != prev_wait:
                if wait == "network_down":
                    logger.warning("재시작 보류 — 인터넷 연결 안 됨(기존 터널이 회복하길 기다림)")
                elif wait == "backoff":
                    left = max(0, int(watch.next_allowed - now))
                    logger.warning(f"재시작 보류 — 직전 재시작 뒤 대기 중({left}s 남음)")
                prev_wait = wait
            if d.action == "restart":
                logger.warning(f"터널 재시작 — {_REASON_TEXT.get(d.reason, d.reason)}"
                               f" (연속 {watch.attempts + 1}회째)")
                ok = _restart_tunnel(d.reason)
                watch.restarted(time.time(), d.reason, ok)
                tail.prime()
                prev_ready_state = None
                prev_wait = ""
            if has_hook and publisher.due(now, tail.quick_url, _published_url(), bool(watch.ready)):
                logger.info("게시되지 않은 새 주소가 있어 다시 게시를 맡김")
                _republish()
            write_state(watch, now, wait)
            time.sleep(POLL_SEC)
        except KeyboardInterrupt:
            break
        except Exception as e:
            logger.warning(f"감시 루프 오류(무시): {e}")
            time.sleep(POLL_SEC)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="cloudflared 메인 터널 감시")
    ap.add_argument("--summary", action="store_true", help="fsh status용 요약만 출력하고 끝낸다")
    args = ap.parse_args()
    if args.summary:
        print("\n".join(summary()))
    else:
        main()
