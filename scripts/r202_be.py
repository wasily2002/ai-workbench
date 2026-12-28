"""R202 后端自检：证据包 PDF 正本 + 公证回执回填。

隔离：临时 `WORKBENCH_WORKSPACE=D:\\wbshots\\r202ws`，不碰真实库与真实 exports/packs。
断言口径：
  A 造包：zip 里真有 evidence-pack.pdf；pdf_pages ≥ 1；pdf_sha256 与文件一致
  B 同源：PDF 文本里的 manifest sha256 == 包里 manifest.json 的 sha256（分组后可比）
  C 未回填时：正本明确写「尚未回填公证/时间戳回执」，不假装有
  D 回填回执：写库 + 重排正本，PDF 文本里出现机构名与回执编号
  E 下载：GET /pdf 返回 application/pdf，字节与落盘文件一致
  F 篡改：改 zip 一个字节后 verify 必须报 hash_mismatch（正本不掩盖包被改）
"""
import hashlib
import io
import json
import os
import shutil
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
WS = r"D:\wbshots\r202ws"
shutil.rmtree(WS, ignore_errors=True)
os.makedirs(WS, exist_ok=True)
os.environ["WORKBENCH_WORKSPACE"] = WS
os.environ["WB_CHUNKVEC"] = "0"

N, F = [0], [0]


def ck(name, ok, extra=""):
    N[0] += 1
    if not ok:
        F[0] += 1
    print(("PASS " if ok else "FAIL ") + f"[{N[0]:02d}] {name}" + (f"  {extra}" if extra else ""))


def seed():
    """造一笔「门禁全过」的订单：合同已签 / 规则已确认 / 已实名 / 已支付。"""
    from app.compliance_api import realname_hash
    from app.db import get_conn
    with get_conn() as c:
        c.execute("INSERT INTO orders(order_type, ref_id, ref_version, buyer, seller, amount, currency,"
                  " status, contract_hash, rule_version, out_trade_no, paid_at)"
                  " VALUES('license','42','3','博世','致远时代',12800,'CNY','paid',?,'v9','TR20261228A',"
                  " datetime('now'))", ("c" * 64,))
        oid = c.execute("SELECT MAX(id) FROM orders").fetchone()[0]
        c.execute("INSERT INTO contracts(order_id, text, contract_hash, sign_provider, sign_status,"
                  " signer_cert, timestamp_token, signed_at) VALUES(?,?,?,?,?,?,?,datetime('now'))",
                  (oid, "许可合同正文…", "c" * 64, "esign-mock", "signed", "CERT-ABC", "TS-ABC"))
        c.execute("INSERT INTO rule_acceptances(order_id, rule_version, user_id, accepted_at)"
                  " VALUES(?,?,?,datetime('now'))", (oid, "v9", 1))
        c.execute("INSERT INTO realname_verifications(name_masked, id_hash, masked_id, consent_given,"
                  " provider_tx_id) VALUES(?,?,?,1,?)", ("张*", realname_hash("博世"), "4403********1234", "KYC-1"))
        c.execute("INSERT INTO payments(order_id, provider, status, amount, provider_trade_no)"
                  " VALUES(?,?,?,?,?)", (oid, "alipay-mock", "succeeded", 12800, "P-1"))
        c.commit()
    return oid


