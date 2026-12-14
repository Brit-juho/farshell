"""Batch physical observation. An incomplete snapshot is never an exit event."""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import subprocess
import time
from pathlib import Path

import fsguard
import git_safe
import tmux_runner
from .db import database, host_id, uid, encode, changed, Refused, touch_activity, unique_alias, alias_key, live_alias_keys, setting, set_setting

logger = logging.getLogger(__name__)


def observe():
    """tmux 세션 목록 한 번. `list-sessions`와 `list-panes` 사이에 세션이 생기거나 사라지면 두 결과가
    어긋난다 — 한 번만 다시 읽는다(그래도 어긋나면 불완전으로 둔다)."""
    snapshot = _observe_once()
    if not snapshot["complete"] and snapshot.get("error") == "invalid_snapshot":
        snapshot = _observe_once()
    return snapshot


def _observe_once():
    rc, raw, err = tmux_runner.run(["list-sessions", "-F", "#{session_id}\t#{session_created}\t#{session_name}\t#{@fsh_origin}\t#{@fsh_alias}"], timeout=2)
    if rc:
        # 「서버 없음」을 tmux_runner.server_absent 한 곳에서 판정한다(위임 장부와 같은 기준). 재부팅 뒤 소켓 파일이
        # 없을 때도 여기서 확정해야, 직전 세션들이 몇 시간씩 「상태 모름」으로 남지 않고 곧바로 종료로 기록된다.
        if tmux_runner.server_absent(rc, err):
            return {"complete": True, "epoch": None, "sessions": []}
        # A socket error or timeout cannot establish that a server is absent.
        return {"complete": False, "sessions": [], "error": "tmux_unavailable"}
    server = tmux_runner.run_text(["display-message", "-p", "#{pid}\t#{socket_path}"], timeout=2)
    if not server:
        return {"complete": False, "sessions": [], "error": "identity_unverified"}
    try:
        pid, socket = server.strip().split("\t")
        st = Path(socket).stat()
        birth = subprocess.run(["ps", "-p", str(int(pid)), "-o", "lstart="], capture_output=True, timeout=2, check=False)
        if birth.returncode or not birth.stdout.strip():
            raise ValueError
        epoch = hashlib.sha256(str((socket, st.st_dev, st.st_ino, pid, birth.stdout)).encode()).hexdigest()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {"complete": False, "sessions": [], "error": "identity_unverified"}
    panes = tmux_runner.run_text(["list-panes", "-a", "-F", "#{session_id}\t#{pane_id}\t#{pane_pid}\t#{window_id}\t#{window_active}#{pane_active}\t#{pane_current_path}\t#{pane_current_command}\t#{pane_dead}\t#{pane_dead_status}"], timeout=2)
    if panes is None:
        return {"complete": False, "sessions": [], "error": "panes_unavailable"}
    by_session = {}
    for line in panes.splitlines():
        p = line.split("\t")
        if len(p) != 9:
            return {"complete": False, "sessions": [], "error": "invalid_snapshot"}
        dead = p[7] == "1"
        # 프로세스가 끝나고 남겨 둔 pane(`remain-on-exit`)은 정상 상태다. tmux 3.7c는 그 pid를 남기지만 비울 수도
        # 있다고 보고 받는다 — 예전에는 pid가 숫자가 아닌 한 줄이 스냅샷 전체를 불완전으로 만들어 모든 런타임이 「상태 모름」이 됐다.
        if not p[2].isdigit() and not dead:
            return {"complete": False, "sessions": [], "error": "invalid_snapshot"}
        pane = {"pane_id": p[1], "pid": int(p[2]) if p[2].isdigit() else None, "window": p[3],
                "active": p[4] == "11", "cwd": p[5], "command": p[6]}
        if dead:
            pane["dead"] = True
            pane["dead_status"] = int(p[8]) if p[8].lstrip("-").isdigit() else None
        by_session.setdefault(p[0], []).append(pane)
    sessions = []
    for line in raw.decode("utf-8", "strict").splitlines():
        p = line.split("\t")
        if len(p) == 4:
            p.append("")      # `@fsh_alias` 칸이 없는 출력(예전 형식) — 별칭 옵션 없음으로 본다
        if len(p) != 5 or not p[1].isdigit() or not by_session.get(p[0]):
            return {"complete": False, "sessions": [], "error": "invalid_snapshot"}
        children = by_session[p[0]]
        active = next((x for x in children if x["active"]), children[0])
        sessions.append({"physical_key": f"{p[0]}:{p[1]}", "tmux_id": p[0], "name": p[2],
                         "origin": p[3] if p[3] in ("local", "peer") else "external",
                         "cwd": active["cwd"], "panes": children, "tmux_alias": p[4]})
    return {"complete": True, "epoch": epoch, "sessions": sessions}


