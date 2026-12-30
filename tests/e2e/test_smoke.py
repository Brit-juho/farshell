"""E1 — 실브라우저 스모크. 정적 검사가 원리상 못 보는 것만 본다.

## 왜 이 파일이 다시 생겼나

2026-09-08에 `test_e2e.py`를 통째로 지웠다. 13개 중 7개가 ADR-7로 폐지된 그리드
뷰(`#grid-toggle`)를 검사하고 있었고, playwright 미설치 + 실서버 필요로 어디서도
안 돌아서 아무도 그 사실을 몰랐다. "테스트가 있다"는 거짓 안심감만 주고 있었다.

그런데 브라우저 없이 못 잡는 버그가 실재한다. 같은 날 rail 세션 카드의
`.card-preview`가 카드 밖으로 **1008px** 삐져나와 패널과 터미널 위를 덮고 있는 걸
발견했다 — `.vt-card`(flex-direction:column)와 `.vt-rail-session-row`
(align-items:center)를 동시에 갖는 바람에 자식이 stretch되지 않고 max-content 폭을
가진 것이다. 이건 **캐스케이드가 실제로 합성된 결과**라서, 토큰 값을 계산하는
`frontend/tests/tokens-contrast.test.js`로는 원리상 못 본다.

## 그래서 여기서 보는 것 / 안 보는 것

본다: 레이아웃 봉쇄(자식이 부모 밖으로 나가는가), 반응형 구간별 표시/숨김,
스킨 전환이 실제 계산값에 반영되는가, 색 단독이 아닌 상태 표시가 실제로 그려지는가.

안 본다: 색 대비(숫자 계산이 더 빠르고 정확하다 — tokens-contrast.test.js),
비즈니스 로직(pytest), 모듈 배선(jsdom 테스트). **중복은 일부러 피한다** — 느린
테스트가 빠른 테스트로 되는 걸 또 하면 유지비만 는다.

## 실행

    pip install --require-hashes -r locks/core.txt -r locks/dev.txt && playwright install chromium
    pytest tests/e2e -v

playwright나 브라우저가 없으면 **전체 skip**한다. 옛 파일이 "안 도는데 있는 척"
했던 게 문제였지 skip 자체가 문제는 아니다 — 다만 CI에서는 실제로 설치해 돌린다
(.github/workflows/ci.yml의 e2e 잡).

**`pytest`를 그냥 치면 이 파일은 안 돈다** — pytest.ini의 testpaths가
`server/tests`라서다. 일부러 그렇게 뒀다: playwright 동기 API를 같은 프로세스에
올리면 asyncio를 쓰는 기존 테스트 15건이 RuntimeError로 깨진다(실측). 자세한 건
같은 디렉토리의 conftest.py 주석 참고.

`VT_E2E_URL`을 주면 이미 떠 있는 서버에 붙는다(그때는 `VT_E2E_TOKEN`(기계 토큰)과 `VT_E2E_PASSWORD`(로그인 비밀번호)도 같이).
안 주면 이 파일이 **격리된 서버를 직접 띄운다** — 실 사용자의 워크스페이스·tmux
소켓·인증 토큰을 절대 건드리지 않기 위해서다(아래 `_isolated_env` 주석 참고).
"""

from __future__ import annotations

import os
import re
import secrets
import socket
import json
import subprocess
import urllib.request
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api", reason="playwright 미설치 — pip install --require-hashes -r locks/core.txt -r locks/dev.txt")

from playwright.sync_api import Error as PlaywrightError  # noqa: E402
from playwright.sync_api import expect  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]

# 격리 서버가 쓴 tmux 소켓을 뒷정리하려고 server/ 의 공용 헬퍼를 쓴다.
# pytest.ini의 `pythonpath = server` 로 이미 경로에 있지만, 이 파일은 경로를
# 명시해서 돌리는 일이 많아(`pytest tests/e2e`) 여기서 한 번 더 보장한다.
if str(ROOT / "server") not in sys.path:
    sys.path.insert(0, str(ROOT / "server"))
import tmux_sockets  # noqa: E402

# 반응형 3구간 — frontend/js/layout/breakpoints.js와 같은 경계값.
COMPACT = {"width": 390, "height": 780}
REGULAR = {"width": 900, "height": 800}
WIDE = {"width": 1440, "height": 900}

SKINS = ["farshell", "macos", "catppuccin", "windows", "vscode", "notepad", "warp", "linear", "vercel"]  # frontend/js/theme.js VT_SKINS와 같다


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# 브라우저는 사람처럼 **비밀번호로 로그인**해서 세션 쿠키를 받는다. 기계 토큰(VT_AUTH_TOKEN)은
# 웹앱에서 더 이상 통하지 않는다(`?token=`은 주소창에서 지워지고 서버도 거절한다 — docs/ref/auth.md).
# 토큰은 테스트 코드가 서버를 직접 부를 때(Authorization 헤더)만 쓴다. 격리 서버 전용 값이다.
E2E_PASSWORD = "e2e-smoke-password"


def _password_hash() -> str:
    from auth.password import hash_password
    return hash_password(E2E_PASSWORD)


def _login(ctx, base: str) -> None:
    """컨텍스트에 세션 쿠키를 심는다 — `ctx.request`는 컨텍스트의 쿠키 저장소를 같이 쓴다.
    외부 서버(VT_E2E_URL)는 VT_E2E_PASSWORD로 로그인한다."""
    password = os.environ.get("VT_E2E_PASSWORD", E2E_PASSWORD)
    r = ctx.request.post(f"{base}/api/auth", data={"token": password})
    assert r.ok, f"e2e 로그인 실패: {r.status} {r.text()[:200]}"


def _isolated_env(port: int, token: str, tmp: Path) -> dict:
    """실 사용자 상태와 완전히 분리된 서버 환경.

    세 개를 **같이** 줘야 한다. 하나라도 빠지면 이 테스트가 사용자의 실제 상태를
    건드린다:

      VT_AUTH_TOKEN     안 주면 서버가 ~/.vt.env의 토큰을 상속해, 테스트가 모르는
                        값으로 인증이 걸려 401이 난다.
      VT_WORKSPACE_PATH 안 주면 사용자의 실제 workspace.json에 테스트가 만든
                        레이아웃·설정이 저장된다.
      VT_TMUX_SOCKET    안 주면 사용자의 `-L fsh` 소켓을 그대로 본다 — 진짜 작업
                        세션이 목록에 뜨고, 조작하면 실제로 영향을 준다.
      VT_STATE_DIR      안 주면 **`~/.vt/` 그 자체**에 쓴다. 서버 모듈 20여 개가
                        이 값을 읽는다(기기 설정·기기 목록·스니펫·큐·파일·푸시
                        구독·스크롤백·MCP). 2026-09-19에 실제로 겪었다: 이
                        스위트가 `~/.vt/device-settings/local.json`을 만들고
                        레일 폭·dock 탭을 거기 써 넣었다. 같은 실수가
                        `~/.vt/groups.json`에서 한 번 더 있었다(2026-09-18).

    VT_NETWORK_MODE=localhost로 두는 건 테스트 서버가 LAN에 노출되지 않게 하기
    위해서다. 짧게 뜨는 서버라도 인증 토큰이 프로세스 목록에 보이는 창은 안 만든다.
    """
    env = dict(os.environ)
    # 일반 세션의 셸이 사용자의 실제 ~/.zshrc·.zprofile을 읽지 않게 한다. HOME은 그대로 두되 ZDOTDIR만 빈 폴더로 돌린다.
    # (실 rc를 읽으면 프롬프트가 8~16초 뒤에 떠서, 직전에 입력한 명령이 셸 준비 전에 들어가 시험이 흔들렸다.)
    # 빈 .zshrc는 zsh 첫 실행 안내(zsh-newuser-install)가 뜨지 않게 하려는 것이다.
    zdot = tmp / "zdotdir"
    zdot.mkdir(exist_ok=True)
    (zdot / ".zshrc").touch()
    env["ZDOTDIR"] = str(zdot)
    # 상속을 확실히 끊는다 — ~/.vt.env가 아니라 여기서 준 값만 쓰게 한다.
    for k in list(env):
        if k.startswith("VT_"):
            del env[k]
    env.update(
        VT_PORT=str(port),
        VT_AUTH_TOKEN=token,
        VT_AUTH_PASSWORD_HASH=_password_hash(),
        # 서명키가 없으면 로그인 쿠키가 기계 토큰 그대로가 되어 「사람 세션」으로 인정되지 않는다
        # (승인함 같은 사람 전용 조회가 403). 실제 설치처럼 서명키를 둔다.
        VT_AUTH_SESSION_KEY=secrets.token_hex(32),   # 서버 하나의 수명 동안만 쓰는 임시 값
        # 화면 언어는 서버가 OS 로캘로 정한다(docs/ref/i18n.md). 이 스위트의 단언은 한국어 화면을 전제하는데
        # CI 러너는 LANG=C.UTF-8이라 영어로 떴고, 탭·라벨 선택자가 전부 빗나갔다. 로캘과 무관하게 고정한다.
        VT_LANG="ko",
        VT_WORKSPACE_PATH=str(tmp / "workspace.json"),
        VT_TMUX_SOCKET=_tmux_socket(port),
        VT_NETWORK_MODE="localhost",
        # 사용량은 이 서버의 격리 프로필만 읽게 한다. 기본(auto)은 HOME이 진짜라 `~/.codex/auth.json`·clauth 피드를 읽어
        # 실계정으로 사용량 조회를 보낸다(HUD에 진짜 codex 사용률이 뜬 것으로 확인됨).
        VT_USAGE_PROVIDER="native",
        # native 모드도 기본 계정(~/.codex)을 읽는다(usage/system_accounts) — 없는 폴더로 돌려 실계정 조회를 막는다.
        # 기본 Claude 계정 카드는 ~/.claude/settings.json의 statusLine을 **읽기만** 한다(쓰기는 승격된 POST뿐, 이 스위트는 안 부른다).
        VT_CODEX_HOME=str(tmp / "no-codex-home"),
        # Codex app-server 사용량 소스도 끈다 — 켜 두면 Codex 프로필이 생길 때 `codex app-server`를 띄운다(지금 e2e는 안 만들지만 방어).
        VT_USAGE_APPSERVER="0",
        VT_STATE_DIR=str(tmp / "state"),      # ~/.vt/ 대신 여기에 쓰게
        VT_CONFIG=str(tmp / "no-such.env"),   # ~/.vt.env를 읽지 않게
        # dock 소스컨트롤 탭이 볼 저장소를 이 저장소 자신으로 고정한다. 기본값
        # (~/GitHub)은 CI에 없고 로컬에선 사람마다 달라 결과가 흔들린다. 열람은
        # 읽기 전용이고 경계도 여기로 좁아진다.
        # 둘째 경계는 뷰어 시험 파일(큰 파일·CP949·긴 한 줄 — `_make_viewer_files`)을 두는 임시 폴더다.
        VT_BROWSE_ROOTS=f"{ROOT}:{tmp / 'browse'}" + (f":{_trash_dir()}" if _trash_dir() else ""),
        # 쓰기(파일 개편 단계 8)는 시험 파일 폴더에만 — 기본값(= 열람 경계)이면 이 저장소 자신도 쓰기 경계가 된다.
        VT_WRITE_ROOTS=f"{tmp / 'browse'}" + (f":{_trash_dir()}" if _trash_dir() else ""),
        # Linux 휴지통(freedesktop)은 XDG_DATA_HOME을 따른다 — 사용자의 진짜 휴지통에 넣지 않게.
        XDG_DATA_HOME=str(tmp / "xdg"),
        PYTHONUNBUFFERED="1",
    )
    return env


def _trash_dir():
    """휴지통 시험 파일을 둘 폴더. macOS는 HOME을 바꿔도 시동 볼륨 파일이 사용자의 진짜 ~/.Trash로 간다
    (NSFileManager가 HOME을 보지 않는다) — 그래서 **다른 볼륨**(디스크 이미지)의 폴더를 `VT_E2E_TRASH_DIR`로
    줄 때만 그 시험을 돌린다. 그 볼륨의 휴지통은 `<볼륨>/.Trashes/<uid>`다. Linux는 XDG_DATA_HOME으로 격리한다."""
    v = os.environ.get("VT_E2E_TRASH_DIR", "").strip()
    return v or None


def _tmux_socket(port: int) -> str:
    """이 격리 서버가 쓸 전용 tmux 소켓 이름 — 이름을 만드는 유일한 곳."""
    return f"fsh-e2e-{port}"


def _read_log(path, tail: int = 4000) -> str:
    """서버 로그 꼬리 — 실패 메시지에 붙인다(파이프를 안 쓰므로 파일에서 읽는다)."""
    try:
        return path.read_text(errors="replace")[-tail:]
    except OSError:
        return "(로그 없음)"


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    """(base_url, token). VT_E2E_URL이 있으면 그걸 쓰고, 없으면 직접 띄운다."""
    external = os.environ.get("VT_E2E_URL")
    if external:
        yield external.rstrip("/"), os.environ.get("VT_E2E_TOKEN", "")
        return

    global _LOCAL_STATE_DIR
    tmp = tmp_path_factory.mktemp("e2e")
    _LOCAL_STATE_DIR = tmp / "state"
    global _BROWSE_DIR
    _BROWSE_DIR = _make_viewer_files(tmp / "browse")
    port = _free_port()
    token = "e2e-smoke-token"
    # ⚠ 서버 로그는 **파일로** 받는다. 예전엔 stdout=PIPE였는데 그 파이프를 읽는
    # 쪽이 아무도 없었다 — 액세스 로그가 쌓여 파이프 버퍼(64KB)가 차는 순간
    # 서버의 write(2)가 영원히 블록되고, 그게 asyncio 이벤트 루프를 통째로
    # 멈춰 세운다. 그때부터 **모든 요청이 응답 없이 타임아웃**이라 17번째쯤부터
    # 스위트 전체가 무너졌다(2026-09-14, 멈춘 서버의 스택을 떠서 확인:
    # uvloop → task_step → _io_FileIO_write → write). 테스트가 오래 돌수록
    # 로그가 쌓이니 "왜 뒤쪽만 깨지나"도 이걸로 설명된다.
    log_path = tmp / "server.log"
    log_file = open(log_path, "w")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ROOT / "server"),
        env=_isolated_env(port, token, tmp),
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            if proc.poll() is not None:
                pytest.fail(f"서버가 뜨기 전에 죽었다:\n{_read_log(log_path)}")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            pytest.fail("서버 기동 30초 타임아웃")
        yield base, token
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log_file.close()
        # 격리 서버가 띄운 tmux 서버는 **서버 프로세스를 죽여도 남는다** — 별도
        # 프로세스라서 부모를 따라 내려가지 않는다. 여기서 죽이지 않으면 tmux
        # 서버가 계속 돌고, 죽이더라도 소켓 파일은 /tmp/tmux-<uid>/ 에 쌓인다.
        tmux_sockets.kill_server(_tmux_socket(port))


@pytest.fixture(scope="session")
def _pw():
    """playwright 드라이버 하나(세션 스코프) — `browser`·`isolated_page`가
    같이 쓴다. `sync_playwright()`를 두 번 중첩해 열면(각 픽스처가 따로
    `with sync_playwright()`를 부르면) 드라이버 하나로 처리하도록 되어 있는
    동기 API가 충돌한다(실측: isolated_page 픽스처를 `with sync_playwright()`
    로 따로 열었더니 그 즉시 setup 단계에서 에러가 났다) — 그래서 드라이버는
    세션에 하나만 두고, 그 위에서 브라우저만 따로 띄운다."""
    with sync_playwright() as p:
        yield p


# 공유 Chromium 프로세스는 컨텍스트를 오래 순환하면 열화된다(`isolated_page`
# 픽스처 주석의 그 현상). 일정 개수마다 프로세스를 새로 띄워 **메모리 증가를
# 묶어둔다** — 기동이 1초 미만이라 스위트 전체로도 값싸다.
#
# ⚠ 정직하게 적어둔다: 이걸로 **17번째 테스트부터 스위트가 멈추는 문제는 안
# 고쳐졌다**(2026-09-13 실측 — 브라우저를 새로 띄워도, 좀비 프로세스를 전부
# 정리한 깨끗한 머신에서도 같은 자리에서 멈춘다). 개별·소그룹 실행은 28건
# 전부 통과하므로 원인은 "누적된 무언가"이고, 그게 서버인지 드라이버인지는
# 아직 못 갈랐다. 이 상수는 그 조사 중에 넣은 것이고, 되돌릴 이유가 없어
# 남긴다 — 다음 조사자가 여기서부터 이어가면 된다.
CONTEXTS_PER_BROWSER = 10


class _BrowserPool:
    """N개 컨텍스트마다 프로세스를 갈아 끼우는 얇은 래퍼.

    갈아 끼울 때 옛 프로세스에 열린 컨텍스트가 남아 있으면 바로 닫지 않는다 — `page`를 쥔 채 폰 컨텍스트를 하나 더
    여는 시험이 한도에 걸리면 자기 `page`가 도중에 닫혔다(TargetClosedError, 시험 개수에 따라 걸리는 시험이 달라진다)."""

    def __init__(self, pw):
        self._pw = pw
        self._b = None
        self._old = []   # 한도를 채웠지만 아직 쓰는 컨텍스트가 있는 프로세스
        self._used = 0

    def new_context(self, **kw):
        if self._b is None or self._used >= CONTEXTS_PER_BROWSER:
            if self._b is not None:
                self._old.append(self._b)
                self._b = None
            busy = [b for b in self._old if b.contexts]
            for b in self._old:
                if b not in busy:
                    self._quit(b)
            self._old = busy
            self._b = self._pw.chromium.launch()
            self._used = 0
        self._used += 1
        return self._b.new_context(**kw)

    @staticmethod
    def _quit(b):
        try:
            b.close()
        except Exception:  # 이미 죽었을 수 있다 — 정리 실패가 결과를 덮으면 안 된다
            pass

    def _close(self):
        for b in [*self._old, *([self._b] if self._b is not None else [])]:
            self._quit(b)
        self._old, self._b = [], None


@pytest.fixture(scope="session")
def browser(_pw):
    try:
        _pw.chromium.launch().close()   # 설치 여부만 먼저 확인한다
    except PlaywrightError as e:
        pytest.skip(f"chromium 없음 — `playwright install chromium` 필요 ({e})")
    pool = _BrowserPool(_pw)
    yield pool
    pool._close()


# 레이아웃 실패는 로그만으로 재구성하기 어려워서 실패 시 화면을 남긴다 —
# CI가 /tmp/e2e-*.png를 아티팩트로 올린다. `stash_failed`를 세우는 훅은
# conftest.py에 있다(테스트 모듈 안의 훅은 pytest가 수집하지 않는다).
# 2026-09-21 — **저장된 배치를 매 테스트 앞에서 지운다.**
#
# `f09535f`(세션 0개에서도 레이아웃 복원)부터 이 스위트의 배치가 실제로
# 저장된다. 그런데 서버는 세션 스코프로 한 벌뿐이라, 앞 테스트가 만든
# 패널·뷰어 pane이 **다음 테스트의 시작 화면**으로 복원된다. 그러면
# `layout/panes.js`가 `body.vt-has-viewer-pane`을 켜 온보딩을 숨기고,
# 온보딩을 전제하는 테스트들이 줄줄이 무너진다(실측: 6건).
#
# 브라우저 저장소(컨텍스트마다 새로 생긴다)만으로는 부족하다 — 정본은
# 서버의 workspace.json이다. 둘 다 비운다.
#
# 원래 `page` 픽스처 안의 지역 클로저였다 — `isolated_page`도 **같은 서버**를
# 공유하면서 이 초기화를 빼먹고 있었다. 그쪽 테스트(splitActivePane +
# createSession으로 그룹을 만드는 것들)가 만드는 split은 `removeSession()`
# 정리로 세션만 지워질 뿐 트리 구조(빈 leaf 2개)는 그대로 남아 **다음
# isolated_page 테스트가 그 유령 split 위에서 시작**했다(실측: 새 세션 2개만
# 만들었는데 pane이 3개였다). 모듈 최상위로 뽑아 두 픽스처가 함께 쓴다.
# 이 스위트가 직접 띄운 격리 서버의 상태 폴더(`VT_STATE_DIR`). 외부 서버(VT_E2E_URL)를 쓰면 None — 거기는 파일을 못 건드린다.
_LOCAL_STATE_DIR: Path | None = None
# 뷰어 시험 파일 폴더(격리 서버의 둘째 열람 경계). 외부 서버면 None — 그 시험들은 건너뛴다.
_BROWSE_DIR: Path | None = None


def _make_viewer_files(d: Path) -> Path:
    """파일 개편 단계 3·4의 뷰어 시험 파일. 내용은 합성이다(계약 7 — 실제 코드·경로를 쓰지 않는다)."""
    d.mkdir(parents=True, exist_ok=True)
    # 6MB, 64바이트 줄 — 앞 4MB만 열리고 「더 보기」가 붙는다.
    row = "{:08d} " + "x" * 54 + "\n"
    (d / "big.log").write_text("".join(row.format(i) for i in range(6 * 16384)))
    (d / "rows.txt").write_text("".join(f"row {i:04d}\n" for i in range(1, 1001)))
    (d / "k949.txt").write_bytes(("안녕하세요 뷰어 시험\n" * 20).encode("cp949"))
    (d / "mixed.txt").write_bytes(b"a\r\nb\nc\r\n")
    # 1.5MB 한 줄(minified 모양) — 첫 구간이 line_truncated, 다음 구간이 같은 줄을 잇는다.
    (d / "long.min.js").write_text("".join(f"var a{i}=function(b){{return b+{i % 97}}};" for i in range(60000))[: 1536 * 1024])
    # 단계 7 — 미리보기·다운로드. 마크다운에는 XSS 시도를 넣는다(원문 HTML·javascript: 링크·onerror·외부 이미지).
    import shutil
    (d / "pics").mkdir(exist_ok=True)
    shutil.copy(ROOT / "frontend" / "icon-192.png", d / "pics" / "icon.png")
    (d / "notes.md").write_text(
        "# 미리보기 시험\n\n"
        "<script>window.__vtXss = 1</script>\n\n"
        "<img src=x onerror=\"window.__vtXss = 2\">\n\n"
        "[js](javascript:window.__vtXss=3) [ok](https://example.com/) [아래](#끝)\n\n"
        "![local](pics/icon.png) ![ext](https://example.com/track.png)\n\n"
        "- [x] 됨\n- [ ] 안 됨\n\n| a | b |\n|---|--:|\n| x | 1 |\n\n## 끝\n"
    )
    (d / "evil.svg").write_text(
        "<svg xmlns='http://www.w3.org/2000/svg' width='40' height='40' onload='window.__vtXss = 4'>"
        "<script>window.__vtXss = 5; document.title = 'pwned'</script><rect width='40' height='40' fill='red'/></svg>"
    )
    (d / "table.csv").write_text("name,count\n" + "".join(f"row{i},{i}\n" for i in range(5000)))
    (d / "doc.pdf").write_bytes(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<</JS(app.alert(1))>>endobj\ntrailer<<>>\n%%EOF\n")
    (d / "clip.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + bytes(range(256)) * 64)
    (d / "보고서 1.txt").write_text("다운로드 시험 내용\n")
    (d / "edit.txt").write_text("alpha\nbeta\n")          # 단계 8 — 편집·저장
    return d


def _viewer_file(name: str) -> str:
    if _BROWSE_DIR is None:
        pytest.skip("외부 서버(VT_E2E_URL)에서는 뷰어 시험 파일을 만들 수 없다")
    return str(_BROWSE_DIR / name)


def _api(base: str, token: str, method: str, path: str, payload=None):
    # 브라우저 컨텍스트가 **닫힌 뒤에도** 불러야 하므로(page 픽스처의 teardown)
    # `ctx.request`를 쓰지 않는다 — 컨텍스트와 수명을 같이하기 때문이다.
    req = urllib.request.Request(
        f"{base}{path}",
        data=None if payload is None else json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read() or b"null")


def _reset_saved_layout(base: str, token: str) -> None:
    """앞 테스트가 서버에 남긴 **화면 상태**를 비운다 — 테스트 순서에 결과가 달라지지 않게.

    남는 곳이 셋이다. 예전엔 첫째만 지워서 전체 스위트가 5건씩 **늘 같은 자리에서** 깨졌다(2026-11-03 확인 —
    단독으로 돌리면 통과하고 전체로 돌리면 실패하는 순서 의존이었다):
      1. `/api/workspace` 의 `ui.layout`   — 옛 단일 배치 키.
      2. `/api/workspace` 의 `ui.layouts`  — **화면별** 배치(프런트가 지금 쓰는 키). 이게 안 지워지면 다음 테스트가
         앞 테스트가 만든 패널 칸을 복원해 온보딩·레일 시트를 가린다. 키를 `None`으로 보내야 지워진다.
      3. 기기 설정(`state/device-settings/*.json`) — dock 탭·접힘·폭, 레일 폭 등. 이 값이 남으면 「dock은 wide에서
         접힘이 기본」이 깨지고, `_open_dock`은 이미 열린 탭을 다시 눌러 닫는다. 서버가 파일에서 읽으므로 컨텍스트를
         닫은 뒤 지우면 된다(API에는 삭제가 없다).
    """
    try:
        try:
            cur = _api(base, token, "GET", "/api/workspace") or {}
            ui = (cur.get("data") or cur).get("ui") or {}
            stale = {k: None for k in (ui.get("layouts") or {})}
        except Exception:
            stale = {}
        _api(base, token, "PUT", "/api/workspace", {"ui": {"layout": None, **({"layouts": stale} if stale else {})}})
    except Exception:
        pass   # 정리 실패가 테스트 결과를 덮으면 안 된다
    if _LOCAL_STATE_DIR is not None:
        for f in (_LOCAL_STATE_DIR / "device-settings").glob("*.json"):
            try:
                f.unlink()
            except OSError:
                pass


@pytest.fixture
def page(browser, server, request):
    base, token = server
    ctx = browser.new_context(viewport=WIDE)
    _login(ctx, base)
    _reset_saved_layout(base, token)
    # ⚠ **첫 문서에서만** 지운다. init 스크립트는 `page.reload()`에서도 다시
    # 도는데, 배치 복원을 검사하는 테스트는 localStorage에 스냅샷을 심고
    # 새로고침하는 방식이다 — 매번 지우면 그 전제를 지워 버린다(실측으로 그
    # 테스트 하나가 깨졌다). sessionStorage는 같은 탭의 새로고침을 건너뛰고
    # 컨텍스트가 바뀌면 함께 비므로 "테스트마다 한 번"이 정확히 된다.
    ctx.add_init_script(
        "try {"
        "  if (!sessionStorage.getItem('__vtE2eLayoutCleared')) {"
        "    sessionStorage.setItem('__vtE2eLayoutCleared', '1');"
        "    localStorage.removeItem('vt-layout-v1');"
        "  }"
        "} catch (e) {}"
    )
    pg = ctx.new_page()
    errors: list[str] = []
    bad_responses: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    # 콘솔의 "Failed to load resource: … 401"에는 **URL이 없다.** 어떤 요청이
    # 실패했는지 모르면 그 줄을 무시할지 말지 판단할 수 없어서(2026-09-19에
    # 실제로 겪었다) 응답을 따로 모은다.
    pg.on(
        "response",
        lambda r: bad_responses.append(f"{r.request.method} {r.url} → {r.status}")
        if r.status >= 400 else None,
    )
    _boot(pg, f"{base}/")
    pg.console_errors = errors  # 개별 테스트가 필요하면 본다
    pg.bad_responses = bad_responses
    yield pg
    if getattr(request.node, "stash_failed", False):
        safe = "".join(c if c.isalnum() else "_" for c in request.node.name)[:80]
        try:
            pg.screenshot(path=f"/tmp/e2e-{safe}.png", full_page=True)
        except Exception:  # 스크린샷 실패가 테스트 결과를 덮으면 안 된다
            pass
    # ⚠ **컨텍스트를 닫은 뒤 한 번 더 지운다.** 레이아웃 저장은 400ms 디바운스
    # 뒤 fire-and-forget PUT이라, 앞 테스트의 저장이 **다음 테스트의 초기화보다
    # 늦게** 서버에 닿을 수 있다(실측: 같은 스위트를 연달아 돌리면 5건이
    # 들쭉날쭉 깨졌다 — 온보딩을 기다리는데 복원된 패널 칸이 그걸 숨긴다).
    # 컨텍스트를 먼저 닫아 더 이상 저장이 나가지 않게 한 뒤 지우면 그 창이 닫힌다.
    ctx.close()
    _reset_saved_layout(base, token)


# 이 파일의 나머지 테스트는 전부 세션 스코프 `browser`(Chromium 프로세스 하나)를
# 공유한다 — 컨텍스트만 테스트마다 새로 열고 닫는다. 실측으로 확인한 문제: 실제
# PTY를 만들어 xterm을 **진짜로 렌더링**하는 테스트(WebGL 사용)가 그 공유
# 프로세스 안에서 20여 개 컨텍스트를 거친 뒤에 돌면, 서버는 멀쩡한데(격리된
# 스크립트로 같은 순서를 재현해도 매번 즉시 끝난다) 브라우저 쪽 응답만 느려져
# `wait_for_selector`가 타임아웃되고, 그 여파로 파일 뒤쪽 테스트까지 연쇄로
# 깨졌다 — headless Chromium의 소프트웨어 WebGL 렌더러가 컨텍스트를 오래
# 순환하며 누적 열화되는 것으로 보인다(콘솔에 "GPU stall due to ReadPixels"
# 경고가 반복 찍힌다). 그래서 실제 터미널을 렌더링하는 테스트만 **자기 전용
# 브라우저 프로세스**를 새로 띄운다 — 공유 프로세스의 컨텍스트 수와 무관해진다.
@pytest.fixture
def isolated_page(_pw, server):
    base, token = server
    try:
        b = _pw.chromium.launch()
    except PlaywrightError as e:
        pytest.skip(f"chromium 없음 — `playwright install chromium` 필요 ({e})")
    # `page` 픽스처와 같은 이유로 같은 초기화가 필요하다 — 이 스위트의 서버는
    # 세션 스코프로 한 벌이라, 이 테스트들이 만드는 세션·split도 같은
    # workspace.json을 공유한다. `removeSession()`(테스트 cleanup)은 세션만
    # 지우고 split 구조(빈 leaf들)는 남기므로, 리셋 없이는 다음 isolated_page
    # 테스트가 유령 split 위에서 시작한다.
    _reset_saved_layout(base, token)
    ctx = b.new_context(viewport=WIDE)
    _login(ctx, base)
    pg = ctx.new_page()
    _boot(pg, f"{base}/")
    yield pg
    ctx.close()
    b.close()
    _reset_saved_layout(base, token)


def _boot(pg, url: str) -> None:
    """부팅이 **끝날 때까지** 기다린다.

    정적 마크업(예전 `#vt-rail`)이 보이는 걸 기다리면 안 된다 — 그런 요소는
    요소는 있고 리스너는 아직 없는 창이 있다. 실제로 그 창에 클릭이 들어가
    아무 일도 안 일어났다. sleep으로 덮으면 CI에서 플레이키해지므로
    `main.js`가 세우는 완료 마커를 본다.
    """
    pg.goto(url, wait_until="load")
    pg.wait_for_function(
        "() => document.documentElement.dataset.appBooted === 'true'"
        " || document.documentElement.dataset.appBootFailed === 'true'",
        timeout=20000,
    )
    failed = pg.evaluate("() => document.documentElement.dataset.appBootFailed === 'true'")
    assert not failed, "앱 부팅이 실패했다 (main.js의 bootApp 예외)"
    # `appBooted`는 배선 끝이고 bootApp()의 fetch는 아직 돌고 있을 수 있다. 그 사이에
    # 테스트가 새로고침하면 진행 중인 부팅이 끊긴다(ADR-45가 찾은 경쟁) — 끝까지 기다린다.
    pg.wait_for_function("() => document.documentElement.dataset.appReady === 'true'", timeout=20000)


def _dock_tab(pg, label: str):
    """활동 막대의 활동 버튼 하나(2026-11 작업대 — 옛 dock 탭 줄이 활동 막대로 옮겨 갔다).
    버튼은 **아이콘만** 그려서 텍스트가 없다 — 이름은 aria-label·툴팁에 있다."""
    return pg.locator(f'#vt-activitybar [role="tab"][aria-label^="{label}"]').first


def _open_dock(pg, label: str) -> None:
    """도구 활동을 사이드바에 연다 — **이미 그 활동이 펼쳐져 있으면 클릭하지 않는다.**
    펼친 활동 재클릭은 접기라서, 앞 테스트가 남긴 상태(사이드바는 활동·접힘을
    기기 설정에 저장한다) 위에서 무조건 클릭하면 닫아버린다. 활성 표시(.active)는
    「지금 활동이고 사이드바가 보인다」일 때만 붙는다.

    선택자를 `:has-text()`로 쓰지 않는 이유: 그건 playwright 전용 문법이라
    `page.evaluate` 안의 querySelector에서는 SyntaxError가 난다(실측). 클릭은
    locator로, 상태 확인은 textContent 비교로 나눠 쓴다.

    **탭이 active가 된 것과 패널이 뜬 것은 다르다.** 탭 활성은 동기(시그널)지만
    패널 본체는 지연 청크(panels.js)라 네트워크를 한 번 갔다 온다. 2.1.6 전에는
    app.js가 panels.js를 정적 import해서(=지연이 지연이 아니었다) 클릭 직후
    항상 이미 로드돼 있었고, 그래서 이 함수가 패널을 안 기다려도 통과했다.
    청크가 진짜로 지연되자 그 의존이 드러났다 — 여기서 같이 기다린다.
    """
    pg.wait_for_selector('#vt-activitybar [role="tab"]', timeout=10000)
    is_active = (
        "(label) => [...document.querySelectorAll('#vt-activitybar [role=tab]')]"
        ".some((t) => (t.getAttribute('aria-label') || '').startsWith(label) && t.classList.contains('active'))"
    )
    if not pg.evaluate(is_active, label):
        _dock_tab(pg, label).click()
    pg.wait_for_function(is_active, arg=label, timeout=5000)
    # 지연 청크가 도착해 패널이 dock 본문에 붙을 때까지. 무엇이 붙는지는
    # 호출한 테스트가 검사한다 — 여기서는 "뭔가 하나 떴다"까지만 본다.
    pg.wait_for_function(
        "() => !!document.querySelector('#vt-dock .vt-dock-body > *')", timeout=10000
    )


# ── 부팅 ──────────────────────────────────────────────────────────────────

# 예전에는 레거시 `?token=` 링크의 쿠키 교환(`POST /api/auth` 401)이 매번 한 번 찍혀 그것만 면제했다.
# 이제 스위트는 비밀번호로 로그인해 들어가므로(`_login`) 면제할 응답이 없다 — 4xx/5xx는 전부 실패다.


def test_페이지가_JS_에러_없이_뜬다(page):
    page.wait_for_timeout(1200)
    # 서버가 인증을 요구하는 401/403은 없어야 하고, 모듈 평가 에러도 없어야 한다.
    unexpected = list(page.bad_responses)
    assert unexpected == [], "예상 밖 실패 응답:\n  " + "\n  ".join(unexpected)
    fatal = [
        e for e in page.console_errors
        if "favicon" not in e.lower()
        # URL이 없는 줄이라 문구로 거른다 — 어떤 요청이 실패했는지는 바로 위
        # bad_responses 단언이 이미 확인했다.
        and "Failed to load resource" not in e
    ]
    assert fatal == [], "콘솔 에러:\n  " + "\n  ".join(fatal)


def test_세션이_없으면_온보딩이_보인다(page):
    # CI에는 tmux 세션이 없다. 그 상태에서 빈 화면이 아니라 안내가 떠야 한다.
    page.wait_for_selector(".vt-onboarding", timeout=10000)
    assert page.locator(".vt-onboarding").is_visible()


def test_세션이_없어도_패널_전용_배치를_복원하고_다음_변경을_저장한다(page):
    """N4 후속 — 세션 복원 분기를 하나도 타지 않아도 layout 복원은 끝나야 한다.

    이 호출이 빠지면 패널 칸은 새로고침과 함께 사라지고, persist의 저장 가드도
    영원히 닫힌다. 실제 Chromium에서 부팅 순서·지연 패널 마운트·400ms 저장
    디바운스까지 한 번에 확인한다.
    """
    page.evaluate(
        """() => localStorage.setItem('vt-layout-v1', JSON.stringify({
          v: 4, savedAt: Date.now(), activeTab: 'panel-tab',
          active: 'panel-pane',
          tree: { t:'leaf', id:'panel-pane', session:null, kind:'panel', panel:'queue' },
          tabs: [{
            id:'panel-tab', worktreeId:null, hostId:'local', label:null,
            active:'panel-pane',
            tree:{ t:'leaf', id:'panel-pane', session:null, kind:'panel', panel:'queue' }
          }]
        }))"""
    )
    page.reload(wait_until="load")
    page.wait_for_function("() => document.documentElement.dataset.appBooted === 'true'")
    page.wait_for_selector(".vt-pane-panel-root", state="visible", timeout=15000)

    assert page.locator(".vt-onboarding").is_hidden()
    assert page.evaluate("() => document.body.classList.contains('vt-has-viewer-pane')")

    page.evaluate("() => window.openPanelPane('files')")
    page.wait_for_function(
        """() => {
          const s = JSON.parse(localStorage.getItem('vt-layout-v1') || 'null');
          return s?.tree?.kind === 'panel' && s.tree.panel === 'files';
        }""",
        timeout=5000,
    )


# ── 레이아웃 봉쇄 — 2026-09-08 버그의 클래스 ──────────────────────────────
#
# 그날의 버그: rail 세션 카드의 `.card-preview`가 카드 밖으로 1008px 삐져나왔다.
# `.vt-card`(flex-direction:column)와 `.vt-rail-session-row`(align-items:center)를
# 한 요소가 동시에 가져, 컬럼 flex의 자식이 stretch되지 않고 max-content 폭을
# 가진 것이다.
#
# 이걸 그대로 재현하려면 **웹 세션이 있어야 한다** — rail은 `allSessions()`(웹
# 세션 스토어)를 `web_session_id`로 tmux 목록과 조인해서 카드를 만들기 때문에,
# `/api/tmux/sessions`만 스텁해도 "열려 있는 세션이 없습니다"가 뜬다. CI에는
# tmux도 세션도 없다.
#
# 그래서 둘로 나눈다:
#   1) 그 클래스 조합을 실제 패널 안에 넣고 봉쇄를 확인 (아래)
#   2) CI에서 실제로 열리는 표면들에 대한 일반 봉쇄 검사 (그 아래)
# 1은 정밀하지만 마크업을 테스트가 들고 있고, 2는 데이터 없이도 같은 **종류**의
# 버그를 잡는다. 둘 다 있어야 한다.

# 레일 칸(shell/SessionNode.tsx 가지 그래프 칸)이 쓰는 클래스 조합. 이게 바뀌면 아래 테스트가
# 엉뚱한 걸 검사하게 되므로 번들에서 실제로 확인한다 — 레일은 지연 청크
# (shell.js)에 있으므로 app.js가 아니라 그 파일을 본다.
_CARD_CLASSES = ["vt-rg-row", "vt-rg-node", "vt-rg-name", "vt-rg-sm-t", "vt-rg-detail", "vt-rg-more"]


def test_레일_행_클래스_조합이_아직_코드에_있다(page, server):
    """아래 봉쇄 테스트가 검사하는 마크업이 실제 코드와 안 어긋나는지 본다.

    테스트가 마크업을 들고 있으면 코드가 바뀔 때 조용히 무의미해진다 — 이 저장소가
    이미 겪은 실패다(폐지된 #grid-toggle을 검사하던 옛 E2E). 최소한의 결합 확인.
    """
    base, _ = server
    bundle = page.request.get(f"{base}/static/dist/shell.js").text()
    missing = [c for c in _CARD_CLASSES if c not in bundle]
    assert missing == [], f"번들에 없는 클래스: {missing} — 테스트 마크업이 낡았다"


def test_레일_행_레이아웃이_행_안에_갇힌다(page):
    """긴 브랜치명·긴 상태 문장이 레일 행 밖으로 나가지 않는가.

    N36이 48px 아이콘 레일을 252px 워크트리 레일로 대체하면서, 봉쇄가 깨질 수
    있는 자리도 세션 카드에서 이 행으로 옮겨갔다(이름 + 상태 문장 두 줄 모두
    ellipsis에 의존한다). CI에는 세션이 없으므로 같은 클래스 조합을 직접 넣어
    캐스케이드가 합성된 결과만 본다 — 옛 세션 카드 테스트와 같은 방식이다.
    """
    page.wait_for_selector("#vt-wgrail .vt-wgrail-body", timeout=10000)
    overflow = page.evaluate(
        """() => {
          const list = document.querySelector('#vt-wgrail .vt-wgrail-body');
          const row = document.createElement('div');
          // 세션 로직 점검 단계 5 — 펼친 레일 칸은 가지 그래프 칸(SessionNode.tsx `.vt-rg-row.vt-rg-node`)이다. 긴 이름·긴 브랜치·
          // 큰 변경량을 다 실어도 ⋯ 버튼(.vt-rg-more)이 칸 안 같은 자리에 남아야 한다(이름이 줄어든다).
          row.className = 'vt-rg-row vt-rg-node is-waiting';
          row.innerHTML = `
            <div class="vt-rg-gut"><svg class="vt-rg-ln"></svg><span class="vt-rg-mark"><span class="vt-rg-ring"></span><span class="vt-rg-agent"><svg width="11" height="11"></svg></span></span></div>
            <div class="vt-rg-body">
              <div class="vt-rg-a">
                <span class="vt-rg-name">feat/very-long-branch-name-that-never-wraps-anywhere-at-all-and-keeps-going</span>
                <span class="vt-srow-share"><span><svg width="12" height="12"></svg></span><span class="vt-srow-share-nick">a-very-long-share-nickname</span></span>
                <button type="button" class="vt-srow-kids"><span>위임 보고 12/20</span></button>
                <span class="vt-rg-sp"></span>
                <span class="vt-rg-tm c-waiting">59분</span>
                <button type="button" class="vt-icon-btn sm vt-rg-more"><svg width="16" height="16"></svg></button>
              </div>
              <div class="vt-rg-b">
                <span class="vt-rg-sm" data-tone="waiting"><span class="vt-rg-sm-t">승인 요청</span><span class="vt-rg-detail">mcp__very_long_server_name__very_long_tool_name/with/a/long/path</span></span>
                <span class="vt-srow-screens">다른 화면 12</span>
                <span class="vt-rg-diff"><span class="vt-diff-add">+14200</span><span class="vt-diff-del">−3800</span></span>
              </div>
            </div>`;
          list.appendChild(row);
          const c = row.getBoundingClientRect();
          const bad = [];
          for (const child of row.querySelectorAll('*')) {
            const r = child.getBoundingClientRect();
            if (r.width === 0 && r.height === 0) continue;
            if (r.left < c.left - 1 || r.right > c.right + 1) {
              bad.push(`${child.className}: ${Math.round(r.left)}~${Math.round(r.right)} (행 ${Math.round(c.left)}~${Math.round(c.right)})`);
            }
          }
          row.remove();
          return bad;
        }"""
    )
    assert overflow == [], "행 밖으로 넘친 자식:\n  " + "\n  ".join(overflow)


def test_열린_표면의_내용이_그_표면을_넘지_않는다(page):
    """CI에서 실제로 열리는 표면들에 대한 일반 봉쇄 검사.

    데이터가 없어도 되고, 새 UI가 생겨도 선택자만 늘리면 된다. 세션 카드처럼
    특정 조합을 못 집는 대신 같은 **종류**의 실패를 넓게 잡는다.
    """
    _open_dock(page, "큐")
    page.wait_for_timeout(300)
    bad = page.evaluate(
        """() => {
          const surfaces = ['#vt-workbench', '#vt-activitybar', '#vt-side', '#vt-dock', '.vt-onboarding', '#topbar'];
          const out = [];
          for (const sel of surfaces) {
            const host = document.querySelector(sel);
            if (!host || host.offsetParent === null) continue;
            const h = host.getBoundingClientRect();
            for (const child of host.querySelectorAll('*')) {
              const r = child.getBoundingClientRect();
              if (r.width === 0 && r.height === 0) continue;
              const cs = getComputedStyle(child);
              if (cs.position === 'fixed' || cs.position === 'absolute') continue;  // 의도적 탈출
              if (r.right > h.right + 1 || r.left < h.left - 1) {
                out.push(`${sel} > ${child.className || child.tagName}: ${Math.round(r.left)}~${Math.round(r.right)} (표면 ${Math.round(h.left)}~${Math.round(h.right)})`);
              }
            }
          }
          return out;
        }"""
    )
    assert bad == [], "표면 밖으로 넘친 요소:\n  " + "\n  ".join(bad)


@pytest.mark.parametrize("viewport", [COMPACT, REGULAR, WIDE], ids=["compact", "regular", "wide"])
def test_가로_스크롤이_생기지_않는다(page, viewport):
    """body가 가로로 스크롤되면 모바일에서 화면이 밀린다 — 반응형이 깨진 신호."""
    page.set_viewport_size(viewport)
    page.wait_for_timeout(400)
    over = page.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert over <= 1, f"가로 넘침 {over}px (뷰포트 {viewport['width']}px)"


# ── 반응형 구간 ───────────────────────────────────────────────────────────

def test_작업대는_compact에서_숨고_그_위에서_보인다(page):
    """티어 표(DESIGN.md §3): compact는 작업대(활동 막대·사이드바)가 없다(하단 내비가
    자리를 쓴다), regular부터 활동 막대가 보이고 세션 활동이면 레일(펼침 또는 48px 띠)이 보인다."""
    page.set_viewport_size(COMPACT)
    page.wait_for_timeout(300)
    assert not page.locator("#vt-workbench").is_visible(), "compact에서는 하단 내비가 대신한다"
    assert not page.locator("#vt-wgrail").is_visible(), "compact에서는 팔레트·바텀시트가 대신한다"

    page.set_viewport_size(REGULAR)
    page.wait_for_timeout(300)
    assert page.locator("#vt-activitybar").is_visible()
    assert page.locator("#vt-wgrail").is_visible()
    assert not page.locator("#vt-dock").is_visible(), "세션 활동에서 dock 본문은 hidden이다"


# ── 스킨 ──────────────────────────────────────────────────────────────────

def test_스킨이_실제_계산값에_반영된다(page):
    """data-skin만 바뀌고 색은 안 바뀌는 상태(스타일시트 누락 등)를 잡는다."""
    bars = {}
    for skin in SKINS:
        page.evaluate("(s) => document.documentElement.setAttribute('data-skin', s)", skin)
        bars[skin] = page.evaluate(
            "() => getComputedStyle(document.documentElement).getPropertyValue('--bar').trim()"
        )
    assert all(bars.values()), f"--bar가 비었다: {bars}"
    assert len(set(bars.values())) == len(SKINS), f"스킨별 --bar가 안 갈린다: {bars}"


def test_테마_칩이_서로_다른_색을_보인다(page):
    """T9 회귀 방지 — 칩 색을 인라인 style에서 토큰 상수로 옮겼다.

    `--color-acc`는 현재 스킨 것만 알려주므로, 칩이 그걸 쓰면 전부 같은
    색이 된다. 정적 검사(인라인 style이 없는가)만으로는 이 실패를 못 본다.
    """
    # 2026-09-19 — 칩은 레일 플라이아웃에서 **설정 패널 「모양」**으로 이식됐다
    # (플라이아웃 자체가 없어지면서 네 기능이 도달 불가능해졌던 그 이송).
    # 열지 않으면 DOM에 아예 없으므로 먼저 연다.
    # 액션(`settings.show`)은 지연 청크(panels/settings-lazy.js)가 등록하므로
    # 로드 전에는 `getAction`이 undefined다 — 실제 버튼을 눌러 그 청크까지
    # 받아오게 한다(제목 막대의 FarShell 메뉴 → 설정, `_open_dock`과 같은 이유).
    page.wait_for_selector(".vt-mb-menu", timeout=10000)
    page.locator(".vt-mb-menu").click()
    # 메뉴 항목의 접근 이름에는 단축키 글자(`Ctrl+,`)가 붙는다 — exact 일치가 아니라 앞부분으로 고른다.
    # 「상태 막대 설정」은 `^설정`에 걸리지 않는다.
    page.get_by_role("menuitem", name=re.compile(r"^설정")).click()
    # 설정은 섹션 하나만 그린다(기본 「터미널」) — 「모양」으로 옮겨야 칩이 생긴다.
    page.wait_for_selector("#vt-settings .vt-set-navitem", timeout=15000)
    page.locator("#vt-settings .vt-set-navitem", has_text="모양").first.click()
    page.wait_for_selector("#vt-settings .theme-chip .dot", timeout=10000)
    colors = page.eval_on_selector_all(
        "#vt-settings .theme-chip .dot",
        "els => els.map(e => getComputedStyle(e).backgroundColor)",
    )
    assert len(colors) == len(SKINS), f"칩 개수가 {len(colors)}개"
    assert len(set(colors)) == len(SKINS), f"칩 색이 안 갈린다: {colors}"


def test_설정_정보_및_진단의_캐시_지우기_단추가_확인_대화상자를_띄운다(page):
    """폰에는 FarShell 메뉴가 없어 설정 › 정보 및 진단 › 앱 파일에도 「캐시 지우기」를 둔다.
    단추는 기존 `app.clear-cache` 액션을 부른다 — 여기서는 확인 대화상자가 뜨는 것까지만 보고 취소로 끝낸다
    (실제로 지우는 단계는 frontend/tests/app-session.test.js)."""
    page.wait_for_selector(".vt-mb-menu", timeout=10000)
    page.locator(".vt-mb-menu").click()
    page.get_by_role("menuitem", name=re.compile(r"^설정")).click()
    page.wait_for_selector("#vt-settings .vt-set-navitem", timeout=15000)
    page.locator("#vt-settings .vt-set-navitem", has_text="정보 및 진단").first.click()
    btn = page.locator("#vt-settings .vt-set-clearcache")
    btn.wait_for(timeout=10000)
    assert btn.inner_text().strip() == "캐시 지우기"
    btn.click()
    dlg = page.locator(".vt-dialog", has_text="저장된 앱 파일(캐시)을 지우고 새로고침할까요?")
    dlg.wait_for(timeout=10000)
    dlg.locator(".vt-dialog-cancel").click()
    dlg.wait_for(state="detached", timeout=5000)


# ── 상태 표시가 색 단독이 아닌가 ──────────────────────────────────────────

# 옛 `test_레일_상태막대가_색_단독이_아니고_실제로_그려진다`는 지웠다 — 행 왼쪽 3px 상태 막대(`.vt-srow-mark`,
# `.vt-wgrail-bar`)가 상태 아이콘(`.vt-srow-state`, 색+모양, 읽지 않음은 둘레 링)으로 대체돼 검사할 대상이
# 없다(RailRow.tsx 머리말). 색 단독이 아닌지는 아이콘 모양 쪽이라 jsdom 시험(frontend/tests)이 본다.


def test_레일에서_연_시트가_온보딩_위에_뜬다(page):
    """2026-09-20 — 같은 회귀의 네 번째 자리, 이번엔 **쌓임 맥락** 쪽이다.

    `.vt-sidepanel`은 `position:fixed; z-index:70`이라 자기 안에 쌓임 맥락을
    만든다. 저장소 시트가 레일 JSX 안에 있던 동안에는 그 백드롭의
    `z-index:600`이 레일 밖으로 나가지 못해, 루트 맥락의 `.vt-onboarding`
    (z:500)이 시트를 통째로 덮었다 — 시트는 **보이는데** 클릭이 온보딩으로
    갔다(실측: 카드 중앙의 최상위 요소가 `DIV#onboarding`). z-index를 올려도
    안 풀린다. `Portal`로 body에 붙이는 것이 해법이고, 이 테스트는 그 상태를
    숫자가 아니라 **히트 테스트**로 고정한다 — CSS 값만 보면 600 > 500이라
    통과해 버린다.
    """
    page.wait_for_function(
        "() => document.documentElement.dataset.appBooted === 'true'", timeout=20000)
    page.wait_for_selector(".vt-onboarding", state="visible", timeout=10000)
    # 로그인 게이트의 스피너는 z-index 700이라 **온보딩보다도 위**다. 그게 아직
    # 떠 있는 동안 히트 테스트를 하면 이 테스트가 재려는 것(시트 vs 온보딩)이
    # 아니라 스피너를 잰다 — 실제로 한 번 그렇게 깨졌다. 걷힐 때까지 기다린다.
    page.wait_for_function(
        "() => { const s = document.getElementById('login-spinner');"
        "        return !s || s.offsetParent === null; }", timeout=15000)
    # 브리지는 레일 컴포넌트가 마운트될 때 만들어진다(Rail.tsx) — 레일은 지연 청크라 온보딩이 보인 뒤에야 올 수 있다.
    # 이걸 기다리지 않으면 단독으로는 통과하고 브라우저가 오래 돈 전체 실행에서만 깨진다(2026-11-03 확인).
    page.wait_for_function("() => typeof window.vtOpenWorktreeDialog === 'function'", timeout=15000)
    page.evaluate("() => window.vtOpenWorktreeDialog()")
    page.wait_for_selector(".vt-wtd-backdrop .vt-viewer-card", timeout=10000)
    got = page.evaluate(
        """() => {
          const bd = document.querySelector('.vt-wtd-backdrop');
          const card = bd.querySelector('.vt-viewer-card');
          const r = card.getBoundingClientRect();
          const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          return {
            inRail: document.getElementById('vt-wgrail').contains(bd),
            hitInSheet: !!(hit && bd.contains(hit)),
            hit: hit ? (hit.tagName + '.' + (hit.className || '')) : null,
          };
        }"""
    )
    assert got["inRail"] is False, "시트가 레일 안에 있으면 쌓임 맥락에 갇힌다"
    assert got["hitInSheet"], f"시트 중앙이 다른 것에 덮였다: {got}"


def test_온보딩이_레일과_dock을_덮지_않는다(page):
    """L4에서 한 번 잡았던 회귀의 재발 방지. `.vt-onboarding`은 position:fixed +
    z-index:500이라 body의 padding(레일·dock 자리)을 안 따라간다 — 세션이 0개인
    흔한 상태(부팅 직후·마지막 탭을 닫은 직후)에서 두 표면이 통째로 온보딩 밑에
    깔려 **클릭이 안 먹는다**. 렌더 여부가 아니라 실제 히트 테스트로 본다."""
    page.set_viewport_size(WIDE)
    page.wait_for_selector(".vt-onboarding", timeout=10000)
    page.wait_for_timeout(300)
    hit = page.evaluate(
        """() => {
          const top = (x, y) => document.elementFromPoint(x, y)?.closest('#vt-wgrail, #vt-activitybar, .vt-onboarding')?.id || 'onboarding';
          const rail = document.getElementById('vt-wgrail').getBoundingClientRect();
          const bar = document.getElementById('vt-activitybar').getBoundingClientRect();
          return {
            rail: top(rail.left + rail.width / 2, 400),
            bar: top(bar.left + bar.width / 2, 100),
          };
        }"""
    )
    assert hit["rail"] == "vt-wgrail", f"온보딩이 레일을 덮었다: {hit}"
    assert hit["bar"] == "vt-activitybar", f"온보딩이 활동 막대를 덮었다: {hit}"


def test_온보딩이_모바일_하단_내비를_덮지_않는다(page):
    """N38 — 데스크톱 레일·dock에서 두 번 났던 것과 같은 회귀가 모바일 하단
    내비 52px에서도 그대로 재현됐다(z-index 100 vs onboarding의 500). 부팅
    직후(세션 0개)에 하단 내비 버튼을 실제로 누를 수 있는지 본다.

    2026-09-20 — **상단 바(`#vt-mnav-top`)가 없어졌다.** 모바일 탐색 개편
    (`71cf429`)이 그 24px 상태 요약 줄을 걷어내고 「대기 N」 배지를 하단 내비의
    「작업」 버튼 안으로 옮겼다. 이 테스트는 그 뒤로 없는 요소를 잡으려다
    `getBoundingClientRect` of null로 죽고 있었다 — 화면이 바뀌었는데 같이
    안 고쳐진 것이지, 회귀가 아니다. 남은 불변식(하단 내비)만 본다.
    """
    page.set_viewport_size(COMPACT)
    # compact의 기본 탭은 **작업(플릿 홈)**이고, 그게 떠 있는 동안에는 온보딩을
    # 숨긴다(60-mobile-hud.css: z-index 500이 플릿 슬롯 90을 덮어 호스트
    # 스위처가 클릭을 못 받던 결함). 이 테스트가 보려는 상태 ―「온보딩이 떠
    # 있고, 그게 내비를 덮지 않는가」― 는 **터미널 탭**에서 재현된다.
    page.click('#vt-mnav-bottom .vt-mnav-btn[data-mnav="terminal"]')
    page.wait_for_selector(".vt-onboarding", state="visible", timeout=10000)
    page.wait_for_timeout(300)
    hit = page.evaluate(
        """() => {
          const bottom = document.getElementById('vt-mnav-bottom').getBoundingClientRect();
          const at = (x, y) => document.elementFromPoint(x, y)?.closest('#vt-mnav-bottom, .vt-onboarding')?.id || 'onboarding';
          const ob = document.querySelector('.vt-onboarding').getBoundingClientRect();
          return {
            obBottom: Math.round(ob.bottom),
            navTop: Math.round(bottom.top),
            bottom: at(bottom.left + bottom.width / 2, bottom.top + bottom.height / 2),
          };
        }"""
    )
    assert hit["bottom"] == "vt-mnav-bottom", f"온보딩이 하단 내비를 덮었다: {hit}"


def test_파일이_모달이_아니라_페인으로_열린다(page):
    """N35 §6 — 모달 코드 뷰어는 제거됐다. 파일은 pane 트리의 leaf(kind:viewer)로
    열리고, 그 내용이 pane 상자 안에 갇혀 있어야 한다(밖으로 새면 표면 레이어의
    터미널 위를 덮는다)."""
    target = str(ROOT / "VERSION")
    page.evaluate("(p) => window.openFileInPane(p)", target)
    page.wait_for_selector(".vt-pane-viewer .cm-line", timeout=15000)
    got = page.evaluate(
        """() => {
          const body = document.querySelector('.vt-pane-viewer');
          const pane = body.closest('.vt-pane');
          const pr = pane.getBoundingClientRect();
          const overflow = [...body.querySelectorAll('*')].filter((el) => {
            const r = el.getBoundingClientRect();
            if (r.width === 0 && r.height === 0) return false;
            return r.right > pr.right + 1 || r.left < pr.left - 1;
          }).length;
          return {
            modal: !!document.getElementById('vt-viewer'),
            lines: body.querySelectorAll('.cm-line').length,
            // 온보딩은 남아 있어도 되지만 **덮으면 안 된다** — 실제 히트 테스트로 본다.
            covered: document.elementFromPoint(pr.left + pr.width / 2, pr.top + pr.height / 2)
                       ?.closest('.vt-onboarding') != null,
            overflow,
          };
        }"""
    )
    assert not got["modal"], "모달 코드 뷰어가 다시 살아났다"
    assert got["lines"] > 0, f"파일 내용이 안 그려졌다: {got}"
    assert not got["covered"], "온보딩이 뷰어 페인 위를 덮고 있다"
    assert got["overflow"] == 0, f"뷰어 내용이 pane 밖으로 넘쳤다: {got}"


def _term_size(page, sid):
    return page.evaluate("(id) => { const t = window.getSession(id).term; return [t.cols, t.rows]; }", sid)


def test_파일_오버레이는_터미널_칸수를_바꾸지_않는다(isolated_page):
    """ADR-44 — 이 작업의 성공 기준 그 자체. 파일을 열고 닫아도 xterm의 cols×rows가
    그대로여야 한다(fit도 SIGWINCH도 없다). 대조군으로 `pane` 표면에서는 칸 수가
    **바뀌어야** 한다 — 그래야 이 테스트가 실제로 무언가를 재고 있다는 게 증명된다.
    실제 터미널을 렌더링하므로 전용 브라우저(isolated_page)를 쓴다."""
    page = isolated_page
    target = str(ROOT / "VERSION")
    page.evaluate("() => window.createSession && window.createSession()")
    page.wait_for_selector(".vt-pane .vt-pane-body .xterm", timeout=15000)
    page.wait_for_timeout(600)
    sid = page.evaluate("() => Object.keys(window.allSessions())[0]")
    try:
        before = _term_size(page, sid)

        page.evaluate("(p) => window.openFile(p)", target)
        page.wait_for_selector("#vt-file .cm-line", timeout=15000)
        page.wait_for_timeout(500)
        opened = _term_size(page, sid)
        geo = page.evaluate(
            """() => {
              const c = document.getElementById('terminal-container').getBoundingClientRect();
              const k = document.querySelector('#vt-file .vt-viewer-card').getBoundingClientRect();
              const below = document.elementFromPoint(c.left + c.width / 2, c.bottom - 8);
              return {
                inside: k.left >= c.left - 1 && k.right <= c.right + 1 && k.top >= c.top - 1 && k.bottom <= c.bottom + 1,
                parent: document.getElementById('vt-file').parentElement.id,
                belowIsOverlay: !!below?.closest('#vt-file'),
              };
            }"""
        )
        page.click("#vt-file .vt-vw-x")
        page.wait_for_selector("#vt-file", state="detached", timeout=5000)
        page.wait_for_timeout(500)
        closed = _term_size(page, sid)

        assert opened == before, f"오버레이를 열었더니 터미널 크기가 바뀌었다: {before} → {opened}"
        assert closed == before, f"오버레이를 닫았더니 터미널 크기가 바뀌었다: {before} → {closed}"
        assert geo["parent"] == "terminal-container", geo
        assert geo["inside"], f"오버레이가 터미널 영역 밖(레일·dock·topbar)까지 덮었다: {geo}"
        assert not geo["belowIsOverlay"], f"시트 아래(프롬프트 자리)가 가려졌다: {geo}"

        # 대조군 — pane 표면은 터미널 옆을 쪼개므로 칸 수가 줄어야 한다.
        page.evaluate("() => window.vtSettingsSet('viewer.surface', 'pane')")
        page.evaluate("(p) => window.openFile(p)", target)
        page.wait_for_selector(".vt-pane-viewer .cm-line", timeout=15000)
        page.wait_for_timeout(600)
        as_pane = _term_size(page, sid)
        assert as_pane[0] < before[0], f"대조군: pane으로 열면 cols가 줄어야 한다: {before} → {as_pane}"
    finally:
        page.evaluate("() => window.vtSettingsSet('viewer.surface', 'sheet')")
        page.wait_for_timeout(300)
        page.evaluate("(id) => window.removeSession && window.removeSession(id)", sid)


def test_떠_있는_창은_헤더로_옮겨지고_화면_밖으로_안_나간다(page):
    """ADR-44 §6 — float 표면. 헤더를 끌면 창이 움직이고, 컨테이너 밖으로 크게
    끌어도 헤더를 다시 잡을 수 있는 만큼(48×28)은 안에 남는다."""
    page.evaluate("() => window.vtSettingsSet('viewer.surface', 'float')")
    page.evaluate("() => window.vtSettingsSet('viewer.float.rect', '{}')")
    page.wait_for_timeout(300)
    try:
        page.evaluate("(p) => window.openFile(p)", str(ROOT / "VERSION"))
        page.wait_for_selector("#vt-file.surface-float .cm-line", timeout=15000)
        card = page.locator("#vt-file .vt-viewer-card")
        start = card.bounding_box()
        head = page.locator("#vt-file .vt-file-title").bounding_box()
        hx, hy = head["x"] + 20, head["y"] + head["height"] / 2

        page.mouse.move(hx, hy)
        page.mouse.down()
        page.mouse.move(hx - 120, hy + 60, steps=6)
        page.mouse.up()
        moved = card.bounding_box()
        assert round(moved["x"] - start["x"]) == -120, (start, moved)
        assert round(moved["y"] - start["y"]) == 60, (start, moved)

        page.mouse.move(moved["x"] + 20, moved["y"] + 10)
        page.mouse.down()
        page.mouse.move(moved["x"] + 5000, moved["y"] + 5000, steps=6)
        page.mouse.up()
        far = card.bounding_box()
        c = page.locator("#terminal-container").bounding_box()
        assert far["x"] <= c["x"] + c["width"] - 48 + 1, (far, c)
        assert far["y"] <= c["y"] + c["height"] - 28 + 1, (far, c)

        saved = page.evaluate("() => JSON.parse(window.vtSettingsGet('viewer.float.rect'))")
        assert round(saved["x"]) == round(far["x"] - c["x"]), (saved, far, c)
    finally:
        page.evaluate("() => { const el = document.getElementById('vt-file'); if (el) window.closePanel(el, { force: true }); }")
        page.evaluate("() => window.vtSettingsSet('viewer.surface', 'sheet')")
        page.evaluate("() => window.vtSettingsSet('viewer.float.rect', '{}')")
        page.wait_for_timeout(300)


def test_이미지가_페인_안에_인라인으로_그려진다(page):
    """[T3] 예전엔 이미지도 "바이너리 파일 — 미리보기를 지원하지 않습니다"였다.
    스크린샷·다이어그램은 원격에서 코드만큼 자주 열어보는 파일이다.

    실브라우저로만 볼 수 있는 것 둘: 이미지가 **실제로 디코드됐는가**
    (naturalWidth) 와, 그 그림이 **페인 상자 안에 갇혀 있는가**(밖으로 새면
    표면 레이어의 터미널 위를 덮는다 — 이 파일이 반복해서 잡아 온 회귀다)."""
    target = str(ROOT / "frontend" / "icon-192.png")
    page.evaluate("(p) => window.openFileInPane(p)", target)
    page.wait_for_selector(".vt-pane-viewer .vt-vw-image img", timeout=15000)
    page.wait_for_function(
        "() => document.querySelector('.vt-pane-viewer .vt-vw-image img')?.naturalWidth > 0",
        timeout=10000,
    )
    fit = page.evaluate(
        """() => {
          const img = document.querySelector('.vt-pane-viewer .vt-vw-image img');
          const pane = img.closest('.vt-pane');
          const i = img.getBoundingClientRect(), p = pane.getBoundingClientRect();
          return { overflowRight: Math.round(i.right - p.right), w: img.naturalWidth };
        }"""
    )
    assert fit["w"] == 192, fit
    assert fit["overflowRight"] <= 1, f"이미지가 페인 밖으로 나갔다: {fit}"


def _open_overlay(page, path, opts=None):
    page.evaluate("([p, o]) => window.openFile(p, o || {})", [path, opts])
    page.wait_for_selector("#vt-file .cm-line", timeout=15000)


def _close_overlay(page):
    page.evaluate("() => { const el = document.getElementById('vt-file'); if (el) window.closePanel(el, { force: true }); }")


def _mobile_state(page):
    return page.evaluate(
        """() => ({
          panels: [...document.querySelectorAll('.vt-viewer-backdrop')].map((e) => e.id),
          pressed: [...document.querySelectorAll('#vt-mnav-bottom [data-mnav]')]
            .filter((b) => b.getAttribute('aria-pressed') === 'true').map((b) => b.dataset.mnav),
          tab: document.documentElement.dataset.mobileTab,
        })"""
    )


def test_폰에서_파일_뷰어는_X와_뒤로가기_한_번에_닫히고_하단_탭이_그대로다(page):
    """폰 실기기 회귀(2.10.0~2.10.1) — 「파일」 탭 위에 뷰어를 열고 X나 뒤로가기를 누르면 popstate가 DOM 순서상
    첫 `.vt-mobile-route`(탭 화면 vt-dir)를 닫아 하단 탭이 「터미널」로 바뀌고 뷰어는 남았다. 한 번에 뷰어만 닫혀야 한다."""
    page.set_viewport_size(COMPACT)
    page.click('#vt-mnav-bottom .vt-mnav-btn[data-mnav="files"]')
    page.wait_for_selector("#vt-dir", timeout=15000)
    path = _viewer_file("rows.txt")
    try:
        for how in ("x", "back"):
            page.evaluate("(p) => window.openFile(p)", path)
            page.wait_for_selector("#vt-file .cm-line", timeout=15000)
            assert _mobile_state(page)["panels"] == ["vt-dir", "vt-file"]
            if how == "x":
                page.click("#vt-file .vt-vw-x")
            else:
                page.go_back()
            page.wait_for_selector("#vt-file", state="detached", timeout=3000)
            page.wait_for_timeout(300)
            got = _mobile_state(page)
            assert got == {"panels": ["vt-dir"], "pressed": ["files"], "tab": "files"}, f"{how}: {got}"
    finally:
        page.evaluate("() => { const el = document.getElementById('vt-dir'); if (el) window.closePanel(el, { history: 'replace' }); }")


_DOC = "document.querySelector('#vt-file .vt-vw-code-pane')._vtEditor.view.state.doc"


def test_큰_파일은_앞_4MB를_열고_더_보기로_이어_받는다(page):
    """파일 개편 단계 3·4 — 4MB를 넘는 파일은 1MB 구간을 이어 받아 앞 4MB까지 열고, 「더 보기」로 나머지를
    붙인다. 받은 범위에서만 찾기·줄 이동이 된다는 안내가 함께 보인다."""
    target = _viewer_file("big.log")
    size = os.path.getsize(target)
    try:
        _open_overlay(page, target)
        page.wait_for_selector("#vt-file .vt-vw-trunc", timeout=15000)
        note = page.locator("#vt-file .vt-vw-trunc").inner_text()
        assert "앞 4.0MB만 불러왔습니다" in note and "6.0MB" in note, note
        first = page.evaluate(f"() => {_DOC}.length")
        assert 4 * 1024 * 1024 <= first < size, first
        page.locator("#vt-file .vt-vw-trunc button", has_text="더 보기").click()
        page.wait_for_selector("#vt-file .vt-vw-trunc", state="detached", timeout=15000)
        assert page.evaluate(f"() => {_DOC}.length") == size
        assert page.evaluate(f"() => {_DOC}.lines") == 6 * 16384 + 1
    finally:
        _close_overlay(page)


def test_끝부분_보기는_끝에서_센_줄_번호를_보인다(page):
    target = _viewer_file("big.log")
    try:
        _open_overlay(page, target)
        page.wait_for_selector("#vt-file .vt-vw-trunc", timeout=15000)
        page.locator("#vt-file .vt-vw-trunc button", has_text="끝부분 보기").click()
        page.wait_for_selector("#vt-file .vt-vw-bar", timeout=15000)
        assert "끝부분만 보는 중" in page.locator("#vt-file .vt-vw-bar").inner_text()
        page.wait_for_function(
            "() => [...document.querySelectorAll('#vt-file .cm-lineNumbers .cm-gutterElement')]"
            ".some((e) => e.textContent === '-1')",
            timeout=10000,
        )
        last = page.evaluate(f"() => {{ const d = {_DOC}; return d.line(d.lines - 1).text; }}")
        assert last.startswith(f"{6 * 16384 - 1:08d} "), last
        page.locator("#vt-file .vt-vw-bar button", has_text="처음부터 보기").click()
        page.wait_for_selector("#vt-file .vt-vw-trunc", timeout=15000)
    finally:
        _close_overlay(page)


def test_인코딩을_모르면_이유를_띄우고_고르면_다시_연다(page):
    """D9 — 인코딩을 모르는 파일은 읽기 전용 이유를 보이고, 인코딩을 골라 다시 열 수 있다."""
    target = _viewer_file("k949.txt")
    try:
        _open_overlay(page, target)
        bar = page.locator("#vt-file .vt-vw-bar")
        bar.wait_for(timeout=10000)
        assert "읽기 전용" in bar.inner_text() and "UTF-8이 아닌" in bar.inner_text(), bar.inner_text()
        # 앱이 <select>를 자체 드롭다운으로 감싸 원본은 숨어 있다(ui/select) — 원본 값을 바꾸고 change를 보낸다.
        page.evaluate(
            "() => { const s = document.querySelector('#vt-file .vt-vw-bar select'); s.value = 'cp949';"
            " s.dispatchEvent(new Event('change', { bubbles: true })); }"
        )
        page.wait_for_function(
            "() => document.querySelector('#vt-file .vt-vw-code-pane')?._vtEditor?.view.state.doc.line(1).text"
            " === '안녕하세요 뷰어 시험'",
            timeout=10000,
        )
        assert page.input_value("#vt-file .vt-vw-bar select") == "cp949"

        _open_overlay(page, _viewer_file("mixed.txt"))
        page.wait_for_selector("#vt-file .vt-vw-bar", timeout=10000)
        assert "줄 끝(LF·CRLF)이 섞여" in page.locator("#vt-file .vt-vw-bar").inner_text()
    finally:
        _close_overlay(page)


_SAVE_KEY = "Meta+s" if sys.platform == "darwin" else "Control+s"
_EDOC = "document.querySelector('#vt-file .vt-vw-code-pane')._vtEditor.view"


def _type_at_end(page, text):
    page.evaluate(f"() => {{ const v = {_EDOC}; v.focus(); v.dispatch({{ selection: {{ anchor: v.state.doc.length }} }}); }}")
    page.keyboard.type(text)


def test_편집_저장은_비밀번호를_묻고_바꾸며_바깥_변경은_따라가거나_충돌로_알린다(page):
    """파일 개편 단계 8(시안 F05 · F05-B · F05-D) — 「편집」 → 입력 → ⌘S/Ctrl+S → 승격(웹 로그인 비밀번호) →
    디스크에 저장. 고친 것이 없을 때의 바깥 변경은 따라가고, 고친 채 바뀌면 충돌 배너 → 비교 → 내 것으로 덮어쓰기."""
    target = _viewer_file("edit.txt")
    Path(target).write_text("alpha\nbeta\n")
    try:
        _open_overlay(page, target)
        btn = page.locator("#vt-file .vt-vw-edit-btn")
        btn.wait_for(timeout=10000)
        assert btn.get_attribute("aria-disabled") is None, btn.get_attribute("title")
        btn.click()
        page.wait_for_selector("#vt-file .vt-vw-cm-edit", timeout=5000)
        _type_at_end(page, "gamma\n")
        expect(page.locator("#vt-file .vt-vw-ss")).to_contain_text("저장 안 됨", timeout=5000)
        page.keyboard.press(_SAVE_KEY)
        pw = page.locator(".vt-dialog-input")
        pw.wait_for(timeout=10000)
        assert pw.get_attribute("type") == "password"
        pw.fill(E2E_PASSWORD)
        page.locator(".vt-dialog-ok").click()
        expect(page.locator("#vt-file .vt-vw-ss")).to_contain_text("저장됨", timeout=10000)
        assert Path(target).read_text() == "alpha\nbeta\ngamma\n"
        assert not [x for x in os.listdir(Path(target).parent) if x.startswith(".fsh-")]

        # 고친 것이 없을 때의 바깥 변경 — 조용히 따라간다(감시 알림 → 다시 읽기).
        time.sleep(0.05)
        Path(target).write_text("alpha\nBETA\ngamma\n")
        page.wait_for_function(f"() => {_EDOC}.state.doc.toString() === 'alpha\\nBETA\\ngamma\\n'", timeout=10000)

        # 고친 채 바깥에서 바뀌면 충돌 배너. 내 글은 그대로다.
        _type_at_end(page, "mine\n")
        time.sleep(0.2)
        Path(target).write_text("other editor\n")
        ban = page.locator("#vt-file .vt-vw-conflict")
        ban.wait_for(timeout=10000)
        assert "다른 곳에서 이 파일이 바뀌었습니다" in ban.inner_text()
        assert page.evaluate(f"() => {_EDOC}.state.doc.toString()").endswith("mine\n")
        ban.locator("button", has_text="비교").click()
        cmp = page.locator("#vt-file .vt-vw-compare")
        cmp.wait_for(timeout=5000)
        assert "other editor" in cmp.inner_text() and "mine" in cmp.inner_text()
        ban.locator("button", has_text="내 것으로 덮어쓰기").click()
        page.locator(".vt-dialog-ok", has_text="덮어쓰기").click()
        page.wait_for_selector("#vt-file .vt-vw-conflict", state="detached", timeout=10000)
        expect(page.locator("#vt-file .vt-vw-ss")).to_contain_text("저장됨", timeout=10000)
        assert Path(target).read_text() == "alpha\nBETA\ngamma\nmine\n"
    finally:
        _close_overlay(page)


def test_새_파일_이름_바꾸기_휴지통은_승격과_경계를_지킨다(page, server):
    """파일 개편 단계 8 — 쓰기 라우트는 승격 없이 401, 교차 출처 403, 경계 밖 403. 새 파일은 덮어쓰지 않고, 이름 바꾸기는
    같은 이름이 있으면 409. 휴지통: Linux는 격리한 XDG_DATA_HOME의 freedesktop 휴지통, macOS는 다른 볼륨
    (`VT_E2E_TRASH_DIR`)에서만 시험한다 — 시동 볼륨 파일은 사용자의 진짜 휴지통으로 가기 때문이다."""
    base, _ = server
    req = page.context.request
    browse = Path(_viewer_file("edit.txt")).parent
    j = {"Content-Type": "application/json"}
    r = req.post(f"{base}/api/fs/new", data=json.dumps({"dir": str(browse), "name": "made.txt"}), headers=j)
    assert r.status == 401, r.text()
    assert req.post(f"{base}/api/auth/elevate", data={"password": E2E_PASSWORD}).ok
    r = req.post(f"{base}/api/fs/new", data=json.dumps({"dir": str(browse), "name": "made.txt"}), headers={**j, "Origin": "https://evil.example"})
    assert r.status == 403
    r = req.post(f"{base}/api/fs/new", data=json.dumps({"dir": str(ROOT), "name": "made.txt"}), headers=j)
    assert r.status == 403 and not (ROOT / "made.txt").exists()      # 저장소 자신은 열람 경계지만 쓰기 경계 밖
    r = req.post(f"{base}/api/fs/new", data=json.dumps({"dir": str(browse), "name": "made.txt"}), headers=j)
    assert r.status == 200, r.text()
    assert req.post(f"{base}/api/fs/new", data=json.dumps({"dir": str(browse), "name": "made.txt"}), headers=j).status == 409
    r = req.post(f"{base}/api/fs/rename", data=json.dumps({"path": str(browse / "made.txt"), "to": str(browse / "rows.txt")}), headers=j)
    assert r.status == 409
    r = req.post(f"{base}/api/fs/rename", data=json.dumps({"path": str(browse / "made.txt"), "to": str(browse / "renamed.txt")}), headers=j)
    assert r.status == 200 and (browse / "renamed.txt").exists() and not (browse / "made.txt").exists()
    if sys.platform == "darwin":
        tdir = _trash_dir()
        if not tdir:
            pytest.skip("macOS 휴지통 시험은 다른 볼륨(VT_E2E_TRASH_DIR)에서만 — 진짜 ~/.Trash를 쓰지 않는다")
        victim = Path(tdir) / "trash-me.txt"
        victim.write_text("put back me\n")
        r = req.post(f"{base}/api/fs/delete", data=json.dumps({"path": str(victim)}), headers=j)
        assert r.status == 200, r.text()
        assert not victim.exists()
        vol = Path(tdir)
        while vol.parent != vol and os.stat(vol.parent).st_dev == os.stat(tdir).st_dev:
            vol = vol.parent
        trash = vol / ".Trashes" / str(os.getuid())
        name = r.json()["trash_name"]
        assert (trash / name).read_text() == "put back me\n"
        # Finder 「되돌리기」가 읽는 원래 위치(ptbL)·이름(ptbN)이 휴지통 .DS_Store에 남았다.
        ds = (trash / ".DS_Store").read_bytes()
        assert b"ptbL" in ds and b"ptbN" in ds and "trash-me.txt".encode("utf-16-be") in ds
    else:
        r = req.post(f"{base}/api/fs/delete", data=json.dumps({"path": str(browse / "renamed.txt")}), headers=j)
        assert r.status == 200, r.text()
        xdg = browse.parent / "xdg" / "Trash"
        assert (xdg / "files" / "renamed.txt").exists()
        assert f"Path={browse / 'renamed.txt'}" in (xdg / "info" / "renamed.txt.trashinfo").read_text()


def test_고친_채_닫으면_저장_버리기_취소를_묻고_거터에_바뀐_줄을_표시한다(page):
    """파일 개편 후속 — 편집 중 거터에 추가 줄 표시, 고친 채 × 를 누르면 「저장 / 버리기 / 취소」. Esc는 취소(뷰어가
    남는다), 버리기는 닫고 디스크를 건드리지 않는다."""
    target = _viewer_file("unsaved.txt")
    Path(target).write_text("one\ntwo\n")
    try:
        _open_overlay(page, target)
        page.locator("#vt-file .vt-vw-edit-btn").click()
        page.wait_for_selector("#vt-file .vt-vw-cm-edit", timeout=5000)
        _type_at_end(page, "three\n")
        # 거터의 첫 칸은 폭을 잡는 숨은 자리표시(spacer)다 — 보이는 표식만 센다.
        page.wait_for_function(
            "() => [...document.querySelectorAll('#vt-file .cm-vt-chg-gutter .cm-vt-chg.add')]"
            ".some((e) => e.getBoundingClientRect().height > 0 && getComputedStyle(e).visibility !== 'hidden')",
            timeout=5000,
        )
        expect(page.locator("#vt-file .vt-vw-ss")).to_contain_text("저장 안 됨", timeout=5000)
        page.locator("#vt-file .vt-vw-x").click()
        dlg = page.locator(".vt-dialog", has_text="저장하지 않은 편집")
        dlg.wait_for(timeout=5000)
        assert page.evaluate("() => document.activeElement?.classList.contains('vt-dialog-cancel')")
        page.keyboard.press("Escape")
        dlg.wait_for(state="detached", timeout=5000)
        assert page.locator("#vt-file").count() == 1, "취소면 뷰어가 남는다"
        page.locator("#vt-file .vt-vw-x").click()
        page.locator(".vt-dialog-discard").click()
        page.wait_for_selector("#vt-file", state="detached", timeout=5000)
        assert Path(target).read_text() == "one\ntwo\n"
    finally:
        _close_overlay(page)


def test_폴더_만들기_이름_바꾸기_휴지통은_경계와_덮어쓰기_금지를_지킨다(page, server):
    """파일 개편 후속(D2) — 새 폴더, kind=dir 이름 바꾸기(같은 이름이면 빈 폴더라도 409, 자기 안으로 400), 루트·경계 밖 403.
    폴더 휴지통은 파일과 같은 이유로 macOS는 다른 볼륨(`VT_E2E_TRASH_DIR`)에서만."""
    base, _ = server
    req = page.context.request
    browse = Path(_viewer_file("edit.txt")).parent
    j = {"Content-Type": "application/json"}
    post = lambda path, body, **h: req.post(f"{base}{path}", data=json.dumps(body), headers={**j, **h})  # noqa: E731
    assert req.post(f"{base}/api/auth/elevate", data={"password": E2E_PASSWORD}).ok
    assert post("/api/fs/mkdir", {"dir": str(browse), "name": "dir-a"}).status == 200
    assert post("/api/fs/mkdir", {"dir": str(browse), "name": "dir-b"}).status == 200
    assert post("/api/fs/mkdir", {"dir": str(browse), "name": ".github"}).status == 403
    assert post("/api/fs/mkdir", {"dir": str(ROOT), "name": "dir-x"}).status == 403 and not (ROOT / "dir-x").exists()
    (browse / "dir-a" / "inner.txt").write_text("in a\n")
    r = post("/api/fs/rename", {"path": str(browse / "dir-a"), "to": str(browse / "dir-b"), "kind": "dir"})
    assert r.status == 409 and (browse / "dir-a" / "inner.txt").exists() and (browse / "dir-b").is_dir()
    r = post("/api/fs/rename", {"path": str(browse / "dir-a"), "to": str(browse / "dir-a" / "x"), "kind": "dir"})
    assert r.status == 400 and r.json()["error"] == "into_itself"
    assert post("/api/fs/rename", {"path": str(browse / "dir-a"), "to": str(browse / "dir-c")}).status == 400  # kind 없음
    r = post("/api/fs/rename", {"path": str(browse / "dir-a"), "to": str(browse / "dir-c"), "kind": "dir"})
    assert r.status == 200 and (browse / "dir-c" / "inner.txt").read_text() == "in a\n"
    assert post("/api/fs/delete", {"path": str(browse), "kind": "dir"}).status == 403      # 쓰기 루트 자신
    if sys.platform == "darwin":
        tdir = _trash_dir()
        if not tdir:
            pytest.skip("macOS 휴지통 시험은 다른 볼륨(VT_E2E_TRASH_DIR)에서만 — 진짜 ~/.Trash를 쓰지 않는다")
        victim = Path(tdir) / "trash-dir"
        victim.mkdir(exist_ok=True)
        (victim / "f.txt").write_text("folder trash\n")
        r = post("/api/fs/delete", {"path": str(victim), "kind": "dir"})
        assert r.status == 200, r.text()
        assert not victim.exists()
        vol = Path(tdir)
        while vol.parent != vol and os.stat(vol.parent).st_dev == os.stat(tdir).st_dev:
            vol = vol.parent
        assert (vol / ".Trashes" / str(os.getuid()) / r.json()["trash_name"] / "f.txt").read_text() == "folder trash\n"
    else:
        r = post("/api/fs/delete", {"path": str(browse / "dir-c"), "kind": "dir"})
        assert r.status == 200, r.text()
        assert (browse.parent / "xdg" / "Trash" / "files" / "dir-c" / "inner.txt").exists()


def test_줄_이동은_그_줄로_옮기고_표시한다(page):
    target = _viewer_file("rows.txt")
    try:
        _open_overlay(page, target, {"line": 700, "col": 3})
        page.wait_for_selector("#vt-file .cm-vt-target", timeout=10000)
        assert page.locator("#vt-file .cm-vt-target").inner_text() == "row 0700"
        # 같은 파일을 다른 줄로 다시 열면 다시 그리지 않고 옮기기만 한다.
        page.evaluate("(p) => window.openFile(p, { line: 12 })", target)
        page.wait_for_function(
            "() => document.querySelector('#vt-file .cm-vt-target')?.textContent === 'row 0012'", timeout=10000,
        )
    finally:
        _close_overlay(page)


def test_새로고침은_조건부로_묻고_304면_다시_그리지_않는다(page):
    target = _viewer_file("rows.txt")
    statuses = []
    page.on("response", lambda r: statuses.append(r.status) if "/api/fs/file" in r.url else None)
    try:
        _open_overlay(page, target)
        page.wait_for_timeout(300)
        before = page.evaluate("() => document.querySelector('#vt-file .cm-content').innerHTML")
        statuses.clear()
        page.click("#vt-file .vt-file-refresh")
        page.wait_for_timeout(800)
        assert statuses == [304], statuses
        assert page.evaluate("() => document.querySelector('#vt-file .cm-content').innerHTML") == before
    finally:
        _close_overlay(page)


def test_긴_한_줄은_구간을_이어_한_줄로_보인다(page):
    target = _viewer_file("long.min.js")
    try:
        _open_overlay(page, target)
        page.wait_for_function(f"() => {_DOC}.length === {1536 * 1024}", timeout=15000)
        assert page.evaluate(f"() => {_DOC}.lines") == 1
        assert page.locator("#vt-file .vt-vw-trunc").count() == 0
    finally:
        _close_overlay(page)


def test_터미널의_경로_줄_링크는_그_줄로_연다(isolated_page):
    """term/links.js — `path:줄:열`을 누르면 그 파일을 열고 그 줄로 간다."""
    page = isolated_page
    target = _viewer_file("rows.txt")
    page.evaluate("() => window.createSession && window.createSession()")
    page.wait_for_selector(".vt-pane .vt-pane-body .xterm", timeout=15000)
    page.wait_for_timeout(800)
    sid = page.evaluate("() => Object.keys(window.allSessions())[0]")
    try:
        link = f"{target}:321:2"
        # 셸 출력과 섞이지 않게 화면을 비우고 첫 줄에 링크를 쓴다(xterm 버퍼에 직접 — PTY를 거치지 않는다).
        page.evaluate(
            "([id, s]) => new Promise((r) => window.getSession(id).term.write('\\x1b[2J\\x1b[H' + s + '\\r\\n', r))",
            [sid, link],
        )
        page.wait_for_timeout(300)
        box = page.evaluate(
            """(id) => {
              const t = window.getSession(id).term;
              const screen = t.element.querySelector('.xterm-screen').getBoundingClientRect();
              const cell = t._core._renderService.dimensions.css.cell;
              return { x: screen.left + cell.width * 5.5, y: screen.top + cell.height * 0.5 };
            }""",
            sid,
        )
        page.mouse.move(box["x"], box["y"])
        page.wait_for_timeout(300)
        page.mouse.move(box["x"] + 2, box["y"])
        page.wait_for_timeout(300)
        page.mouse.click(box["x"] + 2, box["y"])
        page.wait_for_selector("#vt-file .cm-vt-target", timeout=15000)
        assert page.locator("#vt-file .cm-vt-target").inner_text() == "row 0321"
    finally:
        _close_overlay(page)
        page.evaluate("(id) => window.removeSession && window.removeSession(id)", sid)


def test_마크다운은_정화되어_렌더되고_원문으로_바꿀_수_있다(page):
    """파일 개편 단계 7 — 실브라우저에서 원문 HTML·onerror·javascript: 링크가 실행되지 않고, 상대 이미지는 /api/fs/raw로
    실제로 그려지고, 외부 이미지는 자리표시가 된다. 「원문」으로 바꾸면 CodeMirror가 뜬다."""
    target = _viewer_file("notes.md")
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    try:
        page.evaluate("(p) => window.openFile(p)", target)
        page.wait_for_selector("#vt-file .vt-md h1", timeout=15000)
        page.wait_for_function(
            "() => [...document.querySelectorAll('#vt-file .vt-md img')].some((i) => i.naturalWidth > 0)", timeout=10000)
        got = page.evaluate("""() => {
          const md = document.querySelector('#vt-file .vt-md');
          const bad = [...md.querySelectorAll('*')].flatMap((el) => el.getAttributeNames()
            .filter((n) => /^on/i.test(n) || ['id', 'style', 'srcset'].includes(n)).map((n) => el.tagName + ' ' + n));
          return {
            xss: window.__vtXss || 0,
            scripts: md.querySelectorAll('script, iframe, svg').length,
            bad,
            links: [...md.querySelectorAll('a')].map((a) => [a.textContent, a.getAttribute('href'), a.getAttribute('rel')]),
            imgs: [...md.querySelectorAll('img')].map((i) => new URL(i.src).pathname),
            blocked: md.querySelectorAll('.vt-md-blocked').length,
            boxes: [...md.querySelectorAll('input')].map((i) => [i.type, i.disabled, i.checked]),
            text: md.textContent,
          };
        }""")
        assert got["xss"] == 0 and not dialogs, got
        assert got["scripts"] == 0 and got["bad"] == [], got
        assert "<script>" in got["text"], "원문 HTML은 글자로 보인다"
        links = {t: (h, r) for t, h, r in got["links"]}
        assert links["js"][0] is None
        assert links["ok"] == ("https://example.com/", "noopener noreferrer")
        assert links["아래"][0] in ("#끝", "#%EB%81%9D")   # marked가 주소를 퍼센트 인코딩한다 — 클릭 처리가 푼다
        assert got["imgs"] == ["/api/fs/raw"] and got["blocked"] == 1, got
        assert got["boxes"] == [["checkbox", True, True], ["checkbox", True, False]]
        page.locator("#vt-file .vt-vw-seg button", has_text="원문").click()
        page.wait_for_selector("#vt-file .cm-line", timeout=15000)
        assert page.locator("#vt-file .vt-md").count() == 0
        page.locator("#vt-file .vt-vw-seg button", has_text="렌더").click()
        page.wait_for_selector("#vt-file .vt-md h1", timeout=15000)
    finally:
        _close_overlay(page)


def test_SVG는_그림으로만_그려지고_주소를_직접_열어도_스크립트가_돌지_않는다(page, server):
    """결정 D8 — 뷰어는 <img>로만 그리고, /api/fs/raw의 sandbox CSP 때문에 주소를 문서로 열어도 스크립트가 돌지 않는다."""
    base, _ = server
    target = _viewer_file("evil.svg")
    try:
        page.evaluate("(p) => window.openFile(p)", target)
        page.wait_for_selector("#vt-file .vt-vw-svg img", timeout=15000)
        page.wait_for_function("() => document.querySelector('#vt-file .vt-vw-svg img').naturalWidth > 0", timeout=10000)
        assert page.evaluate("() => window.__vtXss || 0") == 0
        assert "격리된 그림" in page.locator("#vt-file .vt-vw-bar").inner_text()
    finally:
        _close_overlay(page)
    raw = page.context.new_page()
    try:
        from urllib.parse import quote
        resp = raw.goto(f"{base}/api/fs/raw?path={quote(target)}")
        assert resp.status == 200
        assert "sandbox" in resp.headers["content-security-policy"]
        raw.wait_for_timeout(300)
        assert raw.evaluate("() => window.__vtXss || 0") == 0
        assert raw.title() != "pwned"
    finally:
        raw.close()


def test_앱_CSP_위반이_없다_뷰어_워클릿_서비스워커_iframe(page, server):
    """앱 문서 CSP(`script-src 'self'` — security_headers.APP_CSP)가 정상 기능을 막지 않는다.
    정책이 너무 좁으면 뷰어·미리보기·워클릿이 **조용히** 안 뜬다(실브라우저에서만 보인다) — 위반 이벤트를 모아 0건을 단언한다."""
    base, _ = server
    page.evaluate(
        "() => { window.__csp = [];"
        " document.addEventListener('securitypolicyviolation',"
        " (e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI)); }"
    )
    targets = [
        (_viewer_file("notes.md"), ".vt-pane-viewer .vt-md h1"),
        (str(ROOT / "server" / "main.py"), ".vt-pane-viewer .cm-line"),
        (str(ROOT / "frontend" / "icon-192.png"), ".vt-pane-viewer .vt-vw-image img"),
    ]
    for path, sel in targets:
        page.evaluate("(p) => window.openFileInPane(p)", path)
        page.wait_for_selector(sel, timeout=15000)
    try:
        page.evaluate("(p) => window.openFile(p)", _viewer_file("evil.svg"))
        page.wait_for_selector("#vt-file .vt-vw-svg img", timeout=15000)
    finally:
        _close_overlay(page)
    # 음성 워클릿(정적 파일 모듈) — Blob/data 가 아니라 'self' 로 올라가야 한다
    page.evaluate(
        "async () => { const c = new AudioContext();"
        " const t = new Promise((_, rej) => setTimeout(() => rej(new Error('addModule 시간 초과')), 8000));"
        " try { await Promise.race([c.audioWorklet.addModule('/static/js/voice/pcm-worklet.js'), t]); }"
        " finally { c.close(); } }"
    )
    # 서비스 워커
    page.evaluate("async () => { await Promise.race([navigator.serviceWorker.ready,"
        " new Promise((_, rej) => setTimeout(() => rej(new Error('서비스 워커 시간 초과')), 8000))]); }")
    # 포트 미리보기 iframe(다른 출처 http, sandbox) — 앱 자신은 frame-ancestors 'none' 이라 별도 서버를 띄운다
    import http.server
    import threading
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        page.evaluate(
            "(u) => new Promise((res) => { const f = document.createElement('iframe');"
            " f.setAttribute('sandbox', 'allow-scripts'); f.onload = f.onerror = () => res(true);"
            " f.src = u; document.body.appendChild(f); setTimeout(() => res(true), 3000); })",
            f"http://127.0.0.1:{srv.server_address[1]}/",
        )
    finally:
        srv.shutdown()
    page.wait_for_timeout(500)
    assert page.evaluate("() => window.__csp") == []
    csp_msgs = [e for e in page.console_errors if "Content Security Policy" in e or "Refused to" in e]
    assert csp_msgs == [], csp_msgs


def test_CSV는_표로_PDF는_다운로드만_동영상은_Range로_받는다(page, server):
    base, _ = server
    try:
        page.evaluate("(p) => window.openFile(p)", _viewer_file("table.csv"))
        page.wait_for_selector("#vt-file .vt-csv-table tbody tr td", timeout=15000)
        rows = page.evaluate("() => document.querySelectorAll('#vt-file .vt-csv-table tbody tr').length")
        assert 0 < rows < 200, f"보이는 행만 그린다: {rows}"
        page.evaluate("(p) => window.openFile(p)", _viewer_file("doc.pdf"))
        page.wait_for_selector("#vt-file .vt-vw-preview-empty", timeout=15000)
        assert "PDF는 미리 보지 않습니다" in page.locator("#vt-file .vt-vw-preview-empty").inner_text()
        assert page.locator("#vt-file iframe, #vt-file embed, #vt-file object").count() == 0
        page.evaluate("(p) => window.openFile(p)", _viewer_file("clip.mp4"))
        # 시험 파일은 머리만 mp4라 디코드되지 않는다 — 재생기가 붙었다가 오류로 「재생하지 못했습니다」가 될 수 있다.
        # 어느 쪽이든 재생기 경로(<video> + /api/fs/raw)를 탔다는 뜻이다.
        page.wait_for_function(
            "() => !!document.querySelector('#vt-file .vt-vw-media video')"
            " || /동영상을 재생하지 못했습니다/.test(document.querySelector('#vt-file .vt-vw-preview-empty')?.textContent || '')",
            timeout=15000)
    finally:
        _close_overlay(page)
    from urllib.parse import quote
    r = page.context.request.get(f"{base}/api/fs/raw?path={quote(_viewer_file('clip.mp4'))}", headers={"Range": "bytes=0-15"})
    assert r.status == 206 and r.headers["content-range"].startswith("bytes 0-15/")
    assert r.body()[4:8] == b"ftyp"


def test_뷰어_머리줄에서_내려받으면_같은_이름과_내용이_저장된다(page):
    """D4 — 인증된 GET 다운로드. 한글 이름이 그대로 남고, 내용은 디스크와 같다."""
    target = _viewer_file("보고서 1.txt")
    try:
        _open_overlay(page, target)
        with page.expect_download(timeout=15000) as info:
            page.locator("#vt-file .vt-file-download").click()
        dl = info.value
        assert dl.suggested_filename == "보고서 1.txt"
        assert Path(dl.path()).read_text() == "다운로드 시험 내용\n"
    finally:
        _close_overlay(page)


def test_다운로드는_동시에_3개까지_넷째는_대기하고_취소하면_요청하지_않는다(page):
    """시안 F08 — 넷째부터는 「대기 중」 카드(취소 가능)로 줄을 선다. 응답 머리를 붙잡아 셋이 받는 중인 상태를 만든다."""
    names = ["rows.txt", "k949.txt", "mixed.txt", "보고서 1.txt"]
    held = []
    page.route("**/api/fs/download?**", lambda route: held.append(route))
    try:
        for n in names:
            _open_overlay(page, _viewer_file(n))
            page.locator("#vt-file .vt-file-download").click()
        page.wait_for_function("() => [...document.querySelectorAll('#vt-toasts .vt-toast')]"
                               ".some((t) => t.textContent.includes('대기 중'))", timeout=5000)
        page.wait_for_timeout(200)
        assert len(held) == 3, f"넷째는 요청하지 않는다: {len(held)}"
        card = page.locator("#vt-toasts .vt-toast", has_text="대기 중")
        assert "동시에 3개까지" in card.inner_text()
        card.locator(".vt-toast-actions button", has_text="취소").click()
        page.wait_for_function("() => /받기를 취소했습니다/.test(document.body.textContent)", timeout=5000)
        got = []
        page.on("download", lambda d: got.append(d.suggested_filename))
        for r in held:
            r.continue_()
        deadline = time.time() + 10
        while len(got) < 3 and time.time() < deadline:
            page.wait_for_timeout(100)
        page.wait_for_timeout(500)
        assert sorted(got) == sorted(names[:3]), got
        assert len(held) == 3, "취소한 넷째는 끝내 요청하지 않았다"
    finally:
        page.unroute("**/api/fs/download?**")
        _close_overlay(page)


def test_이미지는_맞춤과_100퍼센트를_오가고_100퍼센트에서_확대된다(page):
    """시안 F07-C — 맞춤은 원래보다 키우지 않고, 100%는 원래 크기, ⌘/Ctrl + 휠로 확대하면 그림 칸이 스크롤하되 카드를 넘지 않는다."""
    try:
        page.evaluate("(p) => window.openFile(p)", _viewer_file("pics/icon.png"))
        page.wait_for_selector("#vt-file .vt-vw-image .vt-vw-zoom-bar", timeout=15000)
        page.wait_for_function("() => document.querySelector('#vt-file .vt-vw-image img').naturalWidth > 0", timeout=10000)
        page.wait_for_function("() => document.querySelector('#vt-file .vt-vw-zoom-pct').textContent === '맞춤 · 100%'",
                               timeout=5000)
        page.locator("#vt-file .vt-vw-zoom-bar .vt-vw-seg-btn", has_text="100%").click()
        assert page.locator("#vt-file .vt-vw-zoom-pct").inner_text() == "100%"
        assert page.evaluate("() => document.querySelector('#vt-file .vt-vw-image img').getBoundingClientRect().width") == 192
        page.locator("#vt-file .vt-vw-zoom-box").hover()
        page.keyboard.down("Control")
        for _ in range(4):
            page.mouse.wheel(0, -120)
        page.keyboard.up("Control")
        page.wait_for_function("() => document.querySelector('#vt-file .vt-vw-image img').getBoundingClientRect().width > 192 * 3",
                               timeout=5000)
        geo = page.evaluate(
            """() => {
              const box = document.querySelector('#vt-file .vt-vw-zoom-box');
              const card = document.querySelector('#vt-file .vt-viewer-card') || document.getElementById('vt-file');
              const b = box.getBoundingClientRect(), c = card.getBoundingClientRect();
              return { scrolls: box.scrollWidth > box.clientWidth || box.scrollHeight > box.clientHeight,
                       out: Math.round(b.right - c.right), pct: document.querySelector('#vt-file .vt-vw-zoom-pct').textContent };
            }"""
        )
        assert geo["out"] <= 1 and geo["pct"].endswith("%") and int(geo["pct"][:-1]) > 300, geo
        page.locator("#vt-file .vt-vw-zoom-bar .vt-vw-seg-btn", has_text="맞춤").click()
        assert page.evaluate("() => document.querySelector('#vt-file .vt-vw-image img').getBoundingClientRect().width") == 192
    finally:
        _close_overlay(page)


def test_사이드바_내용_검색은_진행을_보이고_범위_안_변경에_결과가_오래됨을_띄운다(page):
    """시안 F06-C — 결과가 온 뒤 트리 감시가 그 폴더의 변경을 알리면 「결과가 오래됨 · 다시 찾기」, 누르면 새 결과로 바꾼다."""
    d = Path(_viewer_file("grepdir"))
    d.mkdir(exist_ok=True)
    (d / "a.txt").write_text("stale-needle one\n")
    (d / "b.txt").unlink(missing_ok=True)
    _open_dock(page, "파일")
    try:
        path = page.locator(".vt-ft-path")
        path.wait_for(timeout=15000)
        path.fill(str(d))
        path.press("Enter")
        page.wait_for_function("(p) => document.querySelector('.vt-ft-path')?.value === p", arg=str(d), timeout=5000)
        page.locator(".vt-fs-seg .vt-segment", has_text="내용 검색").click()
        q = page.locator(".vt-gr.side .vt-gr-q input")
        q.fill("stale-needle")
        page.wait_for_function("() => document.querySelectorAll('.vt-gr.side .vt-gr-row').length === 1", timeout=10000)
        assert page.locator(".vt-gr.side .vt-gr-stale").count() == 0
        (d / "b.txt").write_text("stale-needle two\n")
        page.wait_for_selector(".vt-gr.side .vt-gr-stale", timeout=10000)
        banner = page.locator(".vt-gr.side .vt-gr-stale")
        assert "결과가 오래됨" in banner.inner_text()
        banner.locator("button", has_text="다시 찾기").click()
        page.wait_for_function("() => document.querySelectorAll('.vt-gr.side .vt-gr-row').length === 2", timeout=10000)
        assert page.locator(".vt-gr.side .vt-gr-stale").count() == 0
        # 진행 조회 경로 — 이 화면의 sid로 묻는다(돌고 있는 검색이 없으면 running:false).
        r = page.evaluate("() => window.vtFetch('/api/fs/grep/progress?sid=none')")
        assert r == {"running": False}
    finally:
        page.evaluate("() => { const el = document.getElementById('vt-dir'); if (el) window.closePanel(el); }")


def test_레일_파일_버튼은_사라지고_팔레트가_그_자리다(page):
    """§6 — 「파일」 진입점은 팔레트로 옮겨갔다. 옛 rail 버튼이 남아 있으면
    누를 대상이 없는 버튼이 된다."""
    assert page.evaluate("() => !document.getElementById('vt-rail-file')")
    page.evaluate("() => window.getAction('viewer.show')()")
    page.wait_for_selector("#vt-qo-input", timeout=5000)
    page.keyboard.press("Escape")


# ── N3(60-settings-palette.md §1) 기기 스코프 설정 ─────────────────────────

def test_사이드바_폭이_기기_설정으로_저장되고_새로고침에도_유지된다(page, server):
    """사이드바 폭(`ui.side.width`, 활동 전체가 공유)이 /api/device-settings에 저장되고
    실제 새로고침 뒤에도 돌아오는가(재부팅 없이는 캐시만으로도 통과하는 버그를 놓친다)."""
    base, token = server
    page.evaluate("() => { window.vtSettingsSet('ui.side.collapsed', false); window.vtSettingsSet('ui.side.width', 300); }")
    page.wait_for_timeout(400)
    # 저장 위치는 OS별 프로필(mac/windows/linux/mobile)이라 호스트마다 다르다 — 어느 프로필이든
    # 이 값이 서버에 있으면 된다. 프로필 없는 조회는 다른 저장소(기기 id)를 본다.
    saved = [
        page.request.get(f"{base}/api/device-settings", params={"profile": prof}).json()["settings"].get("ui.side.width")
        for prof in ("mac", "windows", "linux", "mobile")
    ]
    assert 300 in saved, saved

    page.reload()
    page.wait_for_function(
        "() => document.documentElement.dataset.appBooted === 'true'", timeout=20000
    )
    page.wait_for_function("() => document.documentElement.dataset.vtSide === 'open'", timeout=10000)
    page.wait_for_timeout(300)
    # `--vt-side-w`는 식(min(저장 폭, 40vw))이라 px로 내려오지 않는다. 저장값 변수와 실제로
    # 그려진 폭을 본다. 뷰포트는 WIDE(1440)라 40vw=576px, 즉 min은 300px이다.
    var = page.evaluate(
        "() => document.documentElement.style.getPropertyValue('--vt-side-stored')"
    )
    assert var == "300px", f"저장값이 CSS 변수에 안 들어왔다: {var}"
    got = page.evaluate(
        "() => Math.round(document.getElementById('vt-side').getBoundingClientRect().width)"
    )
    assert abs(got - 300) <= 1, f"새로고침 후 사이드바 폭이 안 돌아왔다: {got}px (변수 {var})"


# ── N43 §8 리사이즈 오버레이 ────────────────────────────────────────────────

def test_리사이즈_오버레이가_분할선_드래그_중에만_보인다(isolated_page):
    """§8 — 드래그 중 픽셀 크기 + 칸 수가 뜨고, 놓으면 200ms 뒤 사라진다.
    CI에는 tmux 세션이 없으므로 일반 터미널 세션을 직접 만든다.

    **전용 브라우저**(isolated_page)를 쓴다 — `isolated_page` 픽스처 주석 참고.

    이 테스트가 만드는 세션·탭은 **서버 쪽 상태**(session_store + 공유
    workspace.json)라 브라우저 컨텍스트를 닫아도 안 없어진다. 처음엔
    `DELETE /api/sessions/{id}`로만 정리했는데 그건 session_store에서만
    지운다 — 탭을 만들 때 클라이언트가 이미 workspace.json에 저장해 둔 항목은
    그대로 남아, 뒤 테스트가 새로고침할 때마다 **죽은 세션을 복원하려는
    부팅 경로**를 타면서 그 뒤로 이어지는 여러 테스트가 통째로 깨졌다(실제
    재현 — dock 소스컨트롤 테스트 4개가 연쇄로 실패/에러). `window.
    removeSession()`(닫기 버튼과 같은 경로 — session_store 삭제 + workspace
    재저장을 한 번에 한다)을 써야 한다.
    """
    page = isolated_page
    page.evaluate("() => window.createSession && window.createSession()")
    page.wait_for_selector(".vt-pane .vt-pane-body", timeout=15000)
    page.wait_for_timeout(500)   # PTY 연결 + 첫 fit
    page.evaluate("() => window.splitActivePane && window.splitActivePane('row')")
    page.wait_for_selector(".vt-split-resizer", timeout=10000)
    session_ids = page.evaluate("() => Object.keys(window.allSessions())")
    try:
        # 방금 분할로 생긴 새 pane은 비어 있다 — 세션이 있는 쪽을 활성으로 되돌린다.
        page.evaluate(
            "() => { const w = window; const sid = Object.keys(w.allSessions())[0]; w.switchTo(sid); }"
        )
        page.wait_for_timeout(200)

        assert page.evaluate("() => !document.getElementById('vt-resize-overlay')"), \
            "드래그 전에는 오버레이가 아예 없어야 한다"

        box = page.locator(".vt-split-resizer").bounding_box()
        page.mouse.move(box["x"] + 3, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(box["x"] + 80, box["y"] + box["height"] / 2, steps=5)
        page.wait_for_timeout(150)
        during = page.evaluate(
            """() => {
              const el = document.getElementById('vt-resize-overlay');
              return el && !el.hidden ? {
                dims: el.querySelector('.vt-ro-dims').textContent,
                cellsShown: !el.querySelector('.vt-ro-cells').hidden,
              } : null;
            }"""
        )
        page.mouse.up()
        assert during, "드래그 중 오버레이가 안 보였다"
        assert re.match(r"^\d+ × \d+$", during["dims"]), f"픽셀 캡션 형식이 다르다: {during}"
        assert during["cellsShown"], "터미널 pane인데 칸 수(cols×rows)가 안 보였다"

        page.wait_for_timeout(60)
        just_after = page.evaluate("() => document.getElementById('vt-resize-overlay').hidden")
        assert not just_after, "놓자마자 사라지면 안 된다(200ms 유예)"

        page.wait_for_timeout(300)
        assert page.evaluate("() => document.getElementById('vt-resize-overlay').hidden"), \
            "200ms 뒤에는 사라져야 한다"
    finally:
        for sid in session_ids:
            page.evaluate("(id) => window.removeSession && window.removeSession(id)", sid)
        page.wait_for_timeout(300)   # saveWorkspace()가 서버에 반영될 시간


def test_연결된_화면이_실제_tmux_클라이언트를_표시한다(isolated_page):
    page = isolated_page
    try:
        before = set(page.evaluate("() => Object.keys(window.allSessions())"))
        page.evaluate("() => window.createTmuxSession()")
        page.wait_for_function("(n) => Object.keys(window.allSessions()).length > n", arg=len(before), timeout=15000)
        page.evaluate("() => window.vtShowClients()")
        page.wait_for_selector("#vt-connected-screens .vt-clients-row.me", timeout=15000)
        assert page.locator("#vt-connected-screens .vt-clients-badge").inner_text() == "나"
        assert page.locator("#vt-connected-screens .vt-clients-head button").is_disabled()
        assert page.locator("#vt-connected-screens .vt-clients-title").is_hidden()
    finally:
        page.evaluate("() => window.vtShowClients && document.getElementById('vt-connected-screens') && window.vtShowClients()")
        for sid in set(page.evaluate("() => Object.keys(window.allSessions())")) - before:
            page.evaluate("(id) => window.removeSession(id)", sid)


def test_두_웹_화면을_따로_세고_상대만_끊는다(isolated_page):
    first = isolated_page
    second_context = first.context.browser.new_context(viewport=WIDE)
    _login(second_context, first.url.split("/", 3)[0] + "//" + first.url.split("/", 3)[2])
    second = second_context.new_page()
    try:
        before = set(first.evaluate("() => Object.keys(window.allSessions())"))
        first.evaluate("() => window.createTmuxSession()")
        first.wait_for_function("(n) => Object.keys(window.allSessions()).length > n", arg=len(before), timeout=15000)
        new_id = next(iter(set(first.evaluate("() => Object.keys(window.allSessions())")) - before))
        name = first.evaluate("(id) => window.allSessions()[id].tmuxName", new_id)
        _boot(second, first.url)
        second.evaluate("(name) => window.attachTmux(name)", name)
        second.wait_for_function("(name) => Object.values(window.allSessions()).some(s => s.tmuxName === name)", arg=name)
        first.evaluate("() => window.vtShowClients()")
        first.wait_for_function("() => document.querySelectorAll('#vt-connected-screens .vt-clients-row').length === 2")
        assert first.locator("#vt-connected-screens .vt-clients-row.me").count() == 1
        second.evaluate("() => window.vtShowClients()")
        second.wait_for_function("() => document.querySelectorAll('#vt-connected-screens .vt-clients-row').length === 2")
        assert second.locator("#vt-connected-screens .vt-clients-row.me").count() == 1

        # 같은 탭 새로고침은 attach를 늘리지 않고 자기 화면을 복구한다.
        _boot(second, second.url)
        second.evaluate("(name) => window.vtShowClients(Object.entries(window.allSessions()).find(([, s]) => s.tmuxName === name)?.[0])", name)
        second.wait_for_function("() => document.querySelectorAll('#vt-connected-screens .vt-clients-row').length === 2")
        assert second.locator("#vt-connected-screens .vt-clients-row.me").count() == 1

        first.locator("#vt-connected-screens .vt-clients-detach").click()
        second.wait_for_selector("#conn-overlay", timeout=15000)
        second.wait_for_function("() => document.querySelector('#conn-overlay')?.textContent.includes('다른 화면에서 이 화면을 끊음')", timeout=15000)
        assert "다른 화면에서 이 화면을 끊음" in second.locator("#conn-overlay").inner_text()
        first.wait_for_function("() => document.querySelectorAll('#vt-connected-screens .vt-clients-row').length === 1", timeout=15000)
        assert first.locator("#vt-connected-screens .vt-clients-row.me").count() == 1
    finally:
        second_context.close()
        for sid in set(first.evaluate("() => Object.keys(window.allSessions())")) - before:
            first.evaluate("(id) => window.removeSession(id)", sid)


def test_브라우저_탭을_닫으면_그_화면만_목록에서_빠진다(isolated_page):
    first = isolated_page
    second_context = first.context.browser.new_context(viewport=WIDE)
    _login(second_context, first.url.split("/", 3)[0] + "//" + first.url.split("/", 3)[2])
    second = second_context.new_page()
    before = set(first.evaluate("() => Object.keys(window.allSessions())"))
    try:
        first.evaluate("() => window.createTmuxSession()")
        first.wait_for_function("(n) => Object.keys(window.allSessions()).length > n", arg=len(before), timeout=15000)
        new_id = next(iter(set(first.evaluate("() => Object.keys(window.allSessions())")) - before))
        name = first.evaluate("(id) => window.allSessions()[id].tmuxName", new_id)
        _boot(second, first.url)
        second.evaluate("(name) => window.attachTmux(name)", name)
        first.evaluate("() => window.vtShowClients()")
        first.wait_for_function("() => document.querySelectorAll('#vt-connected-screens .vt-clients-row').length === 2")
        second_context.close()
        first.wait_for_function("() => document.querySelectorAll('#vt-connected-screens .vt-clients-row').length === 1", timeout=15000)
        assert first.locator("#vt-connected-screens .vt-clients-row.me").count() == 1
    finally:
        if not second.is_closed():
            second_context.close()
        for sid in set(first.evaluate("() => Object.keys(window.allSessions())")) - before:
            first.evaluate("(id) => window.removeSession(id)", sid)


def test_그룹의_세션을_클릭하면_짝을_밀어내지_않고_그_칸으로만_이동한다(isolated_page):
    """2026-09-21(사용자 지적) — 레일에서 그룹화된 세션을 클릭하면 "바로가기"가
    아니라 그 세션이 활성 pane에 배정돼(옛 `switchTo` 경로) 짝 세션을 그 칸에서
    밀어냈다: 화면은 분할된 채로 남는데 짝은 트리에서 사라지고 클릭한 세션만
    보였다. `window.revealSession`(term/session.js)이 그 대체다.

    재현에 두 번째 탭은 필요 없다 — **같은 탭 안에서 활성 pane이 클릭한
    세션의 칸이 아닌 짝의 칸일 때**(방금 짝 쪽에 포커스가 있었을 때, 즉 rail을
    누르기 직전의 가장 흔한 상태) 옛 코드의 `setSession`이 두 칸을 동시에
    건드렸다: 클릭한 세션이 이미 있던 칸을 지우고, 활성 pane(짝의 칸)을
    덮어썼다.
    """
    page = isolated_page
    page.evaluate("() => window.createSession && window.createSession()")
    page.wait_for_selector(".vt-pane .vt-pane-body", timeout=15000)
    page.wait_for_timeout(500)
    page.evaluate("() => window.splitActivePane && window.splitActivePane('row')")
    page.wait_for_selector(".vt-split-resizer", timeout=10000)
    # 방금 분할한 새 pane이 활성이다 — 거기에 두 번째 세션을 만들면 그 칸에
    # 배정된다(addSession의 마지막 줄이 switchTo). 이제 A는 첫 칸에, B는
    # 활성 칸(둘째)에 있다 — 그룹이 만들어진 상태이자, "짝(A) 쪽이 아니라
    # B 쪽이 활성"이라는 버그 재현에 필요한 조건이다.
    # place:'pane' — 기본은 새 단독 뷰(탭)라서 분할한 칸이 아니라 새 탭으로 간다(term/session.js, 2026-10-03).
    page.evaluate("() => window.createSession && window.createSession({ place: 'pane' })")
    page.wait_for_timeout(500)
    session_ids = page.evaluate("() => Object.keys(window.allSessions())")
    assert len(session_ids) == 2, f"두 세션이 만들어져야 한다: {session_ids}"
    sid_a, sid_b = session_ids
    try:
        page.wait_for_function(
            "() => document.querySelectorAll('.vt-pane .xterm').length === 2", timeout=15000
        )
        before = page.evaluate(
            """([a, b]) => ({
              panes: document.querySelectorAll('.vt-pane').length,
              aSession: !!Object.values(window.allSessions())[0],
            })""",
            session_ids,
        )
        assert before["panes"] == 2

        # 레일 클릭을 흉내낸다 — A(첫 칸, 지금은 비활성)를 연다.
        page.evaluate("(id) => window.revealSession && window.revealSession(id)", sid_a)
        page.wait_for_timeout(200)

        got = page.evaluate(
            """([a, b]) => {
              const paneOf = (sid) => {
                const w = window.allSessions()[sid];
                return w && w.wrapper ? w.wrapper.closest('.vt-pane')?.dataset.paneId : null;
              };
              return {
                panes: document.querySelectorAll('.vt-pane').length,
                paneA: paneOf(a),
                paneB: paneOf(b),
                activePaneHasA: document.querySelector('.vt-pane.active')
                  ?.contains(window.allSessions()[a]?.wrapper) || false,
              };
            }""",
            session_ids,
        )
        assert got["panes"] == 2, f"분할 자체가 없어지면 안 된다: {got}"
        assert got["paneA"], f"A가 여전히 어느 칸엔가 있어야 한다: {got}"
        assert got["paneB"], f"짝(B)이 트리에서 사라지면 안 된다(이게 버그였다): {got}"
        assert got["paneA"] != got["paneB"], f"둘이 같은 칸에 겹치면 안 된다: {got}"
        assert got["activePaneHasA"], f"A를 열었으니 A가 있는 칸이 활성이어야 한다: {got}"
    finally:
        for sid in session_ids:
            page.evaluate("(id) => window.removeSession && window.removeSession(id)", sid)
        page.wait_for_timeout(300)


def test_파일을_터미널_칸에_끌어다_놓으면_경로가_꽂힌다(isolated_page):
    """R6 — 터미널 칸 드롭은 **올리고 나서 그 칸의 세션에 경로를 붙여넣는다**.

    파일 패널 드롭(위)과 규칙이 갈리는 지점이라 따로 본다. 살아 있는 PTY가
    있어야 붙여넣기가 관찰되므로 전용 브라우저 픽스처를 쓴다 — 실제 터미널을
    렌더링하는 테스트가 공유 Chromium에서 열화되는 문제(픽스처 주석) 때문이다.
    """
    page = isolated_page
    page.evaluate("() => window.createSession && window.createSession()")
    # ⚠ `.vt-pane-body`를 기다리는 것으로는 부족하다 — **빈 pane에도 있다.**
    # 세션이 아직 그 칸에 안 들어왔는데 드롭하면 `_paneSessionId()`가 null이라
    # 업로드만 되고 경로는 안 꽂힌다(CI에서 실제로 그렇게 깨졌다, 로컬은
    # 800ms 대기로 우연히 가려져 있었다). 터미널이 그 칸 안에 실제로 붙었고
    # WS가 열렸는지를 직접 본다.
    page.wait_for_selector(".vt-pane .vt-pane-body .xterm", timeout=20000)
    page.wait_for_function(
        """() => {
          const s = Object.values(window.allSessions())[0];
          return !!(s && s.ws && s.ws.readyState === 1 && s.wrapper);
        }""",
        timeout=20000,
    )
    page.wait_for_timeout(500)   # 셸 프롬프트가 한 번 찍힐 여유
    session_ids = page.evaluate("() => Object.keys(window.allSessions())")
    try:
        name = f"e2e-pane-{int(time.time())}.txt"
        page.evaluate(
            """([name]) => {
              const dt = new DataTransfer();
              dt.items.add(new File(['x'], name, { type: 'text/plain' }));
              const pane = document.querySelector('.vt-pane');
              for (const type of ['dragover', 'drop']) {
                pane.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));
              }
            }""",
            [name],
        )
        # 단계를 나눠 본다: 먼저 **올라갔는지**. 한 번에 버퍼만 기다리면 실패했을
        # 때 "업로드가 안 된 것"과 "경로가 안 꽂힌 것"을 구분할 수 없다.
        page.wait_for_function(
            """async (n) => {
              const r = await fetch('/api/files', { credentials: 'same-origin' });
              const j = await r.json().catch(() => null);
              return !!(j && (j.files || j).some?.((f) => (f.name || '').includes(n)));
            }""",
            arg=name, timeout=15000,
        )

        # 그다음 **경로가 꽂혔는지**. DOM이 아니라 xterm 버퍼를 읽는다 —
        # 렌더러가 WebGL이라 화면은 캔버스고 `.xterm-screen`의 textContent는 비어
        # 있다(실측으로 한 번 헛다리를 짚었다).
        # 줄바꿈으로 접힌 줄(isWrapped)은 이어 붙인다 — 경로가 칸 폭보다 길면 파일 이름이 두 줄에
        # 걸쳐 그려지고, 줄마다 '\n'을 끼우면 이름이 끊겨 못 찾는다(칸 폭에 따라 결과가 갈렸다).
        read_buf = """() => {
          const s = Object.values(window.allSessions())[0];
          const b = s && s.term && s.term.buffer && s.term.buffer.active;
          if (!b) return '';
          let out = '';
          for (let i = 0; i < b.length; i++) {
            const line = b.getLine(i);
            if (!line) continue;
            out += (line.isWrapped ? '' : '\\n') + line.translateToString(true);
          }
          return out;
        }"""
        page.wait_for_function(
            "(n) => { const f = " + read_buf + "; return f().includes(n); }",
            arg=name, timeout=20000,
        )
        screen = page.evaluate(read_buf)
        assert name in screen, screen[-300:]
        # 붙여넣기지 실행이 아니다 — 경로만 들어가고 명령은 안 돌아야 한다.
        assert "command not found" not in screen, f"경로가 실행돼 버렸다: {screen[-300:]}"
    finally:
        for sid in session_ids:
            page.evaluate("(id) => window.removeSession && window.removeSession(id)", sid)
        page.wait_for_timeout(300)


# ── 리디자인 6단계(2026-11) — 오버레이(시안 overlays.html) ─────────────────────
# 합성된 결과(실제 폭·위치·초점)만 본다. 마크업·안전성(글자로만 넣기)은 jsdom 테스트가 본다.

_APPROVAL = {
    "id": "e2e-a1", "kind": "share", "state": "pending",
    "subject": {"kind": "agent", "id": "agent:local/$1:1", "name": "agent-a"},
    "resource": {"id": "session:local/$2:2", "label": "build"},
    "scopes": ["session.read", "session.view"], "conds": {}, "preset": {"id": "view", "label": "보기", "exact": True},
    "elevated": [], "lineage": None, "created": 1, "expires": 99999, "age": 120, "expiresIn": 3600,
    "reason": "두 파일만 고칩니다",
}


def test_경고_토스트는_340_카드로_상태_막대_위_16에_뜬다(page):
    page.evaluate("() => showToast('업로드 실패', 'error', { detail: 'a.m4a', duration: 0, actions: [{ label: '다시', onClick: () => {} }] })")
    page.wait_for_timeout(300)   # 등장 애니메이션(translateY 4px, 120ms)이 끝난 자리를 잰다
    box = page.evaluate("""() => {
      const el = document.querySelector('#vt-toasts .vt-toast');
      const r = el.getBoundingClientRect();
      const hud = document.getElementById('vt-hud').getBoundingClientRect();
      return { w: Math.round(r.width), right: Math.round(innerWidth - r.right), gap: Math.round(hud.top - r.bottom),
               btn: !!el.querySelector('.vt-toast-actions button'), x: !!el.querySelector('.vt-toast-x'),
               radius: getComputedStyle(el).borderTopLeftRadius };
    }""")
    assert box["w"] == 340 and box["right"] == 16 and box["gap"] == 16, box
    assert box["btn"] and box["x"] and box["radius"] == "8px", box


def _hide_onboarding(page):
    # 세션이 없으면 온보딩이 화면을 덮어 클릭이 가려진다 — 이 시험들이 보려는 건 온보딩이 아니다.
    page.evaluate("() => document.getElementById('onboarding')?.remove()")


def test_오류_토스트의_자세히가_그_기록을_펼친_기록_패널을_연다(page):
    _hide_onboarding(page)
    page.evaluate("() => showToast('저장 실패', 'error', { duration: 0 })")
    card = page.locator("#vt-toasts .vt-toast", has_text="저장 실패")
    card.locator("button", has_text="자세히").click()
    page.wait_for_selector("#vt-eventlog .vt-ev-row.open", timeout=10000)
    assert "저장 실패" in page.locator("#vt-eventlog .vt-ev-row.open").inner_text()
    expect(page.locator("#vt-toasts .vt-toast", has_text="저장 실패")).to_have_count(0, timeout=3000)   # 자세히를 누르면 카드는 닫힌다(퇴장 120ms)


def test_상태_막대_메시지를_누르면_닫는_대신_기록_패널이_열린다(page):
    _hide_onboarding(page)
    page.evaluate("() => showToast('복사 끝', 'success')")
    page.wait_for_selector("#vt-hud-msg:not([hidden])", timeout=5000)
    page.locator("#vt-hud-msg").click()
    page.wait_for_selector("#vt-eventlog .vt-ev-row.open", timeout=10000)
    assert "복사 끝" in page.locator("#vt-eventlog .vt-ev-row.open").inner_text()


def test_JS_예외는_기록되고_상태_막대_칩은_패널을_열면_사라진다(page):
    _hide_onboarding(page)
    page.evaluate("() => { setTimeout(() => { throw new Error('e2e-boom') }, 0) }")
    chip = page.locator('#vt-hud [data-chip="log"]')
    chip.wait_for(state="visible", timeout=10000)
    assert "오류" in chip.inner_text()
    chip.click()
    page.wait_for_selector("#vt-eventlog .vt-ev-row", timeout=10000)
    page.locator("#vt-eventlog .vt-ev-row", has_text="e2e-boom").first.click()
    detail = page.locator("#vt-eventlog .vt-ev-pre").first
    assert "e2e-boom" in detail.inner_text(), "스택이 상세에 보인다"
    page.wait_for_selector('#vt-hud [data-chip="log"]', state="detached", timeout=5000)


def test_화면의_오류가_서버_파일에_0600으로_남고_모든_화면_보기에서_읽힌다(page, server):
    if _LOCAL_STATE_DIR is None:
        pytest.skip("외부 서버라 상태 폴더를 볼 수 없다")
    _hide_onboarding(page)
    page.evaluate("() => window.vtLogEvent({ level: 'error', source: 'js', msg: 'e2e-server-copy' })")
    deadline = time.time() + 15
    found = None
    while time.time() < deadline and not found:
        for f in (_LOCAL_STATE_DIR / "client-log").glob("*.jsonl") if (_LOCAL_STATE_DIR / "client-log").exists() else []:
            if "e2e-server-copy" in f.read_text(encoding="utf-8"):
                found = f
        time.sleep(0.3)
    dbg = page.evaluate("() => JSON.stringify([sessionStorage.getItem('vt.eventlog.q'), window.__vtAuthed])")
    assert found, f"2초 모아 보내므로 15초 안에 파일에 있어야 한다 {page.bad_responses} {page.console_errors} {dbg}"
    assert oct(found.stat().st_mode & 0o777) == "0o600"
    assert oct((_LOCAL_STATE_DIR / "client-log").stat().st_mode & 0o777) == "0o700"
    page.keyboard.press("Escape")
    page.evaluate("() => { const f = window.showToast; f('x', 'error', { duration: 0 }); }")
    page.locator("#vt-toasts .vt-toast", has_text="x").locator("button", has_text="자세히").click()
    page.wait_for_selector("#vt-eventlog", timeout=10000)
    page.locator("#vt-eventlog .vt-ev-segbtn", has_text="모든 화면").click()
    page.wait_for_selector("#vt-eventlog .vt-ev-row", timeout=10000)
    assert "e2e-server-copy" in page.locator("#vt-eventlog").inner_text()


def test_승인_창은_채운_버튼_없이_거부에_초점을_두고_바닥_줄이_창_안에_보인다(page):
    page.route("**/api/authz/approvals", lambda r: r.fulfill(status=200, content_type="application/json",
                                                              body=json.dumps({"approvals": [_APPROVAL]})))
    page.reload(wait_until="load")
    page.wait_for_selector(".vt-authz-approval .vt-authz-foot", timeout=15000)
    st = page.evaluate("""() => {
      const card = document.querySelector('.vt-authz-approval .vt-viewer-card');
      const foot = card.querySelector('.vt-authz-foot').getBoundingClientRect();
      const c = card.getBoundingClientRect();
      const solid = [...card.querySelectorAll('.vt-btn')].filter((b) => {
        const bg = getComputedStyle(b).backgroundColor; return !/rgba\\(0, 0, 0, 0\\)|transparent/.test(bg) && b.classList.contains('solid');
      }).length;
      return { w: Math.round(c.width), solid, focus: document.activeElement && document.activeElement.dataset.act,
               footInside: foot.bottom <= c.bottom + 1 && foot.top >= c.top, head: Math.round(card.querySelector('.vt-viewer-head').getBoundingClientRect().height) };
    }""")
    assert st["w"] == 560 and st["solid"] == 0 and st["focus"] == "deny", st
    assert st["footInside"] and st["head"] == 48, st


_MSG_APPROVAL = {
    "id": "ms-e2e1", "kind": "msg", "state": "pending",
    "subject": {"kind": "agent", "id": "agent:local/$1:1", "name": "agent-a"},
    "resource": {"id": "msg:local/$2:2", "label": "build"},
    "scopes": ["msg.send"], "conds": {}, "preset": None, "elevated": [], "lineage": None,
    "created": 1, "expires": 99999, "age": 30, "expiresIn": 86000,
    "held": [{"id": "aaaaaaaaaaaa", "text": "스키마 이전이 끝났습니다. tenant_id 열이 새로 생겼습니다."}], "heldCount": 1,
}


def test_맡아_둔_메시지는_승인_창에_보이고_전달하면_알림이_뜬다(page):
    page.route("**/api/authz/approvals", lambda r: r.fulfill(status=200, content_type="application/json",
                                                              body=json.dumps({"approvals": [_MSG_APPROVAL]})))
    sent = []

    def decide(route):
        sent.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=200, content_type="application/json", body=json.dumps(
            {"ok": True, "id": "ms-e2e1", "kind": "msg", "state": "allowed", "request": {}, "grant": None,
             "allowed": True, "released": 1}))
    page.route("**/api/authz/approvals/ms-e2e1/decision", decide)
    page.reload(wait_until="load")
    page.wait_for_selector(".vt-authz-approval .vt-authz-held", timeout=15000)
    body = page.locator(".vt-authz-approval .vt-authz-approval-body").inner_text()
    assert "맡아 둔 메시지 1건" in body and "tenant_id" in body
    labels = page.locator(".vt-authz-approval [data-act]").all_inner_texts()
    assert labels == ["버리기", "전달", "이 상대는 이 세션 동안 바로 받기"], labels
    foot_ok = page.evaluate("""() => {
      const card = document.querySelector('.vt-authz-approval .vt-viewer-card').getBoundingClientRect();
      const foot = document.querySelector('.vt-authz-approval .vt-authz-foot').getBoundingClientRect();
      return foot.bottom <= card.bottom + 1 && foot.right <= card.right + 1;
    }""")
    assert foot_ok
    _shot(page, "msg-held-approval")
    assert page.evaluate("() => document.elementFromPoint(10, 450)?.classList.contains('vt-authz-approval')")
    page.mouse.click(10, 450)                      # 배경(카드 밖)을 눌러도 승인 창은 닫히지 않는다
    page.wait_for_timeout(300)
    assert page.locator(".vt-authz-approval .vt-authz-held").is_visible()
    page.wait_for_timeout(500)                     # 오조작 방지 무장(400ms)
    page.unroute("**/api/authz/approvals")
    page.route("**/api/authz/approvals", lambda r: r.fulfill(status=200, content_type="application/json",
                                                              body=json.dumps({"approvals": []})))
    page.locator('.vt-authz-approval [data-act="once"]').click()
    # 성공 알림은 넓은 화면에서 카드가 아니라 상태 막대 칸(#vt-hud-msg)에 뜬다(ui/toast.js hudLine).
    page.wait_for_function("""() => [...document.querySelectorAll('#vt-hud-msg, #vt-toasts .vt-toast')]
      .some(el => !el.hidden && el.textContent.includes('메시지 1건을 전달했습니다'))""", timeout=5000)
    assert sent == [{"decision": "allow", "choice": "once"}]


def test_공유_및_권한_창에서_메시지_받기를_고른다(page):
    state = {"policy": "auto"}
    puts = []

    def inbound(route):
        if route.request.method == "PUT":
            b = json.loads(route.request.post_data or "{}")
            puts.append(b)
            state["policy"] = b["policy"]
        route.fulfill(status=200, content_type="application/json", body=json.dumps(
            {"ok": True, "session": "fua-e2e", "enforced": True, "policy": state["policy"],
             "why": "receiver_unknown" if state["policy"] == "auto" else "policy", "effective": "hold"}))
    page.route("**/api/authz/inbound**", inbound)
    page.wait_for_function("() => typeof window.vtSessionAccess === 'function'", timeout=15000)
    page.evaluate("() => { window.vtSessionAccess('fua-e2e', null); }")   # 창이 닫힐 때까지 안 끝나는 Promise라 기다리지 않는다
    # select는 앱의 드롭다운(ui/select.js)으로 바뀌어 그려진다 — 사람처럼 버튼을 눌러 고른다.
    dd = page.locator(".vt-session-inbound button.vt-dd")
    dd.wait_for(state="visible", timeout=10000)
    page.wait_for_function("() => !document.querySelector('.vt-session-inbound select').disabled", timeout=10000)
    assert "아직 몰라" in page.locator(".vt-session-inbound").inner_text()
    dd.click()
    page.locator(".vt-dd-list [role=option]", has_text="받지 않기").click()
    page.wait_for_function("() => document.querySelector('.vt-session-inbound').textContent.includes('받지 않습니다')", timeout=5000)
    assert puts == [{"session": "fua-e2e", "policy": "refuse"}]
    w = page.evaluate("""() => {
      const card = document.querySelector('.vt-share-dialog .vt-viewer-card') || document.querySelector('.vt-share-dialog');
      const b = document.querySelector('.vt-session-inbound button.vt-dd');
      const txt = b.querySelector('.vt-dd-text');
      const s = b.getBoundingClientRect();
      const c = card.getBoundingClientRect();
      return { inside: s.left >= c.left && s.right <= c.right + 1, clipped: txt.scrollWidth > txt.clientWidth + 1,
               label: txt.textContent };
    }""")
    assert w["inside"] and not w["clipped"] and w["label"] == "받지 않기", w
    _shot(page, "session-access-inbound")


def test_음성_패널은_440으로_마이크_옆에_열리고_화면_밖으로_안_나간다(page):
    # 음성 상태 패널은 인증 뒤 지연 청크(voice-status)가 액션을 등록한다 — 등록을 기다린 뒤 연다.
    page.wait_for_function("() => !!(window.getAction && window.getAction('voice.status'))", timeout=15000)
    page.evaluate("() => window.getAction('voice.status')()")
    page.wait_for_selector("#voice-status-panel:not([hidden])", timeout=5000)
    page.evaluate("""() => {
      window.dispatchEvent(new CustomEvent('vt:voice-stage', { detail: { phase: 'recording', target: 'x' } }));
      window.dispatchEvent(new CustomEvent('vt:voice-partial', { detail: { text: '부분 결과 '.repeat(20), clipped: false } }));
    }""")
    g = page.evaluate("""() => {
      const p = document.getElementById('voice-status-panel').getBoundingClientRect();
      const m = document.getElementById('mic-btn-wrap').getBoundingClientRect();
      return { w: Math.round(p.width), left: Math.round(p.left), micRight: Math.round(m.right), bottom: p.bottom, h: innerHeight,
               bars: document.querySelectorAll('#voice-meter .vt-voice-bar').length };
    }""")
    # 마이크가 보이면(음성 기능이 켜진 서버) 그 바로 오른쪽, 아니면(격리 서버의 음성 게이트) 화면 왼쪽 12.
    assert g["w"] == 440 and g["left"] == (g["micRight"] + 8 if g["micRight"] else 12), g
    assert g["bottom"] <= g["h"] and g["bars"] == 24, g


# ── N35 §6 dock ───────────────────────────────────────────────────────────

def test_활동_막대가_문서대로_그려진다(page):
    """세션 | 변경 | 파일 | 큐 | 첨부 | 스니펫 | (포트) | (사용량) | 시스템 — capability가 없는 활동은
    아예 없다. 세로 탭 목록이고, 아래 무리(MCP · 음성 · 설정)는 탭이 아니다."""
    page.wait_for_selector('#vt-activitybar [role="tab"]', timeout=10000)
    shape = page.evaluate(
        """() => {
          const list = document.querySelector('#vt-activitybar [role="tablist"]');
          const bar = document.getElementById('vt-activitybar').getBoundingClientRect();
          const tabs = [...list.querySelectorAll('[role="tab"]')];
          return {
            orient: list.getAttribute('aria-orientation'),
            labels: tabs.map((t) => t.getAttribute('aria-label')),
            barW: Math.round(bar.width),
            itemH: Math.round(tabs[0].getBoundingClientRect().height),
            tabsInBottom: document.querySelectorAll('.vt-act-bottom [role="tab"]').length,
            settings: !!document.querySelector('.vt-act-bottom .vt-act-settings'),
          };
        }"""
    )
    assert shape["orient"] == "vertical", shape
    assert shape["labels"][:4] == ["세션", "변경", "파일", "큐"], shape
    assert shape["labels"][-1] == "시스템", shape
    assert shape["barW"] == 48 and shape["itemH"] == 44, shape
    assert shape["tabsInBottom"] == 0 and shape["settings"], shape


def test_작업대_기본_폭과_본문_패딩이_티어와_접힘을_따라간다(page):
    """§5에서 실제로 났던 버그의 작업대 판: 접거나 폭이 바뀌었는데 body padding이 옛 폭 그대로면
    화면에 빈 띠가 생기거나 칸이 사이드바 밑으로 들어간다. 저장값이 없는 기기에서
    wide(1440)는 펼침 360, 접으면 세션 48px 띠, regular(900)는 min(저장 폭, 260, 40vw)."""
    page.set_viewport_size(WIDE)
    page.wait_for_function("() => document.documentElement.dataset.vtSide === 'open'", timeout=10000)
    page.wait_for_timeout(200)
    measure = """() => ({
        mode: document.documentElement.dataset.vtSide,
        side: Math.round(document.getElementById('vt-side').getBoundingClientRect().width),
        wb: Math.round(document.getElementById('vt-workbench').getBoundingClientRect().width),
        padL: getComputedStyle(document.body).paddingLeft,
        padR: getComputedStyle(document.body).paddingRight,
      })"""
    got = page.evaluate(measure)
    assert got["wb"] == 48 + 360, got
    assert got["padL"] == "408px", f"본문 패딩이 사이드바 폭을 안 따라간다: {got}"
    assert got["padR"] == "0px", f"오른쪽 dock 자리가 남았다: {got}"

    _dock_tab(page, "세션").click()   # 펼친 세션 재클릭 = 48px 띠
    page.wait_for_function("() => document.documentElement.dataset.vtSide === 'strip'", timeout=5000)
    got = page.evaluate(measure)
    assert got["wb"] == 96 and got["padL"] == "96px", got

    _dock_tab(page, "세션").click()
    page.wait_for_function("() => document.documentElement.dataset.vtSide === 'open'", timeout=5000)
    page.set_viewport_size(REGULAR)
    page.wait_for_timeout(300)
    got = page.evaluate(measure)
    assert got["wb"] == 48 + 260 and got["padL"] == "308px", f"regular 상한 260이 안 걸렸다: {got}"


def test_regular는_저장값이_없으면_사이드바가_접힌_채로_시작한다(page):
    page.set_viewport_size(REGULAR)
    page.reload()
    page.wait_for_function("() => !!document.documentElement.dataset.vtSide", timeout=20000)
    page.wait_for_timeout(200)
    mode = page.evaluate("() => document.documentElement.dataset.vtSide")
    assert mode == "strip", f"regular는 저장값이 없으면 접힘(세션 띠)으로 시작해야 한다: {mode}"


def test_dock_탭을_누르면_그_패널이_dock_안에_마운트된다(page):
    """모달 backdrop이 아니라 사이드바의 dock 본문에 들어가는가(패널 렌더러 재사용의 핵심).
    같은 활동을 다시 누르면 접힌다(도구는 0) — 진입점을 이중화하지 않기 위한 규칙."""
    _open_dock(page, "큐")
    got = page.evaluate(
        """() => {
             const q = document.getElementById('vt-queue');
             const dockBody = document.querySelector('#vt-dock .vt-dock-body');
             return { exists: !!q, inDock: !!(q && dockBody && dockBody.contains(q)),
                      backdrop: !!(q && q.classList.contains('vt-viewer-backdrop')),
                      inside: !!(q && q.getBoundingClientRect().right <= document.getElementById('vt-dock').getBoundingClientRect().right + 1) };
           }"""
    )
    assert got["exists"], "큐 탭을 눌렀는데 패널이 안 생겼다"
    assert got["inDock"], f"패널이 dock 본문 밖에 있다: {got}"
    assert not got["backdrop"], "dock 안인데 모달 backdrop 클래스가 붙었다"
    assert got["inside"], f"패널이 dock 폭을 넘는다: {got}"

    # 같은 활동 재클릭 = 접기(도구는 0)
    _dock_tab(page, "큐").click()
    page.wait_for_function(
        "() => document.documentElement.dataset.vtSide === 'closed'", timeout=5000
    )
    assert page.evaluate("() => !document.getElementById('vt-queue')"), "접었는데 패널이 남았다"


def test_dock_탭을_페인으로_끌어내면_그_칸이_패널_칸이_되고_dock은_접힌다(page):
    """N4 3단계 — dock 탭 → pane 드래그.

    브라우저 없이 못 보는 것이 둘이다. 첫째, **네이티브 HTML5 DnD가 실제로
    성립하는가** — `draggable` 속성, `dataTransfer` mime, 드롭 타겟의
    `preventDefault`가 하나라도 어긋나면 jsdom에서는 티가 안 나고 실브라우저에서만
    조용히 아무 일도 안 일어난다. 둘째, 5구역 판정이 **실제 좌표**로 돌아가는가
    (`computeDropZone`의 단위 테스트는 가짜 rect를 쓴다).

    시작 상태로 뷰어 칸을 먼저 연다. 세션이 0개면 온보딩이 화면 전체를 덮어
    (position:fixed·z-index:500) pane이 드롭을 받을 수 없다 — 뷰어/패널 칸이
    하나라도 생기면 `body.vt-has-viewer-pane`이 그걸 눌러준다(panes.js).
    PTY를 띄우지 않고 그 상태를 만드는 가장 싼 방법이다."""
    page.evaluate("(p) => window.openFileInPane(p)", str(ROOT / "VERSION"))
    page.wait_for_selector(".vt-pane-viewer", timeout=15000)

    _open_dock(page, "큐")
    tab = _dock_tab(page, "큐")
    pane = page.locator(".vt-pane").first
    box = pane.bounding_box()

    # 오른쪽 가장자리(폭의 10% 지점) = 그 방향으로 분할. 가운데였다면 교체다.
    tab.drag_to(pane, target_position={"x": box["width"] * 0.9, "y": box["height"] / 2})

    page.wait_for_selector(".vt-pane-body .vt-pane-panel-root", timeout=15000)
    got = page.evaluate(
        """() => {
          const root = document.querySelector('.vt-pane-body .vt-pane-panel-root');
          const pane = root.closest('.vt-pane');
          const panes = [...document.querySelectorAll('.vt-pane')];
          const pr = pane.getBoundingClientRect();
          return {
            id: root.id,
            panes: panes.length,
            // 분할이면 패널 칸이 **오른쪽**에 와야 한다.
            isRightmost: panes.every((p) => p.getBoundingClientRect().left <= pr.left + 1),
            head: pane.querySelector('.vt-pane-name')?.textContent.trim(),
            dockCollapsed: document.documentElement.dataset.vtSide === 'closed',
            stillInDock: !!document.querySelector('#vt-dock .vt-dock-body #vt-queue'),
            overflow: [...root.querySelectorAll('*')].filter((el) => {
              const r = el.getBoundingClientRect();
              if (!r.width && !r.height) return false;
              return r.right > pr.right + 1 || r.left < pr.left - 1;
            }).length,
          };
        }"""
    )
    assert got["id"].startswith("vt-queue--pane-"), f"pane 인스턴스 id 규칙이 깨졌다: {got}"
    assert got["panes"] == 2, f"오른쪽 가장자리 드롭인데 분할이 안 됐다: {got}"
    assert got["isRightmost"], f"새 칸이 오른쪽에 안 왔다: {got}"
    assert got["head"] == "큐", f"pane 헤더 이름이 패널 라벨이 아니다: {got}"
    # 끌어낸 탭이 dock에 그대로 남아 있으면 같은 화면이 두 곳에 뜬다.
    assert got["dockCollapsed"], f"끌어냈는데 dock이 안 접혔다: {got}"
    assert not got["stillInDock"], f"dock 본문에 큐가 남았다: {got}"
    assert got["overflow"] == 0, f"패널 내용이 pane 밖으로 넘쳤다: {got}"


def test_dock_소스컨트롤_탭이_저장소_상태를_읽어온다(page):
    """40 §3 — 머리말(저장소·브랜치)과 목록이 실제 API 응답으로 채워지는가."""
    _open_dock(page, "변경")
    page.wait_for_selector("#vt-dock-scm .vt-vw-git", timeout=15000)
    # 머리말(status)과 커밋 기록(log)은 **서로 다른 요청**이라 따로 도착한다.
    # 패널이 진짜 지연 청크가 된 뒤로는 둘 사이 간격이 눈에 띄게 벌어져서,
    # 기다리지 않으면 log가 0인 순간을 잡는다(실측 3회 중 1회).
    # 기다림과 읽기를 한 번에 한다 — 행이 보인 뒤 따로 읽으면, 그 사이 패널이 목록을 다시 그리며 잠깐 비운 순간을 잡았다(CI 2026-10-19).
    got = page.wait_for_function(
        """() => {
             const log = document.querySelectorAll('#vt-dock-scm .vt-vw-crow').length;
             const head = document.querySelector('#vt-scm-head')?.innerText || '';
             if (!log || !head.trim()) return null;
             return { head, log, inDock: !!document.querySelector('#vt-dock .vt-dock-body #vt-dock-scm') };
           }""",
        timeout=15000,
    ).json_value()
    assert got["inDock"], "소스컨트롤 패널이 dock 밖에 있다"
    assert got["log"] > 0, f"커밋 기록이 비었다: {got}"
    assert got["head"].strip(), "머리말이 비었다 — 저장소를 못 찾았다"


def test_dock_소스컨트롤_stage_commit은_실동작하고_push_PR은_렌더되지_않는다(page):
    """40 §5 · ADR-27 — 2.1.1: stage/unstage/커밋은 ambient git로 실제 동작.
    push·PR/MR 버튼과 계정 칩은 렌더 자체가 없다(disabled로도 남기지 않는다)."""
    _open_dock(page, "변경")
    page.wait_for_selector("#vt-dock-scm .vt-vw-git", timeout=15000)
    # 머리말(status)과 커밋 기록(log)은 **서로 다른 요청**이라 따로 도착한다.
    # 패널이 진짜 지연 청크가 된 뒤로는 둘 사이 간격이 눈에 띄게 벌어져서,
    # 기다리지 않으면 log가 0인 순간을 잡는다(실측 3회 중 1회).
    page.wait_for_selector("#vt-dock-scm .vt-vw-crow", timeout=15000)
    got = page.evaluate(
        """() => {
             const texts = [...document.querySelectorAll('#vt-dock-scm button')]
               .map((b) => b.textContent.trim().toLowerCase());
             const gact = document.querySelector('#vt-dock-scm .vt-vw-gact');
             return {
               texts,
               hasAccountChip: !!document.querySelector('.vt-scm-account'),
               hasFoot: !!document.querySelector('.vt-scm-foot'),
               hasCommitBox: !!document.querySelector('#vt-dock-scm .vt-vw-gmsg'),
               stageDisabled: gact ? gact.disabled : null,
             };
           }"""
    )
    assert not any("push" in t for t in got["texts"]), got["texts"]
    assert not any("pr" in t and "만들기" in t for t in got["texts"]), got["texts"]
    assert not got["hasAccountChip"], "ADR-27로 폐기된 계정 칩이 남아있다"
    assert not got["hasFoot"], "ADR-27로 폐기된 push/PR 버튼 줄(.vt-scm-foot)이 남아있다"
    assert got["hasCommitBox"], "커밋 입력창이 없다 — readOnly가 아직 true인 듯하다"
    if got["stageDisabled"] is not None:
        assert got["stageDisabled"] is False, "스테이지 +/− 버튼이 아직 비활성이다"


def test_dock_소스컨트롤_파일_클릭시_뷰어로_연다(page):
    """40 §5 — 파일 행의 「뷰어」 버튼이 파일을 연다. ADR-44부터 표면 설정을 따르므로
    기본값(sheet)에서는 오버레이로 열린다. 변경된 파일이 없으면 건너뛴다."""
    _open_dock(page, "변경")
    page.wait_for_selector("#vt-dock-scm .vt-vw-git", timeout=15000)
    # 머리말(status)과 커밋 기록(log)은 **서로 다른 요청**이라 따로 도착한다.
    # 패널이 진짜 지연 청크가 된 뒤로는 둘 사이 간격이 눈에 띄게 벌어져서,
    # 기다리지 않으면 log가 0인 순간을 잡는다(실측 3회 중 1회).
    page.wait_for_selector("#vt-dock-scm .vt-vw-crow", timeout=15000)
    open_btns = page.locator("#vt-dock-scm .vt-vw-gopen")
    if open_btns.count() == 0:
        pytest.skip("작업 트리가 깨끗해 열어볼 파일이 없다")
    # 2026-09-17 — 행 액션은 hover/focus에서만 드러난다(visibility). 사람이 하는
    # 순서 그대로 행에 마우스를 올리고 누른다 — 검사를 느슨하게 바꾸는 게
    # 아니라, "hover하면 진짜로 드러나고 눌린다"를 하나 더 본다.
    open_btns.first.locator("xpath=..").hover()
    expect(open_btns.first).to_be_visible()
    open_btns.first.click()
    page.wait_for_selector("#vt-file .vt-vw-code-pane", timeout=15000)


def test_dock_소스컨트롤_diff_줄에서_큐_코멘트가_열린다(page):
    """40 §3의 「줄 클릭 → 큐에 코멘트」. 2.0 뷰어의 같은 코드를 dock에서
    그대로 쓰는지 실제 클릭으로 확인한다 — 변경된 파일이 없으면 건너뛴다."""
    _open_dock(page, "변경")
    page.wait_for_selector("#vt-dock-scm .vt-vw-git", timeout=15000)
    # 머리말(status)과 커밋 기록(log)은 **서로 다른 요청**이라 따로 도착한다.
    # 패널이 진짜 지연 청크가 된 뒤로는 둘 사이 간격이 눈에 띄게 벌어져서,
    # 기다리지 않으면 log가 0인 순간을 잡는다(실측 3회 중 1회).
    page.wait_for_selector("#vt-dock-scm .vt-vw-crow", timeout=15000)
    rows = page.locator("#vt-dock-scm .vt-vw-gsec .vt-vw-grow")
    if rows.count() == 0:
        pytest.skip("작업 트리가 깨끗해 diff를 열 파일이 없다")
    rows.first.click()
    page.wait_for_selector("#vt-dock-scm .vt-vw-dl", timeout=15000)
    page.locator("#vt-dock-scm .vt-vw-dl").first.click()
    page.wait_for_selector("#vt-dock-scm .vt-vw-annotate", timeout=5000)
    # 되돌아가기 — dock은 한 탭 안에서 상태↔diff를 오간다(모달을 새로 안 띄운다)
    page.locator("#vt-dock-scm .vt-vw-cback").first.click()
    page.wait_for_selector("#vt-dock-scm .vt-vw-git", timeout=15000)


def test_도구_패널이_정돈_치수를_쓴다(page):
    """리디자인 5단계(시안 panels.html) — 모든 도구 패널이 같은 머리 40, 구역 머리 28, 행 36을 쓰고
    본문 바탕이 사이드바와 같은 bg-1이다. 캐스케이드(legacy가 components를 이김)가 실제로 합성된 결과라
    토큰 계산 테스트로는 못 본다."""
    def measure(sel):
        return page.evaluate(
            """(sel) => {
              const root = document.querySelector(sel);
              if (!root) return null;
              const h = (q) => { const e = root.querySelector(q); return e ? Math.round(e.getBoundingClientRect().height) : null; };
              const body = root.querySelector('.vt-vw-body');
              // 사이드바 바탕 = bg-1(#vt-side 자신은 투명하고 안쪽 면이 칠한다) — 토큰 값을 그대로 잰다.
              const probe = document.createElement('i');
              probe.style.background = 'var(--color-bg-1)';
              document.body.appendChild(probe);
              const sideBg = getComputedStyle(probe).backgroundColor;
              probe.remove();
              return { head: h('.vt-viewer-head'), sec: h('.vt-psec'), row: h('.vt-prow'),
                       bodyBg: body && getComputedStyle(body).backgroundColor, sideBg };
            }""", sel)

    _open_dock(page, "변경")
    page.wait_for_selector("#vt-dock-scm .vt-vw-crow", timeout=15000)
    got = measure("#vt-dock-scm")
    assert got["head"] == 40, got
    assert got["sec"] == 28, got
    assert got["row"] == 36, got
    assert got["bodyBg"] == got["sideBg"], f"패널 본문 바탕이 사이드바와 다르다: {got}"
    # 커밋 행은 해시(acc mono) · 제목 · 시각 — 시각 칸이 행 안에 남아 있어야 한다(꼬리표가 밀어내지 않는다).
    fits = page.evaluate(
        """() => {
          const row = document.querySelector('#vt-dock-scm .vt-vw-crow');
          const t = row.querySelector('.vt-vw-ctime');
          return !!t && t.getBoundingClientRect().right <= row.getBoundingClientRect().right + 1;
        }""")
    assert fits, "커밋 행의 시각이 행 밖으로 밀렸다"
    for label, sel in (("큐", "#vt-queue"), ("첨부", "#vt-files"), ("스니펫", "#vt-snippets"), ("시스템", "#vt-system")):
        _open_dock(page, label)
        page.wait_for_selector(f"#vt-dock {sel} .vt-viewer-head", timeout=15000)
        got = measure(sel)
        assert got["head"] == 40, (label, got)


def test_dock_소스컨트롤_diff_줄_글자는_기본색이고_부호만_상태색이다(page):
    """DESIGN.md §2 — diff 줄 글자는 term-fg, 초록·빨강은 +/− 부호(와 바뀐 낱말)에만. 줄 전체를 상태색 글자로
    그리면 notepad·vscode 틴트 위에서 4.5:1을 못 맞춘다. 작업 트리가 깨끗하면 건너뛴다."""
    _open_dock(page, "변경")
    page.wait_for_selector("#vt-dock-scm .vt-vw-crow", timeout=15000)
    rows = page.locator("#vt-dock-scm .vt-vw-gsec .vt-vw-grow")
    if rows.count() == 0:
        pytest.skip("작업 트리가 깨끗해 diff를 열 파일이 없다")
    rows.first.click()
    page.wait_for_selector("#vt-dock-scm .vt-vw-dl", timeout=15000)
    got = page.evaluate(
        """() => {
          const probe = document.createElement('span');
          probe.style.color = 'var(--color-term-fg)';
          document.body.appendChild(probe);
          const fg = getComputedStyle(probe).color;
          probe.remove();
          const line = document.querySelector('#vt-dock-scm .vt-vw-dl.add, #vt-dock-scm .vt-vw-dl.del');
          if (!line) return null;
          return { fg, tx: getComputedStyle(line.querySelector('.vt-vw-tx')).color,
                   sign: getComputedStyle(line.querySelector('.vt-vw-sign')).color,
                   nums: line.querySelectorAll('.vt-vw-no').length };
        }""")
    if got is None:
        pytest.skip("추가·삭제 줄이 없는 diff다")
    assert got["tx"] == got["fg"], got
    assert got["sign"] != got["fg"], got
    assert got["nums"] == 1, f"줄 번호 열은 하나다: {got}"


def test_dock_소스컨트롤_큰_diff는_보이는_줄만_그리고_스크롤해도_지시_상자가_남는다(page):
    """파일 개편 단계 9 — diff 가상 목록. 400행이 넘는 diff는 보이는 줄만 DOM에 있고, 스크롤하면 그 자리의 줄이
    그려지며, 열어 둔 「이 줄에 지시…」 상자는 그 줄이 화면 밖으로 나가도 쓰던 글자와 함께 남는다. 문맥 줄은 lezer
    `tok-*`로 칠해진다(hljs 제거). 작업 트리에 400행 넘는 diff가 없으면 건너뛴다."""
    _open_dock(page, "변경")
    page.wait_for_selector("#vt-dock-scm .vt-vw-crow", timeout=15000)
    rows = page.locator("#vt-dock-scm .vt-vw-gsec .vt-vw-grow")
    if rows.count() == 0:
        pytest.skip("작업 트리가 깨끗해 diff를 열 파일이 없다")
    rows.first.click()
    page.wait_for_selector("#vt-dock-scm .vt-vw-dlines .vt-vw-dl", timeout=15000)
    info = page.evaluate(
        """() => {
          const box = document.querySelector('#vt-dock-scm .vt-vw-dlines');
          return { h: parseFloat(box.style.height), drawn: box.querySelectorAll('.vt-vw-dl, .vt-vw-hunk').length };
        }""")
    if info["h"] <= 400 * 20:
        pytest.skip(f"diff가 작아 전부 그린다: {info}")
    assert info["drawn"] < 200, f"큰 diff인데 행을 너무 많이 그렸다: {info}"
    # 스크롤만으로(다른 신호 없이) 그 자리의 줄이 그려진다 — 스크롤 상자는 diff를 그린 칸(.vt-vw-body) 자신이다.
    scroll_to = """async (where) => {
          const box = document.querySelector('#vt-dock-scm .vt-vw-dlines');
          const sc = box.closest('.vt-vw-body');
          sc.scrollTop = where === 'end' ? sc.scrollHeight : 0;
          await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
          const tops = [...box.querySelectorAll('.vt-vw-dl, .vt-vw-hunk')].map((e) => parseFloat(e.style.top));
          return { h: parseFloat(box.style.height), minTop: Math.min(...tops), maxTop: Math.max(...tops),
                   drawn: box.querySelectorAll('.vt-vw-dl, .vt-vw-hunk').length,
                   annot: box.querySelector('.vt-vw-annotate textarea')?.value ?? null };
        }"""
    got = page.evaluate(scroll_to, "end")
    assert got["maxTop"] >= got["h"] - 100, f"스크롤한 자리의 줄이 그려지지 않았다: {got}"
    assert got["minTop"] > 1000, f"화면 밖 위쪽 줄이 DOM에 남아 있다: {got}"
    assert got["drawn"] < 200, got
    # 보이는 마지막 줄에 지시 상자를 열고 글자를 쓴다(playwright click은 행 가운데로 가로 스크롤하므로 DOM click).
    page.evaluate("() => { const r = [...document.querySelectorAll('#vt-dock-scm .vt-vw-dlines .vt-vw-dl')]; "
                  "r.sort((a, b) => parseFloat(b.style.top) - parseFloat(a.style.top)); r[5].click(); }")
    ta = page.locator("#vt-dock-scm .vt-vw-annotate textarea")
    ta.fill("가상 목록 확인")
    # 맨 위로 — 그 줄은 화면 밖으로 나가 지워지지만 상자는 쓰던 글자와 함께 남는다.
    got = page.evaluate(scroll_to, "top")
    assert got["minTop"] == 0, f"맨 위 줄이 그려지지 않았다: {got}"
    assert got["annot"] == "가상 목록 확인", f"화면 밖으로 나간 줄의 지시 상자가 사라졌다: {got}"
    # 문맥 줄 하이라이트(편집기 청크의 언어 팩) — 언어를 아는 파일일 때만 본다.
    path = page.locator("#vt-dock-scm .vt-psub-file").first.get_attribute("title") or ""
    if path.rsplit(".", 1)[-1] in ("js", "py", "ts", "tsx", "css", "json", "md", "go", "java"):
        page.wait_for_function(
            "() => !!document.querySelector('#vt-dock-scm .vt-vw-dl:not(.add):not(.del) .vt-vw-tx [class^=\"tok-\"]')",
            timeout=15000)


def test_사이드바_폭_리사이저가_범위를_지킨다(page):
    """240~480. 드래그로 그 밖으로 못 나간다 — 나가면 칸이 죽거나 사이드바가 빈다."""
    _open_dock(page, "큐")
    box = page.locator("#vt-side .vt-side-resizer").bounding_box()
    assert box, "리사이저가 렌더되지 않았다"
    for dx in (900, -600):   # 넓히는 쪽 · 좁히는 쪽 둘 다 끝까지
        page.mouse.move(box["x"] + 3, box["y"] + 200)
        page.mouse.down()
        page.mouse.move(box["x"] + 3 + dx, box["y"] + 200, steps=8)
        page.mouse.up()
        page.wait_for_timeout(150)
        w = page.evaluate("() => Math.round(document.getElementById('vt-side').getBoundingClientRect().width)")
        assert 239 <= w <= 481, f"사이드바 폭이 범위를 벗어났다: {w}px (dx={dx})"
        box = page.locator("#vt-side .vt-side-resizer").bounding_box()


# 리디자인 1단계 — 폭을 끄는 동안 터미널 fit을 미루는가(옛 레일·dock 리사이저는 onStart가 비어 있어
# 매 프레임 refit·WS resize가 나갔다), 활동을 바꿔도 칸 크기가 그대로인가(폭 공유).
# WS resize는 페이지의 WebSocket.send를 감싸 `{"type":"resize"}` 프레임만 소켓 URL별로 센다.
_WS_RESIZE_SPY = """
(() => {
  if (window.__vtResizeSpy) return;
  const counts = {};
  window.__vtResizeSpy = counts;
  const send = WebSocket.prototype.send;
  WebSocket.prototype.send = function (data) {
    try {
      if (typeof data === 'string' && data.includes('"resize"')) {
        const m = JSON.parse(data);
        if (m && m.type === 'resize') counts[this.url] = (counts[this.url] || 0) + 1;
      }
    } catch (_) {}
    return send.call(this, data);
  };
})();
"""


def _resize_counts(page) -> dict:
    return page.evaluate("() => ({ ...(window.__vtResizeSpy || {}) })")


def _open_terminal_with_spy(page):
    """세션 하나를 칸에 올리고 첫 fit이 끝날 때까지 기다린다. 반환: 만든 세션 id들."""
    page.evaluate(_WS_RESIZE_SPY)
    page.evaluate("() => window.createSession && window.createSession()")
    page.wait_for_selector(".vt-pane .vt-pane-body .xterm", timeout=15000)
    page.wait_for_function("() => Object.keys(window.__vtResizeSpy || {}).length > 0", timeout=15000)
    page.wait_for_timeout(800)   # PTY 연결 + 첫 fit + 부팅 뒤 늦은 배치가 가라앉을 때까지
    return page.evaluate("() => Object.keys(window.allSessions())")


def _cleanup_sessions(page, session_ids):
    for sid in session_ids:
        page.evaluate("(id) => window.removeSession && window.removeSession(id)", sid)
    page.wait_for_timeout(300)


def test_사이드바_폭을_끌어도_칸마다_WS_resize는_놓은_뒤_한_번이다(isolated_page):
    page = isolated_page
    page.wait_for_function("() => document.documentElement.dataset.vtSide === 'open'", timeout=10000)
    session_ids = _open_terminal_with_spy(page)
    try:
        before = _resize_counts(page)
        box = page.locator("#vt-side .vt-side-resizer").bounding_box()
        assert box, "리사이저가 없다"
        page.mouse.move(box["x"] + 3, box["y"] + 300)
        page.mouse.down()
        # 20px씩 6프레임 — 매 프레임 fit하던 옛 동작이면 칸마다 여러 번 나간다.
        for i in range(1, 7):
            page.mouse.move(box["x"] + 3 - 20 * i, box["y"] + 300)
            page.wait_for_timeout(40)
        during = _resize_counts(page)
        page.mouse.up()
        page.wait_for_timeout(700)
        after = _resize_counts(page)
        panes = page.evaluate("() => document.querySelectorAll('.vt-pane .vt-pane-body .xterm').length")
        sent = {u: after.get(u, 0) - before.get(u, 0) for u in after}
        assert during == before, f"끄는 동안 resize가 나갔다: {before} → {during}"
        assert all(n <= 1 for n in sent.values()), f"칸마다 최대 1번이어야 한다: {sent}"
        assert sum(sent.values()) >= 1, f"폭이 120px 줄었는데 resize가 한 번도 안 나갔다: {sent}"
        assert len([n for n in sent.values() if n]) <= panes, (sent, panes)
        print(f"WS resize(드래그): {sent}, 칸 {panes}")
    finally:
        _cleanup_sessions(page, session_ids)


def test_도구를_오른쪽에_고정하고_풀면_칸마다_WS_resize는_한_번씩이다(isolated_page):
    """리디자인 9단계 — 오른쪽 고정 사이드바. wide에서 300을 차지하고(body padding-right), 고정·해제는 패널을
    다시 열지 않고 옮기며, 칸 폭이 바뀌는 두 번 모두 칸마다 resize가 최대 한 번이어야 한다(refit 게이트)."""
    page = isolated_page
    page.wait_for_function("() => document.documentElement.dataset.vtSide === 'open'", timeout=10000)
    session_ids = _open_terminal_with_spy(page)
    try:
        _open_dock(page, "변경")
        page.wait_for_selector("#vt-dock-scm .vt-dock-pin", timeout=10000)
        before = _resize_counts(page)
        page.click("#vt-dock-scm .vt-dock-pin")
        page.wait_for_function("() => document.querySelector('#vt-side-right:not([hidden]) #vt-dock-scm')", timeout=10000)
        page.wait_for_timeout(700)
        mid = _resize_counts(page)
        state = page.evaluate("""() => ({
          w: Math.round(document.getElementById('vt-side-right').getBoundingClientRect().width),
          pad: getComputedStyle(document.body).paddingRight,
          pin: document.documentElement.dataset.vtPin,
          dot: document.querySelector('#vt-activitybar [data-activity="scm"]').classList.contains('pinned'),
          left: !document.querySelector('.vt-side-sessions').hidden,
        })""")
        assert state["w"] == 300, state
        assert state["pad"] == "300px", state
        assert state["pin"] == "scm" and state["dot"] and state["left"], state
        sent_pin = {u: mid.get(u, 0) - before.get(u, 0) for u in mid}
        assert all(n <= 1 for n in sent_pin.values()), f"고정: 칸마다 최대 1번이어야 한다: {sent_pin}"
        assert sum(sent_pin.values()) >= 1, f"칸이 300px 줄었는데 resize가 없다: {sent_pin}"

        page.click("#vt-dock-scm .vt-dock-pin")
        page.wait_for_function("() => document.getElementById('vt-side-right').hidden", timeout=10000)
        page.wait_for_timeout(700)
        after = _resize_counts(page)
        sent_unpin = {u: after.get(u, 0) - mid.get(u, 0) for u in after}
        assert all(n <= 1 for n in sent_unpin.values()), f"해제: 칸마다 최대 1번이어야 한다: {sent_unpin}"
        assert page.evaluate("() => !!document.querySelector('#vt-side .vt-dock-body #vt-dock-scm')"), "해제하면 왼쪽으로 돌아온다"
        print(f"WS resize(고정 {sent_pin}, 해제 {sent_unpin})")
    finally:
        page.evaluate("() => window.vtSettingsSet && window.vtSettingsSet('ui.side.pinned', '')")
        _cleanup_sessions(page, session_ids)


def test_활동을_바꿔도_사이드바_폭이_같아_WS_resize가_없다(isolated_page):
    page = isolated_page
    page.wait_for_function("() => document.documentElement.dataset.vtSide === 'open'", timeout=10000)
    session_ids = _open_terminal_with_spy(page)
    try:
        before = _resize_counts(page)
        widths = []
        for label in ("큐", "변경", "첨부", "세션", "시스템", "세션"):
            _dock_tab(page, label).click()
            page.wait_for_timeout(250)
            widths.append(page.evaluate("() => Math.round(document.getElementById('vt-side').getBoundingClientRect().width)"))
        page.wait_for_timeout(500)
        after = _resize_counts(page)
        sent = {u: after.get(u, 0) - before.get(u, 0) for u in after}
        assert len(set(widths)) == 1, f"활동마다 사이드바 폭이 달랐다: {widths}"
        assert sum(sent.values()) == 0, f"활동 전환에 resize가 나갔다: {sent}"
        print(f"WS resize(활동 전환 6회): {sent}, 폭 {widths}")
    finally:
        _cleanup_sessions(page, session_ids)


# ── 리디자인 7단계 — 데스크톱 집중 모드(시안 D05 · D05-B · D05-C) ────────────────────────────────
#
# 들어가고 나올 때 body padding이 **한 번** 바뀌어 칸마다 WS resize가 정확히 한 번이고, 가장자리 노출은 막대가
# fixed로 떠오를 뿐이라 resize가 0이어야 한다. 키는 실제 단축키(⌘.)로 누른다 — 라우터 · 키맵 · 스위치를 다 지난다.
_FOCUS_KEY = "Meta+Period" if sys.platform == "darwin" else "Alt+Shift+Period"

_FOCUS_SHAPE = """() => {
  const r = (el) => { const b = el.getBoundingClientRect(); return { left: Math.round(b.left), top: Math.round(b.top), width: Math.round(b.width), height: Math.round(b.height) }; };
  const vis = (id) => { const s = getComputedStyle(document.getElementById(id)); return s.visibility === 'visible' && Number(s.opacity) > 0.9; };
  const root = document.documentElement;
  return {
    on: root.classList.contains('vt-focus'),
    reveal: [...root.classList].filter((c) => c.startsWith('vt-reveal-')),
    term: r(document.getElementById('terminal-container')),
    vw: innerWidth, vh: innerHeight,
    title: vis('vt-titlebar'), status: vis('vt-hud'), wb: vis('vt-workbench'),
    inert: ['vt-workbench-slot', 'vt-titlebar', 'vt-hud'].map((id) => document.getElementById(id).hasAttribute('inert')),
    wbWidth: Math.round(document.getElementById('vt-workbench').getBoundingClientRect().width),
  };
}"""


def _two_visible_panes(page):
    """세션 둘을 한 화면에 나란히(분할) 올리고 첫 fit이 가라앉을 때까지 기다린다. 반환: 세션 id들."""
    page.evaluate(_WS_RESIZE_SPY)
    page.evaluate("() => window.createSession && window.createSession()")
    page.wait_for_selector(".vt-pane .vt-pane-body .xterm", timeout=15000)
    page.wait_for_timeout(500)
    page.evaluate("() => window.splitActivePane && window.splitActivePane('row')")
    page.wait_for_selector(".vt-split-resizer", timeout=10000)
    page.evaluate("() => window.createSession && window.createSession({ place: 'pane' })")
    page.wait_for_function("() => document.querySelectorAll('.vt-pane .vt-pane-body .xterm').length >= 2", timeout=15000)
    page.wait_for_function("() => Object.keys(window.__vtResizeSpy || {}).length >= 2", timeout=15000)
    page.wait_for_timeout(1000)
    return page.evaluate("() => Object.keys(window.allSessions())")


def _press_focus(page):
    # 키는 터미널이 받는 자리에서 누른다(평소 쓰는 그대로). 라우터가 앱 동작으로 먹는다.
    page.locator(".vt-pane .xterm").first.click()
    page.keyboard.press(_FOCUS_KEY)


def test_집중_모드는_들어가고_나올_때_보이는_칸마다_WS_resize가_한_번이다(isolated_page):
    page = isolated_page
    session_ids = _two_visible_panes(page)
    try:
        panes = page.evaluate("() => document.querySelectorAll('.vt-pane .vt-pane-body .xterm').length")
        assert panes == 2, panes
        normal = page.evaluate(_FOCUS_SHAPE)
        assert not normal["on"] and normal["title"] and normal["status"] and normal["wb"], normal

        before = _resize_counts(page)
        _press_focus(page)
        page.wait_for_timeout(900)
        s = page.evaluate(_FOCUS_SHAPE)
        mid = _resize_counts(page)
        sent_in = {u: mid.get(u, 0) - before.get(u, 0) for u in mid}
        assert s["on"], s
        # 칸이 창 네 변 끝까지 — 막대 넷이 사라지고 inert가 걸린다.
        assert s["term"] == {"left": 0, "top": 0, "width": s["vw"], "height": s["vh"]}, s
        assert not s["title"] and not s["status"] and not s["wb"], s
        assert s["inert"] == [True, True, True], s
        assert s["wbWidth"] == normal["wbWidth"], f"숨은 작업대도 제 폭을 지킨다: {normal['wbWidth']} → {s['wbWidth']}"
        assert sorted(sent_in.values()) == [1, 1], f"들어갈 때 칸마다 한 번: {sent_in}"

        _press_focus(page)
        page.wait_for_timeout(900)
        back = page.evaluate(_FOCUS_SHAPE)
        after = _resize_counts(page)
        sent_out = {u: after.get(u, 0) - mid.get(u, 0) for u in after}
        assert not back["on"] and back["title"] and back["status"] and back["wb"], back
        assert back["term"] == normal["term"], (normal["term"], back["term"])
        assert back["inert"] == [False, False, False], back
        assert sorted(sent_out.values()) == [1, 1], f"나올 때 칸마다 한 번: {sent_out}"
        print(f"WS resize(집중 모드 들어감): {sent_in}, (나옴): {sent_out}, 칸 {panes}")
    finally:
        _cleanup_sessions(page, session_ids)


def test_집중_모드_가장자리_노출은_칸_크기를_바꾸지_않아_WS_resize가_없다(isolated_page):
    page = isolated_page
    session_ids = _two_visible_panes(page)
    try:
        _press_focus(page)
        page.wait_for_function("() => document.documentElement.classList.contains('vt-focus')", timeout=5000)
        page.wait_for_selector("#vt-focus-ui .vt-focus-strip", timeout=10000)
        page.wait_for_timeout(900)
        base = page.evaluate(_FOCUS_SHAPE)
        before = _resize_counts(page)
        seen = {}
        # 왼쪽 → 작업대(뒤가 어두워진다), 위 → 제목 막대, 아래 → 상태 막대. 250ms 머무르면 드러나고, 벗어나고 400ms 뒤 닫힌다.
        for edge, (x, y), chrome, inert_idx in (
            ("left", (3, 450), "wb", 0), ("top", (720, 3), "title", 1), ("bottom", (720, base["vh"] - 3), "status", 2),
        ):
            page.mouse.move(x, y)
            page.wait_for_function(f"(key) => ({_FOCUS_SHAPE})()[key]", arg=chrome, timeout=5000)
            s = page.evaluate(_FOCUS_SHAPE)
            assert s["reveal"] == [f"vt-reveal-{edge}"], (edge, s)
            assert s[chrome], f"{edge}: 막대가 보여야 한다 {s}"
            assert s["inert"][inert_idx] is False and sum(s["inert"]) == 2, (edge, s)
            assert s["term"] == base["term"], f"{edge}: 칸 자리가 바뀌었다 {base['term']} → {s['term']}"
            if edge == "left":
                assert page.locator(".vt-focus-scrim").count() == 1
            page.mouse.move(720, 450)
            page.wait_for_timeout(800)
            closed = page.evaluate(_FOCUS_SHAPE)
            assert closed["reveal"] == [] and not closed[chrome], (edge, closed)
            seen[edge] = True
        after = _resize_counts(page)
        sent = {u: after.get(u, 0) - before.get(u, 0) for u in after}
        assert sum(sent.values()) == 0, f"가장자리 노출에 resize가 나갔다: {sent}"
        # Esc로 바로 닫힌다. 포커스가 터미널에 있으면 Esc는 막대만 닫고 그대로 터미널(→ PTY)로 간다
        # (vim 등이 Esc 하나를 잃지 않게). 포커스를 가진 칸의 xterm onData(= WS로 보낼 바이트)에서 \x1b를 센다.
        page.locator(".vt-pane .xterm").first.click()
        page.evaluate("""() => {
          window.__vtEscData = 0;
          const a = document.activeElement;
          for (const s of Object.values(window.allSessions())) {
            if (s && s.term && s.term.element && s.term.element.contains(a)) {
              s.term.onData((d) => { if (d === '\\x1b') window.__vtEscData++; });
            }
          }
        }""")
        page.mouse.move(3, 450)
        page.wait_for_timeout(500)
        assert page.evaluate(_FOCUS_SHAPE)["reveal"] == ["vt-reveal-left"]
        assert page.evaluate("() => !!document.activeElement.closest('.xterm')"), "포커스는 터미널에 있다"
        page.keyboard.press("Escape")
        page.wait_for_timeout(50)
        assert page.evaluate(_FOCUS_SHAPE)["reveal"] == []
        assert page.evaluate("() => window.__vtEscData") == 1, "터미널 포커스의 Esc는 PTY로 가야 한다"
        print(f"WS resize(가장자리 노출 {list(seen)}): {sent}")
    finally:
        page.evaluate("() => window.vtSettingsSet && window.vtSettingsSet('ui.focus.active', false)")
        _cleanup_sessions(page, session_ids)


def test_집중_모드_개입_알약을_누르면_기다리는_세션으로_간다(isolated_page):
    page = isolated_page
    page.evaluate("() => window.createSession && window.createSession()")
    page.wait_for_selector(".vt-pane .vt-pane-body .xterm", timeout=15000)
    page.wait_for_timeout(400)
    first = page.evaluate("() => Object.keys(window.allSessions())[0]")
    # 기다리는 쪽은 tmux 세션이어야 한다 — 에이전트 상태의 열쇠가 tmux 이름이다.
    page.evaluate("() => window.createTmuxSession()")
    page.wait_for_function("() => Object.keys(window.allSessions()).length >= 2", timeout=15000)
    page.wait_for_timeout(500)
    ids = page.evaluate("() => Object.keys(window.allSessions())")
    try:
        assert len(ids) == 2, ids
        second = next(i for i in ids if i != first)
        page.evaluate("(id) => window.revealSession(id)", first)
        page.wait_for_function("(id) => window.activeSessionId() === id", arg=first, timeout=5000)
        tmux = page.evaluate("(id) => { const s = window.allSessions()[id]; return s.tmuxName || s.tmux_name; }", second)
        page.evaluate("() => window.vtSettingsSet('ui.focus.active', true)")
        page.wait_for_function("() => document.documentElement.classList.contains('vt-focus')", timeout=5000)
        page.wait_for_selector("#vt-focus-ui", state="attached", timeout=10000)
        assert not page.locator("#vt-focus-pill").is_visible(), "waiting이 없으면 데스크톱 알약은 숨는다"
        # 서버 감지 결과 대신 같은 모양의 스냅샷을 넣는다(agent/state.js applySnapshot). 레일의 상태 조회가 같은
        # 다리로 서버 스냅샷을 다시 넣어 지우지 않도록, 그 다리에도 이 엔트리를 섞어 둔다.
        page.evaluate(
            """(name) => {
              const fake = { e2e: { tmux_session: name, status: 'waiting', kind: 'approval', since: Date.now() / 1000 } };
              const orig = window.vtApplyAgentSnapshot;
              window.__vtOrigApplySnapshot = orig;
              window.vtApplyAgentSnapshot = (all) => orig({ ...(all || {}), ...fake });
              orig(fake);
            }""",
            tmux,
        )
        page.wait_for_selector("#vt-focus-pill", state="visible", timeout=5000)
        pill = page.evaluate("""() => { const p = document.getElementById('vt-focus-pill'); const b = p.getBoundingClientRect();
          return { text: p.textContent, right: Math.round(innerWidth - b.right), top: Math.round(b.top), height: Math.round(b.height) }; }""")
        assert "개입 1" in pill["text"] and "승인 요청" in pill["text"] and "끝내기" in pill["text"], pill
        assert pill["right"] == 12 and pill["top"] == 40 and pill["height"] == 28, pill
        page.locator("#vt-focus-pill .vt-focus-pill-go").click()
        page.wait_for_function("(id) => window.activeSessionId() === id", arg=second, timeout=5000)
        assert page.evaluate("() => document.documentElement.classList.contains('vt-focus')"), "이동해도 집중 모드는 그대로"
        page.locator("#vt-focus-pill .vt-focus-pill-exit").click()
        page.wait_for_function("() => !document.documentElement.classList.contains('vt-focus')", timeout=5000)
    finally:
        page.evaluate("() => { if (window.__vtOrigApplySnapshot) { window.vtApplyAgentSnapshot = window.__vtOrigApplySnapshot; window.vtApplyAgentSnapshot({}); } }")
        page.evaluate("() => window.vtSettingsSet && window.vtSettingsSet('ui.focus.active', false)")
        _cleanup_sessions(page, ids)


def test_집중_모드를_켠_채_창_폭이_720을_넘나들면_끝나고_막대가_돌아온다(isolated_page):
    """스위치는 하나(layout/focus.js)다. 데스크톱 집중 모드(막대 넷 숨김)와 폰 집중 모드(상단바 · 아래 탭 숨김)는 숨기는
    막대가 달라, 켠 채 폭이 바뀌면 끝낸다 — 다른 쪽 화면이 막대 없이 시작하지 않게."""
    page = isolated_page
    page.wait_for_selector("#vt-tb-focus", timeout=10000)
    page.evaluate("() => window.vtSettingsSet('ui.focus.active', true)")
    page.wait_for_function("() => document.documentElement.classList.contains('vt-focus')", timeout=5000)
    assert page.evaluate("() => document.getElementById('vt-titlebar').hasAttribute('inert')")
    page.set_viewport_size(COMPACT)   # 데스크톱 → 폰
    page.wait_for_function("() => !document.documentElement.classList.contains('vt-focus')", timeout=5000)
    got = page.evaluate("""() => ({
      inert: ['vt-workbench-slot', 'vt-titlebar', 'vt-hud'].some((id) => document.getElementById(id).hasAttribute('inert')),
      active: window.vtSettingsGet('ui.focus.active'),
      topbar: getComputedStyle(document.getElementById('topbar')).display,
      btn: document.getElementById('vt-focus-btn').getAttribute('aria-pressed'),
    })""")
    assert got == {"inert": False, "active": False, "topbar": got["topbar"], "btn": "false"} and got["topbar"] != "none", got
    # 폰에서 켠 채 넓히면 → 끝나고 데스크톱 막대가 그대로 보인다.
    page.evaluate("() => window.vtSettingsSet('ui.focus.active', true)")
    page.wait_for_function("() => document.documentElement.classList.contains('vt-focus')", timeout=5000)
    page.set_viewport_size(WIDE)
    page.wait_for_function("() => !document.documentElement.classList.contains('vt-focus')", timeout=5000)
    page.wait_for_timeout(300)
    s = page.evaluate(_FOCUS_SHAPE)
    assert s["title"] and s["status"] and s["wb"] and s["inert"] == [False, False, False], s


def test_집중_모드_버튼과_메뉴가_제목_막대에_있고_새로고침하면_꺼진다(isolated_page):
    page = isolated_page
    page.wait_for_selector("#vt-tb-focus-slot #vt-tb-focus", timeout=10000)
    btn = page.locator("#vt-tb-focus")
    assert btn.get_attribute("aria-pressed") == "false"
    btn.click()
    page.wait_for_function("() => document.documentElement.classList.contains('vt-focus')", timeout=5000)
    # 위 가장자리로 제목 막대를 띄우면 같은 버튼이 「끝내기」(눌림)로 보이고, 누르면 끝난다.
    page.wait_for_selector("#vt-focus-ui .vt-focus-strip", timeout=10000)
    page.mouse.move(720, 200)
    page.mouse.move(720, 3)
    page.wait_for_timeout(500)
    assert btn.get_attribute("aria-pressed") == "true"
    btn.click()
    page.wait_for_function("() => !document.documentElement.classList.contains('vt-focus')", timeout=5000)
    # FarShell 메뉴 「집중 모드」.
    page.locator(".vt-mb-menu").click()
    page.locator(".vt-mb-pop .vt-mb-item", has_text="집중 모드").click()
    page.wait_for_function("() => document.documentElement.classList.contains('vt-focus')", timeout=5000)
    # 켜짐은 저장하지 않는다 — 새로고침하면 평소 화면으로 돌아온다.
    page.reload(wait_until="load")
    page.wait_for_function("() => document.documentElement.dataset.appBooted === 'true'", timeout=15000)
    page.wait_for_timeout(500)
    assert not page.evaluate("() => document.documentElement.classList.contains('vt-focus')")


# ── 2.1.2: 화면(뷰) · dock 파일 탭(50 §4) — 뷰 탭 줄은 2026-11에 없어졌다 ────────────────────────
#
# 2026-09-19 — 탭을 여는 전역 함수 이름과 시그니처가 두 번 바뀌었다:
# `openWorktreeTab(id, label)`(D4) → `openGroupTab({groupId, …})`(ADR-29 D) →
# `openGroupTab({sessionId, worktreeId, hostId, label})`(그룹 재정의). 이 잡이
# CI에서 한 번도 실행되지 못한 사이(setup-python 캐시 에러로 10일간 막혀 있었다)
# 테스트만 옛 이름에 남아 있었다. 탭의 DOM 구조 자체는 그대로다.

_BARS_SHAPE = """() => {
  const r = (el) => { const b = el.getBoundingClientRect(); return { top: Math.round(b.top), bottom: Math.round(b.bottom), left: Math.round(b.left), width: Math.round(b.width), height: Math.round(b.height) }; };
  const pal = document.getElementById('vt-tb-palette');
  const crumb = document.querySelector('#vt-titlebar .vt-tb-crumb');
  const cs = getComputedStyle(document.body);
  return {
    vw: window.innerWidth, vh: window.innerHeight,
    title: r(document.getElementById('vt-titlebar')),
    status: r(document.getElementById('vt-hud')),
    wb: r(document.getElementById('vt-workbench')),
    term: r(document.getElementById('terminal-container')),
    pal: pal ? r(pal) : null,
    crumb: crumb ? getComputedStyle(crumb).display : null,
    padTop: cs.paddingTop, padBottom: cs.paddingBottom,
    topbar: getComputedStyle(document.getElementById('topbar')).display,
    paletteToggleIn: document.getElementById('palette-toggle').parentElement.id,
    menuIn: document.querySelector('.vt-mb-menu')?.closest('#vt-titlebar, #vt-hud')?.id || null,
    leadIn: document.getElementById('vt-mb-lead').closest('#vt-titlebar')?.id || null,
    toolsIn: document.getElementById('vt-mb-tools').closest('#vt-titlebar')?.id || null,
    transitions: [document.getElementById('vt-titlebar'), document.getElementById('vt-hud')]
      .map((el) => getComputedStyle(el).transitionProperty + ' ' + getComputedStyle(el).transitionDuration),
  };
}"""


def _wait_bars(page):
    page.wait_for_selector("#vt-titlebar .vt-mb-menu", timeout=10000)
    page.wait_for_selector("#vt-titlebar #vt-tb-palette", timeout=10000)


def test_뷰_탭_줄은_없고_위는_제목_막대_아래는_상태_막대다(page):
    """2026-11 — 뷰 탭 줄(#vt-wtabs)을 없앴다. 리디자인 2단계 — 넓은 화면(>=720px)의 맨 위는 제목 막대 36(FarShell 메뉴 ·
    호스트 · 경로 · 가운데 팔레트 입력 360), 맨 아래는 상태 막대 24(#vt-hud)다. #topbar는 숨고 ⌘K 버튼은 팔레트 입력이
    대신해 옮겨 오지 않는다. 작업대·본문은 두 막대 사이에만 걸린다."""
    assert page.evaluate("() => document.getElementById('vt-wtabs')") is None
    _wait_bars(page)
    s = page.evaluate(_BARS_SHAPE)
    assert s["topbar"] == "none", s
    assert s["title"]["top"] == 0 and s["title"]["height"] == 36 and s["title"]["width"] == s["vw"], s
    assert s["status"]["bottom"] == s["vh"] and s["status"]["height"] == 24 and s["status"]["width"] == s["vw"], s
    assert s["padTop"] == "36px" and s["padBottom"] == "24px", s
    assert s["wb"]["top"] == 36 and s["wb"]["bottom"] == s["vh"] - 24, f"작업대가 두 막대 사이에 있지 않다: {s}"
    assert s["term"]["top"] >= 36 and s["term"]["bottom"] <= s["vh"] - 24, s
    assert s["pal"]["width"] == 360 and s["pal"]["height"] == 24, s
    assert abs((s["pal"]["left"] + s["pal"]["width"] / 2) - s["vw"] / 2) <= 1, f"팔레트 입력이 가운데가 아니다: {s}"
    assert s["paletteToggleIn"] == "topbar", s
    assert s["menuIn"] == "vt-titlebar" and s["leadIn"] == "vt-titlebar" and s["toolsIn"] == "vt-titlebar", s
    # 막대 높이는 칸 크기를 정한다 — transition이 걸리면 그 프레임마다 refit·SIGWINCH가 난다.
    assert all(t.endswith(" 0s") for t in s["transitions"]), s


def test_regular_폭에서는_팔레트_입력이_280이고_경로가_숨는다(page):
    """시안 D04(1024×768) — 경로는 숨기고 팔레트 입력은 280. 상태 막대는 그대로 맨 아래 24."""
    page.set_viewport_size({"width": 1024, "height": 768})
    _wait_bars(page)
    page.wait_for_timeout(150)
    s = page.evaluate(_BARS_SHAPE)
    assert s["pal"]["width"] == 280, s
    assert abs((s["pal"]["left"] + s["pal"]["width"] / 2) - s["vw"] / 2) <= 1, s
    assert s["crumb"] in (None, "none"), s
    assert s["title"]["height"] == 36 and s["status"]["height"] == 24 and s["status"]["bottom"] == 768, s


def test_compact에서는_제목_막대도_상태_막대도_없다(page):
    """compact(<720)는 그대로 — #topbar 52 + 하단 내비 52. 두 막대는 display:none이고 막대 높이 변수도 0이다."""
    page.set_viewport_size(COMPACT)
    page.wait_for_timeout(200)
    got = page.evaluate("""() => ({
      title: getComputedStyle(document.getElementById('vt-titlebar')).display,
      status: getComputedStyle(document.getElementById('vt-hud')).display,
      topbar: getComputedStyle(document.getElementById('topbar')).display,
      palette: document.getElementById('palette-toggle').parentElement.id,
      vars: ['--titlebar-h', '--statusbar-h', '--menubar-h'].map((v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim()),
    })""")
    assert got["title"] == "none" and got["status"] == "none", got
    assert got["topbar"] != "none" and got["palette"] == "topbar", got
    assert got["vars"] == ["0px", "0px", "0px"], got


def test_상태_막대는_에이전트_칩이_맨_왼쪽이고_토스트_메시지가_그_오른쪽에_뜬다(page):
    """info/success 토스트는 상태 막대의 메시지 칸(#vt-hud-msg, role=status)에 뜬다. 에이전트 칩은 그동안에도 남는다.
    실제 에이전트 칩은 에이전트 상태가 있어야 생기므로 같은 마크업의 칩을 하나 꽂아 배치 규칙(CSS order)만 본다."""
    _wait_bars(page)
    page.evaluate("""() => {
      const chip = document.createElement('span');
      chip.className = 'vt-hud-chip'; chip.dataset.chip = 'agents'; chip.textContent = '개입 1';
      document.getElementById('vt-hud').appendChild(chip);
    }""")
    page.evaluate("() => window.showToast('복사했습니다', 'success')")
    page.wait_for_selector("#vt-hud-msg:not([hidden])", timeout=5000)
    got = page.evaluate("""() => {
      const msg = document.getElementById('vt-hud-msg');
      const agents = document.querySelector('#vt-hud .vt-hud-chip[data-chip="agents"]');
      return { role: msg.getAttribute('role'), live: msg.getAttribute('aria-live'),
               agentsShown: getComputedStyle(agents).display !== 'none',
               agentsRight: agents.getBoundingClientRect().right, msgLeft: msg.getBoundingClientRect().left,
               barRole: document.getElementById('vt-hud').getAttribute('role') };
    }""")
    assert got["role"] == "status" and got["live"] == "polite" and got["barRole"] == "region", got
    assert got["agentsShown"], f"토스트가 에이전트 칩을 가렸다: {got}"
    assert got["agentsRight"] <= got["msgLeft"] + 1, f"메시지가 에이전트 칩 오른쪽이 아니다: {got}"


def test_제목_막대와_상태_막대를_써도_칸_크기가_그대로라_WS_resize가_없다(isolated_page):
    """리디자인 2단계 — 두 막대의 높이는 CSS(--titlebar-h/--statusbar-h)로 정해져 지연 청크가 늦게 와도 칸이 다시 맞춰지지
    않는다. 첫 fit 뒤에 막대를 쓰는 동작(상태 막대 메시지, FarShell 메뉴 열고 닫기, 팔레트 입력으로 팔레트 열고 닫기,
    상태 막대 설정 열고 닫기)이 칸 크기를 바꾸지 않는지 — WS resize 0번, 칸 사각형 그대로 — 를 본다."""
    page = isolated_page
    _wait_bars(page)
    session_ids = _open_terminal_with_spy(page)
    try:
        rect = ("() => { const b = document.querySelector('.vt-pane .vt-pane-body').getBoundingClientRect();"
                " return [b.top, b.left, b.width, b.height].map(Math.round); }")
        before, r0 = _resize_counts(page), page.evaluate(rect)
        page.evaluate("() => window.showToast('복사했습니다', 'success')")
        page.wait_for_timeout(200)
        page.locator("#vt-titlebar .vt-mb-menu").click()
        page.wait_for_selector(".vt-mb-pop", timeout=5000)
        page.keyboard.press("Escape")
        page.locator("#vt-tb-palette").click()
        page.wait_for_timeout(400)
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        page.locator("#vt-titlebar .vt-mb-menu").click()
        page.get_by_role("menuitem", name="상태 막대 설정").click()
        page.wait_for_selector("#vt-settings .vt-hudcfg", timeout=15000)
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)
        after, r1 = _resize_counts(page), page.evaluate(rect)
        sent = {u: after.get(u, 0) - before.get(u, 0) for u in after}
        assert r1 == r0, f"칸 크기가 바뀌었다: {r0} → {r1}"
        assert sum(sent.values()) == 0, f"막대를 썼는데 resize가 나갔다: {sent}"
        print(f"WS resize(막대 사용): {sent}, 칸 {r0}")
    finally:
        _cleanup_sessions(page, session_ids)


def test_뷰는_탭_줄_없이도_열리고_자기_pane_트리를_가진다(page):
    """뷰 개념은 그대로다(묶음·세션에 붙은 파일 뷰어 칸·닫은 묶음 기억이 뷰 단위) — 탭 줄만 없다.
    새 뷰는 빈 한 칸에서 시작하고, 분할은 그 뷰 안에서만 일어난다."""
    panes = lambda: page.evaluate("() => document.querySelectorAll('#terminal-container .vt-pane').length")
    page.evaluate("() => window.openGroupTab({ worktreeId: 'wt-b', label: 'repo/b' })")
    page.wait_for_timeout(250)
    assert panes() == 1, "새 뷰는 빈 한 칸에서 시작해야 한다"
    page.evaluate("() => window.splitActivePane('row')")
    page.wait_for_timeout(200)
    assert panes() >= 2, "분할이 그 뷰 안에서 일어나야 한다"


def test_dock_파일_탭이_dock_안에_마운트되고_용량_게이지를_그린다(page):
    """50 §4 — 파일 탭은 백엔드만 있고 UI가 없던 자리다. 지연 청크(panels.js)를
    받아 dock 본문에 붙는지, 푸터 게이지까지 그리는지 실제로 확인한다."""
    # 업로드 탭은 「첨부」다(4039376에서 「파일」은 디렉토리 트리로 넘어갔다).
    _open_dock(page, "첨부")
    page.wait_for_selector("#vt-dock #vt-files", timeout=15000)
    # 칩은 공용 `.vt-chip`으로 그린다(전용 클래스 `.vt-fl-chip`은 없다) —
    # 컨테이너 id로 좁힌다.
    page.wait_for_selector("#vt-dock #vt-fl-chips .vt-chip", timeout=10000)
    chips = page.evaluate(
        "() => [...document.querySelectorAll('#vt-fl-chips .vt-chip')].map(e => e.textContent.trim())")
    assert any(c.startswith("전체") for c in chips), chips
    page.wait_for_selector("#vt-dock .vt-fl-footer .vt-fl-gauge", timeout=10000)
    # 모달이 아니라 dock 안이어야 한다(패널이 backdrop으로 새면 이 검사가 잡는다).
    assert page.evaluate("() => !!document.querySelector('#vt-dock #vt-files.vt-dock-panel')")


def test_파일을_패널에_끌어다_놓으면_올라간다(page):
    """R6 — OS 파일 드롭 업로드.

    실브라우저로만 볼 수 있는 것: `DataTransfer`에 실린 **진짜 파일**이
    `FormData`로 서버까지 가서 저장소에 편입되는가. jsdom 테스트
    (`upload.test.js`)는 fetch를 가짜로 바꿔 "몇 번 어떤 순서로 보내는가"만
    보므로 이 경로 전체는 여기서만 닫힌다.

    파일 패널에 놓았으므로 **터미널에 경로를 넣지 않는다**(사용자 확정 규칙).
    터미널 칸 드롭은 살아 있는 PTY가 있어야 해서 이 스위트의 범위 밖이다.
    """
    # 업로드 탭은 「첨부」다(4039376에서 「파일」은 디렉토리 트리로 넘어갔다).
    _open_dock(page, "첨부")
    page.wait_for_selector("#vt-dock #vt-files", timeout=15000)
    # `before`는 **서버 저장소**에서 센다. 목록은 패널이 뜬 뒤 비동기로 그려지므로
    # 패널이 보이자마자 DOM 행을 세면 첫 목록이 오기 전의 0을 읽는다 — 앞 테스트
    # (터미널 칸 드롭)가 올린 파일이 그 뒤에 그려져 "행 2개"로 오판했다(실측: 목록
    # 응답을 0.8초 늦추면 매번 재현). 화면이 그 수를 다 그린 뒤에 드롭한다.
    count_store = """async () => {
      const r = await fetch('/api/files?filter=all', { credentials: 'same-origin' });
      return ((await r.json()).items || []).map((f) => f.name || '');
    }"""
    before = len(page.evaluate(count_store))
    page.wait_for_function(
        "(n) => document.querySelectorAll('#vt-dock .vt-fl-row').length === n",
        arg=before, timeout=15000,
    )

    name = f"e2e-drop-{int(time.time())}.txt"
    page.evaluate(
        """([name]) => {
          const dt = new DataTransfer();
          dt.items.add(new File(['drop me'], name, { type: 'text/plain' }));
          const root = document.getElementById('vt-files');
          for (const type of ['dragover', 'drop']) {
            root.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));
          }
        }""",
        [name],
    )

    page.wait_for_function(
        "(n) => [...document.querySelectorAll('#vt-dock .vt-fl-name')].some(e => e.textContent.includes(n))",
        arg=name, timeout=15000,
    )
    # 업로드 중 행(.vt-fl-row-uploading)이 서버 레코드 행으로 바뀐 뒤에 읽는다 — 크기는 완료 행의 .vt-fl-meta 에 있다.
    page.wait_for_function(
        """(n) => {
          const r = [...document.querySelectorAll('#vt-dock .vt-fl-row')]
            .find(x => x.querySelector('.vt-fl-name')?.textContent.includes(n));
          return !!r && !r.classList.contains('vt-fl-row-uploading') && !!r.querySelector('.vt-fl-meta');
        }""",
        arg=name, timeout=20000,
    )
    got = page.evaluate(
        """(n) => {
          const rows = [...document.querySelectorAll('#vt-dock .vt-fl-row')];
          const mine = rows.find(r => r.querySelector('.vt-fl-name')?.textContent.includes(n));
          return { rows: rows.length, sub: mine?.querySelector('.vt-fl-meta')?.textContent.trim() || '' };
        }""",
        name,
    )
    # 드롭 한 번 = 업로드 한 번 — 화면이 아니라 저장소로도 본다(두 번 올라가면 이름이 같은 레코드가 둘 생긴다).
    stored = page.evaluate(count_store)
    assert stored.count(name) == 1, f"드롭 한 번에 한 번만 올라가야 한다: {stored}"
    assert len(stored) == before + 1, f"저장소에 하나만 늘어야 한다: {stored}"
    assert got["rows"] == before + 1, f"행이 하나 늘어야 한다: {got}"
    assert "7B" in got["sub"], f"크기가 안 맞는다(내용 'drop me' = 7바이트): {got}"


def test_모바일_플릿_홈에_호스트_스위처가_있다(page):
    """C1 — 호스트 칩은 좌측 레일에만 있었는데 compact(<720px)에서는 레일이
    통째로 숨는다. 즉 **폰에서는 호스트를 바꿀 방법이 아예 없었다.** 플릿 홈
    상단 sticky 헤더가 그 진입점이다.

    `/api/hosts`를 두 호스트로 가로챈다 — 실제 페어링 없이 "칩이 그려지는가 /
    골랐을 때 목록이 그 호스트의 세션으로 바뀌는가"를 볼 수 있다. 호스트가
    하나뿐이면 안 그리는 규칙(레일과 동일)도 같이 확인한다.
    """
    page.route(
        "**/api/hosts*",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body='{"hosts":[{"id":"local","label":"이 맥","online":true,"sessions":[]},'
                 '{"id":"gpu","label":"gpu-box","online":true,"latencyMs":12,'
                 '"sessions":[{"name":"train","status":"working"}]}]}',
        ),
    )
    # 원격을 고르면 페이지가 새로고침되고 부팅 직후 `verifyRelayHost`가 그 호스트로 릴레이한
    # `/api/capabilities`를 확인한다. 가짜 호스트 `gpu`는 서버에 등록돼 있지 않아 릴레이가 거절하면
    # 앱이 이유를 알리고 이 맥으로 되돌아가 버린다(그래서 「train」이 영영 안 나왔다). 릴레이 쪽도 같이
    # 스텁한다 — 이 테스트가 보는 건 스위처의 동작이지 릴레이 자체가 아니다.
    page.route(
        "**/api/hosts/gpu/relay/api/capabilities*",
        lambda route: route.fulfill(status=200, content_type="application/json", body="{}"),
    )
    page.route(
        "**/api/hosts/gpu/relay/api/tmux/sessions*",
        lambda route: route.fulfill(
            status=200, content_type="application/json",
            body='[{"name":"train","windows":1,"attached":false,"command":"python"}]',
        ),
    )
    # dock은 **기기 설정**에 마지막 활성 탭과 접힘 여부를 남긴다. 진짜 폰은
    # 자기만의 기기 id를 갖고, 폰 폭에서는 접힘이 기본이라 부팅 직후 dock
    # 패널이 뜨지 않는다. 그런데 이 스위트는 컨텍스트마다 쿠키가 없어 **모든
    # 테스트가 같은 기기("local")로 잡힌다** — 앞서 데스크톱 폭에서 dock 탭을
    # 연 테스트가 `collapsed=false`를 남기면, compact에서 그 탭이 자동으로
    # 열리면서 풀스크린 시트(panel.js는 compact에서 backdrop으로 폴백한다)가
    # 플릿 홈을 통째로 덮는다. 폰의 기본 상태를 명시해 그 전이를 끊는다.
    page.evaluate("() => window.vtSettingsSet('ui.side.collapsed', true)")
    page.wait_for_timeout(300)
    page.set_viewport_size(COMPACT)
    page.reload(wait_until="load")
    page.wait_for_function(
        "() => document.documentElement.dataset.appBooted === 'true'", timeout=20000)
    # 하단 내비의 선택도 같은 기기 설정에 남는다(위 주석과 같은 이유) — 앞
    # 테스트가 「터미널」을 골라 뒀으면 플릿 홈이 숨어 있다. 명시적으로 연다.
    page.click('#vt-mnav-bottom .vt-mnav-btn[data-mnav="fleet"]')

    bar = page.wait_for_selector("#vt-fleet .vt-fleet-hostbar", timeout=15000)
    assert bar.is_visible(), "폰에서 호스트 칩이 보여야 한다"

    page.click("#vt-fleet .vt-fleet-host")
    page.wait_for_selector("#vt-fleet .vt-fleet-hostmenu", timeout=5000)
    labels = page.evaluate(
        "() => [...document.querySelectorAll('#vt-fleet .vt-fleet-hostitem-name')]"
        ".map(e => e.textContent.replace('✓ ', '').trim())")
    assert labels == ["이 맥", "gpu-box"], labels

    page.locator("#vt-fleet .vt-fleet-hostitem", has_text="gpu-box").click()
    # 원격을 고르면 그 호스트의 세션 목록으로 바뀐다(스위처는 필터일 뿐이다).
    page.wait_for_function(
        "() => [...document.querySelectorAll('#vt-fleet .vt-tile-name')]"
        ".some(e => e.textContent.trim() === 'train')",
        timeout=10000,
    )
    # 그리고 그 선택이 남는다 — 호스트 전환은 기기 설정(`ui.activeHostId`)이 아니라 브라우저 저장소의
    # `vt.relayHost`와 새로고침으로 한다(core/host-route.js `switchHost`).
    assert page.evaluate("() => window.vtRelayHost()") == "gpu"


def _open_legacy_mcp_workspace(page, root="#vt-mcp"):
    """통합 관리자 화면에서 「기존 MCP 보관함·상세 관리」로 들어가 세 탭 작업면을 연다."""
    page.get_by_role("button", name="기존 MCP 보관함·상세 관리").click(timeout=10000)
    # 옛 보관함은 들어온 뒤에 설정 파일을 훑어 그린다. 캐시가 빈 첫 실행(CI)은 10초를 넘길 수 있다.
    page.wait_for_selector(f"{root} .vt-mcp-worktabs", timeout=30000)


def test_mcp_workspace_tabs_fit_desktop_and_mobile(page):
    """실제 브라우저에서 세 탭과 보관함 미리보기 진입면의 가로 넘침을 잡는다."""
    page.locator("#vt-activitybar .vt-act-mcp").click()
    _open_legacy_mcp_workspace(page)
    assert page.locator("#vt-mcp .vt-mcp-worktab").all_text_contents() == [
        "보관함", "도구 설정", "현재 세션"]
    page.locator('#vt-mcp [data-page="library"]').click()
    assert page.locator("#vt-mcp .vt-mcp-library").is_visible()
    assert "FarShell 보관함" in page.locator("#vt-mcp .vt-mcp-librarybar").inner_text()
    assert "설치된 스킬" not in page.locator("#vt-mcp .vt-mcp-library").inner_text()
    page.locator('#vt-mcp [data-page="session"]').click()
    assert page.locator("#vt-mcp .vt-mcp-session").is_visible()
    page.screenshot(path="/tmp/fsh-mcp-desktop.png")
    page.locator("#vt-mcp .vt-vw-x").click()
    page.set_viewport_size(COMPACT)
    page.evaluate("window.openPalette()")
    page.locator("#vt-qo-input").fill("MCP · 스킬")
    page.get_by_text("MCP · 스킬 관리", exact=True).click()
    _open_legacy_mcp_workspace(page, "#vt-mcp.vt-mobile-route")
    page.wait_for_timeout(300)  # 모바일 시트 진입 애니메이션이 끝난 뒤 기하를 잰다.
    page.screenshot(path="/tmp/fsh-mcp-mobile.png")
    layout = page.evaluate("""() => {
      const body = document.querySelector('#vt-mcp .vt-vw-body');
      const card = document.querySelector('#vt-mcp .vt-viewer-card').getBoundingClientRect();
      const nav = document.querySelector('#vt-mnav-bottom').getBoundingClientRect();
      return {scrollWidth: body.scrollWidth, clientWidth: body.clientWidth,
        cardBottom: card.bottom, navTop: nav.top};
    }""")
    assert layout["scrollWidth"] <= layout["clientWidth"] + 1, layout
    assert layout["cardBottom"] <= layout["navTop"] + 1, layout


# ── 파일 개편 단계 5 — 사이드바 「파일」 트리(files/FileTree.tsx) ─────────────────────────────


def _tree_dir(name: str) -> Path:
    """격리 서버의 둘째 열람 경계 아래 트리 시험 폴더. 외부 서버면 건너뛴다."""
    d = Path(_viewer_file(name))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _open_tree_at(page, d: Path) -> None:
    """「파일」 활동을 열고 트리 최상단을 d로 옮긴다(경로 입력 + Enter)."""
    _open_dock(page, "파일")
    page.wait_for_selector("#vt-dock #vt-dir .vt-ft-path", timeout=15000)
    inp = page.locator("#vt-dir .vt-ft-path")
    inp.fill(str(d))
    inp.press("Enter")
    page.wait_for_function(
        # 경로는 앞을 말줄임(rtl)하므로 LRM(‎)으로 감싸 그린다 — 그 문자를 빼고 비교한다.
        "(p) => document.querySelector('#vt-dir .vt-ft-host-p')?.textContent.replace(/\\u200e/g, '') === p",
        arg=str(d), timeout=10000)


def test_파일_트리는_보이는_행만_그리고_페이지와_aria_tree와_키보드가_된다(page):
    d = _tree_dir("tree-big")
    for i in range(1500):
        (d / f"n{i:04d}.txt").write_text("x")
    _open_tree_at(page, d)
    page.wait_for_function(
        "() => document.querySelector('#vt-dir .vt-ft-spacer')?.style.height === '" + f"{1001 * 28}px" + "'", timeout=10000)
    shape = page.evaluate("""() => {
      const tree = document.querySelector('#vt-dir .vt-ft-scroll');
      return { role: tree.getAttribute('role'), rows: tree.querySelectorAll('.vt-ft-row').length,
        height: tree.querySelector('.vt-ft-spacer').style.height,
        setsize: tree.querySelector('.vt-ft-row.k-file').getAttribute('aria-setsize'),
        rowH: Math.round(tree.querySelector('.vt-ft-row').getBoundingClientRect().height) };
    }""")
    assert shape["role"] == "tree", shape
    assert shape["rows"] <= 80, f"보이는 구간만 DOM에 있어야 한다: {shape}"
    assert shape["height"] == f"{1001 * 28}px", shape   # 첫 페이지 1000개 + 「더 불러오기」
    assert shape["setsize"] == "1500" and shape["rowH"] == 28, shape
    # 「더 불러오기」 — 끝까지 스크롤해(가상 행이라 그때 DOM에 생긴다) 누른다.
    page.evaluate("() => { const t = document.querySelector('#vt-dir .vt-ft-scroll'); t.scrollTop = t.scrollHeight; }")
    page.wait_for_selector("#vt-dir .vt-ft-row.k-more", timeout=5000)
    page.locator("#vt-dir .vt-ft-row.k-more").click()
    page.wait_for_function(
        "() => document.querySelector('#vt-dir .vt-ft-spacer').style.height === '" + f"{1500 * 28}px" + "'", timeout=10000)
    # 키보드 — 초점은 스크롤 상자가 갖고 aria-activedescendant가 행을 가리킨다.
    tree = page.locator("#vt-dir .vt-ft-scroll")
    tree.focus()
    tree.press("Home")
    tree.press("ArrowDown")
    active = lambda: page.evaluate(  # noqa: E731
        "() => { const t = document.querySelector('#vt-dir .vt-ft-scroll');"
        " const id = t.getAttribute('aria-activedescendant'); return id ? document.getElementById(id)?.dataset.key : null; }")
    assert active().endswith("/n0001.txt"), active()
    tree.press("End")
    page.wait_for_function(
        "() => { const t = document.querySelector('#vt-dir .vt-ft-scroll'); const id = t.getAttribute('aria-activedescendant');"
        " return id && document.getElementById(id)?.dataset.key.endsWith('/n1499.txt'); }", timeout=5000)
    # 이름 필터.
    page.locator("#vt-dir .vt-ft-filter input").fill("n0042")
    page.wait_for_function("() => document.querySelectorAll('#vt-dir .vt-ft-row').length === 1", timeout=5000)
    assert page.locator("#vt-dir .vt-ft-cnt").inner_text() == "1개"
    # 행 메뉴 — 오른쪽 클릭. 다운로드는 단계 7, 새 파일·이름 바꾸기·휴지통은 단계 8에서 더했다.
    page.locator("#vt-dir .vt-ft-row.k-file").click(button="right")
    page.wait_for_selector('.vt-ft-menu[role="menu"]', timeout=5000)
    labels = page.locator('.vt-ft-menu [role="menuitem"] .vt-ft-mi-l').all_text_contents()
    assert labels == ["열기", "터미널에 경로 삽입", "경로 복사", "다운로드", "공유 링크 만들기…",
                      "이 폴더에 새 파일…", "이름 바꾸기…", "휴지통으로 이동…", "새로고침"], labels
    page.keyboard.press("Escape")
    page.wait_for_function("() => !document.querySelector('.vt-ft-menu')", timeout=5000)


def test_파일_트리는_루트_감시_하나로_바뀐_폴더만_다시_받고_바뀜_점을_찍는다(page):
    d = _tree_dir("tree-watch")
    for i in range(5):
        (d / f"sub{i}").mkdir(exist_ok=True)
        (d / f"sub{i}" / "a.txt").write_text("1")
    _open_tree_at(page, d)
    for i in range(5):
        page.locator(f'#vt-dir .vt-ft-row.k-dir[data-key$="/sub{i}"]').click()
    page.wait_for_function("() => document.querySelectorAll('#vt-dir .vt-ft-row.k-dir.open').length === 5", timeout=10000)
    page.wait_for_timeout(1500)   # 감시가 자리를 잡고(구독 왕복) 위 생성 이벤트가 가라앉게
    seen: list[str] = []
    page.on("request", lambda r: seen.append(r.url) if "/api/fs/tree" in r.url else None)
    (d / "sub3" / "new.txt").write_text("hello")
    page.wait_for_selector('#vt-dir .vt-ft-row[data-key$="/sub3/new.txt"] .vt-ft-chg', timeout=15000)
    page.wait_for_timeout(800)
    assert len(seen) == 1, f"바뀐 폴더 하나만 다시 받아야 한다: {seen}"
    assert "depth=0" in seen[0] and "sub3" in seen[0], seen
    # 조상 폴더는 빈 원(안쪽에 바뀐 것이 있다).
    assert page.locator('#vt-dir .vt-ft-row.k-dir[data-key$="/sub3"] .vt-ft-chg.ring').count() == 1
    # 열면 점이 사라진다.
    page.locator('#vt-dir .vt-ft-row[data-key$="/sub3/new.txt"]').click()
    page.wait_for_function(
        "() => !document.querySelector('#vt-dir .vt-ft-row[data-key$=\"/sub3/new.txt\"] .vt-ft-chg')", timeout=5000)


def test_폰_파일_탭은_트리가_기본이고_파일_첨부를_오가며_길게_누르면_시트(page):
    d = _tree_dir("tree-phone")
    (d / "a.txt").write_text("1")
    (d / "b.txt").write_text("2")
    page.set_viewport_size(COMPACT)
    tab = page.locator('#vt-mnav-bottom [data-mnav="files"]')
    assert tab.get_attribute("aria-label") == "파일"
    assert page.locator("#vt-mnav-bottom #vt-mnav-badge-files").count() == 1
    tab.click()
    page.wait_for_selector("#vt-dir.vt-mobile-route .vt-mfiles-seg", timeout=15000)
    sel = page.locator('#vt-dir .vt-mfiles-seg [role="tab"][aria-selected="true"]').inner_text()
    assert sel.strip() == "파일"
    inp = page.locator("#vt-dir .vt-ft-path")
    inp.fill(str(d))
    inp.press("Enter")
    page.wait_for_selector('#vt-dir .vt-ft-row[data-key$="/a.txt"]', timeout=10000)
    h = page.evaluate("() => Math.round(document.querySelector('#vt-dir .vt-ft-row').getBoundingClientRect().height)")
    assert h == 44, h
    # 길게 누르면 아래 시트(항목 44).
    page.evaluate("""() => {
      const r = document.querySelector('#vt-dir .vt-ft-row[data-key$="/a.txt"]');
      const b = r.getBoundingClientRect();
      r.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerType: 'touch', clientX: b.left + 40, clientY: b.top + 10 }));
    }""")
    page.wait_for_selector(".vt-ft-menu.sheet", timeout=3000)
    ih = page.evaluate("() => Math.round(document.querySelector('.vt-ft-menu.sheet [role=menuitem]').getBoundingClientRect().height)")
    assert ih == 44, ih
    page.locator(".vt-ft-menu-cancel").click()
    # 「첨부」로 바꾸면 첨부 화면, 탭을 다시 누르면 마지막에 본 쪽(첨부)이 열린다.
    page.locator('#vt-dir .vt-mfiles-seg [data-seg="attach"]').click()
    page.wait_for_selector("#vt-files.vt-mobile-route .vt-mfiles-seg", timeout=15000)
    assert page.locator("#vt-dir").count() == 0
    page.locator('#vt-mnav-bottom [data-mnav="fleet"]').click()
    tab.click()
    page.wait_for_selector("#vt-files.vt-mobile-route", timeout=15000)
    page.locator('#vt-files .vt-mfiles-seg [data-seg="tree"]').click()
    page.wait_for_selector("#vt-dir.vt-mobile-route", timeout=15000)


# ── 리디자인 8단계 — 폰(390×844, is_mobile · 터치) ────────────────────────────────
PHONE = {"width": 390, "height": 844}


@pytest.fixture
def phone_page(browser, server):
    """진짜 폰처럼 — 모바일 뷰포트 · 터치 · 굵은 포인터(키바가 붙는다). `page`와 같은 초기화를 쓴다."""
    base, token = server
    _reset_saved_layout(base, token)
    ctx = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
    _login(ctx, base)
    pg = ctx.new_page()
    _boot(pg, f"{base}/")
    before = set(pg.evaluate("() => Object.keys(window.allSessions())"))
    yield pg
    # 이 테스트가 만든 세션은 닫기 버튼과 같은 경로로 지운다 — 다음 테스트의 「세션 0개」 전제를 지킨다.
    try:
        for sid in set(pg.evaluate("() => Object.keys(window.allSessions())")) - before:
            pg.evaluate("(id) => window.removeSession && window.removeSession(id)", sid)
    except PlaywrightError:
        pass
    ctx.close()
    _reset_saved_layout(base, token)


def _phone_terminal(pg) -> None:
    """터미널 탭 · 세션 하나 · 키바 닫힘에서 시작한다."""
    if pg.evaluate("() => Object.keys(window.allSessions?.() || {}).length") == 0:
        pg.evaluate("() => window.createTmuxSession?.()")
        pg.wait_for_selector(".vt-pane .xterm", timeout=15000)
    pg.evaluate("() => window.vtSettingsSet('keybar.open', false)")
    pg.locator('#vt-mnav-bottom [data-mnav="terminal"]').click()
    pg.wait_for_function("() => document.documentElement.dataset.mobileTab === 'terminal'")
    pg.wait_for_timeout(300)


def _rect(pg, sel):
    return pg.evaluate("(s) => { const r = document.querySelector(s)?.getBoundingClientRect();"
                       " return r ? { x: r.x, y: r.y, w: r.width, h: r.height, b: r.bottom, r: r.right } : null; }", sel)


def test_폰_마이크는_떠_있는_56이고_아래_탭이나_키바_위_16에_뜬다(phone_page):
    pg = phone_page
    _phone_terminal(pg)
    assert pg.evaluate("() => document.getElementById('mic-btn-wrap').parentElement.id") == "vt-mic-fab"
    if not pg.locator("#mic-btn-wrap").is_visible():
        pytest.skip("이 서버에는 음성 기능이 없어 마이크가 숨는다(.needs-voice)")
    fab, nav = _rect(pg, "#mic-btn-wrap"), _rect(pg, "#vt-mnav-bottom")
    assert (round(fab["w"]), round(fab["h"])) == (56, 56), fab
    assert round(nav["y"] - fab["b"]) == 16, (fab, nav)
    assert round(PHONE["width"] - fab["r"]) == 16
    pg.locator("#keybar-open-btn").click()
    pg.wait_for_function("() => !document.getElementById('keybar').classList.contains('closed')")
    pg.wait_for_timeout(200)
    fab, kb = _rect(pg, "#mic-btn-wrap"), _rect(pg, "#keybar")
    assert round(kb["y"] - fab["b"]) == 16, (fab, kb)
    assert round(kb["h"]) in (90, 91), kb   # 키 36×2 + 간격 6 + 패딩 6×2 (+ 위 테두리 1)
    # 다른 탭에서는 안 보인다.
    pg.locator('#vt-mnav-bottom [data-mnav="fleet"]').click()
    pg.wait_for_timeout(200)
    assert not pg.locator("#mic-btn-wrap").is_visible()


def test_폰_집중_모드는_상단바_버튼으로_들어가고_끌어내리기로_나온다(phone_page):
    pg = phone_page
    _phone_terminal(pg)
    btn = pg.locator("#vt-focus-btn")
    assert btn.is_visible()
    assert (round(_rect(pg, "#vt-focus-btn")["w"]), round(_rect(pg, "#topbar")["h"])) == (44, 52)
    btn.click()
    pg.wait_for_function("() => document.documentElement.classList.contains('vt-focus')")
    assert not pg.locator("#topbar").is_visible()
    assert not pg.locator("#vt-mnav-bottom").is_visible()
    assert pg.locator("#keybar").is_visible(), "닫혀 있던 키바도 집중 모드에서는 보인다"
    assert round(PHONE["height"] - _rect(pg, "#keybar")["b"]) == 0
    assert pg.evaluate("() => document.getElementById('mic-btn-wrap').parentElement.id") == "keybar-mic-slot"
    pill = _rect(pg, "#vt-focus-pill")
    assert round(pill["h"]) == 28, pill
    edge = _rect(pg, "#vt-focus-edge")
    assert round(edge["h"]) == 24
    # 덜 끌면 제자리(마우스 포인터로 끌어도 같은 pointer 이벤트다).
    pg.mouse.move(195, 8)
    pg.mouse.down()
    pg.mouse.move(195, 50, steps=4)
    pg.mouse.up()
    assert pg.evaluate("() => document.documentElement.classList.contains('vt-focus')")
    pg.mouse.move(195, 8)
    pg.mouse.down()
    pg.mouse.move(195, 90, steps=6)
    assert pg.locator("#vt-focus-hint").is_visible()
    pg.mouse.up()
    pg.wait_for_function("() => !document.documentElement.classList.contains('vt-focus')")
    assert pg.locator("#topbar").is_visible() and pg.locator("#vt-mnav-bottom").is_visible()
    assert pg.evaluate("() => document.getElementById('mic-btn-wrap').parentElement.id") == "vt-mic-fab"
    # 알약의 나가기로도 나간다.
    btn.click()
    pg.wait_for_function("() => document.documentElement.classList.contains('vt-focus')")
    pg.locator("#vt-focus-pill .vt-focus-pill-exit").click()
    pg.wait_for_function("() => !document.documentElement.classList.contains('vt-focus')")


def test_폰_세션은_저장소_묶음_2열_타일이고_입력_대기는_테두리로_답_버튼은_없다(phone_page):
    """세션 로직 점검 단계 7(시안 T1) — 폰 세션 목록은 저장소 머리 + 2열 타일. 입력 대기 타일은 호박색 테두리이고,
    목록 안에서 답하는 버튼은 없다(답은 터미널에서). 하단 탭 「입력 대기」 배지는 그대로 1."""
    pg = phone_page
    _phone_terminal(pg)
    name = pg.evaluate("() => { const s = Object.values(window.allSessions())[0]; return s && (s.tmuxName || s.tmux_name) || null; }")
    pg.locator('#vt-mnav-bottom [data-mnav="fleet"]').click()
    pg.wait_for_selector("#vt-fleet .vt-tile", timeout=15000)
    grid = pg.evaluate("""() => { const g = document.querySelector('#vt-fleet .vt-tile-grid'); const cs = getComputedStyle(g);
      return { cols: cs.gridTemplateColumns.split(' ').length, head: !!g.closest('.vt-fleet-repo').querySelector('.vt-fleet-repo-head') }; }""")
    assert grid == {"cols": 2, "head": True}, grid
    if not name:
        return
    got = pg.evaluate("""async (n) => {
      const snap = () => window.vtApplyAgentSnapshot({ e2e: { tmux_session: n, session_id: 'e2e-w', status: 'waiting',
        kind: 'approval', question: 'npm test', options: [{ key: '1', label: '예' }, { key: '3', label: '아니요' }] } });
      for (let i = 0; i < 40; i++) {
        snap();
        await new Promise((r) => requestAnimationFrame(() => r()));
        const tile = document.querySelector('#vt-fleet .vt-tile[data-state="waiting"]');
        const badge = document.getElementById('vt-mnav-badge-waiting');
        const shown = !!badge && badge.getClientRects().length > 0;
        if (tile && shown) return { border: getComputedStyle(tile).boxShadow !== 'none', answers: document.querySelectorAll('#vt-fleet .vt-fleet-answers, #vt-fleet .vt-srow-answers').length,
          line: tile.querySelector('.vt-tile-line').textContent.trim(), text: badge.textContent.trim() };
      }
      return null;
    }""", name)
    assert got and got["border"] and got["answers"] == 0 and got["text"] == "1", got
    assert got["line"].startswith("승인 요청"), got


# ── 리디자인 후속(셸) — 활동 막대 순서 · 집중 모드 미리보기 · 레일 접기 · MCP 관리 창 ─────────────────────
# 스크린샷은 /tmp/fua-shots/에 남긴다(검증 기록용, 단언과 무관).

_SHOTS = Path("/tmp/fua-shots")


def _shot(pg, name: str, **kw) -> None:
    _SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(_SHOTS / f"{name}.png"), **kw)


def _open_settings_section(pg, label: str) -> None:
    pg.locator("#vt-activitybar .vt-act-settings").click(timeout=15000)
    pg.wait_for_selector("#vt-settings .vt-set-navitem", timeout=10000)
    pg.locator("#vt-settings .vt-set-navitem", has_text=label).first.click()


def test_활동_막대_순서_설정이_막대에_바로_반영되고_숨긴_활동은_팔레트로_열린다(page):
    _open_settings_section(page, "상태 막대 · 활동 막대")
    side = page.locator("#vt-settings .vt-set-side-actcfg")
    expect(side).to_be_visible()
    assert page.locator("#vt-settings .vt-actcfg-inline").is_hidden(), "넓은 창에서는 오른쪽 칸만 보인다"
    _shot(page, "o05-activity-order")
    # 큐 숨기기 → 활동 막대에서 바로 빠진다(새로고침 없음).
    side.locator('.vt-actcfg-item[data-activity="queue"] [aria-pressed]').click()
    page.wait_for_function("() => !document.querySelector('#vt-activitybar [data-activity=\"queue\"]')", timeout=5000)
    # 시스템을 맨 위(세션 바로 아래)로 — ↑ 여러 번.
    for _ in range(8):
        up = side.locator('.vt-actcfg-item[data-activity="system"] button[aria-label$="위로"]')
        if up.is_disabled():
            break
        up.click()
    ids = page.evaluate("() => [...document.querySelectorAll('#vt-activitybar [role=\"tab\"]')].map((b) => b.dataset.activity)")
    assert ids[:2] == ["sessions", "system"] and "queue" not in ids, ids
    # 아래 무리: 설정을 맨 위로.
    side.locator('.vt-actcfg-item[data-activity="settings"] button[aria-label$="위로"]').click()
    side.locator('.vt-actcfg-item[data-activity="settings"] button[aria-label$="위로"]').click()
    order = page.evaluate("""() => {
      const y = (s) => document.querySelector(s).getBoundingClientRect().top;
      return [y('#vt-activitybar .vt-act-settings'), y('#vt-activitybar .vt-act-mcp')];
    }""")
    assert order[0] < order[1], order
    _shot(page, "o05-activity-order-changed")
    # 좁은 창(1099 이하): 오른쪽 칸 대신 구역 아래 사본이 보인다.
    page.set_viewport_size({"width": 1024, "height": 800})
    page.wait_for_timeout(200)
    assert page.locator("#vt-settings .vt-set-side-actcfg").is_hidden()
    expect(page.locator("#vt-settings .vt-actcfg-inline")).to_be_visible()
    page.locator("#vt-settings .vt-actcfg-inline").scroll_into_view_if_needed()
    _shot(page, "o05-activity-order-1024")
    page.set_viewport_size(WIDE)
    page.locator("#vt-settings .vt-vw-x").click()
    # 숨긴 큐는 팔레트로 열리고 사이드바에 뜬다.
    page.evaluate("window.openPalette()")
    page.locator("#vt-qo-input").fill("프롬프트 큐")
    page.get_by_text("프롬프트 큐", exact=True).first.click()
    page.wait_for_selector("#vt-side .vt-side-tools:not([hidden]) #vt-queue", timeout=10000)
    # 되돌리기(다음 테스트에 남지 않게 — 기기 설정은 테스트 정리가 지우지만 명시적으로).
    page.evaluate("() => window.vtSettingsSet('ui.activity.layout', '')")
    page.wait_for_selector('#vt-activitybar [data-activity="queue"]', timeout=5000)


def test_집중_모드_미리보기가_토글을_따른다(page):
    _open_settings_section(page, "모양")
    fm = page.locator("#vt-settings .vt-setpv-focus")
    fm.scroll_into_view_if_needed()
    expect(fm).to_be_visible()
    box = page.evaluate("""() => {
      const r = document.querySelector('#vt-settings .vt-setpv-fm').getBoundingClientRect();
      const p = document.querySelector('#vt-settings .vt-set-preview').getBoundingClientRect();
      return { h: Math.round(r.height), inside: r.right <= p.right + 0.5 && r.left >= p.left - 0.5 };
    }""")
    assert box["h"] == 170 and box["inside"], box
    _shot(page, "o04b-focus-preview")
    page.evaluate("() => { window.vtSettingsSet('ui.focus.edgeReveal', false); window.vtSettingsSet('ui.focus.pill', false); }")
    page.wait_for_timeout(100)
    assert page.locator("#vt-settings .vt-setpv-fm-edge").first.is_hidden()
    assert page.locator("#vt-settings .vt-setpv-fm-pill").is_hidden()
    _shot(page, "o04b-focus-preview-off")
    page.evaluate("() => { window.vtSettingsSet('ui.focus.edgeReveal', true); window.vtSettingsSet('ui.focus.pill', true); }")


def test_레일_저장소_묶음을_접고_새로고침에도_유지되고_분할_묶음은_칸_표식이다(isolated_page):
    """세션 로직 점검 단계 5 — 레일은 저장소 묶음(가지 그래프)이다. 머리를 누르면 접히고(기기 설정 rail.view),
    새로고침해도 유지된다. 분할 화면 묶음은 구역이 따로 없고 칸마다 작은 표식(.vt-rg-group)만 붙으며, 이름은 칸 메뉴로 바꾼다."""
    page = isolated_page
    page.evaluate("() => window.createSession && window.createSession()")
    page.wait_for_selector(".vt-pane .vt-pane-body", timeout=15000)
    page.wait_for_timeout(500)
    page.evaluate("() => window.splitActivePane && window.splitActivePane('row')")
    page.wait_for_selector(".vt-split-resizer", timeout=10000)
    page.evaluate("() => window.createSession && window.createSession({ place: 'pane' })")
    session_ids = []
    try:
        page.wait_for_function("() => Object.keys(window.allSessions()).length === 2", timeout=10000)
        session_ids = page.evaluate("() => Object.keys(window.allSessions())")
        page.evaluate("() => window.vtSettingsSet('ui.side.activity', 'sessions')")
        page.wait_for_function("() => document.querySelectorAll('#vt-wgrail .vt-rg-node .vt-rg-group').length === 2", timeout=15000)
        _shot(page, "d02-rail-expanded")
        assert page.locator("#vt-wgrail .vt-view-group").count() == 0, "분할 묶음 구역은 없다"
        # 묶음 머리가 없으니 이름은 칸 메뉴 「묶음 이름 바꾸기」로 바꾼다(세션 로직 점검 후속) — 두 칸의 표식 이름이 함께 바뀐다.
        node = page.locator("#vt-wgrail .vt-rg-node", has=page.locator(".vt-rg-group")).first
        node.hover()
        node.locator(".vt-rg-more").click()
        page.locator(".vt-menu-item", has_text="묶음 이름 바꾸기").first.click()
        dlg = page.locator(".vt-dialog-input").last
        dlg.wait_for(timeout=5000)
        dlg.fill("e2e 묶음")
        dlg.press("Enter")
        page.wait_for_function(
            "() => [...document.querySelectorAll('#vt-wgrail .vt-rg-node .vt-rg-group')].filter((e) => (e.getAttribute('aria-label') || '').includes('e2e 묶음')).length === 2",
            timeout=10000)
        # 접으면 칸(.vt-rg-group)이 사라지므로 묶음은 이름(aria-label)으로 다시 찾는다.
        label = page.locator("#vt-wgrail .vt-rg", has=page.locator(".vt-rg-group")).first.get_attribute("aria-label")
        grp = page.locator(f'#vt-wgrail .vt-rg[aria-label="{label}"]')
        head = grp.locator(".vt-rg-head")
        head.click()
        expect(head).to_have_attribute("aria-expanded", "false")
        assert grp.locator(".vt-rg-node").count() == 0
        _shot(page, "d02-rail-repo-collapsed")
        # 기기 설정이라 새로고침해도 남는다(저장은 비동기 PUT — 잠깐 기다린다).
        page.wait_for_timeout(600)
        page.reload()
        page.wait_for_function("() => document.documentElement.dataset.appReady === 'true'", timeout=20000)
        page.evaluate("() => window.vtSettingsSet('ui.side.activity', 'sessions')")
        head = page.locator("#vt-wgrail .vt-rg-head[aria-expanded='false']").first
        expect(head).to_be_visible(timeout=15000)
        head.click()
        page.wait_for_selector("#vt-wgrail .vt-rg-node", timeout=5000)
    finally:
        session_ids = session_ids or page.evaluate("() => Object.keys(window.allSessions())")
        for sid in session_ids:
            page.evaluate("(id) => window.removeSession && window.removeSession(id)", sid)
        page.evaluate("() => window.vtSettingsSet('rail.view', '')")
        page.wait_for_timeout(300)


def test_레일_칸에_직접_만든_세션의_만든_곳_글이_없다(page, server):
    """세션 로직 점검 단계 5 — CLI·tmux로 직접 만든 세션에 붙던 「직접 만듦」은 정보가 없어 지웠다. 만든 곳은 다른 맥에서
    만든 세션에만 아이콘으로 붙는다. 칸의 ⋯는 늘 칸 안 같은 자리다."""
    base, token = server
    if os.environ.get("VT_E2E_URL"):
        pytest.skip("격리 서버에서만 tmux 소켓을 직접 만진다")
    sock = _tmux_socket(int(base.rsplit(":", 1)[1]))
    subprocess.run(["tmux", "-L", sock, "new-session", "-d", "-s", "fua-ext"], check=True)
    try:
        page.evaluate("() => window.vtSettingsSet('ui.side.activity', 'sessions')")
        node = page.locator("#vt-wgrail .vt-rg-node", has=page.locator(".vt-rg-name", has_text="fua-ext")).first
        expect(node).to_be_visible(timeout=20000)
        assert node.locator(".vt-srow-origin").count() == 0
        assert "직접 만듦" not in node.inner_text()
        geo = node.evaluate("""(n) => { const m = n.querySelector('.vt-rg-more').getBoundingClientRect(); const r = n.getBoundingClientRect();
          return { inside: m.right <= r.right + 0.5 && m.left >= r.left, visible: getComputedStyle(n.querySelector('.vt-rg-more')).display !== 'none' }; }""")
        assert geo == {"inside": True, "visible": True}, geo
        _shot(page, "d02-rail-origin")
    finally:
        subprocess.run(["tmux", "-L", sock, "kill-session", "-t", "fua-ext"], check=False)


def test_에이전트_묶음_재시작은_목록을_보여_주고_못_하는_세션은_이유와_함께_뺀다(page, server, tmp_path):
    """관리 창 바닥 막대의 「…의 에이전트 모두 재시작」(2026-12). 그 맥의 Claude·Codex 세션을 모아 보여 주고, 재시작할 수
    없는 세션(여기서는 상태 훅이 없는 가짜 claude)은 체크할 수 없게 이유와 함께 둔다. 고른 것이 없으면 예약 버튼이 꺼진다."""
    base, token = server
    if os.environ.get("VT_E2E_URL"):
        pytest.skip("격리 서버에서만 tmux 소켓을 직접 만진다")
    fake = tmp_path / "bin" / "claude"
    fake.parent.mkdir()
    # 복사본은 macOS 서명 검사로 죽는다 — 링크로 띄우면 프로세스 이름이 claude가 된다. `/bin/sleep`은 쓰지 않는다:
    # Ubuntu 26.04(uutils)의 sleep은 다른 이름으로 부르면 바로 끝나 세션이 사라진다. bash는 내장 read로 입력을 기다린다.
    fake.symlink_to("/bin/bash")
    sock = _tmux_socket(int(base.rsplit(":", 1)[1]))
    subprocess.run(["tmux", "-L", sock, "new-session", "-d", "-s", "fua-batch", str(fake), "-c", "read _"], check=True)
    try:
        page.locator("#vt-activitybar .vt-act-mcp").click()
        page.wait_for_selector("#vt-mcp .vt-agent-config .vt-ac-footer", timeout=30000)
        page.locator("#vt-mcp .vt-ac-batch-open").click(timeout=20000)
        row = page.locator("#vt-mcp .vt-ac-batch-row", has_text="fua-batch")
        expect(row).to_be_visible(timeout=20000)
        assert row.locator("input[type=checkbox]").is_disabled()
        assert "off" in (row.get_attribute("class") or "")
        assert row.locator(".vt-mcp-meta").inner_text().strip(), "제외 이유가 보인다"
        go = page.locator("#vt-mcp .vt-ac-batch .vt-chip.active")
        if page.locator("#vt-mcp .vt-ac-batch-row input:not([disabled])").count() == 0:
            assert go.is_disabled(), "고를 세션이 없으면 예약 버튼이 꺼진다"
        assert page.locator("#vt-mcp .vt-ac-batch-open").count() == 0, "고르는 동안 여는 버튼은 숨는다"
        _shot(page, "batch-restart-pick")
        page.locator("#vt-mcp .vt-ac-batch").get_by_role("button", name="닫기").click()
        expect(page.locator("#vt-mcp .vt-ac-batch")).to_have_count(0)
        page.locator("#vt-mcp .vt-vw-x").click()
    finally:
        subprocess.run(["tmux", "-L", sock, "kill-session", "-t", "fua-batch"], check=False)


def test_MCP_관리_창이_P09b_치수를_따른다(page):
    """창 크기(1240)와 큰 글자는 그대로, 안쪽만 P09-b 배치: 위 막대 · 왼쪽 탐색 200 · 행 머리 56 · 바닥 막대.
    옛 보관함으로 넘어가면 두 단 배치가 걷히고 원래 여백(20)으로 돌아간다."""
    page.locator("#vt-activitybar .vt-act-mcp").click()
    page.wait_for_selector("#vt-mcp .vt-agent-config .vt-ac-nav", timeout=30000)
    page.wait_for_selector("#vt-mcp .vt-ac-entry", timeout=30000)
    page.wait_for_timeout(300)
    _shot(page, "p09b-mcp-window")
    geo = page.evaluate("""() => {
      const q = (s) => document.querySelector(s);
      const r = (s) => q(s).getBoundingClientRect();
      const body = q('#vt-mcp .vt-vw-body');
      return {
        card: Math.round(r('#vt-mcp .vt-viewer-card').width),
        nav: Math.round(r('#vt-mcp .vt-ac-nav').width),
        navLeftOfPane: r('#vt-mcp .vt-ac-nav').right <= r('#vt-mcp .vt-ac-pane').left + 0.5,
        head: Math.round(r('#vt-mcp .vt-ac-itemhead').height),
        current: q('#vt-mcp .vt-ac-navitem[aria-current="page"]').textContent,
        footerInCard: r('#vt-mcp .vt-ac-footer').bottom <= r('#vt-mcp .vt-viewer-card').bottom + 0.5,
        bodyFits: body.scrollHeight <= body.clientHeight + 1,
        padTop: getComputedStyle(body).paddingTop,
      };
    }""")
    assert geo["card"] == 1240, geo
    assert geo["nav"] == 200 and geo["navLeftOfPane"], geo
    assert geo["head"] == 56, geo
    assert geo["current"].startswith("목록·분류"), geo
    assert geo["footerInCard"] and geo["bodyFits"], geo
    assert geo["padTop"] == "0px", geo
    page.locator("#vt-mcp .vt-ac-itemhead").first.click()
    _shot(page, "p09b-mcp-row-open")
    page.locator("#vt-mcp .vt-ac-navitem", has_text="프리셋").click()
    _shot(page, "p09b-mcp-presets")
    page.get_by_role("button", name="기존 MCP 보관함·상세 관리").click(timeout=10000)
    page.wait_for_selector("#vt-mcp .vt-mcp-worktabs", timeout=30000)
    pad = page.evaluate("() => getComputedStyle(document.querySelector('#vt-mcp .vt-vw-body')).paddingTop")
    assert pad == "20px", pad
    _shot(page, "p09b-mcp-legacy")
    page.locator("#vt-mcp .vt-vw-x").click()
    # 폰 — 한 단, 탐색은 가로 띠, 가로 넘침 없음.
    page.set_viewport_size(COMPACT)
    page.evaluate("window.openPalette()")
    page.locator("#vt-qo-input").fill("MCP · 스킬")
    page.get_by_text("MCP · 스킬 관리", exact=True).click()
    page.wait_for_selector("#vt-mcp .vt-agent-config .vt-ac-entry", timeout=30000)
    page.wait_for_timeout(300)
    _shot(page, "p09b-mcp-phone")
    m = page.evaluate("""() => {
      const body = document.querySelector('#vt-mcp .vt-vw-body');
      return { sw: body.scrollWidth, cw: body.clientWidth };
    }""")
    assert m["sw"] <= m["cw"] + 1, m


# ── 폰 후속(미룬 항목) — 키바 수식키 문구 · OTP 6칸 · 설정 상세 · 파일 편집 키 줄 ─────────────────────
# 스크린샷은 /tmp/fud-shots/에 남긴다(검증 기록용, 단언과 무관).
_FUD_SHOTS = Path("/tmp/fud-shots")


def _fud_shot(pg, name):
    try:
        _FUD_SHOTS.mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(_FUD_SHOTS / f"e2e-{name}.png"))
    except (OSError, PlaywrightError):
        pass


def test_폰_키바_수식키_문구는_다음_키만과_잠김을_말하고_키를_밀지_않는다(phone_page):
    pg = phone_page
    _phone_terminal(pg)
    pg.locator("#keybar-open-btn").click()
    pg.wait_for_function("() => !document.getElementById('keybar').classList.contains('closed')")
    keys = ("() => [...document.querySelectorAll('#keybar-mods .kb, #keybar-arrows .kb')].map(b => {"
            " const r = b.getBoundingClientRect(); return [Math.round(r.x), Math.round(r.y), Math.round(r.width)]; })")
    hint = "() => document.getElementById('keybar-mod-hint').textContent"
    before, height = pg.evaluate(keys), _rect(pg, "#keybar")["h"]
    assert pg.evaluate(hint) == ""
    ctrl = pg.locator('#keybar .kb-mod[data-mod="ctrl"]')
    ctrl.tap()
    assert pg.evaluate(hint) == "Ctrl 다음 키만"
    _fud_shot(pg, "keybar-once")
    ctrl.tap()
    assert pg.evaluate(hint) == "Ctrl 잠김"
    _fud_shot(pg, "keybar-locked")
    assert pg.evaluate(keys) == before, "문구가 생겨도 키 자리가 그대로다"
    assert _rect(pg, "#keybar")["h"] == height
    box = _rect(pg, "#keybar-mod-hint")
    assert box["w"] > 100 and box["h"] <= 36, box
    ctrl.tap()
    assert pg.evaluate(hint) == ""


def test_폰_OTP는_6칸이고_붙여넣기와_Backspace가_칸을_넘나든다(browser, server):
    base, _ = server
    ctx = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
    posts = []

    def fake_auth(route):
        body = route.request.post_data_json or {}
        posts.append(body.get("otp"))
        if "otp" not in body:
            route.fulfill(status=401, json={"error": "otp_required"})
        else:
            route.fulfill(status=401, json={"error": "otp_invalid", "remaining": 4})
    try:
        pg = ctx.new_page()
        pg.route("**/api/auth", fake_auth)
        pg.goto(f"{base}/")
        pg.wait_for_selector("#login-pass", state="visible", timeout=10000)
        pg.fill("#login-pass", "whatever")
        pg.click("#login-submit")
        pg.wait_for_function("() => !document.getElementById('login-otp-wrap').hidden")
        boxes = pg.locator("#login-otp-boxes .login-otp-box")
        assert boxes.count() == 6
        form, last = _rect(pg, "#login-form"), _rect(pg, "#login-otp-boxes .login-otp-box:last-child")
        assert last["r"] <= form["r"] and form["r"] <= PHONE["width"], (form, last)
        assert round(last["h"]) == 52
        pg.wait_for_function("() => document.activeElement?.dataset?.otpIndex === '0'")
        pg.keyboard.type("1234")
        val = "() => document.getElementById('login-otp').value"
        assert pg.evaluate(val) == "1234"
        _fud_shot(pg, "otp-typed")
        pg.keyboard.press("Backspace")
        assert pg.evaluate(val) == "123"
        assert pg.evaluate("() => document.activeElement.dataset.otpIndex") == "3"
        pg.evaluate("""() => { const dt = new DataTransfer(); dt.setData('text', '246 813');
            document.activeElement.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true })); }""")
        assert pg.evaluate(val) == "246813"
        pg.click("#login-submit")
        expect(pg.locator("#login-err-msg")).to_contain_text("인증 코드가 올바르지 않습니다")
        assert pg.evaluate(val) == ""
        assert posts == [None, "246813"]
        _fud_shot(pg, "otp-invalid")
    finally:
        ctx.close()


def test_폰_설정_상세는_행_56에_컨트롤을_오른쪽에_두고_모든_항목이_그려진다(phone_page):
    pg = phone_page

    def open_home():
        pg.locator("#vt-mnav-bottom button").nth(4).click()
        pg.wait_for_timeout(150)
        if not pg.locator(".vt-set-mobile-link").first.is_visible():
            pg.locator(".vt-set-back").click()
        pg.wait_for_selector(".vt-set-mobile-link", timeout=5000)

    open_home()
    names = pg.evaluate("() => [...document.querySelectorAll('.vt-set-mobile-link strong')].map(e => e.textContent)")
    sections = names[names.index("터미널"):] if "터미널" in names else names
    assert len(sections) >= 6, names
    for i, name in enumerate(sections):
        if i:
            open_home()
        pg.locator(".vt-set-mobile-link", has_text=name).first.click()
        pg.wait_for_selector(".vt-set-intro .vt-set-title", timeout=5000)
        expect(pg.locator(".vt-set-intro .vt-set-title")).to_have_text(name)
        intro = _rect(pg, ".vt-set-intro")
        assert round(intro["h"]) == 48, (name, intro)
        over = pg.evaluate("() => [...document.querySelectorAll('#vt-set-body *')].filter(e => {"
                           " const r = e.getBoundingClientRect(); return r.width && r.right > innerWidth + 1; }).length")
        assert over == 0, f"{name}: 가로로 넘친 요소 {over}개"
        _fud_shot(pg, f"settings-{i:02d}")
        if name == "터미널":
            row = pg.evaluate("""() => { const t = document.querySelector('.vt-set-row > .vt-switch'); const r = t.closest('.vt-set-row');
                const a = t.getBoundingClientRect(), m = r.querySelector('.vt-set-meta').getBoundingClientRect(), rr = r.getBoundingClientRect();
                return { dir: getComputedStyle(r).flexDirection, h: rr.height, right: a.left > m.left + 100,
                         track: getComputedStyle(t, '::before').width }; }""")
            assert row["dir"] == "row" and row["right"] and row["h"] >= 56 and row["track"] == "40px", row


def test_폰_파일_편집은_아래_탭을_숨기고_키_줄로_고치고_저장한다(phone_page):
    pg = phone_page
    target = _viewer_file("phone-edit.txt")
    Path(target).write_text("alpha\nbeta\n")
    try:
        _open_overlay(pg, target)
        pg.locator("#vt-file .vt-vw-edit-btn").click()
        pg.wait_for_selector("#vt-edit-keys:not([hidden])", timeout=5000)
        assert pg.evaluate("() => document.documentElement.classList.contains('vt-mobile-editing')")
        assert not pg.locator("#vt-mnav-bottom").is_visible()
        row = _rect(pg, "#vt-edit-keys")
        assert round(row["b"]) == PHONE["height"] and 44 <= round(row["h"]) <= 46, row
        labels = pg.locator("#vt-edit-keys button").all_inner_texts()
        assert labels == ["Tab", "←", "→", "↑", "↓", "Esc", "저장"], labels
        card = _rect(pg, "#vt-file .vt-viewer-card")
        assert card["b"] <= row["y"] + 1, (card, row)
        pg.evaluate(f"() => {{ const v = {_EDOC}; v.focus(); v.dispatch({{ selection: {{ anchor: 0 }} }}); }}")
        pg.locator('#vt-edit-keys [data-key="ArrowDown"]').tap()
        pg.locator('#vt-edit-keys [data-key="Tab"]').tap()
        assert pg.evaluate(f"() => {_EDOC}.state.doc.toString()") != "alpha\nbeta\n"
        _fud_shot(pg, "edit-row")
        pg.locator("#vt-edit-keys .vt-edit-keys-save").tap()
        pw = pg.locator(".vt-dialog-input")
        pw.wait_for(timeout=10000)
        assert not pg.locator("#vt-edit-keys").is_visible(), "대화상자 위에는 키 줄을 걷는다"
        pw.fill(E2E_PASSWORD)
        pg.locator(".vt-dialog-ok").click()
        expect(pg.locator("#vt-file .vt-vw-ss")).to_contain_text("저장됨", timeout=10000)
        saved = Path(target).read_text()
        assert saved != "alpha\nbeta\n" and saved.startswith("alpha\n"), saved
        pg.locator("#vt-file .vt-vw-edit-tools button", has_text="편집 끝내기").click()
        pg.wait_for_function("() => !document.documentElement.classList.contains('vt-mobile-editing')")
        assert not pg.locator("#vt-edit-keys").is_visible()
    finally:
        _close_overlay(pg)
    pg.wait_for_timeout(200)
    assert pg.locator("#vt-mnav-bottom").is_visible()


# ── 후속: 위험 포트 번호 확인(P06-d) · windows/vscode 각진 컨트롤 ──────────────────

_FUP_SHOTS = Path("/tmp/fup-shots")
# port_share_store.danger_reason 이 위험하다고 보는 포트 중 이 기계에서 비어 있을 법한 것들(ngrok · cloudflared · Docker · 프록시 범위).
_DANGER_CANDIDATES = [4043, 4042, 4041, 20245, 20244, 20243, 2376, 2375] + list(range(7899, 7849, -1))


def _fup_shot(pg, name: str, **kw) -> None:
    _FUP_SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(_FUP_SHOTS / f"{name}.png"), **kw)


def _listen_on_danger_port():
    """위험 목록 안의 빈 포트 하나에 진짜 리스너를 띄운다(포트 패널은 lsof 로 본 것만 보인다). (proc, port)."""
    for p in _DANGER_CANDIDATES:
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p))
        except OSError:
            continue
        finally:
            s.close()
        proc = subprocess.Popen([sys.executable, "-m", "http.server", str(p), "--bind", "127.0.0.1"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd="/tmp")
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", p), timeout=0.3):
                    return proc, p
            except OSError:
                time.sleep(0.1)
        proc.kill()
    pytest.skip("위험 목록 안에 빈 포트가 없다")


def test_위험_포트_공개는_포트_번호를_그대로_입력해야_켜진다(page, server):
    """서버가 409 dangerous_port 로 거부하면 확인 창이 뜨고, 정확한 번호를 입력해야 「공개」가 켜진다.
    취소하면 force 요청이 안 나가고, 확인하면 그때만 force_danger:true 로 다시 보낸다. 이 격리 서버는
    VT_NETWORK_MODE=localhost 라 그 다시 보낸 요청도 network_mode 409 로 끝난다 — 터널은 열리지 않는다."""
    base, _ = server
    assert page.context.request.post(f"{base}/api/auth/elevate", data={"password": E2E_PASSWORD}).ok
    proc, port = _listen_on_danger_port()
    sent: list[dict] = []
    page.on("request", lambda r: sent.append(json.loads(r.post_data or "{}"))
            if r.method == "POST" and f"/api/ports/{port}/expose" in r.url else None)
    try:
        _open_dock(page, "포트")
        row = page.locator(f'#vt-dock .vt-pt-row[data-pk^="{port}:"]').first
        row.wait_for(timeout=20000)

        def open_danger_dialog():
            row.hover()
            row.locator('button[aria-label="공개"]').click()
            page.locator(".vt-dialog .vt-dialog-ok").last.click()          # 일반 공개 창의 「공개」
            page.wait_for_selector(".vt-pt-danger-dialog .vt-pt-danger-input", timeout=10000)
            return page.locator(".vt-pt-danger-dialog")

        dlg = open_danger_dialog()
        ok = dlg.locator(".vt-dialog-ok")
        assert sent == [{"confirm": True, "mode": "session", "ttl": 3600, "auto_renew": False}], sent
        expect(ok).to_be_disabled()
        assert page.evaluate("() => document.activeElement.classList.contains('vt-dialog-cancel')"), "기본 초점은 취소"
        inp = dlg.locator(".vt-pt-danger-input")
        inp.fill(str(port)[:-1])
        expect(ok).to_be_disabled()
        inp.fill(str(port) + "0")
        expect(ok).to_be_disabled()
        inp.fill(str(port))
        expect(ok).to_be_enabled()
        page.keyboard.press("Escape")
        expect(page.locator(".vt-pt-danger-dialog")).to_have_count(0)
        page.wait_for_timeout(300)
        assert len(sent) == 1, f"취소하면 force 요청이 없다: {sent}"

        dlg = open_danger_dialog()
        ok = dlg.locator(".vt-dialog-ok")
        inp = dlg.locator(".vt-pt-danger-input")
        inp.fill(str(port + 1))
        expect(ok).to_be_disabled()
        inp.fill(str(port))
        page.wait_for_timeout(150)
        _fup_shot(page, "p06d-danger-confirm-farshell")
        ok.click()
        expect(page.locator(".vt-pt-danger-dialog")).to_have_count(0)
        deadline = time.time() + 10
        while len(sent) < 3 and time.time() < deadline:
            page.wait_for_timeout(100)
        assert len(sent) == 3, sent
        assert "force_danger" not in sent[1], sent
        assert sent[2].get("force_danger") is True, sent
    finally:
        proc.kill()
        proc.wait(timeout=5)


@pytest.mark.parametrize("skin", ["windows", "vscode"])
def test_windows_vscode_스킨은_컨트롤이_2px로_각진다(page, skin):
    """두 스킨에서 --radius-xs/--radius-sm 이 2px(버튼·입력이 각짐), 큰 틀 --radius-lg 는 8px 그대로. 기본 스킨은 6px."""
    page.set_viewport_size(WIDE)
    page.evaluate("(s) => document.documentElement.setAttribute('data-skin', s)", skin)
    _open_dock(page, "포트")
    page.wait_for_timeout(300)
    r = page.evaluate("""() => {
      const cs = getComputedStyle(document.documentElement);
      const b = document.createElement('button'); b.className = 'vt-btn'; b.textContent = 'x';
      const i = document.createElement('input'); i.className = 'vt-dialog-input';
      document.body.append(b, i);
      const out = { xs: cs.getPropertyValue('--radius-xs').trim(), sm: cs.getPropertyValue('--radius-sm').trim(),
                    lg: cs.getPropertyValue('--radius-lg').trim(), btn: getComputedStyle(b).borderTopLeftRadius,
                    inp: getComputedStyle(i).borderTopLeftRadius };
      b.remove(); i.remove();
      return out;
    }""")
    assert r == {"xs": "2px", "sm": "2px", "lg": "8px", "btn": "2px", "inp": "2px"}, r
    _fup_shot(page, f"skin-{skin}-1440x900")
    page.evaluate("window.openPalette()")
    page.wait_for_timeout(300)
    _fup_shot(page, f"skin-{skin}-palette-1440x900")
    page.keyboard.press("Escape")
    page.evaluate("() => document.documentElement.setAttribute('data-skin', 'farshell')")
    assert page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--radius-sm').trim()") == "6px"


# ── 실기기 지적(2026-11) — 모바일 세션 카드 · 파일 면 ──

def _dfx_shot(pg, name: str) -> None:
    """화면 증거 — E2E_SHOT_DIR이 있을 때만 남긴다(기본은 저장하지 않는다)."""
    d = os.environ.get("E2E_SHOT_DIR")
    if d:
        Path(d).mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(Path(d) / f"{name}.png"))


def _mobile_ctx(browser, base):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, device_scale_factor=2)
    _login(ctx, base)
    return ctx


def _git_repo(path: Path, branch: str) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", branch, str(path)], check=True)
    return path


def _cli_started(base: str, token: str, name: str, cwd: Path, sid: str) -> None:
    """그 tmux 세션에서 CLI(Claude Code)를 켰다고 훅으로 알린다 — 저장소는 CLI를 켠 곳에 생긴다(저장소 2차).
    격리 소켓의 pane id와 $TMUX 모양으로 세션을 특정한다(훅 래퍼가 보내는 것과 같은 모양)."""
    socket_path = _tmux_for(base, "display-message", "-p", "-t", f"={name}:", "#{socket_path}").strip()
    pane = _tmux_for(base, "display-message", "-p", "-t", f"={name}:", "#{pane_id}").strip()
    _api(base, token, "POST", "/api/agent/event", {"event": "session_start", "agent": "claude", "pane": pane, "tmux": f"{socket_path},1,0",
                                                  "payload": {"session_id": sid, "cwd": str(cwd), "source": "startup"}})


def test_저장소_표식은_머리_우클릭으로_고르고_그_맥의_전역_설정이라_폰에도_같다(page, browser, server):
    """저장소 머리 아이콘(폴더 고정)을 저장소마다 아이콘·색으로 바꾼다(2026-11, shell/repo-marks.ts).
    데스크톱 레일은 머리 우클릭, 폰은 저장소 머리 꾹 누르기로 같은 선택판을 연다. 값은 그 맥의 전역 설정 rail.repoMarks."""
    if _BROWSE_DIR is None:
        pytest.skip("외부 서버(VT_E2E_URL)에서는 시험 저장소를 만들 수 없다")
    base, token = server
    repo = _git_repo(_BROWSE_DIR / "mark-repo", "main")
    made, ctx = [], None
    head = "#vt-wgrail section.vt-rg[aria-label='mark-repo'] .vt-rg-head"
    icon_of = "(sel) => { const e = document.querySelector(sel); return e && { html: e.innerHTML, color: e.style.color, bg: e.style.background }; }"
    badge_of = """(sel) => { const e = document.querySelector(sel); if (!e) return null;
      const cs = getComputedStyle(e), b = getComputedStyle(e, '::before');
      return { bg: cs.backgroundColor, color: cs.color, dot: b.content, dotBg: b.backgroundColor }; }"""
    try:
        r = _api(base, token, "POST", "/api/tmux/create", {"name": "mark-a", "cwd": str(repo)})
        made.append(r["id"])
        time.sleep(1)
        _cli_started(base, token, r["tmux_session"], repo, "mark-0")
        deadline = time.time() + 40
        while time.time() < deadline:
            listed = page.evaluate("async () => (await (await fetch('/api/session-catalog/projects')).json())")
            pid = next((p["id"] for p in (listed.get("projects") or []) if p.get("name") == "mark-repo" and p.get("registered")), None)
            if pid:
                break
            time.sleep(1)
        else:
            raise AssertionError("mark-repo 저장소가 목록에 등록되지 않았다")
        _reset_saved_layout(base, token)
        page.reload()
        page.wait_for_function("() => document.documentElement.dataset.appReady === 'true'", timeout=20000)
        page.evaluate("() => { window.vtSettingsSet('ui.side.activity', 'sessions'); window.vtSettingsSet('rail.repoMarks', ''); }")
        page.wait_for_selector(head, timeout=20000)
        before = page.evaluate(icon_of, head + " .vt-rg-ic")
        assert "M20 20a2 2 0 0 0 2-2V8" in before["html"] and not before["color"], before   # 기본은 폴더
        page.click(head, button="right")
        page.wait_for_selector(".vt-mark-pick", timeout=5000)
        assert page.locator(".vt-mark-pick .vt-mark-pick-name").inner_text() == "mark-repo"
        page.locator(".vt-mark-pick-ic[aria-label='코드']").click()
        page.locator(".vt-mark-pick-sw[aria-label='파랑']").click()
        assert page.locator(".vt-mark-pick").count() == 1, "고른 뒤에도 판은 열려 있다(아이콘과 색을 한 번에)"
        _dfx_shot(page, "mark-picker-desktop")
        page.keyboard.press("Escape")
        page.wait_for_selector(".vt-mark-pick", state="detached", timeout=5000)
        after = page.evaluate(icon_of, head + " .vt-rg-ic")
        assert "16 18 22 12 16 6" in after["html"] and "--color-term-blue" in after["color"], after
        # 2026-12 실행 중 세션이 있는 저장소는 머리의 세션 수가 초록 배지(점 + 수)로 보인다.
        page.wait_for_selector(head + " .vt-rg-live", timeout=20000)
        lb = page.evaluate(badge_of, head + " .vt-rg-live")
        assert lb and lb["bg"] not in ("", "transparent", "rgba(0, 0, 0, 0)") and lb["dot"] == '""', lb
        _dfx_shot(page, "repo-live-badge-desktop")
        saved = _api(base, token, "GET", "/api/workspace")["settings"].get("rail.repoMarks")
        assert json.loads(saved) == {"marks": {pid: {"icon": "code", "color": "blue"}}}, saved
        # 폰(같은 맥의 다른 기기)도 같은 표식 — 그리고 꾹 눌러 바꾼다.
        ctx = _mobile_ctx(browser, base)
        pg = ctx.new_page()
        _boot(pg, f"{base}/")
        fhead = "#vt-fleet section.vt-fleet-repo[aria-label='mark-repo'] .vt-fleet-repo-head"
        pg.wait_for_selector(fhead, timeout=20000)
        m = pg.evaluate(icon_of, fhead + " .vt-fleet-repo-ic")
        assert "16 18 22 12 16 6" in m["html"] and "--color-term-blue" in m["color"], m
        # 폰 화면은 머리가 먼저 그려지고 세션 수는 세션 목록이 온 뒤에 붙는다 — 배지가 나타날 때까지 기다린다.
        pg.wait_for_selector(fhead + " .vt-fleet-repo-n", timeout=20000)
        fb = pg.evaluate(badge_of, fhead + " .vt-fleet-repo-n")
        assert fb and fb["bg"] not in ("", "transparent", "rgba(0, 0, 0, 0)") and fb["dot"] == '""', fb
        _dfx_shot(pg, "repo-live-badge-390")
        pg.evaluate("""(sel) => { const h = document.querySelector(sel).querySelector('.vt-fleet-repo-name');
          const r = h.getBoundingClientRect();
          h.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerType: 'touch', clientX: r.left + 4, clientY: r.top + 4 })); }""", fhead)
        pg.wait_for_selector(".vt-mark-pick", timeout=5000)
        pg.evaluate("(sel) => document.querySelector(sel).querySelector('.vt-fleet-repo-name').dispatchEvent(new PointerEvent('pointerup', { bubbles: true, pointerType: 'touch' }))", fhead)
        pg.wait_for_timeout(500)
        assert pg.locator(".vt-mark-pick").count() == 1, "꾹 눌러 연 판이 손을 떼자마자 닫히면 안 된다"
        box = pg.locator(".vt-mark-pick").bounding_box()
        vw = pg.evaluate("() => window.innerWidth")
        assert box and box["x"] >= 0 and box["x"] + box["width"] <= vw, box
        _dfx_shot(pg, "mark-picker-390")
        pg.locator(".vt-mark-pick-ic[aria-label='서버']").click()
        pg.locator(".vt-mark-pick button", has_text="닫기").click()
        pg.wait_for_selector(".vt-mark-pick", state="detached", timeout=5000)
        assert 'x1="6"' in pg.evaluate(icon_of, fhead + " .vt-fleet-repo-ic")["html"], "폰 머리가 서버 아이콘으로"
        _dfx_shot(pg, "mark-fleet-390")
        saved = json.loads(_api(base, token, "GET", "/api/workspace")["settings"].get("rail.repoMarks"))
        assert saved == {"marks": {pid: {"icon": "server", "color": "blue"}}}, saved
        # 데스크톱도 새로고침 없이 따라온다(workspace_updated) — 그 뒤 「기본으로」.
        page.wait_for_function("(sel) => document.querySelector(sel).innerHTML.includes('x1=\"6\"')", arg=head + " .vt-rg-ic", timeout=10000)
        _dfx_shot(page, "mark-rail-desktop")
        page.click(head, button="right")
        page.locator(".vt-mark-pick button", has_text="기본으로").click()
        page.keyboard.press("Escape")
        back = page.evaluate(icon_of, head + " .vt-rg-ic")
        assert "M20 20a2 2 0 0 0 2-2V8" in back["html"] and not back["color"], back
        assert json.loads(_api(base, token, "GET", "/api/workspace")["settings"].get("rail.repoMarks")) == {"marks": {}}
        # 세션 목록 설정 › 저장소 탭의 표식 버튼 — 시트 위에서 판이 열리고, Esc는 판만 닫는다(시트는 남는다).
        page.click("#vt-wgrail .vt-wgrail-settings")
        page.click("#vt-repovis-tab-repos")
        btn = page.locator(".vt-repovis-mark[aria-label='mark-repo 표식 바꾸기']")
        btn.click()
        page.wait_for_selector(".vt-mark-pick", timeout=5000)
        page.locator(".vt-mark-pick-ic[aria-label='별']").click()
        page.locator(".vt-mark-pick-sw[aria-label='초록']").click()
        _dfx_shot(page, "mark-repovis-desktop")
        page.keyboard.press("Escape")
        page.wait_for_selector(".vt-mark-pick", state="detached", timeout=5000)
        assert page.locator("#vt-repovis-tab-repos").is_visible(), "Esc가 시트까지 닫았다"
        assert "--color-term-green" in (btn.get_attribute("style") or "")
        page.keyboard.press("Escape")
        page.wait_for_selector("#vt-repovis-tab-repos", state="detached", timeout=5000)
        star = page.evaluate(icon_of, head + " .vt-rg-ic")
        assert "M11.525 2.295" in star["html"] and "--color-term-green" in star["color"], star
        csp = [e for e in page.console_errors if "Content Security Policy" in e or "Refused to" in e]
        assert csp == [], csp
    finally:
        if ctx is not None:
            ctx.close()
        for sid in made:
            try:
                _api(base, token, "DELETE", f"/api/sessions/{sid}")
            except Exception:
                pass
        try:
            page.evaluate("() => window.vtSettingsSet('rail.repoMarks', '')")
        except Exception:
            pass
        _reset_saved_layout(base, token)


def test_모바일_저장소_머리는_브랜치를_온전히_보이고_이름만_줄임표로_줄인다(browser, server):
    """실기기: 「유휴 메인 demo-app /m… +1」 — 브랜치가 `/m…`로 잘려 어느 브랜치인지 알 수 없었다.
    세션 로직 점검 단계 7부터 폰 세션 목록은 저장소별 타일이고 브랜치는 저장소 머리(`.vt-fleet-repo-branch`)에 한 번 나온다.
    브랜치가 들어갈 만하면 말줄임이 없어야 하고, 모자랄 때는 저장소 이름이 줄어야 하며 머리 밖으로 넘치지 않아야 한다."""
    if _BROWSE_DIR is None:
        pytest.skip("외부 서버(VT_E2E_URL)에서는 시험 저장소를 만들 수 없다")
    base, token = server
    deep = _git_repo(_BROWSE_DIR / "client-projects" / "acme-platform" / "services" / "api-gateway-long-directory-name-that-keeps-going", "feat/auth")
    short = _git_repo(_BROWSE_DIR / "demo-app", "master")
    made = []
    ctx = None
    try:
        ids = []
        for name, cwd in (("dfx-deep", deep), ("dfx-short", short)):
            r = _api(base, token, "POST", "/api/tmux/create", {"name": name, "cwd": str(cwd)})
            made.append(r["id"])
            ids.append(r["tmux_session"])      # 이름은 별칭이고 tmux 이름은 서버가 정한 랜덤 ID다(2026-11)
        time.sleep(1)
        for i, (tmux_id, cwd) in enumerate(zip(ids, (deep, short))):
            _cli_started(base, token, tmux_id, cwd, f"dfx-{i}")     # 저장소는 CLI를 켠 곳에 생긴다
        _reset_saved_layout(base, token)
        ctx = _mobile_ctx(browser, base)
        pg = ctx.new_page()
        _boot(pg, f"{base}/")
        pg.wait_for_function(
            "() => [...document.querySelectorAll('#vt-fleet .vt-fleet-repo-bn')].map((e) => e.textContent).filter((t) => t === 'feat/auth' || t === 'master').length === 2",
            timeout=20000)
        pg.wait_for_timeout(500)
        heads = pg.evaluate("""() => [...document.querySelectorAll('#vt-fleet .vt-fleet-repo-head')].map((h) => {
          const m = (el) => el && { text: el.textContent, cw: el.clientWidth, sw: el.scrollWidth };
          // 「+」 버튼은 터치 영역을 위해 머리 오른쪽 여백까지 나간다(음수 여백) — 저장소 구역(좌우 12px 여백) 안이면 된다.
          const box = h.closest('.vt-fleet-repo').getBoundingClientRect();
          const over = [...h.children].some((c) => { const r = c.getBoundingClientRect(); return r.right > box.right + 1 || r.left < box.left - 1; });
          return { name: m(h.querySelector('.vt-fleet-repo-name')), br: m(h.querySelector('.vt-fleet-repo-bn')), over };
        })""")
        by = {h["br"]["text"]: h for h in heads if h["br"]}
        assert {"feat/auth", "master"} <= set(by), heads
        for text in ("feat/auth", "master"):
            h = by[text]
            # 브랜치는 잘리지 않는다 — 보이는 폭이 내용 폭과 같다.
            assert h["br"]["sw"] <= h["br"]["cw"] + 1, f"브랜치 {text}가 잘렸다: {h}"
            assert h["br"]["cw"] > 20, h
            assert not h["over"], f"저장소 구역 밖으로 넘쳤다: {h}"
        # 짧은 이름(demo-app)은 안 잘리고, 긴 이름은 줄임표로 준다(브랜치를 위해).
        assert by["master"]["name"]["sw"] <= by["master"]["name"]["cw"] + 1, by["master"]
        _dfx_shot(pg, "dfx-fleet-390")
    finally:
        if ctx is not None:
            ctx.close()
        for sid in made:
            try:
                _api(base, token, "DELETE", f"/api/sessions/{sid}")
            except Exception:
                pass
        _reset_saved_layout(base, token)


def test_모바일_파일_트리와_뷰어_본문은_칸_면_bg0이고_검정이_아니다(browser, server):
    """실기기: 파일 트리 · 마크다운 렌더 · 원문 영역이 위 크롬보다 훨씬 어두운 #000이었다 — `.vt-vw-body{background:var(--crust)}`
    (farshell 스킨에서 #000)와 편집기 줄 번호 칸이 `--crust`였다. 칸 면(`--color-bg-0`)으로 맞춘다."""
    if _BROWSE_DIR is None:
        pytest.skip("외부 서버(VT_E2E_URL)에서는 시험 파일을 열 수 없다")
    base, token = server
    ctx = _mobile_ctx(browser, base)
    try:
        pg = ctx.new_page()
        _boot(pg, f"{base}/")
        probe = """() => {
          const t = document.createElement('i'); t.style.background = 'var(--color-bg-0)'; document.body.append(t);
          const bg0 = getComputedStyle(t).backgroundColor; t.remove();
          const bgOf = (sel) => { const e = document.querySelector(sel); return e ? getComputedStyle(e).backgroundColor : null; };
          return { bg0, body: bgOf('#vt-file-body'), md: bgOf('#vt-file .vt-md'), gut: bgOf('#vt-file .cm-gutters'), dir: bgOf('#vt-dir-body') };
        }"""
        pg.click('#vt-mnav-bottom .vt-mnav-btn[data-mnav="files"]')
        pg.wait_for_selector("#vt-dir-body .vt-ft", timeout=15000)
        pg.wait_for_timeout(500)
        r = pg.evaluate(probe)
        assert r["dir"] == r["bg0"], f"파일 트리 본문이 칸 면이 아니다: {r}"
        _dfx_shot(pg, "dfx-files-390")
        pg.evaluate("(p) => window.openFile(p)", _viewer_file("notes.md"))
        pg.wait_for_selector("#vt-file .vt-md h1", timeout=15000)
        r = pg.evaluate(probe)
        assert r["body"] == r["bg0"] and r["body"] != "rgb(0, 0, 0)", f"마크다운 렌더 본문: {r}"
        _dfx_shot(pg, "dfx-md-390")
        for b in pg.query_selector_all("#vt-file button, #vt-file [role=tab]"):
            if (b.inner_text() or "").strip() == "원문":
                b.click()
                break
        pg.wait_for_selector("#vt-file .cm-editor", timeout=15000)
        pg.wait_for_timeout(400)
        r = pg.evaluate(probe)
        assert r["body"] == r["bg0"] and r["gut"] == r["bg0"], f"원문 본문·줄 번호 칸: {r}"
        _dfx_shot(pg, "dfx-raw-390")
    finally:
        ctx.close()


def test_접힌_세션_띠_칸에_올리면_상세_호버_카드가_뜬다(isolated_page):
    """접힌 48px 띠의 칸에 마우스를 올리면 공용 툴팁이 아니라 상세 카드(#vt-rail-card)가 뜬다 — 열고 닫기 규칙은
    jsdom 테스트(frontend/tests/rail-hover-card.test.js)가 보고, 여기서는 **실제 레이아웃**에서 칸 옆 뷰포트 안에
    그려지는 것·공용 툴팁이 같이 안 뜨는 것·Esc로 닫히는 것만 본다."""
    page = isolated_page
    page.evaluate("() => window.createSession && window.createSession()")
    page.wait_for_selector(".vt-pane .vt-pane-body", timeout=15000)
    sid = ""
    try:
        sid = page.evaluate("() => Object.keys(window.allSessions())[0]")
        page.evaluate("() => window.vtSettingsSet('ui.side.activity', 'sessions')")
        page.wait_for_selector("#vt-wgrail .vt-wgrail-collapse", timeout=15000)
        page.locator("#vt-wgrail .vt-wgrail-collapse").click()   # 레일 머리의 접기 버튼 — 48px 띠로
        page.wait_for_selector("#vt-wgrail.collapsed .vt-wgrail-row[data-card-key]", timeout=15000)
        cell = page.locator("#vt-wgrail.collapsed .vt-wgrail-row[data-card-key]").first
        assert cell.get_attribute("data-tip") is None, "접힌 칸에는 공용 data-tip이 없다(이중 툴팁 방지)"
        cell.hover()
        page.wait_for_selector("#vt-rail-card.open", timeout=3000)
        r = page.evaluate(
            """() => {
              const c = document.getElementById('vt-rail-card').getBoundingClientRect();
              const s = document.getElementById('vt-wgrail').getBoundingClientRect();
              return { x: c.left, y: c.top, w: c.width, h: c.height, strip: s.right, vw: innerWidth, vh: innerHeight,
                       tip: !!document.querySelector('#vt-tip.open'), name: document.querySelector('#vt-rail-card .vt-hc-name')?.textContent || '' };
            }"""
        )
        assert r["name"], f"카드 머리에 세션 이름이 있어야 한다: {r}"
        assert r["x"] >= r["strip"], f"카드는 띠 오른쪽에 뜬다: {r}"
        assert r["w"] == 300, f"카드 폭은 고정 300: {r}"
        assert 0 <= r["y"] and r["y"] + r["h"] <= r["vh"], f"카드는 뷰포트 안: {r}"
        assert not r["tip"], "공용 툴팁이 같이 뜨면 안 된다"
        assert cell.get_attribute("aria-describedby") == "vt-rail-card"
        page.keyboard.press("Escape")
        page.wait_for_selector("#vt-rail-card:not(.open)", timeout=2000)
    finally:
        if sid:
            page.evaluate("(id) => window.removeSession && window.removeSession(id)", sid)


def test_일반_터미널의_OSC52는_기본_차단되고_설정을_켜면_클립보드를_바꾼다(isolated_page):
    """term/osc52.js — tmux 없는 일반 세션이 출력으로 보낸 OSC 52(클립보드 쓰기)는 기본으로
    막고(경고 토스트 1회), 설정 `terminal.osc52Untrusted`를 켜면 복사한다. 실제 셸이 printf로
    시퀀스를 내보내는 경로 전체(PTY → WS → xterm 파서 → 핸들러)를 본다."""
    import base64

    page = isolated_page
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.evaluate("() => window.createSession && window.createSession()")
    page.wait_for_selector(".vt-pane .vt-pane-body .xterm", timeout=15000)
    sid = page.evaluate("() => Object.keys(window.allSessions())[0]")
    # 셸이 입력을 받을 준비가 됐는지 — 고정 대기 대신 표식을 echo해 출력에 나타날 때까지 기다린다.
    # 입력 줄에는 `$((1+1))`가 글자 그대로 에코되고, 셸이 계산한 `FSHREADY2`는 출력에만 나온다.
    read_buf = """(id) => {
      const s = window.getSession(id);
      const b = s && s.term && s.term.buffer && s.term.buffer.active;
      if (!b) return '';
      let out = '';
      for (let i = 0; i < b.length; i++) {
        const line = b.getLine(i);
        if (line) out += (line.isWrapped ? '' : '\\n') + line.translateToString(true);
      }
      return out;
    }"""
    deadline = time.time() + 20
    while True:
        page.evaluate("([id, cmd]) => window.getSession(id).term.input(cmd + '\\r', true)", [sid, "echo FSHREADY$((1+1))"])
        try:
            page.wait_for_function("([f, id]) => (0, eval)('(' + f + ')')(id).includes('FSHREADY2')", arg=[read_buf, sid], timeout=2000)
            break
        except Exception:
            assert time.time() < deadline, "셸이 20초 안에 준비되지 않았다"

    def emit(text: str) -> None:
        b64 = base64.b64encode(text.encode()).decode()
        # 셸 입력 줄에는 `\033`이 글자 그대로 에코될 뿐 — 실제 ESC는 printf가 만든다.
        page.evaluate(
            "([id, cmd]) => window.getSession(id).term.input(cmd + '\\r', true)",
            [sid, f"printf '\\033]52;c;{b64}\\a'"],
        )

    def clip() -> str:
        return page.evaluate("() => navigator.clipboard.readText()")

    try:
        assert page.evaluate("(id) => !window.getSession(id).tmuxName", sid), "일반(tmux 아님) 세션이어야 한다"
        assert page.evaluate("() => window.vtSettingsGet('terminal.osc52Untrusted')") is False
        page.evaluate("() => navigator.clipboard.writeText('SENTINEL')")

        emit("pwned-1")
        warn = page.get_by_text(re.compile("막았습니다|was blocked"))
        warn.first.wait_for(timeout=8000)
        page.wait_for_timeout(500)
        assert clip() == "SENTINEL", "기본 설정에서 일반 터미널의 OSC52가 클립보드를 바꿨다"
        emit("pwned-2")
        page.wait_for_timeout(1000)
        assert clip() == "SENTINEL"
        assert warn.count() == 1, "경고는 세션마다 한 번만 떠야 한다"

        page.evaluate("() => window.vtSettingsSet('terminal.osc52Untrusted', true)")
        emit("allowed-text")
        page.wait_for_function("() => navigator.clipboard.readText().then((t) => t === 'allowed-text')", timeout=8000)
        page.get_by_text(re.compile(r'allowed-text.*· 12')).first.wait_for(state='attached', timeout=5000)  # 미리보기 + 글자 수 토스트
    finally:
        page.evaluate("() => window.vtSettingsSet('terminal.osc52Untrusted', false)")
        page.evaluate("(id) => window.removeSession && window.removeSession(id)", sid)


def test_재접속_재생은_옛_터미널_질의에_다시_답하지_않는다(isolated_page, tmp_path):
    """server/replay_filter.py — 재접속하면 서버가 저장해 둔 출력을 xterm.js에 다시 실행시킨다.
    저장본에 질의(DECRQM `CSI ? 2026 $ p`)가 남아 있으면 xterm.js가 재접속마다 다시 답하고, 그 답이
    PTY 입력으로 들어가 프롬프트에 `2026;0$y`가 쌓였다(방치한 세션에서 실제로 난 증상). 실시간 질의에는
    한 번 답해야 하고, 재접속 뒤에는 더 답하면 안 된다. 답은 칸 안의 작은 프로그램이 원시 모드로 받아
    파일에 적는다(줄 단위 입력이면 개행 없는 답이 줄 버퍼에 머문다)."""
    page = isolated_page
    page.evaluate("() => window.createSession && window.createSession()")
    page.wait_for_selector(".vt-pane .vt-pane-body .xterm", timeout=15000)
    sid = page.evaluate("() => Object.keys(window.allSessions())[0]")
    read_buf = """(id) => {
      const s = window.getSession(id);
      const b = s && s.term && s.term.buffer && s.term.buffer.active;
      if (!b) return '';
      let out = '';
      for (let i = 0; i < b.length; i++) {
        const line = b.getLine(i);
        if (line) out += (line.isWrapped ? '' : '\\n') + line.translateToString(true);
      }
      return out;
    }"""
    deadline = time.time() + 20
    while True:
        page.evaluate("([id, cmd]) => window.getSession(id).term.input(cmd + '\\r', true)", [sid, "echo FSHREADY$((1+1))"])
        try:
            page.wait_for_function("([f, id]) => (0, eval)('(' + f + ')')(id).includes('FSHREADY2')", arg=[read_buf, sid], timeout=2000)
            break
        except Exception:
            assert time.time() < deadline, "셸이 20초 안에 준비되지 않았다"
    assert page.evaluate("(id) => !window.getSession(id).tmuxName", sid), "일반(tmux 아님) 세션이어야 한다"
    # 막 만든 PTY는 0.5초 동안 ESC로 시작하는 입력을 버리고(pty_manager PTY_BOOT_GRACE_SEC) 1.5초 동안 일부 질의에
    # 서버가 대신 답한다(PTY_QUERY_INTERCEPT_SEC) — 둘 다 지난 뒤에 시작해야 실시간 응답이 그대로 들어간다.
    page.wait_for_timeout(2000)

    got = tmp_path / "replies.txt"
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import os, sys, time, tty\n"
        "tty.setraw(0)\n"
        "os.write(1, b'\\x1b[?2026$p')\n"
        "out = open(sys.argv[1], 'ab', buffering=0)\n"
        "end = time.time() + 120\n"
        "while time.time() < end:\n"
        "    out.write(os.read(0, 256))\n")

    def replies() -> int:
        return got.read_text(errors="replace").count("2026;") if got.exists() else 0

    try:
        page.evaluate("([id, cmd]) => window.getSession(id).term.input(cmd + '\\r', true)",
                      [sid, f"exec {sys.executable} -I {probe} {got}"])
        deadline = time.time() + 10
        while replies() < 1:
            assert time.time() < deadline, "실시간 질의에 xterm.js가 답하지 않았다(시험 전제가 깨짐)"
            time.sleep(0.2)
        assert replies() == 1

        # 같은 PTY로 다시 붙는다(서버 유예 5초 안) — 서버가 저장본을 재생한다.
        for _ in range(2):
            page.evaluate("(id) => { window.__oldWs = window.getSession(id).ws; window.__oldWs.close(); }", sid)
            page.wait_for_function(
                "(id) => { const s = window.getSession(id); return s.ws && s.ws !== window.__oldWs && s.ws.readyState === 1; }",
                arg=sid, timeout=15000)
            page.wait_for_timeout(1500)
        assert replies() == 1, f"재접속 재생 때 옛 질의에 다시 답했다: {got.read_bytes()!r}"
    finally:
        page.evaluate("(id) => window.removeSession && window.removeSession(id)", sid)


# --- 계정 핫스왑 H1: 새 세션에 계정 주입 --------------------------------------------------
# 격리 서버의 레지스트리(VT_STATE_DIR)에 가짜 프로필(가짜 토큰 문자열)만 만든다. 실제 claude/codex는 실행하지 않고,
# 실제 계정·키체인은 읽지 않는다(토큰 프로필은 키체인을 보지 않는다).

_FAKE_PROFILE_TOKEN = "sk-ant-oat01-" + "E2e0" * 14


def _seed_profiles(tmp_state: Path) -> dict:
    """프로필 셋: alice·work(가짜 장기 토큰), gone(폴더가 사라진 프로필). {이름: id}."""
    code = (
        "import json, shutil, sys\n"
        "import agent_profiles as p, agent_profile_token as t\n"
        "ids = {}\n"
        "for name in ('alice', 'work', 'gone'):\n"
        "    ids[name] = p.create(name, 'claude')['id']\n"
        "for name in ('alice', 'work'):\n"
        f"    t.set_token(ids[name], {_FAKE_PROFILE_TOKEN!r})\n"
        "shutil.rmtree(p.root(ids['gone']))\n"
        "print(json.dumps(ids))\n"
    )
    home = tmp_state.parent / "seed-home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env.update(HOME=str(home), VT_STATE_DIR=str(tmp_state), VT_CONFIG=str(home / "none.env"), PYTHONPATH=str(ROOT / "server"))
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-600:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def _tmux_for(base: str, *args) -> str:
    port = int(base.rsplit(":", 1)[1])
    return subprocess.run(["tmux", "-u", "-L", _tmux_socket(port), *args], capture_output=True, text=True, timeout=10).stdout


def _tmux_env(base: str, name: str) -> dict:
    out = {}
    for line in _tmux_for(base, "show-environment", "-t", f"={name}").splitlines():
        key, sep, value = line.partition("=")
        out[key] = value if sep else None
    return out


def _tmux_name_of(page, sid: str) -> str:
    return page.evaluate("(id) => { const s = window.getSession(id); return s.tmuxName || s.tmux_name; }", sid)


def _new_session_menu(page) -> None:
    # 세션 로직 점검 단계 6 — 「새 세션」 메뉴(shell/NewSessionMenu.tsx)는 계정이 있으면 맨 아래에 「이번만 다른 계정으로」 줄을 둔다.
    page.locator(".vt-wgrail-new").click()
    page.locator("#add-menu .vt-menu-item", has_text="이번만 다른 계정으로").wait_for(timeout=10000)


def _menu_account_name(page, session_id: str) -> str:
    """그 세션 행 ⋯ 메뉴 상단 정보의 「생성 시 계정」 줄(사람 아이콘 + 계정 이름). 행에는 배지를 붙이지 않는다(2026-11) — 없으면 빈 글."""
    page.evaluate("() => window.vtSettingsSet('ui.side.activity', 'sessions')")
    node = page.locator(f'#vt-wgrail .vt-rg-node[data-session-id="{session_id}"]').first
    node.hover()
    node.locator(".vt-rg-more").click()
    summary = page.locator(".vt-menu-summary").first
    summary.wait_for(timeout=5000)
    row = summary.locator('.vt-hc-val[title^="생성 시 계정"]')
    text = row.first.text_content().strip() if row.count() else ""
    page.keyboard.press("Escape")
    return text


def _pick_account_row(page, label: str) -> None:
    page.wait_for_selector("#account-menu", timeout=10000)
    page.locator("#account-menu .vt-menu-item.two", has=page.locator(".vt-menu-item-label", has_text=re.compile(f"^{label}$"))).click()


def test_계정을_고르면_그_세션_환경에만_고른_폴더가_들어가고_실행_중_세션은_안_바뀐다(isolated_page, server):
    if _LOCAL_STATE_DIR is None:
        pytest.skip("외부 서버(VT_E2E_URL)에는 가짜 프로필을 만들 수 없다")
    base, _ = server
    page = isolated_page
    ids = _seed_profiles(_LOCAL_STATE_DIR)
    root = lambda name: str(_LOCAL_STATE_DIR / "agent-profiles" / ids[name] / "claude")  # noqa: E731
    # tmux 전역 환경에 덮어쓰기 변수를 둔다 — 새 세션에서 **지워져야** 한다.
    _tmux_for(base, "start-server", ";", "set-environment", "-g", "ANTHROPIC_API_KEY", "e2e-ambient-key")
    before = set(page.evaluate("() => Object.keys(window.allSessions())"))
    try:
        page.reload()
        _boot(page, f"{base}/")
        # 1) 기본 계정 지정 — 상태 막대의 계정 칩(기본이 없으면 「계정 지정 안 함」) → 선택기 → alice.
        #    「+ 새 세션」 메뉴에는 「기본 계정 바꾸기」가 없다(그건 설정이다).
        chip = page.locator('#vt-hud .vt-hud-chip[data-chip="account"]')
        chip.wait_for(timeout=15000)
        assert "계정 지정 안 함" in chip.inner_text()
        _new_session_menu(page)
        assert page.locator("#add-menu .vt-menu-item", has_text="기본 계정 바꾸기").count() == 0
        page.locator("#add-menu .vt-menu-item", has_text="이번만 다른 계정으로").wait_for()
        page.keyboard.press("Escape")
        page.evaluate("() => document.getElementById('add-menu')?.remove()")
        chip.click()
        _pick_account_row(page, "alice")
        page.get_by_text(re.compile("Claude 기본 계정: alice")).first.wait_for(timeout=8000)
        page.wait_for_function("() => document.querySelector('#vt-hud .vt-hud-chip[data-chip^=\"account\"]')?.textContent.includes('alice')", timeout=8000)
        picker = page.evaluate("""async () => (await (await fetch('/api/agent-profiles/read/picker', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'})).json())""")
        assert picker["defaults"]["claude"]["id"] == ids["alice"]
        assert {p["name"]: p["selectable"] for p in picker["profiles"]} == {"alice": True, "work": True, "gone": False}
        assert _FAKE_PROFILE_TOKEN not in json.dumps(picker) and str(_LOCAL_STATE_DIR) not in json.dumps(picker)

        # 2) 기본 계정이 있으니 평범한 「새 세션」이 alice로 만들어진다
        page.evaluate("() => window.createTmuxSession()")
        page.wait_for_function("(n) => Object.keys(window.allSessions()).length > n", arg=len(before), timeout=15000)
        first = next(iter(set(page.evaluate("() => Object.keys(window.allSessions())")) - before))
        first_name = _tmux_name_of(page, first)
        env1 = _tmux_env(base, first_name)
        assert env1["CLAUDE_CONFIG_DIR"] == root("alice")
        assert env1["FSH_PROFILE_ID"] == ids["alice"]
        assert env1["CLAUDE_CODE_OAUTH_TOKEN"] == _FAKE_PROFILE_TOKEN          # 이 세션에만(출력하지 않고 비교만)
        assert env1.get("ANTHROPIC_API_KEY") is None, "전역 환경의 덮어쓰기 변수가 남았다"

        # 3) 이번만 다른 계정 — work로 만들되 기본(alice)과 실행 중 세션은 그대로
        _new_session_menu(page)
        page.locator("#add-menu .vt-menu-item", has_text="이번만 다른 계정").click()
        page.wait_for_selector("#account-menu", timeout=10000)
        assert page.locator("#account-menu [aria-disabled='true']").count() == 1, "폴더가 사라진 프로필은 사유와 함께 비활성으로 남는다"
        _pick_account_row(page, "work")
        page.wait_for_function("(n) => Object.keys(window.allSessions()).length > n", arg=len(before) + 1, timeout=15000)
        second = next(iter(set(page.evaluate("() => Object.keys(window.allSessions())")) - before - {first}))
        env2 = _tmux_env(base, _tmux_name_of(page, second))
        assert env2["CLAUDE_CONFIG_DIR"] == root("work") and env2["FSH_PROFILE_ID"] == ids["work"]
        assert _tmux_env(base, first_name) == env1, "실행 중이던 세션의 환경이 바뀌었다"
        picker = page.evaluate("""async () => (await (await fetch('/api/agent-profiles/read/picker', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'})).json())""")
        assert picker["defaults"]["claude"]["id"] == ids["alice"], "「이번만」이 기본 계정을 바꿨다"

        # 4) 계정 표시 — 서버가 기록한 이름만. 행에는 배지가 없고 행 ⋯ 메뉴 상단 정보에 있다.
        assert page.locator("#vt-wgrail .vt-srow-profile").count() == 0, "레일 행에는 계정 배지를 붙이지 않는다"
        assert _menu_account_name(page, first) == "alice"
        assert _menu_account_name(page, second) == "work"

        # 5) 폴더 없는 프로필은 거부 — 세션이 늘지 않고 사유 토스트가 뜬다(기본 환경으로 대체하지 않는다)
        count = page.evaluate("() => Object.keys(window.allSessions()).length")
        page.evaluate("(id) => window.createTmuxSession({ profile: id })", ids["gone"])
        page.get_by_text(re.compile("계정 문제로 세션을 만들지 않았습니다")).first.wait_for(timeout=8000)
        assert page.evaluate("() => Object.keys(window.allSessions()).length") == count
        assert ids["gone"] not in _tmux_for(base, "list-sessions", "-F", "#{@fsh_profile}")
    finally:
        for sid in set(page.evaluate("() => Object.keys(window.allSessions())")) - before:
            name = _tmux_name_of(page, sid)
            page.evaluate("(id) => window.removeSession(id)", sid)
            if name:
                _tmux_for(base, "kill-session", "-t", f"={name}")
        _tmux_for(base, "set-environment", "-g", "-u", "ANTHROPIC_API_KEY")
        import shutil
        shutil.rmtree(_LOCAL_STATE_DIR / "agent-profiles", ignore_errors=True)   # 뒤 시험이 빈 레지스트리에서 시작하게


_FAKE_GATEWAY_URL = "https://gateway.example.invalid"
_FAKE_GATEWAY_AUTH = "fake-e2e-gateway-" + "Zk3q" * 8


def _seed_api_profile(tmp_state: Path) -> str:
    """API 엔드포인트 프로필 하나(가짜 주소·가짜 인증값·여러 줄 헤더). id를 돌려준다."""
    code = (
        "import json\n"
        "import agent_profiles as p\n"
        "pid = p.create('gateway', 'claude')['id']\n"
        "path = p.root(pid) / '.farshell-provider.json'\n"
        f"path.write_text(json.dumps({{'version': 1, 'api_key': None, 'env': {{'ANTHROPIC_BASE_URL': {_FAKE_GATEWAY_URL!r}, 'ANTHROPIC_AUTH_TOKEN': {_FAKE_GATEWAY_AUTH!r}, 'ANTHROPIC_CUSTOM_HEADERS': 'X-One: a b\\nX-Two: $(echo no)'}}}}))\n"
        "path.chmod(0o600)\n"
        "print(pid)\n"
    )
    home = tmp_state.parent / "seed-home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env.update(HOME=str(home), VT_STATE_DIR=str(tmp_state), VT_CONFIG=str(home / "none.env"), PYTHONPATH=str(ROOT / "server"))
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-600:]
    return out.stdout.strip().splitlines()[-1]


def test_API_엔드포인트_프로필을_선택기에서_고르면_그_세션_환경에_엔드포인트가_들어간다(isolated_page, server):
    if _LOCAL_STATE_DIR is None:
        pytest.skip("외부 서버(VT_E2E_URL)에는 가짜 프로필을 만들 수 없다")
    base, _ = server
    page = isolated_page
    pid = _seed_api_profile(_LOCAL_STATE_DIR)
    _tmux_for(base, "start-server", ";", "set-environment", "-g", "ANTHROPIC_API_KEY", "e2e-ambient-key")
    before = set(page.evaluate("() => Object.keys(window.allSessions())"))
    try:
        page.reload()
        _boot(page, f"{base}/")
        _new_session_menu(page)
        page.locator("#add-menu .vt-menu-item", has_text="이번만 다른 계정").click()
        page.wait_for_selector("#account-menu", timeout=10000)
        assert page.locator("#account-menu [aria-disabled='true']").count() == 0, "API 프로필이 비활성이다"
        picker = page.evaluate("""async () => (await (await fetch('/api/agent-profiles/read/picker', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'})).json())""")
        row = next(p for p in picker["profiles"] if p["name"] == "gateway")
        assert (row["auth_kind"], row["selectable"]) == ("api", True)
        assert _FAKE_GATEWAY_AUTH not in json.dumps(picker) and _FAKE_GATEWAY_URL not in json.dumps(picker)
        _pick_account_row(page, "gateway")
        page.wait_for_function("(n) => Object.keys(window.allSessions()).length > n", arg=len(before), timeout=15000)
        sid = next(iter(set(page.evaluate("() => Object.keys(window.allSessions())")) - before))
        env = _tmux_env(base, _tmux_name_of(page, sid))
        assert env["ANTHROPIC_BASE_URL"] == _FAKE_GATEWAY_URL
        assert env["ANTHROPIC_AUTH_TOKEN"] == _FAKE_GATEWAY_AUTH             # 출력하지 않고 비교만
        assert env["CLAUDE_CONFIG_DIR"] == str(_LOCAL_STATE_DIR / "agent-profiles" / pid / "claude")
        assert env.get("ANTHROPIC_API_KEY") is None, "전역 환경의 다른 계정 키가 남았다"
        assert _menu_account_name(page, sid) == "gateway"
        ps = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True).stdout
        assert _FAKE_GATEWAY_AUTH not in ps
    finally:
        for sid in set(page.evaluate("() => Object.keys(window.allSessions())")) - before:
            name = _tmux_name_of(page, sid)
            page.evaluate("(id) => window.removeSession(id)", sid)
            if name:
                _tmux_for(base, "kill-session", "-t", f"={name}")
        _tmux_for(base, "set-environment", "-g", "-u", "ANTHROPIC_API_KEY")
        import shutil
        shutil.rmtree(_LOCAL_STATE_DIR / "agent-profiles", ignore_errors=True)


def test_계정이_없으면_새_세션_메뉴는_예전_그대로다(isolated_page, server):
    page = isolated_page
    page.locator(".vt-wgrail-new").click()
    page.wait_for_selector("#add-menu", timeout=10000)
    page.wait_for_timeout(600)   # 목록 요청이 끝날 시간
    assert page.locator("#add-menu .vt-menu-item", has_text="다른 계정").count() == 0
    # 계정 줄만 빠지고 나머지(홈 폴더·일반 터미널)는 그대로다.
    assert page.locator("#add-menu .vt-menu-item", has_text="홈 폴더").count() == 1
    assert page.locator("#add-menu .vt-menu-item", has_text="일반 터미널").count() == 1


# --- 계정 핫스왑 H2: 공식 출처(statusline) 사용률이 선택기에 보인다 -----------------------------
# 가짜 statusline 파일(래퍼가 남기는 것과 같은 모양)만 둔다. 실제 claude/codex는 실행하지 않고, 토큰 프로필은 네트워크를 쓰지 않는다.
# FSH_SHOTS_DIR을 주면 같은 화면을 데스크톱·폰 크기로 그 폴더에 저장한다(사람이 눈으로 보는 용도).


def test_선택기_줄에_statusline_사용률과_출처와_갱신_시각이_보인다(isolated_page, server):
    if _LOCAL_STATE_DIR is None:
        pytest.skip("외부 서버(VT_E2E_URL)에는 가짜 프로필을 만들 수 없다")
    base, _ = server
    page = isolated_page
    ids = _seed_profiles(_LOCAL_STATE_DIR)
    now = time.time()
    folder = _LOCAL_STATE_DIR / "usage" / "statusline"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.chmod(0o700)
    file = folder / f"{ids['alice']}.json"
    file.write_text(json.dumps({"cwd": "/never-shown", "transcript_path": "/never-shown.jsonl", "rate_limits": {
        "five_hour": {"used_percentage": 62, "resets_at": int(now) + 2 * 3600},
        "seven_day": {"used_percentage": 18, "resets_at": int(now) + 3 * 86400}}}))
    file.chmod(0o600)
    os.utime(file, (now - 300, now - 300))
    shots = os.environ.get("FSH_SHOTS_DIR")
    try:
        page.reload()
        _boot(page, f"{base}/")
        _new_session_menu(page)
        page.locator("#add-menu .vt-menu-item", has_text="이번만 다른 계정").click()
        page.wait_for_selector("#account-menu", timeout=10000)
        alice = page.locator("#account-menu .vt-menu-item.two", has=page.locator(".vt-menu-item-label", has_text=re.compile("^alice$")))
        sub = alice.inner_text()
        assert "5시간 62%" in sub and "주간 18%" in sub and "출처 statusline" in sub and "분 전 갱신" in sub, sub
        assert "알 수 없음" in page.locator("#account-menu .vt-menu-item.two", has=page.locator(".vt-menu-item-label", has_text=re.compile("^work$"))).inner_text()
        assert "never-shown" not in page.content()
        card = page.evaluate("""async () => (await (await fetch('/api/usage')).json())""")
        row = next(p for p in card["profiles"] if p.get("profile_id") == ids["alice"])
        assert row["source"] == "statusline" and abs(row["checked_at"] - (now - 300)) < 5 and row["windows"][0]["pct"] == 62
        if shots:
            out = Path(shots)
            out.mkdir(parents=True, exist_ok=True)
            for label, size in (("desktop", {"width": 1440, "height": 900}), ("phone", {"width": 390, "height": 844})):
                page.set_viewport_size(size)
                page.wait_for_timeout(600)
                phone = label == "phone"
                page.keyboard.press("Escape")
                page.wait_for_timeout(200)
                # 폰에는 레일 대신 플릿 화면이 있고 새 세션 단추의 자리가 다르다.
                page.locator('.vt-fleet-tool[aria-label="새 세션"]' if phone else ".vt-wgrail-new").first.click()
                page.locator("#add-menu .vt-menu-item", has_text="이번만 다른 계정").wait_for(timeout=10000)
                page.locator("#add-menu .vt-menu-item", has_text="이번만 다른 계정").click()
                page.wait_for_selector("#account-menu", timeout=10000)
                page.wait_for_timeout(300)
                page.screenshot(path=str(out / f"picker-{label}.png"))
                page.keyboard.press("Escape")
                page.wait_for_timeout(300)
                page.screenshot(path=str(out / f"hud-{label}.png"))   # 폰에는 HUD 칩이 없다(상태 막대는 넓은 화면 전용)
                if phone:
                    page.locator('.vt-icon-btn[aria-label="빠른 열기"]').first.click()
                    page.keyboard.type("사용량")
                    page.wait_for_timeout(500)
                    page.get_by_text("사용량", exact=True).first.click()
                else:
                    page.locator('.vt-act[aria-label="사용량"]').first.click()
                page.wait_for_timeout(1500)
                page.screenshot(path=str(out / f"usage-panel-{label}.png"))
    finally:
        file.unlink(missing_ok=True)
        import shutil
        shutil.rmtree(_LOCAL_STATE_DIR / "agent-profiles", ignore_errors=True)


# ── 폰 실기기 지적(2026-11-10) — 시트와 하단 탭 겹침 · 머리 거터 · 훅 표 폭 · 선택 ───────────────────────────────
_HIT_ALL = """(root) => {
  const bad = [];
  for (const e of document.querySelector(root).querySelectorAll('button, input, a[href]')) {
    const r = e.getBoundingClientRect(); if (!r.width || !r.height) continue;
    const hit = document.elementFromPoint(r.x + r.width / 2, Math.min(r.y + r.height / 2, innerHeight - 1));
    if (!hit || !(hit === e || e.contains(hit))) bad.push([(e.textContent || '').trim().slice(0, 12), Math.round(r.top), Math.round(r.bottom)]);
  }
  return bad;
}"""


def test_폰_꾹_눌러_메뉴_시트는_하단_탭을_덮어_취소와_모든_항목이_터치된다(phone_page):
    """실기기: 시트 「취소」(y 716~760)가 하단 탭(725~)에 가려 터치가 탭으로 갔다. 시트는 body 로 Portal 되고 막이 탭 위(z 655)에
    놓여야 한다. elementFromPoint 로 취소·모든 항목이 시트 자신이고, 시트가 하단 탭을 덮으며, 제목에 선택이 남지 않는다."""
    pg = phone_page
    _phone_terminal(pg)
    pg.locator('#vt-mnav-bottom [data-mnav="fleet"]').click()
    pg.wait_for_selector("#vt-fleet .vt-tile", timeout=15000)
    pg.wait_for_timeout(400)
    pg.evaluate("""() => { const e = document.querySelector('#vt-fleet .vt-tile'); const r = e.getBoundingClientRect();
      e.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerType: 'touch', clientX: r.x + 40, clientY: r.y + 20, isPrimary: true })); }""")
    pg.wait_for_selector(".vt-fleet-menu-sheet", timeout=5000)
    pg.wait_for_timeout(400)
    nav, sheet, cancel = _rect(pg, "#vt-mnav-bottom"), _rect(pg, ".vt-fleet-menu-sheet"), _rect(pg, ".vt-session-footer-item")
    # 시트는 Portal 로 body 안(#vt-fleet-slot 쌓임 맥락 밖)에 있다.
    assert pg.evaluate("() => !document.querySelector('.vt-fleet-menu-backdrop').closest('#vt-fleet-slot') && document.body.contains(document.querySelector('.vt-fleet-menu-backdrop'))")
    assert round(sheet["b"]) == PHONE["height"] and sheet["b"] >= nav["b"] - 1, (sheet, nav)   # 시트가 탭 바 자리까지 내려와 덮는다
    assert cancel["h"] >= 44 and cancel["b"] <= PHONE["height"], cancel
    assert pg.evaluate(_HIT_ALL, ".vt-fleet-menu-sheet") == [], "시트의 모든 버튼은 elementFromPoint 가 자기 자신이어야 한다"
    # 하단 탭 영역을 눌러도 탭 바가 아니라 시트·막이 받는다 — 탭 전환이 일어나지 않는다.
    top = pg.evaluate("(y) => { const h = document.elementFromPoint(195, y); return !!h && !h.closest('#vt-mnav-bottom'); }", nav["y"] + 20)
    assert top, "시트가 떠 있는 동안 하단 탭이 터치를 가져가면 안 된다"
    got = pg.evaluate("""() => ({ sel: String(getSelection()), us: getComputedStyle(document.querySelector('.vt-fleet-menu-sheet .vt-session-head h2')).userSelect,
      row: getComputedStyle(document.querySelector('#vt-fleet .vt-tile')).userSelect })""")
    assert got == {"sel": "", "us": "none", "row": "none"}, got
    # 롱프레스 단어 선택은 hit-test 대상(백드롭)이 글이 아니면 문서에서 가장 가까운 선택 가능한 글(하단 탭 라벨)을 고른다(실기기 2/2).
    # 에뮬레이션은 OS 선택을 못 만드니 계산값으로 본다 — 백드롭만 none 이고 body·터미널 컨테이너는 막지 않는다
    # (xterm 본문의 선택은 xterm 자체 모델이라 .xterm 의 CSS 와 무관하다).
    us = pg.evaluate("""() => ({ back: getComputedStyle(document.querySelector('.vt-fleet-menu-backdrop')).userSelect,
      body: getComputedStyle(document.body).userSelect, term: getComputedStyle(document.querySelector('#terminal-container')).userSelect })""")
    assert us["back"] == "none" and us["body"] != "none" and us["term"] != "none", us
    pg.locator(".vt-session-footer-item").tap()
    pg.wait_for_selector(".vt-fleet-menu-sheet", state="detached", timeout=3000)


def test_폰_하단_탭_화면_머리는_오른쪽_거터가_16이고_훅_표_배경이_거터를_넘지_않는다(phone_page):
    """실기기: 변경·파일·첨부 머리의 오른쪽 컨트롤이 화면 오른쪽에서 4px, 정보 및 진단 훅 표 배경이 좌우 6px 거터 밖으로 번졌다."""
    pg = phone_page
    for tab in ("changes", "files"):
        pg.locator(f'#vt-mnav-bottom [data-mnav="{tab}"]').click()
        pg.wait_for_selector(".vt-viewer-backdrop.vt-tab-panel .vt-viewer-head", timeout=8000)
        pg.wait_for_timeout(500)
        gap = pg.evaluate("""() => { const h = [...document.querySelectorAll('.vt-viewer-backdrop.vt-tab-panel .vt-viewer-head')].find(e => e.getClientRects().length);
          const hs = getComputedStyle(h); const last = [...h.children].filter(c => c.getClientRects().length).pop().getBoundingClientRect();
          return { pr: hs.paddingRight, pl: hs.paddingLeft, gap: Math.round(innerWidth - last.right) }; }""")
        assert gap == {"pr": "16px", "pl": "16px", "gap": 16}, (tab, gap)
    pg.locator('#vt-mnav-bottom [data-mnav="more"]').click()
    pg.wait_for_selector(".vt-set-mobile-link", timeout=8000)
    pg.locator(".vt-set-mobile-link", has_text="정보 및 진단").first.click()
    pg.wait_for_selector(".vt-set-hookrow", state="attached", timeout=10000)
    pg.wait_for_timeout(500)
    head = pg.evaluate("() => { const h = document.querySelector('.vt-settings .vt-viewer-head > .vt-set-save').getBoundingClientRect(); return Math.round(innerWidth - h.right); }")
    assert head == 16, head
    rows = pg.evaluate("""() => [...document.querySelectorAll('.vt-set-hookrow')].filter(r => r.getClientRects().length).map(r => {
        const b = r.getBoundingClientRect(); return [Math.round(b.left), Math.round(innerWidth - b.right)]; })""")
    assert rows, "보이는 훅 행이 있어야 한다(격리 HOME 에는 훅이 없어 전부 미등록 행)"
    assert all(left >= 16 and right >= 16 for left, right in rows), rows[:3]
    assert pg.evaluate("() => document.documentElement.scrollWidth <= innerWidth")


# ── 에이전트 체크포인트 절(dock 소스컨트롤) ──────────────────────────────────────

def test_dock_소스컨트롤_체크포인트_절은_꺼진_상태로_뜨고_켜기가_실동작한다(page, server):
    """저장소별 켜기(기본 꺼짐) → 「이 저장소에서 켜기」를 누르면 PUT 한 번 뒤 기록 없음 안내와 끄기 버튼이 나온다.
    켜기 상태는 격리 서버의 상태 폴더에만 쓴다. 끝에서 다시 꺼 둔다."""
    base, token = server
    _open_dock(page, "변경")
    page.wait_for_selector("#vt-dock-scm .vt-ckpt", timeout=15000)
    sec = page.locator("#vt-dock-scm .vt-ckpt")
    try:
        assert "에이전트 체크포인트" in sec.inner_text()
        assert sec.locator(".vt-ckpt-row").count() == 0
        sec.get_by_role("button", name="이 저장소에서 켜기").click()
        page.wait_for_selector("#vt-dock-scm .vt-ckpt .vt-ckpt-off", timeout=10000)
        assert "아직 기록이 없습니다" in sec.inner_text() or "fsh hooks install" in sec.inner_text()
        assert page.evaluate("() => window.__csp || []") == []
    finally:
        loc = page.locator("#vt-dock-scm .vt-ckpt .vt-ckpt-off")
        if loc.count():
            loc.click()
            page.wait_for_selector("#vt-dock-scm .vt-ckpt >> text=이 저장소에서 켜기", timeout=10000)
    csp = [e for e in page.console_errors if "Content Security Policy" in e or "Refused to" in e]
    assert csp == [], csp


def test_dock_소스컨트롤_체크포인트_턴_목록과_하위_화면이_그려진다(page):
    """서버 응답만 가짜로 채워(레이아웃·CSP·클릭 흐름은 실제 브라우저) 턴 행·태그·하위 화면·diff를 본다."""
    import json as _json
    now = int(time.time())
    cid = "v1/aaaaaaaaaaaa/bbbbbbbbbbbbbbbb/000003"
    listing = {"repo": True, "enabled": True, "lastJob": None, "limits": {"fileMB": 2, "keepTurns": 30, "keepDays": 14},
               "sessions": [{"id": "bbbbbbbbbbbbbbbb", "agent": "claude", "tmux": "dev", "last": now, "checkpoints": [
                   {"id": cid, "kind": "turn-end", "turn": 7, "seq": 3, "created": now - 180, "skipped": 2, "trusted": True,
                    "preTrusted": False, "summary": {"files": 2, "added": 20, "deleted": 3, "headMoved": True, "from": None}}]}]}
    files = {"from": None, "to": cid, "head_moved": True,
             "files": [{"path": "src/app.py", "added": 18, "deleted": 3, "binary": False}, {"path": "logo.png", "added": 0, "deleted": 0, "binary": True}]}
    one = {"diff": "diff --git a/src/app.py b/src/app.py\n--- a/src/app.py\n+++ b/src/app.py\n@@ -1,2 +1,2 @@\n x = 1\n-y = 2\n+y = 3\n", "truncated": False}

    # 서비스 워커가 API 요청을 가로채면 playwright route가 안 닿는다(page·context 모두 실측으로 흔들렸다). 앱이 부르는
    # window.fetch를 이 페이지 안에서 바꿔 서버 응답만 대신한다 — 렌더링·CSP·클릭 흐름은 그대로 실제 브라우저다.
    page.evaluate(
        """([listing, files, one]) => {
             const real = window.fetch.bind(window);
             window.fetch = (url, opts) => {
               const u = String(url);
               if (u.includes('/api/checkpoints') && !u.includes('/settings')) {
                 const body = u.includes('file=') ? one : u.includes('/api/checkpoints/diff') ? files : listing;
                 return Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }));
               }
               return real(url, opts);
             };
           }""",
        [listing, files, one],
    )
    _open_dock(page, "변경")
    # 앞 테스트가 소스컨트롤 활동을 열어 둔 채로 시작하면 패널이 route 설치 전에 실제 응답으로 이미 그려졌다 — 새로고침으로 다시 읽는다.
    page.wait_for_selector("#vt-dock-scm .vt-ckpt", timeout=15000)
    page.locator("#vt-scm-refresh").click()
    page.wait_for_selector("#vt-dock-scm .vt-ckpt-row", timeout=15000)
    row = page.locator("#vt-dock-scm .vt-ckpt-row").first
    row.wait_for(state="visible")
    text = row.inner_text()
    assert "턴 7" in text and "파일 2개" in text and "+20" in text, text
    tags = [t.strip() for t in row.locator(".vt-ptag").all_inner_texts()]
    assert tags == ["HEAD 이동", "일부 제외", "턴 사이 변경 포함 가능"], tags
    # 소스컨트롤은 저장소 변경을 보면 조용히 다시 그린다 — 읽는 순간 행이 잠깐 없을 수 있어 기다리며 읽는다.
    geo = page.wait_for_function(
        """() => { const r = document.querySelector('#vt-dock-scm .vt-ckpt-row'); const d = document.querySelector('#vt-dock-scm');
                   return r && d ? { h: r.getBoundingClientRect().height, overflowX: d.scrollWidth > d.clientWidth + 1 } : null; }""",
        timeout=10000).json_value()
    assert geo["h"] >= 48 and not geo["overflowX"], geo
    row.click()
    page.wait_for_selector("#vt-scm-body .vt-psub", timeout=10000)
    page.wait_for_selector("#vt-scm-body .vt-prow", timeout=10000)        # 파일 목록이 도착할 때까지(불러오는 중… 이 지나야 한다)
    body = page.locator("#vt-scm-body").inner_text()
    assert "app.py" in body and "바이너리" in body and "믿을 수 없어" in body, body
    page.locator("#vt-scm-body .vt-prow", has_text="app.py").click()
    page.wait_for_selector("#vt-scm-body .vt-vw-dfile", timeout=10000)
    assert "y = 3" in page.locator("#vt-scm-body").inner_text()
    page.locator("#vt-scm-body .vt-vw-cback").click()          # 턴으로
    page.wait_for_selector("#vt-scm-body .vt-psub", timeout=10000)
    page.locator("#vt-scm-body .vt-vw-cback").click()          # 체크포인트로(목록으로 다시 그린다)
    page.wait_for_selector("#vt-dock-scm .vt-ckpt-row", timeout=15000)
    csp = [e for e in page.console_errors if "Content Security Policy" in e or "Refused to" in e]
    assert csp == [], csp


def test_질문이_온_세션은_저장소_묶음에_남고_개입_필요에도_한_번_더_보인다(page, server):
    """2.13.1까지는 질문이 온(waiting) 세션이 저장소 묶음에서 빠져 개입 필요 구역으로만 갔다 — 저장소의 마지막 세션이 질문을 받으면
    그 저장소가 「세션 없는 저장소」가 되어 순서가 바뀌거나 사라진 것처럼 보였다(답하면 돌아왔다).
    지금은 묶음에 그대로 남고, 위쪽 개입 필요 구역은 같은 세션을 추가로 보여 준다."""
    if _BROWSE_DIR is None:
        pytest.skip("외부 서버(VT_E2E_URL)에서는 시험 저장소를 만들 수 없다")
    base, token = server
    acme = _git_repo(_BROWSE_DIR / "attn-acme", "main")        # 이름순으로는 먼저, 세션은 없다
    farm = _git_repo(_BROWSE_DIR / "attn-farshell", "main")
    made, ids = [], []
    try:
        for alias, cwd in (("attn-a", acme), ("attn-f", farm)):
            r = _api(base, token, "POST", "/api/tmux/create", {"name": alias, "cwd": str(cwd)})
            made.append(r["id"])
            ids.append(r["tmux_session"])      # 이름은 별칭이고 tmux 이름은 서버가 정한 랜덤 ID다
        time.sleep(1)
        for i, (tmux_id, cwd) in enumerate(zip(ids, (acme, farm))):
            _cli_started(base, token, tmux_id, cwd, f"attn-{i}")     # 저장소는 CLI를 켠 곳에 생긴다
        # 5초 관측이 저장소를 등록할 때까지 — 고정 시간이 아니라 실제로 등록됐는지 본다(느린 러너에서는 7초로 모자랐다).
        deadline = time.time() + 40
        while time.time() < deadline:
            listed = page.evaluate("async () => (await (await fetch('/api/session-catalog/projects')).json())")   # 사람 로그인 세션만 받는다
            if any((p.get("name") or "") == "attn-acme" and p.get("registered") for p in (listed.get("projects") or [])):
                break
            time.sleep(1)
        else:
            raise AssertionError("acme 저장소가 목록에 등록되지 않았다")
        _tmux_for(base, "kill-session", "-t", f"={ids[0]}")          # acme에는 세션이 남지 않는다 — 저장소만 목록에 있다
        deadline = time.time() + 30
        while time.time() < deadline and ids[0] in _tmux_for(base, "list-sessions", "-F", "#{session_name}"):
            time.sleep(0.5)
        time.sleep(6)                                                # 5초 관측이 종료를 기록할 때까지
        _reset_saved_layout(base, token)
        page.reload()
        page.wait_for_function("() => document.documentElement.dataset.appReady === 'true'", timeout=20000)
        page.evaluate("() => { window.vtSettingsSet('ui.side.activity', 'sessions'); window.vtSettingsSet('rail.sort', ''); }")   # 레일을 열고 정렬은 기본값(앞 시험이 남긴 값을 지운다)
        page.wait_for_function(
            "() => [...document.querySelectorAll('#vt-wgrail section.vt-rg')].some((s) => (s.getAttribute('aria-label') || '').startsWith('attn-f') && s.querySelector('.vt-rg-node'))",
            timeout=20000)   # 세션이 저장소 묶음에 나타난 뒤에 순서를 본다 — 그 전에는 저장소만 이름순으로 먼저 그려진다
        heads = "() => [...document.querySelectorAll('#vt-wgrail section.vt-rg')].map((s) => s.getAttribute('aria-label')).filter((n) => n && n.startsWith('attn-'))"
        rows = "() => [...document.querySelectorAll('#vt-wgrail .vt-rg-node')].filter((e) => e.textContent.includes('attn-f')).map((e) => !!e.closest('.vt-rg-flat'))"
        # 세션 없는 저장소(attn-acme)는 저장소 목록을 따로 받아 그린다 — 느린 러너에서는 세션 행보다 늦게 나타난다. 둘 다 그려진 뒤에 순서를 본다.
        page.wait_for_function(
            "() => ['attn-farshell', 'attn-acme'].every((n) => [...document.querySelectorAll('#vt-wgrail section.vt-rg')].some((s) => s.getAttribute('aria-label') === n))",
            timeout=20000)
        assert page.evaluate(heads) == ["attn-farshell", "attn-acme"], page.evaluate(heads)
        assert page.evaluate(rows) == [False], "질문 전에는 저장소 묶음에만"
        # 이름 바꾸기 입력칸은 열려 있는 세션에서만 제자리에 뜬다 — 먼저 연다.
        page.locator("#vt-wgrail section.vt-rg .vt-rg-node", has_text="attn-f").first.click()
        page.wait_for_selector(".vt-pane .vt-pane-body .xterm", timeout=15000)
        # 서버 감지 대신 같은 모양의 스냅샷을 넣는다(agent/state.js applySnapshot) — 레일의 상태 조회가 지우지 않게 그 다리에도 섞는다.
        page.evaluate(
            """(name) => {
              const fake = { e2e: { tmux_session: name, status: 'waiting', kind: 'approval', since: Date.now() / 1000 } };
              const orig = window.vtApplyAgentSnapshot;
              window.vtApplyAgentSnapshot = (all) => orig({ ...(all || {}), ...fake });
              orig(fake);
            }""",
            ids[1],
        )
        page.wait_for_function(
            "() => [...document.querySelectorAll('#vt-wgrail .vt-rg-flat .vt-rg-node')].some((e) => e.textContent.includes('attn-f'))", timeout=10000)
        assert sorted(page.evaluate(rows)) == [False, True], "개입 필요에도 보이고 저장소 묶음에도 그대로 남는다"
        assert page.evaluate(heads) == ["attn-farshell", "attn-acme"], "질문이 와도 저장소 순서가 바뀌지 않는다"
        in_repo = page.evaluate(
            "() => [...document.querySelectorAll('#vt-wgrail section.vt-rg')].find((s) => (s.getAttribute('aria-label') || '').startsWith('attn-f'))"
            ".querySelectorAll('.vt-rg-node').length")
        assert in_repo == 1, in_repo
        # 같은 세션이 두 곳에 보여도 이름 바꾸기 입력칸은 한 곳(질문 온 쪽 = 개입 필요 구역)에만 뜬다.
        top = page.locator("#vt-wgrail .vt-rg-flat .vt-rg-node", has_text="attn-f").first
        top.hover()
        top.locator(".vt-rg-more").click()
        page.locator(".vt-menu-item", has_text="이름 변경").first.click()
        page.wait_for_selector("#vt-wgrail .vt-wgrail-name-edit", timeout=5000)
        assert page.locator("#vt-wgrail .vt-wgrail-name-edit").count() == 1
        assert page.locator("#vt-wgrail .vt-rg-flat .vt-wgrail-name-edit").count() == 1
        page.keyboard.press("Escape")
    finally:
        for sid in made:
            try:
                _api(base, token, "DELETE", f"/api/sessions/{sid}")
            except Exception:
                pass
        _tmux_for(base, "kill-session", "-t", f"={ids[1]}") if len(ids) > 1 else None
        page.evaluate("() => { window.vtSettingsSet('rail.sort', ''); window.vtSettingsSet('rail.view', ''); }")


def test_폰_탭_한_번은_xterm에_클릭을_한_번만_보낸다(phone_page):
    """합성 클릭 + 브라우저의 진짜 클릭이 둘 다 가면 tmux가 더블클릭(단어 선택·복사)으로 읽는다."""
    pg = phone_page
    pg.evaluate("() => window.createTmuxSession?.()")
    pg.wait_for_selector(".vt-pane .xterm", state="attached", timeout=20000)
    pg.locator('#vt-mnav-bottom [data-mnav="terminal"]').click()
    pg.wait_for_timeout(1500)
    pg.evaluate("""() => { window.__ev = []; const x = document.querySelector('.vt-pane .xterm');
      for (const t of ['mousedown', 'mouseup', 'click']) x.addEventListener(t, e => window.__ev.push(t), false); }""")
    box = pg.locator(".vt-pane .xterm-screen").bounding_box()
    pg.touchscreen.tap(box["x"] + 100, box["y"] + 60)
    pg.wait_for_timeout(900)
    assert pg.evaluate("() => window.__ev") == ["mousedown", "mouseup", "click"]
