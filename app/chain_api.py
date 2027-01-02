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
import time
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, HTTPException, Query, Request

from app import chain_core as cc
from app.auth import resolve_user
from app.db import get_conn

router = APIRouter()


def _local_owner_id() -> int:
    """本机单用户的「节点操作者」，实现见 app/local_trust.py。"""
    from app.local_trust import local_owner_id
    return local_owner_id()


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
    # 回环地址来的写请求：本机就是这个节点，按本地信任落到本机操作者
    from app.local_trust import is_loopback, trust_enabled
    if trust_enabled() and is_loopback(request):
        return _local_owner_id()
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


def _peer_heights(rows) -> tuple[int, int]:
    """(对端报的最高高度, 探测成功的台数)。对端高度只在算「本机落后几块」时用，不参与轮次计算。

    R239：并发探、单次按 RTT 自适应（局域网仍是 1.2 s）—— 有 hung 的对端时不再「几台就等几个 4 秒」。
    R243：这里只用来算「本机落后几块」，探不到不当缺席证据，所以不做二次确认，省一半等待。
    """
    def one(p):
        ji = _http_json_soft(f"{p['url']}/api/chain/node/info")
        return int(ji["height"]) if isinstance(ji.get("height"), int) else None
    hs = [x for x in _probe_many(list(rows or []), one) if x is not None]
    return (max(hs) if hs else 0), len(hs)


@router.post("/api/chain/seal")
def chain_seal(request: Request, body: dict | None = None):
    _need_uid(request)
    with get_conn() as c:
        local_h = cc.head_height(c)
        peers = cc.peer_list(c)
        tk = cc.takeover_info(c)
        local_id = cc.ensure_self_node(c)["node_id"]
    top_h, probed = _peer_heights(peers)
    # 落后于对端时先同步再出块：拿旧链头出的块必然 prev 对不上，等于自己给自己造分叉。
    if probed and top_h > local_h:
        raise HTTPException(409, {"error": "out_of_sync", "local_height": local_h,
                                  "peer_height": top_h, "behind": top_h - local_h,
                                  "hint": "先同步对端，再出块"})
    # 轮到的那台不在了怎么办：只在有「确实缺席」的证据时才接管，接管者按环序往后找。
    #   - 链上证据：`takeover_info` 已经把「窗口里一直被排到、一次没出」的节点从接替序列里跳过；
    #   - 现场证据（本函数）：本该出块那台探测不到 / 落后两块以上才算缺席；
    #     接替序列里排在前面的候选若也探测不到（掉线但还不够格进链上缺席集合），同样跳过。
    #   为什么两套证据都要：只看链会在「第二台刚死」时卡住——没有新块，缺席次数就永远攒不出来。
    override = None
    exp = tk.get("expected")
    cands = tk.get("candidates") or []
    if exp and exp != local_id and cands:

        def _probe(pid):
            url = next((p.get("url") for p in peers if p.get("peer_id") == pid), "")
            if not url:
                return "unknown", None
            # R243：这一探可能直接导致「跳过它、由我接管出块」，所以带二次确认 ——
            # 首次按 RTT 自适应超时，没吭声再宽 3 倍问一遍，两次都空才判不在。
            ji = _http_json_soft(f"{url}/api/chain/node/info", confirm=True)
            ph = ji.get("height")
            if not isinstance(ph, int):
                return "unreachable", None
            if int(ph) <= int(tk["next_height"]) - 2:
                return "behind", int(ph)
            return "alive", int(ph)

        # R239：「本该出块那台 + 全部候选」一次并发探完，再按接替顺序挑。
        # 串行版本在「对端只连不答」时要付 (1+N)×4 s，出块接口就这么被拖成十几秒。
        order = [exp] + [x for x in cands if x != exp]
        probes = dict(zip(order, _probe_many(order, _probe)))
        why, ph = probes.get(exp, ("unknown", None))
        if why != "alive":
            taker, skipped = None, []
            for cand in cands:
                # 候选是本机：本机当然活着（不需要探测自己），到此为止
                if cand == local_id or probes.get(cand, ("unknown", None))[0] == "alive":
                    taker = cand
                    break
                skipped.append(cand)
            if taker == local_id:
                override = {"expected": exp, "reason": "peer_" + why, "skipped": skipped,
                            "taker": taker}
                if ph is not None:
                    override["peer_height"] = ph
    with get_conn() as c:
        out = cc.seal(c, max_txs=int((body or {}).get("max_txs") or 200), override=override)
        if out.get("error") == "not_your_turn":
            raise HTTPException(403, out.get("detail") or "not_your_turn")
        if out.get("error") == "not_a_validator":
            raise HTTPException(403, out.get("detail") or "not_a_validator")
        return out


