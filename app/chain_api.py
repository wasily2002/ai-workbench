"""门牌号 / 区块链存证 API（R225）。

对外语义
--------
- 门牌号（mail address）= 世界里的「门牌号」：`zhangsan@wb`，登记后进链、全局唯一、
  带自己的密钥；发信可证明「谁在什么时候给谁发了摘要为 X 的东西」。
- 链只存登记与摘要，正文/附件分别留在本地表。想看链，`/api/chain/blocks` 给块，
  `/api/chain/block/{h}` 连 Merkle 层级一起给（3D 视图直接拿它画树）。
- 所有写接口都要求登录（Bearer 或 X-User-Id）；未登录只读，避免匿名往链上塞东西。
"""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query, Request

from app import chain_core as cc
from app.auth import resolve_user
from app.db import get_conn

router = APIRouter()


def _uid(request: Request) -> int:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        uid = resolve_user(auth.split(" ", 1)[1].strip())
        if uid:
            return int(uid)
    xid = request.headers.get("x-user-id", "")
    if xid:
        try:
            return int(xid)
        except Exception:
            pass
    return 0


def _need_uid(request: Request) -> int:
    uid = _uid(request)
    if not uid:
        raise HTTPException(401, "login_required")
    return uid


# ------------------------------------------------------------------ 概览
@router.get("/api/chain/stats")
def chain_stats():
    with get_conn() as c:
        cc.ensure_self_node(c)
        cc.ensure_filing(c)
        return cc.stats(c)


@router.get("/api/chain/blocks")
def chain_blocks(limit: int = Query(60, ge=1, le=400), before: int | None = Query(None)):
    with get_conn() as c:
        head = cc.head_height(c)
        top = head if (before is None) else min(head, max(0, before - 1))
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM chain_blocks WHERE height <= ? ORDER BY height DESC LIMIT ?",
            (top, limit)).fetchall()]
        items = []
        for b in rows:
            sample = [r[0] for r in c.execute(
                "SELECT kind FROM chain_txs WHERE height = ? ORDER BY idx LIMIT 12",
                (b["height"],)).fetchall()]
            items.append({**b, "kinds": sample})
        return {"items": items, "head": head,
                "pending": cc.pending_count(c), "hash_alg": cc.HASH_ALG}


@router.get("/api/chain/block/{height}")
def chain_block(height: int):
    with get_conn() as c:
        b = c.execute("SELECT * FROM chain_blocks WHERE height = ?", (height,)).fetchone()
        if not b:
            raise HTTPException(404, "block_not_found")
        txs = [dict(r) for r in c.execute(
            "SELECT txid,kind,ts,actor,digest,status,idx,payload,signer_pubkey "
            "FROM chain_txs WHERE height = ? ORDER BY idx", (height,)).fetchall()]
        if not txs:
            # 空块理论上不存在，兜底给空 Merkle，前端不至于崩
            levels = cc.merkle_levels([])
        else:
            levels = cc.merkle_levels([t["digest"] for t in txs])
        node = c.execute("SELECT * FROM chain_nodes WHERE node_id = ?",
                         (b["proposer"],)).fetchone()
        for t in txs:
            t["payload"] = json.loads(t["payload"])
        return {"block": dict(b), "txs": txs, "merkle_levels": levels,
                "proposer": dict(node) if node else None,
                "sig_ok": cc.verify_sig((node["pubkey"] if node else None) or "",
                                        b["hash"], b["sig"] or "")}


@router.get("/api/chain/tx/{txid}")
def chain_tx(txid: str):
    with get_conn() as c:
        row = c.execute("SELECT * FROM chain_txs WHERE txid = ?", (txid,)).fetchone()
        if not row:
            raise HTTPException(404, "tx_not_found")
        d = dict(row)
        d["payload"] = json.loads(d["payload"])
        d["audit"] = json.loads(d["audit"] or "{}")
        d["sig_ok"] = (cc.verify_sig(d["signer_pubkey"] or "", d["digest"], d["sig"])
                       if d["sig"] else None)
        blk = c.execute("SELECT * FROM chain_blocks WHERE hash = ?",
                        (d["block_hash"],)).fetchone()
        d["block"] = dict(blk) if blk else None
        return d


