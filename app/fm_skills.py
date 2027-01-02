"""R249：把文件管理器的能力挂给副驾（`ai_copilot`）。

分工守则（很重要，别在这里加写动作）：
- **只读**（列目录/搜索/占用/出计划）在本文件里给副驾用。
- **写**（新建/改名/复制/移动/删除）一律走 `hud/files.html` 里的「说一句 → 列出步骤 → 你点确认」，
  也就是 `/api/fm/ai` + `/api/fm/ai/run`。原因：副驾的对话流没有「逐条确认」的位置，
  而删一个目录是不可逆的代价。`fm.organize` 因此也只出计划、不执行。
"""
from __future__ import annotations

from app import files_manage as fm
from app import fm_ai
from app.ai_copilot import _kv, _list, skill


@skill("fm.list", "列一个目录里有什么（只读）", "path?", "🗂")
def s_fm_list(args: dict):
    path = (args.get("path") or "").strip()
    r = fm.list_dir(path or "", sort="name")
    if not r["entries"]:
        return {"text": f"「{r['path']}」是空的。", "card": None}
    dirs = [e for e in r["entries"] if e["dir"]]
    files = [e for e in r["entries"] if not e["dir"]]
    text = (f"「{r['name']}」里 {len(dirs)} 个文件夹、{len(files)} 个文件，"
            f"合计 {fm._fmt_size(r['counts']['bytes'])}。")
    items = [{"title": ("📁 " if e["dir"] else "📄 ") + e["name"],
              "sub": ("文件夹" if e["dir"] else f"{e['size_text']} · {e['kind']}"),
              "tag": e["mtime_text"][5:]} for e in r["entries"][:20]]
    return {"text": text, "card": _list(f"{r['name']}（前 20）", items) if items else None}


@skill("fm.search", "按名字/类型/时间在授权目录里找文件（只读）", "q, path?, kind?, days?", "🔎")
def s_fm_search(args: dict):
    q = (args.get("q") or "").strip()
    if not q:
        return {"text": "要搜什么？给我一个名字关键词。", "card": None}
    r = fm.search(scope=(args.get("path") or "").strip(), q=q,
                  kind=(args.get("kind") or "").strip(), days=int(args.get("days") or 0))
    if not r["hits"]:
        return {"text": f"没找到名字含「{q}」的条目（扫了 {r['scanned']} 个）。", "card": None}
    text = f"命中 {len(r['hits'])} 个（扫了 {r['scanned']} 个，耗时 {r['ms']} ms）。"
    if r.get("truncated"):
        text += " 结果被截断了，缩小范围或加条件会更准。"
    items = [{"title": ("📁 " if h["dir"] else "📄 ") + h["name"],
              "sub": h["path"], "tag": h.get("mtime_text", "")[5:]} for h in r["hits"][:20]]
    return {"text": text, "card": _list(f"搜「{q}」", items)}


@skill("fm.stats", "统计一个目录里各类文件占多少空间（只读）", "path?", "📊")
def s_fm_stats(args: dict):
    r = fm.type_stats(scope=(args.get("path") or "").strip())
    if not r["items"]:
        return {"text": "没数到文件（为空，或目录不在授权范围内）。", "card": None}
    text = (f"共 {r['files']} 个文件、{r['total_text']}，"
            f"最大一块是「{r['items'][0]['kind']}」占 {r['items'][0]['pct']}%。")
    card = _kv("占用前十", [(b["kind"], f"{b['text']} · {b['files']} 个 · {b['pct']}%")
                            for b in r["items"][:10]])
    return {"text": text, "card": card}


@skill("fm.plan", "把一句话变成文件操作计划（只出计划，不执行）", "text, scope?", "🧭")
def s_fm_plan(args: dict):
    t = (args.get("text") or "").strip()
    r = fm_ai.plan(t, (args.get("scope") or "").strip())
    if not r.get("ok"):
        return {"text": r.get("ask") or "没听懂。", "card": None}
    steps = r["steps"]
    text = (f"我准备做 {len(steps)} 步："
            + "；".join(s["label"] for s in steps)
            + "。这些还没执行 —— 到「文件」页把这句贴进 AI 框，确认后才动。")
    card = _list("计划（未执行）", [{"title": f"{i + 1}. {s['label']}", "sub": s["action"]}
                                   for i, s in enumerate(steps)])
    return {"text": text, "card": card}
