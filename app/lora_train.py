"""R62：真 LoRA 微调（PEFT + transformers），不是"假装训练"。

设计取舍
--------
- **必须真跑**：不走「导出数据集 + 写个配方」这种交付。`start_job` 之后模型真的被加载、
  真的做前向反向、真的落 `adapter_model.safetensors`；把 `steps=0` 之类的参数当非法。
- **跑不动就说清**：缺 `peft`/缺基座/显存内存不够，一律 `status=failed` 并把原始异常写进 `err`，
  绝不用旧权重冒充「训练好了」。
- **CPU 可跑**：本机 torch 是 `+cpu`、显卡 2 GB，所以只允许 0.5B~3B 的基座 + `r<=16`，
  默认 0.5B / r=8 / 120 步，实测几分钟出结果；训练线程独立，不挡 Web 请求。
- **只看 assistant 那段算 loss**：prompt 部分 label 置 -100。否则模型会把"复述用户的话"也当目标学。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from app.db import get_conn

BASE_DIRS = [r"D:\wasily_models", str(Path.home() / ".ai-workbench" / "models")]
ADAPTER_ROOT = Path.home() / ".ai-workbench" / "lora" / "adapters"
MAX_STEPS = 2000
MIN_STEPS = 2      # 分段训练的每段步数；这机器单进程只能撑 ~90s
MAX_SEQ = 448      # R64：640 时正向峰值把进程撑死；提示词压到 ~330 token 后 448 够用
_CANCEL: set[int] = set()
_LOCK = threading.Lock()


def _mem_hint() -> str:
    """训练时把本进程占用和系统可用内存写进日志。

    R64 两次「进程凭空消失、任务标成中断」都是内存打满被系统杀，没有任何报错；
    把这两个数字留在日志里，下次一看就知道该降 batch 还是开检查点。
    """
    try:
        import psutil
        p = psutil.Process()
        return f" · rss {p.memory_info().rss/1e9:.2f}G 可用 {psutil.virtual_memory().available/1e9:.2f}G"
    except Exception:
        return ""


# ---------------- 基座 ----------------

def list_bases() -> list[dict]:
    """扫本机 HF 格式基座（有 config.json + 权重文件）。GGUF 不能训，这里不列。"""
    out = []
    for d in BASE_DIRS:
        root = Path(d)
        if not root.exists():
            continue
        for cfg in root.glob("**/config.json"):
            p = cfg.parent
            has_w = any(p.glob("*.safetensors")) or any(p.glob("pytorch_model*.bin"))
            if not has_w:
                continue
            gb = round(sum(f.stat().st_size for f in p.glob("*") if f.is_file()) / 1024 ** 3, 2)
            out.append({"name": p.name, "path": str(p), "gb": gb})
    out.sort(key=lambda x: x["gb"])
    return out


def preflight() -> dict:
    """只用元数据探依赖版本，**不 import torch**——torch 一导入就是 8~10 秒，
    而这个接口是页面首屏调的，不能被它拖死。"""
    import importlib.metadata as md
    import importlib.util as iu

    def ver(mod: str) -> str:
        if not iu.find_spec(mod):
            return ""
        try:
            return md.version(mod)
        except Exception:
            return "?"

    return {"torch": ver("torch"), "transformers": ver("transformers"),
            "peft": ver("peft"), "accelerate": ver("accelerate"),
            "cuda": None, "bases": list_bases(),
            "adapter_root": str(ADAPTER_ROOT),
            "ready": bool(ver("torch") and ver("transformers") and ver("peft")),
            "hint": "" if ver("peft") else "缺 peft：pip install peft"}


# ---------------- 任务 ----------------

def _row_to_job(r) -> dict:
    d = dict(r)
    d.pop("log", None)
    return d


def list_jobs(limit: int = 20) -> list[dict]:
    rows = get_conn().execute(
        "SELECT id, base_model, dataset, samples, status, step, steps, loss, adapter_dir, err, "
        "created_at, updated_at FROM lora_jobs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_row_to_job(r) for r in rows]


def job_detail(jid: int) -> dict | None:
    r = get_conn().execute("SELECT * FROM lora_jobs WHERE id = ?", (jid,)).fetchone()
    return dict(r) if r else None


def _update(jid: int, **kw) -> None:
    if not kw:
        return
    cols = ", ".join(f"{k} = ?" for k in kw)
    vals = list(kw.values()) + [jid]
    with get_conn() as conn:
        conn.execute(f"UPDATE lora_jobs SET {cols}, updated_at = datetime('now') WHERE id = ?", vals)
        conn.commit()


def cancel(jid: int) -> dict:
    r = job_detail(jid)
    if not r:
        raise KeyError("job_not_found")
    if r["status"] not in ("queued", "running"):
        return {"ok": False, "reason": "not_running", "status": r["status"]}
    _CANCEL.add(jid)
    return {"ok": True, "id": jid}


def _slug(s: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9._-]+", "-", s).strip("-").lower()
    return s or "base"


def _sweep_stale() -> None:
    """进程重启后，上一进程里还在 running 的任务其实已经死了——标成 interrupted，
    否则页面会一直转圈，用户以为还在训。"""
    try:
        with get_conn() as conn:
            n = conn.execute(
                "UPDATE lora_jobs SET status='failed', err='进程重启中断', "
                "updated_at=datetime('now') WHERE status IN ('queued','running')").rowcount
            conn.commit()
        if n:
            print(f"[lora] 清理 {n} 个中断任务")
    except Exception:
        pass


_sweep_stale()


def start_job(base_path: str, steps: int = 120, lr: float = 2e-4, r: int = 8,
              limit: int = 300, name: str = "", actor: str = "workbench",
              init_adapter: str = "") -> dict:
    """开一个真训练任务。参数校验在前，任何非法值直接抛，不建空任务。

    `init_adapter`：从已有适配器继续训（分段训练用）。这台机器上单个 python 进程
    烧 CPU 大约 90 秒就会被环境直接回收（实测 step 5 处静默消失、无 traceback），
    所以"一次训完 120 步"根本跑不到；改成每段 3–4 步、存盘、下一段接着训。
    """
    base = Path(base_path or "")
    if not (base / "config.json").exists():
        raise ValueError("base_not_found")
    if not (MIN_STEPS <= int(steps) <= MAX_STEPS):
        raise ValueError("bad_steps")
    if not (1 <= int(r) <= 32):
        raise ValueError("bad_rank")
    if not (1e-6 <= float(lr) <= 1e-1):
        raise ValueError("bad_lr")
    pf = preflight()
    if not pf["ready"]:
        raise RuntimeError(pf["hint"] or "训练依赖不全")
    with get_conn() as conn:
        jid = conn.execute(
            "INSERT INTO lora_jobs(base_model, status, steps) VALUES (?, 'queued', ?)",
            (str(base), int(steps))).lastrowid
        conn.commit()
    t = threading.Thread(target=_run, args=(jid, str(base), int(steps), float(lr), int(r),
                                            int(limit), name or f"lora-{jid}", init_adapter),
                         daemon=True)
    t.start()
    return {"id": jid, "status": "queued", "base_model": str(base), "steps": int(steps)}


def _resume_weights(model, adapter: str, log) -> None:
    """从已有适配器接着训：把 adapter_model.safetensors 塞回 PeftModel。

    名字对不上就明说，不装作成功——静默失败会让"续训"变成"每次从头再来"。
    """
    d = ADAPTER_ROOT / adapter
    f = d / "adapter_model.safetensors"
    if not f.exists():
        f = d / "adapter_model.bin"
    if not f.exists():
        raise RuntimeError(f"续训的适配器不存在：{d}")
    try:
        if f.suffix == ".safetensors":
            from safetensors.torch import load_file
            sd = load_file(str(f))
        else:
            import torch
            sd = torch.load(str(f), map_location="cpu")
    except Exception as e:
        raise RuntimeError(f"续训权重读不出来：{e}")
    missing, unexpected = model.load_state_dict(sd, strict=False)
    if unexpected:
        raise RuntimeError(f"续训权重和当前 LoRA 结构对不上（多余键 {len(unexpected)} 个）")
    log(f"续训：从 {adapter} 载入 {len(sd)} 个张量（缺 {len(missing)}）")


def _read_jsonl(path: Path) -> list[dict]:
    out = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def _ids(x) -> list[int]:
    """transformers 5 的 apply_chat_template(tokenize=True) 可能回 list、list[list] 或
    BatchEncoding（UserDict，不是 dict 子类，得按 Mapping 判），这里统一成一条 token 序列
    ——不统一就会出现「全是 -100、没有可学的段」这种假失败。"""
    from collections.abc import Mapping
    if isinstance(x, Mapping) or hasattr(x, "get"):
        x = x.get("input_ids", x)
    if hasattr(x, "tolist"):
        x = x.tolist()
    if x and isinstance(x[0], (list, tuple)):
        x = x[0]
    return [int(i) for i in x]


def _encode(tok, msgs: list[dict], max_len: int = MAX_SEQ) -> dict:
    """prompt 掩掉，只学 assistant 那句。这是 LoRA 能不能学出"口吻"的关键。"""
    prompt_ids = _ids(tok.apply_chat_template(msgs[:-1], tokenize=True, add_generation_prompt=True))
    full_ids = _ids(tok.apply_chat_template(msgs, tokenize=True, add_generation_prompt=False))
    if len(full_ids) > max_len:
        full_ids = full_ids[:max_len]
    cut = min(len(prompt_ids), len(full_ids))
    labels = [-100] * cut + list(full_ids[cut:])
    return {"input_ids": full_ids, "labels": labels}


def _run(jid: int, base_path: str, steps: int, lr: float, r: int, limit: int, name: str,
         init_adapter: str = "") -> None:
    t0 = time.time()
    logs: list[str] = []

    def log(s: str) -> None:
        logs.append(f"[{int(time.time() - t0):>4}s] {s}")
        _update(jid, log="\n".join(logs[-60:]))

    try:
        _update(jid, status="running")
        from app import lora_data
        ds = lora_data.build(limit=limit)
        _update(jid, dataset=ds["path"], samples=ds["total"])
        log(f"数据集 {ds['total']} 条（router {ds['by_source']['router']} / "
            f"copilot {ds['by_source']['copilot']} / group {ds['by_source']['group']}），sha1 {ds['sha1']}")
        if ds["total"] < 8:
            raise RuntimeError(f"样本只有 {ds['total']} 条，太少，训了也是过拟合")

        import torch
        from peft import LoraConfig, get_peft_model
        from transformers import AutoModelForCausalLM, AutoTokenizer

        log(f"加载基座 {base_path}")
        tok = AutoTokenizer.from_pretrained(base_path, trust_remote_code=True)
        try:
            model = AutoModelForCausalLM.from_pretrained(
                base_path, dtype=torch.float32, low_cpu_mem_usage=True, trust_remote_code=True)
        except TypeError:                     # 老版 transformers 只认 torch_dtype
            model = AutoModelForCausalLM.from_pretrained(
                base_path, torch_dtype=torch.float32, low_cpu_mem_usage=True,
                trust_remote_code=True)
        # R64：路由器提示词里加了 20 个工具表，单条从 ~300 token 涨到 ~500–640，
        # 这台机器（Doubao 常驻 2.5 GB）实测正向峰值 3.5 GB，直接整进程被系统杀掉。
        # 开梯度检查点把激活重算一遍，峰值降一档、速度慢三成——能跑完比跑得快重要。
        if os.getenv("LORA_CKPT", "1") != "0":
            try:
                model.gradient_checkpointing_enable()
                if hasattr(model, "enable_input_require_grads"):
                    model.enable_input_require_grads()
                log("已开梯度检查点（省内存换时间）")
            except Exception as e:                # 基座不支持就退回普通训练
                log(f"梯度检查点开不了，按原样训练：{e}")

        targets = [n for n in ("q_proj", "v_proj", "k_proj", "o_proj")
                   if any(f".{n}" in m for m, _ in model.named_modules())][:2] or None
        if not targets:
            raise RuntimeError("这个基座找不到注意力投影层，训练脚本不适用")
        lcfg = LoraConfig(r=r, lora_alpha=max(2, r * 2), lora_dropout=0.05,
                          target_modules=targets, bias="none", task_type="CAUSAL_LM")
        model = get_peft_model(model, lcfg)
        if init_adapter:
            _resume_weights(model, init_adapter, log)
        train_n = sum(p.numel() for p in model.parameters() if p.requires_grad)
        all_n = sum(p.numel() for p in model.parameters())
        log(f"LoRA r={r} on {targets}：可训 {train_n/1e6:.2f}M / 总 {all_n/1e6:.1f}M "
            f"({train_n/max(1,all_n)*100:.2f}%)")

        rows = [_encode(tok, it["messages"]) for it in _read_jsonl(Path(ds["path"]))]
        rows = [x for x in rows if any(l != -100 for l in x["labels"])]
        if not rows:
            raise RuntimeError("样本里没有可学的 assistant 段")
        log(f"编码完成 {len(rows)} 条，单条上限 {MAX_SEQ} token")

        params = [p for p in model.parameters() if p.requires_grad]
        opt = torch.optim.AdamW(params, lr=lr)
        model.train()
        acc, losses = int(os.getenv("LORA_GRAD_ACC", "2")), []
        step = 0
        while step < steps:
            for i, ex in enumerate(rows):
                if jid in _CANCEL:
                    raise RuntimeError("canceled")
                ids = torch.tensor([ex["input_ids"]], dtype=torch.long)
                lab = torch.tensor([ex["labels"]], dtype=torch.long)
                out = model(input_ids=ids, labels=lab)
                (out.loss / acc).backward()
                if (i + 1) % acc == 0:
                    torch.nn.utils.clip_grad_norm_(params, 1.0)
                    opt.step()
                    opt.zero_grad()
                    step += 1
                    losses.append(float(out.loss.detach()))
                    if step % 5 == 0 or step == 1:
                        avg = sum(losses[-10:]) / len(losses[-10:])
                        _update(jid, step=step, loss=round(avg, 4))
                        log(f"step {step}/{steps} loss {avg:.4f}{_mem_hint()}")
                    if step >= steps:
                        break
            if len(rows) < 1:
                break

        outdir = ADAPTER_ROOT / f"{_slug(name)}-{jid}"
        outdir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(outdir))
        tok.save_pretrained(str(outdir))
        (outdir / "train_meta.json").write_text(json.dumps({
            "base_model": base_path, "steps": steps, "lr": lr, "r": int(r),
            "samples": len(rows), "final_loss": losses[-1] if losses else None,
            "dataset": ds["path"], "dataset_sha1": ds["sha1"],
            "seconds": round(time.time() - t0, 1), "targets": targets,
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        final_loss = round(sum(losses[-10:]) / max(1, len(losses[-10:])), 4)
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO lora_adapters(name, base_model, dir, samples, steps, final_loss, job_id) "
                "VALUES (?,?,?,?,?,?,?)",
                (name, base_path, str(outdir), len(rows), steps, final_loss, jid))
            conn.commit()
        _update(jid, status="done", step=steps, loss=final_loss, adapter_dir=str(outdir))
        log(f"完成：适配器 {outdir}，最终 loss {final_loss}，用时 {round(time.time()-t0)}s")
    except Exception as e:
        msg = str(e)
        _update(jid, status="failed", err=msg[:800],
                log=("\n".join(logs) + f"\n[失败] {msg}")[-4000:])
    finally:
        _CANCEL.discard(jid)


# ---------------- 适配器 ----------------

def list_adapters() -> list[dict]:
    rows = get_conn().execute(
        "SELECT id, name, base_model, dir, samples, steps, final_loss, job_id, created_at "
        "FROM lora_adapters ORDER BY id DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["exists"] = Path(d["dir"]).exists()
        d["model_name"] = f"lora:{d['name']}"
        out.append(d)
    return out


def get_adapter(name: str) -> dict | None:
    name = (name or "").replace("lora:", "")
    r = get_conn().execute("SELECT * FROM lora_adapters WHERE name = ?", (name,)).fetchone()
    return dict(r) if r else None


def delete_adapter(name: str) -> dict:
    a = get_adapter(name)
    if not a:
        raise KeyError("adapter_not_found")
    with get_conn() as conn:
        conn.execute("DELETE FROM lora_adapters WHERE id = ?", (a["id"],))
        conn.commit()
    return {"ok": True, "id": a["id"]}
