"""算力外包的公开面（R22）：任务板 → 领单 → 提交（签名 + 摘要 + 抽样重算）→ 积分。

和已有的 `/api/compute/*`（provider 报价、executor 投递、计费、争议）是**两套互补的东西**：
- 老的：平台雇一个 provider 算，平台付钱，适合「有合同的服务商」；
- 这套：任何人（其它工作台）自愿领一块地算，平台给积分，适合「闲置算力像 CDN 一样被借走」。
两套都落在 `compute_tasks` 上，靠 `spec_json` 是否为空区分：有 spec 的走可验证流程。
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from app import compute_credit as credit
from app import compute_verify as verify
from app.db import get_conn

router = APIRouter(prefix="/api/compute/outsource", tags=["compute-outsource"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------- 发布任务单 ----------

@router.post("/publish")
def publish(body: dict):
    """把一组输入发布成任务单（每块地一条）。

    body: {kind:"heightfield", base:{span,res,relief,seed}, tiles:[{cx,cz},...], job_type?}
    返回每条任务的 id / spec_digest / units，可直接贴给志愿节点。
    """
    kind = body.get("kind", "heightfield")
    base = body.get("base") or {}
    tiles = body.get("tiles") or [{}]
    if len(tiles) > 512:
        raise HTTPException(400, "too_many_tiles")
    made = []
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO compute_jobs(dataset_id, job_type, status) VALUES (NULL,?, 'queued')",
                           (body.get("job_type") or f"outsource:{kind}",))
        job_id = cur.lastrowid
        for tile in tiles:
            raw = dict(base)
            raw.update(tile)
            try:
                spec = verify.normalize_spec(kind, raw)
            except ValueError as e:
                raise HTTPException(400, str(e))
            dg = verify.spec_digest(spec)
            units = verify.units_for(spec)
            t = conn.execute(
                "INSERT INTO compute_tasks(job_id, status, spec_json, spec_digest, units, verify_state, payload_json) "
                "VALUES (?, 'queued', ?, ?, ?, 'unclaimed', ?)",
                (job_id, verify.canonical(spec), dg, units, verify.canonical({"job_type": f"outsource:{kind}"})))
            made.append({"task_id": t.lastrowid, "spec": spec, "spec_digest": dg, "units": units})
        conn.commit()
    return {"ok": True, "job_id": job_id, "kind": kind, "count": len(made), "tasks": made}


@router.get("/board")
def board(limit: int = 50):
    """公开任务板：还没被领走的任务单（含 spec 与难度），任何工作台都能挑一块算。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, job_id, spec_json, spec_digest, units, created_at FROM compute_tasks "
            "WHERE spec_json IS NOT NULL AND status='queued' AND verify_state='unclaimed' "
            "ORDER BY id LIMIT ?", (int(limit),)).fetchall()
        out = []
        for r in rows:
            spec = json.loads(r["spec_json"])
            out.append({"task_id": r["id"], "job_id": r["job_id"], "spec": spec,
                        "spec_digest": r["spec_digest"], "units": r["units"], "created_at": r["created_at"],
                        "expected_bytes": spec["res"] * spec["res"] * 2 if spec.get("kind") == "heightfield" else None})
    return {"count": len(out), "tasks": out}


@router.post("/tasks/{task_id}/claim")
def claim(task_id: int, body: dict):
    """领单：幂等（同节点重复领返回同一状态；被别人领走则 409）。"""
    node = (body.get("node_id") or "").strip()
    if not node:
        raise HTTPException(400, "node_id_required")
    credit.ensure_node(node, body.get("label", ""), body.get("public_key", ""))
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM compute_tasks WHERE id=? AND spec_json IS NOT NULL", (task_id,)).fetchone()
        if not row:
            raise HTTPException(404, "task_not_found")
        if row["node_id"] and row["node_id"] != node:
            raise HTTPException(409, "already_claimed")
        if row["verify_state"] in ("verified", "sampled_ok"):
            raise HTTPException(409, "already_done")
        conn.execute("UPDATE compute_tasks SET node_id=?, status='running', verify_state='claimed', "
                     "claimed_at=COALESCE(claimed_at, ?) WHERE id=?", (node, _now(), task_id))
        conn.commit()
    return {"ok": True, "task_id": task_id, "node_id": node,
            "spec": json.loads(row["spec_json"]), "spec_digest": row["spec_digest"], "units": row["units"]}


