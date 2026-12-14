"""체크포인트 정리(`checkpoints.gc`) — 세션당 최근 N개·기한·복원 안전판 기한·총량 상한, 다른 작업 폴더의 ref는 건드리지 않는다.

시계는 `now=`로 주입한다(실제 커밋 시각을 그대로 두고 "미래의 지금"에서 본다). git 객체는 건드리지 않는다(gc/prune 안 부름).
"""
import os
import subprocess
import time

import pytest

import checkpoints
from test_checkpoints_capture import g, repo, cap, SESS  # noqa: F401  (fixture·헬퍼 재사용)

DAY = 86400


def make(repo, n, sess=SESS, kind="turn-end", first_kind="baseline"):
    out = []
    for i in range(n):
        (repo / "f.txt").write_text(f"{sess}-{i}-{time.time_ns()}")
        r = checkpoints.capture(repo, kind=first_kind if i == 0 else kind, sess_key=sess, agent="claude", turn=i)
        assert r["status"] == "ok", r
        out.append(r)
    return out


def refs(repo):
    return [e["id"] for e in checkpoints.list_refs(repo)]


def test_keeps_baseline_plus_last_n_turns(repo, monkeypatch):
    monkeypatch.setenv("VT_CKPT_KEEP_TURNS", "3")
    made = make(repo, 8)                                  # baseline + 7 턴
    res = checkpoints.gc(repo)
    assert res == {"deleted": 4, "kept": 4}
    assert refs(repo) == [made[0]["id"]] + [m["id"] for m in made[-3:]]


def test_nothing_to_delete_is_a_noop(repo):
    make(repo, 3)
    assert checkpoints.gc(repo) == {"deleted": 0, "kept": 3}


def test_idle_session_removed_as_a_whole_after_keep_days(repo, monkeypatch):
    monkeypatch.setenv("VT_CKPT_KEEP_DAYS", "14")
    a = make(repo, 3, sess="a" * 16)
    time.sleep(2.1)                                        # committerdate는 초 단위 — b가 확실히 더 새롭게
    b = make(repo, 2, sess="b" * 16)
    es = checkpoints.list_refs(repo)
    a_last = max(e["created"] for e in es if e["sess"] == "a" * 16)
    assert checkpoints.gc(repo, now=a_last + 14 * DAY - 1)["deleted"] == 0      # 14일이 안 지났다
    res = checkpoints.gc(repo, now=a_last + 14 * DAY + 1)                      # a만 14일을 넘겼다(b는 2초 이상 새롭다)
    assert res == {"deleted": 3, "kept": 2}
    assert refs(repo) == [m["id"] for m in b]


def test_restore_safety_refs_expire_after_seven_days(repo):
    (repo / "n.txt").write_text("1")
    r = checkpoints.capture(repo, kind="pre-restore")
    keep = make(repo, 2)
    created = [e for e in checkpoints.list_refs(repo) if e["restore"]][0]["created"]
    assert checkpoints.gc(repo, now=created + 7 * DAY - 1)["deleted"] == 0
    assert checkpoints.gc(repo, now=created + 7 * DAY + 1) == {"deleted": 1, "kept": 2}
    assert r["id"] not in refs(repo) and all(m["id"] in refs(repo) for m in keep)


def test_total_cap_removes_oldest_first(repo, monkeypatch):
    monkeypatch.setenv("VT_CKPT_MAX_REFS", "10")
    monkeypatch.setenv("VT_CKPT_KEEP_TURNS", "1000")
    a = make(repo, 8, sess="a" * 16)
    time.sleep(1.1)                                        # committerdate는 초 단위 — b가 확실히 더 새롭게
    b = make(repo, 8, sess="b" * 16)
    res = checkpoints.gc(repo)
    assert res == {"deleted": 6, "kept": 10}
    left = set(refs(repo))
    assert all(m["id"] in left for m in b)                 # 새 세션은 그대로
    assert sum(1 for m in a if m["id"] in left) == 2       # 오래된 세션에서 6개가 빠졌다


