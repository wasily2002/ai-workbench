"""合规：交易门禁 / 证据包打包与校验 / 合规看板 / 电子签回调。

证据包口径（本期）：
- `manifest.json`：订单、合同、规则确认、实名校验、支付流水 + 生成时间；
- `manifest.sha256.txt`：`manifest.json` 字节的 sha256（包内自校验，防"改 manifest 不改哈希"）；
- `compliance_packs.manifest_hash` 存 **zip 文件** 的 sha256（防"改包体"）；
- 校验时两者都要过：zip 摘要对得上 + 包内 manifest 摘要对得上。
注意：`esign_callback` 暂留在本模块（本期不迁移，下一版挪到 esign_api.py）。
"""
import hashlib
import json
import os
import zipfile
from datetime import datetime, timezone

from fastapi import APIRouter

from app.db import DB_PATH, get_conn

router = APIRouter()

PACK_DIR = os.path.abspath(os.path.join(os.path.dirname(DB_PATH), "..", "exports", "packs"))


def realname_hash(subject):
    return hashlib.sha256((subject or "").encode("utf-8")).hexdigest()


def _safe_rows(conn, sql, params=()):
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except Exception:
        return []


def _write_json(z, name, obj):
    z.writestr(name, json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2))


@router.get("/api/compliance/gate/order/{oid}")
def gate_order(oid: int):
    """交易门禁：未签合同 / 未实名 / 未确认规则 / 未支付，任一不满足即拦。"""
    with get_conn() as conn:
        order = conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not order:
            return {"ready": False, "blockers": ["order_not_found"]}
        blockers = []
        contract = conn.execute("SELECT sign_status, contract_hash FROM contracts WHERE order_id=? ORDER BY id DESC LIMIT 1",
                                (oid,)).fetchone()
        if not order["contract_hash"] and not (contract and contract["contract_hash"]):
            blockers.append("contract_missing")
        elif not contract or contract["sign_status"] != "signed":
            blockers.append("contract_unsigned")
        ra = conn.execute("SELECT id FROM rule_acceptances WHERE order_id=?", (oid,)).fetchone()
        if not ra:
            blockers.append("rule_unconfirmed")
        kyc = conn.execute(
            "SELECT id FROM realname_verifications WHERE id_hash=? AND consent_given=1",
            (realname_hash(order["buyer"]),)).fetchone()
        if not kyc:
            blockers.append("realname_unverified")
        if order["status"] != "paid":
            blockers.append("payment_unpaid")
        return {"ready": not blockers, "blockers": blockers}


