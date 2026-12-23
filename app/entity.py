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


def _sign_body(body: dict) -> dict | None:
    try:
        from app import node_identity
        digest = _digest(body)
        sig = node_identity.sign_event(body.get("world_id", ""), int(body.get("link_seq") or 0),
                                       digest)
        if sig:
            return {"alg": "EC-P256-SHA256", "signer": node_identity.node_did(),
                    "message": digest, "signature": sig}
    except Exception:
        return None
    return None


def verify_receipt(body: dict) -> dict:
    """离线验证一份观察凭证：摘要自洽 + 签名有效 + 未过期。

    这是「见到就存在」的可计算形式——A 拿着 B 给的凭证，任何人（包括第三方）
    都能在不解密、不重放的前提下确认：B 确实在这条链之后、这段时间内被 A 看过。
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
    try:
        from app import node_identity
        ok = node_identity.verify_event(node_identity.public_jwk(), core.get("world_id", ""),
                                        int(core.get("link_seq") or 0), proof["message"],
                                        proof["signature"])
    except Exception as e:                        # 签名库缺失/密钥不对：宁可判无效
        return {"ok": False, "reason": f"verify_error:{type(e).__name__}"}
    if not ok:
        return {"ok": False, "reason": "bad_signature"}
    return {"ok": True, "reason": "valid", "did": core.get("did"), "via": core.get("via"),
            "expires_in": exp - now}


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
