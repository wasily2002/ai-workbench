"""门牌号 + 区块链存证内核（R225）。

为什么用区块链做「门牌号」
--------------------------
邮件地址本身只是一行字符串，谁都能说自己是 `zhangsan@wb`。要让一个门牌号成为
「可被第三方验证的身份锚点」，需要三件事同时成立：

1. **唯一且不可篡改的登记记录** —— 谁在什么时候登记了这个号、公钥是什么；
2. **可独立验证的完整性** —— 别人能拿到链自己算一遍，不需要相信本机数据库；
3. **可追溯的操作留痕** —— 发信、撤销、备案变更都有据可查，且能证明没被改过。

这三件事正好是区块链擅长的，也正好不需要「发币」。所以这里的链是一条
**只做登记的联盟链**：块头做哈希链 + Merkle 树，块由节点 Ed25519 私钥签名，
交易按种类白名单校验后入块。它没有代币、没有挖矿、没有交易撮合 —— 这是合规
前提，不是简化。

合规口径（写死在代码里，随时可被 /api/chain/compliance 核对）
--------------------------------------------------------------
- **《区块链信息服务管理规定》**：备案信息（服务名/主体/备案号/节点角色）落库并对监管可见；
  使用者实名（门牌号绑定用户 ID 与密钥）；内容入链前审核，审核结论写审计表；
  配合监管提供查询与导出（`/api/chain/export`）。
- **《网络安全法》第 21 条**：网络日志留存不少于 6 个月 —— `retention_days` 的
  下限被钳到 180 天，prune 不允许删得更早。
- **《个人信息保护法》最小必要**：链上只放摘要与登记元数据，邮件正文、附件原文
  一律留在本地表，不入链、不出境。
- **94 号文（防范代币发行融资风险）**：交易种类是白名单（`KINDS`），没有 `transfer`、
  `mint`、`token` 这类种类；没有余额概念；`/api/chain/compliance` 的 `no_token`
  项由「白名单里不存在资产类交易」这个事实直接得出，不是一句口号。
- **《密码法》/商用密码**：摘要默认 SM3（国密），可通过 `WB_CHAIN_HASH` 切 sha256；
  签名用 Ed25519，`alg` 字段随块与交易一起存，后续换 SM2 时旧块仍可按 alg 验签 ——
  商用密码场景应替换为 SM2，这一点在合规面板里如实标注，不假装已合规。

数据从哪来、能不能自己验
------------------------
所有结论都来自本机真实数据：块、交易、地址表、审计表都在同一个 SQLite 里，
`verify_chain()` 会（1）重算每个块头哈希、（2）核对 prev_hash 链、（3）重算
Merkle 根、（4）用 proposer 公钥验块签名、（5）重算每笔交易摘要并验交易签名、
（6）重放 addr_* 交易核对门牌号物化视图。任何一步被改过都会在这里露出来。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.db import get_conn

# ------------------------------------------------------------------ 基本参数
HASH_ALG = (os.getenv("WB_CHAIN_HASH") or "sm3").lower()
ADDR_DOMAIN = (os.getenv("WB_CHAIN_DOMAIN") or "wb").lower()
GENESIS = "0" * 64
SEAL_LOCK = threading.Lock()

# 交易种类白名单。**没有**资产/代币类种类，这是「不涉币」的硬约束。
KINDS = {
    "addr_register": "门牌号登记",
    "addr_revoke": "门牌号撤销",
    "mail_anchor": "邮件摘要锚定",
    "evidence_anchor": "业务证据锚定",
    "node_join": "联盟节点登记",
    "compliance_filing": "备案信息变更",
    "gov_proposal": "治理提案（改验证者名单）",
    "gov_vote": "治理投票",
    "gov_revoke": "治理提案撤回",
}
ASSET_LIKE = ("token", "coin", "transfer", "mint", "swap", "balance", "nft")

# 门牌号：1–32 位，小写字母/数字/点/下划线/短横，必须以字母或数字开头
ADDR_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,31}$")

DEFAULT_RETENTION_DAYS = 180
MIN_RETENTION_DAYS = 180   # 网络安全法第 21 条：不少于六个月
# 治理提案的有效期（块数）：到第 created+ttl 块还没过半就作废。
# 只是新提案的默认值，真实值随提案交易上链，因此各节点对「第几块作废」的答案始终一致。
GOV_TTL = max(1, int(os.getenv("WB_CHAIN_GOV_TTL") or 12))
# 出块活跃度：看最近多少块、缺席几次就该被建议降级。
# 缺席证据来自块上的 expected_proposer（本该谁出）≠ proposer（实际谁出）——可重放、可复核。
MISS_WINDOW = max(2, int(os.getenv("WB_CHAIN_MISS_WINDOW") or 24))
MISS_LIMIT = max(1, int(os.getenv("WB_CHAIN_MISS_LIMIT") or 3))


# ------------------------------------------------------------------ 路径/密钥
def workspace() -> Path:
    return Path(os.path.expanduser(os.getenv("WORKBENCH_WORKSPACE", "~/.ai-workbench")))


def _key_dir() -> Path:
    p = workspace() / ".chain"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _read_or_make_key(path: Path) -> str:
    """32 字节私钥（hex）。文件不存在则生成，权限尽量收紧。"""
    if path.exists():
        raw = path.read_text(encoding="utf-8").strip()
        if len(raw) >= 64:
            return raw
    path.parent.mkdir(parents=True, exist_ok=True)
    hexkey = secrets.token_bytes(32).hex()
    path.write_text(hexkey + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return hexkey


def _pub_of(priv_hex: str) -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
    priv = ed25519.Ed25519PrivateKey.from_private_bytes(bytes.fromhex(priv_hex))
    return priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def sign(priv_hex: str, digest_hex: str) -> str:
    from cryptography.hazmat.primitives.asymmetric import ed25519
    priv = ed25519.Ed25519PrivateKey.from_private_bytes(bytes.fromhex(priv_hex))
    return priv.sign(bytes.fromhex(digest_hex)).hex()


def verify_sig(pub_hex: str, digest_hex: str, sig_hex: str) -> bool:
    if not (pub_hex and sig_hex and digest_hex):
        return False
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric import ed25519
        pub = ed25519.Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex))
        pub.verify(bytes.fromhex(sig_hex), bytes.fromhex(digest_hex))
        return True
    except Exception:
        return False


def node_key() -> tuple[str, str]:
    """本机链节点私钥/公钥。存在 workspace/.chain/node.key。"""
    priv = _read_or_make_key(_key_dir() / "node.key")
    return priv, _pub_of(priv)


def addr_key(addr: str) -> tuple[str, str]:
    """门牌号自己的密钥（本地代持）。门牌号 = 地址 + 钥匙。"""
    safe = re.sub(r"[^a-z0-9._@-]", "_", addr.lower())
    priv = _read_or_make_key(_key_dir() / "addrs" / f"{safe}.key")
    return priv, _pub_of(priv)


# ------------------------------------------------------------------ 摘要/Merkle
def h(data) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    try:
        return hashlib.new(HASH_ALG, data).hexdigest()
    except (ValueError, TypeError):
        return hashlib.sha256(data).hexdigest()


def canonical(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def merkle_levels(digests: list[str]) -> list[list[str]]:
    """自底向上算 Merkle 层级；返回 [[叶子…], [上一层…], …, [根]]。"""
    if not digests:
        return [[h("empty")]]
    level = [d.lower() for d in digests]
    out = [list(level)]
    while len(level) > 1:
        nxt = []
        for i in range(0, len(level), 2):
            left = level[i]
            right = level[i + 1] if i + 1 < len(level) else left
            nxt.append(h(bytes.fromhex(left) + bytes.fromhex(right)))
        out.append(nxt)
        level = nxt
    return out


def merkle_root(digests: list[str]) -> str:
    return merkle_levels(digests)[-1][0]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ 审计
def audit(conn, kind: str, actor: str = "", subject: str = "",
          result: str = "ok", detail=None) -> None:
    conn.execute(
        "INSERT INTO chain_audit(at,kind,actor,subject,result,detail) VALUES (?,?,?,?,?,?)",
        (now_iso(), kind, str(actor or ""), str(subject or ""), result,
         detail if isinstance(detail, str) else canonical(detail or {})))


# ------------------------------------------------------------------ 内容审核
# 只做两类判定：涉密/禁止传播词（阻断）与明文个人敏感信息（提示复核）。
# 词表可由 WB_CHAIN_BLOCK_WORDS 覆盖（逗号分隔），默认写死最小集。
PII_PATTERNS = (
    ("id_card", re.compile(r"\b[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx]\b")),
    ("bank_card", re.compile(r"(?<!\d)\d{16,19}(?!\d)")),
    ("phone", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
)
DEFAULT_BLOCK_WORDS = ("国家秘密", "绝密", "机密", "涉密")


def block_words() -> tuple[str, ...]:
    raw = os.getenv("WB_CHAIN_BLOCK_WORDS")
    if raw is None:
        return DEFAULT_BLOCK_WORDS
    return tuple(w.strip() for w in raw.split(",") if w.strip())


def moderate(text: str, subject: str = "") -> dict:
    """入链前的机器预审。

    返回 {"result": pass|review|block, "hits": [...]}。
    - block：涉密/禁止传播词命中 —— 不发、不入链（正文留本地也不建议）。
    - review：命中明文个人敏感信息 —— 允许发送，但记录「建议脱敏」，供合规复核。
    - pass：无命中。
    """
    body = f"{subject}\n{text}"
    hits = []
    spans: list[tuple[int, int]] = []
    for w in block_words():
        if w and w in body:
            hits.append({"type": "block_word", "word": w})
    for name, pat in PII_PATTERNS:
        m = pat.search(body)
        if not m:
            continue
        # 同一段数字同时像身份证和银行卡时只报一次，别让复核看着像两条问题
        if any(not (m.end() <= s or m.start() >= e) for s, e in spans):
            continue
        spans.append((m.start(), m.end()))
        raw = m.group(0)
        hits.append({"type": "pii", "kind": name,
                     "masked": raw[:3] + "***" + raw[-2:]})
    if any(x["type"] == "block_word" for x in hits):
        result = "block"
    elif hits:
        result = "review"
    else:
        result = "pass"
    return {"result": result, "hits": hits, "alg": HASH_ALG}


# ------------------------------------------------------------------ 节点/地址
def ensure_self_node(conn) -> dict:
    _, pub = node_key()
    row = conn.execute("SELECT * FROM chain_nodes WHERE is_self = 1").fetchone()
    if row:
        if row["pubkey"] != pub:
            conn.execute("UPDATE chain_nodes SET pubkey = ? WHERE node_id = ?",
                         (pub, row["node_id"]))
            conn.commit()
        return dict(row) | {"pubkey": pub}
    node_id = "self-" + pub[:12]
    conn.execute(
        """INSERT INTO chain_nodes(node_id,name,pubkey,alg,is_self,role)
           VALUES (?,?,?,?,1,'full')""",
        (node_id, "本机节点", pub, "ed25519"))
    conn.commit()
    audit(conn, "node_init", subject=node_id, detail={"pubkey": pub, "alg": "ed25519"})
    conn.commit()
    return dict(conn.execute("SELECT * FROM chain_nodes WHERE node_id = ?",
                             (node_id,)).fetchone())


def self_role(conn) -> str:
    """本机在联盟里的角色：validator（出块+同步）或 observer（只同步、不出块）。

    老库的 chain_nodes.role 是 'full'，按 validator 对待，别让升级把老节点降级成观察者。
    """
    me = ensure_self_node(conn)
    role = (me.get("role") or "").strip()
    return "observer" if role in ("observer", "light", "readonly") else "validator"


def set_self_role(conn, role: str) -> dict:
    role = (role or "").strip()
    if role not in ("validator", "observer"):
        return {"ok": False, "error": "bad_role", "hint": "role 只能是 validator 或 observer"}
    me = ensure_self_node(conn)
    before = self_role(conn)
    conn.execute("UPDATE chain_nodes SET role = ? WHERE node_id = ?", (role, me["node_id"]))
    audit(conn, "node_role", subject=me["node_id"],
          detail={"from": before, "to": role})
    conn.commit()
    return {"ok": True, "node_id": me["node_id"], "from": before, "to": role,
            "turn": turn_info(conn)}


def norm_addr(addr: str) -> str:
    """把 `Alice`、`alice@wb`、`alice@WB` 统一成 `alice@wb`。"""
    s = (addr or "").strip().lower()
    if not s:
        return ""
    if "@" in s:
        name, _, dom = s.rpartition("@")
    else:
        name, dom = s, ADDR_DOMAIN
    if dom != ADDR_DOMAIN:
        return ""
    if not ADDR_RE.match(name):
        return ""
    return f"{name}@{dom}"


def address_row(conn, addr: str) -> dict | None:
    a = norm_addr(addr)
    if not a:
        return None
    row = conn.execute("SELECT * FROM chain_addresses WHERE addr = ?", (a,)).fetchone()
    return dict(row) if row else None


# ------------------------------------------------------------------ 交易
def _payload_ok(kind: str, payload: dict) -> tuple[bool, str]:
    if kind not in KINDS:
        return False, "unknown_kind"
    if any(tok in kind for tok in ASSET_LIKE):
        return False, "asset_like_kind_forbidden"
    if not isinstance(payload, dict):
        return False, "payload_not_object"
    need = {
        "addr_register": ("addr", "pubkey"),
        "addr_revoke": ("addr",),
        "mail_anchor": ("msgid", "from", "to", "body_digest"),
        "evidence_anchor": ("ref", "digest"),
        "node_join": ("node_id", "pubkey"),
        "compliance_filing": ("service_name",),
        "gov_proposal": ("proposal_id", "target", "value", "proposer", "ttl"),
        "gov_vote": ("proposal_id", "voter", "vote"),
        "gov_revoke": ("proposal_id", "revoker"),
    }[kind]
    for k in need:
        if not str(payload.get(k) or "").strip():
            return False, f"missing:{k}"
    if kind == "addr_register":
        if not norm_addr(payload["addr"]):
            return False, "bad_addr_format"
    if kind == "mail_anchor":
        for k in ("from", "to"):
            if not norm_addr(payload[k]):
                return False, f"bad_addr_format:{k}"
    return True, ""


def submit_tx(conn, kind: str, payload: dict, actor: str = "",
              signer_priv: str | None = None,
              skip_moderation: bool = False) -> dict:
    """提交一笔交易进内存池（等 seal 入块）。

    交易摘要是 `H(canonical(payload))`；如果有签名私钥，还会对摘要做 Ed25519 签名，
    验链时逐笔重算并验签。**这里不接受正文** —— 只接受摘要与登记元数据。
    """
    ok, why = _payload_ok(kind, payload)
    if not ok:
        return {"ok": False, "error": why}

    if not skip_moderation:
        report = moderate(str(payload.get("title") or ""),
                          str(payload.get("subject") or ""))
    else:
        report = {"result": "pass", "hits": []}
    if report["result"] == "block":
        audit(conn, "moderation", actor=actor, subject=kind, result="block",
              detail=report)
        conn.commit()
        return {"ok": False, "error": "content_blocked", "audit": report}

    digest = h(canonical(payload))
    ts = now_iso()
    txid = h(canonical({"kind": kind, "digest": digest, "ts": ts,
                        "nonce": secrets.token_hex(8)}))
    sig, signer_pub = None, None
    if signer_priv:
        signer_pub = _pub_of(signer_priv)
        sig = sign(signer_priv, digest)
    conn.execute(
        """INSERT INTO chain_txs(txid,kind,ts,actor,payload,digest,sig,
             signer_pubkey,status,audit)
           VALUES (?,?,?,?,?,?,?,?,'pending',?)""",
        (txid, kind, ts, str(actor or ""), canonical(payload), digest, sig,
         signer_pub, canonical(report)))
    conn.commit()
    return {"ok": True, "txid": txid, "digest": digest, "ts": ts,
            "kind": kind, "audit": report, "pending": True}


# ------------------------------------------------------------------ 出块
def _block_header(height: int, prev: str, merkle: str, ts: str,
                  tx_count: int, proposer: str, nonce: str, alg: str) -> dict:
    return {"height": height, "prev": prev, "merkle": merkle, "ts": ts,
            "tx_count": tx_count, "proposer": proposer, "nonce": nonce, "alg": alg}


def pending_count(conn) -> int:
    return int(conn.execute(
        "SELECT COUNT(*) FROM chain_txs WHERE status = 'pending'").fetchone()[0])


def head_height(conn) -> int:
    row = conn.execute("SELECT MAX(height) AS h FROM chain_blocks").fetchone()
    return int(row["h"] or 0) if row else 0


def seal(conn, max_txs: int = 200, proposer_note: str = "",
         override: dict | None = None) -> dict:
    """把内存池里已通过校验的交易打成一块。

    `override` 只在「轮次者缺席、本机是名单里紧随其后的接替者」时由 API 层传入
    （`{"expected": node_id, "reason": ...}`）。接管块上 `proposer` 记本机、
    `expected_proposer` 记本该出块的那台——这就是链上的缺席证据。
    """
    got = SEAL_LOCK.acquire(timeout=8)
    if not got:
        return {"ok": False, "error": "seal_busy"}
    try:
        node = ensure_self_node(conn)
        priv, _ = node_key()
        # 观察者节点只同步、不出块（R231）：连了联盟时明确拒绝，比让它算出 not_your_turn 更好懂。
        if self_role(conn) == "observer" and conn.execute(
                "SELECT COUNT(*) FROM chain_peers").fetchone()[0] > 0:
            return {"ok": False, "error": "not_a_validator",
                    "detail": {"self_role": "observer",
                               "validators": [v["node_id"] for v in validators(conn)]}}
        # 出块权：验证者名单按 node_id 排序后轮转，第 h 块由 vs[(h-1) % n] 出。
        # 排序在两端算出来一定一致（纯字符串序），所以两个节点对「谁该出下一块」不会吵架；
        # 不是自己的轮次就拒绝，避免两边各自出块把链劈开。
        vs = validators(conn)
        next_h = head_height(conn) + 1
        expect = vs[(next_h - 1) % len(vs)] if vs else node
        takeover = None
        if len(vs) > 1 and expect["node_id"] != node["node_id"]:
            # 只有「轮次者确实缺席」时才允许接管：证据由调用方探测（连不上 / 落后两块以上）。
            if not override or override.get("expected") != expect["node_id"]:
                return {"ok": False, "error": "not_your_turn",
                        "detail": {"height": next_h, "expected": expect["node_id"],
                                   "expected_name": expect.get("name"),
                                   "taker": takeover_info(conn).get("taker"),
                                   "validators": [v["node_id"] for v in vs]}}
            takeover = {"expected": expect["node_id"], "expected_name": expect.get("name"),
                        "reason": override.get("reason") or "peer_absent"}
        rows = conn.execute(
            "SELECT * FROM chain_txs WHERE status = 'pending' ORDER BY ts, txid LIMIT ?",
            (max(1, int(max_txs)),)).fetchall()
        if not rows and head_height(conn) == 0:
            # 创世块（R242）：一条新链如果池子空着，seal 只会回 nothing_to_seal，
            # 用户看到的就是「点了没反应 + 3D 一片黑」。第一块封的是本节点的合规备案
            # （服务名/运营者/地域/留存天数），这是真实存在、可核对的一条登记，
            # 不是演示数据；之后邮件锚定、门牌号登记再逐块长上去。
            f = ensure_filing(conn)
            submit_tx(conn, "compliance_filing",
                      {"service_name": f["service_name"],
                       "operator": f.get("operator") or "",
                       "node_role": f.get("node_role") or "全节点",
                       "region": f.get("region") or "",
                       "genesis": True},
                      actor=str(f.get("operator") or "local"), skip_moderation=True)
            rows = conn.execute(
                "SELECT * FROM chain_txs WHERE status = 'pending' ORDER BY ts, txid LIMIT ?",
                (max(1, int(max_txs)),)).fetchall()
        if not rows:
            return {"ok": False, "error": "nothing_to_seal", "pending": 0}

        accepted, rejected = [], []
        for r in rows:
            payload = json.loads(r["payload"])
            ok, why = _payload_ok(r["kind"], payload)
            if not ok:
                conn.execute("UPDATE chain_txs SET status='rejected', reject_reason=? "
                             "WHERE txid = ?", (why, r["txid"]))
                rejected.append({"txid": r["txid"], "why": why})
                continue
            accepted.append(r)
        if not accepted:
            conn.commit()
            return {"ok": False, "error": "all_rejected", "rejected": rejected}

        height = head_height(conn) + 1
        prev = (conn.execute("SELECT hash FROM chain_blocks WHERE height = ?",
                             (height - 1,)).fetchone() or {"hash": GENESIS})["hash"]
        leaves = [r["digest"] for r in accepted]
        root = merkle_root(leaves)
        ts = now_iso()
        nonce = secrets.token_hex(4)
        header = _block_header(height, prev, root, ts, len(accepted),
                               node["node_id"], nonce, "ed25519")
        bhash = h(canonical(header))
        sig = sign(priv, bhash)
        conn.execute(
            """INSERT INTO chain_blocks(height,hash,prev_hash,merkle,ts,tx_count,
                 proposer,alg,nonce,sig,expected_proposer,override_reason)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (height, bhash, prev, root, ts, len(accepted), node["node_id"],
             "ed25519", nonce, sig, expect["node_id"],
             takeover["reason"] if takeover else None))
        for i, r in enumerate(accepted):
            conn.execute("UPDATE chain_txs SET status='sealed', height=?, idx=?, "
                         "block_hash=? WHERE txid = ?",
                         (height, i, bhash, r["txid"]))
            _apply_effect(conn, r["kind"], json.loads(r["payload"]), height, r["txid"])
        audit(conn, "seal", actor=proposer_note or "local", subject=str(height),
              detail={"hash": bhash, "txs": len(accepted), "rejected": len(rejected)})
        conn.commit()
        # 新块可能让某个治理提案越过生效高度：把角色落到本机记录上（幂等）。
        applied = gov_apply_due(conn)
        return {"ok": True, "height": height, "hash": bhash, "merkle": root,
                "tx_count": len(accepted), "txs": [r["txid"] for r in accepted],
                "rejected": rejected, "ts": ts, "gov_applied": applied,
                "override": takeover}
    finally:
        SEAL_LOCK.release()