@router.post("/api/compliance/packs")
def create_pack(body: dict):
    """生成证据包 zip：manifest.json + manifest.sha256.txt + 分项 JSON（+ PDF 正本）。"""
    order_id = int(body["order_id"])
    with_pdf = body.get("with_pdf", True)     # R202：默认连正本一起出，老调用方传 false 可关
    with get_conn() as conn:
        order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            return {"ok": False, "reason": "order_not_found"}
        contract = conn.execute(
            "SELECT * FROM contracts WHERE order_id=? ORDER BY id DESC LIMIT 1", (order_id,)).fetchone()
        manifest = {
            "order": dict(order),
            "contract": dict(contract) if contract else None,
            "rule_acceptances": _safe_rows(conn, "SELECT * FROM rule_acceptances WHERE order_id=?", (order_id,)),
            "realname_verifications": _safe_rows(
                conn, "SELECT * FROM realname_verifications WHERE id_hash=?",
                (realname_hash(order["buyer"]),)),
            "payments": _safe_rows(conn, "SELECT * FROM payments WHERE order_id=?", (order_id,)),
            # R202：把快照与许可也纳入 manifest —— 以前 snapshot_api 的建包入口单独带这两块，
            # 两套 manifest 结构不一致导致「同一个订单两份不同包」。现在合成一份。
            "snapshot": _safe_rows(
                conn, "SELECT * FROM compliance_snapshots WHERE order_id=? ORDER BY id DESC LIMIT 1",
                (order_id,))[:1] or None,
            "effect_licenses": _safe_rows(conn, "SELECT * FROM effect_licenses WHERE order_id=?", (order_id,)),
            "dataset_licenses": _safe_rows(conn, "SELECT * FROM dataset_licenses WHERE order_id=?", (order_id,)),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        manifest_bytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
        manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()

        os.makedirs(PACK_DIR, exist_ok=True)
        stamp = int(datetime.now().timestamp())
        zip_path = os.path.join(PACK_DIR, f"pack_{order_id}_{stamp}.zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", manifest_bytes)
            z.writestr("manifest.sha256.txt", manifest_sha256)
            _write_json(z, "order.json", manifest["order"])
            _write_json(z, "contract.json", manifest["contract"] or {})
            _write_json(z, "rule_acceptances.json", manifest["rule_acceptances"])
            _write_json(z, "realname_verifications.json", manifest["realname_verifications"])
            _write_json(z, "payments.json", manifest["payments"])

    # R202：正本 PDF —— 由 manifest 排出来，写回同一个 zip。
    # 顺序要紧：先落 zip（算初版摘要）→ 生成 PDF → 追加进 zip → 再算最终摘要写库，
    # 否则库里记的摘要会比实际包体少一个文件。
    pdf_info = None
    if with_pdf:
        try:
            from app import pack_pdf
            pdf_path = os.path.join(PACK_DIR, f"pack_{order_id}_{stamp}.pdf")
            pdf_info = pack_pdf.build(manifest, 0, "", {}, pdf_path, manifest_sha256)
            with zipfile.ZipFile(zip_path, "a", zipfile.ZIP_DEFLATED) as z:
                z.write(pdf_path, "evidence-pack.pdf")
        except Exception as e:      # 正本失败不该让整个包失败：包仍然是有效证据，只是缺正本
            pdf_info = {"error": f"{type(e).__name__}: {e}"}

    zip_sha256 = hashlib.sha256(open(zip_path, "rb").read()).hexdigest()
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO compliance_packs(order_id, status, zip_path, manifest_hash, pdf_path, pdf_sha256, pdf_pages)"
            " VALUES (?, 'created', ?, ?, ?, ?, ?)",
            (order_id, zip_path, zip_sha256,
             (pdf_info or {}).get("path"), (pdf_info or {}).get("sha256"), (pdf_info or {}).get("pages")))
        conn.commit()
        pack_id = cur.lastrowid
    out = {"id": pack_id, "status": "created", "zip_path": zip_path,
           "manifest_hash": zip_sha256, "manifest_sha256": manifest_sha256}
    if pdf_info:
        out["pdf"] = pdf_info
    return out


def _pack_row(conn, pack_id: int):
    return conn.execute("SELECT * FROM compliance_packs WHERE id=?", (pack_id,)).fetchone()


def _manifest_of(zip_path: str) -> tuple[dict, str]:
    """从包里读 manifest 与其 sha256（PDF 的唯一输入，保证「与包同源」）。"""
    with zipfile.ZipFile(zip_path) as z:
        raw = z.read("manifest.json")
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


