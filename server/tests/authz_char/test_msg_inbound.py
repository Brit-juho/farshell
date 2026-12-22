"""받는 쪽 메시지 정책(`authz/inbound.py`) — `VT_AUTHZ_ENFORCE=msg` 에서 관계도 승인도 없는 세션이 보낸 메시지.

  - auto: 받는 쪽이 권한 확인을 하는 세션이면 받고(보낸 쪽이 건너뛰는 세션이면 보류), 건너뛰는 세션이면 보류(둘 다 건너뛰면 받음),
    모르면 보류.
  - accept / hold / refuse 는 세션마다 사람이 정한다(사람 전용 API, 감사 먼저).
  - 보류한 메시지는 사람이 결정할 때 큐로 가거나 버려진다. 「전달」(once)은 grant 를 만들지 않는다.
  - 큐 재판정은 사람이 꺼낸 메시지를 그 결정으로 통과시키고, 정책으로 받은 메시지는 정책이 거부로 바뀌면 막는다.
"""

from __future__ import annotations

import time

import pytest

from authz_harness import MACHINE, Case
from test_msg_enforce import hdrs, human_json, raw_send, stored_messages


@pytest.fixture(autouse=True)
def _enforce(monkeypatch):
    monkeypatch.setenv("VT_AUTHZ_ENFORCE", "msg")


@pytest.fixture
def modes(monkeypatch):
    """세션 이름 → 훅이 알려 준 권한 모드(없으면 모름)."""
    import agent_status
    table: dict = {}
    monkeypatch.setattr(agent_status, "permission_mode_for_session", lambda name, host="local": table.get(name))
    return table


def key(s) -> str:
    return f"{s.sid}:{s.created}"


def set_policy(world, session: str, policy: str):
    return human_json(world, "PUT", "/api/authz/inbound", {"session": session, "policy": policy})


# --- auto ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("recv, sender, expect", [
    ("default", "default", 200),             # 둘 다 권한 확인 → 받음
    ("acceptEdits", None, 200),              # 받는 쪽이 확인하면 보낸 쪽을 몰라도 받음(Claude Code 와 같다)
    ("default", "bypassPermissions", 202),   # 건너뛰는 세션이 보낸 것은 보류
    ("bypassPermissions", "default", 202),   # 건너뛰는 세션은 보류
    ("bypassPermissions", "bypassPermissions", 200),
    (None, "default", 202),                  # 받는 쪽을 모르면 보류
    ("somethingNew", "default", 202),        # 모르는 모드 = 모름
])
def test_auto_follows_permission_classes(world, modes, recv, sender, expect):
    import queue_store
    if recv:
        modes["target"] = recv
    if sender:
        modes["agent-a"] = sender
    status, body = raw_send(world, "agent-a", "target", "hello")
    assert status == expect
    if expect == 200:
        assert body["status"] == "queued" and len(queue_store.list_items()) == 1
    else:
        assert body["state"] == "held" and queue_store.list_items() == []


# --- 정책 ----------------------------------------------------------------------------------------


def test_policies_override_auto(world, modes):
    import queue_store
    modes["target"] = "default"
    modes["agent-a"] = "default"
    assert set_policy(world, "target", "hold")[0] == 200
    assert raw_send(world, "agent-a", "target")[1]["state"] == "held"
    assert set_policy(world, "target", "refuse")[0] == 200
    status, body = raw_send(world, "agent-a", "target", "nope")
    assert status == 403 and body["error"] == "inbound_refused"
    assert [m["text"] for m in stored_messages()] == ["hi"]          # 거부는 맡지도 않는다(앞의 보류 한 건만)
    modes.clear()                                                     # 받는 쪽을 몰라도
    assert set_policy(world, "target", "accept")[0] == 200
    status, body = raw_send(world, "agent-a", "target")
    assert status == 200 and len(queue_store.list_items()) == 1
    # 관계(위임)는 정책과 무관하게 받는다
    set_policy(world, "child-b", "refuse")
    assert raw_send(world, "agent-a", "child-b")[0] == 200