@router.post("/api/chain/tx")
def chain_submit(body: dict, request: Request):
    """通用交易提交：只接受白名单种类（证据锚定/节点登记/备案变更）。"""
    uid = _need_uid(request)
    kind = (body.get("kind") or "").strip()
    payload = body.get("payload") or {}
    if kind not in cc.KINDS:
        raise HTTPException(400, {"error": "unknown_kind", "allowed": list(cc.KINDS)})
    if kind in ("addr_register", "addr_revoke", "mail_anchor"):
        raise HTTPException(
            400, {"error": "use_dedicated_endpoint",
                  "hint": "门牌号走 /api/chain/address/*，邮件走 /api/chain/mail/send"})
    with get_conn() as c:
        res = cc.submit_tx(c, kind, payload, actor=str(uid),
                           skip_moderation=(kind == "compliance_filing"))
        # seal=false 时只进内存池，等多笔一起出块（攒批出块，Merkle 树才有层级）
        if res.get("ok") and body.get("seal", True):
            res["seal"] = cc.seal(c)
        return res


@router.post("/api/chain/seal")
def chain_seal(request: Request, body: dict | None = None):
    _need_uid(request)
    with get_conn() as c:
        return cc.seal(c, max_txs=int((body or {}).get("max_txs") or 200))


@router.get("/api/chain/verify")
def chain_verify(deep: bool = True):
    with get_conn() as c:
        out = cc.verify_chain(c, deep=deep)
        cc.audit(c, "verify", subject=str(out["height"]),
                 result="ok" if out["ok"] else "fail",
                 detail={"checks": [x for x in out["checks"] if not x["ok"]][:5]})
        c.commit()
        return out


# ------------------------------------------------------------------ 门牌号
@router.get("/api/chain/addresses")
def chain_addresses(q: str = "", limit: int = Query(80, ge=1, le=400)):
    with get_conn() as c:
        sql = ("SELECT addr,display_name,owner_id,owner_pubkey,status,created_height,"
               "revoked_height,created_at FROM chain_addresses")
        args: list = []
        if q.strip():
            sql += " WHERE addr LIKE ? OR display_name LIKE ?"
            args += [f"%{q.strip().lower()}%", f"%{q.strip()}%"]
        sql += " ORDER BY status, addr LIMIT ?"
        args.append(limit)
        items = [dict(r) for r in c.execute(sql, args).fetchall()]
        return {"items": items, "domain": cc.ADDR_DOMAIN, "count": len(items)}


@router.get("/api/chain/address/{addr}")
def chain_address(addr: str):
    with get_conn() as c:
        row = cc.address_row(c, addr)
        if not row:
            raise HTTPException(404, "addr_not_found")
        txs = [dict(r) for r in c.execute(
            "SELECT txid,kind,ts,height FROM chain_txs WHERE status='sealed' "
            "AND payload LIKE ? ORDER BY height", (f'%"addr": "{row["addr"]}"%',)).fetchall()]
        mails = int(c.execute("SELECT COUNT(*) FROM mail_addr_msgs WHERE from_addr = ? "
                              "OR to_addr = ?", (row["addr"], row["addr"])).fetchone()[0])
        return {**row, "txs": txs, "mail_count": mails,
                "mails": cc.list_mails(c, row["addr"], folder="inbox", limit=20)}


@router.post("/api/chain/address/register")
def address_register(body: dict, request: Request):
    uid = _need_uid(request)
    addr = (body.get("addr") or "").strip()
    if not addr:
        raise HTTPException(400, "addr_required")
    with get_conn() as c:
        res = cc.register_address(c, addr, display_name=body.get("display_name") or "",
                                  owner_id=uid, note=body.get("note") or "")
        if not res.get("ok"):
            raise HTTPException(400, res)
        return res


@router.post("/api/chain/address/revoke")
def address_revoke(body: dict, request: Request):
    uid = _need_uid(request)
    with get_conn() as c:
        res = cc.revoke_address(c, body.get("addr") or "", owner_id=uid)
        if not res.get("ok"):
            raise HTTPException(400, res)
        return res


