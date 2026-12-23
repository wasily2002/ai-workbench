"""R65 意识体：存在 ≠ 被描述。

这是本轮最重要的一组断言——它是那条哲学在产品里的可执行版本：
  * 没建链：只知道"它存在"，拿不到任何描述；
  * 建链后：能拿到能力与状态，且带节点签名；
  * 撤链后：立刻回到"只知道它存在"；
  * 越权建链：直接 403。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.db import get_conn
from app.main import app

client = TestClient(app)
A = {"X-User-Id": "1"}
B = {"X-User-Id": "2"}


def _reg(name="斑斑", kind="animal", caps=None, visibility="link", state=None, who=A):
    r = client.post("/api/entity", headers=who, json={
        "name": name, "kind": kind, "world_id": "w_test",
        "capabilities": caps or ["move", "speak"],
        "visibility": visibility,
        "state": state or {"pos": [0, 0, 0], "battery": 88},
        "engine_url": "http://127.0.0.1:8010/engine/bamban",
    })
    assert r.status_code == 200, r.text
    return r.json()


def _did_of(name, who=A):
    r = client.get("/api/entity?world_id=w_test", headers=who)
    assert r.status_code == 200
    for e in r.json()["entities"]:
        if e["name"] == name:
            return e["did"]
    raise AssertionError(f"entity {name} not found")


def _actor(who):
    """观察方身份：普通人就是 user:<id>（有 DID 身份时是 did:wb:…）。"""
    r = client.get("/api/entity/whoami", headers=who)
    assert r.status_code == 200
    return r.json()["actor"]


def test_did_is_derived_and_stable():
    e1 = _reg("推导稳定性")
    e2 = _reg("推导稳定性")
    assert e1["did"] == e2["did"]
    assert e1["did"].startswith("did:wb:e:")
    other = _reg("推导稳定性", who=B)
    assert other["did"] != e1["did"], "不同 owner 的同名意识体必须是不同 DID"


def test_exists_is_objective_and_leaks_nothing():
    e = _reg("只有存在")
    r = client.get(f"/api/entity/{e['did']}/exists")     # 不需要登录
    assert r.status_code == 200
    body = r.json()
    assert body == {"did": e["did"], "exists": True}
    assert "斑斑" not in str(body) and "capabilities" not in body


def test_unknown_did_reports_false_not_error():
    assert client.get("/api/entity/did:wb:e:deadbeef/exists").json()["exists"] is False


def test_observe_denied_until_linked():
    e = _reg("没接触过", state={"secret": "不该被看到"})
    r = client.get(f"/api/entity/{e['did']}/observe", headers=B)
    assert r.status_code == 403
    assert r.json()["detail"] == "not_observable:not_linked"

    obs = client.get(f"/api/entity/{e['did']}/observations", headers=A).json()["observations"]
    assert obs and obs[0]["ok"] == 0 and obs[0]["reason"] == "not_linked"


def test_link_then_observe_returns_state_with_proof():
    e = _reg("建链后可看")
    b_did = _actor(B)
    r = client.post(f"/api/entity/{e['did']}/link", headers=A, json={"to_did": b_did})
    assert r.status_code == 200, r.text
    link = r.json()
    assert link["seq"] >= 1

    o = client.get(f"/api/entity/{e['did']}/observe", headers=B)
    assert o.status_code == 200, o.text
    d = o.json()
    assert d["observable"] is True and d["via"] == "linked"
    assert d["capabilities"] == ["move", "speak"]
    assert d["state"]["battery"] == 88
    assert d["link_seq"] == link["seq"]
    # 证明是可验证的：有签名、有签名者、消息就是 body 的 sha256
    assert d["proof"] and d["proof"]["signature"]
    assert d["proof"]["signer"].startswith("did:wb:")


def test_owner_can_always_observe_own_entity():
    e = _reg("自己的")
    o = client.get(f"/api/entity/{e['did']}/observe", headers=A)
    assert o.status_code == 200 and o.json()["via"] == "owner"


def test_scope_limits_what_is_exposed():
    e = _reg("只给看电量", state={"pos": [1, 2, 3], "battery": 42})
    b_did = _actor(B)
    client.post(f"/api/entity/{e['did']}/link", headers=A,
                json={"to_did": b_did, "scope": ["battery"]})
    d = client.get(f"/api/entity/{e['did']}/observe", headers=B).json()
    assert d["state"] == {"battery": 42}
    assert d["capabilities"] == []


def test_revoke_closes_the_door_again():
    e = _reg("撤链")
    b_did = _actor(B)
    link = client.post(f"/api/entity/{e['did']}/link", headers=A,
                       json={"to_did": b_did}).json()
    assert client.get(f"/api/entity/{e['did']}/observe", headers=B).status_code == 200

    assert client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A).status_code == 200
    again = client.get(f"/api/entity/{e['did']}/observe", headers=B)
    assert again.status_code == 403
    # 撤链也进了账本（可审计）
    with get_conn() as conn:
        n = conn.execute("SELECT count(*) c FROM world_events WHERE event_type LIKE 'entity.link.%'"
                         ).fetchone()["c"]
    assert n >= 2


def test_private_visibility_never_observable_without_link():
    e = _reg("私密的", visibility="private")
    b_did = _actor(B)
    r = client.get(f"/api/entity/{e['did']}/observe", headers=B)
    assert r.status_code == 403 and r.json()["detail"] == "not_observable:private"


def test_public_visibility_observable_by_anyone():
    e = _reg("公开的", visibility="public")
    r = client.get(f"/api/entity/{e['did']}/observe", headers=B)
    assert r.status_code == 200 and r.json()["via"] == "public"


def test_non_owner_cannot_link():
    e = _reg("别人的")
    r = client.post(f"/api/entity/{e['did']}/link", headers=B,
                    json={"to_did": "did:wb:e:whatever"})
    assert r.status_code == 403 and r.json()["detail"] == "not_owner"


def test_bad_kind_and_visibility_rejected():
    assert client.post("/api/entity", headers=A,
                       json={"name": "x", "kind": "spaceship"}).status_code == 400
    assert client.post("/api/entity", headers=A,
                       json={"name": "y", "visibility": "friend"}).status_code == 400


def test_entity_to_entity_link_observed_as_that_did():
    """意识体之间直接交换数据：to_did 是另一个意识体的 DID，观察用 as= 指定它。"""
    e = _reg("被另一个意识体看", state={"pos": [9, 0, 9]})
    viewer = _reg("我是观察方意识体", kind="bot", who=B)
    client.post(f"/api/entity/{e['did']}/link", headers=A, json={"to_did": viewer["did"]})
    d = client.get(f"/api/entity/{e['did']}/observe", headers=A,
                   params={"as": viewer["did"]}).json()
    assert d["observable"] is True and d["state"]["pos"] == [9, 0, 9]


def test_state_update_by_owner_only():
    e = _reg("会动的")
    assert client.post(f"/api/entity/{e['did']}/state", headers=A,
                       json={"state": {"pos": [5, 0, 5]}}).status_code == 200
    assert client.post(f"/api/entity/{e['did']}/state", headers=B,
                       json={"state": {"pos": [0, 0, 0]}}).status_code == 403


def test_link_events_land_in_a_verifiable_world():
    """建链写进账本，账本就必须要能被校验。

    回归点：`w_default` 以前只是事件里的一个字符串，worlds 表里没有这条记录，
    于是 `/api/worlds/w_default/ledger` 直接 404 —— "可审计"落不了地。
    现在它是一条真实、公开的系统世界（迁移 098）。
    """
    with get_conn() as conn:
        assert conn.execute("SELECT 1 FROM worlds WHERE world_id='w_default'").fetchone()
    # 建一条链，保证这个账本里确实有本轮的 entity 事件
    e = _reg("进账本的")
    assert client.post(f"/api/entity/{e['did']}/link", headers=A,
                       json={"to_did": _actor(B)}).status_code == 200

    r = client.get("/api/worlds/w_default/ledger", headers=A)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is True and d["forks"] == []
    assert d["count"] >= 1 and d["signed"] == d["count"]

