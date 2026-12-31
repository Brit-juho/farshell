"""파일 열람 가드 — 루트 확정 + 경로 검증 + 거부 목록의 단일 진실의 원천.

P2(코드 뷰어)는 읽기 전용이지만, 공개 터널 너머로 열리는 API라서 "읽기만 하니 안전"이
성립하지 않는다. 루트 밖 파일 하나가 유출되면 그걸로 끝이다. 그래서 방어를 3중으로 둔다.

  1. 경계 확정   VT_BROWSE_ROOTS 안의 경로만 (미설정 시 기본 경계는 ~/GitHub 자체 —
                   위로 더 넓게 열려면 VT_BROWSE_ROOTS를 명시하는 opt-in이 필요하다.
                   그렇게 경계를 홈까지 넓혀도 시작 화면은 get_start_roots()가 여전히
                   ~/GitHub 으로 좁게 잡고, 3번 거부 목록이 ~/.ssh·~/.aws 등을 막는다)
  2. 경로 검증   Path.resolve() + is_relative_to
                 ⚠ startswith 금지. routes/pty.py:210-219에 같은 교훈이 남아 있다 —
                   문자열 접두사 비교는 /tmp/vt-uploads-evil/ 을 통과시켰다.
                 ⚠ resolve()가 심링크를 따라가므로, 루트 안에 있지만 밖을 가리키는
                   심링크는 이 단계에서 자동으로 걸러진다.
  3. 거부 목록   루트 안이어도 시크릿은 거부 (.env / id_rsa / *.pem / .ssh/ ...)
                 경로의 '모든' 구성요소를 검사한다 — ~/GitHub/foo/.ssh/config 같은 형태.

일반 열람 경로는 판정만 담당한다. 네이티브 자식 기록은 전용 검증·안전한 파일 열기를 제공한다.
"""

from __future__ import annotations

import logging
import contextlib
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Optional
from i18n import tr

logger = logging.getLogger(__name__)

# 열람 가능한 파일 최대 크기. 넘으면 앞부분만 잘라 보낸다(묵시적 실패가 아니라 명시적 절단).
MAX_BYTES = int(os.environ.get("VT_FS_MAX_BYTES", str(512 * 1024)))

# 바이너리 판정에 쓸 선두 바이트 수.
SNIFF_BYTES = 8192

# 트리 조회 시 통째로 건너뛸 디렉토리. node_modules 하나가 수만 개 항목을 뿜는다.
EXCLUDE_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".next",
    "dist", "build", ".pytest_cache", ".mypy_cache", ".gradle",
    ".idea", ".DS_Store", "Pods", ".terraform",
}

# 트리 한 번에 반환할 최대 항목 수. 초과분은 잘라내되 truncated 플래그로 알린다.
MAX_ENTRIES = 1000

# --- 거부 목록 ---------------------------------------------------------------
# 루트 안에 있어도 절대 내보내지 않는다. 실제로 ~/GitHub/services/*/.env 가 존재한다.

DENY_NAMES = {
    ".farshell-provider.json", ".farshell-hooks-disabled.json", ".farshell-token.json", ".credentials.json",
    ".env", ".vt.env", ".netrc", ".npmrc", ".pypirc", ".htpasswd",
    "credentials", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
    "secrets.json", "serviceaccount.json", ".git-credentials",
    # --- 에이전트 CLI·개발 도구가 홈에 두는 자격증명 파일 ---------------------
    # 2026-09-17 점검에서 실제로 읽혔다: VT_BROWSE_ROOTS를 홈으로 넓혀 둔 설정에서
    # `GET /api/fs/file`이 아래 파일들을 전부 200으로 내보냈다(공개 터널 너머로).
    # 경계를 다시 ~/GitHub 로 좁히는 것이 1차 방어지만, 거부 목록이 이 이름들을
    # 모른다는 사실 자체가 결함이다 — 경계를 넓혀 쓰는 선택은 언제든 다시 나온다.
    "auth.json",            # ~/.codex/auth.json (OAuth 토큰), 그 외 다수 CLI 공통 이름
    ".claude.json",         # Claude Code 계정·MCP 설정
    "hosts.yml", "hosts.yaml",  # ~/.config/gh/hosts.yml (GitHub PAT)
    ".authinfo", ".authinfo.gpg",
    "token.json", "tokens.json", "credentials.json",
    # --- FarShell 자신의 런타임 상태 ------------------------------------------
    # ~/.vt 전체는 아래 DENY_DIR_PARTS가 막는다. 여기 이름으로 한 번 더 두는 것은
    # 그 파일들이 ~/.vt 밖으로 복사됐을 때(백업·디버깅용 사본)를 위한 것이다:
    # git-accounts.json은 PAT, vapid.json은 푸시 서명키다.
    "git-accounts.json", "vapid.json",
}

DENY_PREFIXES = (".env",)          # .env.local, .env.production ...
DENY_SUFFIXES = (
    ".pem", ".key", ".p12", ".pfx", ".keystore", ".jks", ".ppk",
    # 셸 히스토리는 파일명이 제각각(.zsh_history/.bash_history/.python_history)이라
    # 접미사로 잡는다. 토큰을 명령줄에 한 번이라도 쳤으면 여기 그대로 남아 있다.
    "_history",
)

# 경로 중간에 이 디렉토리가 끼어 있으면 거부.
DENY_DIR_PARTS = {
    ".ssh", ".aws", ".gnupg", ".config/gcloud", ".kube", ".docker",
    # 자격증명·세션 상태를 통째로 담는 디렉토리. 개별 파일명을 쫓는 것보다
    # 디렉토리를 닫는 쪽이 새 파일이 추가돼도 깨지지 않는다.
    ".vt", ".claude", ".codex", ".clauth", ".config/gh",
    ".password-store", ".cert", ".chef", ".azure",
}

# 열람 루트 아래의 점(.) 디렉토리는 기본 거부한다 — 도구마다 자격증명·세션 상태를
# 자기 점 디렉토리에 두므로(`.sometool/.auth.json`) 이름을 하나씩 쫓지 않고 일반 규칙으로 닫는다.
# 소스 트리의 일부인 점 디렉토리만 허용 목록으로 연다. 루트 경로 자체와 그 위쪽 구성요소는
# 검사하지 않는다(사용자가 고른 루트이므로. 예: ~/.worktrees 루트).
ALLOWED_DOT_DIRS = {
    ".github", ".gitlab", ".vscode", ".devcontainer", ".husky", ".storybook",
    ".circleci", ".changeset", ".worktrees",
}


def is_hidden_state_dir_name(name: str) -> bool:
    """디렉토리 이름만 보는 순수 판정 — 트리 목록·검색이 같이 쓴다."""
    return name.startswith(".") and name not in ALLOWED_DOT_DIRS