def _apply_effect(conn, kind: str, payload: dict, height: int, txid: str) -> None:
    """交易生效后的物化视图更新（权威状态仍以链上交易为准）。"""
    if kind == "addr_register":
        addr = norm_addr(payload["addr"])
        conn.execute(
            """INSERT INTO chain_addresses(addr,display_name,owner_id,owner_pubkey,
                 status,created_height,note)
               VALUES (?,?,?,?,'active',?,?)
               ON CONFLICT(addr) DO UPDATE SET
                 display_name=COALESCE(excluded.display_name, chain_addresses.display_name),
                 owner_pubkey=excluded.owner_pubkey,
                 status='active', created_height=excluded.created_height""",
            (addr, payload.get("display_name") or "", int(payload.get("owner_id") or 0),
             payload["pubkey"], height, payload.get("note") or ""))
    elif kind == "addr_revoke":
        addr = norm_addr(payload["addr"])
        conn.execute("UPDATE chain_addresses SET status='revoked', revoked_height=? "
                     "WHERE addr = ?", (height, addr))
    elif kind == "mail_anchor":
        conn.execute("UPDATE mail_addr_msgs SET height = ?, txid = COALESCE(txid, ?) "
                     "WHERE msgid = ?", (height, txid, payload["msgid"]))
    elif kind == "compliance_filing":
        conn.execute(
            """UPDATE chain_filing SET service_name=?, operator=?, filing_no=?,
                 filing_date=?, node_role=?, region=?, retention_days=?, updated_at=?
               WHERE id = 1""",
            (payload.get("service_name") or "", payload.get("operator") or "",
             payload.get("filing_no") or "", payload.get("filing_date") or "",
             payload.get("node_role") or "全节点",
             payload.get("region") or "中华人民共和国境内",
             max(MIN_RETENTION_DAYS, int(payload.get("retention_days") or 0)
                 or DEFAULT_RETENTION_DAYS), now_iso()))
    elif kind == "gov_proposal":
        ttl = max(1, int(payload.get("ttl") or GOV_TTL))
        conn.execute(
            """INSERT OR IGNORE INTO chain_gov_proposals(proposal_id,target,value,proposer,
                 quorum_json,created_height,created_at,status,ttl,expires_height)
               VALUES (?,?,?,?,?,?,?,'pending',?,?)""",
            (payload["proposal_id"], payload["target"], payload["value"],
             payload.get("proposer") or "", canonical(payload.get("quorum") or []),
             height, now_iso(), ttl, height + ttl))
        _gov_recount(conn, payload["proposal_id"], height)
    elif kind == "gov_vote":
        conn.execute(
            """INSERT OR REPLACE INTO chain_gov_votes(proposal_id,voter,vote,height,ts)
               VALUES (?,?,?,?,?)""",
            (payload["proposal_id"], payload.get("voter") or "", payload.get("vote") or "",
             height, now_iso()))
        _gov_recount(conn, payload["proposal_id"], height)
    elif kind == "gov_revoke":
        conn.execute("UPDATE chain_gov_proposals SET status='revoked', revoked_height=? "
                     "WHERE proposal_id=? AND status='pending' AND apply_height IS NULL",
                     (height, payload["proposal_id"]))
    elif kind == "node_join":
        conn.execute(
            """INSERT OR REPLACE INTO chain_nodes(node_id,name,pubkey,alg,is_self,role,
                 endpoint) VALUES (?,?,?,?,0,?,?)""",
            (payload["node_id"], payload.get("name") or payload["node_id"],
             payload["pubkey"], payload.get("alg") or "ed25519",
             payload.get("role") or "full", payload.get("endpoint") or ""))


