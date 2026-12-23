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
    init_adapter: str = ""      # 分段续训：从这个适配器接着训


class UseBody(BaseModel):
    name: str


class SmokeBody(BaseModel):
    text: str = "把 3 号图纸的孔位公差核一遍"
    max_tokens: int = 96


@router.get("/stats")
def get_stats():
    """手上有多少真实语料、现在训过什么、能不能训。页面首屏就靠这一个接口。"""
    adapters = lora_train.list_adapters()
    try:
        from app.db import get_conn
        with get_conn() as conn:
            for a in adapters:
                rows = [dict(x) for x in conn.execute(
                    "SELECT score, tool_acc, alias_tool_acc, reply_hit, total, seconds, created_at "
                    "FROM lora_evals WHERE adapter=? ORDER BY id DESC LIMIT 6",
                    (a["name"],)).fetchall()]
                rows.reverse()
                a["evals"] = rows
                a["last_eval"] = rows[-1] if rows else None
    except Exception:
        for a in adapters:
            a["evals"], a["last_eval"] = [], None
    return {"data": lora_data.stats(), "train": lora_train.preflight(),
            "serve": lora_serve.status(), "adapters": adapters,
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
        return lora_train.start_job(b.base_model, b.steps, b.lr, b.r, b.limit, b.name,
                                    init_adapter=b.init_adapter)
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
    """R64：适配器列表顺带带出「最近 6 次评测」，页面就能画趋势而不用逐个再查。"""
    from app.db import get_conn
    ads = lora_train.list_adapters()
    with get_conn() as conn:
        for a in ads:
            rows = [dict(x) for x in conn.execute(
                "SELECT score, tool_acc, alias_tool_acc, reply_hit, total, seconds, created_at "
                "FROM lora_evals WHERE adapter=? ORDER BY id DESC LIMIT 6",
                (a["name"],)).fetchall()]
            rows.reverse()
            a["evals"] = rows
            a["last_eval"] = rows[-1] if rows else None
    return {"adapters": ads, "serve": lora_serve.status()}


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


class EvalBody(BaseModel):
    limit: int = 0          # 0 = 整个留出集；调小只用于冒烟
    offset: int = 0         # 分片起点（这台机器上一条请求跑太久会被宿主杀掉）


@router.get("/eval/holdout")
def get_holdout():
    """留出集现状：多少条、冻没冻结、按来源怎么分。"""
    from app import lora_eval
    info = lora_eval.ensure_holdout()
    rows = lora_eval.load_holdout()
    by = {}
    for r in rows:
        by[r["kind"]] = by.get(r["kind"], 0) + 1
    return {"holdout": info, "by_kind": by,
            "preview": [{k: r[k] for k in ("id", "kind", "gold_tool")} for r in rows[:8]]}


@router.post("/adapters/{name}/eval")
def post_eval(name: str, b: EvalBody):
    """R63：跑固定留出集。这是唯一能拿来比「训前 vs 训后」的数。"""
    import json
    import time

    from app import lora_eval
    from app.db import get_conn

    a = lora_train.get_adapter(name)
    if not a:
        raise HTTPException(404, "adapter_not_found")
    t0 = time.time()
    try:
        r = lora_eval.run(a["name"], limit=b.limit, offset=max(0, b.offset))
    except Exception as e:
        raise HTTPException(503, f"评测失败：{e}")
    secs = round(time.time() - t0, 1)
    with get_conn() as conn:
        conn.execute("INSERT INTO lora_evals(adapter, holdout_file, total, passed, score, "
                     "tool_acc, alias_tool_acc, reply_hit, seconds, detail_json)"
                     " VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (a["name"], str(lora_eval.holdout_path()), r["total"], r["passed"], r["score"],
                      r["tool_acc"], r.get("alias_tool_acc"), r["reply_hit"], secs,
                      json.dumps(r["items"], ensure_ascii=False)))
        conn.commit()
    return {**r, "seconds": secs}


@router.get("/adapters/{name}/evals")
def get_evals(name: str, limit: int = 10):
    from app.db import get_conn
    with get_conn() as conn:
        rows = [dict(x) for x in conn.execute(
            "SELECT id, adapter, total, passed, score, tool_acc, alias_tool_acc, reply_hit, seconds,"
            " created_at FROM lora_evals WHERE adapter=? ORDER BY id DESC LIMIT ?",
            (name.replace("lora:", ""), limit)).fetchall()]
    return {"evals": rows}


# ---------------- R64.1 分段训练（外部 runner） ----------------

class RunBody(BaseModel):
    name: str = "wb-r64"
    target: int = 12
    steps: int = 2
    budget: float = 45.0
    base_model: str = ""
    lr: float = 2e-4
    r: int = 8
    limit: int = 300


@router.get("/runs")
def get_runs(limit: int = 10):
    """分段训练进度：哪一段训到第几步、loss 多少、卡在哪。"""
    from app import lora_runner
    return {"runs": lora_runner.list_runs(limit)}


@router.get("/runner/task")
def get_runner_task():
    """计划任务是否已注册（真正的外部调度，跟这个服务在不在没关系）。"""
    from app import lora_runner
    return {"task": lora_runner.TASK_NAME, "installed": lora_runner.task_installed(),
            "owner": lora_runner.task_owner(), "raw": lora_runner.task_info()[:600]}


@router.post("/runner/install")
def post_runner_install(b: RunBody):
    """注册每分钟触发一次的计划任务：每段很短、被杀也无所谓，下一分钟接着续。"""
    from app import lora_runner
    try:
        tr = lora_runner.install_task(b.name, b.target, b.steps, b.budget,
                                      b.base_model or lora_runner.DEFAULT_BASE)
    except Exception as e:
        raise HTTPException(500, f"注册计划任务失败：{e}")
    return {"ok": True, "task": lora_runner.TASK_NAME, "cmd": tr}


@router.post("/runner/uninstall")
def post_runner_uninstall():
    from app import lora_runner
    return {"ok": lora_runner.remove_task(force=True)}


@router.post("/runs/{name}/once")
def post_run_once(name: str, b: RunBody | None = None):
    """手动推一段（页面上点「推一段」）。同样受 45 s 预算保护。"""
    from app import lora_runner
    bb = b or RunBody()
    if not lora_runner.acquire():
        return {"ok": True, "skipped": "locked"}
    try:
        res = lora_runner.run_segment(name, bb.target, bb.steps,
                                      bb.base_model or lora_runner.DEFAULT_BASE,
                                      bb.lr, bb.r, bb.limit, bb.budget)
    finally:
        lora_runner.release()
    return res


@router.post("/runs/{name}/pause")
def post_run_pause(name: str):
    from app import lora_runner
    cur = lora_runner.get_run(name)
    if not cur:
        raise HTTPException(404, "run_not_found")
    lora_runner._upsert(name, cur["base_model"], cur["target_steps"], status="paused")
    return {"ok": True, "status": "paused"}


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