@router.get("/api/chain/liveness")
def chain_liveness(window: int | None = None):
    """最近 N 块里每个人的应出 / 实出 / 缺席，以及「缺席够了该建议降级」的名单。

    R239：多带一份 `observers`（现在是观察者的节点），节点页据此给「提议升回验证者」按钮 ——
    之前只有降级入口，被降下去的节点没法从界面上走回来。
    """
    with get_conn() as c:
        out = cc.liveness(c, window)
        out["takeover"] = cc.takeover_info(c)
        out["observers"] = cc.observer_list(c)
    out["ok"] = True
    out["ts"] = cc.now_iso()
    return out


@router.get("/api/chain/validators")
def chain_validators():
    """验证者名单 + 下一块该谁出（两端算出来一定一致，否则就会分叉）。"""
    with get_conn() as c:
        info = cc.turn_info(c)
        peers = cc.peer_list(c)
        local_h = cc.head_height(c)
    top_h, probed = _peer_heights(peers)
    # 本机落后时，「下一块该谁出」这一步仍按本机链头算（对端算它的），但要让用户先同步，
    # 否则两边各按各的高度算，看着像吵架。
    return {"ok": True, **info, "local_height": local_h,
            "peer_height": top_h if probed else local_h,
            "behind": max(0, top_h - local_h) if probed else 0,
            "sync_needed": bool(probed) and top_h > local_h,
            "ts": cc.now_iso()}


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
        # payload 是 canonical JSON（紧凑无空格），老式带空格写法也一并匹配，别让门牌号详情页看不到交易。
        p1 = f'%"addr":"{row["addr"]}"%'
        p2 = f'%"addr": "{row["addr"]}"%'
        txs = [dict(r) for r in c.execute(
            "SELECT txid,kind,ts,height FROM chain_txs WHERE status='sealed' "
            "AND (payload LIKE ? OR payload LIKE ?) ORDER BY height", (p1, p2)).fetchall()]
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
                           attachments=body.get("attachments") or [],
                           seal_it=bool(body.get("seal", True)))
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


# ------------------------------------------------- 联盟节点真实互联（R229）
def _http_json(url: str, body: dict | None = None, token: str = "",
               timeout: float = 8.0) -> dict:
    """节点间的最小 HTTP 调用：只要 JSON，失败就把原因原样抛给上层。

    刻意不用第三方向标库：两节点互调只用到 GET/POST JSON，urllib 足够，
    也少一个依赖面。
    """
    import time as _t
    import urllib.error
    import urllib.request

    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    t0 = _t.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            t = r.read().decode()
            _note_probe_ok(url, _t.monotonic() - t0)
            return json.loads(t) if t else {}
    except urllib.error.HTTPError as e:
        t = e.read().decode()
        try:
            j = json.loads(t)
        except Exception:
            j = {"raw": t}
        raise HTTPException(e.code, j.get("detail") or j.get("error") or "peer_http_error")
    except Exception as e:  # 连不上 / 超时 / 不是 JSON
        raise HTTPException(502, "peer_unreachable: " + str(e)[:120])


# ---------------------------------------------------------------- R243：自适应探测超时
# 1.2 s 只在 loopback 验过。真跨公网时 RTT 可能是 300 ms～1 s，固定 1.2 s 会把「慢但活着」
# 的对端判成缺席 —— 而缺席是接管的依据，误判一次就等于自己偷偷另起一条链（分叉）。
# 现在按实测 RTT 定超时，并且「判缺席」这一个动作必须二次确认：
#   ① 每个对端记一条 RTT 的指数滑动平均（成功探测时采样，只取 scheme+host 维度）；
#   ② 单个请求超时 = clamp(1.2 s, 2.5 × RTT + 0.6 s, 8 s)；没采样过就先按 1.2 s（局域网）；
#   ③ 失败一次就把这一路的超时翻倍（上限：有 RTT 采样 8 s / 没有采样 2.5 s —— 后者是为了
#      不把 R239 修掉的「hung 对端拖住出块」再放回来）；
#   ④ 决定「他缺席、我来接管」的那次探测带 confirm=True：首次失败后再用 3 倍超时问一遍，
#      两次都没吭声才算不在。
PROBE_RTT_ALPHA = 0.35
PROBE_TIMEOUT_MAX = 8.0
PROBE_TIMEOUT_ESCALATE_CAP = 2.5
_PROBE_RTT: dict[str, float] = {}
_PROBE_BACKOFF: dict[str, float] = {}