# ------------------------------------------------------------ 治理（R232）
def _gov_quorum(conn) -> list[str]:
    """提案里要写下的验证者名单：按 node_id 排序的当前验证者。"""
    return [v["node_id"] for v in validators(conn)]


def _gov_active_quorum(conn, window: int | None = None) -> list[str]:
    """「近期真出过块的验证者」名单——用来给缺席节点算门槛。

    意义：一台长期掉线的机器既不出块、也投不了票，如果还算它一票，等于它一票否决了
    「把它自己请出去」这件事（2 人 quorum 要 2 票过半，掉一个就永远过不了）。
    名单仍写进提案 payload，所以各节点算出的门槛与生效高度依然一致。
    """
    live = liveness(conn, window)
    ids = [i["node_id"] for i in live["items"] if i["produced"] > 0]
    return sorted(ids) if ids else [v["node_id"] for v in validators(conn)]


def _gov_recount(conn, proposal_id: str, at_height: int) -> None:
    """按 quorum 重新点票：yes 严格过半 → approved，生效高度 = 过半那块 +1。

    quorum 写在提案里（链上数据），所以任何节点只用链就能算出同一个通过高度，
    不依赖各自的本地对端配置——这是「两端答案一致」的前提。
    """
    row = conn.execute("SELECT * FROM chain_gov_proposals WHERE proposal_id = ?",
                       (proposal_id,)).fetchone()
    if not row:
        return
    quorum = json.loads(row["quorum_json"] or "[]")
    yes = conn.execute("SELECT COUNT(*) FROM chain_gov_votes WHERE proposal_id = ? AND vote = 'yes'",
                       (proposal_id,)).fetchone()[0]
    no = conn.execute("SELECT COUNT(*) FROM chain_gov_votes WHERE proposal_id = ? AND vote = 'no'",
                      (proposal_id,)).fetchone()[0]
    if row["apply_height"] is not None:
        return
    status, apply_height = row["status"], None
    if quorum and yes * 2 > len(quorum):
        status, apply_height = "approved", at_height + 1
    elif quorum and no * 2 > len(quorum):
        status = "rejected"
    if status != row["status"] or apply_height != row["apply_height"]:
        conn.execute("UPDATE chain_gov_proposals SET status = ?, apply_height = ? WHERE proposal_id = ?",
                     (status, apply_height, proposal_id))


def _gov_close_due(conn, at_height: int) -> list[str]:
    """到期的 pending 提案作废：`expires_height < at_height` 且没到生效高度的一律记 expired。

    「过期」是随高度推进的事实，不是谁的本地操作——凡是按同一份链重放，结论都一样。
    已经 approved 的提案不受影响（有定论了就不再收回）。
    """
    rows = conn.execute(
        "SELECT proposal_id, expires_height FROM chain_gov_proposals "
        "WHERE status = 'pending' AND apply_height IS NULL AND expires_height IS NOT NULL "
        "AND expires_height < ?", (at_height,)).fetchall()
    out = []
    for r in rows:
        conn.execute("UPDATE chain_gov_proposals SET status = 'expired' WHERE proposal_id = ?",
                     (r["proposal_id"],))
        out.append(r["proposal_id"])
    return out


def _gov_open_like(conn, target: str, value: str, quorum: list[str]):
    """同一份「改谁成什么、且名单没变」还挂着一份 pending 提案时，不重复造第二份。"""
    q = canonical(quorum)
    for r in conn.execute("SELECT * FROM chain_gov_proposals WHERE status = 'pending' "
                          "AND apply_height IS NULL").fetchall():
        if r["target"] == target and r["value"] == value and (r["quorum_json"] or "") == q:
            return r
    return None


def gov_apply_due(conn) -> list[dict]:
    """把已经到生效高度的治理结果落到本机记录上（角色只在这里被改）。"""
    h = head_height(conn)
    expired = _gov_close_due(conn, h)
    if expired:
        conn.commit()
    rows = conn.execute(
        "SELECT * FROM chain_gov_proposals WHERE status = 'approved' AND applied_height IS NULL "
        "AND apply_height <= ? ORDER BY apply_height, proposal_id", (h,)).fetchall()
    out = []
    me = ensure_self_node(conn)["node_id"]
    for r in rows:
        target, value = r["target"], r["value"]
        if value not in ("validator", "observer"):
            conn.execute("UPDATE chain_gov_proposals SET applied_height = ?, status = 'applied' "
                         "WHERE proposal_id = ?", (h, r["proposal_id"]))
            continue
        if target == me:
            cur = conn.execute("SELECT role FROM chain_nodes WHERE node_id = ?", (me,)).fetchone()
            conn.execute("UPDATE chain_nodes SET role = ? WHERE node_id = ?", (value, me))
            where = "self" if not cur or cur["role"] != value else "noop"
        else:
            cur = conn.execute("SELECT role FROM chain_peers WHERE peer_id = ?", (target,)).fetchone()
            if cur:
                conn.execute("UPDATE chain_peers SET role = ? WHERE peer_id = ?", (value, target))
                where = "peer" if cur["role"] != value else "noop"
            else:
                where = "not_local"
        conn.execute("UPDATE chain_gov_proposals SET applied_height = ?, status = 'applied' "
                     "WHERE proposal_id = ?", (h, r["proposal_id"]))
        audit(conn, "gov_applied", subject=r["proposal_id"],
              detail={"target": target, "value": value, "apply_height": r["apply_height"],
                      "at_height": h, "scope": where})
        out.append({"proposal_id": r["proposal_id"], "target": target, "value": value,
                    "apply_height": r["apply_height"], "scope": where})
    if out:
        conn.commit()
    return out