class FsDenied(Exception):
    """경로 검증 실패. reason은 사용자에게 그대로 보여줘도 되는 짧은 사유."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def get_roots() -> list[Path]:
    """열람 허용 경계 — resolve_under_roots 가 이 안에 있는지만 검사한다.

    VT_BROWSE_ROOTS 를 명시하면 그 경계를 그대로 쓴다(사용자가 직접 고른 정책이므로
    자동으로 넓히지 않는다). 비워두면(기본값) 경계는 ~/GitHub 이다 — $HOME 전체를
    기본으로 열면 .ssh/.aws/셸 히스토리/거부 목록이 모르는 임의 시크릿 파일명까지
    사정권에 들어온다(AGENTS.md에 문서화된 기본값과도 일치). 홈 전체·상위 디렉토리로
    범위를 넓히는 건 VT_BROWSE_ROOTS를 명시하는 opt-in으로만 가능하다.
    ~/GitHub 이 없는 환경(신규 설치 등)에서는 완전 잠금을 피하려 $HOME 으로 폴백한다 —
    이 경우에도 ~/.ssh·~/.aws 등은 거부 목록(DENY_NAMES/DENY_DIR_PARTS)이 여전히 막는다.
    """
    raw = os.environ.get("VT_BROWSE_ROOTS", "").strip()
    if not raw:
        default = Path.home() / "GitHub"
        roots = [default] if default.is_dir() else [Path.home()]
        return _with_worktrees_root(roots)
    roots = []
    for chunk in raw.split(":"):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            p = Path(chunk).expanduser().resolve()
        except (OSError, RuntimeError):
            continue
        if p.is_dir():
            roots.append(p)
    return _with_worktrees_root(roots)


def _with_worktrees_root(roots: list[Path]) -> list[Path]:
    """N8(30-worktree.md §2) — `~/.worktrees`는 디자인상 정해진 워크트리 저장 위치라
    VT_BROWSE_ROOTS에 없어도 항상 열람 경계 안에 있어야 한다. 이미 어떤 루트가 그
    경로를 포함하고 있으면 중복 추가하지 않는다."""
    wt_root = Path.home() / ".worktrees"
    if not wt_root.is_dir():
        return roots
    if any(_is_within(wt_root, root) for root in roots):
        return roots
    logger.info(f"VT_BROWSE_ROOTS에 없어 자동 추가: {wt_root}")
    return roots + [wt_root]


def get_start_roots() -> list[Path]:
    """UI가 처음 여는 지점 — get_roots()(경계)보다 좁아도 된다.

    ~/GitHub 가 있고 그 경계(get_roots()) 안에 포함돼 있으면 VT_BROWSE_ROOTS 를
    명시했더라도 항상 ~/GitHub 에서 시작한다 — "..” 로 위로 이동해서 경계를 넓게 쓰더라도
    매번 여는 화면은 좁게 유지하고 싶다는 의도(opt-in으로 넓힌 경계는 탐색 허용 범위일 뿐,
    시작점을 바꾸는 게 아니다). ~/GitHub 가 경계 밖이면(사용자가 다른 루트만 지정한 경우)
    get_roots() 그대로 시작한다.
    """
    default = Path.home() / "GitHub"
    if default.is_dir():
        roots = get_roots()
        if any(_is_within(default, root) for root in roots):
            return [default]
    return get_roots()


def _is_denied_name(name: str) -> Optional[str]:
    lowered = name.lower()
    if lowered in DENY_NAMES:
        return tr("거부된 파일명: {name}", name=name)
    if lowered.startswith(DENY_PREFIXES):
        return tr("거부된 파일명: {name}", name=name)
    if lowered.endswith(DENY_SUFFIXES):
        return tr("거부된 확장자: {name}", name=name)
    return None


def is_managed_profile_path(path: Path) -> bool:
    """Manager backups/payloads stay private even with a visible state override."""
    import vt_paths
    try:
        return any(Path(path).resolve().is_relative_to((vt_paths.state_dir() / name).resolve())
                   for name in ('agent-profiles', 'session-catalog'))
    except (OSError, RuntimeError, ValueError):
        return True


def repo_relpath_denied(path: str) -> bool:
    """저장소 상대경로(git diff 헤더·`ls-files` 출력)가 열람 규칙에 걸리는지 — 순수 이름 판정.

    `resolve_under_roots()`는 루트 경계 검사 + 존재 확인까지 하므로 여기서는 쓸 수 없다(diff에 나온 경로는
    루트 기준 절대경로가 아니고, 삭제된 파일은 더는 존재하지 않을 수도 있다). 규칙은 이 파일 한 곳에만 둔다:
    - 거부 목록(`_check_denylist`): .env·*.pem·id_rsa·.ssh/ …
    - 점 디렉터리(`ALLOWED_DOT_DIRS` 밖): 뷰어가 `.sometool/state.json`을 거부하는데 diff·체크포인트가 내주면
      그 방어가 무의미하다. 마지막 구성요소(파일)는 점 파일(`.gitignore`)이라도 열람 대상이므로 보지 않는다.
    `routes/git.py`의 diff 가림과 `checkpoints.py`의 캡처 제외가 같은 함수를 쓴다.
    """
    p = Path(path)
    if _check_denylist(p) is not None:
        return True
    return any(is_hidden_state_dir_name(part) for part in p.parts[:-1])


def _check_denylist(p: Path, skip: frozenset[int] = frozenset()) -> Optional[str]:
    """경로의 모든 구성요소를 검사한다.

    마지막 이름만 보면 ~/GitHub/x/.ssh/config 가 통과한다. .ssh 는 중간 디렉토리다.
    `skip`: Git 연결이 검증된 Claude 워크트리의 `.claude` 구성요소 위치들.
    """
    if is_managed_profile_path(p):
        return tr("관리 프로필의 비공개 저장소는 열람할 수 없습니다")
    parts = p.parts
    for i, part in enumerate(parts):
        if i in skip:
            continue
        if part in DENY_DIR_PARTS:
            return tr("거부된 디렉토리: {name}", name=part)
        # ".config/gcloud" 같은 2단 항목 처리
        if i + 1 < len(parts) and f"{part}/{parts[i + 1]}" in DENY_DIR_PARTS:
            return tr("거부된 디렉토리: {name}", name=f"{part}/{parts[i + 1]}")
    return _is_denied_name(p.name)


def private_profile_directory(path: Path, *, create: bool = True) -> Path:
    """Private manager state; reject swapped links and foreign directories.

    Ancestors are checked too. This grants no file-browser permission.
    """
    import stat
    path = Path(path).absolute()
    # /tmp and /var may themselves be platform-owned symlinks. Resolve only
    # their existing platform prefix, never a manager-controlled component.
    parts = path.parts
    current = Path(parts[0])
    for component in parts[1:]:
        current /= component
        if current.is_symlink():
            if current in (Path('/tmp'), Path('/var')):
                current = current.resolve()
                continue
            raise FsDenied(tr("프로필 경로에 심볼릭 링크가 있습니다"))
        if not current.exists():
            if not create:
                raise FsDenied(tr("프로필 디렉터리가 없습니다"))
            current.mkdir(mode=0o700)
        info = current.stat()
        if not stat.S_ISDIR(info.st_mode):
            raise FsDenied(tr("프로필 경로가 디렉터리가 아닙니다"))
    info = current.stat()
    if info.st_uid != os.getuid():
        raise FsDenied(tr("프로필 소유자가 일치하지 않습니다"))
    os.chmod(current, 0o700)
    return current


# Entries a managed profile may share with the user's global ~/.claude. Everything else in a
# profile root stays link-free. A sanctioned link points at exactly the global entry of the same
# name (an absolute path written by agent_profile_share), so a profile can never be made to read
# or write anywhere else through one.
SHARED_WHOLE = ("plugins", "projects")          # the directory itself is the link
SHARED_ITEMS = ("skills", "agents", "commands", "hooks")   # a real directory of per-item links
SHARED_FILES = ("CLAUDE.md",)


def global_claude_dir() -> Path:
    import vt_paths
    return Path(os.path.realpath(vt_paths.user_home())) / ".claude"


def shared_link_target(parts: tuple, index: int) -> Optional[Path]:
    """Where the link named by parts[:index+1] must point if it is a sanctioned shared link."""
    if not parts:
        return None
    name = parts[0]
    if index == 0 and (name in SHARED_WHOLE or name in SHARED_FILES):
        return global_claude_dir() / name
    if index == 1 and name in SHARED_ITEMS:
        return global_claude_dir() / name / parts[1]
    return None


def _shared_link_ok(base: Path, parts: tuple, index: int) -> bool:
    expected = shared_link_target(parts, index)
    if expected is None:
        return False
    try:
        return os.readlink(base.joinpath(*parts[: index + 1])) == str(expected) and os.path.lexists(expected)
    except OSError:
        return False


def profile_file(root: Path, relative: str) -> Path:
    """Only an approved native-relative path, without link traversal."""
    import stat
    rel = Path(relative)
    if rel.is_absolute() or not rel.parts or any(p in ('.', '..') for p in rel.parts):
        raise FsDenied(tr("프로필 파일 경로가 올바르지 않습니다"))
    base = Path(root)
    if base.is_symlink() or not base.is_dir():
        raise FsDenied(tr("프로필 디렉터리를 확인하지 못했습니다"))
    target = base
    shared = False
    for index, component in enumerate(rel.parts):
        target /= component
        if target.is_symlink():
            if not _shared_link_ok(base, rel.parts, index):
                raise FsDenied(tr("프로필 파일에 심볼릭 링크가 있습니다"))
            shared = True
        if target.exists():
            info = target.stat()
            if info.st_uid != os.getuid() or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1):
                raise FsDenied(tr("프로필 파일 소유권을 확인하지 못했습니다"))
            if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
                raise FsDenied(tr("프로필 특수 파일은 지원하지 않습니다"))
    # A shared entry lives in the user's own home; the profile root bound applies to everything else.
    resolved = target.resolve()
    if shared:
        import vt_paths
        if not resolved.is_relative_to(Path(os.path.realpath(vt_paths.user_home()))):
            raise FsDenied(tr("프로필 파일이 허용된 경로 밖에 있습니다"))
    elif not resolved.is_relative_to(base.resolve()):
        raise FsDenied(tr("프로필 파일이 허용된 경로 밖에 있습니다"))
    return target


def _shared_base(root: Path, relative: str) -> tuple:
    """(directory, relative path) to open from when the path runs through a shared link.

    The link was already accepted by profile_file, which also bounded where it may resolve, so
    opening starts at the real directory the shared entry serves (a global entry may itself be a
    link to a repository of the user's own) and keeps O_NOFOLLOW from there.
    """
    parts = Path(relative).parts
    base = Path(root)
    if not parts:
        return base, relative
    first = base / parts[0]
    if first.is_symlink():
        if len(parts) > 1:
            return Path(os.path.realpath(first)), os.path.join(*parts[1:])
        return global_claude_dir(), relative
    if len(parts) > 1 and parts[0] in SHARED_ITEMS and (first / parts[1]).is_symlink():
        if len(parts) > 2:
            return Path(os.path.realpath(first / parts[1])), os.path.join(*parts[2:])
        return global_claude_dir(), relative
    return base, relative


@contextlib.contextmanager
def _profile_stream(root: Path, relative: str, limit: int):
    """Open one profile file with NOFOLLOW at every component; yield (stream, size)."""
    import stat
    profile_file(root, relative)
    start, relative = _shared_base(root, relative)
    fd = os.open(start, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        parts = Path(relative).parts
        for part in parts[:-1]:
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nxt
        leaf = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(leaf, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_size > limit:
                raise FsDenied(tr("프로필 파일을 안전하게 읽지 못했습니다"))
            yield stream, info.st_size
    finally:
        os.close(fd)


def read_profile_bytes(root: Path, relative: str, limit: int = 8 * 1024 * 1024) -> bytes:
    """Open every component relative to a directory fd with NOFOLLOW."""
    with _profile_stream(root, relative, limit) as (stream, _size):
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise FsDenied(tr("프로필 파일이 너무 큽니다"))
        return data


def read_profile_head(root: Path, relative: str, head: int = 1024 * 1024) -> tuple[bytes, int]:
    """First `head` bytes and the full size, without loading the whole file."""
    with _profile_stream(root, relative, 1 << 62) as (stream, size):
        return stream.read(head), size


class FsChanged(FsDenied):
    """A profile file no longer matches the digest that was reviewed."""


def hash_profile_file(root: Path, relative: str, limit: int, prefix: Optional[int] = None) -> tuple:
    """Streaming SHA-256 -> (full digest, size, digest of the first `prefix` bytes or None)."""
    import hashlib
    full = hashlib.sha256()
    head = hashlib.sha256() if prefix is not None else None
    with _profile_stream(root, relative, limit) as (stream, _size):
        total = 0
        while chunk := stream.read(1024 * 1024):
            if head is not None and total < prefix:
                head.update(chunk[:prefix - total])
            total += len(chunk)
            if total > limit:
                raise FsDenied(tr("프로필 파일이 너무 큽니다"))
            full.update(chunk)
    return full.hexdigest(), total, (head.hexdigest() if head is not None and total >= prefix else None)


def copy_profile_file(root: Path, relative: str, destination: Path, expected_sha256: str, limit: int, mode: int = 0o600) -> None:
    """Stream a profile file to `destination`, verifying its digest before it becomes visible."""
    import hashlib
    import tempfile
    digest = hashlib.sha256()
    fd, temporary = tempfile.mkstemp(prefix=".profile-", dir=destination.parent)
    try:
        with os.fdopen(fd, "wb") as out, _profile_stream(root, relative, limit) as (stream, _size):
            total = 0
            while chunk := stream.read(1024 * 1024):
                total += len(chunk)
                if total > limit:
                    raise FsDenied(tr("프로필 파일이 너무 큽니다"))
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        if digest.hexdigest() != expected_sha256:
            raise FsChanged(tr("프로필 파일이 검토한 내용과 다릅니다"))
        os.chmod(temporary, mode)
        os.replace(temporary, destination)
        directory_fd = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        Path(temporary).unlink(missing_ok=True)


def profile_tree(root: Path, *, limit: int = 2000):
    """Bound traversal including directories; never descend links or Git data."""
    import stat
    root = Path(root)
    stack = [root]
    count = 0
    while stack:
        current = stack.pop()
        info = current.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise FsDenied(tr("프로필 원본 디렉터리를 안전하게 읽지 못했습니다"))
        entries = []
        with os.scandir(current) as scan:
            for entry in scan:
                if entry.name == '.git':
                    continue
                count += 1
                if count > limit:
                    raise FsDenied(tr("프로필 원본의 항목 수가 한도를 넘었습니다"))
                entries.append(entry)
        for entry in sorted(entries, key=lambda e: e.name):
            path = Path(entry.path)
            profile_file(root, str(path.relative_to(root)))
            if entry.is_dir(follow_symlinks=False):
                stack.append(path)
            else:
                yield path


def skill_import_source(path: Path, home: Path) -> Path:
    """Resolve a discovered skill link to code, without widening file browsing."""
    target = path.resolve(strict=True)
    if not target.is_relative_to(home.resolve()) or not target.is_dir() or not (target / 'SKILL.md').is_file():
        raise FsDenied(tr("스킬 원본이 사용자 홈의 유효한 스킬 디렉터리가 아닙니다"))
    sensitive = DENY_DIR_PARTS - {'.claude', '.codex', '.clauth', '.vt'}
    if any(part in sensitive for part in target.parts):
        raise FsDenied(tr("스킬 원본에 자격증명 디렉터리가 포함되어 있습니다"))
    return target


def resolve_cli_profile(raw_path: str, home: Path) -> Path:
    """A server-discovered CLI settings root, confined to its owner's home.

    This does not authorize arbitrary file browsing. Callers only use it for
    native settings filenames beneath a profile found on a same-user process.
    """
    p = Path(raw_path).expanduser()
    if not p.is_absolute() or not p.resolve().is_relative_to(home.resolve()):
        raise FsDenied(tr("프로필 경로가 사용자 홈 밖에 있습니다"))
    return p.resolve()


def _git_marker_line(path: Path) -> str:
    """Git 연결 파일만 작게 읽는다. 손상·과대 파일은 예외로 거부한다."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("not a Git connection file")
    with path.open(encoding="utf-8") as stream:
        line = stream.read(4097)
    line = line.removesuffix("\n")
    if not line or len(line) > 4096 or "\0" in line:
        raise ValueError("invalid Git connection file")
    return line


def _registered_git_common_dir(tree: Path, *, require_linked: bool = False) -> Path:
    """.git 연결과 등록 파일의 역방향 경로를 확인한다. Git이나 설정은 실행하지 않는다."""
    marker = tree / ".git"
    if marker.is_dir() and not require_linked:
        return marker.resolve()
    line = _git_marker_line(marker)
    if not line.startswith("gitdir: "):
        raise ValueError("invalid gitdir")
    target = (tree / line[len("gitdir: "):]).resolve()
    common_file = target / "commondir"
    if not common_file.exists() and not require_linked:
        # git init --separate-git-dir로 만든 메인 저장소의 .git도 파일이다.
        if (target / "HEAD").is_file() and (target / "objects").is_dir():
            return target
        raise ValueError("invalid separate Git directory")
    common = (target / _git_marker_line(common_file)).resolve()
    if (not common.is_dir() or target.parent != common / "worktrees"
            or (target / _git_marker_line(target / "gitdir")).resolve() != marker):
        raise ValueError("unregistered worktree")
    return common


def _claude_worktree_parts(p: Path) -> frozenset[int]:
    """같은 Git 공통 디렉터리에 등록된 Claude 워크트리만 메타 정보용으로 허용한다."""
    parts = p.parts
    skip: set[int] = set()
    for i in range(1, len(parts) - 2):
        if parts[i] != ".claude" or parts[i + 1] != "worktrees":
            continue
        top, tree = Path(*parts[:i]), Path(*parts[:i + 3])
        try:
            # 자식은 등록된 linked worktree여야 한다. 부모는 메인·linked 모두 허용한다.
            if not (tree / ".git").is_file():
                return frozenset()
            if _registered_git_common_dir(tree, require_linked=True) != _registered_git_common_dir(top):
                return frozenset()
        except (OSError, UnicodeError, ValueError, RuntimeError):
            return frozenset()
        skip.add(i)
    return frozenset(skip)


# --- /tmp 열람(내 소유·읽기 전용) --------------------------------------------
# VT_BROWSE_ROOTS 밖이지만 `/tmp` 는 에이전트·도구의 산출물(이미지·로그)이 자주 놓이는 곳이라 따로 연다.
# 공용 폴더라 경계 전체를 열지 않고, 경로의 모든 구성요소가 아래를 만족할 때만 허용한다.
#   - 내(서버 사용자) 소유 (다른 사용자·root 파일 제외)
#   - 다른 사용자도 읽을 수 있는 권한 (파일 o+r, 폴더 o+r+x) — 도구가 비밀 파일을 0600 으로 만드는 습관을 이용
#   - 일반 파일·폴더만 (소켓·FIFO 제외)
#   - 내부 상태 폴더(TMP_DENY_*) 제외, 기존 거부 목록·점 폴더 규칙은 그대로
# resolve() 뒤 검사라 /tmp 밖을 가리키는 심링크는 걸러진다. `VT_BROWSE_TMP=0` 이면 끈다.
# get_roots()(쓰기 경계·워크트리 등 다른 소비자)는 건드리지 않는다 — 열람 판정(resolve_under_roots)에만 쓴다.
TMP_DENY_NAMES = {"vt-pids", "vt-uploads"}
TMP_DENY_PREFIXES = ("claude-", "tmux-", "pytest-of-")


def tmp_root() -> Optional[Path]:
    """`/tmp` 열람 경계(심링크를 푼 실제 경로). 꺼져 있거나 없으면 None."""
    if os.environ.get("VT_BROWSE_TMP", "1").strip().lower() in ("0", "off", "false", "no"):
        return None
    try:
        root = Path("/tmp").resolve()
    except (OSError, RuntimeError):
        return None
    return root if root.is_dir() else None


def _tmp_entry_denied(name: str) -> bool:
    return name in TMP_DENY_NAMES or name.startswith(TMP_DENY_PREFIXES)


def tmp_entry_visible(path: str, st=None) -> bool:
    """`/tmp` 바로 아래·하위 항목 하나(심링크 따라가지 않음)가 열람 규칙을 만족하는지. 목록 표시용."""
    import stat
    try:
        st = st or os.lstat(path)
    except OSError:
        return False
    if st.st_uid != os.getuid():
        return False
    if stat.S_ISDIR(st.st_mode):
        return st.st_mode & 0o005 == 0o005
    return stat.S_ISREG(st.st_mode) and bool(st.st_mode & 0o004)


def _check_tmp(p: Path, root: Path) -> Optional[str]:
    """resolve 된 p(root 안)가 `/tmp` 규칙을 만족하는지 — 거부 사유 또는 None."""
    try:
        rel = p.relative_to(root).parts
    except ValueError:
        return tr("허용된 루트 밖의 경로입니다")
    if rel and _tmp_entry_denied(rel[0]):
        return tr("거부된 디렉토리: {name}", name=rel[0])
    cur = root
    for part in rel:
        cur = cur / part
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            return None          # 없는 경로 — 존재 확인은 호출부(404)
        except OSError:
            return tr("읽기 권한이 없습니다")
        if not tmp_entry_visible(str(cur), st):
            return tr("/tmp 에서는 내 소유이고 다른 사용자도 읽을 수 있는 파일·폴더만 열 수 있습니다")
    return None


def _codex_worktree_root(p: Path) -> Optional[Path]:
    """기본 Codex 관리 경로의 등록된 작업 트리만, 허용된 원본 저장소에 묶는다."""
    base = Path.home() / ".codex" / "worktrees"
    try:
        # 링크로 바꾼 관리 경로는 예외를 주지 않는다.
        if base.resolve() != base or not p.is_relative_to(base):
            return None
        rel = p.relative_to(base).parts
        if len(rel) < 2 or any(part.startswith(".") for part in rel[:2]):
            return None
        tree = base / rel[0] / rel[1]
        common = _registered_git_common_dir(tree, require_linked=True)
        if common.name != ".git":
            return None
        primary = resolve_under_roots(str(common.parent), git_meta=True)
        if _registered_git_common_dir(primary) != common:
            return None
        resolve_under_roots(str(common), check_hidden=False, git_meta=True)
        return tree
    except (FsDenied, OSError, UnicodeError, ValueError, RuntimeError):
        return None


def resolve_under_roots(raw_path: str, *, check_hidden: bool = True, git_meta: bool = False) -> Path:
    """사용자가 준 경로를 검증해 안전한 절대경로로 바꾼다.

    실패하면 FsDenied 를 던진다. 호출부는 이 예외를 403으로 매핑하면 된다.
    check_hidden=False 는 점 디렉토리 규칙만 끈다(경계·거부 목록은 그대로). 내용을 내보내지
    않고 `.git` 디렉토리의 경계 소속만 확인하는 내부 호출(session_context)용이다.
    git_meta=True 는 Git 위치 정보(브랜치·변경량·워크트리 소속)만 읽는 호출용이다 — Claude Code가 만든
    워크트리의 검증된 `.claude`와 기본 Codex 관리 워크트리의 `.codex`만 거부에서 뺀다.
    Codex 관리 경로는 허용된 원본 저장소의 Git 등록과 역방향 연결을 확인한다.
    파일 열람·검색 경로는 이 옵션을 쓰지 않으므로 그 안의 파일은 계속 열 수 없다.
    """
    if not raw_path or not raw_path.strip():
        raise FsDenied(tr("경로가 비었습니다"))

    roots = get_roots()
    if not roots:
        raise FsDenied(tr("열람 가능한 루트가 설정되지 않았습니다 (VT_BROWSE_ROOTS)"))

    try:
        # strict=False — 존재하지 않아도 정규화는 하고, 존재 확인은 호출부가 한다.
        # 심링크는 여기서 전부 펼쳐지므로 루트 밖을 가리키면 아래 검사에서 걸린다.
        p = Path(raw_path).expanduser().resolve()
    except (OSError, RuntimeError) as e:
        raise FsDenied(tr("경로 해석 실패: {error}", error=e)) from e

    codex_tree = _codex_worktree_root(p) if git_meta else None
    match_root = codex_tree
    if any(_is_within(p, root) for root in roots):
        match_root = _matching_root(p, roots)
    elif match_root is None:
        troot = tmp_root()
        if troot is not None and _is_within(p, troot):
            denied = _check_tmp(p, troot)
            if denied:
                raise FsDenied(denied)
            match_root = troot
    if match_root is None:
        raise FsDenied(tr("허용된 루트 밖의 경로입니다"))

    skip = _claude_worktree_parts(p) if git_meta else frozenset()
    if codex_tree is not None:
        skip |= frozenset({len(Path.home().parts)})
    denied = _check_denylist(p, skip)
    if denied:
        raise FsDenied(denied)

    if check_hidden:
        denied = _check_hidden_state_dir(p, match_root, skip)
        if denied:
            raise FsDenied(denied)

    return p


def _matching_root(p: Path, roots: list[Path]) -> Path:
    """p 를 품는 루트 중 가장 깊은 것 — 사용자가 명시적으로 고른 가장 구체적인 경계."""
    return max((r for r in roots if _is_within(p, r)), key=lambda r: len(r.parts))


def _check_hidden_state_dir(p: Path, root: Path, skip: frozenset[int] = frozenset()) -> Optional[str]:
    """root 아래 구성요소 중 허용 목록에 없는 점 디렉토리가 있으면 거부 사유를 돌려준다.

    root 자신과 그 위쪽은 검사하지 않는다. 마지막 구성요소는 디렉토리일 때만 본다
    (`.gitignore`·`.eslintrc` 같은 점 파일은 열람 대상). _check_denylist 와 달리
    루트 상대 판정이라 resolve_under_roots 에서만 부른다.
    """
    try:
        rel = p.relative_to(root).parts
    except ValueError:
        return None
    offset = len(p.parts) - len(rel)
    for i, part in enumerate(rel):
        if i + offset in skip:
            continue
        if not is_hidden_state_dir_name(part):
            continue
        if i == len(rel) - 1 and not p.is_dir():
            continue
        return tr("거부된 디렉토리: {name}", name=part)
    return None


def _is_within(p: Path, root: Path) -> bool:
    """p 가 root 안에 있는지. root 자기 자신도 허용한다."""
    if p == root:
        return True
    try:
        return p.is_relative_to(root)
    except (AttributeError, ValueError):
        # Python 3.8 이하 폴백 — 이 프로젝트는 3.13이지만 방어적으로 둔다.
        try:
            p.relative_to(root)
            return True
        except ValueError:
            return False


# [T3] 인라인 이미지 미리보기가 **원본 바이트로 내보내도 되는** 타입.
#
# 화이트리스트인 이유가 핵심이다. 이 서버는 공개 터널로 나가고, 여기서 내보낸
# 바이트는 브라우저가 **이 오리진의 리소스로** 해석한다. 그래서:
#   - HTML·PDF는 뺀다. 같은 오리진에서 문서로 열리면 스크립트/임베드가 돈다(PDF는 다운로드만, 결정 D8).
#   - SVG는 따로(`SVG_TYPE`) 다룬다. SVG는 스크립트를 품을 수 있어, `/api/fs/raw`는 SVG를 낼 때 응답에
#     `RAW_CSP`(sandbox)를 붙이고 화면은 `<img>`로만 그린다(`<img>` 안의 SVG는 스크립트를 돌리지 않고,
#     주소를 직접 열어도 sandbox가 스크립트를 막는다 — 결정 D8).
#   - 확장자만 믿지 않고 매직 바이트로 한 번 더 확인한다 — `.png`로 이름만 바꾼
#     HTML을 image/png로 내보내면 브라우저가 스니핑으로 되살릴 여지를 준다.
IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".ico": "image/x-icon",
}