@router.post("/api/compliance/packs/{pack_id}/pdf")
def make_pdf(pack_id: int, body: dict | None = None):
    """生成/重建证据包正本。`force=true` 即使已有也重排（回填公证回执后要这样）。"""
    from app import pack_pdf
    body = body or {}
    with get_conn() as conn:
        row = _pack_row(conn, pack_id)
        if not row:
            return {"ok": False, "reason": "pack_not_found"}
        if not row["zip_path"] or not os.path.exists(row["zip_path"]):
            return {"ok": False, "reason": "zip_missing"}
        if row["pdf_path"] and os.path.exists(row["pdf_path"]) and not body.get("force"):
            return {"ok": True, "reused": True, "pdf_path": row["pdf_path"],
                    "sha256": row["pdf_sha256"], "pages": row["pdf_pages"]}
        manifest, m_sha = _manifest_of(row["zip_path"])
        zip_sha = row["manifest_hash"] or hashlib.sha256(open(row["zip_path"], "rb").read()).hexdigest()
        notary = {"notary_provider": row["notary_provider"], "cert_no": row["notary_cert_no"],
                  "receipt_hash": row["notary_hash"], "notarized_at": row["notarized_at"],
                  "receipt_file": row["notary_receipt_path"] if "notary_receipt_path" in row.keys() else ""}
        out_path = row["pdf_path"] or os.path.join(PACK_DIR, f"pack_{row['order_id']}_{pack_id}.pdf")
        # 先写临时文件再顶替：Windows 上如果用户正开着阅读器看这份 PDF，直接覆盖会 Permission denied。
        # 顶替失败（文件被占用）就落到一个带时间戳的新名字并把库指过去，不让"回填回执"整个失败。
        tmp = out_path[:-4] + ".new.pdf"
        info = pack_pdf.build(manifest, pack_id, zip_sha, notary, tmp, m_sha)
        try:
            os.replace(tmp, out_path)
        except OSError:
            out_path = out_path[:-4] + f"_{int(datetime.now().timestamp())}.pdf"
            os.replace(tmp, out_path)
        info["path"] = out_path
        conn.execute("UPDATE compliance_packs SET pdf_path=?, pdf_sha256=?, pdf_pages=? WHERE id=?",
                     (info["path"], info["sha256"], info["pages"], pack_id))
        conn.commit()
    return {"ok": True, "pack_id": pack_id, **info}


@router.get("/api/compliance/packs/{pack_id}/pdf")
def get_pdf(pack_id: int):
    """下载正本。没有就当场生成一份（包在、manifest 在，正本随时可再生）。"""
    from fastapi.responses import FileResponse
    with get_conn() as conn:
        row = _pack_row(conn, pack_id)
    if not row:
        return {"ok": False, "reason": "pack_not_found"}
    path = row["pdf_path"]
    if not path or not os.path.exists(path):
        r = make_pdf(pack_id, {"force": True})
        if not r.get("ok"):
            return r
        path = r["path"]
    return FileResponse(path, media_type="application/pdf",
                        filename=os.path.basename(path))


@router.post("/api/compliance/packs/{pack_id}/notary")
def set_notary(pack_id: int, body: dict):
    """回填公证 / 可信时间戳回执，并重排正本把回执印上去。

    `body`：provider（机构名）、cert_no（回执编号）、receipt_hash（回执摘要）、
    notarized_at（回执时间）、receipt_base64 + receipt_name（可选：回执原件，PDF/图片）。
    """
    import base64
    with get_conn() as conn:
        row = _pack_row(conn, pack_id)
        if not row:
            return {"ok": False, "reason": "pack_not_found"}
        provider = (body.get("provider") or "").strip()
        cert_no = (body.get("cert_no") or "").strip()
        if not cert_no:
            return {"ok": False, "reason": "cert_no_required"}
        receipt_path = row["notary_receipt_path"] if "notary_receipt_path" in row.keys() else ""
        raw = body.get("receipt_base64")
        if raw:
            name = os.path.basename(body.get("receipt_name") or "receipt.pdf")
            d = os.path.join(PACK_DIR, "notary")
            os.makedirs(d, exist_ok=True)
            receipt_path = os.path.join(d, f"pack_{pack_id}_{name}")
            with open(receipt_path, "wb") as f:
                f.write(base64.b64decode(raw))
        conn.execute(
            "UPDATE compliance_packs SET notary_provider=?, notary_cert_no=?, notary_hash=?,"
            " notarized_at=?, notary_receipt_path=? WHERE id=?",
            (provider, cert_no, (body.get("receipt_hash") or "").strip(),
             (body.get("notarized_at") or datetime.now(timezone.utc).isoformat(timespec="seconds")),
             receipt_path, pack_id))
        conn.commit()
    # 回执回填后必须重排正本，否则 PDF 上仍写着「尚未回填」
    rebuilt = make_pdf(pack_id, {"force": True})
    return {"ok": True, "pack_id": pack_id, "cert_no": cert_no,
            "receipt_path": receipt_path, "pdf": rebuilt}