def _probe_host(url: str) -> str:
    try:
        from urllib.parse import urlsplit
        u = urlsplit(url)
        return f"{u.scheme}://{u.netloc}"
    except Exception:
        return url


def _probe_rtt(url: str) -> float | None:
    return _PROBE_RTT.get(_probe_host(url))


def _note_probe_ok(url: str, dt: float) -> None:
    host = _probe_host(url)
    prev = _PROBE_RTT.get(host)
    _PROBE_RTT[host] = dt if prev is None else prev * (1 - PROBE_RTT_ALPHA) + dt * PROBE_RTT_ALPHA
    _PROBE_BACKOFF.pop(host, None)


def _note_probe_fail(url: str, used: float) -> None:
    host = _probe_host(url)
    cap = PROBE_TIMEOUT_MAX if host in _PROBE_RTT else PROBE_TIMEOUT_ESCALATE_CAP
    _PROBE_BACKOFF[host] = min(cap, max(used * 2, PROBE_TIMEOUT))


def _probe_timeout(url: str) -> float:
    """这一路现在该等多久。有 RTT 采样就按 RTT 放大，没有就先按局域网口径。"""
    rtt = _probe_rtt(url)
    base = PROBE_TIMEOUT if rtt is None else min(
        PROBE_TIMEOUT_MAX, max(PROBE_TIMEOUT, 2.5 * rtt + 0.6))
    backoff = _PROBE_BACKOFF.get(_probe_host(url))
    return max(base, backoff) if backoff else base


def _http_json_soft(url: str, timeout: float | None = None, confirm: bool = False) -> dict:
    """探对端用：连不上 / 超时 / 回的不是 JSON 都只当「这台没吭声」，不把接口打挂。

    轮次接管与出块活跃度都靠它：一台机器死了，不能让别人整页报 502。
    返回 {} 就代表「探测失败」，调用方自己判断这算不算缺席证据。

    R239：加 1.5 s 的短缓存 —— 一次出块里 `_peer_heights` 与接管探测会问同一个对端两遍，
    有 hung 对端时那就是两倍的 1.2 s 白等。缓存只放 1.5 s，对端刚复活也不会被记错太久。

    R243：`timeout` 不给就按 RTT 自适应；`confirm=True` 时首次失败再宽一次再下结论
    （只给「要不要判它缺席」的那次探测用，普通探高度不必付这个代价）。
    """
    now = time.monotonic()
    hit = _PROBE_CACHE.get(url)
    if hit and now - hit[0] < _PROBE_CACHE_TTL:
        return hit[1]
    used = float(timeout or _probe_timeout(url))
    try:
        j = _http_json(url, timeout=used)
    except HTTPException:
        j = {}
        if confirm:
            wide = min(PROBE_TIMEOUT_MAX * 1.5, used * 3)
            try:
                j = _http_json(url, timeout=wide)
            except HTTPException:
                j = {}
                _note_probe_fail(url, wide)
        else:
            _note_probe_fail(url, used)
    _PROBE_CACHE[url] = (now, j)
    return j


# R239：探测超时与并发。
# 旧的坑：`_peer_heights` 逐个问、每次 4 s，出块接口还要再串行探「本该出块那台 + 一串候选」。
# 一台「只连不答」的对端（端口在听、进程卡死）不报错也不回包，于是每次出块先干等 4 s、
# 有几台就等几个 4 s —— 链没死，但每次出块像被人拽住。现在两条都改：
#   ① 单次探测 1.2 s 就算它没吭声（正常局域网内 node/info 是毫秒级，1.2 s 已经极宽松）；
#   ② 一轮并发探完，取最短路径。
PROBE_TIMEOUT = 1.2
_PROBE_CACHE: dict[str, tuple[float, dict]] = {}
_PROBE_CACHE_TTL = 1.5


def _probe_many(items, fn):
    """并发跑一轮探测，结果按输入顺序返回。items 为空时直接返回空列表。"""
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(items))) as ex:
        return list(ex.map(fn, items))


