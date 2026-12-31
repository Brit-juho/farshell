"""PTY Manager — tmux 대체 핵심 모듈.

Python pty 모듈로 세션을 생성하고, asyncio 호환 read loop로 I/O를 스트리밍한다.
읽기는 이벤트 루프의 add_reader(kqueue/macOS, epoll/Linux)로 등록한 콜백
(_on_readable) 기반이다 — 세션마다 스레드를 쓰지 않으므로 ThreadPoolExecutor
기본 상한(코어 수+4)에 걸려 세션이 많을 때(이 머신 기준 약 14개↑) read loop이
굶는 문제가 없다(S2). 실측(2026-09): 동시 PTY 25개 + 버스트 쓰기 5회씩 →
전량 정상 수신. add_reader 자체는 이 macOS/Python 조합에서 불안정하지 않았고,
유일한 실제 위험은 fd를 close()하기 전에 remove_reader()를 안 부르는 것 —
fd 번호가 재사용되면 이전 등록이 새 fd에 걸려 콜백이 영영 안 불렸다(실측
재현). 그래서 close 경로는 전부 _unregister_reader()를 close보다 먼저
호출하도록 통일했다(_on_readable의 EOF 분기, destroy_session).

[C1] 동일 세션 다중 WebSocket 접속을 위해 broadcast 패턴 사용.
     session당 콜백 하나 → 여러 subscriber에게 데이터 전달.
"""

import asyncio
import fcntl
import logging
import os
import pty
import re
import shutil
import signal
import struct
import termios
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Optional

import input_mode
import paste_prepare
from replay_filter import ReplayFilter
from i18n import tr
import tmux_paste

logger = logging.getLogger(__name__)


def _close_inherited_fds() -> None:
    """fork한 자식에서 exec 직전에 — 표준 입출력 말고는 모두 닫는다(subprocess의 close_fds와 같은 일).
    close-on-exec만 믿을 수 없다: macOS에는 pipe2가 없어 다른 스레드의 Popen이 파이프를 만들고 그 표시를 켜기 전에
    fork가 끼면 자식이 쓰기 쪽을 물려받고, 그 Popen은 이 터미널이 닫힐 때까지 끝을 기다리며 멈춘다."""
    try:
        fds = [int(n) for n in os.listdir("/dev/fd")]   # 자식에는 이 스레드뿐이라 목록이 바뀌지 않는다
    except (OSError, ValueError):
        os.closerange(3, 4096)
        return
    for fd in fds:
        if fd > 2:
            try:
                os.close(fd)
            except OSError:
                pass   # 목록을 읽느라 열었던 fd


ALLOWED_SHELLS = {"/bin/bash", "/bin/zsh", "/bin/sh", "/bin/fish", "/usr/bin/bash"}

# 클라이언트 터미널(xterm.js)이 PTY query에 자동 응답한 시퀀스를 영구 차단한다.
# 이 패턴들은 사용자가 vim 등에서 직접 입력할 일이 거의 없고, PTY stdin으로
# 흘러가면 zsh가 명령으로 인식해 `command not found: 2c0` 같은 노이즈를 낸다.
TERMINAL_AUTO_REPLY_RE = re.compile(
    rb"\x1b\[[\?>]?[\d;]*[cR]"
    rb"|\x1b\]\d{1,2};[^\x07\x1b]*(?:\x07|\x1b\\)"
)

# N27 — bracketed paste 마커. 이 사이의 바이트는 **사용자가 친 키가 아니라
# 붙여넣은 내용**이라, 키 입력 스트림 방어용 필터(위 자동응답 제거, 아래 부팅
# grace ESC 드롭)를 태우면 안 된다. 실제로 두 가지가 조용히 깨지고 있었다:
#   · 붙여넣는 텍스트 안에 `ESC[...c`/`ESC[...R`가 있으면 그 부분이 삭제됐다
#   · bracketed paste는 ESC로 시작하므로, 세션이 붙자마자 붙여넣으면 부팅
#     grace(0.5초)에 걸려 **통째로** 사라졌다
PASTE_START = b"\x1b[200~"
PASTE_END = b"\x1b[201~"


def split_paste_segments(data: bytes, in_paste: bool) -> tuple[list[tuple[bool, bytes]], bool]:
    """입력을 (붙여넣기인가, 조각) 목록으로 가른다. 순수 함수(테스트 대상).

    붙여넣기는 WS 한 프레임에 다 안 들어올 수 있으므로 **세션에 걸친 상태**
    (in_paste)를 받고 새 상태를 함께 돌려준다 — 청크 경계에서 마커가 갈라지면
    뒷조각 전체가 키 입력으로 오인된다. 마커 자체는 붙여넣기 조각에 포함해
    그대로 PTY로 흘린다(앱이 그 마커를 보고 붙여넣기임을 안다).
    """
    out: list[tuple[bool, bytes]] = []
    pos = 0
    while pos < len(data):
        if in_paste:
            end = data.find(PASTE_END, pos)
            if end == -1:
                out.append((True, data[pos:]))
                pos = len(data)
            else:
                stop = end + len(PASTE_END)
                out.append((True, data[pos:stop]))
                pos = stop
                in_paste = False
        else:
            start = data.find(PASTE_START, pos)
            if start == -1:
                out.append((False, data[pos:]))
                pos = len(data)
            else:
                if start > pos:
                    out.append((False, data[pos:start]))
                pos = start
                in_paste = True
    return [(p, b) for p, b in out if b], in_paste