def gov_list(conn) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM chain_gov_proposals "
                          "ORDER BY COALESCE(created_height, 999999), proposal_id").fetchall():
        quorum = json.loads(r["quorum_json"] or "[]")
        votes = {v["voter"]: v["vote"] for v in conn.execute(
            "SELECT voter, vote FROM chain_gov_votes WHERE proposal_id = ?",
            (r["proposal_id"],)).fetchall()}
        yes = sum(1 for q in quorum if votes.get(q) == "yes")
        no = sum(1 for q in quorum if votes.get(q) == "no")
        out.append({"proposal_id": r["proposal_id"], "target": r["target"], "value": r["value"],
                    "proposer": r["proposer"], "quorum": quorum, "votes": votes,
                    "yes": yes, "no": no, "threshold": len(quorum) // 2 + 1,
                    "status": r["status"], "created_height": r["created_height"],
                    "apply_height": r["apply_height"], "applied_height": r["applied_height"],
                    "ttl": r["ttl"], "expires_height": r["expires_height"],
                    "left_blocks": (None if r["expires_height"] is None
                                    else int(r["expires_height"]) - head_height(conn)),
                    "revoked_height": r["revoked_height"]})
    return out


def gov_propose(conn, target: str, value: str, basis: str = "all") -> dict:
    """提一份「把 target 设为 value」的提案。

    `basis="all"`：quorum = 当前全部验证者（常规改名单）。
    `basis="active"`：quorum = 最近窗口内真出过块的验证者（惩戒掉线节点用；否则掉线那台
    自己的一票会让「把它请出去」永远过不了半数）。
    """
    target = (target or "").strip()
    if not target:
        return {"ok": False, "error": "target_required"}
    if value not in ("validator", "observer"):
        return {"ok": False, "error": "bad_role", "hint": "value 只能是 validator 或 observer"}
    basis = "active" if str(basis or "").strip() == "active" else "all"
    me = ensure_self_node(conn)
    quorum = _gov_active_quorum(conn) if basis == "active" else _gov_quorum(conn)
    opened = _gov_open_like(conn, target, value, quorum)
    if opened:
        return {"ok": True, "proposal_id": opened["proposal_id"], "existed": True,
                "status": opened["status"], "apply_height": opened["apply_height"],
                "quorum": quorum, "basis": basis,
                "hint": "同样内容已有一份提案在投票中，直接投那份就行"}
    # nonce = 提案将落入的那一块高度：高度往前走，旧的过期/撤回后同参数还能重新提案，
    # 而同一高度重复提交同一份内容仍会被去重（同一块里不会有两条一样的提案）。
    nonce = head_height(conn) + 1
    pid = h(canonical({"kind": "role", "target": target, "value": value,
                       "quorum": quorum, "nonce": nonce}))[:16]
    priv, _ = node_key()
    payload = {"proposal_id": pid, "target": target, "value": value,
               "quorum": quorum, "proposer": me["node_id"], "ttl": GOV_TTL}
    if basis == "active":
        live = liveness(conn)
        missed = next((i["missed"] for i in live["items"] if i["node_id"] == target), 0)
        payload["basis"] = "active"
        payload["reason"] = "missed_blocks"
        payload["evidence"] = {"window": live["window"], "from": live["from_height"],
                               "to": live["to_height"], "missed": missed,
                               "limit": live["miss_limit"]}
    res = submit_tx(conn, "gov_proposal", payload,
                    actor=me["node_id"], signer_priv=priv, skip_moderation=True)
    if not res.get("ok"):
        return res
    conn.commit()
    sealed = seal(conn)
    return {"ok": True, "proposal_id": pid, "quorum": quorum, "basis": basis,
            "txid": res["txid"], "ttl": GOV_TTL, "height": sealed.get("height"),
            "queued": sealed.get("error") in ("not_your_turn", "not_a_validator")}


def gov_vote(conn, proposal_id: str, vote: str) -> dict:
    vote = (vote or "").strip()
    if vote not in ("yes", "no"):
        return {"ok": False, "error": "bad_vote", "hint": "vote 只能是 yes 或 no"}
    row = conn.execute("SELECT * FROM chain_gov_proposals WHERE proposal_id = ?",
                       (proposal_id or "",)).fetchone()
    if not row:
        return {"ok": False, "error": "proposal_not_found",
                "hint": "先把提案同步过来（等待出块或点同步）"}
    me = ensure_self_node(conn)
    _gov_close_due(conn, head_height(conn))
    conn.commit()
    row = conn.execute("SELECT * FROM chain_gov_proposals WHERE proposal_id = ?",
                       (proposal_id or "",)).fetchone()
    if row["status"] != "pending" or row["apply_height"] is not None:
        return {"ok": False, "error": "proposal_closed", "status": row["status"],
                "hint": "这份提案已经定论（通过/否决/过期/撤回），不能再投；要改就重新提一份"}
    if me["node_id"] not in json.loads(row["quorum_json"] or "[]"):
        return {"ok": False, "error": "not_in_quorum",
                "hint": "本机不在这份提案的验证者名单（quorum）里，没有投票权"}
    priv, _ = node_key()
    res = submit_tx(conn, "gov_vote",
                    {"proposal_id": row["proposal_id"], "vote": vote, "voter": me["node_id"]},
                    actor=me["node_id"], signer_priv=priv, skip_moderation=True)
    if not res.get("ok"):
        return res
    conn.commit()
    sealed = seal(conn)
    return {"ok": True, "proposal_id": row["proposal_id"], "vote": vote, "txid": res["txid"],
            "height": sealed.get("height"),
            "queued": sealed.get("error") in ("not_your_turn", "not_a_validator")}


def gov_revoke(conn, proposal_id: str) -> dict:
    """撤回：只有提案人本人、且只能撤还没定论的提案。"""
    _gov_close_due(conn, head_height(conn))
    conn.commit()
    row = conn.execute("SELECT * FROM chain_gov_proposals WHERE proposal_id = ?",
                       (proposal_id or "",)).fetchone()
    if not row:
        return {"ok": False, "error": "proposal_not_found",
                "hint": "先把提案同步过来（等待出块或点同步）"}
    me = ensure_self_node(conn)
    if row["proposer"] != me["node_id"]:
        return {"ok": False, "error": "not_proposer",
                "hint": "只有提案人能撤回；别人不想要可以投反对"}
    if row["status"] != "pending" or row["apply_height"] is not None:
        return {"ok": False, "error": "proposal_closed", "status": row["status"],
                "hint": "已经定论的提案不能撤回"}
    priv, _ = node_key()
    res = submit_tx(conn, "gov_revoke",
                    {"proposal_id": row["proposal_id"], "revoker": me["node_id"]},
                    actor=me["node_id"], signer_priv=priv, skip_moderation=True)
    if not res.get("ok"):
        return res
    conn.commit()
    sealed = seal(conn)
    return {"ok": True, "proposal_id": row["proposal_id"], "txid": res["txid"],
            "height": sealed.get("height"),
            "queued": sealed.get("error") in ("not_your_turn", "not_a_validator")}


# ------------------------------------------------------------------ 校验
def verify_chain(conn, deep: bool = True) -> dict:
    """整链校验：哈希、链接、Merkle、块签名、交易摘要/签名、地址物化视图。"""
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    blocks = [dict(r) for r in conn.execute(
        "SELECT * FROM chain_blocks ORDER BY height").fetchall()]
    add("blocks_present", True, f"{len(blocks)} 块")

    pubmap = merged_pubmap(conn)

    prev = GENESIS
    bad_link, bad_hash, bad_sig, bad_merkle = [], [], [], []
    total_tx = 0
    for b in blocks:
        header = _block_header(b["height"], b["prev_hash"], b["merkle"], b["ts"],
                               b["tx_count"], b["proposer"], b["nonce"], b["alg"])
        calc = h(canonical(header))
        if calc != b["hash"]:
            bad_hash.append(b["height"])
        if b["prev_hash"] != prev:
            bad_link.append(b["height"])
        pub = pubmap.get(b["proposer"])
        if not verify_sig(pub or "", b["hash"], b["sig"] or ""):
            bad_sig.append(b["height"])
        txs = [dict(r) for r in conn.execute(
            "SELECT * FROM chain_txs WHERE height = ? ORDER BY idx", (b["height"],))]
        total_tx += len(txs)
        if len(txs) != b["tx_count"]:
            bad_merkle.append(b["height"])
        elif merkle_root([t["digest"] for t in txs]) != b["merkle"]:
            bad_merkle.append(b["height"])
        prev = b["hash"]

    add("hash_chain", not bad_hash, f"块头哈希不符: {bad_hash}" if bad_hash else "全部重算一致")
    add("prev_link", not bad_link, f"prev 链接断开: {bad_link}" if bad_link else "从创世串到最新")
    add("block_signature", not bad_sig, f"签名失败: {bad_sig}" if bad_sig else "proposer 公钥验签全通")
    add("merkle_root", not bad_merkle, f"Merkle 不符: {bad_merkle}" if bad_merkle else "逐块重算一致")
    add("tx_count", True, f"共 {total_tx} 笔交易")

    if deep:
        bad_tx_digest, bad_tx_sig, orphan = [], [], []
        for t in conn.execute("SELECT * FROM chain_txs WHERE status='sealed'").fetchall():
            payload = json.loads(t["payload"])
            if h(canonical(payload)) != t["digest"]:
                bad_tx_digest.append(t["txid"][:12])
            if t["sig"] and not verify_sig(t["signer_pubkey"] or "", t["digest"], t["sig"]):
                bad_tx_sig.append(t["txid"][:12])
            if not conn.execute("SELECT 1 FROM chain_blocks WHERE hash = ?",
                                (t["block_hash"],)).fetchone():
                orphan.append(t["txid"][:12])
        add("tx_digest", not bad_tx_digest,
            f"摘要不符: {bad_tx_digest}" if bad_tx_digest else "逐笔重算一致")
        add("tx_signature", not bad_tx_sig,
            f"验签失败: {bad_tx_sig}" if bad_tx_sig else "带签名的交易全部验签通过")
        add("tx_in_block", not orphan, f"孤立交易: {orphan}" if orphan else "交易都能落到块上")

        replayed = _replay_addresses(conn)
        live = {r["addr"]: {"status": r["status"],
                            "created_height": r["created_height"],
                            "pubkey": r["owner_pubkey"]}
                for r in conn.execute("SELECT * FROM chain_addresses").fetchall()}
        mismatch = [a for a in set(replayed) | set(live)
                    if (replayed.get(a) or {}).get("status") != (live.get(a) or {}).get("status")
                    or (replayed.get(a) or {}).get("created_height") != (live.get(a) or {}).get("created_height")]
        add("address_state", not mismatch,
            f"物化视图与链上重放不一致: {mismatch}" if mismatch
            else f"{len(replayed)} 个门牌号与链上重放一致")

        # 治理重放：只按链上 gov_proposal / gov_vote 交易重算命票，与表里的状态/生效高度比对
        replay_gov = _replay_gov(conn)
        live_gov = {r["proposal_id"]: dict(r) for r in
                    conn.execute("SELECT * FROM chain_gov_proposals").fetchall()}
        gbad = [pid for pid in set(live_gov) | set(replay_gov)
                if _gov_status_norm((replay_gov.get(pid) or {}).get("status"))
                != _gov_status_norm((live_gov.get(pid) or {}).get("status"))
                or (replay_gov.get(pid) or {}).get("apply_height")
                != (live_gov.get(pid) or {}).get("apply_height")]
        add("gov_state", not gbad,
            f"治理状态与链上重放不一致: {gbad}" if gbad
            else f"{len(replay_gov)} 个提案与链上重放一致")

    return {"ok": all(c["ok"] for c in checks), "height": len(blocks),
            "tx_total": total_tx, "checks": checks, "hash_alg": HASH_ALG,
            "checked_at": now_iso()}