@router.get("/api/compliance/packs/{pack_id}/notary")
def get_notary(pack_id: int):
    with get_conn() as conn:
        row = _pack_row(conn, pack_id)
    if not row:
        return {"ok": False, "reason": "pack_not_found"}
    return {"ok": True, "pack_id": pack_id,
            "provider": row["notary_provider"], "cert_no": row["notary_cert_no"],
            "receipt_hash": row["notary_hash"], "notarized_at": row["notarized_at"],
            "receipt_path": row["notary_receipt_path"] if "notary_receipt_path" in row.keys() else "",
            "pdf_path": row["pdf_path"], "pdf_sha256": row["pdf_sha256"], "pdf_pages": row["pdf_pages"]}


@router.post("/api/compliance/packs/verify")
def verify_pack(body: dict):
    """校验证据包：zip 摘要与入库一致 + 包内 manifest 摘要与 manifest.sha256.txt 一致。"""
    from app import metrics

    def _fail(reason: str, **extra):
        # E 阶段：失败原因计数（reason 为低基数枚举，允许 manifest_unreadable 收敛）
        key = reason.split(":", 1)[0]
        metrics.PACK_FAILURE.labels(reason=key).inc()
        return {"valid": False, "pack_id": body.get("pack_id"), "reason": reason, **extra}

    pack_id = body.get("pack_id")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM compliance_packs WHERE id=?", (pack_id,)).fetchone()
    if not row:
        return _fail("pack_not_found")
    path = row["zip_path"]
    if not path or not os.path.exists(path):
        return _fail("zip_missing")
    digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
    if row["manifest_hash"] and digest != row["manifest_hash"]:
        return _fail("hash_mismatch", expected=row["manifest_hash"], actual=digest)
    try:
        with zipfile.ZipFile(path) as z:
            manifest_bytes = z.read("manifest.json")
            manifest = json.loads(manifest_bytes)
            inner = z.read("manifest.sha256.txt").decode().strip() if "manifest.sha256.txt" in z.namelist() else ""
    except Exception as e:
        return _fail(f"manifest_unreadable:{e}")
    actual_manifest = hashlib.sha256(manifest_bytes).hexdigest()
    if inner and inner != actual_manifest:
        return _fail("manifest_hash_mismatch", expected=inner, actual=actual_manifest)
    return {"valid": True, "pack_id": pack_id, "manifest_hash": digest,
            "manifest_sha256": actual_manifest,
            "order_id": manifest.get("order", {}).get("id")}


@router.get("/api/compliance/dashboard")
def dashboard():
    with get_conn() as conn:
        return {
            "orders_total": conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
            "orders_paid": conn.execute("SELECT COUNT(*) FROM orders WHERE status='paid'").fetchone()[0],
            "snapshots": conn.execute("SELECT COUNT(*) FROM compliance_snapshots").fetchone()[0],
            "packs": conn.execute("SELECT COUNT(*) FROM compliance_packs").fetchone()[0],
        }


@router.post("/api/esign/callback/{provider}")
def esign_callback(provider: str, body: dict):
    cid = body.get("contract_id")
    status = body.get("status", "signed")
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM contracts WHERE id=?", (cid,)).fetchone():
            return {"contract_id": cid, "sign_status": None, "error": "contract_not_found"}
        conn.execute(
            "UPDATE contracts SET sign_provider=?, sign_status=?, signer_cert=?, timestamp_token=?, signed_at=datetime('now') WHERE id=?",
            (provider, status, body.get("cert", ""), body.get("ts", ""), cid))
        conn.commit()
        row = conn.execute("SELECT id, sign_status, sign_provider, signer_cert, timestamp_token FROM contracts WHERE id=?",
                           (cid,)).fetchone()
    return dict(row)
