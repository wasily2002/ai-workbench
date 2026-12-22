"""R62：真 LoRA 的对外接口——看料 → 构图 → 开训 → 看进度 → 试一句 → 选它当模型。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import ai_local, lora_data, lora_serve, lora_train

router = APIRouter(prefix="/api/lora", tags=["lora"])


class BuildBody(BaseModel):
    limit: int = 300


class TrainBody(BaseModel):
    base_model: str
    steps: int = 120
    lr: float = 2e-4
    r: int = 8
    limit: int = 300
    name: str = ""


class UseBody(BaseModel):
    name: str


class SmokeBody(BaseModel):
    text: str = "把 3 号图纸的孔位公差核一遍"
    max_tokens: int = 96


@router.get("/stats")
def get_stats():
    """手上有多少真实语料、现在训过什么、能不能训。页面首屏就靠这一个接口。"""
    return {"data": lora_data.stats(), "train": lora_train.preflight(),
            "serve": lora_serve.status(), "adapters": lora_train.list_adapters(),
            "jobs": lora_train.list_jobs(5)}


@router.post("/dataset")
def post_dataset(b: BuildBody):
    if not (8 <= b.limit <= 5000):
        raise HTTPException(400, "bad_limit")
    out = lora_data.build(limit=b.limit)
    if out["total"] < 8:
        raise HTTPException(422, f"真实样本只有 {out['total']} 条，先让工作台多跑几轮再训")
    return out


@router.get("/dataset")
def get_dataset(limit: int = 20):
    """抽样看看实际喂进去的是什么（格式对不对、有没有脏数据）。"""
    import json
    from pathlib import Path
    p = Path(lora_data.DATA_DIR) / "sft.jsonl"
    if not p.exists():
        return {"path": str(p), "exists": False, "samples": []}
    rows = []
    with p.open("r", encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i >= limit:
                break
            rows.append(json.loads(line))
    return {"path": str(p), "exists": True, "samples": rows}


@router.post("/jobs")
def post_job(b: TrainBody):
    try:
        return lora_train.start_job(b.base_model, b.steps, b.lr, b.r, b.limit, b.name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(409, str(e))


@router.get("/jobs")
def get_jobs(limit: int = 20):
    return {"jobs": lora_train.list_jobs(limit)}


@router.get("/jobs/{jid}")
def get_job(jid: int):
    j = lora_train.job_detail(jid)
    if not j:
        raise HTTPException(404, "job_not_found")
    return j


@router.post("/jobs/{jid}/cancel")
def post_cancel(jid: int):
    try:
        return lora_train.cancel(jid)
    except KeyError:
        raise HTTPException(404, "job_not_found")


@router.get("/adapters")
def get_adapters():
    return {"adapters": lora_train.list_adapters(), "serve": lora_serve.status()}


@router.delete("/adapters/{name}")
def del_adapter(name: str):
    try:
        return lora_train.delete_adapter(name)
    except KeyError:
        raise HTTPException(404, "adapter_not_found")


@router.post("/adapters/{name}/use")
def post_use(name: str):
    """把某个适配器设成全工作台的当前模型（模型下拉里同样能选，这里是快捷方式）。"""
    try:
        return ai_local.use_model(f"lora:{name.replace('lora:', '')}")
    except KeyError:
        raise HTTPException(404, "adapter_not_found")


@router.post("/adapters/{name}/smoke")
def post_smoke(name: str, b: SmokeBody):
    """真跑一句，把输出和耗时一起回给页面——这是「它到底学没学到」的唯一证据。"""
    import time
    a = lora_train.get_adapter(name)
    if not a:
        raise HTTPException(404, "adapter_not_found")
    t0 = time.time()
    try:
        text = lora_serve.chat(f"lora:{a['name']}",
                               [{"role": "user", "content": b.text}],
                               max_tokens=b.max_tokens, temperature=0.3)
    except Exception as e:
        raise HTTPException(503, f"推理失败：{e}")
    return {"text": text, "elapsed_ms": int((time.time() - t0) * 1000),
            "model": f"lora:{a['name']}"}
