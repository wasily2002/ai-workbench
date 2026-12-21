"""R28：自我进化的对外接口 —— 采样本、学路由、跑基准、导数据集。"""

import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from app import evolve

router = APIRouter(prefix="/api/evolve", tags=["evolve"])


class CaptureBody(BaseModel):
    text: str
    tool: str
    args: dict | None = None
    ok: bool = True


class EvalBody(BaseModel):
    learn: bool = True       # 跑基准前先按最新样本重建路由


class MissBody(BaseModel):
    text: str
    guess_tool: str | None = None
    score: float | None = None


class ExpandBody(BaseModel):
    tool: str | None = None
    n: int = 3
    apply: bool = True


class AssignBody(BaseModel):
    tool: str
    learn: bool = True        # 同时把这句话回填成真样本（R34）


@router.get("/stats")
def get_stats():
    return evolve.stats()


@router.get("/routes")
def get_routes(limit: int = 200):
    return {"routes": evolve.routes(limit)}


@router.post("/capture")
def post_capture(b: CaptureBody):
    if not b.text.strip() or not b.tool.strip():
        raise HTTPException(400, "text 与 tool 都必填")
    sid = evolve.capture(b.text, b.tool, b.args, b.ok, source="manual")
    return {"ok": True, "sample_id": sid}


@router.post("/scan")
def post_scan(limit: int = 500):
    """从 ai_actions 回填历史样本（老会话也能喂进来）。"""
    r = evolve.capture_from_log(limit)
    return {"ok": True, **r}


@router.post("/demo-seed")
def post_demo_seed():
    """演示用：把基准集的说法灌成样本（source='demo'），不代表真实使用记录。"""
    return {"ok": True, **evolve.seed_demo()}


@router.post("/learn")
def post_learn():
    return {"ok": True, **evolve.rebuild_routes()}


@router.post("/vectors")
def post_vectors(force: bool = False):
    """给路由建/刷新句向量索引（本机 GGUF，mean pooling）。"""
    return {"ok": True, **evolve.build_vectors(force=force)}


@router.get("/vectors/status")
def get_vectors_status():
    from app import ai_local
    return {"routes": evolve.stats()["routes"], "vectors": evolve.stats()["vectors"],
            "embed": ai_local.embed_status()}


@router.get("/gaps")
def get_gaps(limit: int = 100, status: str = "open"):
    """没听懂的话（R31）。这是下一批路由的原料。"""
    return {"gaps": evolve.gaps(limit, status)}


@router.post("/miss")
def post_miss(b: MissBody):
    gid = evolve.record_miss(b.text, b.guess_tool, b.score, source="manual")
    if not gid:
        raise HTTPException(400, "text 必填")
    return {"ok": True, "gap_id": gid}


@router.post("/gaps/{gid}/expand")
def post_expand(gid: int, b: ExpandBody):
    """让本机模型给这条缺口写同义说法，默认直接入库成路由。"""
    r = evolve.expand_gap(gid, b.tool, max(1, min(6, b.n)), b.apply)
    if not r.get("ok") and r.get("error") != "selfcheck_rejected":
        code = 404 if r.get("error") == "gap_not_found" else 400
        raise HTTPException(code, r.get("error") or "expand_failed")
    return r


@router.post("/gaps/{gid}/dismiss")
def post_dismiss(gid: int):
    return evolve.dismiss_gap(gid)


@router.get("/gaps/{gid}/triage")
def get_triage(gid: int):
    """R33：这条缺口该直接扩写，还是先问人归哪个技能。"""
    t = evolve._gap_text(gid)
    if t is None:
        raise HTTPException(404, "gap_not_found")
    return {"ok": True, "id": gid, "text": t, **evolve.triage_text(t)}


@router.post("/gaps/{gid}/assign")
def post_assign(gid: int, b: AssignBody):
    """用户在候选里点了"就是它"：钉住技能，并把这句话本身回填成真样本（R34）。"""
    if evolve._gap_text(gid) is None:
        raise HTTPException(404, "gap_not_found")
    r = evolve.assign_gap(gid, b.tool, learn=b.learn)
    if not r.get("ok"):
        raise HTTPException(400, r.get("error") or "assign_failed")
    return r


@router.get("/hints")
def get_hints(tool: str | None = None):
    """R34：分级/自检用的词表——出厂静态表在代码里，学到的在这里。"""
    return {"hints": evolve.hints(tool), "seeded": {k: list(v) for k, v in evolve.TOOL_HINTS.items()}}


@router.post("/hints/learn")
def post_hints_learn(min_n: int = 2):
    """从路由库按工具统计"独有词"，重算词表。"""
    return evolve.learn_hints(min_n=max(1, min(5, min_n)))


@router.get("/triage/eval")
def get_triage_eval():
    """R34：分级在固定 20 例上的口径（right / wrong / ask），dev·test 分开报。"""
    return evolve.triage_eval()


@router.post("/calibrate")
def post_calibrate():
    """在 dev 用例上学每个工具的下限与间距（test 不参与，避免自己给自己打分）。"""
    r = evolve.calibrate()
    return {"ok": r.get("ok", False), **r, "table": evolve.calib()}


@router.get("/calibration")
def get_calibration():
    return {"table": evolve.calib()}


@router.post("/eval")
def post_eval(b: EvalBody | None = None):
    """固定基准：规则规划器 vs 规则+学到的路由。learn=true 时先重建路由。"""
    if b is None or b.learn:
        evolve.rebuild_routes()
    return evolve.evaluate()


@router.get("/runs")
def get_runs(limit: int = 20):
    return {"runs": evolve.runs(limit)}


@router.get("/learning-set", response_class=PlainTextResponse)
def get_dataset():
    """给将来 LoRA 用的 JSONL（SFT 三段式）。"""
    rows = evolve.dataset()
    body = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
    return PlainTextResponse(body, media_type="application/x-ndjson",
                             headers={"X-Dataset-Digest": evolve.dataset_digest(rows),
                                      "X-Dataset-Rows": str(len(rows))})
