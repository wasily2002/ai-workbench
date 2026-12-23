"""外部 job runner + 断点续训（R64.1）。

为什么要有这个东西
------------------
这台机器上，单个 python 进程持续烧 CPU 大约 60–90 秒就会被环境直接回收：
没有 traceback、Windows 事件日志里也没有 1000/2004，`lora_jobs` 只能记成「进程重启中断」。
于是"一次训完 24 步"永远跑不完——能力不缺，缺的是**能被打断还能接上**的训练方式。

做法
----
不做长进程，反过来：**每段只干一点点，存盘，退出**。
- 每段的全部状态（已训步数、最新适配器目录、loss）写在 `lora_runs` 表里，跨进程累积；
- 下一段从上一段的 `adapter_model.safetensors` 续上（`PeftModel.from_pretrained`），
  不是"重新开始"，梯度历史不需要，权重接着走就行；
- 单段有**时间预算**（默认 45 s）：到点就存盘退出，宁可少训两步，也不让进程被强杀在半路；
- 谁来反复触发？外部调度：Windows 计划任务每分钟跑一次 `--once`，
  或者 `--loop` 让一个几乎不占 CPU 的父进程每隔一会儿拉起一个子进程。
- 用文件锁保证同一时刻只有一个 runner，上一段还没退干净就跳过本次。

命令行
------
    python -m app.lora_runner --once   --name wb-r64 --target 12 --steps 2 --budget 45
    python -m app.lora_runner --loop   --name wb-r64 --target 12
    python -m app.lora_runner --status --name wb-r64
    python -m app.lora_runner --install-task --name wb-r64 --target 12
    python -m app.lora_runner --remove-task

一段的返回码：0 = 正常（含"已经训完"和"锁被占用"），2 = 本段失败（已写进库，下一段可重试）。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from app.db import get_conn

RUN_DIR = Path.home() / ".ai-workbench" / "lora" / "runner"
LOCK = RUN_DIR / "runner.lock"
TASK_FILE = RUN_DIR / "task.json"
TASK_NAME = "AIWorkbenchLoraRunner"
DEFAULT_BASE = r"D:\wasily_models\qwen2_5_0_5b_hf"


# ---------------- 状态 ----------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_run(name: str) -> dict | None:
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM lora_runs WHERE name=?", (name,)).fetchone()
    return dict(r) if r else None


def list_runs(limit: int = 20) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM lora_runs ORDER BY updated_at DESC LIMIT ?",
                            (int(limit),)).fetchall()
    return [dict(r) for r in rows]


def _upsert(name: str, base_model: str, target: int, **kw) -> None:
    """建或更新一行。字段白名单，避免拼 SQL 时手滑。"""
    allowed = {"base_model", "done_steps", "seg", "adapter_dir", "last_loss", "status", "err", "log"}
    cur = get_run(name)
    with get_conn() as conn:
        if not cur:
            conn.execute("INSERT INTO lora_runs(name, base_model, target_steps, started_at, updated_at)"
                         " VALUES (?,?,?,?,?)", (name, base_model, int(target), _now(), _now()))
        sets, args = ["updated_at=?"], [_now()]
        for k, v in kw.items():
            if k in allowed:
                sets.append(f"{k}=?")
                args.append(v)
        args.append(name)
        conn.execute(f"UPDATE lora_runs SET {','.join(sets)} WHERE name=?", args)
        conn.commit()


def _append_log(name: str, line: str, keep: int = 40) -> None:
    cur = get_run(name)
    old = (cur or {}).get("log") or ""
    # 先留 keep-1 行再追加，否则每追加一次就比上限多一行（测试抓过这个 off-by-one）
    lines = [x for x in old.splitlines() if x.strip()][-(keep - 1):]
    lines.append(f"[{datetime.now().strftime('%H:%M:%S')}] {line}")
    _upsert(name, (cur or {}).get("base_model", DEFAULT_BASE), (cur or {}).get("target_steps", 0),
            log="\n".join(lines))


# ---------------- 锁 ----------------

def _pid_alive(pid: int) -> bool:
    try:
        import psutil
        return psutil.pid_exists(pid)
    except Exception:
        return False


def acquire() -> bool:
    """拿到锁就干活。上一个 runner 还活着就跳过本次（不是错误）。"""
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    if LOCK.exists():
        try:
            info = json.loads(LOCK.read_text(encoding="utf-8") or "{}")
            pid, ts = int(info.get("pid") or 0), float(info.get("ts") or 0)
        except Exception:
            pid, ts = 0, 0
        # 5 分钟还没松手，基本是被强杀在临界区里了，允许抢占
        if pid and _pid_alive(pid) and (time.time() - ts) < 300:
            return False
    LOCK.write_text(json.dumps({"pid": os.getpid(), "ts": time.time()}), encoding="utf-8")
    return True


def release() -> None:
    try:
        info = json.loads(LOCK.read_text(encoding="utf-8") or "{}")
        if int(info.get("pid") or 0) == os.getpid():
            LOCK.unlink(missing_ok=True)
    except Exception:
        pass


# ---------------- 一段训练 ----------------

def _encode_rows(tok, items: list[dict]) -> list[dict]:
    from app.lora_train import _encode
    rows = [_encode(tok, it["messages"]) for it in items]
    return [r for r in rows if any(l != -100 for l in r["labels"])]


def _gc_segs(name: str, keep: int = 2, protect: str = "") -> int:
    """删掉这个 run 的旧段目录。每段 13 MB（权重 + tokenizer 副本），60 段就是 780 MB。

    只留最近 keep 段 + 保护当前段：续训只需要上一段的权重与动量，
    更早的段除了占磁盘没有别的用途。返回删掉的个数。
    """
    import shutil

    from app.lora_train import ADAPTER_ROOT

    dirs = sorted([d for d in ADAPTER_ROOT.glob(f"{name}-seg*") if d.is_dir()],
                  key=lambda d: d.name)
    if len(dirs) <= keep:
        return 0
    drop = dirs[:-keep]
    removed = 0
    for d in drop:
        if protect and str(d) == protect:
            continue
        try:
            shutil.rmtree(d)
            removed += 1
        except Exception:
            pass
    return removed


def run_segment(name: str, target: int, steps: int = 2, base: str = DEFAULT_BASE,
                lr: float = 2e-4, r: int = 8, limit: int = 300, budget: float = 45.0) -> dict:
    """跑一段。已有进度就续，没有就新建。返回本段结果，不抛异常（错误写库）。"""
    t0 = time.time()
    cur = get_run(name)
    if cur and cur["status"] == "done":
        return {"ok": True, "skipped": "already_done", "done_steps": cur["done_steps"]}
    if not cur:
        _upsert(name, base, target, status="running", done_steps=0, seg=0)
        cur = get_run(name)
    done_steps = int(cur["done_steps"] or 0)
    target = max(done_steps, int(cur["target_steps"] or target))
    if not base or not Path(base).exists():
        # 早期版本把计划任务的 /TR 截断过，库里留下了 'D:\wasily_models\qwen2_5_' 这种坏路径；
        # 加载时用的是入参，但展示/续跑会读到它，所以这里先纠正再继续。
        base = DEFAULT_BASE if Path(DEFAULT_BASE).exists() else base
    if cur.get("base_model") != base:
        _upsert(name, base, target, base_model=base)
    if done_steps >= target:
        _finish(name, target)
        return {"ok": True, "skipped": "target_reached", "done_steps": done_steps}

    todo = min(int(steps), target - done_steps)
    _append_log(name, f"开始一段：{done_steps}/{target}，本段目标 {todo} 步")

    try:
        import torch
        from peft import LoraConfig, get_peft_model, PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer

        from app import lora_data
        from app.lora_train import ADAPTER_ROOT, MAX_SEQ, _mem_hint

        ds = lora_data.build(limit=limit)
        items = []
        for line in Path(ds["path"]).read_text(encoding="utf-8").splitlines():
            if line.strip():
                items.append(json.loads(line))

        tok = AutoTokenizer.from_pretrained(base, trust_remote_code=True)
        try:
            model = AutoModelForCausalLM.from_pretrained(
                base, dtype=torch.float32, low_cpu_mem_usage=True, trust_remote_code=True)
        except TypeError:
            model = AutoModelForCausalLM.from_pretrained(
                base, torch_dtype=torch.float32, low_cpu_mem_usage=True, trust_remote_code=True)

        prev = cur.get("adapter_dir") or ""
        if prev and (Path(prev) / "adapter_model.safetensors").exists():
            model = PeftModel.from_pretrained(model, prev, is_trainable=True)
            _append_log(name, f"续训：载入上一段 {Path(prev).name}")
        else:
            targets = [n for n in ("q_proj", "v_proj", "k_proj", "o_proj")
                       if any(f".{n}" in m for m, _ in model.named_modules())][:2] or None
            if not targets:
                raise RuntimeError("这个基座找不到注意力投影层")
            model = get_peft_model(model, LoraConfig(
                r=r, lora_alpha=max(2, r * 2), lora_dropout=0.05,
                target_modules=targets, bias="none", task_type="CAUSAL_LM"))
            _append_log(name, f"新建 LoRA r={r} on {targets}")

        try:
            model.gradient_checkpointing_enable()
            if hasattr(model, "enable_input_require_grads"):
                model.enable_input_require_grads()
        except Exception:
            pass

        rows = _encode_rows(tok, items)
        if not rows:
            raise RuntimeError("语料里没有可学的 assistant 段")

        params = [p for p in model.parameters() if p.requires_grad]
        opt = torch.optim.AdamW(params, lr=lr)
        # R64.2：把优化器动量也存下来。没有它，每段都是"从零动量走 1 步"，
        # 步数在涨、权重在随机游走——这就是 R64.1 训满 12 步反而没提分的根因。
        opt_file = Path(prev) / "optim.pt" if prev else None
        if opt_file and opt_file.exists():
            try:
                sd = torch.load(str(opt_file), map_location="cpu", weights_only=False)
                opt.load_state_dict(sd)
                _append_log(name, "续训：已载入上一段的 AdamW 动量（exp_avg / exp_avg_sq）")
            except Exception as e:
                _append_log(name, f"动量载入失败，本段按零动量走：{str(e)[:120]}")
        model.train()

        # 从上次的游标接着取语料，避免每段都只看前两条（那等于没学）
        cursor = int(cur.get("seg") or 0) * max(1, todo) % max(1, len(rows))
        did, losses = 0, []
        while did < todo:
            ex = rows[(cursor + did) % len(rows)]
            ids = torch.tensor([ex["input_ids"]], dtype=torch.long)
            lab = torch.tensor([ex["labels"]], dtype=torch.long)
            out = model(input_ids=ids, labels=lab)
            out.loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            opt.step()
            opt.zero_grad()
            did += 1
            losses.append(float(out.loss.detach()))
            # 预算到了就收手：被强杀在保存到一半，比少训两步糟得多
            if time.time() - t0 > budget and did < todo:
                _append_log(name, f"时间预算 {budget:.0f}s 到，本段提前存盘（{did}/{todo} 步）")
                break

        seg = int(cur["seg"] or 0) + 1
        outdir = ADAPTER_ROOT / f"{name}-seg{seg:02d}"
        outdir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(outdir))
        tok.save_pretrained(str(outdir))
        torch.save(opt.state_dict(), str(outdir / "optim.pt"))
        new_done = done_steps + did
        last = round(sum(losses) / max(1, len(losses)), 4)
        _upsert(name, base, target, done_steps=new_done, seg=seg, adapter_dir=str(outdir),
                last_loss=last, status="running", err="")
        (outdir / "seg_meta.json").write_text(json.dumps({
            "run": name, "seg": seg, "steps": did, "done_steps": new_done, "target": target,
            "loss": last, "seconds": round(time.time() - t0, 1), "max_seq": MAX_SEQ,
            "optim_state": True,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        _append_log(name, f"段 {seg} 完成：+{did} 步 → {new_done}/{target}，loss {last}{_mem_hint()}")

        gone = _gc_segs(name, keep=2, protect=str(outdir))
        if gone:
            _append_log(name, f"清掉旧段 {gone} 个（每段 13 MB，只留最近 2 段）")

        if new_done >= target:
            _finish(name, target)
        return {"ok": True, "seg": seg, "did": did, "done_steps": new_done,
                "target": target, "loss": last, "adapter_dir": str(outdir)}
    except Exception as e:
        msg = str(e)[:600]
        _upsert(name, base, max(target, 0), status="running", err=msg)   # 还能继续，不封死
        _append_log(name, f"本段失败（下段重试）：{msg}")
        return {"ok": False, "error": msg, "done_steps": done_steps}


def _finish(name: str, target: int) -> None:
    """训完把最后一段登记成正式适配器，页面/推理直接用名字选它。"""
    cur = get_run(name) or {}
    d = cur.get("adapter_dir") or ""
    try:
        with get_conn() as conn:
            exists = conn.execute("SELECT id FROM lora_adapters WHERE name=?", (name,)).fetchone()
            row = (name, cur.get("base_model", DEFAULT_BASE), d, 0,
                   int(cur.get("done_steps") or 0), cur.get("last_loss"), None)
            if exists:
                conn.execute("UPDATE lora_adapters SET dir=?, steps=?, final_loss=? WHERE name=?",
                             (d, row[4], row[5], name))
            else:
                conn.execute("INSERT INTO lora_adapters(name, base_model, dir, samples, steps,"
                             " final_loss, job_id) VALUES (?,?,?,?,?,?,?)", row)
            conn.commit()
        _upsert(name, cur.get("base_model", DEFAULT_BASE), target, status="done")
        _append_log(name, f"完成：{target} 步，适配器 lora:{name}")
        # 训完就撤掉每分钟触发的计划任务：不要留一个永远每分钟醒一次的僵尸调度。
        # 但只撤"归这个 run 所有"的那个——R64.1 漏了这层归属校验，结果跑一次单元测试
        # 就把线上 light 的调度删了（wb-r64b 因此卡在 9/60）。
        try:
            if task_installed() and remove_task(owner=name):
                _append_log(name, "已自动撤销计划任务 AIWorkbenchLoraRunner")
        except Exception:
            pass
    except Exception as e:
        _append_log(name, f"登记适配器失败：{e}")


# ---------------- 调度 ----------------

def _self_cmd(name: str, target: int, steps: int, budget: float, base: str) -> list[str]:
    return [sys.executable, "-m", "app.lora_runner", "--once", "--name", name,
            "--target", str(target), "--steps", str(steps), "--budget", str(budget),
            "--base", base]


def _repo_root() -> str:
    return str(Path(__file__).resolve().parent.parent)


def _env() -> dict:
    env = dict(os.environ)
    root = _repo_root()
    env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def loop(name: str, target: int, steps: int, budget: float, base: str, gap: float = 2.0) -> None:
    """父进程只负责"拉子进程"，自己几乎不占 CPU：被杀也只是下一轮没拉起。

    子进程干一段就退，所以即使子进程被环境回收，父进程下一轮还能接着干——
    这就是"外部 job runner"的核心：状态在库里，进程可以随便死。
    """
    print(f"[runner] loop name={name} target={target} 每段 {steps} 步 / 预算 {budget:.0f}s")
    while True:
        cur = get_run(name)
        if cur and cur["status"] in ("done", "paused"):
            print(f"[runner] {name} {cur['status']}（{cur['done_steps']}/{cur['target_steps']}），退出")
            return
        p = subprocess.run(_self_cmd(name, target, steps, budget, base),
                           cwd=_repo_root(), env=_env())
        print(f"[runner] 段退出码 {p.returncode}")
        time.sleep(gap)


def install_task(name: str, target: int, steps: int, budget: float, base: str) -> str:
    """注册 Windows 计划任务：每分钟跑一段。这是真正"外部"的调度，与 agent 无关。

    坑：`schtasks /TR` 的动作串最长 261 字符，把整条命令塞进去会被截断
    （实测 `...qwen2_5_0_5b_hf` 被砍成 `...qwen2_5_`，模型路径直接失效）。
    所以这里先落一个 `.cmd` 包装脚本，计划任务只指向那个短路径。
    """
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    bat = RUN_DIR / "run_once.cmd"
    body = (
        "@echo off\r\n"
        f'set PYTHONPATH={_repo_root()}\r\n'
        f'cd /d {_repo_root()}\r\n'
        f'"{sys.executable}" -m app.lora_runner --once --name {name} --target {target}'
        f' --steps {steps} --budget {budget:.0f} --base "{base}"\r\n'
    )
    bat.write_text(body, encoding="utf-8")
    subprocess.run(["schtasks", "/Create", "/F", "/SC", "MINUTE", "/MO", "1",
                    "/TN", TASK_NAME, "/TR", str(bat)], check=True, capture_output=True)
    # 记下这个任务是为哪个 run 装的：否则任何一次 _finish（包括单元测试）都能把线上调度删掉。
    TASK_FILE.write_text(json.dumps({"name": name, "target": target, "steps": steps,
                                     "budget": budget, "base": base,
                                     "at": _now()}, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    return str(bat)


def task_owner() -> str:
    """计划任务服务的 run 名字（没有记录返回空串）。"""
    try:
        return (json.loads(TASK_FILE.read_text(encoding="utf-8")) or {}).get("name", "")
    except Exception:
        return ""


def remove_task(force: bool = False, owner: str = "") -> bool:
    """撤计划任务。默认只撤"归这个 run 所有"的，避免误删别人的调度。

    force=True 才是无条件删除（给「撤计划任务」按钮和 CLI 用）。
    """
    if not force:
        cur = task_owner()
        if cur and owner and cur != owner:
            return False
    p = subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME], capture_output=True)
    if p.returncode == 0:
        TASK_FILE.unlink(missing_ok=True)
    return p.returncode == 0


def task_info() -> str:
    """查计划任务。中文 Windows 的 schtasks 是 GBK 输出，按 locale 解码，别让它静默变空。"""
    p = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME], capture_output=True)
    raw = (p.stdout or b"") + (p.stderr or b"")
    for enc in ("gbk", "utf-8", "mbcs"):
        try:
            return raw.decode(enc).strip()
        except Exception:
            continue
    return raw.decode("utf-8", "ignore").strip()


def task_installed() -> bool:
    """只看返回码：0 = 任务存在。比在中文/英文输出里找关键字可靠。"""
    return subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME],
                          capture_output=True).returncode == 0


# ---------------- CLI ----------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="LoRA 外部 runner（分段 + 断点续训）")
    ap.add_argument("--once", action="store_true", help="只跑一段就退出（给计划任务用）")
    ap.add_argument("--loop", action="store_true", help="循环拉起子进程直到训完")
    ap.add_argument("--status", action="store_true", help="看进度")
    ap.add_argument("--install-task", action="store_true", help="注册每分钟触发的计划任务")
    ap.add_argument("--remove-task", action="store_true", help="删掉计划任务")
    ap.add_argument("--name", default="wb-r64")
    ap.add_argument("--target", type=int, default=12)
    ap.add_argument("--steps", type=int, default=2, help="每段步数")
    ap.add_argument("--budget", type=float, default=45.0, help="每段时间预算（秒）")
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--r", type=int, default=8)
    ap.add_argument("--limit", type=int, default=300)
    a = ap.parse_args(argv)

    if a.status:
        cur = get_run(a.name)
        print(json.dumps(cur or {"name": a.name, "note": "还没有这个 run"}, ensure_ascii=False, indent=2))
        return 0
    if a.remove_task:
        print("已删除" if remove_task(force=True) else "没有这个计划任务")
        return 0
    if a.install_task:
        tr = install_task(a.name, a.target, a.steps, a.budget, a.base)
        print("已注册计划任务：\n" + tr)
        return 0
    if a.loop:
        loop(a.name, a.target, a.steps, a.budget, a.base)
        return 0

    # 默认就是 --once
    if not acquire():
        print("[runner] 上一段还在跑，本次跳过")
        return 0
    try:
        res = run_segment(a.name, a.target, a.steps, a.base, a.lr, a.r, a.limit, a.budget)
    finally:
        release()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main())
