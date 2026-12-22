"""R63：给 LoRA 一个**固定的**留出评测集，让「这个适配器到底行不行」有数可说。

为什么必须固定
--------------
R62 只证明了两件事：训练跑完了、能推理出通顺中文。但那不代表「学会了」——
同一份语料既训练又拿来夸，等于自己给自己打分。所以这里按哈希规则**先划出**
一小撮样本（约 10%，封顶 30 条），写进 `eval.jsonl` 冻结；`lora_data.build()`
构图时把这撮整条剔除。每次评测都拿同一撮、`temperature=0`，两个适配器才能比。

怎么打分（都写明是代理指标，不吹成「准确率」）
--------------------------------------------
- 路由样本：金标准是 `{"tool": ...}`。从模型输出里抠出 JSON 的 tool 字段，比对上就算对 → `tool_acc`。
- 对话/群聊样本：没有唯一答案，用「内容词重合率」当代理：把金标准回复切成 2 字滑窗，
  看模型回复覆盖了多少，≥0.30 记命中 → `reply_hit`。它衡量的只是「说的是不是同一件事」，
  不是「答得好不好」——后者得人来判，报告里如实写。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from app import lora_data, tool_alias

HOLDOUT_BUCKETS = 1      # 哈希取模 10 → 落在 bucket 0 的进留出集
HOLDOUT_MAX = 30
REPLY_HIT = 0.30

CJK = re.compile(r"[\u4e00-\u9fff]")


def _dir() -> Path:
    ws = os.environ.get("WORKBENCH_WORKSPACE")
    return (Path(ws) / "lora") if ws else (Path.home() / ".ai-workbench" / "lora")


def holdout_path() -> Path:
    return _dir() / "eval.jsonl"


def item_key(item: dict) -> str:
    """稳定键取最后一条 user 内容（是不是同一条训练样本，取决于「问了什么」）。"""
    msgs = item.get("messages") or []
    ask = ""
    for m in msgs:
        if m.get("role") == "user":
            ask = m.get("content") or ""
    if not ask:
        ask = (msgs[-1].get("content") if msgs else "") or ""
    return hashlib.sha1(ask.encode("utf-8")).hexdigest()


def in_holdout(item: dict) -> bool:
    """纯函数式判定：同样的语料，无论跑多少次、顺序如何，划出来的都是同一撮。"""
    return int(item_key(item)[:2], 16) % 10 < HOLDOUT_BUCKETS


def kind_of(item: dict) -> str:
    """靠「开头那句人称」判类，而不是整段等于当前常量。

    留出集是冻结的，里面存的是当时那版系统提示；拿整串相等去比，一旦提示词迭代
    （R64 就迭代了），老样本会被误判成 copilot，router 口径直接归零。
    """
    sysmsg = ((item.get("messages") or [{}])[0].get("content") or "")
    if sysmsg.startswith("你是工作台的路由器"):
        return "router"
    if sysmsg.startswith("你在一个工作群里"):
        return "group"
    return "copilot"


def _gold(item: dict) -> tuple[str | None, str]:
    msgs = item.get("messages") or []
    ans = next((m.get("content") or "" for m in reversed(msgs) if m.get("role") == "assistant"), "")
    k = kind_of(item)
    if k == "router":
        try:
            tool = json.loads(ans).get("tool")
        except Exception:
            tool = None
        return (tool or ""), ans
    return None, ans


def split_train_eval(items: list[dict], n: int = HOLDOUT_MAX) -> tuple[list[dict], list[dict]]:
    """把一整撮样本切成（训练, 留出）。两边互斥，绝不重叠。

    同一句话可能同时出现在路由样本和副驾样本里（问法一样），按「问什么」去重，
    否则同一条会被算两次，分数虚高。
    """
    ev, seen = [], set()
    for it in sorted(items, key=item_key):
        if not in_holdout(it):
            continue
        k = item_key(it)
        if k in seen:
            continue
        seen.add(k)
        ev.append(it)
        if len(ev) >= n:
            break
    keys = {item_key(it) for it in ev}
    tr = [it for it in items if item_key(it) not in keys]
    return tr, ev


def ensure_holdout(limit: int = 300, n: int = HOLDOUT_MAX, items: list[dict] | None = None) -> dict:
    """按当前语料重算留出集并落盘。文件已存在且是同一撮就不再重写（冻结）。

    `items` 可传「已经去重过的完整语料」——训练构图那边就是这么调的，
    保证训练与评测用的是同一份划分，不会各算各的。
    """
    p = holdout_path()
    full = list(items) if items is not None else _all_items(limit)[0]
    _tr, ev = split_train_eval(full, n)
    if p.exists():
        try:
            have = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
        except Exception:
            have = []
        # 已经冻结、且和当前语料算出来的是同一撮 → 不动它
        if have and {item_key(x) for x in have} == {item_key(x) for x in ev}:
            return {"path": str(p), "count": len(have), "frozen": True}
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="\n") as f:
        for it in ev:
            tool, reply = _gold(it)
            rec = {"id": item_key(it), "kind": kind_of(it), "gold_tool": tool,
                   "gold_reply": reply, "messages": it["messages"]}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return {"path": str(p), "count": len(ev), "frozen": False}


def _refresh_sys(item: dict) -> dict:
    """R64：留出集里冻结的是「当时的系统提示」。

    提示词是要迭代的（R64 把工具表列进了 ROUTER_SYS），如果评测仍用旧提示，
    量到的永远是被改掉的那一版，分数就不可比。问题本身不动，只把 system 换成当前版本。
    """
    if kind_of(item) != "router":
        return item
    msgs = list(item.get("messages") or [])
    if not msgs:
        return item
    ns = [{"role": "system", "content": lora_data.ROUTER_SYS}] + [m for m in msgs if m.get("role") != "system"]
    out = dict(item)
    out["messages"] = ns
    out["sys_refreshed"] = True
    return out


def load_holdout() -> list[dict]:
    p = holdout_path()
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(_refresh_sys(json.loads(line)))
            except Exception:
                continue
    return out


def _all_items(limit: int) -> tuple[list[dict], dict]:
    """和 lora_data.build 同源同量，但不落盘——评测集必须从「完整语料」里划。"""
    per = max(20, limit // 3)
    router, sr = lora_data._from_router(per)
    copilot, sc = lora_data._from_copilot(per)
    group, sg = lora_data._from_group(per)
    return (router + copilot + group)[:limit], {"router": sr, "copilot": sc, "group": sg}


def _words(s: str) -> set[str]:
    """中文按 2 字滑窗、英文按词，给「说的是不是同一件事」一个粗糙量尺。"""
    s = (s or "").lower()
    out = set()
    cjk = "".join(CJK.findall(s))
    for i in range(len(cjk) - 1):
        out.add(cjk[i:i + 2])
    for w in re.findall(r"[a-z0-9_]{2,}", s):
        out.add(w)
    return out


def _coverage(gold: str, got: str) -> float:
    g = _words(gold)
    if not g:
        return 0.0
    return len(g & _words(got)) / len(g)


def _tool_of(text: str) -> str | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except Exception:
        return None
    t = d.get("tool")
    return "" if t in (None, "", "null") else str(t)


def run(adapter: str, limit: int = 0, max_tokens: int = 96, offset: int = 0) -> dict:
    """逐条真推理。**不并行**：一台 CPU 同时跑两个 0.5B 只会互相拖死。

    `offset/limit` 是为了分片：这台机器上一条请求跑超过几分钟会被宿主直接杀掉（exit -1），
    所以页面按 5 条一片循环调用，累计结果。分片只影响"这次跑了哪些条"，不影响分数口径。
    """
    from app import lora_serve

    ensure_holdout()
    rows = load_holdout()
    if offset:
        rows = rows[offset:]
    if limit and limit > 0:
        rows = rows[:limit]
    if not rows:
        return {"adapter": adapter, "total": 0, "passed": 0, "tool_acc": None, "reply_hit": None,
                "items": [], "offset": offset,
                "note": "留出集为空：语料还不够划，先攒点真实样本"}
    items, ok_n, tool_n, tool_ok, alias_ok, reply_n, reply_ok = [], 0, 0, 0, 0, 0, 0
    for r in rows:
        msgs = [m for m in r["messages"] if m.get("role") != "assistant"]
        try:
            got = lora_serve.chat(f"lora:{adapter}", msgs, max_tokens=max_tokens, temperature=0.0)
            err = ""
        except Exception as e:
            got, err = "", f"{type(e).__name__}: {e}"
        if r["kind"] == "router":
            tool_n += 1
            raw_tool = _tool_of(got)
            gold = r.get("gold_tool") or ""
            ali = "" if err else tool_alias.remap(raw_tool, tool_alias.known_tools())
            hit = (not err) and (raw_tool == gold)
            alias_hit = (not err) and (ali == gold)
            tool_ok += 1 if hit else 0
            alias_ok += 1 if alias_hit else 0
            score = {"tool_want": gold, "tool_got": raw_tool, "tool_alias": ali,
                     "alias_pass": bool(alias_hit)}
        else:
            reply_n += 1
            cov = 0.0 if err else _coverage(r.get("gold_reply") or "", got)
            hit = cov >= REPLY_HIT
            reply_ok += 1 if hit else 0
            score = {"coverage": round(cov, 3)}
        ok_n += 1 if hit else 0
        items.append({"id": r["id"], "kind": r["kind"], "pass": bool(hit),
                      **score, "got": got[:400], "err": err})
    return {"adapter": adapter, "total": len(items), "passed": ok_n, "offset": offset,
            "tool_acc": round(tool_ok / tool_n, 3) if tool_n else None,
            "alias_tool_acc": round(alias_ok / tool_n, 3) if tool_n else None,
            "router_n": tool_n,
            "reply_hit": round(reply_ok / reply_n, 3) if reply_n else None,
            "reply_n": reply_n,
            "score": round(ok_n / len(items), 3),
            "threshold": {"reply_hit": REPLY_HIT},
            "items": items,
            "note": ("tool_acc 是模型原样输出的命中率；alias_tool_acc 是经 tool_alias 映射回工作台"
                     "工具名之后的命中率（相当于约束解码）；reply_hit 是内容词重合 ≥0.30 的代理指标，"
                     "不等于人评质量")}
