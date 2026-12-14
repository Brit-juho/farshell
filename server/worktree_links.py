"""FarShell이 워크트리를 만들 때 건 `node_modules` 심볼릭 링크를 알아본다.

`.gitignore`의 `node_modules/`(끝 슬래시)는 디렉터리에만 맞아 링크는 `?? node_modules`로 잡힌다. 그래서
삭제가 매번 409로 막히고(worktree.delete_worktree), 레일과 세션 위치 표시의 변경 수가 1 부풀려졌다.
워크트리별 `info/exclude`는 git이 읽지 않아(공용 디렉터리만) 사용자 파일을 고치지 않고 여기서 판정한다.

알아보는 조건: 워크트리 최상위 `node_modules`가 심볼릭 링크이고, 가리키는 곳이 그 저장소 메인 워크트리의
`node_modules`(만들기가 거는 바로 그 경로)다. 다른 곳을 가리키는 링크·실제 폴더는 해당하지 않는다.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import git_safe
from resilience import proc as res_proc
from worktree_parse import parse_worktree_porcelain

GIT_TIMEOUT = 10.0


def main_repo_of(path: Path) -> Path | None:
    """`git worktree list` 첫 항목(메인 워크트리). 못 읽으면 None."""
    try:
        proc = res_proc.run(git_safe.argv("worktree", "list", "--porcelain"), cwd=str(path),
                            timeout=GIT_TIMEOUT, env=git_safe.env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    blocks = parse_worktree_porcelain(proc.stdout.decode("utf-8", errors="replace"))
    if not blocks or not blocks[0].get("path") or blocks[0].get("bare"):
        return None
    return Path(blocks[0]["path"])


def points_to_main_node_modules(path: Path, main_repo: Path) -> bool:
    """`path/node_modules`가 `main_repo/node_modules`를 가리키는 심볼릭 링크인가(추적 여부는 보지 않는다)."""
    link = path / "node_modules"
    if path == main_repo or not link.is_symlink():
        return False
    try:
        target = Path(os.readlink(link))
        if not target.is_absolute():
            target = link.parent / target
        expected = main_repo / "node_modules"
        return target == expected or target.resolve() == expected.resolve()
    except (OSError, RuntimeError):
        return False


def drop_own_link(top: Path, files: list[dict]) -> list[dict]:
    """status 파일 목록에서 FarShell 링크 한 항목(`?? node_modules`)만 뺀다 — 변경 수 계산용.

    `??`는 git이 추적하지 않는다는 뜻이라 추적 여부를 따로 묻지 않는다. 그 항목이 없으면 git을 부르지 않는다
    (레일 탐색이 워크트리마다 부르는 경로라 비용을 늘리지 않는다)."""
    if not any(f.get("status") == "??" and f.get("file") == "node_modules" for f in files):
        return files
    if not (top / "node_modules").is_symlink():
        return files
    main = main_repo_of(top)
    if main is None or not points_to_main_node_modules(top, main):
        return files
    return [f for f in files if not (f.get("status") == "??" and f.get("file") == "node_modules")]