# 이미지 미리보기 상한. 코드 열람 도구지 사진첩이 아니다 — 원격(터널 너머)에서
# 20MB짜리를 통째로 끌어오면 화면이 멈춘 것처럼 보인다.
MAX_IMAGE_BYTES = int(os.environ.get("VT_FS_MAX_IMAGE_BYTES", str(8 * 1024 * 1024)))

_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"BM", "image/bmp"),
    (b"\x00\x00\x01\x00", "image/x-icon"),
)


def image_type(path, head: bytes) -> str | None:
    """확장자와 매직 바이트가 **둘 다** 같은 타입을 가리킬 때만 그 타입을 준다."""
    from pathlib import Path as _P

    declared = IMAGE_TYPES.get(_P(str(path)).suffix.lower())
    if not declared:
        return None
    for magic, mime in _MAGIC:
        if head.startswith(magic):
            return declared if mime == declared else None
    # webp는 RIFF 컨테이너라 4바이트 건너뛴 자리를 본다.
    if declared == "image/webp" and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return declared
    return None


SVG_TYPE = "image/svg+xml"

# 동영상·소리(파일 개편 계획 4.6). 이미지처럼 확장자와 매직 바이트가 **둘 다** 맞아야 내보낸다.
MEDIA_TYPES = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
}