def test_policy_api_is_human_only_and_audited(world):
    from authz import audit, store
    path = "/api/authz/inbound"
    for method, body in (("PUT", {"session": "target", "policy": "accept"}), ("GET", None)):
        r = world.run(Case(id="adhoc", group="adhoc", caller="none", method=method, route=path,
                           path=path + ("?session=target" if method == "GET" else ""), body=body,
                           headers=hdrs(world, "agent-a")))
        assert r["status"] == 403
    st, got = human_json(world, "GET", "/api/authz/inbound?session=target")
    assert st == 200 and got["policy"] == "auto" and got["effective"] == "hold" and got["why"] == "receiver_unknown"
    assert got["enforced"] is True
    st, put = set_policy(world, "target", "accept")
    assert st == 200 and put["previous"] == "auto" and put["policy"] == "accept"
    assert store._read("inbound")[0]["items"][key(world.target)]["policy"] == "accept"
    assert set_policy(world, "target", "sometimes")[0] == 400
    assert set_policy(world, "nope", "hold")[0] == 404
    set_policy(world, "target", "auto")                               # auto 는 항목을 지운다
    assert key(world.target) not in store._read("inbound")[0]["items"]
    lines = [r for r in audit.read_merged(100, "msg.inbound")]
    assert {r["reason"] for r in lines} >= {"auto->accept", "accept->auto"}
    assert audit.verify()[0]


def test_policy_is_forgotten_when_the_session_goes(world):
    from authz import inbound, store
    set_policy(world, "target", "refuse")
    inbound.purge({key(world.agent_a)})
    assert store._read("inbound")[0]["items"] == {}


def test_policy_is_not_kept_across_a_new_session_with_the_same_name(world, modes):
    modes["agent-a"] = "default"
    set_policy(world, "target", "refuse")
    world.tmux.add("target", 4343)                                   # 같은 이름의 새 세션 — key 가 다르다
    modes["target"] = "default"
    assert raw_send(world, "agent-a", "target")[0] == 200


# --- 보류 → 결정 ------------------------------------------------------------------------------------


def test_once_delivers_held_messages_without_a_grant(world):
    import queue_store
    _, first = raw_send(world, "agent-a", "target", "one")
    raw_send(world, "agent-a", "target", "two")
    st, pend = human_json(world, "GET", "/api/authz/approvals")
    req = next(a for a in pend["approvals"] if a["kind"] == "msg")
    assert req["heldCount"] == 2 and [h["text"] for h in req["held"]] == ["one", "two"]
    st, dec = human_json(world, "POST", f"/api/authz/approvals/{first['requestId']}/decision", {"choice": "once"})
    assert st == 200 and dec["state"] == "allowed" and dec["grant"] is None and dec["released"] == 2
    assert [m["status"] for m in stored_messages()] == ["queued", "queued"] and len(queue_store.list_items()) == 2
    st, gl = human_json(world, "GET", "/api/authz/grants?kind=msg")
    assert gl["grants"] == []
    # grant 가 없으니 다음 메시지는 다시 맡아 둔다(새 요청)
    _, again = raw_send(world, "agent-a", "target", "three")
    assert again["state"] == "held" and again["requestId"] != first["requestId"]
    # 같은 결정의 재전송은 두 번 넣지 않는다
    st, rep = human_json(world, "POST", f"/api/authz/approvals/{first['requestId']}/decision", {"choice": "once"})
    assert st == 200 and rep.get("replayed") and len(queue_store.list_items()) == 2


def test_session_choice_makes_a_grant_and_delivers(world):
    import queue_store
    _, first = raw_send(world, "agent-a", "target", "one")
    st, dec = human_json(world, "POST", f"/api/authz/approvals/{first['requestId']}/decision", {"choice": "session"})
    assert st == 200 and dec["grantId"].startswith("gm-") and dec["released"] == 1
    assert raw_send(world, "agent-a", "target", "two")[0] == 200
    assert len(queue_store.list_items()) == 2
    # 「공유 및 권한」의 세션 필터: 받는 세션과 보내는 세션 모두에서 보인다
    for name in ("target", "agent-a"):
        st, gl = human_json(world, "GET", f"/api/authz/grants?session={name}")
        assert [g["id"] for g in gl["grants"]] == [dec["grantId"]]
    st, gl = human_json(world, "GET", "/api/authz/grants?session=other")
    assert gl["grants"] == []