# ------------------------------------------------------------------ 邮件
@router.post("/api/chain/mail/send")
def mail_send(body: dict, request: Request):
    uid = _need_uid(request)
    with get_conn() as c:
        res = cc.send_mail(c, body.get("from") or "", body.get("to") or "",
                           body.get("subject") or "", body.get("body") or "",
                           cc=body.get("cc") or "", owner_id=uid,
                           attachments=body.get("attachments") or [])
        if not res.get("ok"):
            raise HTTPException(400, res)
        return res


@router.get("/api/chain/mail/list")
def mail_list(request: Request, addr: str = "", folder: str = "inbox",
              limit: int = Query(50, ge=1, le=200)):
    uid = _uid(request)
    with get_conn() as c:
        items = cc.list_mails(c, addr, owner_id=uid, folder=folder, limit=limit)
        for i in items:
            i["audit"] = json.loads(i["audit"] or "{}")
        return {"items": items, "folder": folder, "count": len(items)}


@router.get("/api/chain/mail/{msg_id}")
def mail_get(msg_id: int, request: Request, addr: str = ""):
    with get_conn() as c:
        d = cc.get_mail(c, msg_id, addr)
        if not d:
            raise HTTPException(404, "msg_not_found")
        d["audit"] = json.loads(d["audit"] or "{}")
        d["attachments"] = json.loads(d["att_json"] or "[]")
        d["tx"] = None
        if d.get("txid"):
            row = c.execute("SELECT txid,height,kind,ts,digest FROM chain_txs "
                            "WHERE txid = ?", (d["txid"],)).fetchone()
            d["tx"] = dict(row) if row else None
        return d


@router.post("/api/chain/mail/{msg_id}/read")
def mail_read(msg_id: int, request: Request):
    _need_uid(request)
    with get_conn() as c:
        c.execute("UPDATE mail_addr_msgs SET read_at = ? WHERE id = ? AND read_at IS NULL",
                  (cc.now_iso(), msg_id))
        c.commit()
        return {"ok": True, "id": msg_id}


@router.post("/api/chain/mail/scan")
def mail_scan(body: dict):
    """发信前预审：前端先扫一遍，命中的当场提示，不等到发送失败。"""
    return cc.moderate(body.get("body") or "", body.get("subject") or "")


# ------------------------------------------------------------------ 合规
@router.get("/api/chain/compliance")
def chain_compliance():
    with get_conn() as c:
        return cc.compliance_report(c)


@router.post("/api/chain/compliance/filing")
def compliance_filing(body: dict, request: Request):
    uid = _need_uid(request)
    patch = dict(body or {})
    patch.setdefault("actor", str(uid))
    with get_conn() as c:
        cur = cc.set_filing(c, patch)
        cc.submit_tx(c, "compliance_filing",
                     {"service_name": cur["service_name"],
                      "operator": cur["operator"], "filing_no": cur["filing_no"],
                      "filing_date": cur["filing_date"],
                      "retention_days": cur["retention_days"]},
                     actor=str(uid), skip_moderation=True)
        return {"ok": True, "filing": cur, "seal": cc.seal(c)}


@router.get("/api/chain/audit")
def chain_audit(limit: int = Query(100, ge=1, le=500), kind: str = ""):
    with get_conn() as c:
        sql = "SELECT * FROM chain_audit"
        args: list = []
        if kind.strip():
            sql += " WHERE kind = ?"
            args.append(kind.strip())
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        return {"items": [dict(r) for r in c.execute(sql, args).fetchall()]}


@router.post("/api/chain/audit/prune")
def chain_prune(request: Request):
    _need_uid(request)
    with get_conn() as c:
        return cc.prune_audit(c)


# ------------------------------------------------------------------ 节点互备
@router.get("/api/chain/export")
def chain_export(from_height: int = 0, limit: int = Query(500, ge=1, le=2000)):
    with get_conn() as c:
        return cc.export_chain(c, from_height=from_height, limit=limit)


@router.post("/api/chain/import")
def chain_import(body: dict, request: Request):
    _need_uid(request)
    with get_conn() as c:
        return cc.import_blocks(c, body or {})