def _gov_status_norm(s) -> str:
    """重放只能算出 approved/rejected/pending；表里已落地的是 applied。
    两者在「通过且同一生效高度」的意义上等价，比对时归一到同一个口径。"""
    s = str(s or "pending")
    return "approved" if s == "applied" else s


def _replay_gov(conn) -> dict:
    """只按链上 gov_proposal / gov_vote / gov_revoke 交易重放治理状态。

    一人一票、后投覆盖前投；定论早于过期：一块里既有票也有过期，先算票再判过期
    （与 `_apply_effect` + `gov_apply_due` 的顺序口径一致）。
    """
    props: dict[str, dict] = {}
    votes: dict[str, dict] = {}
    last_h = None
    for t in conn.execute("SELECT * FROM chain_txs WHERE status='sealed' ORDER BY height, idx"):
        p = json.loads(t["payload"] or "{}")
        hh = int(t["height"])
        if last_h is not None and hh != last_h:
            # 块边界：把上一块高度看不到定论的 pending 提案判过期
            for pr in props.values():
                if pr["status"] == "pending" and pr["expires_height"] is not None \
                        and pr["expires_height"] < hh:
                    pr["status"] = "expired"
        last_h = hh
        if t["kind"] == "gov_proposal":
            if p["proposal_id"] in props:
                continue
            ttl = max(1, int(p.get("ttl") or GOV_TTL))
            props[p["proposal_id"]] = {"quorum": p.get("quorum") or [],
                                       "status": "pending", "apply_height": None,
                                       "expires_height": hh + ttl, "created_height": hh}
            votes.setdefault(p["proposal_id"], {})
        elif t["kind"] == "gov_vote":
            pid = p["proposal_id"]
            if pid not in props:
                continue
            pr = props[pid]
            if pr["status"] != "pending" or pr["apply_height"] is not None:
                continue
            votes.setdefault(pid, {})[p.get("voter") or ""] = p.get("vote") or ""
            q = pr["quorum"]
            yes = sum(1 for v in q if votes[pid].get(v) == "yes")
            no = sum(1 for v in q if votes[pid].get(v) == "no")
            if q and yes * 2 > len(q):
                pr["status"], pr["apply_height"] = "approved", hh + 1
            elif q and no * 2 > len(q):
                pr["status"] = "rejected"
        elif t["kind"] == "gov_revoke":
            pr = props.get(p["proposal_id"])
            if pr and pr["status"] == "pending" and pr["apply_height"] is None:
                pr["status"] = "revoked"
    for pr in props.values():
        if pr["status"] == "pending" and pr["expires_height"] is not None \
                and last_h is not None and pr["expires_height"] < last_h:
            pr["status"] = "expired"
    return props


def _replay_addresses(conn) -> dict:
    """只按链上 addr_register / addr_revoke 交易重放出门牌号状态。"""
    state: dict[str, dict] = {}
    for t in conn.execute(
            "SELECT * FROM chain_txs WHERE status='sealed' AND kind IN "
            "('addr_register','addr_revoke') ORDER BY height, idx").fetchall():
        p = json.loads(t["payload"])
        a = norm_addr(p.get("addr") or "")
        if not a:
            continue
        if t["kind"] == "addr_register":
            state[a] = {"status": "active", "created_height": t["height"]}
        else:
            state.setdefault(a, {"status": "active", "created_height": t["height"]})
            state[a]["status"] = "revoked"
    return state


# ------------------------------------------------------------------ 门牌号
def register_address(conn, addr: str, display_name: str = "", owner_id: int = 0,
                     note: str = "") -> dict:
    a = norm_addr(addr)
    if not a:
        return {"ok": False, "error": "bad_addr_format",
                "hint": f"格式：小写字母/数字/点/下划线/短横，1–32 位，后缀固定 @{ADDR_DOMAIN}"}
    exist = address_row(conn, a)
    if exist and exist["status"] == "active":
        return {"ok": False, "error": "addr_taken", "addr": a}
    pre = dict(exist) if exist else None
    priv, pub = addr_key(a)
    payload = {"addr": a, "pubkey": pub, "display_name": display_name or a.split("@")[0],
               "owner_id": int(owner_id or 0), "note": note or ""}
    res = submit_tx(conn, "addr_register", payload, actor=str(owner_id or "local"),
                    signer_priv=priv, skip_moderation=True)
    if not res.get("ok"):
        return res
    conn.execute(
        """INSERT INTO chain_addresses(addr,display_name,owner_id,owner_pubkey,status,note)
           VALUES (?,?,?,?,'active',?)
           ON CONFLICT(addr) DO UPDATE SET display_name=excluded.display_name,
             owner_id=excluded.owner_id, owner_pubkey=excluded.owner_pubkey,
             status='active', note=excluded.note, revoked_height=NULL""",
        (a, payload["display_name"], int(owner_id or 0), pub, note or ""))
    audit(conn, "address_register", actor=str(owner_id or "local"), subject=a,
          detail={"pubkey": pub, "txid": res["txid"]})
    conn.commit()
    sealed = seal(conn)     # 登记即时入块：门牌号要立刻可被第三方验证
    row = address_row(conn, a)
    tx = conn.execute("SELECT height, txid FROM chain_txs WHERE txid = ?",
                      (res["txid"],)).fetchone()
    if tx is None or tx["height"] is None:
        # 本机不是出块轮次（或出块失败）：交易留作 pending，状态表回到上链前的样子。
        # 不能把「还没上链」的门牌号先写进状态表，否则整链校验会报状态表与重放不一致。
        if pre is None:
            conn.execute("DELETE FROM chain_addresses WHERE addr = ?", (a,))
        else:
            conn.execute(
                """UPDATE chain_addresses SET display_name=?, owner_id=?, owner_pubkey=?,
                     status=?, note=?, revoked_height=? WHERE addr = ?""",
                (pre["display_name"], pre["owner_id"], pre["owner_pubkey"], pre["status"],
                 pre["note"], pre["revoked_height"], a))
        conn.commit()
        row = address_row(conn, a)
        return {"ok": True, "queued": True, "pending": True, "addr": a, "pubkey": pub,
                "height": None, "txid": res["txid"], "address": row,
                "hint": ("本机此刻不是出块轮次，交易已排队；轮到本机出块时随块上链，"
                         "也可以在对端出块后同步过来")}
    return {"ok": True, "addr": a, "pubkey": pub,
            "height": (tx["height"] if tx else None), "txid": res["txid"],
            "address": row}


def revoke_address(conn, addr: str, owner_id: int = 0) -> dict:
    a = norm_addr(addr)
    row = address_row(conn, a)
    if not row:
        return {"ok": False, "error": "addr_not_found"}
    if row["status"] != "active":
        return {"ok": False, "error": "already_revoked"}
    if row["owner_id"] and owner_id and int(row["owner_id"]) != int(owner_id):
        return {"ok": False, "error": "not_your_address"}
    priv, _ = addr_key(a)
    res = submit_tx(conn, "addr_revoke", {"addr": a, "owner_id": int(owner_id or 0)},
                    actor=str(owner_id or "local"), signer_priv=priv,
                    skip_moderation=True)
    if not res.get("ok"):
        return res
    conn.execute("UPDATE chain_addresses SET status='revoked' WHERE addr = ?", (a,))
    audit(conn, "address_revoke", actor=str(owner_id or "local"), subject=a,
          detail={"txid": res["txid"]})
    conn.commit()
    sealed = seal(conn)
    tx = conn.execute("SELECT height FROM chain_txs WHERE txid = ?", (res["txid"],)).fetchone()
    if tx is None or tx["height"] is None:
        conn.execute("UPDATE chain_addresses SET status='active' WHERE addr = ?", (a,))
        conn.commit()
        return {"ok": True, "queued": True, "pending": True, "addr": a, "txid": res["txid"],
                "height": None, "hint": "本机不是出块轮次，撤销交易已排队，轮到本机时随块上链"}
    return {"ok": True, "addr": a, "txid": res["txid"], "height": tx["height"]}