def test_deny_drops_held_messages(world):
    import queue_store
    _, first = raw_send(world, "agent-a", "target", "one")
    st, dec = human_json(world, "POST", f"/api/authz/approvals/{first['requestId']}/decision", {"choice": "deny"})
    assert st == 200 and dec["state"] == "denied" and dec["dropped"] == 1
    assert [(m["status"], m["reason"]) for m in stored_messages()] == [("dropped", "사람이 거부")]
    assert queue_store.list_items() == []


def test_held_cap_drops_the_oldest(world, monkeypatch):
    from authz import msg_svc
    monkeypatch.setattr(msg_svc, "MAX_HELD_PER_REQUEST", 2)
    for t in ("one", "two", "three"):
        raw_send(world, "agent-a", "target", t)
    assert [(m["text"], m["status"]) for m in stored_messages()] == [("one", "dropped"), ("two", "held"), ("three", "held")]


def test_held_messages_expire(world, monkeypatch):
    import agent_msg
    raw_send(world, "agent-a", "target", "old")
    real = time.time
    monkeypatch.setattr(agent_msg.time, "time", lambda: real() + agent_msg.HELD_TTL + 5)
    assert [(m["status"], m["reason"]) for m in stored_messages()] == [("expired", "보류 시간 초과")]
    # 받는 세션이 사라져도 만료
    monkeypatch.setattr(agent_msg.time, "time", real)
    raw_send(world, "agent-a", "other", "gone")
    assert agent_msg.expire_held({key(world.agent_a)}) == 1


def test_trim_never_pushes_out_held_messages(world, monkeypatch):
    import agent_msg
    monkeypatch.setattr(agent_msg, "MAX_KEEP", 3)
    raw_send(world, "agent-a", "target", "held-one")
    for i in range(5):
        raw_send(world, "agent-a", "child-b", f"n{i}")               # 위임 자식 — 바로 큐로
    texts = [m["text"] for m in stored_messages()]
    assert texts == ["held-one", "n3", "n4"]                          # 상한 3건 안에서 오래된 일반 기록만 밀린다


# --- 큐 재판정 -------------------------------------------------------------------------------------


def _item_for(mid):
    import queue_store
    return next(x for x in queue_store.list_items() if (x.get("source") or {}).get("agentMsg") == mid)


def test_recheck_trusts_the_human_release_not_the_policy(world):
    from authz import msg_svc
    _, first = raw_send(world, "agent-a", "target", "one")
    human_json(world, "POST", f"/api/authz/approvals/{first['requestId']}/decision", {"choice": "once"})
    set_policy(world, "target", "refuse")
    item = _item_for(first["id"])
    assert item["source"]["authz"]["released"]
    assert msg_svc.recheck_queued(item["source"], item["id"]) is None
    # 위조한 단서(다른 요청 id)는 통하지 않는다
    forged = {**item["source"], "authz": {**item["source"]["authz"], "released": "ms-forged"}}
    assert msg_svc.recheck_queued(forged, item["id"]) == "inbound_refuse"


def test_recheck_blocks_policy_accepted_messages_after_refuse(world, modes):
    from authz import msg_svc
    modes.update({"target": "default", "agent-a": "default"})
    _, body = raw_send(world, "agent-a", "target", "one")
    item = _item_for(body["id"])
    assert msg_svc.recheck_queued(item["source"], item["id"]) is None
    set_policy(world, "target", "refuse")
    assert msg_svc.recheck_queued(item["source"], item["id"]) == "inbound_refuse"


def test_flag_off_keeps_old_behavior(world, monkeypatch):
    monkeypatch.setenv("VT_AUTHZ_ENFORCE", "")
    from starlette.testclient import TestClient
    import main
    world.set_mode("password")
    c = TestClient(main.app, raise_server_exceptions=False)
    r = c.post("/api/agent/message", json={"to": "local/target", "text": "x", "pane": world.agent_a.pane},
               headers={"Authorization": f"Bearer {MACHINE}"})
    assert r.status_code == 200 and r.json()["status"] == "queued"



def test_mcp_send_message_says_held_and_do_not_resend(monkeypatch):
    import mcp_farshell as m
    monkeypatch.setattr(m, "_api", lambda method, path, body=None, headers=None: (
        202, {"ok": True, "state": "held", "id": "abcdef123456", "conv": "abcdef123456", "requestId": "ms-x"}))
    text, err = m.tool_send_message({"to": "target", "text": "hi"})
    assert err is False and "맡김" in text and "다시 보내지 마세요" in text and "abcdef123456" in text