# `/api/fs/raw`·`/api/fs/download` 응답의 CSP. 주소를 직접 열어 문서로 열려도(SVG) 스크립트·외부 불러오기가
# 돌지 않고(sandbox, default-src 'none'), 다른 사이트가 끼워 넣지 못한다(frame-ancestors). SVG 안의 인라인
# 스타일만 허용한다(그림이 깨지지 않게). 계획 7.3의 정책에 frame-ancestors를 더한 것 — 앱 기본 헤더
# (security_headers.py)는 이미 CSP를 낸 응답을 덮어쓰지 않으므로 여기서 함께 적는다.
RAW_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"


def _looks_svg(head: bytes) -> bool:
    """머리가 XML/SVG 문서로 시작하고 `<svg` 요소가 있다. 바이너리(NUL)는 아니다."""
    if b"\x00" in head:
        return False
    text = head.decode("utf-8", "ignore").lstrip("\ufeff \t\r\n").lower()
    return text.startswith("<") and "<svg" in text


def svg_type(path, head: bytes) -> str | None:
    from pathlib import Path as _P

    if _P(str(path)).suffix.lower() != ".svg":
        return None
    return SVG_TYPE if _looks_svg(head) else None


def media_type(path, head: bytes) -> str | None:
    """동영상·소리 — 확장자와 매직 바이트가 같은 형식을 가리킬 때만."""
    from pathlib import Path as _P

    declared = MEDIA_TYPES.get(_P(str(path)).suffix.lower())
    if not declared:
        return None
    if declared in ("video/mp4", "audio/mp4"):
        ok = head[4:8] == b"ftyp"
    elif declared == "video/webm":
        ok = head.startswith(b"\x1a\x45\xdf\xa3")
    elif declared == "audio/mpeg":
        ok = head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)
    else:   # audio/wav
        ok = head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    return declared if ok else None