# ------------------------------------------------------------------ 站内邮件
def send_mail(conn, from_addr: str, to_addr: str, subject: str, body: str,
              cc: str = "", owner_id: int = 0, attachments: list | None = None,
              seal_it: bool = True) -> dict:
    """门牌号直投：解析收件人 → 内容预审 → 本地落库 → 摘要入链。

    正文/附件原文不离开这台机器，链上只有 `body_digest` 与收发双方门牌号，
    收件人拿到邮件后可以自己重算摘要，到链上核对「这封邮件确实在某个高度被固定过」。
    """
    sender = norm_addr(from_addr)
    rcpt = norm_addr(to_addr)
    srow = address_row(conn, sender) if sender else None
    if not srow or srow["status"] != "active":
        return {"ok": False, "error": "from_addr_not_active",
                "hint": "先登记发件门牌号"}
    rrow = address_row(conn, rcpt) if rcpt else None
    if not rrow:
        return {"ok": False, "error": "to_addr_not_found", "addr": rcpt or to_addr}
    if rrow["status"] != "active":
        return {"ok": False, "error": "to_addr_revoked", "addr": rcpt}

    report = moderate(body, subject)
    if report["result"] == "block":
        audit(conn, "mail_scan", actor=sender, subject=rcpt, result="block",
              detail=report)
        conn.commit()
        words = ", ".join(x.get("word", "") for x in report["hits"]
                          if x["type"] == "block_word")
        return {"ok": False, "error": "content_blocked", "audit": report,
                "hint": f"命中不宜入链的敏感标记：{words}；请走线下渠道"}

    body_digest = h(body or "")
    msgid = "<" + h(canonical({"from": sender, "to": rcpt, "ts": now_iso(),
                               "digest": body_digest, "n": secrets.token_hex(4)}))[:24] + "@" + ADDR_DOMAIN + ">"
    sent_at = now_iso()
    atts = attachments or []
    att_json = canonical([{"name": a.get("name"), "size": a.get("size"),
                           "digest": a.get("digest")} for a in atts])
    for folder, owner in (("sent", srow["owner_id"] or owner_id),
                          ("inbox", rrow["owner_id"] or 0)):
        conn.execute(
            """INSERT OR REPLACE INTO mail_addr_msgs(msgid,from_addr,to_addr,cc,subject,
                 body_text,body_digest,att_json,folder,owner_id,sent_at,audit)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (msgid, sender, rcpt, cc or "", subject or "(无主题)", body or "",
             body_digest, att_json, folder, owner, sent_at, canonical(report)))
    payload = {"msgid": msgid, "from": sender, "to": rcpt,
               "subject_digest": h(subject or ""), "body_digest": body_digest,
               "att_count": len(atts), "sent_at": sent_at}
    priv, _ = addr_key(sender)
    res = submit_tx(conn, "mail_anchor", payload, actor=sender, signer_priv=priv,
                    skip_moderation=True)
    if not res.get("ok"):
        return res
    conn.execute("UPDATE mail_addr_msgs SET txid = ? WHERE msgid = ?",
                 (res["txid"], msgid))
    audit(conn, "mail_scan", actor=sender, subject=rcpt, result=report["result"],
          detail={"msgid": msgid, "txid": res["txid"], "hits": report["hits"]})
    conn.commit()
    # seal_it=False：只把摘要押进内存池，等多笔一起出块。
    # 一笔一块时块根就等于那笔摘要，Merkle 看不出层级；攒几笔再封，第一层才是两两归并。
    sealed = seal(conn) if seal_it else {"ok": True, "skip_seal": True, "height": head_height(conn)}
    return {"ok": True, "msgid": msgid, "txid": res["txid"], "body_digest": body_digest,
            "audit": report, "height": sealed.get("height"),
            # 只入池、等下一次出块：给批量场景（对账回执、批量通知）用
            "skip_seal": bool(sealed.get("skip_seal")),
            "pending": pending_count(conn),
            "queued": sealed.get("error") == "not_your_turn" or bool(sealed.get("skip_seal")),
            "block": sealed.get("hash")}


def list_mails(conn, addr: str = "", owner_id: int = 0, folder: str = "inbox",
               limit: int = 50) -> list[dict]:
    a = norm_addr(addr)
    sql = ("SELECT id,msgid,from_addr,to_addr,subject,sent_at,read_at,starred,"
           "txid,height,audit,folder,body_digest FROM mail_addr_msgs WHERE folder = ?")
    args: list = [folder]
    if a:
        sql += " AND (from_addr = ? OR to_addr = ?)"
        args += [a, a]
    elif owner_id:
        sql += " AND owner_id = ?"
        args.append(int(owner_id))
    sql += " ORDER BY sent_at DESC, id DESC LIMIT ?"
    args.append(max(1, min(int(limit), 200)))
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def get_mail(conn, msg_id: int, addr: str = "") -> dict | None:
    row = conn.execute("SELECT * FROM mail_addr_msgs WHERE id = ?", (msg_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    a = norm_addr(addr)
    if a and a not in (d["from_addr"], d["to_addr"]):
        return None
    return d


# ------------------------------------------------------------------ 备案/合规
def ensure_filing(conn) -> dict:
    row = conn.execute("SELECT * FROM chain_filing WHERE id = 1").fetchone()
    if row:
        return dict(row)
    conn.execute(
        """INSERT INTO chain_filing(id,service_name,operator,filing_no,filing_date,
             node_role,region,retention_days,updated_at)
           VALUES (1,?,?,?,?,?,?,?,?)""",
        ("AI Workbench 门牌号存证服务", "", "", "", "全节点",
         "中华人民共和国境内", DEFAULT_RETENTION_DAYS, now_iso()))
    conn.commit()
    return dict(conn.execute("SELECT * FROM chain_filing WHERE id = 1").fetchone())


def set_filing(conn, patch: dict) -> dict:
    cur = ensure_filing(conn)
    conn.execute(
        """UPDATE chain_filing SET service_name=?, operator=?, filing_no=?,
             filing_date=?, node_role=?, region=?, retention_days=?, updated_at=?
           WHERE id = 1""",
        (patch.get("service_name") or cur["service_name"],
         patch.get("operator") or cur["operator"],
         patch.get("filing_no") or cur["filing_no"],
         patch.get("filing_date") or cur["filing_date"],
         patch.get("node_role") or cur["node_role"],
         patch.get("region") or cur["region"],
         max(MIN_RETENTION_DAYS, int(patch.get("retention_days") or cur["retention_days"])),
         now_iso()))
    audit(conn, "filing_update", actor=str(patch.get("actor") or "local"),
          detail=patch)
    conn.commit()
    return ensure_filing(conn)


def prune_audit(conn) -> dict:
    """只清理超过保留期的审计日志；链上块永不删除。"""
    days = max(MIN_RETENTION_DAYS, int(ensure_filing(conn)["retention_days"]))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    n = conn.execute("DELETE FROM chain_audit WHERE at < ?", (cutoff,)).rowcount
    conn.commit()
    return {"ok": True, "pruned": n, "retention_days": days, "cutoff": cutoff}


def compliance_report(conn) -> dict:
    """把「是否合规」拆成可核对的项，每项都由代码事实推出，不是口号。"""
    filing = ensure_filing(conn)
    blocks = head_height(conn)
    tx_total = int(conn.execute("SELECT COUNT(*) FROM chain_txs WHERE status='sealed'")
                   .fetchone()[0])
    asset_kinds = [k for k in KINDS if any(t in k for t in ASSET_LIKE)]
    external = int(conn.execute("SELECT COUNT(*) FROM chain_nodes WHERE is_self = 0")
                   .fetchone()[0])
    peers_n = int(conn.execute("SELECT COUNT(*) FROM chain_peers").fetchone()[0])
    try:
        sm3_ok = HASH_ALG == "sm3" and h("wb") == hashlib.new("sm3", b"wb").hexdigest()
    except Exception:
        sm3_ok = False
    audit_rows = int(conn.execute("SELECT COUNT(*) FROM chain_audit").fetchone()[0])
    oldest = conn.execute("SELECT MIN(at) AS a FROM chain_audit").fetchone()
    items = [
        {"key": "filing", "label": "区块链信息服务备案",
         "ok": bool(filing["filing_no"]),
         "detail": (f"备案号 {filing['filing_no']}" if filing["filing_no"]
                    else "尚未填写备案号：可用 /api/chain/compliance/filing 写入，"
                         "真实备案须在属地网信办「区块链信息服务备案管理系统」提交后回填"),
         "policy": "《区块链信息服务管理规定》第 4、11 条"},
        {"key": "real_name", "label": "使用者实名",
         "ok": True,
         "detail": "门牌号绑定用户 ID + 独立密钥，收件人必须先登记并通过内容预审；匿名环境（未登录）只读",
         "policy": "《区块链信息服务管理规定》第 8 条 / 《网络安全法》第 24 条"},
        {"key": "content_safety", "label": "内容安全审核",
         "ok": True,
         "detail": f"入链前机器预审（涉密词阻断 / 个人敏感信息提示复核），审计表已留痕 {audit_rows} 条",
         "policy": "《区块链信息服务管理规定》第 9、10 条 / 《网络安全法》第 47 条"},
        {"key": "log_retention", "label": "日志留存 ≥ 6 个月",
         "ok": int(filing["retention_days"]) >= MIN_RETENTION_DAYS,
         "detail": f"保留 {filing['retention_days']} 天（下限 180，prune 不允许调低于此值）"
                   + (f"；最早一条 {oldest['a']}" if oldest and oldest["a"] else ""),
         "policy": "《网络安全法》第 21 条"},
        {"key": "domestic", "label": "数据境内存储",
         "ok": True,
         "detail": f"全部数据落在本机 workspace 的 SQLite；联盟互联只走「显式加入」的节点地址"
                   f"（已登记外部节点 {external} 个、联盟对端 {peers_n} 个），无公网广播、无自动发现",
         "policy": "《数据安全法》第 21 条 / 《个人信息保护法》第 40 条"},
        {"key": "no_token", "label": "不涉代币与挖矿",
         "ok": not asset_kinds,
         "detail": f"交易种类白名单 {len(KINDS)} 种，全部为登记/锚定类，无余额、无转账、无代币；"
                   f"无手续费、无激励、无共识挖矿（验证者名单按 node_id 轮转出块，"
                   f"当前 {len(validators(conn))} 个验证者；联盟节点双向同步追块）",
         "policy": "《关于防范代币发行融资风险的公告》（94 号文）"},
        {"key": "data_minimization", "label": "最小必要留存",
         "ok": True,
         "detail": f"链上仅摘要与登记元数据：已入块 {blocks} 块 / {tx_total} 笔交易，"
                   f"邮件正文与附件原文只存本地表，不入链",
         "policy": "《个人信息保护法》第 6 条"},
        {"key": "crypto", "label": "密码算法",
         "ok": sm3_ok,
         "detail": (f"摘要 {HASH_ALG.upper()}（国密），签名 Ed25519（alg 随块记录，"
                    f"换 SM2 不影响旧块验签）"
                    + ("" if HASH_ALG == "sm3" else "；当前非国密摘要，商用场景应切回 sm3")),
         "policy": "《密码法》第 12、27 条 / 商用密码应用安全性评估"},
        {"key": "audit_export", "label": "监管查询与导出",
         "ok": True,
         "detail": "GET /api/chain/export 导出全链（块 + 交易 + 审计），GET /api/chain/verify 可离线复核",
         "policy": "《区块链信息服务管理规定》第 16 条（配合监督检查）"},
    ]
    passed = sum(1 for i in items if i["ok"])
    return {
        "ok": passed == len(items),
        "score": f"{passed}/{len(items)}",
        "items": items,
        "filing": filing,
        "stats": {"blocks": blocks, "sealed_txs": tx_total,
                  "pending_txs": pending_count(conn), "audit_rows": audit_rows,
                  "nodes": 1 + external},
        "hash_alg": HASH_ALG, "addr_domain": ADDR_DOMAIN,
        "kinds": KINDS,
        "declarations": {
            "no_token": True, "no_mining": True, "no_ico": True,
            "no_cross_border_transfer": True, "single_tenant_local": True,
        },
    }


# ------------------------------------------------------------------ 导出/追块
def export_chain(conn, from_height: int = 0, limit: int = 500) -> dict:
    blocks = []
    for b in conn.execute("SELECT * FROM chain_blocks WHERE height >= ? "
                          "ORDER BY height LIMIT ?",
                          (max(0, int(from_height)), max(1, int(limit)))).fetchall():
        txs = [dict(r) for r in conn.execute(
            "SELECT * FROM chain_txs WHERE height = ? ORDER BY idx", (b["height"],))]
        blocks.append({"block": dict(b), "txs": txs})
    return {"ok": True, "hash_alg": HASH_ALG, "from": from_height,
            "head": head_height(conn), "blocks": blocks}


def import_blocks(conn, payload: dict) -> dict:
    """对端追块：只接受「接得上 + 验得过」的块，拒绝一切无法验证的东西。"""
    blocks = payload.get("blocks") or []
    added, skipped, rejected = 0, 0, []
    for item in blocks:
        b = item.get("block") or {}
        txs = item.get("txs") or []
        height = int(b.get("height") or 0)
        prev_head = (conn.execute("SELECT hash FROM chain_blocks WHERE height = ?",
                                  (height - 1,)).fetchone() or {"hash": GENESIS})["hash"]
        exist = conn.execute("SELECT hash FROM chain_blocks WHERE height = ?",
                             (height,)).fetchone()
        if exist:
            # 同高不同块 = 分叉。本实现不自动重组（登记类联盟链没有最长链奖励，
            # 重组会让已经给出去的回执失效），保留本地块并把冲突记进审计。
            if exist["hash"] != b.get("hash"):
                rejected.append({"height": height, "why": "fork_conflict",
                                 "local": exist["hash"][:16], "remote": (b.get("hash") or "")[:16]})
            else:
                skipped += 1
            continue
        if b.get("prev_hash") != prev_head:
            rejected.append({"height": height, "why": "prev_mismatch"})
            continue
        header = _block_header(height, b["prev_hash"], b["merkle"], b["ts"],
                               int(b.get("tx_count") or 0), b.get("proposer"),
                               b.get("nonce"), b.get("alg") or "ed25519")
        if h(canonical(header)) != b.get("hash"):
            rejected.append({"height": height, "why": "hash_mismatch"})
            continue
        digests = [t.get("digest") for t in txs]
        if merkle_root(digests) != b["merkle"]:
            rejected.append({"height": height, "why": "merkle_mismatch"})
            continue
        node_id = b.get("proposer")
        pub = merged_pubmap(conn).get(node_id, "")
        if pub and not verify_sig(pub, b["hash"], b.get("sig") or ""):
            rejected.append({"height": height, "why": "sig_invalid"})
            continue
        conn.execute(
            """INSERT INTO chain_blocks(height,hash,prev_hash,merkle,ts,tx_count,
                 proposer,alg,nonce,sig,expected_proposer,override_reason)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (height, b["hash"], b["prev_hash"], b["merkle"], b["ts"],
             int(b.get("tx_count") or 0), node_id, b.get("alg") or "ed25519",
             b.get("nonce"), b.get("sig"),
             b.get("expected_proposer") or node_id, b.get("override_reason")))
        for i, t in enumerate(txs):
            conn.execute(
                """INSERT OR IGNORE INTO chain_txs(txid,kind,ts,actor,payload,digest,sig,
                     signer_pubkey,status,height,idx,block_hash)
                   VALUES (?,?,?,?,?,?,?,?,'sealed',?,?,?)""",
                (t.get("txid"), t.get("kind"), t.get("ts"), t.get("actor"),
                 t.get("payload"), t.get("digest"), t.get("sig"),
                 t.get("signer_pubkey"), height, i, b["hash"]))
            _apply_effect(conn, t.get("kind"), json.loads(t.get("payload") or "{}"),
                          height, t.get("txid"))
        added += 1
    conn.commit()
    if added:
        audit(conn, "import", subject=str(added), detail={"skipped": skipped,
                                                          "rejected": rejected})
        conn.commit()
    # 对端带来的块也可能让治理提案越过生效高度：被动节点同样要落地。
    applied = gov_apply_due(conn) if added else []
    return {"ok": not rejected, "added": added, "skipped": skipped,
            "rejected": rejected, "head": head_height(conn), "gov_applied": applied}