# Phase 9 #6: PTY 출력의 query를 server가 직접 응답하고, 클라이언트로는 query를 안 보낸다.
# 이렇게 하면 ws 재연결 등 어떤 시점에도 client→server 자동응답 트래픽이 발생하지 않는다.
# 부팅 후 PTY_QUERY_INTERCEPT_SEC 동안만 활성 — vim/htop 등 TUI가 자체 query를 쓸 수 있어
# 영구 가로채기는 위험.
PTY_QUERY_INTERCEPT_SEC = 1.5
PTY_OUT_QUERY_REPLIES = (
    (b"\x1b[c",        b"\x1b[?6c"),                           # DA1
    (b"\x1b[0c",       b"\x1b[?6c"),
    (b"\x1b[>c",       b"\x1b[>0;1;0c"),                       # DA2
    (b"\x1b[>0c",      b"\x1b[>0;1;0c"),
    (b"\x1b]10;?\x07", b"\x1b]10;rgb:cdcd/d6d6/f4f4\x07"),     # OSC10 fg
    (b"\x1b]11;?\x07", b"\x1b]11;rgb:1e1e/1e1e/2e2e\x07"),     # OSC11 bg
)


@dataclass
class PTYSession:
    session_id: str
    pid: int  # child process pid
    fd: int  # master pty fd
    # C1: 이 PTY의 **슬레이브 tty 경로**(예: /dev/ttys012). tmux는 붙어 있는
    # 클라이언트를 tty로 식별하므로(`list-clients -F '#{client_tty}'`),
    # "이 클라이언트가 지금 이 브라우저인가"를 판별하려면 이 값이 필요하다.
    # 이게 없으면 화면 관리 UI가 남의 화면과 내 화면을 구분하지 못한다.
    tty: str = ""
    cols: int = 80
    rows: int = 24
    # [C1] broadcast: 여러 subscriber에 데이터 전달
    _subscribers: set = field(default_factory=set, repr=False)  # set[Callable[[bytes], None]]
    # P3-3(60-observability.md §1) — 예외로 떨어뜨린 구독자 누적 수 + 마지막
    # 시각. 예전엔 `dead.add(cb)` 후 조용히 집합에서 뺄 뿐 아무 데도 안 셌다.
    # 「E2E 스모크 17번째 붕괴」가 바로 이 broadcast 경로의 포화(이벤트 루프
    # 정지)였다 — 증상이 보이는 데까지 시간이 걸린 전례가 있어
    # 드롭 수를 노출하려고 센다.
    dropped_subscribers: int = 0
    last_drop_at: float = 0.0
    # S2: loop.add_reader로 등록된 상태인지 — pause/resume/destroy가 중복
    # add_reader/remove_reader를 호출하면 asyncio가 예외를 던지므로 가드용.
    _reader_registered: bool = field(default=False, repr=False)
    # add_reader/remove_reader를 건 이벤트 루프. get_running_loop()을 매번 쓰면
    # (테스트처럼) 루프가 안 도는 시점에 pause/resume/destroy를 호출할 때 깨진다 —
    # 생성 시점 루프를 붙잡아두고 그걸로만 등록/해제한다.
    _loop: Optional[asyncio.AbstractEventLoop] = field(default=None, repr=False)
    # scrollback 버퍼 — 재접속 시 이전 출력 복원.
    # maxlen(청크 수) 대신 바이트 예산으로 제한한다(_append_scrollback). 예전엔
    # maxlen=5000 × 4KB = 세션당 최대 19.5MB를 저장했지만 재접속 시 실제 전송은
    # 256KB뿐이라 78배 과다 저장 → 세션 몇 개만 열려도 수백 MB로 폭증했다.
    _scrollback: deque = field(default_factory=deque, repr=False)
    _scrollback_bytes: int = field(default=0, repr=False)  # 현재 저장 바이트 합
    # 저장 사본만 거치는 필터 — 재접속 재생 때 터미널 질의·OSC 52·BEL이 다시 실행되지
    # 않게 뺀다(server/replay_filter.py). 실시간 출력은 이 필터를 거치지 않는다.
    _replay_filter: ReplayFilter = field(default_factory=ReplayFilter, repr=False)
    # D3: 백프레셔(backpressure) 플래그 — True이면 add_reader가 등록 해제된 상태
    _paused: bool = field(default=False, repr=False)
    # pause 요청자 → 그 요청을 낸 연결(소유자). 한 연결이 큐·렌더 두 요청자를 낼 수 있다.
    _pause_requesters: dict = field(default_factory=dict, repr=False)
    # 구독 콜백 → 소유자(연결 id). 소유자 없는 구독자(None)는 스스로 흐름을 조절하지 않는다(멈추지 않는 구독자).
    _subscriber_owner: dict = field(default_factory=dict, repr=False)
    # P0 fix: PTY 시작 시각 — grace period 동안 클라이언트 자동응답(ESC 시퀀스) 차단용
    _start_monotonic: float = field(default=0.0, repr=False)
    # N27: bracketed paste가 진행 중인가 — 마커가 WS 프레임 경계에서 갈라져도
    # 뒷조각을 키 입력으로 오인하지 않게 세션에 걸쳐 들고 간다.
    _in_paste: bool = field(default=False, repr=False)
    # N25(2.1.5 1/n): 이 pane의 앱이 DECSET 2004를 켰는가. 출력 스트림에서
    # 주워 담는다 — None은 "아직 한 번도 못 봤다"(꺼짐과 다르다).
    _bracketed: Optional[bool] = field(default=None, repr=False)
    # R3: 출력 배치 버퍼 — read마다 즉시 broadcast하지 않고 짧은 창(BATCH_WINDOW_SEC)
    # 동안 모았다가 한 번에 내보낸다(2ms, 512KB).
    _out_buf: bytearray = field(default_factory=bytearray, repr=False)
    _flush_handle: Optional[asyncio.TimerHandle] = field(default=None, repr=False)
    # 입력(stdin) 쓰기 백프레셔 — fd가 non-blocking이라 큰 붙여넣기 등으로 커널
    # tty 입력 큐가 꽉 차면 os.write()가 짧게 쓰거나 EAGAIN을 낸다. 못 쓴 나머지를
    # 여기 쌓아두고 add_writer로 fd가 다시 쓰기 가능해질 때 이어서 흘려보낸다
    # (읽기 쪽 _out_buf/add_reader와 대칭되는 패턴).
    _in_buf: bytearray = field(default_factory=bytearray, repr=False)
    _writer_registered: bool = field(default=False, repr=False)