def raw_type(path, head: bytes) -> str | None:
    """`/api/fs/raw`가 원본 바이트로 내보내도 되는 타입(이미지·SVG·동영상·소리). 아니면 None."""
    return image_type(path, head) or svg_type(path, head) or media_type(path, head)


def raw_types() -> frozenset:
    """`raw_type`이 낼 수 있는 Content-Type 전부 — 호스트 중계의 응답 허용 목록(relay_policy)이 쓴다."""
    return frozenset({*IMAGE_TYPES.values(), SVG_TYPE, *MEDIA_TYPES.values()})


def is_capped_preview(mime: str) -> bool:
    """크기 상한(`MAX_IMAGE_BYTES`)이 걸리는 타입 — 한 번에 통째로 받는 그림. 동영상·소리는 Range로 나눠 받는다."""
    return mime in IMAGE_TYPES.values() or mime == SVG_TYPE


def looks_binary(head: bytes) -> bool:
    """선두 바이트에 NUL 이 있으면 바이너리로 본다.

    완벽한 판정은 아니지만(UTF-16 텍스트는 오탐) 코드 열람 용도로는 충분하고,
    오탐 방향이 '안전한 쪽'(내용을 안 보냄)이라 허용 가능하다.
    """
    return b"\x00" in head


def voice_transcript_path(tool: str, value: str):
    """음성 훅 기록은 등록 도구의 로컬 기록 디렉터리 안에서만 읽는다."""
    from pathlib import Path
    if tool == 'claude':
        roots = [Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude') / 'projects']
    elif tool == 'codex':
        roots = [Path(os.environ.get('VT_CODEX_HOME') or os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'sessions']
    else:
        return None
    try:
        path = Path(value).expanduser().resolve()
        if path.suffix == '.jsonl' and path.is_file() and any(path.is_relative_to(r.resolve()) for r in roots):
            return path
    except (OSError, ValueError, TypeError):
        pass
    return None


def codex_index_path(transcript_path: str | None) -> Path:
    """대화 이름 목록(`session_index.jsonl`)의 resolve된 경로. 훅이 보낸 기록 경로에서 Codex 홈을 구하되,
    기본 Codex 홈이나 FarShell 관리 프로필 폴더 바로 아래일 때만 믿는다. 기록 경로가 없으면 기본 홈."""
    import codex_hooks
    import vt_paths
    home = codex_hooks.settings_path().parent.resolve()
    if isinstance(transcript_path, str) and transcript_path and len(transcript_path) <= 4096:
        path = Path(transcript_path).expanduser().resolve()
        found = next((p.parent for p in path.parents if p.name in ("sessions", "archived_sessions")), None)
        profiles = (vt_paths.state_dir() / "agent-profiles").resolve()
        managed = (found is not None and found.is_relative_to(profiles)
                   and len(found.relative_to(profiles).parts) == 2 and found.name == "codex")
        if found is None or not (found == home or managed):
            raise FsDenied(tr("기록에 접근할 수 없습니다"))
        home = found
    index = (home / "session_index.jsonl").resolve()
    if not index.is_relative_to(home):
        raise FsDenied(tr("기록에 접근할 수 없습니다"))
    return index


def subagent_transcript_path(cli: str, parent_id: str, agent_id: str,
                             raw_path: str | None, parent_transcript: str | None = None) -> Path:
    """Narrow exception for one verified CLI child; never alters browse roots."""
    import claude_hooks
    import codex_hooks
    import subagents
    if not subagents.valid_id(parent_id) or not subagents.valid_id(agent_id):
        raise FsDenied(tr("기록에 접근할 수 없습니다"))
    try:
        if cli == "claude":
            root = (claude_hooks.settings_path().parent / "projects").resolve()
            if not isinstance(parent_transcript, str):
                raise FsDenied(tr("기록에 접근할 수 없습니다"))
            parent = Path(parent_transcript).expanduser().resolve()
            if not parent.is_relative_to(root) or parent.name != f"{parent_id}.jsonl":
                raise FsDenied(tr("기록에 접근할 수 없습니다"))
            expected = parent.parent / parent_id / "subagents" / f"agent-{agent_id}.jsonl"
            # Do not resolve the expected suffix: a link into another parent's file is not this child.
            path = Path(raw_path).expanduser().resolve() if raw_path else expected.resolve()
            if path != expected or not path.is_relative_to(root):
                raise FsDenied(tr("기록에 접근할 수 없습니다"))
        elif cli == "codex":
            root = (codex_hooks.settings_path().parent / "sessions").resolve()
            if not isinstance(raw_path, str):
                raise FileNotFoundError
            path = Path(raw_path).expanduser().resolve()
            if not path.is_relative_to(root):
                raise FsDenied(tr("기록에 접근할 수 없습니다"))
        else:
            raise FsDenied(tr("지원하지 않는 기록 형식"))
        if path.suffix != ".jsonl":
            raise FsDenied(tr("기록에 접근할 수 없습니다"))
        return path
    except (RuntimeError, ValueError):
        raise FsDenied(tr("기록에 접근할 수 없습니다")) from None


def open_subagent_file(path: Path):
    """Open resolved absolute components without following subsequently swapped links.

    `open_resolved`와 같은 걸음이다(그 위의 얇은 포장) — 일반 파일이 아니면 기록 접근 거부로 바꿔 알린다.
    """
    try:
        fd = open_resolved(path)
    except NotRegularFile:
        raise FsDenied(tr("기록에 접근할 수 없습니다")) from None
    return os.fdopen(fd, "rb")


class NotRegularFile(OSError):
    """`open_resolved`가 연 대상이 일반 파일이 아니다(디렉토리, FIFO, 장치 등), 또는 resolve된 경로가 아니다."""


_CLOEXEC = getattr(os, "O_CLOEXEC", 0)


def open_resolved_parent(path: Path) -> tuple[int, str]:
    """resolve된 절대경로의 **부모 디렉토리**를 열어 `(부모 dir_fd, 마지막 이름)`을 돌려준다(호출자가 dir_fd를 닫는다).

    `/`부터 한 조각씩 `O_DIRECTORY|O_NOFOLLOW`로, 앞 조각의 dir_fd 기준으로 연다. 판정(`resolve_under_roots`,
    `resolve_for_write`) 뒤에 **중간 디렉토리**를 심링크로 바꿔도 `ELOOP`/`ENOTDIR`(OSError)로 실패한다 —
    `O_NOFOLLOW` 하나는 마지막 조각에만 걸려 이 틈을 못 막는다. 루트 안의 정상 심링크는 resolve가 이미 대상으로
    펼쳐 두었으므로 그 대상 경로를 따라 열린다.

    **resolve된 경로만 받는다(계약).** 상대경로, 어느 자리에든 `..` 조각이 있거나 마지막 조각이 비었으면 열기
    전에 `NotRegularFile`로 거부한다. dir_fd 기준으로 한 조각씩 여는 걸음에서 `..`는 경계 검사 없이 위로
    올라가므로, 판정한 경로와 다른 디렉토리가 열릴 수 있다. (`.` 조각은 `Path`가 이미 지운다.)

    쓰기(단계 8)는 이 dir_fd 기준으로 임시 파일 생성(`O_CREAT|O_EXCL`), `os.rename(src_dir_fd=, dst_dir_fd=)`,
    정리를 모두 한다. 그래야 판정한 그 디렉토리 안에서만 이름이 바뀐다.
    blocking — 사용자 경로라 `fsops.call`이나 스레드에서 부른다.
    """
    if (not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts
            or path.name in ("", ".", "..")):
        raise NotRegularFile(tr("일반 파일만 열 수 있습니다"))
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | _CLOEXEC)
    try:
        for part in path.parts[1:-1]:
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | _CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = nxt
    except BaseException:
        os.close(fd)
        raise
    return fd, path.name


def open_resolved(path: Path) -> int:
    """`resolve_under_roots`가 돌려준 **resolve된 절대경로**를 읽기용으로 열어 fd를 돌려준다(호출자가 닫는다).

    판정과 열기 사이의 틈에 마지막 조각이나 **중간 디렉토리**를 심링크로 바꿔도 경계 밖 파일이 열리지 않는다.
    부모까지는 `open_resolved_parent`가 한 조각씩 `O_NOFOLLOW`로 걷는다(같은 경로 계약: resolve된 절대경로, `..`
    없음). 마지막 조각은 `O_NOFOLLOW|O_NONBLOCK`(FIFO에서 멈추지 않게)으로 열고 `fstat`으로 일반 파일인지
    확인한다 — 아니면 `NotRegularFile`. 바뀐 링크는 `ELOOP`/`ENOTDIR`(OSError), 없는 파일은 `FileNotFoundError`.

    이후 판정(크기, 종류, rev)은 이 fd의 `fstat`으로 한다. 경로를 다시 `open()`하면 이 보장이 사라진다.
    blocking — 사용자 경로라 `fsops.call`이나 스레드에서 부른다.
    """
    import stat
    dir_fd, name = open_resolved_parent(path)
    try:
        result = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | _CLOEXEC, dir_fd=dir_fd)
    finally:
        os.close(dir_fd)
    try:
        if not stat.S_ISREG(os.fstat(result).st_mode):
            raise NotRegularFile(tr("일반 파일만 열 수 있습니다"))
    except BaseException:
        os.close(result)
        raise
    return result