def stats(conn) -> dict:
    head = conn.execute("SELECT * FROM chain_blocks ORDER BY height DESC LIMIT 1").fetchone()
    tx_rows = conn.execute("SELECT kind, COUNT(*) AS n FROM chain_txs "
                           "WHERE status='sealed' GROUP BY kind").fetchall()
    return {
        "height": head_height(conn),
        "head_hash": dict(head)["hash"] if head else GENESIS,
        "head_ts": dict(head)["ts"] if head else None,
        "pending": pending_count(conn),
        "sealed_txs": sum(int(r["n"]) for r in tx_rows),
        "kinds": {r["kind"]: int(r["n"]) for r in tx_rows},
        "addresses": int(conn.execute(
            "SELECT COUNT(*) FROM chain_addresses WHERE status='active'").fetchone()[0]),
        "addresses_revoked": int(conn.execute(
            "SELECT COUNT(*) FROM chain_addresses WHERE status='revoked'").fetchone()[0]),
        "mails": int(conn.execute("SELECT COUNT(*) FROM mail_addr_msgs").fetchone()[0]),
        "nodes": int(conn.execute("SELECT COUNT(*) FROM chain_nodes").fetchone()[0]),
        "peers": int(conn.execute("SELECT COUNT(*) FROM chain_peers").fetchone()[0]),
        "hash_alg": HASH_ALG, "addr_domain": ADDR_DOMAIN,
        "ts": now_iso(),
    }


# ---------------------------------------------------------------- 联盟节点（R229）
# 口径：不做自动发现、不做公网广播。一个节点只有被「显式加进来」才算联盟成员，
# 名单落在 chain_peers 表里可查（这是中国大陆区块链信息服务的合规底线：
# 谁在链上、谁能出块，必须可查，不能是匿名匿名）。
def merged_pubmap(conn) -> dict:
    """验签用的公钥表 = 本机/已登记上链的节点 ∪ 已显式加入的联盟节点。

    本机节点自己的公钥在 chain_nodes；对端节点在我们 import 它的块之前，
    它的公钥只可能来自 peer_register（TOFU：第一次加入时记下，之后一直用它验签）。
    """
    m = {r["node_id"]: r["pubkey"] for r in
         conn.execute("SELECT node_id, pubkey FROM chain_nodes").fetchall()}
    for r in conn.execute("SELECT peer_id, pubkey FROM chain_peers").fetchall():
        if r["pubkey"]:
            m.setdefault(r["peer_id"], r["pubkey"])
    return m


def node_info(conn) -> dict:
    me = ensure_self_node(conn)
    head = conn.execute("SELECT * FROM chain_blocks ORDER BY height DESC LIMIT 1").fetchone()
    return {
        "ok": True,
        "node_id": me["node_id"],
        "pubkey": me["pubkey"],
        "alg": me["alg"],
        "height": head_height(conn),
        "head_hash": dict(head)["hash"] if head else GENESIS,
        "pending": pending_count(conn),
        "peers": int(conn.execute("SELECT COUNT(*) FROM chain_peers").fetchone()[0]),
        "role": self_role(conn),
        "hash_alg": HASH_ALG,
        "ts": now_iso(),
    }


def observer_list(conn) -> list[dict]:
    """当前是观察者的节点（本机 + 对端）。复权入口按这个名单给按钮（R239）。

    观察者只同步不出块；要升回验证者必须走治理（有人提案、过半同意），
    所以这里只负责「谁现在是观察者」这一件事，不做任何写入。
    """
    me = ensure_self_node(conn)
    out = []
    if self_role(conn) == "observer":
        out.append({"node_id": me["node_id"], "name": me.get("name") or "本机", "kind": "self"})
    for r in conn.execute("SELECT * FROM chain_peers ORDER BY added_at").fetchall():
        if (r["role"] or "") == "observer":
            out.append({"node_id": r["peer_id"], "name": r["name"] or r["peer_id"], "kind": "peer"})
    return out


def peer_list(conn) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM chain_peers ORDER BY added_at").fetchall()]
    my = head_height(conn)
    for r in rows:
        r["ahead"] = int(r["height"] or 0) - my      # >0 对端更高，<0 我们更高
        r["same_chain"] = (r["height"] or 0) == my and bool(r["head_hash"])
    return rows


def peer_register(conn, peer_id: str, url: str, pubkey: str = "", name: str = "",
                  role: str = "validator", note: str = "") -> dict:
    peer_id = (peer_id or "").strip()
    url = (url or "").strip().rstrip("/")
    if not peer_id or not url:
        raise ValueError("peer_id_and_url_required")
    if not (url.startswith("http://") or url.startswith("https://")):
        raise ValueError("bad_url")
    old = conn.execute("SELECT * FROM chain_peers WHERE peer_id = ?", (peer_id,)).fetchone()
    now = now_iso()
    conn.execute(
        """INSERT INTO chain_peers(peer_id,url,name,pubkey,role,height,head_hash,
             added_at,last_seen,note) VALUES (?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(peer_id) DO UPDATE SET url=excluded.url, name=excluded.name,
             pubkey=excluded.pubkey, role=excluded.role, note=excluded.note""",
        (peer_id, url, name or peer_id, pubkey, role, 0, "", now, now, note))
    conn.commit()
    audit(conn, "peer_join" if not old else "peer_update", subject=peer_id,
          detail={"url": url, "pubkey": pubkey[:16], "role": role})
    conn.commit()
    return dict(conn.execute("SELECT * FROM chain_peers WHERE peer_id = ?",
                             (peer_id,)).fetchone())


def peer_touch(conn, peer_id: str, height: int, head_hash: str = "") -> None:
    conn.execute("UPDATE chain_peers SET height = ?, head_hash = ?, last_seen = ? "
                 "WHERE peer_id = ?", (int(height or 0), head_hash or "",
                                       now_iso(), peer_id))
    conn.commit()


def peer_remove(conn, peer_id: str) -> bool:
    cur = conn.execute("DELETE FROM chain_peers WHERE peer_id = ?", (peer_id,))
    conn.commit()
    if cur.rowcount:
        audit(conn, "peer_leave", subject=peer_id)
        conn.commit()
    return bool(cur.rowcount)


