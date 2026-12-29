"""Codex 대화(session_id)가 지금 어느 tmux 칸에 떠 있는지 찾는다 (2026-12-30).

Codex 훅은 공용 app-server 데몬에서 돌아 `TMUX_PANE`이 데몬을 처음 띄운 칸의 값이다(openai/codex#48500).
폴더만으로는 같은 폴더의 Codex 둘을 못 가르므로, Codex가 터미널 제목에 쓰는 대화 이름과
`<CODEX_HOME>/session_index.jsonl`(id → thread_name)을 맞춰 본다(0.180.0 실측: 완전히 같다).

둘 다 문서화되지 않은 내부 형식이다. 없거나 바뀌면 조용히 폴더 규칙으로 내려가고, 확신할 수 없으면
칸을 고르지 않는다 — 틀린 칸에 붙으면 큐가 다른 에이전트에게 입력된다. 이름은 로그에 남기지 않는다.
blocking(파일·`ps`) — 이벤트 루프에서 직접 부르지 않는다.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
from typing import Optional

import fsguard

logger = logging.getLogger(__name__)

# 다른 대화가 가진 칸도 넘겨받는 근거. 나머지(프로세스로 확인된 pane은 예외)는 뺏지 못한다.
TITLE = "thread-title"
# 화면 표시에만 쓰는 약한 근거 — 큐·위임·낭독을 움직이지 않는다.
WEAK = "elimination"

_MAX_INDEX = 8 * 1024 * 1024
_ARGV_TTL = 2.0
_index_cache: dict[str, tuple[tuple[int, int], dict[str, str]]] = {}
_argv_cache: tuple[float, dict[int, int], list[tuple[int, list[str]]]] = (0.0, {}, [])

# 제목 앞머리: 점자 스피너, `[ ! ] Action Required`(깜빡이면 `[ . ]`).
_TITLE_HEAD = re.compile(r"^(?:[\u2800-\u28ff]\s*|\[ [!.] \]\s*|Action Required\s*(?:\|\s*)?)+")


def _norm(text) -> str:
    return " ".join(text.split()) if isinstance(text, str) else ""


def names(transcript_path: Optional[str]) -> dict[str, str]:
    """그 훅의 Codex 홈에 저장된 {대화 id: 이름}. 읽지 못하면 빈 dict."""
    try:
        path = fsguard.codex_index_path(transcript_path)
        fd = fsguard.open_resolved(path)
    except (OSError, ValueError, RuntimeError, fsguard.FsDenied, fsguard.NotRegularFile):
        return {}
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        sig = (st.st_mtime_ns, st.st_size)
        cached = _index_cache.get(str(path))
        if cached and cached[0] == sig:
            return cached[1]
        if st.st_size > _MAX_INDEX:
            f.seek(st.st_size - _MAX_INDEX)
            f.readline()
        raw = f.read(_MAX_INDEX)
    out: dict[str, str] = {}
    for line in raw.splitlines():
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue   # 쓰는 중인 마지막 줄일 수 있다
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        name = _norm(row.get("thread_name"))
        if name:
            out[row["id"]] = name      # 이름을 바꾸면 줄이 덧붙는다 — 마지막 것이 지금 이름
        else:
            out.pop(row["id"], None)
    if len(_index_cache) > 32:
        _index_cache.clear()
    _index_cache[str(path)] = (sig, out)
    return out


# 긴 이름은 제목에서 45자 + `...`로 잘린다(0.180.0 실측). 그보다 짧게 잘린 것은 믿지 않는다.
_CUT = 40


def _same_label(a: str, b: str) -> bool:
    """제목만 봐서는 두 이름을 구분할 수 없는가."""
    return a == b or (len(a) > _CUT and len(b) > _CUT and a[:_CUT] == b[:_CUT])


def shows(pane, name: str) -> bool:
    """칸 제목에 그 대화 이름이 한 구간(` | ` 사이)으로 들어 있는가. 부분 일치는 Codex가 자른 긴 이름만 인정한다."""
    if not name or name == os.path.basename((pane.path or "").rstrip("/")):
        return False   # 제목에는 폴더 이름도 들어간다 — 폴더와 같은 이름은 근거가 못 된다.
    title = _TITLE_HEAD.sub("", _norm(pane.title))
    if f" | {name} | " in f" | {title} | ":
        return True
    return any(seg.endswith("...") and len(seg) - 3 >= _CUT and name.startswith(seg[:-3])
               for seg in title.split(" | "))


def _resumed_in(pane, sid: str) -> bool:
    """그 칸 아래에 `codex … resume <sid>`로 띄운 프로세스가 있는가."""
    global _argv_cache
    now = time.monotonic()
    if now - _argv_cache[0] > _ARGV_TTL or not _argv_cache[1]:
        parents: dict[int, int] = {}
        resumes: list[tuple[int, list[str]]] = []
        try:
            out = subprocess.run(["ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True,
                                 errors="replace", timeout=2.0).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit():
                continue
            parents[int(parts[0])] = int(parts[1])
            args = parts[2:]
            if "resume" in args and any(os.path.basename(a) == "codex" for a in args[:2]):
                resumes.append((int(parts[0]), args))
        _argv_cache = (now, parents, resumes)
    _, parents, resumes = _argv_cache
    for pid, args in resumes:
        if sid not in args[args.index("resume") + 1:]:
            continue
        for _ in range(32):
            if pid == pane.pid:
                return True
            pid = parents.get(pid, 0)
            if pid <= 1:
                break
    return False


def locate(panes: list, sid: Optional[str], cwd: Optional[str], known: dict[str, str],
           bound: Optional[str] = None, bound_weak: bool = False) -> tuple[Optional[str], Optional[str]]:
    """(tmux 세션, 근거). 하나로 정해지지 않으면 (None, None). `panes`에서 `codex`가 떠 있는 칸만 본다."""
    codex = [p for p in panes if os.path.basename(p.command or "") == "codex"]
    mine = known.get(sid or "", "")
    twins = sum(1 for n in known.values() if _same_label(n, mine)) if mine else 0

    def only(found) -> Optional[str]:
        sessions = {p.session for p in found}
        return next(iter(sessions)) if len(sessions) == 1 else None

    if mine and twins == 1:   # 같은 이름의 대화가 또 있으면 제목이 누구 것인지 모른다
        hit = only([p for p in codex if shows(p, mine)])
        if hit:
            return hit, TITLE

    others = {n for n in known.values() if n != mine}

    def elsewhere(p) -> bool:
        """다른 대화를 띄우고 있는 것이 제목으로 확인된 칸."""
        return not (mine and shows(p, mine)) and any(shows(p, n) for n in others)

    free = [p for p in codex if not elsewhere(p)]
    if bound and any(p.session == bound for p in free):
        return bound, WEAK if bound_weak else "bound"
    if sid:
        hit = only([p for p in free if _resumed_in(p, sid)])
        if hit:
            return hit, "thread-argv"
    here = [p for p in codex if cwd and p.path == cwd]
    hit = only(here)
    if hit:
        return hit, "cwd"
    hit = only([p for p in here if p in free])
    return (hit, WEAK) if hit else (None, None)