class PTYManager:
    def __init__(self):
        self._sessions: dict[str, PTYSession] = {}
        # 세션 출력을 **세션당 한 번** 보는 관찰자(session_id, data) — 출력 감시·자동 응답·프롬프트 감지.
        # 예전엔 WS 연결마다의 콜백(_on_data)에서 불러, 한 세션을 두 화면이 보면 같은 출력을 두 번
        # 먹었다(감지 CPU 두 배, 알림 요약 줄 중복, 자동 응답 창에 같은 조각이 겹침). 2026-11-26.
        self.output_observers: list[Callable[[str, bytes], None]] = []
        # SIGCHLD 핸들러는 의도적으로 등록하지 않는다 — `subprocess.run` 같은 stdlib이
        # 자체 wait를 수행하므로 process-wide reaper와 충돌해 ECHILD/returncode 깨짐을
        # 유발할 수 있다. 대신 `_on_readable`의 EOF 분기와 `destroy_session`에서 PTY 자식만
        # 명시적으로 회수한다 (TEST_REPORT.md Bug #3).

    @property
    def sessions(self) -> dict[str, PTYSession]:
        return dict(self._sessions)

    # tmux 등 허용 명령
    ALLOWED_COMMANDS = {p for p in [
        shutil.which("tmux"),
        "/opt/homebrew/bin/tmux", "/usr/bin/tmux", "/usr/local/bin/tmux",
    ] if p}

    def create_session(
        self,
        session_id: str,
        cmd: str = "",
        cmd_args: Optional[list[str]] = None,
        cols: int = 80,
        rows: int = 24,
        env: Optional[dict[str, str]] = None,
        cwd: Optional[str] = None,
    ) -> PTYSession:
        if session_id in self._sessions:
            raise ValueError(f"Session {session_id!r} already exists")

        if not cmd:
            from platform_utils import get_default_shell
            cmd = get_default_shell()

        # 새 세션 시작 디렉토리 — 지정 없으면 홈(기본). 서버 cwd(프로젝트 폴더)를
        # 물려받아 항상 프로젝트에서 열리던 문제를 막는다.
        from platform_utils import default_start_dir
        start_dir = cwd or default_start_dir()
        if cmd not in ALLOWED_SHELLS and cmd not in self.ALLOWED_COMMANDS:
            cmd = "/bin/zsh"

        if cmd_args is None:
            cmd_args = [cmd]

        child_env = os.environ.copy()
        child_env["TERM"] = "xterm-256color"
        child_env["COLORTERM"] = "truecolor"
        if env:
            child_env.update(env)

        master_fd, slave_fd = pty.openpty()
        # C1: fork 전에 읽는다 — 부모는 곧 slave_fd를 닫으므로 그 뒤엔 못 읽는다.
        try:
            slave_tty = os.ttyname(slave_fd)
        except OSError:
            slave_tty = ""

        winsize = struct.pack("HHHH", rows, cols, 0, 0)
        fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, winsize)

        child_pid = os.fork()
        if child_pid == 0:
            # --- child process ---
            os.close(master_fd)
            os.setsid()
            fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)
            os.dup2(slave_fd, 0)
            os.dup2(slave_fd, 1)
            os.dup2(slave_fd, 2)
            if slave_fd > 2:
                os.close(slave_fd)
            try:
                os.chdir(start_dir)
            except OSError:
                pass  # 시작 디렉토리 접근 불가 시 상속된 cwd 그대로
            _close_inherited_fds()
            os.execvpe(cmd, cmd_args, child_env)
        else:
            # --- parent process ---
            os.close(slave_fd)
            fd = master_fd

            session = PTYSession(
                session_id=session_id,
                pid=child_pid,
                fd=fd,
                tty=slave_tty,
                cols=cols,
                rows=rows,
                _start_monotonic=time.monotonic(),
                _loop=asyncio.get_running_loop(),
            )
            self._sessions[session_id] = session

            # S2: ThreadPoolExecutor 기반 스레드 read 대신 이벤트 루프의
            # add_reader(kqueue/epoll)로 등록 — 세션마다 스레드 하나씩 쓰지 않으므로
            # 기본 실행자 상한(ThreadPoolExecutor max_workers)에 걸려 세션 14개
            # 이상에서 read loop이 굶는 문제가 없다. (실측: 동시 PTY 25개 + 버스트
            # 쓰기 5회씩 → 전량 정상 수신, 스레드 기반이 없어 상한 자체가 사라짐.)
            os.set_blocking(fd, False)
            self._register_reader(session)
            return session

    def _register_reader(self, session: "PTYSession") -> None:
        """이 세션의 fd를 이벤트 루프에 등록 — 이미 등록돼 있으면 아무것도 안 한다
        (pause/resume/destroy가 중복 호출해도 안전)."""
        if session._reader_registered or session._loop is None:
            return
        session._loop.add_reader(session.fd, self._on_readable, session.session_id)
        session._reader_registered = True

    def _unregister_reader(self, session: "PTYSession") -> None:
        """close() 전에 반드시 먼저 호출해야 한다 — fd 번호가 재사용될 때 이전
        add_reader 등록이 새 fd에 잘못 걸려 콜백이 영영 안 불리는 문제를 막는다
        (실측 확인: remove_reader 없이 close만 하면 재사용된 fd에서 데이터가 와도
        콜백이 발화하지 않았다)."""
        if not session._reader_registered or session._loop is None:
            return
        try:
            session._loop.remove_reader(session.fd)
        except (RuntimeError, ValueError):
            pass
        session._reader_registered = False

    def resize(self, session_id: str, cols: int, rows: int) -> None:
        session = self._get(session_id)
        session.cols = cols
        session.rows = rows
        winsize = struct.pack("HHHH", rows, cols, 0, 0)
        try:
            fcntl.ioctl(session.fd, termios.TIOCSWINSZ, winsize)
            os.killpg(os.getpgid(session.pid), signal.SIGWINCH)
        except (OSError, ProcessLookupError):
            pass

    # 안전 모드 — 라인 버퍼 (Enter 입력 시 검사)
    _line_buffer: dict[str, bytes] = {}

    # PTY 시작 직후 grace period — 이 동안 ESC로 시작하는 클라이언트 입력은 무시.
    # xterm.js가 PTY의 DA1/DA2/OSC10/11 query에 자동 응답한 시퀀스가 zsh stdin에
    # 들어가 명령으로 오인되는 누수를 차단한다 (TEST_REPORT.md Bug #1).
    PTY_BOOT_GRACE_SEC = 0.5

    def paste(self, session_id: str, text: str, *, is_tmux: bool = False,
              tmux_name: str | None = None) -> None:
        """N24/N25(2.1.5 2·3/n) — 붙여넣기 전용 진입점. 클라이언트는 이제
        마커를 붙이지 않는다(`term.paste()` 호출 삭제) — 여기가 그 판단을 대신한다.

        tmux 세션은 **tmux 자신에게 위임한다**(`tmux_paste.paste_via_tmux`).
        input_mode는 안쪽 pane의 진짜 bracketed 상태를 모르지만(N25 실측:
        tmux는 attach 순간 자기 쪽 DECSET 2004를 한 번 켜고 계속 켜둔 채
        진짜 모드는 자기가 따로 관리한다), tmux의 `paste-buffer -p`는 그
        pane의 실제 화면 모드를 직접 읽어 정확히 판단한다(95번 계획서
        §1-1, tmux 소스 확인). `tmux_name`이 없으면(비정상 상태 — 세션이
        tmux라고 알려왔는데 이름이 없음) 위임을 포기하고 raw 경로로
        떨어진다 — 조용히 실패하는 것보다 낫다.
        """
        if is_tmux and tmux_name:
            ok = tmux_paste.paste_via_tmux(tmux_name, text)
            if not ok:
                raise RuntimeError(f"tmux paste-buffer 실패: {tmux_name}")
            return
        session = self._get(session_id)
        mode = input_mode.pane_input_mode(session.fd, tmux=False, bracketed=session._bracketed)
        # N26(4/n) — 정규 모드에서 어느 한 줄이 한계를 넘으면 통째로 사라진다
        # (실측). 보내기 전에 거절한다 — LineTooLong이 그대로 라우트까지
        # 올라가 클라이언트에 안내된다.
        if mode["icanon"] and mode["max_line"]:
            paste_prepare.check_canonical_line_limits(text, max_line=mode["max_line"])
        payload = paste_prepare.prepare_paste_payload(text, bracket=bool(mode["bracketed"]))
        if payload:
            self.write(session_id, payload)

    def write(self, session_id: str, data: bytes) -> None:
        session = self._get(session_id)

        # N27 — 두 필터는 **키 입력 스트림 방어용**이다. 붙여넣기 페이로드는
        # 사용자가 친 키가 아니므로 통과시킨다(그러지 않으면 붙여넣는 내용이
        # 조용히 변조되거나 통째로 사라진다).
        if data:
            segments, session._in_paste = split_paste_segments(data, session._in_paste)
            booting = time.monotonic() - session._start_monotonic < self.PTY_BOOT_GRACE_SEC
            kept = bytearray()
            for is_paste, chunk in segments:
                if is_paste:
                    kept += chunk
                    continue
                # P0 fix #1 — 영구 차단: 클라이언트가 보낸 DA/CPR/OSC 자동응답을
                # stdin에서 제거. WS 재연결/탭 전환 등 grace 윈도우 밖에서도 보호된다.
                chunk = TERMINAL_AUTO_REPLY_RE.sub(b"", chunk)
                # P0 fix #2 — 부팅 직후 추가 안전망: 다른 종류의 ESC 시퀀스도
                # 0.5s 동안 무시. 사용자 키 입력은 ESC로 시작하지 않는다.
                if chunk.startswith(b"\x1b") and booting:
                    continue
                kept += chunk
            if not kept:
                return
            data = bytes(kept)

        # 안전 모드 검사 — Enter 입력 시 누적 라인 검사
        try:
            import safe_mode
            if safe_mode.is_enabled():
                buf = self._line_buffer.get(session_id, b"") + data
                if b"\r" in buf or b"\n" in buf:
                    # 첫 개행 이전까지가 검사 대상 라인
                    line_bytes = buf.split(b"\r", 1)[0].split(b"\n", 1)[0]
                    cmd = line_bytes.decode("utf-8", errors="ignore")
                    ok, reason = safe_mode.check(cmd)
                    if not ok:
                        # 차단 메시지를 PTY 출력으로 broadcast
                        block_text = tr("[안전모드 차단] {reason}: {cmd}", reason=reason, cmd=cmd)
                        block_msg = (
                            f"\r\n\x1b[31m{block_text}\x1b[0m\r\n"
                        ).encode()
                        for cb in list(session._subscribers):
                            try:
                                cb(block_msg)
                            except Exception:
                                pass
                        # 입력 무효화 — Ctrl+C로 라인 비움
                        try:
                            os.write(session.fd, b"\x03")
                        except OSError:
                            pass
                        self._line_buffer[session_id] = b""
                        return
                    self._line_buffer[session_id] = b""
                else:
                    self._line_buffer[session_id] = buf
        except ImportError:
            pass

        self._write_raw(session, data)

    def _write_raw(self, session: "PTYSession", data: bytes) -> None:
        """os.write()는 non-blocking fd에서 요청한 바이트를 전부 쓴다고 보장하지
        않는다 — 짧게 쓰거나(반환값 < len(data)) 큐가 꽉 차면 EAGAIN을 낸다.
        예전엔 반환값/예외를 확인하지 않고 한 번만 호출해서, 큰 붙여넣기의 뒷부분이
        조용히 유실됐다(잘려서 들어간 것처럼 보임). 순서를 지키기 위해 이미 밀린
        버퍼가 있으면 새 데이터도 무조건 뒤에 이어붙이고, 비어있을 때만 즉시
        os.write를 시도한다."""
        if not data:
            return
        if session._in_buf:
            session._in_buf += data
            self._register_writer(session)
            return
        try:
            n = os.write(session.fd, data)
        except BlockingIOError:
            n = 0
        except OSError as e:
            logger.warning(f"Write failed for session {session.session_id}: {e}")
            return
        if n < len(data):
            session._in_buf += data[n:]
            self._register_writer(session)

    def _register_writer(self, session: "PTYSession") -> None:
        if session._writer_registered or session._loop is None:
            return
        session._loop.add_writer(session.fd, self._on_writable, session.session_id)
        session._writer_registered = True

    def _unregister_writer(self, session: "PTYSession") -> None:
        if not session._writer_registered or session._loop is None:
            return
        try:
            session._loop.remove_writer(session.fd)
        except (RuntimeError, ValueError):
            pass
        session._writer_registered = False

    def _on_writable(self, session_id: str) -> None:
        """add_writer가 fd를 다시 쓸 수 있게 됐을 때 호출 — 밀린 _in_buf를 마저
        흘려보낸다."""
        session = self._sessions.get(session_id)
        if session is None:
            return  # destroy_session과의 경쟁 — 이미 정리됨(remove_writer도 함께 정리됨)
        buf = session._in_buf
        if not buf:
            self._unregister_writer(session)
            return
        try:
            n = os.write(session.fd, bytes(buf))
        except BlockingIOError:
            return  # 아직 안 됨 — 다음 writable 이벤트를 기다린다
        except OSError as e:
            logger.warning(f"Write failed for session {session_id}: {e}")
            buf.clear()
            self._unregister_writer(session)
            return
        del buf[:n]
        if not buf:
            self._unregister_writer(session)

    def pause_read(self, session_id: str, requester_id, owner=None) -> None:
        """백프레셔 — 연결(owner)별 pause 요청.

        느린 연결 하나가 같은 PTY를 보는 다른 연결의 출력을 세우면 안 된다(재연결 겹침 때 반쯤
        열린 옛 소켓이 새 소켓 화면을 멈추던 결함, 2026-12). 그래서 reader를 실제로 해제하는 건
        **모든 구독 연결이 pause 중일 때**뿐이다(_update_reader). 혼자이거나 모두 느리면 지금처럼
        OS 수준 역압이 걸리고, 남들 사이에서 혼자 뒤처진 연결은 자기 큐가 차서 스스로 끊긴다
        (routes/pty.py). owner를 안 주면 requester가 곧 owner다.
        """
        session = self._sessions.get(session_id)
        if session is None:
            return
        session._pause_requesters[requester_id] = requester_id if owner is None else owner
        self._update_reader(session)

    def resume_read(self, session_id: str, requester_id) -> None:
        """해당 requester의 pause 해제 — 없는 requester를 지워도 안전하다."""
        session = self._sessions.get(session_id)
        if session is None:
            return
        session._pause_requesters.pop(requester_id, None)
        self._update_reader(session)

    def is_paused(self, session_id: str) -> bool:
        """세션 reader가 지금 해제(OS 역압) 상태인가. 없는 세션은 False."""
        session = self._sessions.get(session_id)
        return bool(session and session._paused)

    @staticmethod
    def _should_pause(session: "PTYSession") -> bool:
        requesters = session._pause_requesters
        if not requesters:
            return False
        if not session._subscribers:
            return True   # 구독자 없이 pause만 있는 경우(옛 호출부·시험) — 옛 동작 그대로
        paused_owners = set(requesters.values())
        for cb in session._subscribers:
            owner = session._subscriber_owner.get(cb)
            if owner is None or owner not in paused_owners:
                return False   # 아직 받을 수 있는 구독자가 있다 — reader를 세우지 않는다
        return True

    def _update_reader(self, session: "PTYSession") -> None:
        """pause 상태를 다시 판정해 reader 등록을 맞춘다. 해제는 add_reader 등록을 통째로
        빼는 방식이다 — 콜백이 안 불리니 os.read를 안 해서 커널 PTY 버퍼가 차고, 쓰는
        쪽(셸/tmux)이 write()에서 자연히 block된다(진짜 OS 수준 백프레셔)."""
        if self._sessions.get(session.session_id) is not session:
            return   # 이미 정리된 세션 — fd를 다시 등록하면 안 된다
        if self._should_pause(session):
            session._paused = True
            self._unregister_reader(session)
        else:
            session._paused = False
            self._register_reader(session)

    # [C1] subscriber 관리 — 여러 WS가 같은 세션 출력을 받을 수 있음
    def subscribe(self, session_id: str, callback: Callable[[bytes], None], owner=None) -> None:
        """owner: 이 구독자의 흐름 제어 주체(pause_read에 같은 값을 준다). None이면 멈추지 않는 구독자."""
        session = self._get(session_id)
        session._subscribers.add(callback)
        if owner is not None:
            session._subscriber_owner[callback] = owner
        self._update_reader(session)

    def unsubscribe(self, session_id: str, callback: Callable[[bytes], None]) -> None:
        session = self._sessions.get(session_id)
        if session:
            session._subscribers.discard(callback)
            owner = session._subscriber_owner.pop(callback, None)
            if owner is not None and owner not in session._subscriber_owner.values():
                for req in [r for r, o in session._pause_requesters.items() if o == owner]:
                    del session._pause_requesters[req]
            self._update_reader(session)

    def _on_readable(self, session_id: str) -> None:
        """S2: add_reader가 fd에 데이터가 준비될 때마다 호출하는 콜백.
        이전엔 세션마다 스레드 하나(run_in_executor)로 select+os.read를 반복해
        기본 ThreadPoolExecutor 상한(코어 수+4, 이 머신 기준 약 14)을 넘는 세션이
        생기면 나머지 세션의 read loop이 스레드를 못 배정받아 굶었다. add_reader는
        이벤트 루프(kqueue/epoll) 하나가 모든 fd를 감시하므로 세션 수에 상관없이
        전부 처리된다 — 스레드를 전혀 쓰지 않기 때문에 애초에 그 상한이 없다."""
        session = self._sessions.get(session_id)
        if session is None:
            return  # destroy_session과의 경쟁 — 이미 정리됨

        try:
            data = os.read(session.fd, 4096)
        except BlockingIOError:
            return  # 가짜 readable 알림(드묾) — 다음 콜백을 기다린다
        except OSError:
            data = b""  # EIO 등 — 자식 종료로 인한 EOF와 동일하게 취급

        # Phase 9 #6: PTY 출력의 query를 가로채 server가 직접 응답.
        # client로는 query를 안 보내므로 client→server 자동응답 트래픽 0.
        if data and time.monotonic() - session._start_monotonic < PTY_QUERY_INTERCEPT_SEC:
            for q, resp in PTY_OUT_QUERY_REPLIES:
                if q in data:
                    try:
                        os.write(session.fd, resp)
                    except OSError:
                        pass
                    data = data.replace(q, b"")
            if not data:
                return

        if not data:
            # EOF — tmux detach 등으로 프로세스 종료. 순서를 지킨다: 남은 배치 버퍼를
            # 먼저 내보내야 [process exited] 메시지가 그 앞의 출력보다 먼저 도착하는
            # 일이 없다.
            self._flush_session(session_id)
            # 좀비 방지를 위해 명시적 회수.
            try:
                os.waitpid(session.pid, os.WNOHANG)
            except ChildProcessError:
                pass
            eof_msg = b"\r\n[process exited]\r\n"
            for cb in list(session._subscribers):
                try:
                    cb(eof_msg)
                except Exception:
                    pass
            # 세션 목록에서 정리 — 안 지우면 죽은 세션이 self._sessions에 남아
            # /api/sessions가 죽은 세션까지 반환하고(=클라이언트가 죽은 터미널을
            # 생성) scrollback 버퍼가 메모리를 붙잡는다. destroy_session()으로
            # 먼저 정리된 경우엔 이미 pop돼 있어 아래 조건이 False → 무해하게 통과.
            if self._sessions.get(session_id) is session:
                self._unregister_reader(session)
                self._sessions.pop(session_id, None)
                self._line_buffer.pop(session_id, None)
                try:
                    os.close(session.fd)
                except OSError:
                    pass
            return

        # R3: 매 read마다 즉시 scrollback+broadcast 하지 않고, 짧은 창(BATCH_WINDOW_SEC)
        # 동안 모아서 한 번에 내보낸다 — 빠른 출력(build 로그 등)에서 WS 프레임 수·
        # xterm.js write() 호출 수를 줄인다. BATCH_MAX_BYTES를
        # 넘으면 창을 기다리지 않고 즉시 flush — 지연시간에 상한을 둔다.
        session._out_buf.extend(data)
        if len(session._out_buf) >= self.BATCH_MAX_BYTES:
            self._flush_session(session_id)
            return
        if session._flush_handle is None and session._loop is not None:
            session._flush_handle = session._loop.call_later(
                self.BATCH_WINDOW_SEC, self._flush_session, session_id
            )

    # 2ms/512KB. 사람이 타이핑한 에코는 2ms 정도로는 체감
    # 지연이 없고(사람 반응속도 훨씬 느림), 빌드 로그 같은 폭주 출력에서만 실제로
    # 여러 read를 하나의 WS 프레임으로 묶는 효과가 난다.
    BATCH_WINDOW_SEC = 0.002
    BATCH_MAX_BYTES = 512 * 1024

    def _flush_session(self, session_id: str) -> None:
        """배치 버퍼를 scrollback에 반영하고 구독자에게 한 번에 broadcast."""
        session = self._sessions.get(session_id)
        if session is None:
            return
        if session._flush_handle is not None:
            session._flush_handle.cancel()
            session._flush_handle = None
        if not session._out_buf:
            return
        data = bytes(session._out_buf)
        session._out_buf.clear()

        # N25 — 앱이 붙여넣기 마커를 원하는지(DECSET 2004)를 출력에서 줍는다.
        # 붙여넣기 경로(2.1.5 2/n)가 이 값을 보고 마커를 붙인다. 여기서 하는
        # 이유: 모든 출력이 반드시 한 번 지나는 유일한 지점이다.
        session._bracketed = input_mode.scan_bracketed_mode(data, session._bracketed)

        # scrollback에 저장 (바이트 예산으로 트리밍). 저장하는 건 재생해도 안전한 사본이다 —
        # 질의(DA·DSR·DECRQM …)·OSC 52·BEL을 뺀다. 날것을 저장하면 재접속마다 xterm.js가
        # 옛 질의에 다시 답하고, 그 답이 PTY 입력으로 들어가 프롬프트에 `2026;0$y` 같은
        # 글자가 쌓였다. 구독자에게는 아래에서 원본(data)을 그대로 보낸다.
        stored = session._replay_filter.feed(data)
        if stored:
            self._append_scrollback(session, stored)
        for observe in list(self.output_observers):
            try:
                observe(session_id, data)
            except Exception as e:  # noqa: BLE001 — 관찰자 하나가 화면 전송을 막지 않는다
                # 예외 타입만 남긴다 — data(터미널 출력)는 로그에 싣지 않는다.
                logger.warning(f"session {session_id}: 출력 관찰자가 {e.__class__.__name__}로 실패")
        # broadcast to all subscribers
        dead = set()
        for cb in list(session._subscribers):
            try:
                cb(data)
            except Exception as e:
                dead.add(cb)
                session.dropped_subscribers += 1
                session.last_drop_at = time.time()
                # 예외 타입만 남긴다 — data(터미널 출력)는 로그에 절대 안 싣는다.
                logger.warning(
                    f"session {session_id}: 구독자 콜백이 {e.__class__.__name__}로 끊김 "
                    f"(누적 {session.dropped_subscribers})"
                )
        if dead:
            session._subscribers -= dead
            for cb in dead:
                session._subscriber_owner.pop(cb, None)
            self._update_reader(session)

    def destroy_session(self, session_id: str) -> None:
        session = self._sessions.pop(session_id, None)
        if session is None:
            return

        # R3: 예약된 배치 flush 타이머 취소 — 안 지우면 이미 pop된 session_id로
        # _flush_session이 뒤늦게 불려 no-op하긴 하지만, 굳이 늦게 도는 타이머를
        # 남겨둘 이유가 없다.
        if session._flush_handle is not None:
            session._flush_handle.cancel()
            session._flush_handle = None

        # 세션별 보조 상태 정리 — 안 지우면 세션이 생성/삭제될 때마다 dict가 무한히 커진다.
        self._line_buffer.pop(session_id, None)

        # [C3] S2: remove_reader를 close보다 반드시 먼저 호출한다 — 순서가
        # 바뀌면 곧바로 생성될 다음 세션이 이 fd 번호를 재사용했을 때 이전
        # add_reader 등록이 새 fd에 걸려 콜백이 영영 발화하지 않는다(실측 확인).
        self._unregister_reader(session)
        self._unregister_writer(session)
        # 표준 스트림(0·1·2)은 **절대 닫지 않는다.** 진짜 PTY master fd는 항상
        # 3 이상이라 정상 경로에서는 걸릴 일이 없지만, 어떤 경로로든 fd가 1로
        # 들어오면 서버가 자기 stdout을 닫는다 — 로그가 그 자리에서 끊기고
        # 이후 write가 실패한다(2026-09-19 CI에서 실제로 그렇게 물렸다).
        if session.fd is not None and session.fd > 2:
            try:
                os.close(session.fd)
            except OSError:
                pass

        # [C2] 좀비 프로세스 방지
        pid = session.pid
        try:
            pgid = os.getpgid(pid)
        except (OSError, ProcessLookupError):
            pgid = None

        # 치명적 안전장치: create_session의 자식이 os.setsid()로 자기 프로세스
        # 그룹을 분리하기 전에 destroy가 호출되면(빠른 생성→종료 레이스), 자식은
        # 아직 부모(서버) 프로세스 그룹에 속해 있다. 이때 killpg를 하면 서버 자신의
        # 프로세스 그룹 전체에 SIGKILL을 보내 서버가 죽거나 hang한다.
        # → 자식이 자기 그룹의 리더(pgid == pid)임이 확인될 때만 그룹 kill을 하고,
        #   그 외에는 자식 프로세스만 개별 kill한다 (부모 그룹은 절대 건드리지 않음).
        own_pgid = os.getpgrp()
        # **pid 0·1과 음수는 시그널을 보내지 않는다.** POSIX에서 이 값들은
        # "그 프로세스"를 뜻하지 않는다: 0은 내 프로세스 그룹 전체, -1은
        # (권한이 닿는) 모든 프로세스, 1은 init/systemd다. 진짜 자식 pid는
        # 항상 2 이상이므로 정상 경로에서는 걸릴 일이 없고, 이 자리에서 막지
        # 않으면 잘못된 값 하나가 **머신 전체를 내린다**.
        #
        # 2026-09-19에 실제로 겪었다: 두 테스트가 가짜 세션을 `pid=1`로 만들고
        # TestClient를 썼는데, 앱 lifespan 종료가 `destroy_all()`을 부르면서
        # 여기로 내려왔다. `os.getpgid(1)`은 1이고 `1 != own_pgid`라 group kill이
        # "안전"으로 판정돼 `killpg(1, SIGKILL)`이 나갔다 — GitHub 러너 VM이
        # 그대로 죽었고(그래서 로그조차 업로드되지 않았다) 2026-09-07부터
        # server 잡이 매번 45분을 돌다 사라진 원인이 이것이었다.
        # macOS와 컨테이너에서 재현되지 않은 이유도 여기 있다: 맥은 EPERM으로
        # 튕기고, 컨테이너 안에서는 pytest 자신이 pgid 1이라 group kill 조건이
        # 성립하지 않는다(그리고 PID 1은 핸들러 없는 시그널을 무시한다).
        if pid is None or pid <= 1:
            logger.warning(f"destroy_session({session_id}): 시그널을 보내지 않는다 — pid={pid}")
            pgid = None
        else:
            group_kill_safe = pgid is not None and pgid > 1 and pgid == pid and pgid != own_pgid
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    if group_kill_safe:
                        os.killpg(pgid, sig)
                    else:
                        os.kill(pid, sig)
                except (OSError, ProcessLookupError):
                    pass

        # 백그라운드 스레드에서 blocking waitpid (이벤트 루프 블로킹 방지).
        # SIGCHLD 핸들러가 먼저 회수할 수도 있으므로 ChildProcessError는 정상 종료로 본다.
        #
        # 위와 같은 이유로 pid 0·1·음수는 여기서도 거른다 — `waitpid`에서도 그
        # 값들은 "그 자식"이 아니다(0은 내 프로세스 그룹의 아무 자식, -1은 아무
        # 자식). 자식이 없으면 ECHILD로 즉시 돌아오지만 **있으면 그 자식이 죽을
        # 때까지 이 스레드가 블록된다** — 엉뚱한 프로세스를 기다리는 셈이다.
        if pid is not None and pid > 1:
            import threading

            def _reap():
                try:
                    os.waitpid(pid, 0)  # blocking — 자식이 죽을 때까지 대기
                except ChildProcessError:
                    pass  # SIGCHLD 핸들러가 이미 회수함

            threading.Thread(target=_reap, daemon=True).start()

        logger.info(f"Session {session_id} destroyed (pid={session.pid})")

    def destroy_all(self) -> None:
        for sid in list(self._sessions):
            self.destroy_session(sid)

    # Phase 9 #7: scrollback을 마지막 N 바이트로 제한 → 모바일 재접속 트래픽 ↓.
    SCROLLBACK_MAX_BYTES = 256 * 1024
    # 실제로 저장하는 상한. 재접속 시 SCROLLBACK_MAX_BYTES만 보내므로 그 이상 저장은
    # 낭비다. 여유로 2배(512KB)까지만 보관 → 세션당 메모리 19.5MB → 최대 512KB.
    SCROLLBACK_STORE_BYTES = 512 * 1024
    # 작은 청크가 폭주해도 deque 항목 수(파이썬 객체 오버헤드)를 제한하는 안전 상한.
    SCROLLBACK_MAX_CHUNKS = 5000

    def _append_scrollback(self, session: PTYSession, data: bytes) -> None:
        """scrollback에 청크 추가 후 바이트/청크 예산 초과분을 앞(오래된)부터 버린다."""
        sb = session._scrollback
        sb.append(data)
        session._scrollback_bytes += len(data)
        while session._scrollback_bytes > self.SCROLLBACK_STORE_BYTES and len(sb) > 1:
            session._scrollback_bytes -= len(sb.popleft())
        while len(sb) > self.SCROLLBACK_MAX_CHUNKS:
            session._scrollback_bytes -= len(sb.popleft())

    def get_scrollback(self, session_id: str) -> list[bytes]:
        """재접속 시 이전 출력을 전송하기 위한 scrollback 데이터 반환.

        용량 제한: 합쳐서 SCROLLBACK_MAX_BYTES (256KB)를 넘으면 뒤(최근)부터 잘라
        반환한다. 단일 `bytes`가 아닌 list[bytes] 시그니처는 호환을 위해 유지.
        """
        session = self._get(session_id)
        chunks = list(session._scrollback)
        total = sum(len(c) for c in chunks)
        if total <= self.SCROLLBACK_MAX_BYTES:
            return chunks
        # 뒤에서부터 누적해 SCROLLBACK_MAX_BYTES 안에 들어오는 만큼만
        out: list[bytes] = []
        size = 0
        for c in reversed(chunks):
            if size + len(c) > self.SCROLLBACK_MAX_BYTES:
                # 마지막 chunk를 잘라 정확히 맞춘다
                remain = self.SCROLLBACK_MAX_BYTES - size
                if remain > 0:
                    out.append(c[-remain:])
                break
            out.append(c)
            size += len(c)
        return list(reversed(out))

    # 재접속 재생을 보내는 WS 프레임 하나의 크기. 저장 조각(PTY read 한 번 = 수십~수천 바이트)을
    # 하나씩 보내면 256KB가 프레임 수천 개가 되고, 송신 큐(400칸) 여유에 맞춰 앞(오래된 쪽)이 잘렸다.
    # 바이트로 합쳐 64KB씩 자르면 최대 4프레임이다. 경계가 UTF-8·제어 시퀀스 중간이어도 괜찮다 —
    # 저장 조각의 경계도 원래 임의였고, xterm.js 파서는 write 사이에 상태를 이어 간다.
    REPLAY_FRAME_BYTES = 64 * 1024

    def get_replay_frames(self, session_id: str) -> list[bytes]:
        """재접속 재생본(get_scrollback, 최대 SCROLLBACK_MAX_BYTES)을 REPLAY_FRAME_BYTES 덩어리로."""
        data = b"".join(self.get_scrollback(session_id))
        step = self.REPLAY_FRAME_BYTES
        return [data[i:i + step] for i in range(0, len(data), step)]

    def _get(self, session_id: str) -> PTYSession:
        try:
            return self._sessions[session_id]
        except KeyError:
            raise ValueError(f"Session {session_id!r} not found")
