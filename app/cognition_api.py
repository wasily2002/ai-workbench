"""R76 认知层 HTTP 接口（自动被 app.main 的 *_api 自动挂载）。"""
from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app import calib, cognition

router = APIRouter(prefix="/api/cognition", tags=["cognition"])


class JudgeIn(BaseModel):
    text: str
    session_id: int | None = None
    save: bool = True


class OutcomeIn(BaseModel):
    id: int
    ok: bool


class MemoryIn(BaseModel):
    key: str
    value: str
    source_uri: str = ""
    ttl: int = 0


class FitIn(BaseModel):
    pairs: list[list[float]] | None = None      # 显式样本 [[score, 0/1], …]（评测用）
    enable: bool | None = None                  # 拟合后是否启用；不给就保持原状
    min_samples: int | None = None


class EnableIn(BaseModel):
    on: bool


@router.get("/recall")
def recall_status():
    """R90：检索口径自述 + 最近一次归因实测（`eval/results/r90-recall.json`）。

    为什么要有这个端点：召回好不好以前只写在报告里，用户没法自查。
    这里把"现在用哪把尺"（口径/排序/三道守卫）和"上次量出来的数"一起给出去，
    界面直接把两栏并排显示，避免"报告里的 11/24"和线上实际口径不是同一件事。
    """
    import json
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = {
        "recall_mode": (os.getenv("COGNITION_RECALL") or cognition.RECALL_MODE).lower(),
        "rank_mode": (os.getenv("COGNITION_RANK") or cognition.RANK_MODE).lower(),
        "doc_min_tok": float(os.getenv("COGNITION_DOC_MIN_TOK", cognition.DOC_MIN_TOK)),
        "rare_ratio_tok": float(os.getenv("COGNITION_RARE_TOK", cognition.RARE_RATIO_TOK)),
        "doc_min_bigram": cognition.DOC_MIN,
        "guards": {
            "unknown_token": True,
            "quote": os.getenv("COGNITION_QUOTE_GUARD", "1") != "0",
            "eval_isolation": os.getenv("COGNITION_EVAL_ISOLATION", "1") != "0",
            "meta_drop": os.getenv("COGNITION_DROP_META", "1") != "0",
        },
        # R91：关联词扩展的实测是负结果（+1 且在噪声量级），默认关闭但要能看见
        "expand_mode": (os.getenv("COGNITION_EXPAND_MODE") or cognition.EXPAND_MODE).lower(),
        "expand_w": cognition.EXPAND_W,
        "corpus": {},
        "last_run": None,
    }
    try:
        cognition.doc_lookup("预热一下索引", k=1)
        out["corpus"] = {"sections": cognition._DOC_INDEX.get("tok_n", 0),
                         "tokens": len(cognition._DOC_INDEX.get("tok_idf") or {})}
    except Exception as exc:  # noqa: BLE001  索引坏了要在界面上看得见，而不是 500
        out["corpus"] = {"error": str(exc)[:200]}
    p = os.path.join(base, "eval", "results", "r90-recall.json")
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        out["last_run"] = {"default": data.get("default"), "runs": data.get("runs"),
                           "gap": data.get("gap"), "grid": data.get("grid")}
    except (OSError, ValueError):
        out["last_run"] = None
    return out


@router.get("/calibration")
def calibration():
    out = calib.status()
    # 口径是当前进程的实际生效值：界面上必须能看见"现在用的是哪把尺"
    out["score_mode"] = (os.getenv("COGNITION_SCORE") or "router").lower()
    return out


@router.post("/calibration/fit")
def calibration_fit(body: FitIn | None = None):
    """拟合校准表。给了 `pairs` 就用它们，否则用本地真实结果（`cognition_log` 的 outcome）。

    这是"同一信号两种用途"的落点：outcome 既喂 τ，也喂校准。
    """
    body = body or FitIn()
    if body.min_samples:
        calib.MIN_SAMPLES = max(4, int(body.min_samples))
    if body.pairs:
        pairs = [(float(p[0]), int(p[1])) for p in body.pairs if len(p) >= 2]
        res = calib.fit(pairs)
    else:
        res = calib.fit_from_log()
    if not res.get("ok"):
        return {"ok": False, "reason": res.get("reason"), "n": res.get("n"),
                "status": calib.status()}
    saved = calib.save_fit(res, enable=body.enable)
    return {"ok": True, "fit": {k: res[k] for k in ("n", "levels", "ece_raw", "ece_cal")
                                if k in res},
            "buckets": res.get("buckets"), "status": saved.get("status")}


@router.post("/calibration/enable")
def calibration_enable(body: EnableIn):
    out = calib.set_enabled(body.on)
    if not out.get("ok"):
        raise HTTPException(409, out.get("reason") or "not_fitted")
    return out


@router.post("/calibration/evaluate")
def calibration_evaluate(body: FitIn | None = None):
    """在给定样本上算 ECE 与风险—覆盖曲线；给了 `pairs` 就现算，否则用日志里的样本。"""
    body = body or FitIn()
    if body.pairs:
        pairs = [(float(p[0]), int(p[1])) for p in body.pairs if len(p) >= 2]
    else:
        from app import cognition as _cog
        with _cog._db() as c:
            rows = c.execute("SELECT score, outcome FROM cognition_log"
                             " WHERE outcome IS NOT NULL AND score IS NOT NULL").fetchall()
        pairs = [(float(r["score"]), int(r["outcome"])) for r in rows]
    st = calib.status()
    return calib.evaluate(pairs, st.get("table") or None)


@router.post("/judge")
def judge(body: JudgeIn):
    if not body.text.strip():
        raise HTTPException(400, "empty_text")
    return cognition.judge(body.text, session_id=body.session_id, save=body.save)


@router.post("/outcome")
def outcome(body: OutcomeIn):
    try:
        return cognition.outcome(body.id, body.ok)
    except ValueError:
        raise HTTPException(404, "log_not_found")


@router.get("/stats")
def stats(limit: int = Query(200, ge=1, le=2000)):
    return cognition.stats(limit)


@router.post("/memory")
def remember(body: MemoryIn):
    if not body.key.strip():
        raise HTTPException(400, "empty_key")
    return cognition.remember(body.key, body.value, body.source_uri, body.ttl)


@router.get("/memory")
def recall(q: str = Query(..., min_length=1), k: int = Query(5, ge=1, le=50)):
    return {"q": q, "hits": cognition.recall(q, k)}


@router.delete("/memory/{mid}")
def forget(mid: int):
    return cognition.forget(mid)