def canonical_path(path):
    """폴더의 실경로. macOS는 파일 시스템이 대소문자를 구별하지 않아 같은 폴더를 `/gitHub`·`/GitHub`로 부를 수 있다 —
    열어 둔 파일 기술자의 경로(F_GETPATH)가 디스크에 적힌 철자라서 그 값으로 통일한다. 못 얻으면 resolve 결과 그대로."""
    resolved = Path(path).resolve(strict=True)
    getpath = getattr(fcntl, "F_GETPATH", None)
    if getpath is None:
        return resolved
    try:
        fd = os.open(resolved, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return resolved
    try:
        raw = fcntl.fcntl(fd, getpath, b"\0" * 1024).split(b"\0", 1)[0].decode("utf-8", "strict")
    except (OSError, UnicodeError, ValueError):
        return resolved
    finally:
        os.close(fd)
    return Path(raw) if raw.startswith("/") else resolved


def inspect_workspace(cwd):
    """폴더 → 배치(저장소·작업 트리). 실행 중 세션의 자리(`_live_placements`)와 대화를 저장소에 놓기(placement.py)가 쓴다.

    Git이 「저장소가 아니다」라고 답할 때만 저장소 밖(directory)이다. 시간 초과·다른 오류는 None(다음 관측에서 다시) —
    예전에는 일시 실패도 저장소 밖으로 영구 분류했다.

    저장소 열쇠(`locator`)는 **실경로만**이다. 예전에는 디스크 장치 번호(st_dev)와 inode를 붙였는데, macOS는 부팅 때 장치 번호를
    다시 매겨서 재시작 뒤 같은 저장소가 새 저장소로 등록됐다. 운영 체제가 다시 매길 수 있는 값은 열쇠에 넣지 않는다.
    작업 폴더를 지웠다 다시 만든 경우를 가르는 `incarnation`은 inode만 쓴다(같은 (저장소, 경로) 안에서만 비교한다)."""
    try:
        path = fsguard.resolve_under_roots(cwd, git_meta=True)
        if not path.is_dir():
            return None
        result = subprocess.run(git_safe.argv("rev-parse", "--show-toplevel", "--path-format=absolute", "--git-common-dir", cwd=path),
                                capture_output=True, timeout=2, check=False, env=git_safe.env())
        if result.returncode != 0 and b"not a git repository" not in (result.stderr or b"").lower():
            return None
        roots = result.stdout.decode("utf-8", "strict").splitlines() if result.returncode == 0 else []
        if result.returncode == 0 and len(roots) != 2:
            return None
        if len(roots) == 2:
            path = canonical_path(fsguard.resolve_under_roots(roots[0], git_meta=True))
            common = canonical_path(roots[1])
            locator = f"git:{common}"
            project_path = common.parent if common.name == ".git" else path
            kind = "checkout" if path == project_path else "worktree"
        else:
            path = canonical_path(path)
            locator = f"directory:{path}"
            project_path, kind = path, "directory"
        if kind == "worktree":
            # 링크드 워크트리는 저장소의 한 작업 폴더일 뿐이다 — 작업 공간 행을 따로 만들지 않고 본 체크아웃 자리로 모은다.
            # 어느 워크트리에서 도는지는 화면이 git 맥락(session_context)에서 읽는다.
            path, kind = project_path, "checkout"
        marker = path.stat()
        return {"locator": locator, "project_path": str(project_path), "project_kind": "git" if roots else "directory",
                "path": str(path), "kind": kind, "incarnation": str(marker.st_ino)}
    except (OSError, UnicodeError, ValueError, fsguard.FsDenied, subprocess.TimeoutExpired):
        return None


def project_for(db, host, placement):
    """배치가 속한 저장소 행. **같은 경로는 한 행**이다(`projects_host_path` 고유 색인) — 열쇠로 먼저 찾고, 없으면 같은 경로의 행을
    찾아 열쇠·종류만 제자리에서 바꾼다(그 자리에서 `git init`을 했거나 `.git`을 지운 경우). 새 행은 둘 다 없을 때만 만든다."""
    row = db.execute("SELECT id FROM projects WHERE host=? AND locator=?", (host, placement["locator"])).fetchone()
    if row:
        return row[0]
    root = Path(placement["project_path"])
    row = db.execute("SELECT id,locator,kind FROM projects WHERE host=? AND path=?", (host, str(root))).fetchone()
    if row:
        if row["locator"] != placement["locator"] or row["kind"] != placement["project_kind"]:
            db.execute("UPDATE projects SET locator=?,kind=?,revision=revision+1 WHERE id=?",
                       (placement["locator"], placement["project_kind"], row["id"]))
            changed(db, "project", row["id"])
        return row["id"]
    project = uid()
    db.execute("INSERT INTO projects(id,host,locator,name,path,kind) VALUES(?,?,?,?,?,?)",
               (project, host, placement["locator"], root.name or str(root), str(root), placement["project_kind"]))
    return project


def workspace(db, placement):
    if not placement:
        return None
    project = project_for(db, host_id(db), placement)
    row = db.execute("SELECT id,kind FROM workspaces WHERE project_id=? AND path=? AND incarnation=?",
                     (project, placement['path'], placement['incarnation'])).fetchone()
    if row:
        if row["kind"] != placement["kind"]:        # 같은 폴더가 저장소가 됐거나(git init) 아니게 됐다 — 새 행이 아니라 종류만 바꾼다
            db.execute("UPDATE workspaces SET kind=? WHERE id=?", (placement["kind"], row["id"]))
        return row["id"]
    wid = uid()
    db.execute("INSERT INTO workspaces(id,project_id,path,kind,incarnation) VALUES(?,?,?,?,?)",
               (wid, project, placement['path'], placement['kind'], placement['incarnation']))
    return wid


# 실행 중 세션의 자리(docs/ref/session-ui.md 「Projects」): CLI가 돌고 있으면 CLI를 실행한 저장소(같은 저장소 안에서는 CLI의 지금
# 위치 갈래), 아니면 셸(활성 pane) 위치. 자리는 늘 그
# 위치의 저장소(git이면 본 체크아웃, 아니면 그 폴더)이고, 등록되지 않은 저장소면 화면이 「저장소 밖」 폴더 가지로 그린다(homes의
# registered). CLI 위치는 바로 따르고 그 저장소를 등록한다(CLI를 켠 곳). 셸 위치는 같은 자리가 SETTLE초 이어질 때 따른다 — cd하며
# 둘러볼 때 목록이 들썩이지 않게. 폴더 → 배치 결과는 캐시한다(같은 폴더를 5초마다 git으로 다시 읽지 않는다; 저장소 밖 결과는
# _DIR_TTL 뒤 다시 본다 — 그 자리에서 `git init`·`git clone … .`을 하면 저장소가 된다). git 실패(None)는 캐시하지 않고 지금 자리를 둔다.
SETTLE = 10.0
_GIT_TTL = 300.0
_DIR_TTL = 60.0
_FAIL_TTL = 30.0          # git 실패(시간 초과·권한)도 잠깐 기억한다 — 실패하는 폴더가 매 관측마다 2초씩 잡아먹지 않게
_CACHE_MAX = 512
GIT_PER_RECONCILE = 4     # 관측 한 번에 새로 부르는 git 수 상한(나머지는 다음 관측에서)
_place_cache: dict[str, tuple] = {}
_pending: dict[str, tuple] = {}
_FAILED = object()


def _agent_cli(name):
    try:
        import agent_status
        return agent_status.agent_cli_for(name)
    except Exception:  # noqa: BLE001 — 에이전트 상태가 없으면 셸 위치만 본다
        return None


def _placement_for(cwd, now, budget=None):
    """폴더 → 배치(캐시). budget(남은 git 호출 수, [n])이 0이면 캐시에 없는 폴더는 None(다음 관측에서)."""
    hit = _place_cache.get(cwd)
    if hit and now < hit[1]:
        return None if hit[0] is _FAILED else hit[0]
    if budget is not None:
        if budget[0] <= 0:
            return None
        budget[0] -= 1
    placement = inspect_workspace(cwd)
    if len(_place_cache) >= _CACHE_MAX:
        for key in [k for k, v in _place_cache.items() if v[1] <= now]:
            del _place_cache[key]
        for key in sorted(_place_cache, key=lambda k: _place_cache[k][1])[:len(_place_cache) - _CACHE_MAX + 1]:
            del _place_cache[key]
    if placement is None:
        _place_cache[cwd] = (_FAILED, now + _FAIL_TTL)
        return None
    _place_cache[cwd] = (placement, now + (_DIR_TTL if placement["project_kind"] == "directory" else _GIT_TTL))
    return placement


def _live_placements(snapshot, rows):
    """실행 중 세션마다 지금 있어야 할 자리. 돌려주는 값: {세션 id: (지금 workspace_id, 배치, CLI 정보|None)} — 옮길 세션과,
    CLI가 돌고 있어 저장소를 등록해야 하는 세션."""
    live = {item["physical_key"]: item for item in snapshot["sessions"]}
    for key in list(_pending):
        if key not in live:
            del _pending[key]
    now = time.monotonic()
    budget = [GIT_PER_RECONCILE]
    out = {}
    for row in rows:
        item = live.get(row["physical_key"])
        if not item:
            continue
        cli = _agent_cli(item.get("name"))
        if cli:
            # CLI 저장소 고정(docs/local/plans/session-alias-id-design.md 3.8, 사용자 결정 5): 묶이는 저장소는 CLI를 실행한 곳이다.
            # pane의 cwd는 전면 프로세스(CLI 자신)의 작업 폴더라 AI가 CLI 안에서 `cd`해도 실행 위치 그대로다(2026-11-17 확인 —
            # Claude Code의 Bash `cd`는 다음 훅의 cwd만 바꾼다). 훅의 cwd는 **같은 저장소 안**일 때만 따른다(워크트리 갈래).
            anchor = _placement_for(item.get("cwd"), now, budget) if item.get("cwd") else None
            current = _placement_for(cli["cwd"], now, budget)
            if anchor is None and current is None:
                continue
            if anchor is None:
                continue      # 실행 위치를 아직 모른다 — 지금 자리를 둔다(훅 위치로 옮기지 않는다)
            placement = current if current and current["locator"] == anchor["locator"] else anchor
        else:
            cwd = item.get("cwd")
            if not cwd:
                continue
            placement = _placement_for(cwd, now, budget)
        if placement is None:
            continue          # 일시 실패·이번 관측의 git 상한 — 지금 자리를 둔다
        # 같은 자리 = 같은 저장소·같은 작업 트리 경로·같은 incarnation(같은 경로에 다시 만든 워크트리는 새 작업 트리).
        here = (row["workspace_id"] and row["wlocator"] == placement["locator"] and row["wpath"] == placement["path"]
                and row["wincarnation"] == placement["incarnation"])
        if here:
            _pending.pop(row["physical_key"], None)
            # CLI가 돌고 있는데 저장소가 미등록·제거·자동 숨김 — 등록하고 숨김을 푼다(_register_cli가 제거 전 CLI는 거른다).
            if cli and (row["registered"] is None or row["removed"] is not None or row["hidden"] == 2):
                out[row["session_id"]] = (row["workspace_id"], placement, cli)
            continue
        if not cli:
            target = (placement["locator"], placement["path"])
            pend = _pending.get(row["physical_key"])
            if not pend or pend[0] != target:
                _pending[row["physical_key"]] = (target, now)
                if SETTLE > 0:
                    continue
            elif now - pend[1] < SETTLE:
                continue
        _pending.pop(row["physical_key"], None)
        out[row["session_id"]] = (row["workspace_id"], placement, cli)
    return out


def _register_cli(db, wid, cli, now):
    """CLI가 이 저장소에서 돌고 있다 — 처음이면 등록, 제거 뒤 새로 켠 CLI면 되살림, 마지막 활동·자동 숨김 해제."""
    p = db.execute("SELECT p.id,p.registered,p.removed,p.last_activity,p.hidden FROM projects p JOIN workspaces w"
                   " ON w.project_id=p.id WHERE w.id=?", (wid,)).fetchone()
    if not p:
        return
    started = cli.get("started")
    if p["removed"] is not None and not (started and started > p["removed"]):
        return            # 제거 전에 켠 CLI가 아직 돌고 있다 — 되살리지 않는다
    registered = p["registered"] if p["registered"] is not None else (started or now)
    hidden = 0 if p["hidden"] == 2 else p["hidden"]
    act = max(p["last_activity"] or 0, now)
    db.execute("UPDATE projects SET registered=?,removed=NULL,last_activity=?,hidden=?,revision=revision+1 WHERE id=?",
               (registered, act, hidden, p["id"]))
    changed(db, "project", p["id"])


def _reconcile(snapshot=None):
    snapshot = observe() if snapshot is None else snapshot
    now = time.time()
    with database() as check:
        known = {(r['epoch'], r['physical_key']) for r in check.execute('SELECT epoch,physical_key FROM runtimes')}
        running = []
        if snapshot.get('complete'):
            running = [dict(r) for r in check.execute(
                "SELECT r.physical_key, s.id AS session_id, s.workspace_id, w.path AS wpath, w.incarnation AS wincarnation,"
                " p.locator AS wlocator, p.registered, p.removed, p.hidden FROM runtimes r JOIN sessions s ON s.id=r.session_id"
                " LEFT JOIN workspaces w ON w.id=s.workspace_id LEFT JOIN projects p ON p.id=w.project_id"
                " WHERE r.ended IS NULL AND r.epoch=?", (snapshot.get('epoch'),))]
    mono = time.monotonic()
    placements = {item['physical_key']: _placement_for(item['cwd'], mono) if item.get('cwd') else None for item in snapshot['sessions']
                  if (snapshot.get('epoch'), item['physical_key']) not in known}
    replaced = _live_placements(snapshot, running) if running else {}
    with database(write=True) as db:
        if not snapshot["complete"]:
            db.execute("UPDATE runtimes SET state='unknown' WHERE ended IS NULL")
            return snapshot
        host = host_id(db)
        epoch = snapshot["epoch"]
        for sid, (old, placement, cli) in replaced.items():
            wid = workspace(db, placement)
            if wid != old:
                # 그 사이 다른 쪽이 이미 바꿨으면(old와 다르면) 건드리지 않는다.
                cur = db.execute("UPDATE sessions SET workspace_id=?,updated=?,revision=revision+1 WHERE id=? AND workspace_id IS ?",
                                 (wid, now, sid, old))
                if cur.rowcount:
                    changed(db, "session", sid)
            if cli:
                _register_cli(db, wid, cli, now)
        live = {(epoch, item["physical_key"]) for item in snapshot["sessions"]}
        for row in db.execute("SELECT * FROM runtimes WHERE ended IS NULL").fetchall():
            if (row["epoch"], row["physical_key"]) not in live:
                # 끝날 때의 브랜치(그 세션 작업 공간의 마지막으로 알던 브랜치)와 마지막 활동(마지막으로 살아 있던 관측 시각).
                branch = db.execute("SELECT w.branch FROM sessions s JOIN workspaces w ON w.id=s.workspace_id WHERE s.id=?",
                                    (row["session_id"],)).fetchone()
                db.execute("UPDATE runtimes SET state='stopped',ended=?,observed=?,branch_at_end=COALESCE(branch_at_end,?) WHERE id=?",
                           (now, now, branch["branch"] if branch else None, row["id"]))
                touch_activity(db, row["session_id"], row["observed"])
                changed(db, "runtime", row["id"])
        for item in snapshot["sessions"]:
            row = db.execute("SELECT * FROM runtimes WHERE epoch=? AND physical_key=?", (epoch, item["physical_key"])).fetchone()
            detail = encode(item)
            if not row:
                sid, rid = uid(), uid()
                wid = workspace(db, placements.get(item["physical_key"]))
                db.execute("INSERT INTO sessions(id,host,workspace_id,title,origin,created,updated,last_activity) VALUES(?,?,?,?,?,?,?,?)",
                           (sid, host, wid, unique_alias(db, _first_alias(item)), item["origin"], now, now, now))
                db.execute("INSERT INTO runtimes(id,session_id,epoch,physical_key,name,state,started,ended,observed,detail) VALUES(?,?,?,?,?,?,?,NULL,?,?)", (rid, sid, epoch, item["physical_key"], item["name"], "running", now, now, detail))
                changed(db, "session", sid)
            else:
                if row["ended"] is not None:
                    other = db.execute("SELECT 1 FROM runtimes WHERE session_id=? AND ended IS NULL AND id!=?",
                                       (row["session_id"], row["id"])).fetchone()
                    if row["dismissed_at"] is not None and not other:
                        # 사람이 「종료로 표시」했지만 사실 살아 있던 실행이 다시 보인다 — 신원 재사용이 아니라 표시를 되돌린다.
                        db.execute("UPDATE runtimes SET state='running',ended=NULL,dismissed_at=NULL,observed=? WHERE id=?", (now, row["id"]))
                        changed(db, "runtime", row["id"])
                        # 끝난 동안 다른 살아 있는 세션이 같은 별칭을 가져갔으면 번호를 붙인다(별칭은 살아 있는 세션끼리 겹치지 않는다).
                        back = db.execute("SELECT title FROM sessions WHERE id=?", (row["session_id"],)).fetchone()
                        if back and alias_key(back["title"]) in live_alias_keys(db, row["session_id"]):
                            db.execute("UPDATE sessions SET title=?,updated=?,revision=revision+1 WHERE id=?",
                                       (unique_alias(db, back["title"], row["session_id"]), now, row["session_id"]))
                            changed(db, "session", row["session_id"])
                        row = db.execute("SELECT * FROM runtimes WHERE id=?", (row["id"],)).fetchone()
                    else:
                        # Identity reuse is a conflict, not resurrection of an old grant. 그 세션 하나만 건너뛴다 —
                        # 예외로 트랜잭션 전체를 되돌리면 같은 관측의 종료 기록과 이어지는 수집·보관·대화 연결이 모두 멈췄다.
                        logger.warning("catalog runtime identity conflict: runtime=%s", row["id"])
                        continue
                rid = row["id"]
                # tmux 이름(ID)이 바뀌어도(사람이 터미널에서 `rename-session`) 별칭은 그대로다 — 별칭은 ID를 따라가지 않는다.
                if detail != row["detail"] or row["state"] != "running":
                    changed(db, "runtime", rid)
                # `observed` is a liveness stamp nobody compares; refresh it only with a real change or once a minute.
                # An unconditional UPDATE here committed (and checkpointed the WAL) on every 5s reconcile.
                if detail != row["detail"] or row["state"] != "running" or row["name"] != item["name"] or now - row["observed"] >= 60:
                    db.execute("UPDATE runtimes SET name=?,state='running',observed=?,detail=? WHERE id=?", (item["name"], now, detail, rid))
            for pane in item["panes"]:
                key = f"{pane['pane_id']}:{pane['pid'] if pane['pid'] is not None else 'dead'}"
                encoded = encode(pane)
                if row and db.execute("SELECT 1 FROM pane_executions WHERE runtime_id=? AND physical_key=? AND detail=?", (rid, key, encoded)).fetchone():
                    continue
                db.execute("INSERT INTO pane_executions VALUES(?,?,?,?) ON CONFLICT(runtime_id,physical_key) DO UPDATE SET detail=excluded.detail",
                           (uid(), rid, key, encoded))
    return snapshot


def resolve_runtime(sid):
    with database() as db:
        row = db.execute("SELECT * FROM runtimes WHERE session_id=? AND ended IS NULL", (sid,)).fetchone()
        if not row:
            raise Refused("runtime_not_running")
        value = dict(row)
    current = observe()
    if not current["complete"] or current["epoch"] != value["epoch"]:
        raise Refused("identity_unverified")
    matching = next((x for x in current["sessions"] if x["physical_key"] == value["physical_key"]), None)
    if not matching:
        raise Refused("runtime_changed")
    return value, matching


def reconcile(snapshot=None):
    import store_lock
    from .db import directory
    with store_lock.exclusive(directory() / 'lifecycle.lock'):
        observed_here = snapshot is None
        result = _reconcile(snapshot)
        if result.get("complete"):
            _migrate_aliases_once()
            if observed_here:
                # 넘겨받은 관측(시험·다른 호출자)으로 실제 tmux를 건드리지 않는다 — 직접 관측한 세션에만.
                _sync_tmux_aliases(result)
        return result


def _first_alias(item):
    """세션이 기록에 처음 올라갈 때의 별칭 기준. 만든 경로가 남긴 요청(사용자가 친 이름·저장소 이름·위임 작업 제목)이 먼저,
    없으면 사람이 읽을 수 있는 옛 이름(ID 모양이 아니면) 그대로, 그것도 아니면 시작 폴더의 기준 이름."""
    import session_names
    requested = session_names.take_alias_request(item["name"])
    if requested:
        return requested
    if not session_names.is_id(item["name"]):
        return item["name"]
    return session_names.base_for(item.get("cwd"))


def _sync_tmux_aliases(snapshot):
    """살아 있는 세션의 tmux 옵션 `@fsh_alias`를 기록의 별칭과 맞춘다 — 터미널 창 제목(`set-titles-string`)이 이 값을 쓴다.
    tmux 정체성 id(`$3`)로 가리킨다(이름 앞부분 일치로 다른 세션을 건드리지 않게). 실패해도 다음 관측에서 다시 한다."""
    keys = {item["physical_key"]: item for item in snapshot.get("sessions", [])}
    if not keys:
        return
    from .db import homes
    try:
        known = homes(list(keys))
    except Exception:  # noqa: BLE001 — 기록을 못 읽으면 이번에는 건너뛴다
        return
    for key, info in known.items():
        item = keys.get(key)
        title = info.get("title") or ""
        if item and title and item.get("tmux_id") and item.get("tmux_alias") != title:
            tmux_runner.set_option(item["tmux_id"], "@fsh_alias", title)


_alias_migrated = False


def _migrate_aliases_once():
    """한 번만(완전한 관측 뒤): 살아 있는 세션의 별칭 겹침을 정리한다. 사람이 붙인 별칭이 자동 별칭보다, 같으면 먼저 만든 쪽이
    이름을 지키고 나머지에 번호를 붙인다. 바꾸기 전 값은 기록 폴더의 JSON에 남긴다(되돌릴 때 쓴다)."""
    global _alias_migrated
    if _alias_migrated:
        return
    import json
    from .db import directory
    with database(write=True) as db:
        if setting(db, "alias_migration_v1"):
            _alias_migrated = True
            return
        rows = db.execute("SELECT s.id,s.title,s.name_source,s.created FROM sessions s WHERE s.deleted IS NULL"
                          " AND EXISTS(SELECT 1 FROM runtimes r WHERE r.session_id=s.id AND r.ended IS NULL)"
                          " ORDER BY (s.name_source='human') DESC, s.created, s.id").fetchall()
        seen, changes, now = set(), [], time.time()
        for r in rows:
            key = alias_key(r["title"])
            if key not in seen:
                seen.add(key)
                continue
            new = unique_alias(db, r["title"], r["id"])
            db.execute("UPDATE sessions SET title=?,updated=?,revision=revision+1 WHERE id=?", (new, now, r["id"]))
            changed(db, "session", r["id"])
            seen.add(alias_key(new))
            changes.append({"session_id": r["id"], "before": r["title"], "after": new})
        if changes:
            try:
                path = directory() / f"alias-migration-{int(now)}.json"
                path.write_text(json.dumps(changes, ensure_ascii=False, indent=1))
                os.chmod(path, 0o600)
            except OSError:
                logger.warning("alias migration record not written")
            logger.info("세션 별칭 겹침 %d건을 번호로 정리했다", len(changes))
        set_setting(db, "alias_migration_v1", now)
    _alias_migrated = True


def fold_worktree_workspaces(db) -> int:
    """예전에 워크트리마다 만들어 둔 작업 공간 행(kind='worktree')을 없앤다. 그 행을 가리키던 세션·대화는 같은 저장소의
    본 체크아웃 행으로 옮기고, 본 체크아웃 행이 없으면 그 행 하나를 본 체크아웃으로 바꿔 쓴다. 대화·세션은 지우지 않는다.
    멱등이다(남은 worktree 행이 없으면 아무것도 안 한다)."""
    rows = db.execute("SELECT w.id,w.project_id,p.path AS ppath FROM workspaces w JOIN projects p ON p.id=w.project_id"
                      " WHERE w.kind='worktree'").fetchall()
    for r in rows:
        keep = db.execute("SELECT id FROM workspaces WHERE project_id=? AND kind='checkout' ORDER BY rowid LIMIT 1",
                          (r["project_id"],)).fetchone()
        used = sum(db.execute(f"SELECT count(*) FROM {t} WHERE workspace_id=?", (r["id"],)).fetchone()[0]
                   for t in ("sessions", "conversations"))
        if keep:
            for t in ("sessions", "conversations"):
                db.execute(f"UPDATE {t} SET workspace_id=? WHERE workspace_id=?", (keep["id"], r["id"]))
            db.execute("DELETE FROM workspaces WHERE id=?", (r["id"],))
        elif used:
            try:
                inc = str(Path(r["ppath"]).stat().st_ino)
            except OSError:
                continue                       # 본 폴더를 못 읽으면 건드리지 않는다(다음에 다시)
            db.execute("UPDATE workspaces SET kind='checkout',path=?,incarnation=? WHERE id=?", (r["ppath"], inc, r["id"]))
        else:
            db.execute("DELETE FROM workspaces WHERE id=?", (r["id"],))
    return len(rows)


def discover_projects():
    """Retain discovered workspaces even when no terminal is running there."""
    import worktree
    items = worktree.list_worktrees_or_empty()
    placements = []
    deadline = time.monotonic() + 5
    for item in items[:500]:
        if item.get('path') and item.get('isMain'):      # 링크드 워크트리는 기록하지 않는다(저장소의 본 체크아웃만)
            placements.append((inspect_workspace(item['path']),item.get('branch')))
        if time.monotonic() >= deadline:
            break
    with database(write=True) as db:
        fold_worktree_workspaces(db)
        for placement, branch in placements:
            wid = workspace(db, placement)
            if wid:
                db.execute('UPDATE workspaces SET branch=?,available=1 WHERE id=?', (branch, wid))
