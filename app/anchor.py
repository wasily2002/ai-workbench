"""证据锚定：把合规快照 / 证据包哈希提交到外部可信时间源。

未配置 ANCHOR_URL 时走 mock 通道（本地留存 receipt），配置后走 HTTP 提交。
锚定只证明"某个哈希在某时刻已存在"，不替代法律凭证。
"""
import hashlib
import json
import os
import urllib.request
from datetime import datetime, timezone

from app.config import settings
from app.db import get_conn, DB_PATH

ANCHOR_DIR = os.path.join(os.path.dirname(DB_PATH), "..", "anchors")


def _receipt_path(digest):
    return os.path.abspath(os.path.join(ANCHOR_DIR, f"{digest}.json"))


def anchor_hash(digest, kind="snapshot", ref_id=0):
    receipt = {
        "digest": digest,
        "kind": kind,
        "ref_id": ref_id,
        "anchored_at": datetime.now(timezone.utc).isoformat(),
        "provider": "http" if settings.ANCHOR_URL else "mock",
    }
    if settings.ANCHOR_URL:
        try:
            payload = json.dumps(receipt).encode()
            req = urllib.request.Request(
                settings.ANCHOR_URL, data=payload,
                headers={"Content-Type": "application/json",
                         **({"Authorization": f"Bearer {settings.ANCHOR_TOKEN}"} if settings.ANCHOR_TOKEN else {})})
            with urllib.request.urlopen(req, timeout=20) as r:
                receipt["provider_receipt"] = r.read().decode("utf-8", errors="replace")[:2000]
        except Exception as e:
            receipt["provider"] = "mock"
            receipt["provider_error"] = str(e)
    receipt["receipt_hash"] = hashlib.sha256(
        json.dumps(receipt, sort_keys=True).encode()).hexdigest()
    os.makedirs(ANCHOR_DIR, exist_ok=True)
    with open(_receipt_path(digest), "w", encoding="utf-8") as f:
        json.dump(receipt, f, ensure_ascii=False, indent=2)
    return receipt


def anchor_snapshot(snapshot_id):
    with get_conn() as conn:
        row = conn.execute("SELECT hash FROM compliance_snapshots WHERE id=?", (snapshot_id,)).fetchone()
        if not row:
            return {"ok": False, "reason": "snapshot_not_found"}
        receipt = anchor_hash(row["hash"], kind="snapshot", ref_id=snapshot_id)
        # 回执落库：此前是无操作 SQL（signature=signature），锚定结果没持久化
        conn.execute(
            "UPDATE compliance_snapshots SET signature=? WHERE id=?",
            (json.dumps(receipt, ensure_ascii=False, sort_keys=True), snapshot_id))
        conn.commit()
    return {"ok": True, **receipt}


def anchor_pending(limit=20):
    """补偿任务：给还没有 receipt 的合规快照补锚定，并把回执写回 DB。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, hash FROM compliance_snapshots ORDER BY id DESC LIMIT 200").fetchall()
        done = 0
        for r in rows[:limit]:
            if not r["hash"]:
                continue
            if os.path.exists(_receipt_path(r["hash"])):
                continue
            receipt = anchor_hash(r["hash"], kind="snapshot", ref_id=r["id"])
            conn.execute(
                "UPDATE compliance_snapshots SET signature=? WHERE id=?",
                (json.dumps(receipt, ensure_ascii=False, sort_keys=True), r["id"]))
            done += 1
        conn.commit()
    return {"anchored": done, "scanned": len(rows[:limit])}


def verify_receipt(digest):
    p = _receipt_path(digest)
    if not os.path.exists(p):
        return {"ok": False, "reason": "receipt_not_found"}
    with open(p, encoding="utf-8") as f:
        receipt = json.load(f)
    body = {k: v for k, v in receipt.items() if k != "receipt_hash"}
    ok = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest() == receipt.get("receipt_hash")
    return {"ok": ok, "digest": digest, "provider": receipt.get("provider")}