# --- 쓰기 정책 (편집·저장, files-overhaul 단계 8) ---------------------------------------
# 읽어도 되는 파일이 원격에서 덮어써도 되는 파일은 아니다. 아래는 읽기 허용 점 디렉토리
# (ALLOWED_DOT_DIRS) 중 **실행 설정**이 되는 것들이다 — CI 워크플로, 훅 관리자, 개발 컨테이너,
# 편집기 작업 정의. 쓰기에서는 경로의 어느 조각에 있어도 거부한다. 읽기 거부 목록과 점 디렉토리
# 규칙은 쓰기에도 그대로 걸린다(`resolve_for_write`가 `resolve_under_roots`를 먼저 부른다).
WRITE_DENY_DIR_PARTS = frozenset({
    ".github", ".gitlab", ".husky", ".devcontainer", ".vscode", ".circleci",
    # Storybook의 `main.js`·`preview.js`는 `storybook dev`·빌드가 그대로 실행한다.
    ".storybook",
})

# 쓰기에서만 거부하는 **이름**(경로의 어느 조각이든). `.git` 디렉토리는 점 디렉토리 규칙이 이미 닫지만, `.git`
# **파일**(gitfile, `gitdir: <경로>`)은 점 파일이라 읽기가 열려 있다. 그 파일을 쓰면 git이 다른 저장소의 설정·훅
# (`core.fsmonitor`, `core.hooksPath`)을 쓰게 되어 다음 git 명령에서 임의 명령이 돈다 — 실행 설정이다.
WRITE_DENY_NAMES = frozenset({
    ".git",
    # 훅·설치 설정 파일 — 다음 `git commit`·`npm install`이 그 안의 명령을 돌린다. 저장소 꼭대기에 흩어져 있어
    # 폴더 규칙으로는 닫히지 않는다. `.npmrc`는 읽기 거부 목록에도 있다(토큰) — 여기서는 쓰기 쪽 이유를 명시한다.
    ".npmrc", ".pre-commit-config.yaml", ".pre-commit-config.yml",
    "lefthook.yml", "lefthook.yaml", ".lefthook.yml", ".lefthook.yaml",
    "lefthook-local.yml", "lefthook-local.yaml", ".lefthook-local.yml", ".lefthook-local.yaml",
})