def test_other_worktrees_refs_untouched(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("VT_CKPT_KEEP_TURNS", "1")
    wt = tmp_path / "wt"
    g(repo, "worktree", "add", "-q", "-b", "feat", str(wt))
    make(repo, 4)
    (wt / "w.txt").write_text("w")
    other = checkpoints.capture(wt, kind="turn-end", sess_key=SESS)
    assert other["status"] == "ok"
    checkpoints.gc(repo)
    assert [e["id"] for e in checkpoints.list_refs(wt)] == [other["id"]]      # 다른 작업 폴더의 ref는 그대로
    assert len(checkpoints.list_refs(repo)) == 2                              # baseline + 최근 1


def test_foreign_refs_and_objects_are_left_alone(repo, monkeypatch):
    monkeypatch.setenv("VT_CKPT_KEEP_TURNS", "1")
    made = make(repo, 3)
    wt12 = made[0]["ref"].split("/")[4]
    plain = g(repo, "commit-tree", g(repo, "write-tree").strip(), "-m", "not ours").strip()
    g(repo, "update-ref", f"refs/fsh/ckpt/v1/{wt12}/{'f' * 16}/000001", plain)
    g(repo, "update-ref", "refs/heads/keepme", plain)
    checkpoints.gc(repo)
    assert g(repo, "rev-parse", f"refs/fsh/ckpt/v1/{wt12}/{'f' * 16}/000001").strip() == plain
    assert g(repo, "rev-parse", "refs/heads/keepme").strip() == plain
    assert g(repo, "cat-file", "-t", made[1]["commit"]).strip() == "commit"     # 지운 ref의 객체는 남는다(gc/prune 안 함)


def test_not_a_repo_returns_zero(tmp_path):
    assert checkpoints.gc(tmp_path) == {"deleted": 0, "kept": 0}


# --- 저장소 전체 정리(`gc_repo`) — 캡처가 더는 안 오는 곳(지운 worktree·끈 저장소)에도 기한 규칙을 적용한다 ---------------


def key_of(repo):
    return checkpoints.repo_key(repo)["key"]


def all_refs(repo):
    return g(repo, "for-each-ref", "--format=%(refname)", "refs/fsh/").split()


def test_gc_repo_expires_refs_of_a_deleted_worktree_by_the_age_rule(repo, tmp_path):
    wt = tmp_path / "wt"
    g(repo, "worktree", "add", "-q", "-b", "feat", str(wt))
    (wt / "w.txt").write_text("w")
    gone = checkpoints.capture(wt, kind="turn-end", sess_key=SESS)
    assert gone["status"] == "ok"
    g(repo, "worktree", "remove", "--force", str(wt))       # 작업 폴더를 지웠다 → 이 ref는 화면에서 다시 볼 길도, 캡처가 올 일도 없다
    created = int(g(repo, "log", "-1", "--format=%ct", gone["commit"]).strip())
    key = key_of(repo)
    # 즉시 지우지 않는다(잠깐 안 보이는 경로를 지워진 것으로 오판해도 잃지 않게) — 같은 기한 규칙(14일)
    assert checkpoints.gc_repo(key, now=created + 14 * DAY - 1) == {"deleted": 0, "kept": 1, "busy": 0, "gone": False}
    assert gone["ref"] in all_refs(repo)
    assert checkpoints.gc_repo(key, now=created + 14 * DAY + 1) == {"deleted": 1, "kept": 0, "busy": 0, "gone": False}
    assert all_refs(repo) == []


def test_gc_repo_applies_the_rules_per_worktree_and_from_a_linked_worktree_key(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("VT_CKPT_KEEP_TURNS", "1")
    wt = tmp_path / "wt"
    g(repo, "worktree", "add", "-q", "-b", "feat", str(wt))
    make(repo, 4)                                          # baseline + 3 → 2개 남아야
    for i in range(3):                                     # linked worktree: baseline + 2 → 2개 남아야
        (wt / "w.txt").write_text(f"w{i}")
        assert checkpoints.capture(wt, kind="baseline" if i == 0 else "turn-end", sess_key=SESS)["status"] == "ok"
    assert key_of(wt) == key_of(repo)
    res = checkpoints.gc_repo(key_of(wt))
    assert res["deleted"] == 3 and res["kept"] == 4 and not res.get("error")
    assert len(checkpoints.list_refs(repo)) == 2 and len(checkpoints.list_refs(wt)) == 2


def test_gc_repo_never_touches_anything_outside_its_namespace(repo, monkeypatch):
    made = make(repo, 2)
    wt12 = made[0]["ref"].split("/")[4]
    plain = g(repo, "commit-tree", g(repo, "write-tree").strip(), "-m", "not ours").strip()
    keep = [f"refs/fsh/ckpt/v1/{wt12}/{'f' * 16}/000001", f"refs/fsh/ckpt/v1/{'0' * 12}/{'e' * 16}/000001",
            "refs/fsh/other/x", "refs/heads/keepme", "refs/tags/t1"]
    for r in keep:
        g(repo, "update-ref", r, plain)
    res = checkpoints.gc_repo(key_of(repo), now=time.time() + 400 * DAY)
    assert res["deleted"] == 2 and not res.get("error")
    for r in keep:                                         # 트레일러 없는 것·이름공간 밖·브랜치·태그는 그대로
        assert g(repo, "rev-parse", r).strip() == plain
    assert g(repo, "cat-file", "-t", made[1]["commit"]).strip() == "commit"     # 객체는 남는다(gc/prune 안 함)


def test_gc_repo_does_not_delete_a_ref_that_changed_after_it_was_read(repo, monkeypatch):
    made = make(repo, 1)
    newer = g(repo, "commit-tree", g(repo, "write-tree").strip(), "-m", "x").strip()
    real = checkpoints._delete_refs

    def moved(cwd, deadline, doomed, **kw):                # 읽은 뒤 누가 같은 ref를 다른 커밋으로 바꿨다
        g(repo, "update-ref", made[0]["ref"], newer)
        return real(cwd, deadline, doomed, **kw)

    monkeypatch.setattr(checkpoints, "_delete_refs", moved)
    res = checkpoints.gc_repo(key_of(repo), now=time.time() + 400 * DAY)
    assert res.get("error") is True                        # 트랜잭션째 거절 — 다음 정리 때 다시 본다
    assert g(repo, "rev-parse", made[0]["ref"]).strip() == newer


def test_gc_repo_on_a_vanished_or_bad_key(tmp_path):
    assert checkpoints.gc_repo(str(tmp_path / "nope"))["gone"] is True
    assert checkpoints.gc_repo(str(tmp_path))["gone"] is True                    # .git이 아닌 폴더
    assert checkpoints.gc_repo("relative")["error"] is True
