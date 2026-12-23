"""意识体（entity）与「见到就存在」的观测网关（R65）。

这条模块把一句哲学变成两个接口的区别
----------------------------------
* **存在是客观的**：`exists()` 只回答"这个 did 在不在"。哪怕从没被任何人接触过，
  它也存在——这就是"我本存在"。
* **描述需要交互**：`observe()` 只有在**双方之间已经发生过一次数据交换**（entity_links
  里有一条 active 链）时才返回它的能力与状态。没有链，就只知道它存在，说不出它是什么
  ——这就是"别人看到我，需要接触"。

工程上的三条硬规则
------------------
1. 建链/撤链都写进 `world_events`（哈希链 + 节点签名），可审计、可复算；
   链号落在 `entity_links.ledger_seq`，观察方拿到 proof 时能顺着链号去核。
2. `observe` 的返回带节点签名（对 `(did, state_hash, link_seq)` 签），
   这样"这份描述确实由本节点在该链之后给出"是可验证的，不是口头承诺。
3. 每次观察（成功或被拒）都写 `entity_observations`，被拒也要留痕——
   否则"谁在未授权地试探我"永远查不出来。

边界：这是**单节点**的授权与签名；跨节点的链交换要等星球互联协议，本轮不做。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from typing import Any

from app.db import get_conn

DID_PREFIX = "did:wb:e:"
KINDS = {"person", "vehicle", "plant", "animal", "bot", "object", "place"}
VISIBILITY = {"private", "link", "public"}


class EntityError(Exception):
    """带机器可读 code 的业务异常，API 层直接映射成 HTTP。"""

    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code = code
        self.status = status


# ---------------- DID 派生 ----------------

def entity_did(owner_did: str, name: str) -> str:
    """由 owner + 名字派生 DID：同一 owner 下重名会撞，这是**故意**的。"""
    if not owner_did:
        raise EntityError("owner_did_required")
    if not (name or "").strip():
        raise EntityError("name_required")
    raw = f"{owner_did}|{name.strip()}".encode()
    return DID_PREFIX + hashlib.sha256(raw).hexdigest()[:24]


def _json(v: Any, default):
    try:
        return json.loads(v) if isinstance(v, str) and v else default
    except Exception:
        return default


def _row(r: sqlite3.Row | dict) -> dict:
    d = dict(r)
    d["capabilities"] = _json(d.get("capabilities"), [])
    d["state"] = _json(d.get("state_json"), {})
    d.pop("state_json", None)
    return d


# ---------------- 注册 / 查询 ----------------

def register(conn, owner_did: str, name: str, kind: str = "object",
             world_id: str = "w_default", capabilities: list[str] | None = None,
             visibility: str = "link", state: dict | None = None,
             engine_url: str = "", tenant_id: int | None = None) -> dict:
    kind = (kind or "object").lower()
    if kind not in KINDS:
        raise EntityError("bad_kind")
    visibility = (visibility or "link").lower()
    if visibility not in VISIBILITY:
        raise EntityError("bad_visibility")
    did = entity_did(owner_did, name)
    caps = [str(c) for c in (capabilities or [])]
    exists = conn.execute("SELECT id FROM entities WHERE did=?", (did,)).fetchone()
    if exists:
        conn.execute(
            "UPDATE entities SET kind=?, world_id=?, capabilities=?, visibility=?, state_json=?,"
            " engine_url=?, tenant_id=COALESCE(?, tenant_id), updated_at=datetime('now')"
            " WHERE did=?",
            (kind, world_id, json.dumps(caps, ensure_ascii=False), visibility,
             json.dumps(state or {}, ensure_ascii=False), engine_url, tenant_id, did))
    else:
        conn.execute(
            "INSERT INTO entities(did, owner_did, tenant_id, name, kind, world_id, capabilities,"
            " visibility, state_json, engine_url) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (did, owner_did, tenant_id, name.strip(), kind, world_id,
             json.dumps(caps, ensure_ascii=False), visibility,
             json.dumps(state or {}, ensure_ascii=False), engine_url))
    conn.commit()
    return get(conn, did)  # type: ignore[return-value]


def get(conn, did: str) -> dict | None:
    r = conn.execute("SELECT * FROM entities WHERE did=?", (did,)).fetchone()
    return _row(r) if r else None


def exists(conn, did: str) -> bool:
    """只回答"在不在"。不泄露 kind/name/owner——存在与描述是两件事。"""
    return conn.execute("SELECT 1 FROM entities WHERE did=?", (did,)).fetchone() is not None


def listing(conn, owner_did: str, world_id: str = "") -> list[dict]:
    sql = "SELECT * FROM entities WHERE owner_did=?"
    args: list[Any] = [owner_did]
    if world_id:
        sql += " AND world_id=?"
        args.append(world_id)
    sql += " ORDER BY updated_at DESC"
    return [_row(r) for r in conn.execute(sql, args).fetchall()]


def set_state(conn, did: str, owner_did: str, state: dict) -> dict:
    r = conn.execute("SELECT owner_did FROM entities WHERE did=?", (did,)).fetchone()
    if not r:
        raise EntityError("entity_not_found", 404)
    if r["owner_did"] != owner_did:
        raise EntityError("not_owner", 403)
    conn.execute("UPDATE entities SET state_json=?, updated_at=datetime('now') WHERE did=?",
                 (json.dumps(state or {}, ensure_ascii=False), did))
    conn.commit()
    return get(conn, did)  # type: ignore[return-value]


# ---------------- 建链 / 撤链 ----------------

def link(conn, from_did: str, to_did: str, actor: str, scope: list[str] | None = None,
         world_id: str = "w_default") -> dict:
    """从 from（被观察方）到 to（观察方）建一条数据交换链。只有 from 的 owner 能建。"""
    ent = get(conn, from_did)
    if not ent:
        raise EntityError("entity_not_found", 404)
    if ent["owner_did"] != actor:
        raise EntityError("not_owner", 403)
    if to_did == from_did:
        raise EntityError("cannot_link_self")
    if not to_did:
        raise EntityError("to_did_required")

    from app import ledger

    payload = {"from": from_did, "to": to_did, "scope": scope or [],
               "world_id": world_id}
    ev = ledger.append_event(conn, world_id, "entity.link.granted", payload, actor)

    cur = conn.execute(
        "SELECT * FROM entity_links WHERE from_did=? AND to_did=? AND status='active'",
        (from_did, to_did)).fetchone()
    if cur:
        conn.execute("UPDATE entity_links SET scope=?, ledger_seq=? WHERE id=?",
                     (json.dumps(scope or [], ensure_ascii=False), ev["seq"], cur["id"]))
        link_id = cur["id"]
    else:
        cur = conn.execute(
            "INSERT INTO entity_links(from_did, to_did, scope, status, ledger_seq)"
            " VALUES (?,?,?, 'active', ?)",
            (from_did, to_did, json.dumps(scope or [], ensure_ascii=False), ev["seq"]))
        link_id = cur.lastrowid
    conn.commit()
    return {"link_id": link_id, "from": from_did, "to": to_did, "seq": ev["seq"],
            "hash": ev["hash"], "signature": ev.get("signature"), "signer": ev.get("did")}


def revoke(conn, link_id: int, actor: str, world_id: str = "w_default") -> dict:
    r = conn.execute("SELECT * FROM entity_links WHERE id=?", (link_id,)).fetchone()
    if not r:
        raise EntityError("link_not_found", 404)
    ent = get(conn, r["from_did"])
    if not ent or ent["owner_did"] != actor:
        raise EntityError("not_owner", 403)
    if r["status"] == "revoked":
        raise EntityError("already_revoked", 409)
    from app import ledger
    ev = ledger.append_event(conn, world_id, "entity.link.revoked",
                             {"from": r["from_did"], "to": r["to_did"], "link_id": link_id}, actor)
    conn.execute("UPDATE entity_links SET status='revoked', revoked_at=datetime('now'),"
                 " ledger_seq=? WHERE id=?", (ev["seq"], link_id))
    conn.commit()
    return {"link_id": link_id, "status": "revoked", "seq": ev["seq"]}


def links_of(conn, from_did: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT id, from_did, to_did, scope, status, ledger_seq, created_at, revoked_at"
        " FROM entity_links WHERE from_did=? ORDER BY id DESC", (from_did,)).fetchall()]


# ---------------- R83：撤回与「活着的凭证」 ----------------

def is_live(conn, link_id, expect_did: str | None = None) -> dict:
    """这条链现在还活着吗？凭证在密码学上有效 ≠ 它还该被承认。

    `expect_did` 是防护：link_id 只在"产生它的那个节点"的库里唯一，
    别的节点的 1 号和本机的 1 号是两条毫不相干的链。给了 expect_did 就核对归属，
    对不上就报 `foreign_link_id`——**不能因为本机碰巧有个同号链被撤过，就把别人的凭证判死**。
    """
    try:
        lid = int(link_id or 0)
    except (TypeError, ValueError):
        return {"live": False, "status": "bad_link_id"}
    if not lid:
        return {"live": False, "status": "no_link"}
    r = conn.execute("SELECT from_did, status, revoked_at FROM entity_links WHERE id=?",
                     (lid,)).fetchone()
    if not r:
        return {"live": False, "status": "unknown_link"}
    if expect_did and r["from_did"] != expect_did:
        return {"live": False, "status": "foreign_link_id", "local_from_did": r["from_did"]}
    return {"live": r["status"] == "active", "status": r["status"],
            "revoked_at": r["revoked_at"]}


def revocations(conn, from_did: str | None = None, limit: int = 200,
                since_seq: int = 0) -> list[dict]:
    """可公开的撤回清单：谁撤了哪条链、什么时候、对应账本事件。

    第三方拿不到我的数据库也能核：清单条目带 `ledger_seq/hash/signature`，
    与账本对得上就说明"这条链确实被撤了"，而不是某个节点口头说说。
    `since_seq`（R84）支持增量拉取：推送没到达时，订阅方可以按账本序号补齐。
    """
    sql = ("SELECT l.id AS link_id, l.from_did, l.to_did, l.revoked_at, l.ledger_seq,"
           " e.hash AS event_hash, e.signature AS event_signature, e.did AS event_signer"
           " FROM entity_links l LEFT JOIN world_events e"
           "   ON e.world_id = (SELECT world_id FROM entities WHERE did=l.from_did)"
           "  AND e.seq = l.ledger_seq"
           " WHERE l.status='revoked'")
    args: list = []
    if from_did:
        sql += " AND l.from_did=?"
        args.append(from_did)
    if since_seq:
        sql += " AND COALESCE(l.ledger_seq,0) > ?"
        args.append(int(since_seq))
    sql += " ORDER BY l.revoked_at DESC LIMIT ?"
    args.append(int(limit))
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


# ---------------- 观察 ----------------

def observe(conn, did: str, observer_did: str, world_id: str | None = None,
            camera: dict | None = None, occluders: list[dict] | None = None,
            ttl: int = 60) -> dict:
    """观察一个意识体。两道门必须同时开。

    1. **数据准入**：没有链（且不是 public / owner）→ not_observable:*。
    2. **几何可见**（R81，仅当调用方给了 `camera`）→ not_in_view:*：视锥外、被遮挡、
       超出远平面、或目标自己没有 `pose`。给了相机就按真实米制判定，不给就退回 R65 行为
       （纯授权判定），保证旧调用方不破。
    """
    ent = get(conn, did)
    if not ent:
        _log_obs(conn, did, observer_did, None, False, "not_found")
        conn.commit()
        raise EntityError("not_found", 404)

    if ent["visibility"] == "public":
        out = _granted(conn, ent, observer_did, None, 0, "public", ttl=ttl)
    elif observer_did and observer_did == ent["owner_did"]:
        out = _granted(conn, ent, observer_did, None, 0, "owner", ttl=ttl)
    else:
        row = conn.execute(
            "SELECT * FROM entity_links WHERE from_did=? AND to_did=? AND status='active'",
            (did, observer_did or "")).fetchone()
        if not row:
            reason = "private" if ent["visibility"] == "private" else "not_linked"
            _log_obs(conn, did, observer_did, None, False, reason)
            conn.commit()
            raise EntityError(f"not_observable:{reason}", 403)
        out = _granted(conn, ent, observer_did, row["id"], int(row["ledger_seq"] or 0),
                       "linked", scope=_json(row["scope"], []), ttl=ttl)

    if camera is not None:
        from app import visibility
        occ = occluders
        if occ is None:
            occ = _world_occluders(conn, ent["world_id"], exclude={did})
        geo = visibility.check(camera, ent["state"], occ)
        out["geo"] = geo
        if not geo["visible"]:
            _log_obs(conn, did, observer_did, None, False, f"not_in_view:{geo['reason']}")
            conn.commit()
            raise EntityError(f"not_in_view:{geo['reason']}", 403)
    return out


def _world_occluders(conn, world_id: str, exclude: set[str] | None = None) -> list[dict]:
    """同世界里有 `pose`/`size` 的实体，作为遮挡候选。缺 pose 的自然被 `box_from` 跳过。"""
    ex = exclude or set()
    rows = conn.execute(
        "SELECT did, state_json FROM entities WHERE world_id=?", (world_id,)).fetchall()
    out = []
    for r in rows:
        if r["did"] in ex:
            continue
        st = _json(r["state_json"], {})
        if isinstance(st, dict) and st.get("pose"):
            out.append(st)
    return out



def _granted(conn, ent: dict, observer_did: str, link_id, link_seq: int, via: str,
             scope: list[str] | None = None, ttl: int = 60) -> dict:
    """发一份"描述"。带节点签名与有效期：证明这份描述是本节点在这条链之后、这段时间内给出的。

    `expires_at` 是 R81 加的：没有时效的凭证一旦被转发，就等于永久授权。
    """
    state = dict(ent["state"] or {})
    caps = list(ent["capabilities"] or [])
    if scope:
        # 只泄露被授权的字段/能力；未在 scope 里的一律不出现
        state = {k: v for k, v in state.items() if k in scope}
        caps = [c for c in caps if c in scope]

    issued_at = int(time.time())
    expires_at = issued_at + max(int(ttl or 60), 1)
    body = {"did": ent["did"], "kind": ent["kind"], "capabilities": caps, "state": state,
            "link_id": link_id, "link_seq": link_seq, "via": via, "world_id": ent["world_id"],
            "issued_at": issued_at, "expires_at": expires_at}
    proof = _sign_body(body)
    _log_obs(conn, ent["did"], observer_did, link_id, True, via)
    conn.commit()
    return {**body, "proof": proof, "observable": True, "engine_url": ent.get("engine_url")}


def _digest(body: dict) -> str:
    payload = json.dumps(body, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def _sign_body(body: dict, with_jwk: bool = True) -> dict | None:
    """签一份凭证。R82 起把签名者公钥一并放进 `proof.jwk`：
    远程节点没有本机的密钥环，只能靠随凭证携带的公钥先验完整性（身份绑定靠 trust 固定表）。"""
    try:
        from app import node_identity
        digest = _digest(body)
        sig = node_identity.sign_event(body.get("world_id", ""), int(body.get("link_seq") or 0),
                                       digest)
        if sig:
            out = {"alg": "EC-P256-SHA256", "signer": node_identity.node_did(),
                   "message": digest, "signature": sig}
            if with_jwk:
                out["jwk"] = node_identity.public_jwk()
            return out
    except Exception:
        return None
    return None


def verify_receipt(body: dict, jwk: dict | None = None, trust: dict | None = None,
                   revoked=None) -> dict:
    """离线验证一份观察凭证：摘要自洽 + 签名有效 + 未过期。

    这是「见到就存在」的可计算形式——A 拿着 B 给的凭证，任何人（包括第三方）
    都能在不解密、不重放的前提下确认：B 确实在这条链之后、这段时间内被 A 看过。

    密钥来源分三档，结果里用 `key_source` 如实标注：
      explicit（调用方给了固定公钥/trust 表）> self_declared（凭证自带）> local（本节点密钥）。
    `self_declared` 只证明「持有这把钥匙的人签了它」，不证明「这是谁」——身份绑定要靠 trust。
    """
    if not isinstance(body, dict) or not body.get("proof"):
        return {"ok": False, "reason": "no_proof"}
    proof = body["proof"]
    core = {k: v for k, v in body.items() if k not in ("proof", "observable", "engine_url", "geo")}
    if _digest(core) != proof.get("message"):
        return {"ok": False, "reason": "digest_mismatch"}
    now = int(time.time())
    exp = int(core.get("expires_at") or 0)
    if exp and now > exp:
        return {"ok": False, "reason": "expired", "age_s": now - int(core.get("issued_at") or now)}
    if revoked and core.get("link_id") in set(revoked):
        # 密码学上没坏，但它所在的那条链已经被撤了——凭证必须跟着死
        return {"ok": False, "reason": "revoked", "link_id": core.get("link_id")}

    signer = proof.get("signer") or ""
    key, source = None, "local"
    if trust is not None and signer in trust:
        key, source = trust[signer], "explicit"
    elif jwk:
        key, source = jwk, "explicit"
    elif isinstance(proof.get("jwk"), dict):
        key, source = proof["jwk"], "self_declared"
    if trust is not None and signer and signer not in trust:
        return {"ok": False, "reason": "untrusted_signer", "signer": signer}
    try:
        from app import node_identity
        key = key or node_identity.public_jwk()
        ok = node_identity.verify_event(key, core.get("world_id", ""),
                                        int(core.get("link_seq") or 0), proof["message"],
                                        proof["signature"])
    except Exception as e:                        # 签名库缺失/密钥不对：宁可判无效
        return {"ok": False, "reason": f"verify_error:{type(e).__name__}"}
    if not ok:
        return {"ok": False, "reason": "bad_signature"}
    return {"ok": True, "reason": "valid", "did": core.get("did"), "via": core.get("via"),
            "expires_in": exp - now, "key_source": source, "signer": signer}


CHAIN_MAX_HOPS = 4
CHAIN_TTL = 60           # 中继那一跳的默认有效期；且不得超过上游凭证的 expires_at


def witness(receipt: dict, ttl: int | None = None) -> dict:
    """本节点收到一份别人的观察凭证，作为中继再签一层（A→B→C 的中间那一步）。

    为什么需要：星球之间是链式关系的，A 的凭证要能穿过 B 交到 C 手上，而 C 不该
    相信 B 的口头转述——只能相信「B 对 A 那份原文的哈希签了字」。所以每一跳签的是
    **上一跳整份信封的摘要**，不是其中的业务字段；改一个字，下一跳的摘要就对不上。
    用上一跳自己的 `expires_at` 兜底，中继不能让凭证续命。
    """
    if not isinstance(receipt, dict) or not receipt.get("proof"):
        raise EntityError("no_proof", 400)
    from app import node_identity
    now = int(time.time())
    origin = receipt
    while isinstance(origin.get("parent"), dict):     # 中继要签的是"这份凭证所属的那条链"
        origin = origin["parent"]                     # 的 world/seq，否则续一跳就验不过
    world_id = origin.get("world_id", "")
    link_seq = int(origin.get("link_seq") or 0)
    parent_digest = _digest(receipt)
    parent_exp = int(receipt.get("expires_at") or 0)
    ttl = int(ttl if ttl is not None else CHAIN_TTL)
    expires_at = now + max(ttl, 1)
    if parent_exp:
        expires_at = min(expires_at, parent_exp)      # 不续命
    body = {"by": node_identity.node_did(), "jwk": node_identity.public_jwk(),
            "issued_at": now, "expires_at": expires_at}
    sig = node_identity.sign_event(world_id, link_seq, parent_digest)
    if not sig:
        raise EntityError("sign_unavailable", 503)
    hop = {"parent": receipt, "by": body["by"], "jwk": body["jwk"],
           "issued_at": now, "expires_at": expires_at,
           "proof": {"alg": "EC-P256-SHA256", "message": parent_digest, "signature": sig}}
    return hop


def _ni_self_entry(ni) -> dict:
    return {ni.node_did(): ni.public_jwk()}


def verify_chain(chain, now: int | None = None, trust: dict | None = None,
                 revoked=None) -> dict:
    """验证一条 A→B→C 的凭证链，每跳用自己的公钥离线验签。

    `chain` 形如 `[receipt, hop1, hop2, ...]`，也可以是嵌套的最后一跳（会自动向内展开）。
    返回 `{ok, reason, hops, path, did, via, expires_in, distinct_signers}`。
    单机上 path 只会有本节点一个 DID——那是事实，不做成"看起来像多节点"的样子。
    """
    now = int(now if now is not None else time.time())
    if trust is not None:
        # 自己永远信自己：信任表里不该需要先登记本节点，否则严格模式连自己的中继都验不过
        from app import node_identity as _ni
        trust = {**_ni_self_entry(_ni), **trust}
    # 允许只传最外层一跳：沿 parent 向内展开
    if isinstance(chain, dict):
        flat = []
        cur = chain
        while isinstance(cur, dict):
            if cur.get("parent") is not None:
                flat.append(cur)
                cur = cur["parent"]
            else:
                flat.append(cur)
                break
        chain = list(reversed(flat))
    if not isinstance(chain, list) or not chain:
        return {"ok": False, "reason": "empty_chain"}
    if len(chain) > CHAIN_MAX_HOPS:
        return {"ok": False, "reason": "too_long", "hops": len(chain)}

    origin_result = verify_receipt(chain[0], trust=trust, revoked=revoked)
    if not origin_result.get("ok"):
        return {"ok": False, "reason": f"origin:{origin_result.get('reason')}",
                "hops": len(chain)}
    core = {k: v for k, v in chain[0].items()
            if k not in ("proof", "observable", "engine_url", "geo")}
    world_id, link_seq = core.get("world_id", ""), int(core.get("link_seq") or 0)

    from app import node_identity
    path = [chain[0]["proof"].get("signer")]
    prev_issued = int(core.get("issued_at") or 0)
    for i, hop in enumerate(chain[1:], start=1):
        parent = hop.get("parent")
        if not isinstance(parent, dict):
            return {"ok": False, "reason": f"hop{i}:no_parent", "hops": len(chain)}
        if _digest(hop["parent"]) != (hop.get("proof") or {}).get("message"):
            return {"ok": False, "reason": f"hop{i}:digest_mismatch", "hops": len(chain)}
        if hop.get("parent") != chain[i - 1]:
            # parent 必须正好是数组里的上一份信封，防止用别的凭证顶替
            return {"ok": False, "reason": f"hop{i}:digest_discontinuous", "hops": len(chain)}
        jwk = hop.get("jwk")
        if not isinstance(jwk, dict):
            return {"ok": False, "reason": f"hop{i}:no_jwk", "hops": len(chain)}
        if trust is not None:
            pinned = trust.get(hop.get("by"))
            if not isinstance(pinned, dict):
                return {"ok": False, "reason": f"hop{i}:untrusted_signer", "hops": len(chain)}
            jwk = pinned                       # 固定表优先，凭证自带的公钥不被采信
        try:
            ok = node_identity.verify_event(jwk, world_id, link_seq,
                                            hop["proof"]["message"], hop["proof"]["signature"])
        except Exception as e:
            return {"ok": False, "reason": f"hop{i}:verify_error:{type(e).__name__}",
                    "hops": len(chain)}
        if not ok:
            return {"ok": False, "reason": f"hop{i}:bad_signature", "hops": len(chain)}
        issued = int(hop.get("issued_at") or 0)
        exp = int(hop.get("expires_at") or 0)
        if exp and now > exp:
            return {"ok": False, "reason": f"hop{i}:expired", "hops": len(chain)}
        if issued and prev_issued and issued < prev_issued:
            return {"ok": False, "reason": f"hop{i}:time_travel", "hops": len(chain)}
        prev_issued = issued
        path.append(hop.get("by"))
        prev_digest = (hop.get("proof") or {}).get("message")

    return {"ok": True, "reason": "valid", "hops": len(chain), "path": path,
            "distinct_signers": len({p for p in path if p}),
            "did": core.get("did"), "via": core.get("via"),
            "expires_in": int(core.get("expires_at") or 0) - now}


def trust_add(conn, did: str, jwk: dict, label: str = "", added_by: str = "") -> dict:
    """把对端节点的公钥记为本节点承认的身份（可审计，只存公钥）。

    R82 的 `trust` 只能当参数临时传，等于每次验链都要有人手工递表；真实节点要长期记住，
    并且"谁在什么时候加的"必须能查——否则信任表本身就是最大的攻击面。
    """
    if not did or not isinstance(jwk, dict) or jwk.get("kty") != "EC":
        raise EntityError("bad_trust_entry", 400)
    existing = conn.execute("SELECT did FROM node_trust WHERE did=?", (did,)).fetchone()
    payload = json.dumps(jwk, ensure_ascii=False, sort_keys=True)
    if existing:
        conn.execute("UPDATE node_trust SET jwk_json=?, label=?, added_by=?,"
                     " updated_at=datetime('now') WHERE did=?", (payload, label, added_by, did))
        action = "updated"
    else:
        conn.execute("INSERT INTO node_trust(did, jwk_json, label, added_by)"
                     " VALUES (?,?,?,?)", (did, payload, label, added_by))
        action = "added"
    conn.commit()
    return {"ok": True, "action": action, "did": did, "label": label}


def trust_list(conn) -> list[dict]:
    out = []
    for r in conn.execute("SELECT did, jwk_json, label, added_by, created_at, updated_at"
                          " FROM node_trust ORDER BY did").fetchall():
        out.append({"did": r["did"], "jwk": _json(r["jwk_json"], {}), "label": r["label"],
                    "added_by": r["added_by"], "created_at": r["created_at"],
                    "updated_at": r["updated_at"]})
    return out


def trust_map(conn) -> dict:
    """`{did: jwk}`，直接喂给 `verify_chain(trust=...)`。"""
    return {r["did"]: _json(r["jwk_json"], {}) for r in
            conn.execute("SELECT did, jwk_json FROM node_trust").fetchall()}


def trust_remove(conn, did: str) -> dict:
    conn.execute("DELETE FROM node_trust WHERE did=?", (did,))
    conn.commit()
    return {"ok": True, "removed": did}


# ---------------- R84：撤回推送（一条链死了，别人家的缓存要跟着死） ----------------
# R83 的撤回是"被验证方主动拉清单"：拉之前那段时间，旧凭证在别人手里照样能用。
# 真正的级联要求**事件主动传播**——撤链方在账本落事件后广播，订阅方收到即本地标记失效。

def revoked_ids(conn, from_did: str | None) -> set[int]:
    """这个意识体名下已被撤回的 link_id：本机库 ∪ 收到的对端撤回事件。

    跨节点的"同号"问题在这里用命名空间解决：外端事件按 `from_did` 存，
    本机只查这个 from_did 自己的号，不会被别家的 `#1` 带偏。
    """
    out: set[int] = set()
    if not from_did:
        return out
    for r in conn.execute("SELECT id FROM entity_links WHERE from_did=? AND status='revoked'",
                          (from_did,)).fetchall():
        out.add(int(r["id"]))
    for r in conn.execute("SELECT link_id FROM foreign_revocations WHERE from_did=?",
                          (from_did,)).fetchall():
        out.add(int(r["link_id"]))
    return out


def _revocation_row(conn, link_id: int) -> dict | None:
    r = conn.execute(
        "SELECT l.id AS link_id, l.from_did, l.to_did, l.revoked_at, l.ledger_seq,"
        " (SELECT world_id FROM entities WHERE did=l.from_did) AS world_id,"
        " e.hash AS event_hash, e.signature AS event_signature"
        " FROM entity_links l LEFT JOIN world_events e"
        "   ON e.world_id = (SELECT world_id FROM entities WHERE did=l.from_did)"
        "  AND e.seq = l.ledger_seq WHERE l.id=? AND l.status='revoked'", (link_id,)).fetchone()
    return dict(r) if r else None


def revocation_payload(conn, link_id: int) -> dict:
    """把一条撤链事件包成可广播、可离线验的信封（与凭证同一套 EC-P256 签名域）。"""
    from app import node_identity
    row = _revocation_row(conn, link_id)
    if not row:
        raise EntityError("not_revoked", 409)
    core = {"type": "revocation", "from_did": row["from_did"], "to_did": row["to_did"],
            "link_id": row["link_id"], "world_id": row["world_id"] or "",
            "ledger_seq": int(row["ledger_seq"] or 0), "event_hash": row["event_hash"],
            "event_signature": row["event_signature"], "revoked_at": row["revoked_at"],
            "issued_at": int(time.time())}
    digest = _digest(core)
    sig = node_identity.sign_event(core["world_id"], core["ledger_seq"], digest)
    if not sig:
        raise EntityError("sign_unavailable", 503)
    return {**core, "signer": node_identity.node_did(), "jwk": node_identity.public_jwk(),
            "message": digest, "signature": sig}


def ingest_revocation(conn, payload: dict, trust: dict | None = None) -> dict:
    """收到一条对端撤回事件：验签 → 落本地 → 之后验这份凭证不必再回源。

    `trust` 给了就进严格模式（只认表里的公钥）；不给就采信信封自带公钥，
    但结果里如实标 `key_source`，与凭证那套口径一致。
    """
    from app import node_identity
    if not isinstance(payload, dict) or payload.get("type") != "revocation":
        raise EntityError("bad_revocation", 400)
    core = {k: payload[k] for k in ("type", "from_did", "to_did", "link_id", "world_id",
                                    "ledger_seq", "event_hash", "event_signature",
                                    "revoked_at", "issued_at") if k in payload}
    if _digest(core) != payload.get("message"):
        raise EntityError("digest_mismatch", 400)
    signer = payload.get("signer") or ""
    key, source = payload.get("jwk"), "self_declared"
    if trust is not None:
        key, source = trust.get(signer), "explicit"
        if not isinstance(key, dict):
            raise EntityError("untrusted_signer", 403)
    if not isinstance(key, dict):
        raise EntityError("no_key", 400)
    try:
        ok = node_identity.verify_event(key, core.get("world_id", ""),
                                        int(core.get("ledger_seq") or 0),
                                        payload["message"], payload["signature"])
    except Exception:
        raise EntityError("verify_error", 400)
    if not ok:
        raise EntityError("bad_signature", 400)
    conn.execute(
        "INSERT INTO foreign_revocations(from_did, link_id, world_id, ledger_seq, event_hash,"
        " event_signature, revoked_at, source) VALUES (?,?,?,?,?,?,?,?)"
        " ON CONFLICT(from_did, link_id) DO UPDATE SET received_at=datetime('now')",
        (core["from_did"], int(core["link_id"]), core.get("world_id", ""),
         int(core.get("ledger_seq") or 0), core.get("event_hash"), core.get("event_signature"),
         core.get("revoked_at"), signer))
    conn.commit()
    return {"ok": True, "key_source": source, "signer": signer,
            "from_did": core["from_did"], "link_id": int(core["link_id"])}


def sub_add(conn, node_did: str, callback: str, since_seq: int = 0) -> dict:
    if not node_did or not str(callback).startswith(("http://", "https://")):
        raise EntityError("bad_subscription", 400)
    conn.execute("INSERT INTO node_subs(node_did, callback, since_seq) VALUES (?,?,?)"
                 " ON CONFLICT(node_did, callback) DO UPDATE SET since_seq=excluded.since_seq",
                 (node_did, callback, int(since_seq or 0)))
    conn.commit()
    return {"ok": True, "node_did": node_did, "callback": callback}


def sub_list(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT id, node_did, callback, since_seq, created_at, last_push_at, last_push_ok,"
        " last_error FROM node_subs ORDER BY id").fetchall()]


def sub_remove(conn, sub_id: int) -> dict:
    conn.execute("DELETE FROM node_subs WHERE id=?", (int(sub_id),))
    conn.commit()
    return {"ok": True, "removed": int(sub_id)}


def push_revocation(conn, link_id: int, timeout: float = 1.5) -> list[dict]:
    """把一条撤回事件推给所有订阅者。推送失败不影响撤回本身（撤是已落账的事实），
    但失败要记账：`last_push_ok/last_error` 留着，运维一眼能看出谁的链路断了。"""
    import json as _json_mod
    import urllib.request
    try:
        payload = revocation_payload(conn, link_id)
    except EntityError as e:
        return [{"ok": False, "reason": e.code}]
    # 线上格式统一包一层信封：`{"event": …}`，接收端因此可以只看 event 字段做分发
    body = _json_mod.dumps({"event": payload}, ensure_ascii=False).encode()
    results = []
    for s in sub_list(conn):
        ok, err = False, ""
        try:
            req = urllib.request.Request(s["callback"], data=body, method="POST",
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ok = 200 <= resp.status < 300
                if not ok:
                    err = f"http_{resp.status}"
        except Exception as e:                       # 对方不在线是常态，不算致命
            err = f"{type(e).__name__}"
        conn.execute("UPDATE node_subs SET last_push_at=datetime('now'), last_push_ok=?,"
                     " last_error=? WHERE id=?", (1 if ok else 0, err, s["id"]))
        results.append({"callback": s["callback"], "ok": ok, "error": err})
    conn.commit()
    return results


def foreign_revocations(conn, from_did: str | None = None, limit: int = 200) -> list[dict]:
    sql = ("SELECT from_did, link_id, world_id, ledger_seq, event_hash, revoked_at,"
           " received_at, source FROM foreign_revocations")
    args: list = []
    if from_did:
        sql += " WHERE from_did=?"
        args.append(from_did)
    sql += " ORDER BY received_at DESC LIMIT ?"
    args.append(int(limit))
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def _log_obs(conn, did: str, observer_did: str, link_id, ok: bool, reason: str) -> None:
    conn.execute(
        "INSERT INTO entity_observations(entity_did, observer_did, link_id, ok, reason)"
        " VALUES (?,?,?,?,?)",
        (did, observer_did or "", link_id, 1 if ok else 0, reason))


def observations(conn, did: str, limit: int = 20) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM entity_observations WHERE entity_did=? ORDER BY id DESC LIMIT ?",
        (did, int(limit))).fetchall()]


def with_conn():
    """给调用方一个便捷入口（测试与非 API 场景）。"""
    return get_conn()