# 이름 비교 전에 지우는 **기본 무시 코드 포인트**(Unicode Default_Ignorable_Code_Point). HFS+는 이 중 일부
# (U+200C–U+200F, U+202A–U+202E, U+206A–U+206F, U+FEFF)를 이름에서 무시해 `.g<U+200C>it`이 `.git`과 같은 항목이 된다.
# 집합을 넓게 잡는다 — 쓰기 거부 판정과 이름 잠금에만 쓰므로 넓어도 정상 이름을 막지 않는다.
_IGNORABLE_RANGES = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
    (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
    (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
)


def _ignorable(ch: str) -> bool:
    o = ord(ch)
    return any(lo <= o <= hi for lo, hi in _IGNORABLE_RANGES)


def write_name_key(name: str) -> str:
    """쓰기 거부 목록·이름 잠금이 비교하는 이름 모양: 기본 무시 코드 포인트를 빼고 NFD로 풀고 casefold.

    macOS 파일시스템은 대소문자를 가리지 않고(APFS·HFS+ 기본), 정규화를 가리지 않으며(APFS는 정규화 무관,
    HFS+는 NFD로 저장), HFS+는 무시 코드 포인트까지 지운다. 그래서 `.GIT`, `.g<U+200C>it`, 조합형·분해형이 같은 항목이다."""
    stripped = "".join(ch for ch in name if not _ignorable(ch))
    return unicodedata.normalize("NFD", stripped).casefold()


_WRITE_DENY_DIR_KEYS = frozenset(write_name_key(n) for n in WRITE_DENY_DIR_PARTS)
_WRITE_DENY_NAME_KEYS = frozenset(write_name_key(n) for n in WRITE_DENY_NAMES)


def write_denied_part(part: str) -> Optional[str]:
    """경로 조각 하나가 쓰기 거부 대상이면 사유, 아니면 None."""
    key = write_name_key(part)
    if key in _WRITE_DENY_DIR_KEYS:
        return tr("쓰기가 금지된 디렉토리: {name}", name=part)
    if key in _WRITE_DENY_NAME_KEYS:
        return tr("쓰기가 금지된 이름: {name}", name=part)
    return None


def write_denied_alias_at(dir_fd: int, name: str) -> Optional[str]:
    """`dir_fd` 안의 `name`이 **같은 폴더의 쓰기 거부 항목과 같은 inode**면 사유, 아니면 None.

    이름 정규화가 놓치는 파일시스템 고유의 이름 접기에 대비한 두 번째 줄 — `.git`(파일이든 폴더든)·훅 설정과
    같은 항목을 가리키는 이름은 쓰지 않는다. `name`이 아직 없으면 None. blocking — 쓰기 경로가 dir_fd를 연 채 부른다."""
    try:
        st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except OSError:
        return None
    for denied in sorted(WRITE_DENY_NAMES | WRITE_DENY_DIR_PARTS):
        try:
            dst = os.stat(denied, dir_fd=dir_fd, follow_symlinks=False)
        except OSError:
            continue
        if (dst.st_dev, dst.st_ino) == (st.st_dev, st.st_ino):
            return tr("쓰기가 금지된 이름: {name}", name=denied)
    return None

# 쓰기 경계 `VT_WRITE_ROOTS`(결정 D3). 비우면 열람 경계와 같다(`get_roots()`). `off`면 쓰기를 모두 닫는다.
# 값을 주면 그 루트들만 — 열람 경계 밖의 루트는 `resolve_under_roots`가 먼저 막으므로 넓어지지 않는다(쓰기 ⊆ 읽기).
WRITE_ROOTS_OFF = ("off", "none", "0", "false")


def get_write_roots() -> list[Path]:
    """쓰기 허용 경계. 빈 목록이면 쓰기가 닫힌 것이다(`writes_enabled()`)."""
    raw = os.environ.get("VT_WRITE_ROOTS", "").strip()
    if not raw:
        return get_roots()
    if raw.lower() in WRITE_ROOTS_OFF:
        return []
    roots = []
    for chunk in raw.split(":"):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            p = Path(chunk).expanduser().resolve()
        except (OSError, RuntimeError):
            continue
        if p.is_dir():
            roots.append(p)
    return roots


def writes_enabled() -> bool:
    """쓰기가 정책으로 열려 있는가(옛 상수 `WRITES_ENABLED`, 항상 꺼짐을 대신한다)."""
    return bool(get_write_roots())


def _raw_write_path(raw_path: str) -> str:
    """쓰기 경로의 모양 검사 — 절대경로만, `..`·`.`·빈 조각, 끝의 `/`, 제어 문자 없이. 판정 전에 거른다."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise FsDenied(tr("경로가 비었습니다"))
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw_path):
        raise FsDenied(tr("경로에 제어 문자가 있습니다"))
    expanded = os.path.expanduser(raw_path)
    if not os.path.isabs(expanded):
        raise FsDenied(tr("쓰기 경로는 절대경로여야 합니다"))
    if ".." in Path(expanded).parts:
        raise FsDenied(tr("쓰기 경로에 「..」를 쓸 수 없습니다"))
    # 끝의 `/`, `.`·빈 조각은 `Path`가 말없이 지운다. 그런데 `os.lstat("x/link/")`·`lstat("x/link/.")`은 링크를
    # **따라가므로** 「심링크는 옮기지 않는다」 검사를 지나 링크 대상이 옮겨지거나 휴지통에 간다. 쓰기 대상에는
    # 이런 모양이 필요 없으니 판정 전에 거부한다(`/` 자체만 예외 — 조각이 없다).
    if expanded != "/" and any(part in ("", ".") for part in expanded[1:].split("/")):
        raise FsDenied(tr("쓰기 경로는 「/」로 끝나거나 「.」·빈 조각을 가질 수 없습니다"))
    return expanded


def resolve_for_write(raw_path: str) -> Path:
    """쓰기 대상 경로를 판정한다 — 쓰기 경로의 **유일한** 판정 지점(AGENTS.md 계약 2).

    1. 모양: 절대경로, `..` 조각·제어 문자 없음.
    2. `resolve_under_roots`: 열람 경계, 읽기 거부 목록, 점 디렉토리 규칙.
    3. `WRITE_DENY_DIR_PARTS`·`WRITE_DENY_NAMES`: 실행 설정은 읽을 수는 있어도 쓸 수 없다. `write_name_key`로
       비교한다 — 대소문자·정규화(NFC/NFD)·기본 무시 코드 포인트를 가리지 않는다(macOS 파일시스템은 `.GitHub`,
       분해형, HFS+에서는 `.g<U+200C>it`까지 같은 항목으로 본다). 쓰기 경로(`fs_write`)는 여기에 더해 dir_fd
       기준으로 `write_denied_alias_at`(같은 inode) 검사를 한다.
    4. 쓰기 경계(`get_write_roots`) 안이어야 한다. `VT_WRITE_ROOTS=off`면 모두 거부.

    통과한 경로는 `open_resolved_parent`로 연다(판정 뒤 바꿔치기 방어). 실패는 `FsDenied`.
    """
    p = resolve_under_roots(_raw_write_path(raw_path))
    for part in p.parts:
        reason = write_denied_part(part)
        if reason:
            raise FsDenied(reason)
    roots = get_write_roots()
    if not roots:
        raise FsDenied(tr("파일 쓰기가 꺼져 있습니다 (VT_WRITE_ROOTS=off)"))
    if not any(_is_within(p, root) for root in roots):
        raise FsDenied(tr("쓰기 허용 경계 밖의 경로입니다 (VT_WRITE_ROOTS)"))
    return p


def resolve_dir_for_write(raw_path: str) -> Path:
    """**폴더** 쓰기(새 폴더·폴더 이름 바꾸기·폴더 휴지통)의 판정. `resolve_for_write`의 모든 규칙에 더해:

    - 열람 루트·쓰기 루트 **자신**과 루트를 품는 폴더는 거부한다 — 루트를 옮기거나 휴지통에 넣으면 경계 자체가
      사라진다. `resolve_for_write`는 루트 자신을 허용한다(파일 쓰기에는 해가 없다).
    - 마지막 이름이 숨은 상태 폴더 이름(`.sometool` 등 허용 목록 밖의 점 폴더)이면 거부한다. 읽기 규칙은 **이미 있는**
      폴더만 보므로, 새로 만들거나 그 이름으로 옮기는 폴더는 여기서 막는다(만들면 트리에서 보이지도 않는다).

    조상·자신이 실행 설정 폴더(`.github` 등)인 경우와 경계 밖은 `resolve_for_write`가 이미 거부한다. 심링크 폴더 거부와
    「자기 안으로 옮기기」 거부는 dir_fd로 확인하는 `fs_write`가 한다."""
    p = resolve_for_write(raw_path)
    for root in (*get_roots(), *get_write_roots()):
        if _is_within(root, p):
            raise FsDenied(tr("루트 폴더 자체는 바꾸거나 옮길 수 없습니다"))
    if is_hidden_state_dir_name(p.name):
        raise FsDenied(tr("거부된 디렉토리: {name}", name=p.name))
    return p


def _server_dirs() -> list[Path]:
    """옮기거나 휴지통에 넣으면 서버가 망가지는 폴더 — 이 서버의 설치(체크아웃) 폴더와 상태 폴더(`~/.vt`)."""
    import vt_paths
    out = [Path(__file__).resolve().parent.parent]
    try:
        out.append(vt_paths.state_dir())
    except Exception:  # noqa: BLE001 — 못 구하면 그 항목만 빠진다(루트 보호는 그대로)
        pass
    return out


def protected_dir_ids() -> set[tuple[int, int]]:
    """폴더 이름 바꾸기·휴지통이 건드리면 안 되는 폴더들의 `(st_dev, st_ino)`.

    열람·쓰기 루트, 설치 폴더, 상태 폴더와 **그 조상 전부**. `resolve_dir_for_write`의 루트 검사는 글자 비교라
    대소문자·정규화만 다른 이름(루트 `~/GitHub/Work/c`의 조상을 `~/GitHub/work`로 부르기)이나 다른 경로로 닿는 같은
    폴더를 놓친다. inode는 이름 접기와 무관하다. 호출부(`fs_write`)는 dir_fd 기준 `lstat` 결과와 비교한다."""
    ids: set[tuple[int, int]] = set()
    for base in (*get_roots(), *get_write_roots(), *_server_dirs()):
        bases = [base]
        try:
            bases.append(base.resolve())
        except (OSError, RuntimeError):
            pass
        for b in bases:
            for d in (b, *b.parents):
                try:
                    st = os.stat(d)
                except OSError:
                    continue
                ids.add((st.st_dev, st.st_ino))
    return ids


def contains_mount(path: Path) -> Optional[bool]:
    """`path` **아래**에 다른 파일시스템이 마운트돼 있는가(바인드 마운트, 디스크 이미지 등). 마운트 표를 못 읽으면 None.

    폴더를 휴지통으로 옮기면 그 아래 마운트도 함께 옮겨지고, 나중에 휴지통을 비우면 마운트된 쪽 내용까지 지워진다.
    Linux는 `/proc/self/mountinfo`, macOS는 `getfsstat(MNT_NOWAIT)`(`resilience.mounts.current_mounts`, 캐시 없이) —
    마운트된 파일시스템에는 닿지 않는다. macOS는 사용자 폴더가 Data 볼륨에 firmlink로 이어져 마운트 경로가
    `/System/Volumes/Data/...`로 나올 수 있어 두 모양을 다 보고, 대소문자·정규화를 가리지 않고 비교한다(넓게 거부)."""
    from resilience import mounts as _mounts
    table = _mounts.current_mounts()
    if table is None:
        return None
    darwin = sys.platform == "darwin"

    def norm(s: str) -> str:
        s = os.path.normpath(s)
        return unicodedata.normalize("NFD", s).casefold() if darwin else s

    bases = [norm(str(path))]
    if darwin:
        bases.append(norm("/System/Volumes/Data" + str(path)))
    for m in table:
        mp = norm(m.path)
        for b in bases:
            if b != "/" and mp.startswith(b.rstrip("/") + "/"):
                return True
    return False


# git이 저장소 폴더(gitdir)로 알아보는 표지. `HEAD`·`objects`·`refs`가 모두 있으면 bare 저장소로 본다(`config`는
# 없어도 된다). 그런 폴더의 `config`(`core.fsmonitor`·`core.pager` 등)는 그 안이나 아래에서 사람이 git을 돌리면 명령을
# 실행한다 — `.git` 이름 규칙을 피해 새 폴더·새 파일만으로 저장소 모양을 조립할 수 있다.
_GIT_DIR_CORE = ("HEAD", "objects", "refs")
_GIT_DIR_CORE_KEYS = {write_name_key(n): n for n in _GIT_DIR_CORE}


def _has_entry(dir_fd: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return True                              # 확인할 수 없으면 있다고 본다(넓게 거부)


def git_dir_refusal(dir_fd: int, name: str) -> Optional[str]:
    """`dir_fd` 폴더에 `name`을 쓰거나 만들거나 그 이름으로 옮기면 git 저장소 모양이 되면 사유, 아니면 None.

    - 폴더가 이미 저장소 모양(`HEAD`·`objects`·`refs`)이면 그 안의 어떤 이름도 쓰지 않는다(`config`·`hooks` 포함).
    - `name`이 `HEAD`·`objects`·`refs` 중 하나이고 나머지 둘이 이미 있으면 거부한다(조립을 끝내지 못하게).
    이름은 `write_name_key`로 비교한다(macOS의 `head`·`Objects`도 같은 항목). blocking — 쓰기 경로가 dir_fd를 연 채 부른다."""
    if all(_has_entry(dir_fd, n) for n in _GIT_DIR_CORE):
        return tr("git 저장소 폴더 안에는 쓸 수 없습니다")
    me = _GIT_DIR_CORE_KEYS.get(write_name_key(name))
    if me is not None and all(_has_entry(dir_fd, n) for n in _GIT_DIR_CORE if n != me):
        return tr("git 저장소 모양이 되는 이름이라 만들 수 없습니다: {name}", name=name)
    return None


def history_source_root(raw: str) -> Path:
    """Explicitly approved CLI home, not a general filesystem exemption."""
    import vt_paths
    if not isinstance(raw, str) or not raw or len(raw) > 4096:
        raise FsDenied(tr("기록에 접근할 수 없습니다"))
    original = Path(raw).expanduser()
    home = vt_paths.user_home().resolve()
    if not original.is_absolute() or original.is_symlink():
        raise FsDenied(tr("기록에 접근할 수 없습니다"))
    root = original.resolve(strict=True)
    blocked = {'.ssh', '.aws', '.gnupg', '.kube', '.azure'}
    if root == home or not root.is_relative_to(home) or any(p in blocked for p in root.parts):
        raise FsDenied(tr("기록에 접근할 수 없습니다"))
    # A manager profile is valid, but catalog backups may never recursively ingest themselves.
    if root.is_relative_to((vt_paths.state_dir() / 'session-catalog').resolve()) or not root.is_dir():
        raise FsDenied(tr("기록에 접근할 수 없습니다"))
    return root


def history_capture_kind(relative: str, provider: str) -> str | None:
    if not isinstance(relative,str) or len(relative)>4096:
        return None
    rel=Path(relative)
    if rel.is_absolute() or '..' in rel.parts or not rel.parts:
        return None
    allowed={'claude':{'projects'},'codex':{'sessions','archived_sessions'}}
    if rel.parts[0] not in allowed.get(provider,set()):
        return None
    if relative.endswith('.jsonl') or relative.endswith('.jsonl.zst'):
        return 'transcript'
    if provider=='claude':
        if (len(rel.parts)==5 and rel.parts[3]=='subagents'
                and re.fullmatch(r'agent-[A-Za-z0-9_-]{1,160}\.meta\.json',rel.name)):
            return 'child_metadata'
        if (len(rel.parts)==5 and rel.parts[3]=='tool-results'
                and rel.suffix in ('.txt','.json')):
            return 'tool_attachment'
    return None


def history_source_path(root: Path, relative: str, provider: str) -> Path:
    if not isinstance(relative, str) or len(relative) > 4096:
        raise FsDenied(tr("기록에 접근할 수 없습니다"))
    rel = Path(relative)
    allowed = {'claude': {'projects'}, 'codex': {'sessions', 'archived_sessions'}}
    if (rel.is_absolute() or '..' in rel.parts or not rel.parts
            or rel.parts[0] not in allowed.get(provider, set())
            or history_capture_kind(relative,provider) is None):
        raise FsDenied(tr("기록에 접근할 수 없습니다"))
    path = root / rel
    resolved = path.resolve(strict=True)
    if resolved != path or not resolved.is_relative_to(root):
        raise FsDenied(tr("기록에 접근할 수 없습니다"))
    return resolved


def history_restore_target(raw_root: str, relative: str, provider: str) -> Path:
    """Create only declared transcript directories under an approved original CLI home."""
    import vt_paths
    import stat
    root = Path(raw_root)
    home = vt_paths.user_home().resolve()
    if (not root.is_absolute() or not root.resolve().is_relative_to(home) or root.resolve() == home
            or any(p in {'.ssh', '.aws', '.gnupg', '.kube', '.azure'} for p in root.parts)):
        raise FsDenied(tr("기록에 접근할 수 없습니다"))
    rel = Path(relative)
    allowed = {'claude': {'projects'}, 'codex': {'sessions', 'archived_sessions'}}
    if (rel.is_absolute() or '..' in rel.parts or not rel.parts or rel.parts[0] not in allowed.get(provider, set())
            or history_capture_kind(relative,provider) is None):
        raise FsDenied(tr("기록에 접근할 수 없습니다"))
    target = root / rel
    # Walk each component; do not let recursive mkdir follow a substituted link.
    directory = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in target.parent.relative_to(home).parts:
            try:
                os.mkdir(part, mode=0o700, dir_fd=directory)
            except FileExistsError:
                pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
    finally:
        os.close(directory)
    return target