def main():
    from app.db import apply_migrations
    apply_migrations(verbose=False)
    oid = seed()

    from fastapi.testclient import TestClient
    from app.main import app
    cli = TestClient(app)

    # ---- A 造包 ----
    r = cli.post("/api/compliance/packs", json={"order_id": oid}).json()
    pid = r.get("id")
    ck("A1 造包成功且带正本", bool(pid) and bool(r.get("pdf")), str(r.get("pdf"))[:80])
    zpath, ppath = r["zip_path"], r["pdf"]["path"]
    names = zipfile.ZipFile(zpath).namelist()
    ck("A2 zip 里真有 evidence-pack.pdf", "evidence-pack.pdf" in names, ",".join(names))
    ck("A3 正本页数 ≥1 且文件存在", r["pdf"]["pages"] >= 1 and os.path.exists(ppath),
       f"pages={r['pdf']['pages']} bytes={r['pdf']['bytes']}")
    disk_sha = hashlib.sha256(open(ppath, "rb").read()).hexdigest()
    ck("A4 pdf_sha256 与落盘一致", disk_sha == r["pdf"]["sha256"])

    # ---- B 同源 ----
    import pymupdf
    doc = pymupdf.open(ppath)
    text = "\n".join(p.get_text() for p in doc)
    m_sha = hashlib.sha256(zipfile.ZipFile(zpath).read("manifest.json")).hexdigest()
    flat = text.replace(" ", "").replace("\n", "")      # PDF 折行会切断长哈希，比对前先去空白
    ck("B1 PDF 首部标「证据包正本」", "证据包正本" in text, text[:40].replace("\n", " "))
    ck("B2 PDF 内印的 manifest 摘要 == 包内 manifest 摘要", m_sha in flat, m_sha[:24] + "…")
    ck("B3 订单号/金额印在正本上", f"#{oid}" in text and "12,800.00" in text)

    # ---- C 未回填 ----
    ck("C1 未回填时正本明写「尚未回填」", "尚未回填公证" in text)
    doc.close()          # Windows：不关闭句柄，D 阶段重排正本会 Permission denied

    # ---- D 回填回执 ----
    r2 = cli.post(f"/api/compliance/packs/{pid}/notary",
                  json={"provider": "中证司法链", "cert_no": "NOTARY-2026-0001",
                        "receipt_hash": "ab" * 32, "notarized_at": "2026-12-28T04:00:00+00:00"}).json()
    ck("D1 回执回填并触发重排", r2.get("ok") and r2["pdf"].get("ok"), f"cert_no={r2.get('cert_no')}")
    doc2 = pymupdf.open(r2["pdf"]["path"])
    text2 = "\n".join(p.get_text() for p in doc2)
    ck("D2 重排后正本印出机构与回执编号", "中证司法链" in text2 and "NOTARY-2026-0001" in text2)
    ck("D3 不再出现「尚未回填」", "尚未回填公证" not in text2)
    g = cli.get(f"/api/compliance/packs/{pid}/notary").json()
    ck("D4 回执落库可查询", g.get("cert_no") == "NOTARY-2026-0001" and g.get("provider") == "中证司法链")

    # ---- E 下载 ----
    resp = cli.get(f"/api/compliance/packs/{pid}/pdf")
    ck("E1 GET /pdf 返回 PDF", resp.status_code == 200 and resp.content[:4] == b"%PDF",
       f"{resp.status_code} {len(resp.content)}B")
    ck("E2 下载字节与落盘文件一致", hashlib.sha256(resp.content).hexdigest() ==
       hashlib.sha256(open(r2["pdf"]["path"], "rb").read()).hexdigest())

    # ---- F 篡改 ----
    good = cli.post("/api/compliance/packs/verify", json={"pack_id": pid}).json()
    ck("F1 未动过的包校验通过", good.get("valid") is True, str(good)[:80])
    data = bytearray(open(zpath, "rb").read())
    tail = len(data) - 60          # 改中央目录附近一个字节，普通 unzip 仍能打开
    data[tail] = (data[tail] + 1) % 256
    open(zpath, "wb").write(bytes(data))
    bad = cli.post("/api/compliance/packs/verify", json={"pack_id": pid}).json()
    ck("F2 包被改一个字节后校验失败", bad.get("valid") is False, str(bad.get("reason"))[:60])

    print(f"\nRESULT {N[0]-F[0]}/{N[0]} PASS, {F[0]} FAIL")
    return 0 if F[0] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
