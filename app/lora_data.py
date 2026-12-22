"""R62：把工作台自己跑出来的真实语料，做成能喂给 LoRA 的 SFT 集。

为什么从这里取而不是网上找数据集
--------------------------------
这个工作台要的是「像它自己在干活」：路由到哪个工具、怎么回话、群聊里哪种口吻。
这些都躺在三张现成的表里：

1. `evolve_samples`  —— 每次工具路由的（用户原话 → 命中工具 + 参数），成功样本直接教「听懂了该调什么」；
2. `ai_messages`     —— 副驾的历史对话（user/assistant 成对），教「怎么答」；
3. `group_messages`  —— 群聊里人对 AI 的提问与 AI 的实际回复，教「在群里怎么说话」。

三条规矩
--------
- **只用真实发生过的**：不去合成、不补写；没有就少一点，宁可 20 条也不编 200 条。
- **去重按用户话**：同一句话重复出现只留一条，否则模型会被高频短句带偏。
- **可复现**：按 id 升序取、固定随机种子、`sha1` 记在文件头旁，重跑同一份数据得到同一份集。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from app.db import get_conn


def _dir() -> Path:
    """R62.1：语料目录跟着工作区走。以前固定写死 ~/.ai-workbench/lora，于是跑一次
    pytest（测试用临时工作区）就把真实语料的 sft.jsonl 覆盖成二十来条，页面上的
    「已构图 156 条」看起来像凭空缩水。现在 WORKBENCH_WORKSPACE 有值就用它。"""
    ws = os.environ.get("WORKBENCH_WORKSPACE")
    return (Path(ws) / "lora") if ws else (Path.home() / ".ai-workbench" / "lora")


DATA_DIR = _dir()

# R64：路由器的工具表。R63 实测的根因不是"听不懂"，而是 0.5B 在没见过工具名清单时
# 会自己编通用叫法（math / open / rooms / find / search …）。所以系统提示里必须
# **把 20 个工具 id 原样列出来**，并明确"只许复制、不许翻译"。
# 这张表和 ai_copilot.SKILLS 必须一致，tests/test_r64_router.py 会做集合断言。
ROUTER_TOOLS: tuple[tuple[str, str], ...] = (
    ("workspace.overview", "工作台概览"),
    ("files.search", "检索文件"),
    ("world.list", "星体列表"),
    ("world.locate", "经纬转坐标"),
    ("compute.stats", "算力账本"),
    ("compute.publish", "发任务单"),
    ("compute.board", "任务板"),
    ("time.now", "现在时间"),
    ("file.read", "读文件"),
    ("doc.read", "读PDF/图"),
    ("doc.resume", "续读下一页"),
    ("file.write", "改文件"),
    ("arm.pick", "机械臂搬运"),
    ("room.list", "看房间"),
    ("bldg.enter", "进楼"),
    ("bench.pin", "钉工位"),
    ("code.edit", "改代码"),
    ("shell.run", "跑命令"),
    ("git.status", "git 改动"),
    ("room.route", "室内导航"),
)

# R64：0.5B 在 CPU 上训，提示词长度直接决定能不能跑完（640 token 时进程会被系统杀掉）。
# 所以工具表只留「id + 四五个字的职责」，20 个全列，靠 id 本身表达语义。
_TOOL_TABLE = "、".join(n for n, _ in ROUTER_TOOLS)

ROUTER_SYS = (
    "你是工作台的路由器。只输出一行 JSON："
    '{"tool":"<工具名>","args":{}}。\n'
    "工具名只能从下表原样复制，禁止改写、翻译、缩写、自造：\n"
    f"{_TOOL_TABLE}\n"
    '听不懂或不用动手时输出 {"tool":null,"args":{}}。\n'
    '例：「现在几点」→ {"tool":"time.now","args":{}}\n'
    '例：「算个积分」→ {"tool":null,"args":{}}\n'
    '例：「搜公差」→ {"tool":"files.search","args":{"q":"公差"}}'
)
COPILOT_SYS = ("你是这台工作台的办公副驾。回答用中文、先给结论再给要点，不寒暄；"
               "涉及本机文件或算力时只给可执行的下一步。")
GROUP_SYS = ("你在一个工作群里，是被拉进来的 AI 成员。说话短、先给数、不抢话；"
             "只回答被点名的那件事。")

MAX_CHARS = 900          # 单条太长会把上下文挤满，训练也慢
MIN_CHARS = 2


def _clean(s: str) -> str:
    s = (s or "").replace("\r", "")
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def _ok_len(s: str) -> bool:
    return MIN_CHARS <= len(s) <= MAX_CHARS


def _from_router(limit: int) -> tuple[list[dict], int]:
    """工具路由样本：成功样本 → 「原话 ⇒ 工具+参数」。

    R64 修了一处会污染训练集的写法：以前所有 ok=0 的样本都教成「别调工具」。
    但失败至少分两种，混在一起会把「环境出错」教成「我不该动手」：
      · 工具名压根不存在（模型自己编的 compute.ledger 之类）→ 真·理解错，留作负例；
      · 工具名是对的但执行失败（目录不存在、超时）→ 是环境问题，直接丢弃，不教。
    """
    known = {n for n, _ in ROUTER_TOOLS}
    rows = get_conn().execute(
        "SELECT text, tool, args_json, ok FROM evolve_samples ORDER BY id").fetchall()
    out, seen, skipped = [], set(), 0
    for r in rows:
        text = _clean(r["text"]) if "text" in r.keys() else ""
        if not text or not _ok_len(text) or text in seen:
            skipped += 1
            continue
        seen.add(text)
        tool = (r["tool"] or "").strip()
        if r["ok"] and tool in known:
            try:
                args = json.loads(r["args_json"] or "{}")
            except Exception:
                args = {}
            answer = json.dumps({"tool": tool, "args": args}, ensure_ascii=False)
        elif not r["ok"] and tool and tool not in known:
            # 编了个不存在的工具：教它「这种话不要硬开工具」
            answer = json.dumps({"tool": None, "args": {}}, ensure_ascii=False)
        else:
            # 工具对但执行失败（环境问题）——不是路由错误，别拿去训练
            skipped += 1
            continue
        out.append({"messages": [{"role": "system", "content": ROUTER_SYS},
                                 {"role": "user", "content": text},
                                 {"role": "assistant", "content": answer}]})
        if len(out) >= limit:
            break
    return out, skipped


def _from_copilot(limit: int) -> tuple[list[dict], int]:
    """副驾对话：同一会话里紧邻的 user → assistant 组一例，带上更早两轮当上下文。"""
    conn = get_conn()
    rows = conn.execute(
        "SELECT session_id, role, content, feedback FROM ai_messages ORDER BY id").fetchall()
    by_session: dict = {}
    for r in rows:
        by_session.setdefault(r["session_id"], []).append(r)
    out, seen, skipped = [], set(), 0
    for _sid, msgs in by_session.items():
        hist: list[dict] = []
        for i, m in enumerate(msgs):
            role = m["role"]
            text = _clean(m["content"])
            if role == "user":
                hist.append({"role": "user", "content": text})
                continue
            if role != "assistant":
                continue
            if not text or not _ok_len(text) or (m["feedback"] or "") == "down":
                skipped += 1
                hist = []
                continue
            prev = hist[-4:] or [{"role": "user", "content": "（无上下文）"}]
            key = (prev[-1]["content"] if prev else "") + "|" + text[:60]
            hist = []
            if key in seen:
                skipped += 1
                continue
            seen.add(key)
            out.append({"messages": [{"role": "system", "content": COPILOT_SYS}] + prev +
                                    [{"role": "assistant", "content": text}]})
            if len(out) >= limit:
                return out, skipped
    return out, skipped


def _from_group(limit: int) -> tuple[list[dict], int]:
    """群聊：人对 AI 的提问 + AI 的紧接回复。"""
    rows = get_conn().execute(
        "SELECT group_id, role, content FROM group_messages "
        "WHERE revoked_at IS NULL AND kind = 'text' ORDER BY id").fetchall()
    out, seen, skipped = [], set(), 0
    pending: dict = {}
    for r in rows:
        text = _clean(r["content"])
        if r["role"] == "human":
            if _ok_len(text):
                pending[r["group_id"]] = text
            continue
        ask = pending.pop(r["group_id"], "")
        if not ask or not _ok_len(text):
            skipped += 1
            continue
        key = ask + "|" + text[:60]
        if key in seen:
            skipped += 1
            continue
        seen.add(key)
        out.append({"messages": [{"role": "system", "content": GROUP_SYS},
                                 {"role": "user", "content": ask},
                                 {"role": "assistant", "content": text}]})
        if len(out) >= limit:
            break
    return out, skipped


def build(limit: int = 300, out_path: str | Path | None = None) -> dict:
    """拼一份 SFT 集并落盘。返回统计（每条来源各多少、跳过多少、文件摘要）。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    per = max(20, limit // 3)
    router, sk_r = _from_router(per)
    copilot, sk_c = _from_copilot(per)
    group, sk_g = _from_group(per)
    items = (router + copilot + group)[:limit]
    path = Path(out_path) if out_path else DATA_DIR / "sft.jsonl"

    # 去重（跨来源也可能撞同一句话）
    uniq, seen = [], set()
    for it in items:
        key = hashlib.sha1(json.dumps(it, ensure_ascii=False).encode()).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(it)

    h = hashlib.sha1()
    # R63：留出集先划出去，训练只看剩下的——自己夸自己没意义
    try:
        from app import lora_eval
        held = lora_eval.ensure_holdout(items=uniq)
        train, _ev = lora_eval.split_train_eval(uniq, lora_eval.HOLDOUT_MAX)
    except Exception:
        held, train = {"count": 0, "frozen": False}, uniq
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for it in train:
            line = json.dumps(it, ensure_ascii=False)
            h.update(line.encode())
            f.write(line + "\n")

    return {"path": str(path), "total": len(train), "sha1": h.hexdigest()[:12],
            "by_source": {"router": len(router), "copilot": len(copilot), "group": len(group)},
            "holdout": {"count": held.get("count", 0), "frozen": held.get("frozen", False),
                        "path": held.get("path")},
            "skipped": {"router": sk_r, "copilot": sk_c, "group": sk_g},
            "avg_chars": round(sum(len(m["content"]) for it in train for m in it["messages"])
                               / max(1, len(train)), 1)}


def stats() -> dict:
    """不落盘也能看「现在手上有多少料」，页面先显示这个再决定要不要点训练。"""
    conn = get_conn()
    ev = conn.execute("SELECT COUNT(*) FROM evolve_samples").fetchone()[0]
    ev_ok = conn.execute("SELECT COUNT(*) FROM evolve_samples WHERE ok = 1").fetchone()[0]
    msgs = conn.execute("SELECT COUNT(*) FROM ai_messages").fetchone()[0]
    grp = conn.execute("SELECT COUNT(*) FROM group_messages WHERE role = 'ai'").fetchone()[0]
    path = DATA_DIR / "sft.jsonl"
    have = 0
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            have = sum(1 for _ in f)
    return {"evolve_samples": ev, "evolve_ok": ev_ok, "copilot_messages": msgs,
            "group_ai_messages": grp,
            "dataset": {"path": str(path), "lines": have, "exists": path.exists()},
            "estimate": min(300, (ev_ok + msgs // 2 + grp))}
