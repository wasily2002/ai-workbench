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