@router.post("/tasks/{task_id}/submit")
def submit(task_id: int, body: dict):
    """提交结果：验签 → 比摘要 → 按抽样率真重算 → 记分。

    节点回报 `payload_b64`（结果原始字节）与 `digest`。平台**不信任 digest**：
    自己先算一遍摘要，抽中就再算一遍原始结果。
    """
    node = (body.get("node_id") or "").strip()
    if not node:
        raise HTTPException(400, "node_id_required")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM compute_tasks WHERE id=? AND spec_json IS NOT NULL", (task_id,)).fetchone()
        if not row:
            raise HTTPException(404, "task_not_found")
        if row["verify_state"] in ("verified", "sampled_ok"):
            raise HTTPException(409, "already_done")
        if row["node_id"] and row["node_id"] != node:
            raise HTTPException(409, "claimed_by_other")
        nrow = conn.execute("SELECT * FROM compute_nodes WHERE node_id=?", (node,)).fetchone()
    spec = json.loads(row["spec_json"])
    spec_dg = row["spec_digest"]
    units = int(row["units"] or verify.units_for(spec))
    public_key = body.get("public_key") or (nrow["public_key"] if nrow else "")

    # 1) 签名：证明「谁交的」
    sig_ok = verify.verify_signature(public_key, spec_dg, str(body.get("digest", "")), str(body.get("sig", "")))

    # 2) 摘要：证明「和声明的字节一致」
    payload_error = ""
    try:
        expect = spec["res"] * spec["res"] * 2 if spec.get("kind") == "heightfield" else None
        raw = verify.decode_payload(body.get("payload_b64", ""), expect)
        actual = verify.sha256_hex(raw)
    except Exception as e:
        raw, actual, payload_error = b"", "", f"payload_invalid:{e}"
    declared = str(body.get("digest", ""))
    digest_ok = bool(actual) and actual == declared

    # 3) 抽样重算：证明「算得对」（唯一真正防作弊的一步）
    submitted = int(nrow["submitted"]) if nrow else 0
    passed_n = int(nrow["passed"]) if nrow else 0
    rate = verify.sample_rate(submitted, passed_n)
    sampled = verify.should_sample(rate, task_id, spec_dg)
    recompute_ok, recompute_note, bonus = None, "", 0
    if sampled and digest_ok and not payload_error:
        try:
            truth = verify.recompute_digest(spec)
        except Exception as e:  # 平台自己算不出来就别冤枉节点
            truth, recompute_note = "", f"recompute_failed:{e}"
        if truth:
            recompute_ok = (truth == actual)
            bonus = 1 if recompute_ok else 0
            recompute_note = "match" if recompute_ok else "mismatch"

    passed = bool(sig_ok and digest_ok and not payload_error and recompute_ok is not False)
    state = ("sampled_ok" if (passed and sampled and recompute_ok) else
             "verified" if passed else
             "sampled_bad" if (sampled and recompute_ok is False) else
             "rejected")
    note = recompute_note or ("" if sig_ok else "bad_signature") or ("" if digest_ok else "digest_mismatch") or payload_error

    with get_conn() as conn:
        conn.execute(
            "UPDATE compute_tasks SET node_id=?, status=?, verify_state=?, verify_note=?, result_digest=?, "
            "result_json=?, finished_at=?, submitted_at=? WHERE id=?",
            (node, "succeeded" if passed else "failed", state, note, actual,
             verify.canonical({"result_digest": actual, "bytes": len(raw), "spec_digest": spec_dg,
                               "verified": state if passed else "rejected", "sampled": sampled}),
             _now(), _now(), task_id))
        job_id = conn.execute("SELECT job_id FROM compute_tasks WHERE id=?", (task_id,)).fetchone()["job_id"]
        left = conn.execute("SELECT COUNT(*) n FROM compute_tasks WHERE job_id=? AND verify_state='unclaimed'",
                            (job_id,)).fetchone()["n"]
        if left == 0:
            conn.execute("UPDATE compute_jobs SET status='succeeded' WHERE id=?", (job_id,))
        conn.commit()

    rec = credit.record_submission(node, passed, units, "submit_ok" if passed else "mismatch",
                                   task_id, verify.sample_rate(submitted + 1, passed_n + (1 if passed else 0)),
                                   note)
    if passed and bonus:
        rec["balance"] = credit.award(node, bonus, "sampled_bonus", task_id, "抽中重算一致")
        rec["delta"] += bonus
    return {"ok": passed, "task_id": task_id, "state": state, "note": note,
            "signature_ok": sig_ok, "digest_ok": digest_ok, "sampled": sampled,
            "recompute_ok": recompute_ok, "units": units, "credit": rec}


@router.get("/credits/{node_id}")
def node_credits(node_id: str, limit: int = 50):
    return {"node_id": node_id, "balance": credit.balance(node_id),
            "history": credit.history(node_id, limit)}


@router.get("/leaderboard")
def leaderboard(limit: int = 20):
    return {"nodes": credit.leaderboard(limit), "stats": credit.stats()}


@router.get("/stats")
def stats():
    return credit.stats()


# ---------- 给节点用的「一次算完」便捷接口 ----------

@router.post("/tasks/{task_id}/node-solve")
def node_solve(task_id: int, body: dict):
    """**仅本机志愿节点用**：领单 + 本地重算 + 签名 + 提交，一条请求跑完。

    放在服务端是为了文档与演示方便（节点脚本 `scripts/compute_node.py` 走的是
    claim → 自己算 → submit 的完整链路，这里走的是同一条逻辑的捷径）。
    私钥只在请求体里出现，不落库。
    """
    pk = body.get("private_key") or ""
    node = (body.get("node_id") or "").strip()
    if not (pk and node):
        raise HTTPException(400, "node_id_and_private_key_required")
    public_key = verify.public_key_of(pk)
    credit.ensure_node(node, body.get("label", ""), public_key)
    r = claim(task_id, {"node_id": node, "label": body.get("label", ""), "public_key": public_key})
    spec = r["spec"]
    raw = verify.recompute(spec)
    dg = verify.sha256_hex(raw)
    sig = verify.sign_payload(pk, r["spec_digest"], dg)
    return submit(task_id, {"node_id": node, "payload_b64": base64.b64encode(raw).decode("ascii"),
                            "digest": dg, "sig": sig, "public_key": public_key})