def _bearer(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    return auth.split(" ", 1)[1].strip() if auth.lower().startswith("bearer ") else ""


@router.get("/api/chain/node/info")
def chain_node_info():
    """本节点自述：id / 公钥 / 高度 / 链头。对端加我们时就是读这个。"""
    with get_conn() as c:
        cc.ensure_self_node(c)
        return cc.node_info(c)


@router.get("/api/chain/peers")
def chain_peers():
    """对端名单 + 分叉体检。

    每次读名单都顺手问一句对端 `node/info`（3 秒超时，连不上就沿用上次记录）：
    节点页要能立刻看出「同高不同块」这种分叉，靠的是刚问到的高度，不是上次同步时的旧值。
    """
    with get_conn() as c:
        rows = [dict(r) for r in c.execute("SELECT peer_id, url FROM chain_peers").fetchall()]
    seen = {}
    for r in rows:
        try:
            info = _http_json(r["url"] + "/api/chain/node/info", timeout=_probe_timeout(r["url"]))
            seen[r["peer_id"]] = info
            with get_conn() as c:
                cc.peer_touch(c, r["peer_id"], info.get("height", 0), info.get("head_hash", ""))
        except HTTPException:
            pass
    with get_conn() as c:
        items = cc.peer_list(c)
        for it in items:
            info = seen.get(it["peer_id"]) or {}
            it["peer_role"] = info.get("role") or ""
            # R243：把「这一路现在等多久」摊到界面上 —— 自适应超时如果不显示，
            # 用户既看不出它生效了，也没法判断某次「缺席」是不是网络慢造成的。
            rtt = _probe_rtt(it.get("url") or "")
            it["rtt_ms"] = round(rtt * 1000) if rtt else None
            it["probe_timeout_ms"] = round(_probe_timeout(it.get("url") or "") * 1000)
            # 对端自报的角色与本机记的角色不一致：先照实显示，别偷偷改——角色是治理决定，不是自述。
            it["role_mismatch"] = bool(it["peer_role"]) and it["peer_role"] != it["role"]
        return {"ok": True, "items": items, "fork": cc.peer_fork_report(c, items),
                "me": cc.node_info(c), "self_role": cc.self_role(c)}


@router.post("/api/chain/peer/add")
def chain_peer_add(body: dict, request: Request):
    """把一个节点加进联盟：先读它的 node/info 拿到 id 与公钥，再（尽力）让它也认识我们。"""
    _need_uid(request)
    url = (body.get("url") or "").strip().rstrip("/")
    if not url:
        raise HTTPException(400, "url_required")
    info = _http_json(url + "/api/chain/node/info")
    if not info.get("node_id"):
        raise HTTPException(502, "peer_bad_info")
    with get_conn() as c:
        me = cc.node_info(c)
        role = (body.get("role") or "").strip()
        # 默认按对端自报的角色登记：对端是观察者，那它在我们的名单里也只该是观察者。
        role = role or (info.get("role") or "validator")
        row = cc.peer_register(c, info["node_id"], url, info.get("pubkey", ""),
                               body.get("name") or info.get("node_id"),
                               role=role, note=body.get("note") or "")
        cc.peer_touch(c, info["node_id"], info.get("height", 0), info.get("head_hash", ""))
        row = dict(c.execute("SELECT * FROM chain_peers WHERE peer_id = ?",
                             (info["node_id"],)).fetchone())
    # 双向：把本节点地址告诉对端，让它也把我们登记上（对端没开写权限就只记单向）
    reciprocal = None
    try:
        reciprocal = _http_json(url + "/api/chain/peer/add",
                                {"url": body.get("self_url") or "", "name": body.get("self_name") or me["node_id"]},
                                token=body.get("peer_token") or "")
    except HTTPException as e:
        reciprocal = {"ok": False, "detail": str(e.detail)}
    if reciprocal and reciprocal.get("ok"):
        with get_conn() as c:
            cc.audit(c, "peer_two_way", subject=row["peer_id"],
                     detail={"url": url})
            c.commit()
    return {"ok": True, "peer": row, "peer_info": info, "me": me,
            "reciprocal": reciprocal}


@router.post("/api/chain/peer/remove")
def chain_peer_remove(body: dict, request: Request):
    _need_uid(request)
    peer_id = (body.get("peer_id") or "").strip()
    if not peer_id:
        raise HTTPException(400, "peer_id_required")
    with get_conn() as c:
        ok = cc.peer_remove(c, peer_id)
    if not ok:
        raise HTTPException(404, "not_found")
    return {"ok": True, "peer_id": peer_id}


@router.post("/api/chain/peer/role")
def chain_peer_role(body: dict, request: Request):
    """改对端在本机名单里的角色。

    单机（n=1）直接改；多节点必须走治理（R232）：先提案、过半同意，生效高度到了自动落地。
    """
    _need_uid(request)
    peer_id = (body.get("peer_id") or "").strip()
    if not peer_id:
        raise HTTPException(400, "peer_id_required")
    with get_conn() as c:
        if len(cc.validators(c)) > 1:
            raise HTTPException(409, {"error": "use_governance",
                                      "hint": "多节点下改名单要走治理提案（/api/chain/gov/propose）",
                                      "peer_id": peer_id})
        res = cc.peer_set_role(c, peer_id, body.get("role") or "")
    if not res.get("ok"):
        raise HTTPException(400 if res.get("error") == "bad_role" else 404, res)
    return res


@router.post("/api/chain/node/role")
def chain_node_role(body: dict, request: Request):
    """本机角色：observer 只同步不出块（新节点先跟着别人跑一段，确认一致再升成验证者）。

    降为观察者是本机自己的事（我说我不出块）；**升为验证者要别人同意**——多节点时必须走提案，
    否则等于自己给自己升权（R232）。
    """
    _need_uid(request)
    want = (body.get("role") or "").strip()
    with get_conn() as c:
        n = len(cc.validators(c))
        if want == "validator" and n > 1:
            raise HTTPException(409, {"error": "use_governance",
                                      "hint": "多节点下升为验证者要先提案、过半同意；单机可直接改"})
        res = cc.set_self_role(c, want)
    if not res.get("ok"):
        raise HTTPException(400, res)
    return res


# ---------------------------------------------------------------- 治理（R232）
@router.get("/api/chain/gov")
def chain_gov():
    """提案列表：票数、门槛、状态、生效高度（本机视角 + 链上重算）。"""
    with get_conn() as c:
        applied = cc.gov_apply_due(c)
        return {"ok": True, "items": cc.gov_list(c), "applied": applied,
                "me": cc.node_info(c), "ts": cc.now_iso()}


@router.post("/api/chain/gov/propose")
def chain_gov_propose(body: dict, request: Request):
    """提一个「把某节点设为 validator / observer」的提案（quorum = 提案时的验证者名单）。"""
    _need_uid(request)
    target = (body.get("target") or "").strip()
    if not target:
        raise HTTPException(400, "target_required")
    with get_conn() as c:
        res = cc.gov_propose(c, target, (body.get("value") or "").strip())
    if not res.get("ok"):
        raise HTTPException(400, res)
    return res


@router.post("/api/chain/gov/vote")
def chain_gov_vote(body: dict, request: Request):
    _need_uid(request)
    with get_conn() as c:
        res = cc.gov_vote(c, (body.get("proposal_id") or "").strip(),
                          (body.get("vote") or "").strip())
    if not res.get("ok"):
        code = 404 if res.get("error") == "proposal_not_found" else 400
        raise HTTPException(code, res)
    return res


@router.post("/api/chain/gov/penalty")
def chain_gov_penalty(body: dict, request: Request):
    """惩戒提案：把长期不出块的验证者降为观察者。

    门槛用「近期真出过块的验证者」算 —— 掉线那台的一票不能用来否决「把它请出去」这件事。
    仍然是提案 + 投票 + 到高度落地，不绕过治理；提案里写明证据（窗口、缺席次数、阈值）。
    """
    _need_uid(request)
    node_id = (body.get("node_id") or "").strip()
    if not node_id:
        raise HTTPException(400, "node_id_required")
    with get_conn() as c:
        live = cc.liveness(c)
        if node_id not in [i["node_id"] for i in live["items"]]:
            raise HTTPException(400, {"error": "not_a_validator",
                                      "hint": "只有当前验证者才能被惩戒降级"})
        if node_id not in live["suggest"]:
            raise HTTPException(400, {"error": "not_enough_misses",
                                      "missed": next((i["missed"] for i in live["items"]
                                                      if i["node_id"] == node_id), 0),
                                      "limit": live["miss_limit"],
                                      "hint": "缺席次数还没到阈值，先别动它"})
        res = cc.gov_propose(c, node_id, "observer", basis="active")
        if not res.get("ok"):
            raise HTTPException(400, res)
        res["liveness"] = live
    return res


@router.post("/api/chain/gov/promote")
def chain_gov_promote(body: dict, request: Request):
    """复权提案：把某个观察者升回验证者（R239）。

    与惩戒对称，但不设门槛 —— 惩戒要「缺席到阈值」才有资格提，复权只要有节点是观察者就能提。
    门槛用**当前全部验证者**（basis=all）：被降的那台自己不在 quorum 里，复权得由别人点头，
    这正是要的效果（自己不能把自己拉回来）。
    """
    _need_uid(request)
    node_id = (body.get("node_id") or "").strip()
    if not node_id:
        raise HTTPException(400, "node_id_required")
    with get_conn() as c:
        me = cc.ensure_self_node(c)
        roles = {me["node_id"]: cc.self_role(c)}
        for p in cc.peer_list(c):
            roles[p["peer_id"]] = (p.get("role") or "validator")
        if node_id not in roles:
            raise HTTPException(404, {"error": "unknown_node",
                                      "hint": "先把这个节点加为对端，才谈得上把它升回来"})
        if roles[node_id] != "observer":
            raise HTTPException(400, {"error": "not_an_observer", "role": roles[node_id],
                                      "hint": "它已经是验证者了，不需要复权"})
        res = cc.gov_propose(c, node_id, "validator", basis="all")
    if not res.get("ok"):
        raise HTTPException(400, res)
    return res


@router.post("/api/chain/gov/revoke")
def chain_gov_revoke(body: dict, request: Request):
    """撤回自己提的、还没定论的提案（只有提案人本人能撤）。"""
    _need_uid(request)
    with get_conn() as c:
        res = cc.gov_revoke(c, (body.get("proposal_id") or "").strip())
    if not res.get("ok"):
        code = 404 if res.get("error") == "proposal_not_found" else 400
        raise HTTPException(code, res)
    return res


@router.post("/api/chain/sync")
def chain_sync(body: dict, request: Request):
    """跟对端追块 +（可选）把自己多出来的块推给对端。

    只做「接得上就接」：块要过 prev/哈希/Merkle/签名四道，同高不同块记 fork_conflict
    并保留本地块 —— 登记类联盟链不做最长链重组（重组会让已发出的回执失效）。
    """
    _need_uid(request)
    token = _bearer(request)
    only = (body.get("peer_id") or "").strip()
    report = []
    with get_conn() as c:
        peers = [r for r in cc.peer_list(c) if (not only or r["peer_id"] == only)]
        if only and not peers:
            raise HTTPException(404, "not_found")
    for p in peers:
        item = {"peer_id": p["peer_id"], "url": p["url"], "pulled": 0, "pushed": 0,
                "rejected": [], "error": ""}
        try:
            with get_conn() as c:
                my_h = cc.head_height(c)
            got = _http_json(f"{p['url']}/api/chain/export?from={my_h + 1}&limit=800")
            with get_conn() as c:
                r1 = cc.import_blocks(c, got)
                item["pulled"] = r1.get("added", 0)
                item["rejected"] += r1.get("rejected") or []
                item["height_after_pull"] = r1.get("head")
            info = _http_json(p["url"] + "/api/chain/node/info")
            item["peer_height"] = info.get("height")
            if body.get("push"):
                with get_conn() as c:
                    my_h2 = cc.head_height(c)
                    exp = cc.export_chain(c, from_height=int(info.get("height") or 0) + 1, limit=800)
                if exp.get("blocks"):
                    sent = _http_json(p["url"] + "/api/chain/import", exp, token=token)
                    item["pushed"] = sent.get("added", 0)
                    item["push_rejected"] = sent.get("rejected") or []
            with get_conn() as c:
                cc.peer_touch(c, p["peer_id"], info.get("height", 0), info.get("head_hash", ""))
                item["height_after"] = cc.head_height(c)
        except HTTPException as e:
            item["error"] = str(e.detail)
        report.append(item)
    with get_conn() as c:
        rows = cc.peer_list(c)
        fork = cc.peer_fork_report(c, rows)
        me = cc.node_info(c)
        cc.audit(c, "peer_sync", subject=",".join(x["peer_id"] for x in report),
                 detail={"report": report})
        c.commit()
    return {"ok": all(not x["error"] for x in report), "report": report,
            "peers": rows, "fork": fork, "me": me}