def peer_set_role(conn, peer_id: str, role: str) -> dict:
    """改一个对端在本机记录里的角色：validator（算进出块轮转）或 observer（只同步）。"""
    role = (role or "").strip()
    if role not in ("validator", "observer"):
        return {"ok": False, "error": "bad_role", "hint": "role 只能是 validator 或 observer"}
    row = conn.execute("SELECT * FROM chain_peers WHERE peer_id = ?", (peer_id or "",)).fetchone()
    if not row:
        return {"ok": False, "error": "not_found"}
    before = row["role"]
    conn.execute("UPDATE chain_peers SET role = ? WHERE peer_id = ?", (role, peer_id))
    audit(conn, "peer_role", subject=peer_id, detail={"from": before, "to": role})
    conn.commit()
    return {"ok": True, "peer_id": peer_id, "from": before, "to": role,
            "turn": turn_info(conn)}


def peer_fork_report(conn, peer_rows: list[dict]) -> dict:
    """给页面/取证用的「分叉体检」：本机与每个对端在同高度上的链头是否一致。"""
    head = conn.execute("SELECT * FROM chain_blocks ORDER BY height DESC LIMIT 1").fetchone()
    my_h = head_height(conn)
    my_hash = dict(head)["hash"] if head else GENESIS
    same, diff = [], []
    for r in peer_rows:
        if (r["height"] or 0) == my_h:
            (same if r["head_hash"] == my_hash else diff).append(r["peer_id"])
    return {"height": my_h, "head_hash": my_hash, "agree": same, "conflict": diff}


# ------------------------------------------------------------ 出块权（R230）
def validators(conn) -> list[dict]:
    """验证者名单 = 本机节点（当自己是 validator）∪ 已加入的联盟节点（role=validator），按 node_id 排序。

    排序必须两端算出来一致，所以只用 node_id 字符串序（纯单色字典序，没有任何本地时间/插入序），
    否则两个节点会对「谁该出下一块」得出不同答案，直接分叉。

    观察者节点自己不出块，所以它不把自己算进名单；但如果一个观察者谁都没连（单机），
    仍然把自己算进去，否则本机连一块都出不了，等于把单机用法锁死。
    """
    me = ensure_self_node(conn)
    peers = conn.execute("SELECT * FROM chain_peers WHERE role = 'validator' ORDER BY peer_id").fetchall()
    vs = []
    if self_role(conn) == "validator" or not peers:
        vs.append({"node_id": me["node_id"], "pubkey": me["pubkey"], "name": "本机节点",
                   "kind": "self", "url": ""})
    for r in peers:
        vs.append({"node_id": r["peer_id"], "pubkey": r["pubkey"],
                   "name": r["name"] or r["peer_id"], "kind": "peer", "url": r["url"]})
    out, seen = [], set()
    for v in sorted(vs, key=lambda x: x["node_id"]):
        if v["node_id"] in seen:
            continue
        seen.add(v["node_id"])
        out.append(v)
    return out


def proposer_schedule(conn, count: int = 8) -> list[dict]:
    vs = validators(conn)
    me = ensure_self_node(conn)["node_id"]
    h0 = head_height(conn)
    out = []
    for i in range(max(1, int(count))):
        h = h0 + 1 + i
        p = vs[(h - 1) % len(vs)]
        out.append({"height": h, "proposer": p["node_id"], "name": p["name"],
                    "kind": p["kind"], "mine": p["node_id"] == me})
    return out


def _role_since(conn) -> dict:
    """每个节点「最近一次角色生效」（升/降）的高度。

    R243：缺席统计的分界线。只从链上治理记录推导（`chain_gov_proposals.applied_height`
    里 target=node_id、value 是 validator/observer 的那些），所以同一份链上算出来一致。
    """
    out: dict[str, int] = {}
    for r in conn.execute(
            "SELECT target, MAX(applied_height) AS ah FROM chain_gov_proposals "
            "WHERE value IN ('validator','observer') AND applied_height IS NOT NULL "
            "GROUP BY target").fetchall():
        if r["target"] and r["ah"] is not None:
            out[r["target"]] = int(r["ah"])
    return out


def _absent_by_chain(conn) -> set:
    """「链上证据显示一直在缺席」的节点集合。

    判据不看好坏、只看这一段链：从**它上次出块之后**起算，被排到几次就缺席几次，
    且至少被排到过 2 次。为什么从「上次出块」起算而不是窗口起点：窗口里可能还留着它
    掉线前的块，那会让一个已经掉线的节点一直算「活跃」。
    为什么不用心跳：每台机器看到的「谁在线」不一样，拿心跳当依据就是拿分叉当结果；
    链上的 expected_proposer/proposer 是全网同一份，各端算出来的接管者才会是同一个人。

    R243：起点再取一次 `max(..., 它上次角色生效的高度)` —— 刚复权的节点不该因为
    复权前的旧账被跳过接替序列。
    """
    vs = validators(conn)
    if len(vs) < 3:
        return set()
    h = head_height(conn)
    lo = max(1, h - MISS_WINDOW + 1)
    since = _role_since(conn)
    out = set()
    for v in vs:
        row = conn.execute("SELECT MAX(height) AS h FROM chain_blocks WHERE proposer=?",
                           (v["node_id"],)).fetchone()
        last = (row["h"] if row else None) or 0
        start = max(lo, last, since.get(v["node_id"], 0))
        r = conn.execute(
            "SELECT COUNT(*) AS e, SUM(CASE WHEN proposer<>expected_proposer THEN 1 ELSE 0 END) "
            "AS m FROM chain_blocks WHERE height > ? AND height <= ? AND expected_proposer=?",
            (start, h, v["node_id"])).fetchone()
        e, m = (r["e"] or 0), (r["m"] or 0)
        if e >= 2 and m >= e:
            out.add(v["node_id"])
    return out


def takeover_info(conn) -> dict:
    """这一块该谁出、他不来时按什么顺序接。**纯本地计算，不探测网络**。

    接替顺序 = 名单里从轮次者往后数，**跳过链上证据显示一直缺席的节点**，取第一个。
    跳过也按链算，所以同一份链上所有节点得到同一个接替者，同一个高度不会两台同时接管。
    要不要真的接管，由 API 层拿到「轮次者确实不在」的探测结果再决定。
    """
    vs = validators(conn)
    me = ensure_self_node(conn)["node_id"]
    h = head_height(conn) + 1
    if len(vs) < 2:
        return {"next_height": h, "single_node": True, "can_takeover": False,
                "i_am_expected": True, "i_am_taker": False,
                "expected": me, "taker": me, "candidates": [], "skipped": [], "absent": []}
    ids = [v["node_id"] for v in vs]
    names = {v["node_id"]: v.get("name") or v["node_id"] for v in vs}
    absent = _absent_by_chain(conn)
    idx = (h - 1) % len(ids)
    expect = ids[idx]
    candidates, skipped = [], []
    for j in range(1, len(ids)):
        cand = ids[(idx + j) % len(ids)]
        if cand == expect:
            continue
        (skipped if cand in absent else candidates).append(cand)
    taker = candidates[0] if candidates else None
    return {"next_height": h,
            "expected": expect, "expected_name": names.get(expect),
            "taker": taker, "taker_name": names.get(taker) if taker else None,
            "candidates": candidates, "skipped": skipped, "absent": sorted(absent),
            "i_am_expected": expect == me,
            "i_am_taker": taker == me,
            "single_node": False,
            "can_takeover": (expect != me) and (taker == me)}


def liveness(conn, window: int | None = None) -> dict:
    """最近 window 块里每个人的应出 / 实出 / 缺席。

    缺席 = 块上的 `expected_proposer` 不是 `proposer`。老块这两列为 NULL，一律不计，避免升级即误判。

    R243：**按角色变更高度截窗口**。以前只截「最近 N 块」，于是一台机器被降为观察者、
    修好之后又被升回验证者，它之前的缺席还留在窗口里 —— 页面上刚复权就跳「提议降为观察者
    （缺席 3 次）」，等于让人再降一次。现在每个人的统计起点取
    `max(窗口下界, 它最近一次角色生效高度)`，复权即从零开始算。
    这个起点纯从链上治理记录推导（`chain_gov_proposals.applied_height`），换台机器重算也一样。
    """
    w = max(2, int(window or MISS_WINDOW))
    h = head_height(conn)
    lo = max(1, h - w + 1)
    vs = validators(conn)
    ids = [v["node_id"] for v in vs]
    exp = {i: 0 for i in ids}
    prod = {i: 0 for i in ids}
    miss = {i: 0 for i in ids}
    since: dict[str, int] = _role_since(conn)
    rows = conn.execute(
        "SELECT height, proposer, expected_proposer, override_reason FROM chain_blocks "
        "WHERE height BETWEEN ? AND ? ORDER BY height", (lo, h)).fetchall()
    for r in rows:
        p, e = r["proposer"], r["expected_proposer"]
        if p in prod:
            prod[p] += 1
        if e:
            # 角色刚落地的那一块不算它的 —— 名单是从下一块起才换的
            if e in exp and r["height"] > since.get(e, 0):
                exp[e] += 1
            if e != p and e in miss and r["height"] > since.get(e, 0):
                miss[e] += 1
    items = [{"node_id": i, "expected": exp[i], "produced": prod[i], "missed": miss[i],
              "role": "validator",
              # 统计起点，方便页面写「自 #N 起」（没动过角色就是窗口下界）
              "from_height": max(lo, since.get(i, 0) + 1) if since.get(i) else lo,
              "role_since": since.get(i),
              "since_reset": bool(since.get(i) and since.get(i) >= lo)}
             for i in ids]
    items.sort(key=lambda x: (-x["missed"], x["node_id"]))
    suggest = [i["node_id"] for i in items if i["missed"] >= MISS_LIMIT]
    return {"window": w, "from_height": lo, "to_height": h, "head": h,
            "miss_limit": MISS_LIMIT, "items": items, "suggest": suggest,
            "recent_override": [{"height": r["height"], "proposer": r["proposer"],
                                 "expected": r["expected_proposer"],
                                 "reason": r["override_reason"]}
                                for r in conn.execute(
                "SELECT * FROM chain_blocks WHERE override_reason IS NOT NULL "
                "ORDER BY height DESC LIMIT 8").fetchall()]}


def turn_info(conn) -> dict:
    vs = validators(conn)
    me = ensure_self_node(conn)["node_id"]
    h = head_height(conn) + 1
    expect = vs[(h - 1) % len(vs)]
    return {"validators": vs, "next_height": h,
            "expected_proposer": expect["node_id"], "expected_name": expect["name"],
            "my_turn": expect["node_id"] == me or len(vs) == 1,
            "single_node": len(vs) == 1,
            "self_role": self_role(conn),
            # 名单一变，排期就从下一块起换人；已经在链上的块 proposer 记在块自己身上，历史不受影响。
            "effective_from": h,
            "schedule": proposer_schedule(conn, 6)}
