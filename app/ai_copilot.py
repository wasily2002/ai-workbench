"""AI 副驾（R23）：把工作台已有的能力包成「技能」，让对话真的能干活。

三层结构，和豆包那类工作台一致：
1. **技能（skill）**：一段确定性的、可复现的能力（检索本机文件、看算力账本、发布任务单……）。
   每个技能自己声明参数，返回 `{text, card}`；card 是给页面渲染的结构化结果。
2. **规划（plan）**：把一句话映射成 0..n 个技能调用。这里刻意用规则而不是模型——
   规则可测、可解释、不烧算力，而且 90% 的指令就是「查文件 / 看账本 / 定位」这几类。
3. **回答（answer）**：模板合成一句话；打开 `deep` 时把工具结果喂给本机 GGUF 模型，
   让模型用自己的话总结。模型不可用就退回模板，并在 meta 里标 `degraded`——
   **宁可用模板，也不能让页面 500 或假装模型答过。**

每个动作都落 `ai_actions`，助手消息落 `ai_messages.meta_json`：说了什么、做了什么、花多久，事后都能复盘。
"""

from __future__ import annotations

import urllib.parse
import json
import math
import os
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from app import ai_local
from app.db import get_conn

SKILLS: dict[str, dict] = {}

ANCHOR = {"name": "惠州", "lat": 23.1115, "lon": 114.4152}
EARTH_R = 6371.0


def skill(name: str, desc: str, params: str = "", icon: str = "◆", side_effect: bool = False):
    def deco(fn):
        SKILLS[name] = {"name": name, "desc": desc, "params": params, "icon": icon,
                        "side_effect": side_effect, "run": fn}
        return fn
    return deco


def _kv(title: str, pairs: list[tuple]) -> dict:
    return {"type": "kv", "title": title, "items": [{"k": str(k), "v": str(v)} for k, v in pairs]}


def _list(title: str, items: list[dict]) -> dict:
    return {"type": "list", "title": title, "items": items}


# ---------------- 参数规格（R181 起，R182 改为声明串驱动） ----------------
# R181 的 PARAM_SPEC 是手写的：新技能忘了登记，就退回「执行后自己回一句要参数」的老行为。
# R182 起改成**声明串驱动**：技能装饰器的 params（"path, content" / "path?, question?" /
# "start[3], goal[3]"）才是字段集合与必填性的唯一权威，这张表只做中文标签/示例/控件类型的润色。
# 这样新增技能只要写了 params 就自动有表单；两者冲突时以声明串为准（手写层不可能改判必填）。
PARAM_SPEC: dict[str, list[dict]] = {
    "file.read": [
        {"key": "path", "label": "文件路径", "kind": "path",
         "ph": r"D:\wasily-work\ai-workbench\README.md"},
    ],
    "doc.read": [
        {"key": "path", "label": "文档路径（PDF / docx / 图片，留空=取最近拖进来的那张）",
         "kind": "path", "ph": r"D:\wasily-work\a.pdf"},
    ],
    "image.see": [
        {"key": "path", "label": "图片路径（留空=最近上传的那张）", "kind": "path", "ph": ""},
        {"key": "question", "label": "想问画面什么（可空）", "kind": "text",
         "ph": "这是什么界面"},
    ],
    "file.write": [
        {"key": "path", "label": "文件路径", "kind": "path", "ph": r"D:\wasily-work\notes.md"},
        {"key": "content", "label": "新内容", "kind": "textarea", "ph": ""},
    ],
    "code.edit": [
        {"key": "path", "label": "仓库内文件", "kind": "path", "ph": "app/ai_copilot.py"},
        {"key": "find", "label": "要替换的原文", "kind": "textarea", "ph": ""},
        {"key": "replace", "label": "换成什么", "kind": "textarea", "ph": ""},
    ],
    "shell.run": [
        {"key": "cmd", "label": "命令（白名单：git / python / node / npm / pytest）",
         "kind": "text", "ph": "git status"},
    ],
    "files.search": [
        {"key": "query", "label": "关键词", "kind": "text", "ph": "报价"},
    ],
    "model.build": [
        {"key": "brief", "label": "要做什么、多大（一句话）", "kind": "text",
         "ph": "做一个 1.2 米的餐桌"},
    ],
    "room.route": [
        {"key": "room", "label": "房间（名字里的一段就行）", "kind": "text", "ph": "会议室"},
        {"key": "floor", "label": "楼层（可空=1 层）", "kind": "number", "ph": "1"},
    ],
    "bench.pin": [
        {"key": "room", "label": "房间", "kind": "text", "ph": "会议室"},
        {"key": "floor", "label": "楼层（可空=1 层）", "kind": "number", "ph": "1"},
    ],
    "bldg.enter": [
        {"key": "world_id", "label": "世界 ID（可空=最近那个世界）", "kind": "text", "ph": ""},
        {"key": "building", "label": "楼号", "kind": "text", "ph": "main:17"},
        {"key": "x_m", "label": "楼中心 x（米，可空）", "kind": "number", "ph": "0"},
        {"key": "z_m", "label": "楼中心 z（米，可空）", "kind": "number", "ph": "0"},
        {"key": "kind", "label": "建筑类型（可空=tower）", "kind": "text", "ph": "tower"},
    ],
    "compute.publish": [
        {"key": "cx", "label": "瓦片中心 x", "kind": "number", "ph": "0"},
        {"key": "cz", "label": "瓦片中心 z", "kind": "number", "ph": "0"},
        {"key": "res", "label": "分辨率（可空）", "kind": "number", "ph": ""},
        {"key": "span", "label": "跨度（可空）", "kind": "number", "ph": ""},
    ],
    "world.locate": [
        {"key": "lat", "label": "纬度", "kind": "number", "ph": "22.5431"},
        {"key": "lon", "label": "经度", "kind": "number", "ph": "114.0579"},
    ],
    "arm.pick": [
        {"key": "start", "label": "起点 x y z（米，空格分开）", "kind": "text",
         "ph": "0.35 0 0.02"},
        {"key": "goal", "label": "终点 x y z（米，空格分开）", "kind": "text",
         "ph": "0.15 0.25 0.02"},
    ],
}

# 没润色过的字段用这张默认表起名——中文界面里不能给用户看 "content" 这种 key。
_PARAM_ALIAS: dict[str, tuple[str, str]] = {
    "path": ("路径", "path"), "file": ("文件路径", "path"),
    "content": ("内容", "textarea"), "text": ("正文", "textarea"),
    "find": ("要替换的原文", "textarea"), "replace": ("换成什么", "textarea"),
    "query": ("关键词", "text"), "q": ("关键词", "text"),
    "cmd": ("命令", "text"), "room": ("房间", "text"), "floor": ("楼层", "number"),
    "building": ("楼号", "text"), "building_key": ("楼号", "text"),
    "world_id": ("世界 ID", "text"), "kind": ("类型", "text"), "label": ("名称", "text"),
    "page": ("页码", "number"), "pages": ("页范围", "text"), "ocr": ("是否 OCR", "text"),
    "limit": ("条数", "number"), "question": ("问题", "text"),
    "start": ("起点", "text"), "goal": ("终点", "text"),
    "x_m": ("x（米）", "number"), "z_m": ("z（米）", "number"),
    "lat": ("纬度", "number"), "lon": ("经度", "number"),
}


def derive_spec(params: str) -> list[dict]:
    """把技能声明串解析成字段表：`key?` = 可选，`key[n]` = n 个值。

    必填性只由这里的 `?` 决定，是唯一权威；手写 PARAM_SPEC 只提供措辞。
    """
    out: list[dict] = []
    for raw in (params or "").split(","):
        tok = raw.strip()
        if not tok:
            continue
        optional = tok.endswith("?")
        tok = tok.rstrip("?").strip()
        arity = None
        m = re.match(r"^(\w+)\[(\d+)\]$", tok)
        if m:
            tok, arity = m.group(1), int(m.group(2))
        out.append({"key": tok, "required": not optional, "arity": arity})
    return out


def param_spec(tool: str) -> list[dict]:
    """生效规格 = 声明串的字段与必填 + 手写层的中文标签/示例/控件类型。"""
    base = derive_spec((SKILLS.get(tool) or {}).get("params") or "")
    manual = {str(f.get("key")): f for f in (PARAM_SPEC.get(tool) or []) if f.get("key")}
    out: list[dict] = []
    for f in base:
        k = f["key"]
        m = manual.get(k) or {}
        alias_label, alias_kind = _PARAM_ALIAS.get(k, (k, "text"))
        kind = m.get("kind") or alias_kind
        if f["arity"]:
            kind = "text"
        item = {"key": k,
                "label": m.get("label") or alias_label,
                "required": f["required"],
                "kind": kind,
                "ph": m.get("ph") or (f"{f['arity']} 个数，空格分开" if f["arity"] else "")}
        if f["arity"]:
            item["arity"] = f["arity"]
        out.append(item)
    return out


def spec_audit() -> dict:
    """规格审计：哪些声明串字段还没润色、哪些手写项其实被忽略、哪些技能根本没声明参数。

    这是给「新技能漏登记」兜底的自检——漏登记的后果只是差个中文标签，不再会漏掉表单。
    """
    unpolished, ignored, undeclared = [], [], []
    for t, s in sorted(SKILLS.items()):
        base = [f["key"] for f in derive_spec(s.get("params") or "")]
        keys = {str(f.get("key")) for f in (PARAM_SPEC.get(t) or [])}
        miss = [k for k in base if k not in keys]
        if miss:
            unpolished.append({"tool": t, "keys": miss})
        extra = [k for k in keys if k and k not in base]
        if extra:
            ignored.append({"tool": t, "keys": extra})
        if not base:
            undeclared.append(t)
    return {"skills": len(SKILLS), "with_params": len(SKILLS) - len(undeclared),
            "unpolished": unpolished, "ignored": ignored, "no_params": undeclared}


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, (list, tuple)) and not v)


def missing_params(tool: str, args: dict | None = None) -> list[str]:
    """该技能还缺哪些必填项。无必填项的技能永远返回空——不打扰用户。"""
    args = args or {}
    return [f["key"] for f in param_spec(tool)
            if f.get("required") and _blank(args.get(f["key"]))]


def skill_label(tool: str) -> str:
    d = ((SKILLS.get(tool) or {}).get("desc") or "").strip()
    return d.split("：")[0].split("（")[0][:14] if d else tool


def need_items(calls: list[dict]) -> list[dict]:
    """把「缺参数」的调用整理成表单数据：工具、已有参数、缺哪些、字段规格。"""
    out = []
    for c in calls or []:
        t = c.get("tool")
        if not t:
            continue
        miss = missing_params(t, c.get("args") or {})
        if not miss:
            continue
        s = SKILLS.get(t) or {}
        out.append({"tool": t, "args": c.get("args") or {}, "missing": miss,
                    "name": s.get("name"), "desc": s.get("desc"),
                    "label": skill_label(t), "spec": param_spec(t)})
    return out


def clarify_card(tool: str, args: dict | None = None) -> dict:
    """反问候选：除了名字，还带上「点了要填什么」，前端才能决定直接跑还是先问。"""
    s = SKILLS.get(tool) or {}
    miss = missing_params(tool, args or {})
    return {"tool": tool, "name": s.get("name"), "desc": s.get("desc"), "label": skill_label(tool),
            "spec": param_spec(tool), "missing": miss,
            "args": {k: v for k, v in (args or {}).items() if not _blank(v)}}


# ---------------- 技能 ----------------

@skill("workspace.overview", "看工作台里有什么：文件、分块、世界、算力任务", "", "▤")
def s_overview(args: dict):
    with get_conn() as conn:
        files = conn.execute("SELECT COUNT(*) n FROM files").fetchone()["n"]
        chunks = conn.execute("SELECT COUNT(*) n FROM chunks").fetchone()["n"]
        worlds = conn.execute("SELECT COUNT(*) n FROM worlds").fetchone()["n"]
        public = conn.execute("SELECT COUNT(*) n FROM worlds WHERE visibility='public'").fetchone()["n"]
        tasks = conn.execute("SELECT COUNT(*) n FROM compute_tasks").fetchone()["n"]
        verified = conn.execute(
            "SELECT COUNT(*) n FROM compute_tasks WHERE verify_state IN ('verified','sampled_ok')").fetchone()["n"]
    text = (f"工作台里有 {files} 个文件（{chunks} 个可检索分块）、{worlds} 个世界（{public} 个公开）、"
            f"{tasks} 个算力任务（已通过 {verified} 个）。")
    return {"text": text, "card": _kv("工作台概览", [
        ("文件", files), ("分块", chunks), ("世界", worlds), ("公开世界", public),
        ("算力任务", tasks), ("已验证", verified)])}


@skill("files.search", "在本机工作台的文件里检索（FTS）", "query", "⌕")
def s_files_search(args: dict):
    q = (args.get("query") or "").strip()
    if not q:
        return {"text": "给我一个要检索的关键词。", "card": None}
    from app.indexer import search_fts
    hits = search_fts(q, limit=int(args.get("limit", 5))) or []
    if not hits:
        return {"text": f"本机文件里没有检索到「{q}」。", "card": None}
    items = [{"title": h.get("title") or "未命名", "sub": (h.get("chunk_text") or "")[:90].replace("\n", " "),
              "tag": f"文件 #{h.get('file_id')}"} for h in hits[:5]]
    # R63：检索结果必须能回到原文。这里把「命中块」的原址一并带出去，
    # 前端渲染成芯片，点开就是图书馆里那一段，不用人再自己找。
    refs = [{"kind": "kb", "file_id": h.get("file_id"), "version_id": h.get("version_id"),
             "chunk": h.get("chunk_index"), "title": h.get("title") or "未命名",
             "heading": h.get("heading_path") or "",
             "snippet": (h.get("chunk_text") or "")[:120].replace("\n", " ")} for h in hits[:5]]
    return {"text": f"在 {len(hits)} 个分块里找到「{q}」，最相关的 {len(items)} 条：",
            "card": _list(f"检索：{q}", items), "refs": refs}


@skill("world.list", "列出宇宙里的星体（世界）", "", "◍")
def s_worlds(args: dict):
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, name, visibility, radius_km FROM worlds ORDER BY id LIMIT 20").fetchall()]
    if not rows:
        return {"text": "还没有世界。先去图书馆建一个。", "card": None}
    items = [{"title": r["name"] or r["id"], "sub": f"{r['visibility']} · 半径 {r['radius_km']} km",
              "tag": r["id"][:14]} for r in rows]
    return {"text": f"宇宙里有 {len(rows)} 个世界：", "card": _list("世界", items)}


@skill("world.locate", "经纬度换算成世界坐标（以惠州为锚点）", "lat, lon", "◎")
def s_locate(args: dict):
    try:
        lat = float(args.get("lat")); lon = float(args.get("lon"))
    except (TypeError, ValueError):
        return {"text": "给我两个数：纬度、经度（例如 22.5431 114.0579）。", "card": None}
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return {"text": "纬度要在 -90~90、经度要在 -180~180 之间。", "card": None}
    m_per_lat = 111_194.93
    m_per_lon = 111_194.93 * math.cos(math.radians(ANCHOR["lat"]))
    dx = (lon - ANCHOR["lon"]) * m_per_lon
    dz = -(lat - ANCHOR["lat"]) * m_per_lat          # 世界 z 轴向南为正
    km = math.hypot(dx, dz) / 1000.0
    bearing = (math.degrees(math.atan2(dx, -dz)) + 360) % 360
    text = (f"{lat:.4f}°N {lon:.4f}°E 相对锚点（{ANCHOR['name']}）在东 {dx:,.0f} m、"
            f"南 {-dz:,.0f} m，直线 {km:,.1f} km，方位 {bearing:,.0f}°。")
    return {"text": text, "card": _kv("坐标换算", [
        ("纬度", f"{lat:.4f}"), ("经度", f"{lon:.4f}"),
        ("世界坐标 x / z", f"{dx:,.1f} / {dz:,.1f} m"),
        ("直线距离", f"{km:,.1f} km"), ("方位角", f"{bearing:,.0f}°")])}


@skill("compute.stats", "算力外包账本：任务、通过率、积分池", "", "⛁")
def s_compute_stats(args: dict):
    from app import compute_credit
    s = compute_credit.stats()
    top = compute_credit.leaderboard(3)
    text = (f"算力任务 {s['tasks']} 个，通过 {s['verified']}、驳回 {s['bad']}；"
            f"{s['nodes']} 个志愿节点，积分池 {s['credit_pool']} 分。")
    if top:
        text += " 前三：" + "、".join(f"{n['node_id']} {n['credit']} 分" for n in top) + "。"
    return {"text": text, "card": _list("积分排行", [
        {"title": n["node_id"], "sub": f"{n['credit']} 分 · 过 {n['passed']} / 驳 {n['failed']}",
         "tag": f"抽查 {round((n['sample_rate'] or 1) * 100)}%"} for n in top]) or None}


@skill("compute.publish", "发布高程瓦片任务单给志愿节点（会写库）", "cx, cz, res, span", "✚", side_effect=True)
def s_compute_publish(args: dict):
    from app import compute_verify
    base = {"span": float(args.get("span", 20000)), "res": int(args.get("res", 129)),
            "relief": float(args.get("relief", 900)), "seed": int(args.get("seed", 756564796))}
    tiles = [{"cx": float(args.get("cx", 0)), "cz": float(args.get("cz", 0))}]
    spec = compute_verify.normalize_spec("heightfield", {**base, **tiles[0]})
    dg = compute_verify.spec_digest(spec)
    units = compute_verify.units_for(spec)
    with get_conn() as conn:
        job = conn.execute("INSERT INTO compute_jobs(dataset_id, job_type, status) "
                           "VALUES (NULL,'outsource:heightfield','queued')").lastrowid
        task = conn.execute(
            "INSERT INTO compute_tasks(job_id, status, spec_json, spec_digest, units, verify_state, payload_json) "
            "VALUES (?, 'queued', ?, ?, ?, 'unclaimed', ?)",
            (job, compute_verify.canonical(spec), dg, units,
             compute_verify.canonical({"job_type": "outsource:heightfield"}))).lastrowid
        conn.commit()
    return {"text": f"已发布任务单 #{task}（{spec['res']}² · span {spec['span']:.0f} m · {units} 分），摘要 {dg[:12]}…",
            "card": _kv("任务单", [("任务", f"#{task}"), ("难度", f"{units} 分"),
                                   ("spec_digest", dg[:24] + "…"), ("中心", f"({spec['cx']:.0f}, {spec['cz']:.0f})")])}


@skill("compute.board", "看待领的任务板", "", "☰")
def s_compute_board(args: dict):
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, spec_json, units FROM compute_tasks WHERE spec_json IS NOT NULL "
            "AND verify_state='unclaimed' ORDER BY id DESC LIMIT 10").fetchall()]
    if not rows:
        return {"text": "任务板是空的：所有任务都已被领走或还没发布。", "card": None}
    items = []
    for r in rows:
        sp = json.loads(r["spec_json"])
        items.append({"title": f"#{r['id']} · {sp['res']}²@{int(sp['cx'])},{int(sp['cz'])}",
                      "sub": f"span {sp['span']:.0f} m · relief {sp['relief']:.0f} · seed {sp['seed']}",
                      "tag": f"{r['units']} 分"})
    return {"text": f"还有 {len(rows)} 块待领。", "card": _list("任务板", items)}


@skill("tiers.do", "把一句话拆成步骤再逐步做（拆解层大模型 + 本机小模型执行）", "need", "🧩",
       side_effect=True)
def s_tiers_do(args: dict):
    """R198：最小上下文的真实用法 —— 拆解层裁好每步边界，执行层只看这一步。

    side_effect 的理由：会调云端大模型（花钱）并让本机模型跑几步（占算力），
    和 file.write / shell.run 同一档，必须先过一次确认。
    """
    from app import model_tiers
    need = (args.get("need") or "").strip()
    if not need:
        return {"text": "要拆什么？说一句需求，比如「把这份 PDF 里的表格整理成 Excel」。", "card": None}
    r = model_tiers.do(need)
    if not r.get("ok"):
        if r.get("stage") == "split":
            return {"text": "**没有拆，也没有硬做。**\n\n原因：%s\n\n%s"
                            % (r.get("detail") or r.get("error"),
                               r.get("note") or "拆解层还没配：设置 → 模型分层，填地址/模型/key。"),
                    "card": _kv("分层拆解：未完成", [("阶段", "拆解"), ("错误", r.get("error") or "")])}
        return {"text": "拆出来了，但执行层没跑成：%s" % (r.get("error") or "未知原因"),
                "card": _kv("分层执行：失败", [("错误", r.get("error") or "")])}
    plan = r.get("plan") or []
    run = r.get("run") or {}
    lines = []
    for s in plan:
        got = next((x for x in (run.get("steps") or []) if x.get("n") == s.get("n")), {})
        lines.append("**%s.** %s\n   → %s" % (s.get("n"), s.get("goal"),
                                             (got.get("out") or "（没产出）").replace("\n", " ")[:160]))
    tail = "" if not run.get("degraded") else "\n\n注意：有 %s 步没成功（%s/%s）。" % (
        run.get("total", 0) - run.get("done", 0), run.get("done"), run.get("total"))
    if run.get("warn"):
        tail += "\n" + run["warn"]
    return {"text": ("拆成 %d 步，逐步做完了（拆解 %s ms / 执行 %.1f s，执行权重 %s）：\n\n%s%s") % (
                len(plan), r.get("split_ms"), (run.get("ms") or 0) / 1000.0, run.get("model"),
                "\n\n".join(lines), tail),
            "card": _kv("分层执行：%s" % need, [("步骤数", len(plan)),
                                             ("拆解", "%s ms" % r.get("split_ms")),
                                             ("执行", "%s/%s 成功 · %.1fs"
                                              % (run.get("done"), run.get("total"), (run.get("ms") or 0) / 1000.0)),
                                             ("执行权重", run.get("model") or "—")])}


@skill("mem.remember", "把一件事记进长记忆（跨会话，以后都能想起来）", "text", "🧠", side_effect=True)
def s_mem_remember(args: dict):
    """R199：显式「记住 xxx」。

    side_effect 的理由：写库，而且这条**长期存在**——比 file.write 的一次性写入影响更持久，
    所以走同一道确认闸门，不偷偷把用户随口一句话固化成记忆。
    """
    from app import long_memory as LM
    t = (args.get("text") or "").strip()
    if len(t) < 4:
        return {"text": "要记住什么？说具体点，我再记。", "card": None}
    r = LM.remember(t, kind="explicit", pinned=True)
    if not r.get("ok"):
        return {"text": "没记成：%s" % (r.get("error") or "未知原因"), "card": None}
    return {"text": ("记住了（#%s）：%s" % (r.get("id"), t[:120]))
                    + ("\n\n（这次没编码成向量：%s；先靠字面也能找到）" % LM.stats().get("error")
                       if not r.get("vec") and LM.stats().get("error") else ""),
            "card": _kv("长记忆：已记下", [("编号", r.get("id")), ("置顶", "是（不会被自动清理）"),
                                          ("编码", "有向量" if r.get("vec") else "仅字面")])}


@skill("mem.recall", "在长记忆里找以前说过/让我记住的内容", "q", "🧠")
def s_mem_recall(args: dict):
    """R199：只读检索。「你还记得我上次说的那个数吗」靠它，而不是靠模型硬猜。"""
    from app import long_memory as LM
    q = (args.get("q") or "").strip()
    if not q:
        return {"text": "要找什么？说个关键词。", "card": None}
    r = LM.recall(q, k=5)
    hits = r.get("hits") or []
    if not hits:
        return {"text": "长记忆里没找到跟「%s」相关的内容（库里现在 %s 条）。"
                        % (q[:40], r.get("rows") or 0),
                "card": _kv("长记忆：没命中", [("库内条数", r.get("rows") or 0),
                                              ("检索耗时", "%s ms" % r.get("ms"))])}
    lines = []
    for h in hits:
        when = datetime.fromtimestamp(h["ts"]).strftime("%m-%d") if h.get("ts") else "-"
        mark = "📌 " if h.get("pinned") else ""
        lines.append("%s**%s**：%s" % (mark, when, (h["text"] or "")[:120]))
    return {"text": "在长记忆里找到 %d 条：\n\n%s" % (len(hits), "\n".join(lines)),
            "card": _kv("长记忆：命中 %d 条" % len(hits),
                        [("#%s" % h["id"], "%s（%.2f）" % ((h["text"] or "")[:26], h["score"]))
                         for h in hits[:4]])}


@skill("skill.autopick", "自己从 GitHub 找一个技能，先沙箱实测，通过才装（会真下载）", "need, tries?", "⛏",
       side_effect=True)
def s_skill_autopick(args: dict):
    """R197：让它自己挑、自己测。不只是「搜一个链接给它」，而是「装到能用为止」。

    为什么 side_effect：会下载第三方代码到本机、并在沙箱里执行一次。这类动作必须过一次确认，
    和 file.write / shell.run 一致。真正入库还要 promote 那一步（另一道确认）。
    """
    from app import skill_sandbox
    need = (args.get("need") or "").strip()
    if not need:
        return {"text": "缺什么能力？说一句，比如「把 PDF 里的文字抽出来」。", "card": None}
    r = skill_sandbox.auto(need, k=int(args.get("k") or 6), tries=int(args.get("tries") or 3))
    if not r.get("ok"):
        tried = "；".join("%s → %s" % (t["repo"], t["why"]) for t in (r.get("tried") or [])[:3])
        return {"text": "没找到能用的：%s。\n\n试过：%s" % (r.get("detail") or r.get("error"), tried or "（没有候选）"),
                "card": _kv("沙箱结果", [("结论", r.get("error") or ""), ("试过", str(len(r.get("tried") or [])) + " 个")])}
    v = r.get("verdict") or {}
    rows = [("选中的项目", r.get("picked")), ("评分", "%.2f" % (r.get("score") or 0)),
            ("沙箱", r.get("slug")), ("文件数", (v.get("inspect") or {}).get("files")),
            ("编译", "%d/%d" % ((v.get("probe") or {}).get("compile_ok") or 0,
                               (v.get("probe") or {}).get("py") or 0))]
    st = (v.get("probe") or {}).get("selftest") or {}
    rows.append(("实测", ("跑了 %s → 退出码 %s" % (st.get("entry"), st.get("code"))) if st.get("ran") else "没有入口，只做了编译"))
    return {"text": ("挑中了 **%s**（评分 %.2f），沙箱实测通过，已装进技能库。\n\n"
                     "体检结论：\n%s\n\n试过 %d 个，前几个为什么不行：\n%s") % (
                r.get("picked"), r.get("score") or 0,
                "\n".join("· " + x for x in (v.get("reasons") or [])),
                len(r.get("tried") or []),
                "\n".join("· %s → %s" % (t["repo"], t["why"]) for t in (r.get("tried") or [])[:4]) or "（它排第一，没试别的）"),
            "card": _kv("自动挑技能：%s" % need, rows),
            "refs": [{"kind": "url", "url": "https://github.com/" + str(r.get("picked") or ""),
                      "title": str(r.get("picked") or "")}]}


@skill("web.search", "上网搜一下（真联网，Bing/360，失败会照实说）", "query, k?", "◒")
def s_web_search(args: dict):
    q = (args.get("query") or "").strip()
    from app import web_search
    q = web_search.clean_query(q)
    if not q:
        return {"text": "要搜什么？给我一句话。", "card": None}
    r = web_search.search(q, k=int(args.get("k") or 5))
    items = [{"title": it["title"], "sub": (it.get("snippet") or "（无摘要）")[:110],
              "tag": urllib.parse.urlparse(it["url"]).hostname or "网页"} for it in (r.get("items") or [])]
    refs = [{"kind": "url", "url": it["url"], "title": it["title"]} for it in (r.get("items") or [])]
    if not r.get("ok"):
        return {"text": "搜索没成功：" + (r.get("detail") or r.get("error") or "未知原因"), "card": None}
    # R195：正文里直接带上前 3 条的标题/地址/摘要。本机模型没加载（降级）时，
    # 用户看到的也不能只有一句「找到 5 条」——那样等于没答。
    lines = ["（%s 搜「%s」，%s ms）找到 %d 条：" % (r.get("source"), q, r.get("took_ms"), len(items))]
    for i, it in enumerate((r.get("items") or [])[:3], 1):
        lines.append("%d. %s\n   %s\n   %s" % (i, it["title"], it["url"],
                                               (it.get("snippet") or "")[:140] or "（无摘要）"))
    if len(items) > 3:
        lines.append("（其余 %d 条在下面的卡片里）" % (len(items) - 3))
    return {"text": "\n".join(lines),
            "card": _list("联网搜索：%s" % q, items), "refs": refs}


@skill("web.open", "打开一个公网网页并读正文（不碰内网/本机地址）", "url", "◓")
def s_web_open(args: dict):
    from app import web_search
    r = web_search.fetch_page((args.get("url") or "").strip())
    if not r.get("ok"):
        return {"text": "打不开：" + (r.get("detail") or r.get("error") or ""), "card": None}
    return {"text": "「%s」%s，取到 %d 字%s。\n\n%s" % (
                r.get("title") or r["url"], r["url"], r.get("chars") or 0,
                "（已截断）" if r.get("truncated") else "", r.get("text") or ""),
            "card": _kv("网页", [("标题", r.get("title") or "—"),
                                ("地址", r["url"]),
                                ("字数", r.get("chars") or 0)]),
            "refs": [{"kind": "url", "url": r["url"], "title": r.get("title") or r["url"]}]}


@skill("time.now", "当前时间", "", "◷")
def s_now(args: dict):
    now = datetime.now().astimezone()
    return {"text": now.strftime("%Y-%m-%d %H:%M:%S %Z（周%w）").replace("周0", "周日"),
            "card": _kv("时间", [("本地", now.strftime("%Y-%m-%d %H:%M:%S")),
                                ("时区", now.tzname() or "local")])}


@skill("view.open", "看一个文件该用哪个查看器打开（文件页里能直接看到）", "name?", "◫")
def s_view_open(args: dict):
    """R200：把 P7-1 的查看器协商接进对话。

    只做协商（读库+算，不装插件）——真正的"装插件"发生在文件页点开文件的瞬间，
    由 `POST /api/files/{id}/view?auto_install=true` 落 `viewer_installs` 留痕。
    在对话里就说清楚"会用什么打开、装了没、要不要装"，不给一个假的预览。
    """
    from app.db import get_conn
    from app.viewer import ensure_catalog_once, install_state, pick_viewer
    want = (args.get("name") or "").strip()
    with get_conn() as conn:
        ensure_catalog_once(conn)
        sql = ("SELECT id, title, mime FROM files WHERE deleted_at IS NULL")
        params: list = []
        if want:
            if want.isdigit():
                sql += " AND id=?"
                params.append(int(want))
            else:
                sql += " AND title LIKE ?"
                params.append(f"%{want}%")
        sql += " ORDER BY id DESC LIMIT 5"
        rows = [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]
        if not rows:
            return {"text": f"图书馆里没有匹配「{want}」的文件。" if want else "图书馆里还没有文件。", "card": None}
        f = rows[0]
        choice = pick_viewer(f["mime"], f["title"], None)
        st = install_state(conn, "default", choice["plugin_id"]) if choice else {"installed": False, "enabled": False}
    if not choice:
        return {"text": f"「{f['title']}」这种格式暂时没有可用的查看插件，只能下载原文件。",
                "card": _kv("查看方式", [("文件", f["title"]), ("MIME", f["mime"] or "未知"),
                                     ("结论", "无可用查看器")]),
                "refs": [{"kind": "kb", "file_id": f["id"], "title": f["title"]}]}
    installed = bool(st.get("installed") and st.get("enabled"))
    return {
        "text": (f"「{f['title']}」用「{choice['name']}」（{choice['mode']} 模式）看，"
                 f"置信度 {choice['confidence']:.2f}，因为 {choice['reason']}。"
                 + ("" if installed else "查看器还没装，在文件页点开它时会自动装上并留痕。")
                 + "点下面的文件进图书馆就能打开。"),
        "card": _kv("查看方式", [("文件", f["title"]), ("MIME", f["mime"] or "未知"),
                             ("查看器", f"{choice['name']}（{choice['plugin_id']}）"),
                             ("模式", choice["mode"]), ("已安装", "是" if installed else "否，点开时自动装"),
                             ("置信度", f"{choice['confidence']:.2f}")]),
        "refs": [{"kind": "kb", "file_id": f["id"], "title": f["title"]}],
    }


@skill("org.scan", "扫一遍文件库，给出可解释的整理建议（只读，不动文件）", "limit?", "🧹")
def s_org_scan(args: dict):
    """R200：把 P7-2 的 AI 整理接进对话。analyze 只读，逐条带 reason/confidence。"""
    from app import ai_organize
    from app.db import get_conn
    limit = int(args.get("limit") or 400)
    with get_conn() as conn:
        r = ai_organize.analyze(conn, "default", limit=limit)
    issues = r.get("issues") or []
    if not issues:
        return {"text": f"扫了 {r.get('scanned')} 个文件，没有需要整理的地方。", "card": None}
    counts = r.get("counts") or {}
    kinds_cn = {"duplicate_content": "重复内容", "orphan": "游离文件", "untidy_title": "标题不规范",
                "missing_mime": "类型缺失", "untagged": "无标签", "stale_draft": "陈旧草稿"}
    tops = sorted(issues, key=lambda x: -float(x.get("confidence") or 0))[:6]
    items = [{"title": f"{kinds_cn.get(i['kind'], i['kind'])} · {i['titles'][0] if i['titles'] else i['file_ids']}",
              "sub": (i.get("reason") or "")[:90], "tag": f"{float(i.get('confidence') or 0):.2f}"}
             for i in tops]
    summary = "、".join(f"{kinds_cn.get(k, k)} {v} 个" for k, v in counts.items())
    # R200：卡片在副驾里是折叠的（点开才展开），所以把最要紧的几条也写进正文，
    # 不让人非得点一下才知道 AI 想改什么。
    lines = []
    for i in tops[:4]:
        t = (i.get("titles") or ["?"])[0]
        lines.append(f"· {kinds_cn.get(i['kind'], i['kind'])}：{t}（{float(i.get('confidence') or 0):.2f}）"
                     f" —— {i.get('reason') or ''}")
    detail = "\n".join(lines)
    return {"text": (f"扫了 {r.get('scanned')} 个文件，{len(issues)} 条建议：{summary}。\n{detail}\n"
                     f"说「执行整理」我再动手，动之前会先跟你确认。"),
            "card": _list("AI 整理建议", items)}


@skill("org.apply", "按建议执行整理（改标题/补类型/打标签/软删重复件，可逆）", "kinds?, max?", "🧹",
       side_effect=True)
def s_org_apply(args: dict):
    """R200：org.apply 会真改库 → side_effect=True，必须先过一次确认条。

    可在参数里限定只做哪几类（逗号分隔英文 kind），默认跳过置信度 < 0.6 的低把握建议。
    软删走 deleted_at（回收站可恢复），重复件打 `dup_of:<id>` 标签，随时能查回对应原件。
    """
    from app import ai_organize
    from app.db import get_conn
    kinds = [k.strip() for k in str(args.get("kinds") or "").replace("，", ",").split(",") if k.strip()]
    max_n = int(args.get("max") or 20)
    with get_conn() as conn:
        scan = ai_organize.analyze(conn, "default", limit=400)
        issues = [i for i in scan.get("issues") or []
                  if float(i.get("confidence") or 0) >= 0.6]
        if kinds:
            issues = [i for i in issues if i["kind"] in kinds]
        picked = issues[:max_n]
        if not picked:
            return {"text": "没有符合条件的高置信度建议，什么都没改。", "card": None}
        res = ai_organize.apply(conn, "default", [i["action"] for i in picked], dry_run=False)
    applied = int(res.get("applied") or 0)
    kinds_cn = {"duplicate_content": "重复内容", "orphan": "游离文件", "untidy_title": "标题不规范",
                "missing_mime": "类型缺失", "untagged": "无标签", "stale_draft": "陈旧草稿"}
    done = {}
    for i in picked:
        done[kinds_cn.get(i["kind"], i["kind"])] = done.get(kinds_cn.get(i["kind"], i["kind"]), 0) + 1
    return {"text": (f"整理完了：动了 {applied} 处（" + "、".join(f"{k} {v}" for k, v in done.items())
                     + "）。删的都在回收站，打标签的可以移除，标错随时能改回。"),
            "card": _kv("AI 整理", [("扫描", scan.get("scanned")), ("建议", len(picked)),
                                  ("实际执行", applied)] + list(done.items()))}


@skill("file.read", "读本机文件的一段文本（限于授权根目录）", "path", "▤")
def s_file_read(args: dict):
    from app import fs_edit
    p = (args.get("path") or "").strip()
    if not p:
        return {"text": "给我一个文件路径（例如 D:\\wasily-work\\ai-workbench\\README.md）。", "card": None}
    try:
        d = fs_edit.read_text(str(fs_edit.resolve_lenient(p)))
    except fs_edit.FsError as e:
        # R182：从「最近文件」里挑到图片/PDF 时，只回一句「二进制文件不支持」等于白跑一趟。
        # 这类文件本来就该走 doc.read（PDF/docx 抽正文，扫描件与图片走 OCR），直接改道。
        if ("二进制" in (e.message or "") or e.code == "binary") and p.lower().endswith(_DOC_EXT):
            out = s_doc_read({"path": p})
            out["text"] = "这份是 PDF / 图片，我改用读文档的路子：\n\n" + (out.get("text") or "")
            return out
        return {"text": f"读不了：{e.message}", "card": None}
    head = d["text"][:600]
    return {"text": f"{d['path']}：{d['bytes']} 字节、{len(d['text'].splitlines())} 行、摘要 {d['digest']}。",
            "card": {"type": "kv", "title": "文件",
                     "items": [{"k": "路径", "v": d["path"]}, {"k": "字节", "v": d["bytes"]},
                               {"k": "摘要", "v": d["digest"]},
                               {"k": "开头", "v": head[:200].replace("\n", " ⏎ ")}]},
            # R63：答案里说的「这份文件」要能点开，别只给一个不可点的路径字符串
            "refs": [{"kind": "path", "path": d["path"], "title": os.path.basename(d["path"])}]}


@skill("doc.read", "读 PDF / docx / 图片的正文（扫描件与图片自动 OCR）", "path?", "▤")
def s_doc_read(args: dict):
    from app import doc_read, fs_edit
    raw = (args.get("path") or "").strip()
    if not raw:
        raw = _latest_upload_image()      # R180：「读一下这张图」没文件名时取最近上传的
    if not raw:
        return {"text": "给我一个文档路径（PDF / docx / 图片）。", "card": None}
    try:
        path = fs_edit.resolve_lenient(raw)
        page = args.get("page")
        d = doc_read.extract(str(path), ocr=bool(args.get("ocr", True)),
                             ocr_from=max(0, int(page) - 1) if page else 0,
                             ocr_pages=args.get("pages"))
    except doc_read.DocError as e:
        return {"text": f"读不了：{e.message}", "card": None}
    except fs_edit.FsError as e:
        return {"text": f"读不了：{e.message}", "card": None}
    card = {"type": "kv", "title": "文档", "items": [
        {"k": "路径", "v": d["path"]},
        {"k": "类型", "v": d["kind"]},
        {"k": "页数", "v": d.get("pages") or "—"},
        {"k": "正文", "v": f"{len(d['text'])} 字" + ("（扫描件无文本层）" if d.get("scanned") else "")},
    ]}
    if d.get("ocr"):
        more = f"，只 OCR 了前 {d['ocr_pages']} 页" if d.get("truncated_pages") else ""
        card["items"].append({"k": "OCR", "v": f"已识别 {d['ocr_pages']} 页{more}"})
    # 正文先给"读到什么"，路径只放卡片里——回答里刷一屏路径没人看
    text = doc_read.summary(d)
    if d.get("tables"):
        rows = [l for l in (d.get("text") or "").splitlines() if l.strip().startswith("|")]
        if rows:
            text += "\n\n" + "\n".join(rows[:24])
            if len(rows) > 24:
                text += f"\n\n…（表格还有 {len(rows) - 24} 行，完整内容可让我接着读）"
    if d.get("scanned"):
        text += "。这份是扫描件，没有文本层，需要 OCR 才能读出内容"
    if d.get("next_page"):
        _DOC_RESUME.update(path=d["path"], next_page=d["next_page"])
        card["items"].append({"k": "继续", "v": f"还有 {d['truncated_pages']} 页，说「继续读」接着读"})
    else:
        _DOC_RESUME.update(path=None, next_page=None)
    return {"text": text, "card": card,
            "refs": [{"kind": "path", "path": d["path"], "title": os.path.basename(d["path"]),
                      **({"page": 1} if d.get("pages") else {})}]}


# 「继续读」要知道上一份读到哪了。单机工作台只有一个操作者，记最近一次就够
_DOC_RESUME: dict = {"path": None, "next_page": None}


@skill("image.see", "看图的画面（视觉档粗读：这是什么样的画面、大致有什么；要认字请用读图的 OCR）",
       "path?, question?", "◉")
def s_image_see(args: dict):
    """R180：视觉档。老实说它能干什么——moondream2 只做粗读。

    实测（1440×900 截图，CPU）：加载 0.8 s、单张 23~27 s；
    「是什么界面」「有没有文字」这种问题基本靠谱，问「第几个按钮叫什么」它会编。
    所以这里只在回答里给画面级结论，并明确提示认字要走 OCR。
    """
    from app import ai_kernel, ai_local
    st = ai_local.vision_status()
    if not st.get("ready"):
        return {"text": "视觉档现在不可用（缺 mmproj 或本机模型没启用）。"
                       "如果你只是想读图里的字，直接说「读一下这张图」，我走 OCR。", "card": None}
    path = (args.get("path") or "").strip()
    if not path:
        path = _latest_upload_image()
        if not path:
            return {"text": "没找到要看的图：把图拖进输入框，或给我一个图片路径。", "card": None}
    try:
        from app import fs_edit
        path = str(fs_edit.resolve_lenient(path))
    except Exception:
        pass
    q = (args.get("question") or "").strip()
    r = ai_kernel.see_image(path, q)
    if not r.get("ok"):
        return {"text": f"看图失败：{r.get('error')}", "card": None}
    text = (r.get("zh") or "").strip() or "（视觉档没给出内容）"
    text += (f"\n\n视觉档只做粗读（{r.get('model') or 'moondream'}，{r.get('ms')} ms）。"
             "要读图里的具体文字、数字、条款，说「读一下这张图」，我走 OCR。")
    card = {"type": "kv", "title": "看图", "items": [
        {"k": "图片", "v": os.path.basename(path)},
        {"k": "视觉档", "v": f"{r.get('model') or 'moondream'} · {r.get('ms')} ms"},
        {"k": "英文问句", "v": r.get("q_en") or "（默认描述）"},
    ]}
    return {"text": text, "card": card,
            "refs": [{"kind": "path", "path": path, "title": os.path.basename(path)}]}


_IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")


def _latest_upload_image() -> str:
    """最近一次拖进对话的图片（上传目录里按 mtime 最新的一张）。"""
    try:
        best, best_m = None, 0.0
        for p in UPLOAD_DIR.glob("*/*"):
            if p.is_file() and p.suffix.lower() in _IMG_EXT:
                m = p.stat().st_mtime
                if m > best_m:
                    best, best_m = p, m
        return str(best) if best else ""
    except Exception:
        return ""




@skill("doc.resume", "接着读上一份扫描件的下一页（「继续读」）", "", "▤")
def s_doc_resume(args: dict):
    path = args.get("path") or _DOC_RESUME.get("path")
    if not path:
        return {"text": "还没读过带「继续」的文档。先给我一份扫描件（PDF 或图片）。", "card": None}
    page = args.get("page") or _DOC_RESUME.get("next_page")
    if not page:
        return {"text": "上一份已经读完了，没有下一页。", "card": None}
    return s_doc_read({"path": path, "page": page, "ocr": True, "pages": args.get("pages")})


@skill("file.write", "改本机文件的文本（会先备份，写库动作需确认）", "path, content", "✎", side_effect=True)
def s_file_write(args: dict):
    from app import fs_edit
    p = (args.get("path") or "").strip()
    content = args.get("content")
    if not p or content is None:
        return {"text": "要改哪个文件、改成什么？给我 path 和 content。", "card": None}
    try:
        # 只给了文件名（notes.md）时先落到授权根里已有同名文件，找不到就当新文件建在第一个根
        try:
            target = str(fs_edit.resolve_lenient(p))
        except fs_edit.FsError as e:
            if e.code == "not_found" and p and not os.path.isabs(p) and "/" not in p and "\\" not in p:
                target = str(fs_edit.roots()[0] / p)
            else:
                raise
        d = fs_edit.write_text(target, str(content), actor="copilot")
    except fs_edit.FsError as e:
        return {"text": f"写入失败：{e.message}", "card": None}
    invalidate_dir_cache(os.path.dirname(d["path"]))   # 刚写的文件要立刻能在浏览器里挑到
    return {"text": f"{'已创建' if d['created'] else '已保存'} {d['path']}（{d['bytes']} 字节，摘要 {d['digest']}，"
                    f"备份 {'有' if d['backup'] else '无'}）。",
            "card": _kv("文件写入", [("路径", d["path"]), ("字节", d["bytes"]),
                                     ("摘要", d["digest"]), ("改前摘要", d["previous_digest"] or "—"),
                                     ("审计", f"#{d['edit_id']}")])}


@skill("arm.pick", "让六轴臂把物块从一个点搬到另一个点（厘米级，会判抓没抓住）", "start[3], goal[3]", "✋")
def s_arm_pick(args: dict):
    from app import micro

    def _xyz(v):
        # R181：表单里坐标是一行文本（「0.35 0 0.02」），这里顺手转成三个数，
        # 免得用户为了跑一次抓放还得手写 JSON 数组。
        if isinstance(v, (list, tuple)) and len(v) == 3:
            return [float(x) for x in v]
        if isinstance(v, str):
            got = [float(x) for x in _NUM.findall(v)]
            if len(got) == 3:
                return got
        return []

    s = _xyz(args.get("start"))
    g = _xyz(args.get("goal"))
    if len(s) != 3 or len(g) != 3:
        return {"text": "给我六个坐标：起点 x y z 和终点 x y z（米，例如 0.35 0 0.02 → 0.15 0.25 0.02）。",
                "card": None}
    plan = micro.plan_pick(s, g)
    if not plan["ok"]:
        return {"text": f"抓放失败：{plan['reason']}", "card": _kv("抓放", [
            ("结果", "失败"), ("原因", plan["reason"]),
            ("走到", f"{len(plan.get('steps', []))}/5 段")])}
    return {"text": (f"抓住并搬到目标：末端最大误差 {plan['max_err_mm']} mm"
                     f"（阈值 {micro.ERR_TOL_MM} mm），5 段动作全部到位。"),
            "card": _kv("抓放", [
                ("结果", "成功"), ("末端误差", f"{plan['max_err_mm']} mm"),
                ("段数", len(plan["steps"])), ("起点", " / ".join(f"{v:.2f}" for v in s)),
                ("终点", " / ".join(f"{v:.2f}" for v in g))])}


@skill("room.list", "看室内场景（楼）和房间（中观）", "", "⌂")
def s_room_list(args: dict):
    import json as _json
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, name, floors, width_m, depth_m, plan_json FROM indoor_scenes "
            "ORDER BY id DESC LIMIT 5").fetchall()]
    if not rows:
        return {"text": "还没有室内场景。先建一栋：POST /api/indoor/scenes，或者在室内页点「建楼」。", "card": None}
    scenes, items = [], []
    for r in rows:
        plan = _json.loads(r["plan_json"])
        rooms = sum(len(f["rooms"]) for f in plan["floors_data"])
        scenes.append({"id": r["id"], "name": r["name"], "plan": plan})
        items.append({"title": r["name"], "sub": f"{r['floors']} 层 · {r['width_m']:.0f}×{r['depth_m']:.0f} m · {rooms} 个房间",
                      "tag": f"#{r['id']}"})
    return {"text": f"有 {len(rows)} 个室内场景，最近一个是「{rows[0]['name']}」。", "card": _list("室内", items)}


def _latest_scene():
    import json as _json
    with get_conn() as conn:
        row = conn.execute("SELECT id, name, plan_json FROM indoor_scenes ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return None
    return {"id": row["id"], "name": row["name"], "plan": _json.loads(row["plan_json"])}


@skill("bldg.enter", "从星图进一栋楼（宏观→中观）：按世界+楼生成/打开这栋楼的室内，带真实经纬",
       "world_id?, building, x_m?, z_m?, kind?", "⇲")
def s_bldg_enter(args: dict):
    from app import bldg, indoor
    key = str(args.get("building") or args.get("building_key") or "").strip()
    if not key:
        return {"text": ("要进哪一栋？说楼号（例如「进 main:17」），"
                         "或者先在星图里站到楼前按 E——我会按你给的世界+楼建同一栋。"), "card": None}
    world_id = args.get("world_id") or _latest_world_id()
    try:
        d = bldg.enter(world_id, key, args.get("label") or "", args.get("kind") or "tower",
                       args.get("x_m"), args.get("z_m"))
    except bldg.BldgError as e:
        return {"text": f"进楼失败：{e.message}", "card": None}
    link = bldg.indoor_link(world_id, key, args.get("label") or "", args.get("kind") or "tower",
                            args.get("x_m"), args.get("z_m"))
    s = indoor.summarize(d["plan"])
    geo_text = (d.get("anchor") or {}).get("text") or "—"
    text = (f"已生成「{d['name']}」的室内：{s['floors']} 层 {s['rooms']} 间、{s['width_m']:.0f}×{s['depth_m']:.0f} m"
            + (f"，锚点 {geo_text}" if d.get("anchor") else "")
            + (f"，距世界锚点 {round(d['geo']['dist_m'])} m {d['geo']['bearing_text']}" if d.get("geo") else "")
            + f"。打开：{link}")
    return {"text": text, "card": _kv("进楼（宏观→中观）", [
        ("楼", d["name"]), ("世界", world_id or "local"),
        ("楼层/房间", f"{s['floors']} 层 / {s['rooms']} 间"),
        ("平面", f"{s['width_m']:.0f}×{s['depth_m']:.0f} m"),
        ("经纬", geo_text), ("入口", "南门（1 m 门洞）"),
        ("电梯厅", "有" if d["plan"].get("lift") else "单层无电梯"),
        ("链接", link)])}


def _latest_world_id() -> str | None:
    """默认世界：库里最近更新过的那个图书馆世界（与星图/室内页看到的默认世界对齐）。"""
    with get_conn() as conn:
        try:
            row = conn.execute("SELECT world_id FROM world_library_settings "
                               "ORDER BY updated_at DESC, world_id DESC LIMIT 1").fetchone()
            if row and row[0]:
                return row[0]
        except Exception:
            pass
        row = conn.execute("SELECT world_id FROM worlds ORDER BY updated_at DESC, world_id DESC LIMIT 1").fetchone()
    return row["world_id"] if row else None


@skill("bench.pin", "在最近的楼的某间房里记下一张工位（中观→微观），只登记不跳页", "room, floor?", "⌗")
def s_bench_pin(args: dict):
    scene = _latest_scene()
    if not scene:
        return {"text": "还没有室内场景，先建一栋楼（室内页「建楼」或让我进楼）。", "card": None}
    rooms = scene["plan"]["floors_data"][0]["rooms"]
    key = (args.get("room") or "").strip()
    hit = next((r for r in rooms if key and (key in r["name"] or key in r["label"])), None)
    if not hit:
        names = "、".join(r["name"] for r in rooms[:5])
        return {"text": f"这栋楼一层有：{names}。要钉在哪一间？", "card": None}
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO micro_benches(scene_id, room, floor, label, world_id, lat, lon) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(scene_id, room) DO UPDATE SET floor=excluded.floor",
            (scene["id"], hit["name"], 1, f"{scene['name']} · {hit['name']}", None, None, None))
        conn.commit()
        row = conn.execute("SELECT id FROM micro_benches WHERE scene_id=? AND room=?",
                           (scene["id"], hit["name"])).fetchone()
    # R263：微观页（hud/micro.html）已物理删除，工位只作为一条记录留在库里，
    # 不再给一个点进去必然跳走的深链——描述里也不许再写「给出抓取的深链」。
    return {"text": (f"已在「{scene['name']}」的「{hit['name']}」记下工位 #{row['id']}"
                     f"（{hit['area']} m²）：这张桌子的厘米级抓放会记在同一条链路上。"),
            "card": _kv("工位（中观→微观）", [
                ("楼", scene["name"]), ("房间", hit["name"]), ("工位", f"#{row['id']}"),
                ("面积", f"{hit['area']} m²")])}


@skill("model.build", "按一句话描述生成三维模型（家具/建筑构件，带真实尺寸），并给可打开的三维视图",
       "brief", "◫")
def s_model_build(args: dict):
    """R189：把已经做好的建模内核接进副驾。

    之前 `app/model3d.py` + `/api/model3d/compose` + `hud/model3d.html` 都在，但**副驾里没有任何
    入口**——用户说「做个书架」时 AI 根本不知道有这能力，观感就是「工作台不能建模」。
    这个技能只做三件事：解析 → 给尺寸 → 给一个能点开的地址；几何仍由 model3d 的确定性构造函数产出。
    """
    from urllib.parse import quote
    from app import model3d
    brief = (args.get("brief") or "").strip()
    if not brief:
        return {"text": "告诉我做什么、多大，例如「做一个 1.2 米的餐桌」或「做个书架，1.8 米高」。",
                "card": None}
    try:
        model, reply = model3d.compose(brief)
    except Exception as e:                                  # 建模内核异常不能拖垮整轮对话
        return {"text": "没能建出来：%s" % e, "card": None}
    parts = (model or {}).get("parts") or []
    if not parts:
        return {"text": "没认出要做什么。%s" % (reply or ""), "card": None}
    bb = model3d._bbox(parts)
    s = (model.get("xf") or {}).get("s") or [1, 1, 1]
    size = "%.2f × %.2f × %.2f m" % (bb["w"] * s[0], bb["h"] * s[1], bb["d"] * s[2])
    holes = int((model.get("params") or {}).get("holes") or 0)
    body = ("板 1 件 · %d 个孔位" % holes) if holes else ("%d 件" % len(parts))
    url = "/hud/model3d.html?prompt=" + quote(brief)
    return {"text": reply,
            "card": {"type": "model", "title": "三维模型 · %s" % (model.get("name") or ""),
                     "brief": brief, "url": url,
                     "items": [{"k": "物件", "v": model.get("name") or ""},
                               {"k": "部件", "v": body},
                               {"k": "外廓", "v": size},
                               {"k": "打开", "v": url}]}}


@skill("code.edit", "改仓库里的文件：把 find 那段换成 replace（自动备份 + 回 diff）",
       "path, find, replace", "✎", side_effect=True)
def s_code_edit(args: dict):
    from app import dev_agent, fs_edit
    try:
        r = dev_agent.edit((args.get("path") or "").strip(),
                           args.get("find") or "", args.get("replace") or "",
                           args.get("content"))
    except fs_edit.FsError as e:
        return {"text": f"改不了：{e.message}", "card": None}
    card = {"type": "kv", "title": "改动", "items": [
        {"k": "文件", "v": r["path"]},
        {"k": "行数", "v": f"+{r['added']} / -{r['removed']}"},
    ]}
    cache = ""
    if r.get("diff"):
        cache = r["diff"][:1200]
    text = r["text"] + (f"\n\n```diff\n{cache}\n```" if cache else "")
    return {"text": text, "card": card}


@skill("shell.run", "在仓库根跑一条白名单命令（git / python / node / npm / pytest），带超时",
       "cmd", "▶", side_effect=True)
def s_shell_run(args: dict):
    from app import dev_agent, fs_edit
    try:
        r = dev_agent.run((args.get("cmd") or "").strip())
    except fs_edit.FsError as e:
        return {"text": f"跑不了：{e.message}", "card": None}
    card = {"type": "kv", "title": "命令", "items": [
        {"k": "命令", "v": r["cmd"]},
        {"k": "退出码", "v": str(r["code"])},
    ]}
    return {"text": r["text"][:2000], "card": card}


@skill("git.status", "看仓库有哪些未提交的改动", "", "⎇")
def s_git_status(args: dict):
    from app import dev_agent
    try:
        r = dev_agent.git_status()
    except Exception as e:
        return {"text": f"读不到仓库状态：{type(e).__name__}: {e}", "card": None}
    return {"text": r["text"], "card": None}


@skill("room.route", "在最近的楼里导航到某个房间（米级，A* 穿门穿层）", "room, floor", "⇢")
def s_room_route(args: dict):
    from app import indoor
    scene = _latest_scene()
    if not scene:
        return {"text": "还没有室内场景，先把楼建出来（室内页「建楼」）。", "card": None}
    plan = scene["plan"]
    floor = int(args.get("floor") or 1)
    rooms = plan["floors_data"][max(0, min(plan["floors"] - 1, floor - 1))]["rooms"]
    key = (args.get("room") or "").strip()
    hit = next((r for r in rooms if key and (key in r["name"] or key in r["label"])), None) or rooms[0]
    # R42：从南门内侧的入口出发（旧场景没有 entry 才退回「一层最靠里的房间」）
    start = {"entry": True} if plan.get("entry") else {
        "x": plan["floors_data"][0]["rooms"][-1]["center"][0],
        "z": plan["floors_data"][0]["rooms"][-1]["center"][1], "floor": 1}
    r = indoor.route(plan, start,
                     {"x": hit["center"][0], "z": hit["center"][1], "floor": hit["floor"]})
    if not r["ok"]:
        return {"text": f"到「{hit['label']}」没有通路（平面图可能有问题）。", "card": None}
    text = (f"从一层入口到「{hit['label']}」：{len(r['waypoints'])} 个转折点、约 {r['length_m']} m"
            + ("，需要上下楼。" if len(r["floors"]) > 1 else "，全程同一层。"))
    return {"text": text, "card": _kv("室内导航", [
        ("楼", scene["name"]), ("终点", hit["label"]),
        ("楼层", " / ".join(f"F{f}" for f in r["floors"])),
        ("距离", f"{r['length_m']} m"), ("转折点", len(r["waypoints"]))])}


# ---------------- 规划 ----------------

_NUM = re.compile(r"-?\d+(?:\.\d+)?")


_MODEL_ACT = re.compile(r"(?:做|建|造|画|生成|来)(?:一个|一张|一只|一台|一个|个|张|只|台|件|座|栋)?\s*")
_MODEL_NAMES: dict = {"names": []}


def _model_names() -> list:
    """构件目录里的物件名，最长优先（延迟取，避免 import 环）。"""
    if not _MODEL_NAMES["names"]:
        try:
            from app import model3d
            _MODEL_NAMES["names"] = sorted(
                [(n, k) for k, v in model3d.CATALOG.items() for n in v["names"]],
                key=lambda kv: -len(kv[0]))
        except Exception:
            _MODEL_NAMES["names"] = []
    return _MODEL_NAMES["names"]


def _model_brief_of(m: str) -> str:
    """「做个书架，1.8 米高」命中时返回整句，否则空串。

    判据是「动作词之后、到第一个逗号之前，出现某个构件名」——只认紧邻关系，不做全文包含，
    否则「这个桌子的问题怎么修」这种也会被当成建模。窗口给到 40 字：尺寸串
    「600×400×10 的」本身就占十几个字，12 字窗口会把名字挤出去（本轮实测就是这么漏的）。
    """
    names = _model_names()
    if not names:
        return ""
    for am in _MODEL_ACT.finditer(m):
        tail = re.split(r"[，。；,;！!？?]", m[am.end():])[0][:40]
        for n, _k in names:
            if n in tail:
                return m.strip()
    return ""


def plan(message: str) -> list[dict]:
    """把一句话映射成技能调用列表。顺序有讲究：先判断副作用动作，再判断只读查询。"""
    m = message.strip()
    low = m.lower()
    calls: list[dict] = []

    nums = [float(x) for x in _NUM.findall(m)]
    if ("发布" in m or "外包" in m or "派单" in m) and ("瓦片" in m or "高程" in m or "任务" in m):
        args = {}
        if len(nums) >= 2:
            args["cx"], args["cz"] = nums[0], nums[1]
        calls.append({"tool": "compute.publish", "args": args})
        return calls

    # R189：一句话建模。必须**动作词 + 构件目录里的物件名**同时出现，两条缺一条都不算：
    # 只有「做一个」不算，光有「桌子」也不算，否则「做个总结」会被吞进建模。
    if _model_brief_of(m):
        return [{"tool": "model.build", "args": {"brief": m}}]

    # R199：长记忆两条路。记住 = 写库（side_effect，需确认）；还记得 = 只读检索。
    # 放在其他规则之前：这两句是明确的元指令，不该被当成普通操作去匹配别的技能。
    mm = re.match(r"^(请|麻烦)?\s*(你)?\s*(帮我|给我)?\s*(记住|记一下|记下来|记着)\s*[：:，,]?\s*(.+)$", m)
    if mm and len(mm.group(5).strip()) >= 4:
        calls.append({"tool": "mem.remember", "args": {"text": mm.group(5).strip()}})
        return calls
    if re.search(r"(你还记得|记得吗|记不记得|还记不记得|我之前说过|我以前说过|我提过|上次我说)", m):
        q = re.sub(r"^(请|麻烦|你)?\s*", "", m)
        q = re.sub(r"(你还记得|你记不记得|还记不记得|记得吗|记不记得)", "", q)
        q = re.sub(r"(吗|么|呢|？|\?|。)+$", "", q).strip(" ：:，,")
        calls.append({"tool": "mem.recall", "args": {"q": q or m}})
        return calls

    # R198：分层拆解。「拆开做 / 分步做 / 一步一步来 / 先拆再做」是对分层的直接授权，
    # 但会调云端大模型（花钱）并让本机模型连跑几步 → 走 side_effect 确认。
    if re.search(r"(拆开|拆成步骤|分步|一步一步|按步骤).{0,4}(做|来|跑|干|办)", m) \
            or re.search(r"(先拆|拆解).{0,4}(再|然后).{0,4}(做|干|跑)", m):
        q = re.sub(r"^(请|帮我|帮忙|麻烦|给我|你)\s*", "", m)
        # 前缀也要剥：「拆开做：把 X 做成 Y」→「把 X 做成 Y」（只剥句尾会留下动作词）
        q = re.sub(r"^(能不能|可不可以|可以)?\s*(拆开|拆成步骤|分步|一步一步|按步骤)\s*(来)?\s*(做|来|跑|干|办)\s*[：:，,]?\s*", "", q)
        q = re.sub(r"(拆开|拆成步骤|分步|一步一步|按步骤).{0,4}(做|来|跑|干|办)$", "", q).strip(" ：:，,")
        calls.append({"tool": "tiers.do", "args": {"need": q or m}})
        return calls

    # R197：让它自己找一个能力补上。「自己挑一个」「找个技能装上」这类话是对 AI 的直接授权，
    # 但真会下载并执行第三方代码 → 走 side_effect 确认，不静默跑。
    if re.search(r"(自己|帮我|给我|你)?\s*(找|搜|挑|选)(一|个|一个)?\s*(个)?\s*技能", m) \
            or re.search(r"(自己挑|自己选|自己找).{0,6}(装上|加上|补上|用起来)", m):
        q = re.sub(r"^(请|帮我|帮忙|麻烦|给我|你|自己)\s*", "", m)
        q = re.sub(r"^(找|搜|挑|选)(一|个|一个)?\s*(个)?\s*技能", "", q).strip(" ：:，,")
        calls.append({"tool": "skill.autopick", "args": {"need": q or m}})
        return calls

    # R195：联网搜索。必须同时有「上网/联网/网上」这类限定词，或句首就是「搜一下/查一下」，
    # 且句子里不能有本机盘符路径——否则「查一下 D:\x.pdf」会被当成上网搜。
    if (re.search(r"(上网|联网|网上|在网上|在线)\s*(搜|查|找|检索|看看)", m)
            or (re.search(r"^(?:请|帮我|帮忙|麻烦|给我|你)?\s*(?:搜一下|搜搜|搜索一下|搜索|查一下|查查|查查网)",
                          m) and not re.search(r"[A-Za-z]:\\", m))):
        calls.append({"tool": "web.search", "args": {"query": m}})
        return calls

    # 本机文件：改文件是写库动作（需确认），读文件直接读
    if ("改" in m or "写" in m or "保存" in m) and re.search(r"(\.md|\.txt|\.json|\.py|\.html|\.js|\.css|\.csv|\.yml|\.yaml)", m):
        pm = re.search(r"([A-Za-z]:\\[^\s，。]+?\.[A-Za-z0-9]{1,5})", m)
        if pm:
            body = m.split("改成", 1)[1].strip() if "改成" in m else ""
            calls.append({"tool": "file.write",
                          "args": {"path": pm.group(1), "content": body or "（内容待补）"}})
            return calls
    # R46：扫描件读完 5 页要能往下读。只说「继续读」也必须命中，否则用户唯一的动作就是重发路径
    if re.search(r"(继续|接着|再|往下)(读|看|翻)|下一页|后面的页", m) and "文件" not in m:
        pg = re.search(r"(\d+)\s*页", m)
        calls.append({"tool": "doc.resume", "args": {"page": int(pg.group(1))} if pg else {}})
        return calls
    # R180：问「画面」→ 视觉档粗读；问「字/条款/金额」→ 仍走下面的 OCR。
    # 这两件是不同的能力，混在一起就会变成「编造了一个按钮名字」。
    if (any(k in m for k in ("画面", "截图", "看图", "这张图", "图片里", "照片里", "界面"))
            and not any(k in m for k in ("文字", "写了", "写的", "条款", "金额", "表格", "识别", "念"))) \
            or re.search(r"长什么样|是什么样|描述一下(这|那)?(张|幅)?(图|照片|截图)", m):
        im = (re.search(r"([A-Za-z]:\\[^\s，。]+?\.(?:png|jpe?g|webp|bmp|tiff?))", m, re.I)
              or re.search(r"([^\s，。,.!?？：:；;\"'（）()]+?\.(?:png|jpe?g|webp|bmp|tiff?))", m, re.I))
        calls.append({"tool": "image.see", "args": {"path": im.group(1) if im else "", "question": m}})
        return calls
    # R180：只说「这张图/这张截图」+ 认字意图（金额、文字、条款、表格），走 OCR；
    # 没给文件名就取最近上传的那张，否则用户拖进来问「金额是多少」永远落空。
    if (any(k in m for k in ("这张图", "这张截图", "这个图", "这张照片", "图片里", "图里"))
            and any(k in m for k in ("金额", "文字", "写了", "写的", "条款", "表格", "数字", "识别", "读", "内容"))):
        im2 = (re.search(r"([A-Za-z]:\\[^\s，。]+?\.(?:png|jpe?g|webp|bmp|tiff?))", m, re.I)
               or re.search(r"([^\s，。,.!?？：:；;\"'（）()]+?\.(?:png|jpe?g|webp|bmp|tiff?))", m, re.I))
        calls.append({"tool": "doc.read", "args": {"path": im2.group(1) if im2 else ""}})
        return calls
    # R51：图片/PDF 直接说「读一下 x.png」也要走 doc.read。
    # 以前只有走「附件：… → 路径」那一块才认，用户手打文件名永远落空，等于这个技能半残。
    if re.search(r"(读|看|解析|识别|ocr)", low):
        dm = (re.search(r"([A-Za-z]:\\[^\s，。]+?\.(?:pdf|docx|doc|png|jpe?g|webp|bmp|tiff?))", m, re.I)
              or re.search(r"([^\s，。,.!?？：:；;\"'（）()]+?\.(?:pdf|docx|doc|png|jpe?g|webp|bmp|tiff?))",
                           m, re.I))
        if dm:
            # 中文文件名不带空格时，动词会粘在文件名前面（「读一下报价单.pdf」），要剥掉
            name = re.sub(r"^(帮我|请|麻烦|给我|这个|这份|那个|那份|读一下|读读|读|看一下|看看|看|解析|识别|打开)+",
                          "", dm.group(1))
            calls.append({"tool": "doc.read", "args": {"path": name}})
            return calls
    if any(k in m for k in ("读文件", "看看文件", "打开文件", "文件内容")):
        pm = re.search(r"([A-Za-z]:\\[^\s，。]+|[\w\-./]+\.(?:md|txt|json|py|html|js|css|csv|yml|yaml))", m)
        calls.append({"tool": "file.read", "args": {"path": pm.group(1) if pm else ""}})
        return calls

    # R200：P7 的两件事要能在对话里做（以前只在文件页有按钮，对话里做不了）
    # ① AI 整理：先出建议（只读），「执行整理」才动手（side_effect → 先过确认条）
    if re.search(r"(执行|确认|按建议|照建议).{0,4}整理|整理.{0,2}执行", m):
        calls.append({"tool": "org.apply", "args": {}})
        return calls
    if re.search(r"(整理|收拾|归整).{0,6}(一下)?.{0,4}(文件|资料|文件库|图书馆|我的库)|AI\s*整理|帮我整理", m):
        calls.append({"tool": "org.scan", "args": {}})
        return calls

    # ② 打开文件看：表格/文档/图片/PDF 走查看器协商；源码文件仍走 file.read（读正文）
    if re.search(r"(打开|看看|看下|查看|预览|点开)", low):
        fm = re.search(r"([^\s「」“”\"']{1,80}\.(?:xlsx|xlsm|xls|csv|tsv|docx|doc|pptx|ppt|pdf|png|jpg|jpeg|gif|webp|svg|mp4|mov|mp3|wav))",
                       m, re.I)
        if fm:
            # 中文没有空格，「打开报价单.xlsx」会把动词一起捕进来 → 先剥掉动作前缀
            fname = re.sub(r"^(打开|看看|看下|查看|预览|点开|帮我打开|帮我看看)\s*", "", fm.group(1)).strip()
            calls.append({"tool": "view.open", "args": {"name": os.path.basename(fname)}})
            return calls
        if re.search(r"(这个|这份|那个|刚才(上传|拖进来)的).{0,3}(文件|表|表格|文档|附件)", m):
            calls.append({"tool": "view.open", "args": {}})
            return calls

    # R53：「读一下 README.md / 看看 app/main.py」——源码文件也该直接读，不用先说「读文件」
    if re.search(r"(读|看|打开|查看)", low):
        cm = re.search(r"([A-Za-z0-9_\-./\\]+\.(?:py|md|html|js|css|json|sql|txt|yml|yaml|toml|ini))", m)
        if cm:
            calls.append({"tool": "file.read", "args": {"path": cm.group(1)}})
            return calls

    # R53：仓库里的编码活（群里 @ 一下就能改代码、跑命令，像把 Codex 拉进群）
    if re.search(r"(仓库|git).{0,6}(状态|改动)|改了哪些|哪些改动|git status|有什么改动", low):
        calls.append({"tool": "git.status", "args": {}})
        return calls
    if re.search(r"(跑|执行|运行|来一?下).{0,6}(测试|pytest)", low):
        calls.append({"tool": "shell.run", "args": {"cmd": "pytest -q"}})
        return calls
    gm = re.search(r"(git\s+[a-z][\w\- ]{0,40})", m)
    if gm and re.search(r"(跑|执行|运行|来一?下)", m):
        calls.append({"tool": "shell.run", "args": {"cmd": gm.group(1).strip()}})
        return calls
    # 「把 src/a.py 里的 "旧" 改成 "新"」：引号必须给，否则改错地方比不改更糟
    em = re.search(r"把\s*([A-Za-z0-9_\-./\\]+\.[A-Za-z0-9]{1,6})\s*(?:里|中)?的?\s*"
                   r"[「\"'“](.+?)[」\"'”]\s*(?:改|换|替换)成\s*[「\"'“](.*?)[」\"'”]", m, re.S)
    if em:
        calls.append({"tool": "code.edit", "args": {
            "path": em.group(1), "find": em.group(2), "replace": em.group(3)}})
        return calls

    # 微观：抓放（数字顺序 = 起点 xyz + 终点 xyz）
    if any(k in m for k in ("搬", "抓", "夹取", "拿过去", "摞起来")) and len(nums) >= 6:
        calls.append({"tool": "arm.pick", "args": {"start": nums[0:3], "goal": nums[3:6]}})
        return calls

    # 室内（中观）：导航优先于"列房间"，否则"带我去哪间房"会被"房间"抢走
    # R43：钉工位必须排在导航/列房间之前——「在房间5钉一张工位」含「房间」
    if "工位" in m:
        # R179：房间名前可能有空格（「在 302 钉个工位」），且 rm 可能为 None —— 以前直接
        # rm.group(1) 会抛 AttributeError，把整句路由拖成空。
        rm = re.search(r"([^，。]{1,10}?)\s*(?:钉|放|加|来)(?:一张|一个|个)?工位", m)
        room = re.sub(r"^(在|到|给|这间|这里|这)\s*", "", (rm.group(1).strip() if rm else "")).strip()
        if not room:
            rm2 = re.search(r"(主厅|房间\s*\d+|\d{1,4}\s*(?:房|室))", m)
            room = rm2.group(1).replace(" ", "") if rm2 else ""
        calls.append({"tool": "bench.pin", "args": {"room": room} if room else {}})
        return calls

    if any(k in m for k in ("带我去", "怎么走", "导航", "走到", "领我去", "去趟")):
        hit = re.search(r"(主厅|房间\s*\d+|第\s*[一二三四五六七八九十\d]+\s*个?房间)", m)
        room = hit.group(1).replace(" ", "") if hit else "主厅"
        fm = re.search(r"(?:F|f|第)?\s*(\d+)\s*层", m)
        args = {"room": room}
        if fm:
            args["floor"] = int(fm.group(1))
        calls.append({"tool": "room.route", "args": args})
        return calls
    if any(k in m for k in ("房间", "室内", "楼里", "屋里", "几层楼", "户型")):
        calls.append({"tool": "room.list", "args": {}})
        return calls

    # 经纬度：句子里有两个数、且像经纬（lat≤90, lon≤180）时优先于「世界/星球」列表。
    # R179：以前这条排在 world.list 后面，于是「22.54 114.06 这个点在世界的哪」被
    # 「世界」二字抢去列星体了 —— 规则给错，后面的模型连纠的机会都没有。
    if len(nums) >= 2:
        lat, lon = nums[0], nums[1]
        looks = any("." in x for x in _NUM.findall(m)) or any(
            k in m for k in ("世界", "坐标", "经纬", "位置", "在哪"))
        if looks and abs(lat) <= 90 and abs(lon) <= 180:
            calls.append({"tool": "world.locate", "args": {"lat": lat, "lon": lon}})
            return calls

    if re.search(r"(多少|几)\s*(户|间|层|套)|几个房间|多少房间", m):
        calls.append({"tool": "room.list", "args": {}})
        return calls

    if any(k in m for k in ("经纬", "定位", "坐标", "纬度", "经度")) and len(nums) >= 2:
        lat, lon = nums[0], nums[1]
        if lat < lon and abs(lat) <= 90 and abs(lon) <= 180:
            calls.append({"tool": "world.locate", "args": {"lat": lat, "lon": lon}})
            return calls

    # R43：钉工位（中观→微观）。实现在上面的中观段，这里不再重复匹配，避免两次规则抢同一句

    # R42：进楼（宏观→中观）。先于「检索/看看」，否则「进 17 号楼看看」会被当成搜文件
    if re.search(r"(进|进入|打开).{0,14}(楼|室内)", m) or "进这栋楼" in m or "进楼" in m:
        args = {}
        bm = re.search(r"(main:\d+|sat:[^\s，。]+|\b\d+\s*号?楼)", m)
        if bm:
            key = bm.group(1)
            km = re.search(r"(\d+)\s*号?楼", key)
            args["building"] = f"main:{km.group(1)}" if km else key
        fm = re.search(r"(\d+(?:\.\d+)?)\s*[，,]\s*(-?\d+(?:\.\d+)?)\s*(?:m|米)?\s*进", m)
        if fm:
            args["x_m"], args["z_m"] = fm.group(1), fm.group(2)
        calls.append({"tool": "bldg.enter", "args": args})
        return calls

    if any(k in m for k in ("算力", "积分", "志愿节点", "抽查", "通过率", "账本")):
        calls.append({"tool": "compute.stats", "args": {}})
        if "任务板" in m or "待领" in m:
            calls.append({"tool": "compute.board", "args": {}})
        return calls
    if "任务板" in m or "待领" in m:
        calls.append({"tool": "compute.board", "args": {}})
        return calls

    if any(k in m for k in ("世界", "星体", "图书馆", "几个星球", "星球")):
        calls.append({"tool": "world.list", "args": {}})
        return calls

    if any(k in m for k in ("概览", "总览", "统计", "家底")) or (
            "有什么" in m and any(k in m for k in ("工作台", "东西", "文件", "内容"))):
        calls.append({"tool": "workspace.overview", "args": {}})
        return calls

    # 只在「问时间」而不是「提到时间」时命中：以前单个「今天」就触发，会让
    # 「这台机器今天表现怎么样」被答成当前时间——答非所问比不答更糟。
    if (any(k in m for k in ("几点", "几号", "星期几", "周几", "多少号", "日期"))
            or ("现在" in m and "时间" in m)
            or ("今天" in m and any(k in m for k in ("几", "号", "日期", "时间", "周几")))):
        calls.append({"tool": "time.now", "args": {}})
        return calls

    # 「找/搜/查」这类：把动词与虚词剔掉，剩下的当关键词
    if any(k in m for k in ("找", "搜", "检索", "查", "看一下", "看看")):
        q = re.sub(r"(帮我|请|麻烦|在|本机|工作台|文件|里|中|找|搜|检索|查一下|查|看一下|看看|关于|相关的?|内容)", "",
                   m).strip(" ，。,.!！?？")
        calls.append({"tool": "files.search", "args": {"query": q or m}})
        return calls
    return calls


def plan_any(message: str) -> tuple[list[dict], str]:
    """规划入口：先问 R28 学到的路由，再退回规则。返回 (calls, 来源)。

    进化层失败（表不存在、样本坏掉）必须退回规则，不能让副驾整体不可用。
    """
    attached = _attachment_calls(message)
    # 强意图（新技能 + 写库动作）先走规则：进化路由还没有「进楼」这类样本，
    # 交给它只会被当成 files.search，用户看到「没有检索到进 main:17」。
    strong = plan(message)
    # R182：读文件 / 读文档也是明确指令——交给进化路由只会被改成 files.search，
    # 用户说「看看文件」结果得到一堆检索结果，那就是答非所问。
    # R189：建模同理。「做一个铝板」这类话在进化路由里没有样本，会被降级成 clarify
    # 让用户在「看工作台/检索文件」里选，那还不如直接按他的话说一句建出来。
    if any(c.get("tool") in ("bldg.enter", "bench.pin", "file.write", "image.see",
                             "file.read", "doc.read", "model.build") for c in strong):
        return strong, "rules:strong"
    try:
        from app import evolve
        if evolve.embed_ready() and evolve.has_vectors():   # R29/R30：向量索引可用时走（已标定的）混合路由
            if evolve.calib():
                r = evolve.plan_calibrated(message)
            else:
                r = evolve.plan_hybrid(message)
        else:
            r = evolve.plan_evolved(message)
        calls = r["calls"]
        # R38：话里带着刚上传的附件路径，就先把它读出来——不然模型只能对着路径瞎猜。
        # 同时丢掉 files.search：拿一长串路径去检索只会检索出噪声。
        if attached:
            drop = {"file.read", "files.search", "doc.read", "workspace.overview"}
            calls = attached + [c for c in calls if c.get("tool") not in drop]
        return calls, r["source"]
    except Exception:
        return attached + plan(message), "rules"


_ATTACH_RE = re.compile(r"[A-Za-z]:\\[^\n，。；]*(?:ai_uploads)[^\n，。；]*?\.\w{1,6}")


_DOC_EXT = (".pdf", ".docx", ".doc") + (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")


def _attachment_calls(message: str) -> list[dict]:
    """从「附件：xxx → D:\\...\\ai_uploads\\...\\a.md」里挑出可读的文件。

    PDF / docx 走 doc.read（抽正文）；问「画面」的图片走 image.see（视觉档粗读），
    其余图片仍走 doc.read 的 OCR（认字更准）——两条路各管一件事，不要混。
    """
    out, seen = [], set()
    see = any(k in (message or "") for k in ("画面", "长什么样", "是什么样", "描述一下", "看起来", "截图里是"))
    for m in _ATTACH_RE.finditer(message or ""):
        path = m.group(0).strip().strip("`'\"")
        if path in seen:
            continue
        seen.add(path)
        low = path.lower()
        if low.endswith(_IMG_EXT) and see:
            tool = "image.see"
        elif low.endswith(_DOC_EXT):
            tool = "doc.read"
        else:
            tool = "file.read"
        out.append({"tool": tool, "args": {"path": path}})
    return out[:3]


SYSTEM = ("你是「AI 工作台」里的助手，说话简短、只讲事实。"
          "下面给你已经执行过的工具结果，请用 1-2 句中文总结给用户，不要编造工具里没有的数字。")

_PERSONA_CACHE: dict = {"at": 0.0, "text": ""}


def system_prompt() -> str:
    """系统提示 = 基础口径 + 用户在对话里设过的说话方式（R194，走 self_upgrade.persona）。

    15 s 缓存：每次生成都查库没必要，又不能缓存太久——用户刚点「确认生效」就期待下一句变。
    """
    import time as _t
    if _t.time() - _PERSONA_CACHE["at"] > 15:
        try:
            from app import self_upgrade
            _PERSONA_CACHE.update({"at": _t.time(), "text": self_upgrade.persona_text()})
        except Exception:
            _PERSONA_CACHE.update({"at": _t.time(), "text": ""})
    extra = (_PERSONA_CACHE.get("text") or "").strip()
    return SYSTEM + (("\n用户的额外要求：" + extra) if extra else "")


_LAST_CTX: dict = {"report": None}


def run_one(session_id: int, call: dict) -> dict:
    """跑一个技能并落 ai_actions。异常不外抛——失败本身就是要展示给用户的结果。"""
    s = SKILLS.get(call["tool"])
    if not s:
        return {"tool": call["tool"], "ok": False, "elapsed_ms": 0,
                "text": "没有这个技能", "card": None}
    t0 = time.time()
    args = dict(call.get("args") or {})
    # R194：用户用对话设过的默认参数在这里兜底（用户显式给了值就不覆盖）。
    try:
        from app import self_upgrade as _SU
        for k, v in (_SU.default_args(call["tool"]) or {}).items():
            if args.get(k) in (None, ""):
                args[k] = v
    except Exception:
        pass
    try:
        r = s["run"](args)
        ok = True
    except Exception as e:
        r, ok = {"text": f"执行失败：{type(e).__name__}: {e}", "card": None}, False
    ms = int((time.time() - t0) * 1000)
    item = {"tool": call["tool"], "ok": ok, "elapsed_ms": ms,
            "text": r.get("text", ""), "card": r.get("card")}
    # R63：技能可以带「来源」。这里原样透传，别在中间层丢掉——
    # 丢掉之后前端就只剩一句无出处的结论
    refs = [x for x in (r.get("refs") or []) if isinstance(x, dict)]
    if refs:
        item["refs"] = refs
    with get_conn() as conn:
        conn.execute("INSERT INTO ai_actions(session_id, tool, args_json, ok, result_json, elapsed_ms) "
                     "VALUES (?,?,?,?,?,?)",
                     (session_id, call["tool"], json.dumps(call.get("args") or {}, ensure_ascii=False),
                      1 if ok else 0, json.dumps({"text": item["text"], "card": item["card"],
                                                  "refs": refs}, ensure_ascii=False), ms))
        conn.commit()
    return item


def run_tools(session_id: int, calls: list[dict]) -> list[dict]:
    return [run_one(session_id, c) for c in calls]


CAPABILITY_HINTS = ("能做什么", "会做什么", "会什么", "有哪些功能", "有什么功能",
                    "你能干", "你能做", "怎么用", "如何使用", "你是谁")


def _loose_doc_hits(text: str, k: int = 2, floor: float = 0.15) -> list[dict]:
    """弱匹配检索：只给兜底回答用，绝不是「一等答案」。

    与 `cognition.doc_lookup` 的区别（也是它存在的理由）：
      · 不要求「未登录词原样出现」——口语问句里总有 CNN、向量数据库这类语料外的词；
      · 只取原话里 IDF 最高的 12 个二元组当检索键，分母也只算这 12 个，
        长句不会再把自己的覆盖率摊薄；
      · 门槛 0.15（doc_lookup 是 0.30），故结果一律标注「弱匹配」。
    按文件去重，只留每个文件分数最高的那段。
    """
    try:
        from app import cognition, evolve
        secs = cognition._corpus()
        idf = (cognition._DOC_INDEX or {}).get("idf") or {}
        bg = [b for b in dict.fromkeys(evolve.bigrams(text)) if b]
        keys = sorted([(b, idf[b]) for b in bg if b in idf],
                      key=lambda x: -x[1])[:12]
        if len(keys) < 2:
            return []
        total = sum(w for _, w in keys) or 1.0
        best: dict[str, dict] = {}
        for s in secs:
            path, body, sb = s[0], s[1], s[2]
            hit = sum(w for b, w in keys if b in sb)
            if hit <= 0:
                continue
            cov = hit / total
            if cov < floor:
                continue
            old = best.get(path)
            if old is None or cov > old["score"]:
                best[path] = {"path": path, "title": os.path.basename(path),
                              "snippet": (body or "").strip()[:220], "score": round(cov, 2)}
        out = sorted(best.values(), key=lambda x: -x["score"])
        return out[:k]
    except Exception:
        return []


def _capability_answer() -> str:
    """「你能干什么」才给能力清单，且清单从 SKILLS 现场生成。

    R94：以前这段是写死的，连例子都是某个具体业务词。于是任何人问任何问题，只要
    没命中技能，都会收到同一段自我介绍——答非所问，还带着与问题无关的业务例子。
    """
    picks = list(SKILLS.values())[:5]
    lines_ = [f"- **{s['name']}**：{(s.get('desc') or '').strip()[:40]}" for s in picks]
    return ("我能直接操作这个工作台，例如：\n" + "\n".join(lines_) +
            "\n\n直接说你要做的事（「找 xxx」「列有哪些世界」「定位 22.54 114.05」），"
            "我来挑工具；打开「深度思考」我会调本机模型用自己的话总结。")


def _no_tool_answer(message: str) -> str:
    """没命中任何技能时，**必须针对这句话回答**，不许念能力清单。

    三种情况分开：问能力 → 列能力；知识库里有出处 → 给带原文的摘录；
    都没有 → 直说答不了，并复述「你问的是这个」（让人确认话被听清了）。
    """
    text = (message or "").strip()
    # 兜底剥离：万一调用方把群聊/会话的整段提示当 message 传进来，只留「现在被点名的问题是：」之后那句
    if "现在被点名的问题是：" in text:
        text = text.rsplit("现在被点名的问题是：", 1)[1].strip()
    if not text:
        return "你还没说具体要做什么。"
    if any(h in text for h in CAPABILITY_HINTS):
        return _capability_answer()
    try:
        from app import cognition
        hits = cognition.doc_lookup(text, k=3) or []
    except Exception:
        hits = []
    # R94：原话里夹着英文缩写（CNN）、@名字、口语长句时，`doc_lookup` 的两道门（未知词
    # 必须原样出现、覆盖率 ≥0.30）会把整句判成"没命中"，于是明明文档里有相关内容也答
    # "不知道"。这里补一条**弱匹配**兜底：只拿原话里 IDF 最高的 12 个二元组算段覆盖率，
    # 门槛放到 0.15，并如实标注「弱匹配、不是正面答案」——宁可给出处，也不假装知道。
    weak = []
    if not hits:
        weak = _loose_doc_hits(text, k=2)
    parts = []
    for h in hits[:2]:
        snip = (h.get("snippet") or "").strip().replace("\n", " ")
        if not snip:
            continue
        parts.append(f"> {snip[:180]}\n> —— {h.get('title') or '工作台文档'}")
    for h in weak:
        snip = (h.get("snippet") or "").strip().replace("\n", " ")
        if not snip:
            continue
        parts.append(f"> {snip[:180]}\n> —— {h.get('title') or '工作台文档'}（弱匹配 {h.get('score')}）")
    if parts:
        lead = "这个问题没有对应的操作技能，但我在工作台自己的文档里找到了相关段落："
        if not hits:
            lead = ("这个问题没有对应的操作技能，也没有能直接当答案的段落；"
                    "文档里最相关的几段摘在下面（弱匹配，只作线索）：")
        return (lead + "\n\n" + "\n\n".join(parts)
                + "\n\n以上是原文摘录，不是我的推断。要我解释或换一段再找，直接说。")
    # 不复述用户原话：复述会把原句逐字抄进助手消息，群聊全文检索（R60）里一条需求
    # 会命中两遍（人说的 + 我复述的）；而且群里原消息本来就显示在气泡上方，
    # 再抄一遍只是机器味。诚实靠「明说答不了」，不靠「我把你的问题读一遍」。
    return ("这个问题我没法直接回答：既没有对应的操作技能，"
            "工作台自己的文档里也没找到能当答案的段落。\n\n"
            "可选：① 打开「深度思考」，让本机模型用自己的话讲一遍；"
            "② 换个更具体的问法（带名词、带数字），我再找一次。")


def _template_answer(message: str, tools: list[dict]) -> str:
    if not tools:
        return _no_tool_answer(message)
    parts = [(t.get("text") or "").strip() for t in tools if t.get("text")]
    if len(parts) == 1:
        return parts[0]
    # 多步：一行一步，前面挂技能名。拼成一长串读起来像机器吐的错误日志
    return "\n".join(f"- **{t['tool']}**：{(t.get('text') or '').strip()}" for t in tools if t.get("text"))


def _deep_answer(message: str, tools: list[dict], history: list[dict],
                 model: str = "") -> tuple[str, dict]:
    ctx = "\n".join(f"- {t['tool']}: {t['text']}" for t in tools) or "（没有调用工具）"
    msgs = [{"role": "system", "content": system_prompt()}]
    for h in history[-4:]:
        msgs.append({"role": h["role"], "content": (h["content"] or "")[:400]})
    msgs.append({"role": "user", "content": f"用户说：{message}\n工具结果：\n{ctx}\n请总结。"})
    text, info = ai_local.chat(msgs, max_tokens=160, model=model)
    return text, info


def _collect_refs(tools: list[dict]) -> list[dict]:
    """R63：把各技能的来源合并成一份去重清单，挂在助手消息的 meta 上。

    只留**能复现**的来源：知识库块（file_id + version + chunk 能定位到原文），
    或本机文件路径（能直接打开）。没有可定位坐标的「来源」一律不收，
    宁可不显示，也不给一个点不开的假引用。
    """
    out, seen = [], set()
    for t in tools:
        for r in (t.get("refs") or []):
            kind = r.get("kind")
            if kind == "kb":
                key = ("kb", r.get("file_id"), r.get("version_id"), r.get("chunk"))
                if not r.get("file_id"):
                    continue
            elif kind == "path":
                key = ("path", r.get("path"))
                if not r.get("path"):
                    continue
            elif kind == "url":          # R195：联网搜索结果也要能点回原网页
                key = ("url", r.get("url"))
                if not str(r.get("url") or "").startswith("http"):
                    continue
            else:
                continue
            if key in seen:
                continue
            seen.add(key)
            out.append({**r, "tool": t.get("tool")})
    return out[:12]


def confirm_token(session_id: int, calls: list[dict]) -> str:
    """确认令牌：对「会话 + 这一轮计划」取摘要，换了计划令牌就不对，防止前端拿旧令牌放过新动作。"""
    import hashlib
    raw = json.dumps([session_id, calls], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _save_assistant(session_id: int, answer: str, meta: dict) -> dict:
    with get_conn() as conn:
        conn.execute("INSERT INTO ai_messages(session_id, role, content, meta_json) VALUES (?,?,?,?)",
                     (session_id, "assistant", answer, json.dumps(meta, ensure_ascii=False)))
        mid = conn.execute("SELECT last_insert_rowid() id").fetchone()["id"]
        conn.execute("UPDATE ai_sessions SET updated_at=datetime('now') WHERE id=?", (session_id,))
        conn.commit()
    return {"role": "assistant", "id": mid, "content": answer, "meta": meta}


def _deep_messages(message: str, tools: list[dict], history: list[dict],
                   mem_block: str = "") -> list[dict]:
    """深度回答的提示：走内核的预算编译，不是把 history 无脑取 4 条各截 400 字。

    R179：旧版固定 SYSTEM + 4×400 字历史 + 全部工具结果，小模型常被无关旧对话带偏；
    现在分「系统 / 历史摘要 / 工具结果 / 用户」四段，各段有上限，超预算由内核丢弃并记账。
    R199：长记忆单独一段（优先级 4，低于近期对话 2、高于工具结果 3 之外——见下），
    只放 3 条短摘要；没有命中就不占任何预算。
    """
    ctx = "\n".join(f"- {t['tool']}: {(t.get('text') or '')[:280]}" for t in tools) or "（没有调用工具）"
    hist = "\n".join(f"{h['role']}：{(h.get('content') or '')[:120]}" for h in (history or [])[-3:])
    sections = [
        ("sys", 1, system_prompt()),
        ("history", 2, "近期对话：\n" + hist if hist else ""),
        ("mem", 3, mem_block or ""),
        ("tools", 4, "工具结果：\n" + ctx),
        ("user", 9, f"用户说：{message}\n请用 2-3 句中文总结上面的结果，不要编造工具里没有的数字。"),
    ]
    try:
        from app import ai_kernel
        body, rep = ai_kernel.compile_ctx(sections, 900)
        _LAST_CTX["report"] = rep
        return [{"role": "system", "content": body}, {"role": "user", "content": message}]
    except Exception:
        return [{"role": "system", "content": system_prompt()}] + [
            {"role": h["role"], "content": (h["content"] or "")[:400]} for h in (history or [])[-4:]
        ] + [{"role": "user", "content": f"用户说：{message}\n工具结果：\n{ctx}\n请总结。"}]


def respond_events(session_id: int, message: str, deep: bool = False, confirm: bool = False,
                   route_text: str | None = None,
                   allow_tools: list[str] | None = None,
                   temperature: float | None = None,
                   max_tokens: int | None = None,
                   force_calls: list[dict] | None = None,
                   web: bool = False):
    """流式回合（R24）：逐个事件产出，页面边跑边显示。

    事件序列：
      plan   → 这一轮打算调哪些技能
      tool   → 单个技能结果（含耗时与卡片）
      delta  → 本机模型逐段吐字
      pending→ 有写库动作但没确认（伴随 done，meta.needs_confirm=true）
      done   → 助手消息落库后的完整对象
    """
    t0 = time.time()
    want_model = session_model(session_id)      # R51：会话级模型；空 = 跟随全局默认
    # R199：长记忆先于任何分支算一次——用户问「你还记得」或这轮刚好和以前某件事相关时，
    # 模型和技能都要能拿到它。库空/编码不可用时直接为空，不拖慢这一轮（实测一次 ~0.4 s）。
    mem: dict = {"hits": [], "ms": 0}
    mem_block = ""
    try:
        from app import long_memory as _LM
        mem = _LM.recall(route_text or message, k=3)
        mem_block = _LM.block_of(mem.get("hits") or [])
    except Exception as e:
        mem = {"hits": [], "error": f"{type(e).__name__}: {e}"}
    mem_meta = [{"id": h["id"], "text": (h["text"] or "")[:80], "score": h["score"],
                 "pinned": h["pinned"]} for h in (mem.get("hits") or [])]
    # R194：先看这是不是一条「改我自己」的指令。升级必须由用户确认才生效，所以这里只
    # 产出一条提案卡（proposal 事件），不落任何改动；用户点确认才走 /api/ai/selfup/apply。
    try:
        from app import self_upgrade
        prop = self_upgrade.propose(message, session_id)
    except Exception as e:
        prop = None
        log_err = f"{type(e).__name__}: {e}"
    if prop:
        answer = ("我拟了一条对自己的改动，**还没生效**。\n\n"
                  f"· 改什么：{prop['title']}\n· 为什么：{prop['why']}\n\n"
                  "点「确认生效」我就改，点「不要」就当没提过。")
        meta = {"deep": False, "degraded": False, "tools": [], "proposal": prop,
                "elapsed_ms": int((time.time() - t0) * 1000),
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        reply = _save_assistant(session_id, answer, meta)
        yield {"type": "proposal", "proposal": prop}
        yield {"type": "done", "reply": reply}
        return
    # R195：改**代码**的指令走另一道闸门（self_patch）：唯一命中原文 → 副本上编译/结构检查
    # → 用户确认 → 备份后落盘 → 落盘再编译，失败自动回滚。和上面「改设置/词表」不是一回事。
    try:
        from app import self_patch
        pp = self_patch.try_parse(message)
        if pp and pp.get("kind") == "patch":
            got = self_patch.propose([{"path": pp["path"], "find": pp["find"],
                                       "replace": pp["replace"]}],
                                     why=pp["why"], session_id=session_id, source_text=message)
            if got.get("ok"):
                patch = got["patch"]
                answer = ("我拟了一个**改代码的补丁**，还没动你的文件。\n\n"
                          f"· 文件：{pp['path']}\n"
                          f"· 原文：{pp['find'][:60]}\n· 新文：{pp['replace'][:60]}\n\n"
                          "点「先验证」我在副本上编译/查结构，过了才能点「确认应用」；"
                          "应用前会备份，应用后不满意可一键回滚。")
                meta = {"deep": False, "degraded": False, "tools": [], "patch": patch,
                        "elapsed_ms": int((time.time() - t0) * 1000),
                        "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                reply = _save_assistant(session_id, answer, meta)
                yield {"type": "patch", "patch": patch}
                yield {"type": "done", "reply": reply}
                return
            # 不满足唯一命中/路径规则：直接把原因说清楚，不要硬改
            answer = "这条补丁我**没敢动**：" + str(got.get("detail") or got.get("error"))
            meta = {"deep": False, "degraded": False, "tools": [], "blocked": True,
                    "elapsed_ms": int((time.time() - t0) * 1000),
                    "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            reply = _save_assistant(session_id, answer, meta)
            yield {"type": "blocked", "reason": answer}
            yield {"type": "done", "reply": reply}
            return
    except Exception as e:
        log_err = f"self_patch: {type(e).__name__}: {e}"
    # R53：群里给模型的 message 是带群上下文的整段提示，但**路由只能看用户这一句**，
    # 否则上下文里上一句「仓库现在什么状态」会把这一句「把 x 改成 y」也判成 git.status。
    calls, source = plan_any(route_text or message)
    # R180：用户在反问候选上点了一下——这是明确指令，不要再猜一遍。
    if force_calls:
        calls, source = [c for c in force_calls if c.get("tool")], "user:pick"
    # R195：输入框上的「联网」开关。开了就是这一轮真的先上网搜一次（不是装饰性的灯）：
    # 搜到的原文进上下文，模型只能照着它总结；搜索失败会作为一次工具结果如实展示。
    if web and not force_calls:
        if not any(c.get("tool") in ("web.search", "web.open") for c in calls):
            calls = [{"tool": "web.search",
                      "args": {"query": (route_text or message)}}] + calls
            source = (source or "rule") + "+web"
    # R179：规则与历史路由都没给出调用时，交给 AI 内核（召回 + 小模型二分类 + 置信门）。
    # 内核不猜：置信度不够就返回候选，宁可让用户点一下，也不要错命中一个不相关的技能。
    clarify: list[dict] = []
    kernel: dict = {}
    if not calls:
        try:
            from app import ai_kernel
            kr = ai_kernel.route(route_text or message)
            kernel = {"source": kr.get("source"), "conf": kr.get("conf"),
                      "ctx": kr.get("ctx"), "ms": kr.get("ms"), "model": kr.get("model")}
            if kr.get("calls"):
                calls, source = kr["calls"], kr.get("source") or "kernel"
            elif kr.get("clarify"):
                clarify = kr["clarify"]
        except Exception as e:
            kernel = {"error": f"{type(e).__name__}: {e}"}
    if clarify:
        # 文案要给中文名而不是技能 id：用户看到的应该是「看工作台里有什么」，
        # 不是「workspace.overview」。
        def _label(c: dict) -> str:
            d = (c.get("desc") or "").strip()
            return d.split("：")[0].split("（")[0][:14] if d else c["tool"]
        names = "、".join(f"**{_label(c)}**" for c in clarify[:3])
        answer = f"这句我不敢直接动手，你是想让我：{names}？点一下或者把话说具体点。"
        meta = {"deep": False, "degraded": False, "tools": [], "clarify": clarify,
                "kernel": kernel, "elapsed_ms": int((time.time() - t0) * 1000),
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        reply = _save_assistant(session_id, answer, meta)
        yield {"type": "clarify", "candidates": clarify}
        yield {"type": "done", "reply": reply}
        return
    # R54：群里的 AI 是有岗位的。花名册选的技能就是一堵墙：计划里不归它管的活直接挡回去，
    # 不要让它硬着头皮假装会（「图纸小哥」不该去改仓库代码）。
    blocked: list[str] = []
    if isinstance(allow_tools, (list, tuple)) and allow_tools:
        keep = [c for c in calls if c["tool"] in allow_tools]
        blocked = [c["tool"] for c in calls if c["tool"] not in allow_tools]
        calls = keep
        if blocked and not calls:
            answer = ("这不在我的职责里：我只会 " + "、".join(allow_tools) +
                      f"，{blocked[0]} 这类活请找对应的同事。")
            _meta = {"deep": False, "degraded": False, "tools": [], "model": None,
                     "blocked": blocked, "elapsed_ms": int((time.time() - t0) * 1000),
                     "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            reply = _save_assistant(session_id, answer, _meta)
            yield {"type": "blocked", "blocked": blocked, "allow": allow_tools}
            yield {"type": "done", "reply": reply}
            return
    if not calls:                      # R31：没听懂的进缺口清单，等着被扩写补上
        try:
            from app import evolve
            evolve.record_miss(message, source="chat")
        except Exception:
            pass
    yield {"type": "plan", "calls": [{"tool": c["tool"], "args": c.get("args") or {}} for c in calls],
           "source": source}

    # R181：缺参数就别硬跑。以前「点了候选」或规则给了空参时会照样执行一次，
    # 技能自己回一句「给我一个路径」——在用户眼里就是「点了没反应」。现在在执行前
    # 就把要填的项问清楚，填完再动手。
    need = need_items(calls)
    if need:
        parts = []
        for it in need:
            labels = "、".join(next((f["label"] for f in it["spec"] if f["key"] == k), k)
                              for k in it["missing"])
            parts.append(f"**{it['label']}** 还差 {labels}")
        answer = "这一步我先不动手：" + "；".join(parts) + "。填好我就执行。"
        meta = {"deep": False, "degraded": False, "tools": [], "need": need, "kernel": kernel,
                "elapsed_ms": int((time.time() - t0) * 1000),
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        reply = _save_assistant(session_id, answer, meta)
        yield {"type": "need", "items": need}
        yield {"type": "done", "reply": reply}
        return

    risky = [c for c in calls if SKILLS.get(c.get("tool"), {}).get("side_effect")]
    if risky and not confirm:
        names = "、".join(c["tool"] for c in risky)
        answer = f"这一步会写库（{names}），确认后我才执行。"
        meta = {"deep": bool(deep), "degraded": False, "tools": [], "model": None,
                "needs_confirm": True, "confirm_token": confirm_token(session_id, calls),
                "pending": [{"tool": c["tool"], "args": c.get("args") or {}} for c in risky],
                "elapsed_ms": int((time.time() - t0) * 1000),
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        reply = _save_assistant(session_id, answer, meta)
        yield {"type": "pending", "calls": meta["pending"], "confirm_token": meta["confirm_token"]}
        yield {"type": "done", "reply": reply}
        return

    tools: list[dict] = []
    for c in calls:
        item = run_one(session_id, c)
        tools.append(item)
        # R28：成功与失败都留成样本，成不成是进化层要学的信号
        try:
            from app import evolve
            evolve.capture(message, c["tool"], c.get("args") or {}, ok=item["ok"],
                           source="run", session_id=session_id)
        except Exception:
            pass
        yield {"type": "tool", **item}

    # R94：模板兜底必须用**用户原话**（route_text），不能用带群上下文/系统话术的整段 prompt，
    # 否则「你问的是…」里复述的是提示词，而且每个成员的提示词都带自己的名字，去重也就失效了。
    answer = _template_answer(route_text or message, tools)
    llm: dict = {}
    degraded = False
    ctx_report = None
    if deep:
        msgs = _deep_messages(message, tools, history(session_id, limit=4), mem_block=mem_block)
        ctx_report = _LAST_CTX.get("report")
        buf = []
        # R179：没指定模型时按角色取——写答案用 writer（3B），不再是「谁碰巧被选了用谁」。
        want2 = want_model or ""
        if not want2:
            try:
                from app import ai_kernel
                want2 = ai_kernel._role_model("writer")
            except Exception:
                want2 = ""
        kw: dict = {"max_tokens": int(max_tokens or 160), "model": want2}
        if temperature is not None:
            kw["temperature"] = max(0.0, min(1.5, float(temperature)))   # R61：成员自己的温度
        try:
            for piece in ai_local.chat_stream(msgs, **kw):
                buf.append(piece)
                yield {"type": "delta", "text": piece}
        except Exception as e:          # 模型挂了：退回模板，页面已经把工具卡画出来了
            degraded = True
            llm = {"ok": False, "error": str(e), "model": ai_local.current_model_name()}
        text = "".join(buf).strip()
        if text and not degraded:
            llm = {"ok": True, "model": ai_local.current_model_name(),
                   "elapsed_ms": int((time.time() - t0) * 1000)}
            answer = text + "\n\n（本机 " + (llm.get("model") or "模型") + f"，{llm['elapsed_ms']} ms）"
        elif not degraded:
            degraded = True

    meta = {"model": llm.get("model") if llm else None, "deep": bool(deep), "degraded": degraded,
            "model_want": want_model or None,
            "route": {"source": source, "kernel": kernel or None},
            "ctx": ctx_report,
            "tools": [{"tool": t["tool"], "ok": t["ok"], "elapsed_ms": t["elapsed_ms"],
                       "text": t["text"], "card": t["card"]} for t in tools],
            "refs": _collect_refs(tools),
            "memory": mem_meta,
            "memory_ms": mem.get("ms") or 0,
            "elapsed_ms": int((time.time() - t0) * 1000),
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if mem.get("error"):
        meta["memory_error"] = mem["error"]
    if llm and not llm.get("ok"):
        meta["llm_error"] = llm.get("error", "")
    reply = _save_assistant(session_id, answer, meta)
    yield {"type": "done", "reply": reply}


def respond(session_id: int, message: str, deep: bool = False, confirm: bool = False,
            route_text: str | None = None) -> dict:
    """非流式版本（测试与 /ask 用）：把事件流跑到最后，取 done 里的助手消息。

    `route_text`：路由与兜底回答只看这一句（群聊里 message 是带上下文提示的整段）。
    """
    last = None
    for ev in respond_events(session_id, message, deep=deep, confirm=confirm, route_text=route_text):
        if ev["type"] == "done":
            last = ev["reply"]
    return last or {"role": "assistant", "id": None, "content": "", "meta": {}}


# ---------------- 会话 ----------------

def clean_title(text: str, cap: int = 30) -> str:
    """标题只取第一行，并把附件块整个剥掉——否则侧栏里挂一串文件路径。"""
    t = (text or "").split("\n\n附件：")[0]
    t = t.strip().splitlines()[0].strip() if t.strip() else ""
    return t[:cap]


def create_session(title: str = "", model: str = "") -> dict:
    """新会话默认**不钉模型**（跟随全局），只有明确指定才记下来。

    R51 之前这里存的是「当前默认权重名」，等于每个会话一出生就被钉死，
    全局换模型对新会话无效——那正是「会话级模型」要修的那类错。
    """
    title = clean_title(title)
    pin = model.strip() or None
    with get_conn() as conn:
        sid = conn.execute("INSERT INTO ai_sessions(title, model) VALUES (?,?)",
                           (title or "新对话", pin)).lastrowid
        conn.commit()
        row = conn.execute("SELECT * FROM ai_sessions WHERE id=?", (sid,)).fetchone()
    return dict(row)


def session_model(session_id: int) -> str:
    """这个会话该用哪个权重（R51）。空 = 跟随全局默认。"""
    with get_conn() as conn:
        row = conn.execute("SELECT model FROM ai_sessions WHERE id=?", (session_id,)).fetchone()
    return ((row or {}) and (row["model"] or "")).strip() if row else ""


def set_session_model(session_id: int, model: str) -> dict:
    """只改这个会话：别的会话还在用原来的模型，这是和「全局切换」的关键差别。"""
    name = (model or "").strip()
    if name and not ai_local.resolve_model(name):
        raise KeyError("model_not_found")
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM ai_sessions WHERE id=?", (session_id,)).fetchone()
        if not row:
            raise KeyError("session_not_found")
        conn.execute("UPDATE ai_sessions SET model=?, updated_at=datetime('now') WHERE id=?",
                     (name or None, session_id))
        conn.commit()
        row = conn.execute("SELECT * FROM ai_sessions WHERE id=?", (session_id,)).fetchone()
    return {"session": dict(row), "model_state": ai_local.model_state(name)}


def list_sessions(limit: int = 30) -> list[dict]:
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT s.*, (SELECT COUNT(*) FROM ai_messages m WHERE m.session_id=s.id) AS msgs "
            "FROM ai_sessions s ORDER BY s.pinned DESC, s.updated_at DESC, s.id DESC LIMIT ?", (limit,)).fetchall()]


def drop_last_assistant(session_id: int) -> int:
    """重新生成前把上一条助手消息删掉，别把两版答案都留在历史里。"""
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM ai_messages WHERE session_id=? AND role='assistant' "
                           "ORDER BY id DESC LIMIT 1", (session_id,)).fetchone()
        if not row:
            return 0
        conn.execute("DELETE FROM ai_messages WHERE id=?", (row["id"],))
        conn.commit()
    return row["id"]


def pin_session(session_id: int, pinned: bool = True) -> dict:
    with get_conn() as conn:
        cur = conn.execute("UPDATE ai_sessions SET pinned=? WHERE id=?", (1 if pinned else 0, session_id))
        if not cur.rowcount:
            raise KeyError("session_not_found")
        conn.commit()
    return {"ok": True, "id": session_id, "pinned": bool(pinned)}


def _feedback_sample(message_id: int) -> tuple[str, list[dict], int | None]:
    """取这条助手消息对应的「用户原话 + 用过的工具」。附件块剥掉，避免把路径训进路由。"""
    with get_conn() as conn:
        row = conn.execute("SELECT session_id, meta_json FROM ai_messages WHERE id=? AND role='assistant'",
                           (message_id,)).fetchone()
        if not row:
            raise KeyError("message_not_found")
        u = conn.execute("SELECT content FROM ai_messages WHERE session_id=? AND role='user' AND id<? "
                         "ORDER BY id DESC LIMIT 1", (row["session_id"], message_id)).fetchone()
    meta = json.loads(row["meta_json"] or "{}")
    text = ((u["content"] if u else "") or "").split("\n\n附件：")[0].strip()
    return text, (meta.get("tools") or []), row["session_id"]


def set_feedback(message_id: int, score: int, learn: bool = True) -> dict:
    """点赞 / 点踩 / 取消。存在消息上，并把人工判断回流成训练样本。

    - 👍：这句话+这个工具记一条成功样本（source=feedback），重建路由——下次同样说法更倾向它。
    - 👎：记一条负样本；如果这一轮压根没规划出工具，顺手记一条缺口，等人在进化页确认。
    - 取消（0）：只清标记，不学。
    """
    if score not in (-1, 0, 1):
        raise ValueError("bad_score")
    with get_conn() as conn:
        cur = conn.execute("UPDATE ai_messages SET feedback=? WHERE id=? AND role='assistant'",
                           (score, message_id))
        if not cur.rowcount:
            raise KeyError("message_not_found")
        conn.commit()
    out: dict = {"ok": True, "id": message_id, "feedback": score}
    if score == 0 or not learn:
        return out
    from app import evolve
    text, tools, sid = _feedback_sample(message_id)
    if not text:
        out["learn"] = {"captured": 0, "why": "no_user_text"}
        return out
    captured = confirmed = 0
    for t in tools:
        tool = t.get("tool")
        if not tool:
            continue
        key = evolve.normalize(text)
        with get_conn() as conn:
            dup = conn.execute(
                "SELECT id, source FROM evolve_samples WHERE text_key=? AND tool=? AND ok=? LIMIT 1",
                (key, tool, 1 if score > 0 else 0)).fetchone()
            if dup and dup["source"] != "feedback":
                # 自动采集的样本被人工确认了：升级来源，权重更高，也让"哪些是真人认可的"可查
                conn.execute("UPDATE evolve_samples SET source='feedback' WHERE id=?", (dup["id"],))
                conn.commit()
                dup = None
                confirmed += 1
                continue
        if dup:
            continue                          # 已经人工确认过，不重复学
        evolve.capture(text, tool, t.get("args") or {}, ok=score > 0, source="feedback", session_id=sid)
        captured += 1
    info: dict = {"captured": captured, "confirmed": confirmed,
                  "tools": [t.get("tool") for t in tools if t.get("tool")]}
    if score > 0 and (captured or confirmed):
        info["routes"] = evolve.rebuild_routes()
    if score < 0 and not tools:
        try:
            info["gap"] = evolve.record_miss(text)["id"]
        except Exception:                        # 缺口只是提醒，不该让点赞接口 500
            info["gap"] = None
    out["learn"] = info
    return out


def truncate_after(session_id: int, message_id: int) -> dict:
    """改完一句话重发：把它之后的消息全删掉（含自己重问的那条由前端再造）。"""
    with get_conn() as conn:
        n = conn.execute("SELECT COUNT(*) AS c FROM ai_messages WHERE session_id=? AND id>?",
                         (session_id, message_id)).fetchone()["c"]
        conn.execute("DELETE FROM ai_messages WHERE session_id=? AND id>?", (session_id, message_id))
        conn.execute("UPDATE ai_sessions SET updated_at=datetime('now') WHERE id=?", (session_id,))
        conn.commit()
    return {"ok": True, "deleted": n}


UPLOAD_DIR = Path(os.path.expanduser("~/.ai-workbench/ai_uploads"))
MAX_UPLOAD = 10 * 1024 * 1024


def save_upload(session_id: int, filename: str, data: bytes) -> dict:
    """把附件落盘，路径回给页面；之后副驾用 file.read 就能读它（脚本/图纸说明/表格导出）。"""
    name = os.path.basename((filename or "file").replace("\\", "/")).strip() or "file"
    if len(data) > MAX_UPLOAD:
        raise ValueError("too_large")
    if not data:
        raise ValueError("empty")
    d = UPLOAD_DIR / (str(session_id) if session_id else "0")
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    target = d / f"{stamp}_{name}"
    target.write_bytes(data)
    invalidate_dir_cache(str(d))               # 附件刚落地，立刻要能在「最近/目录」里挑到
    return {"name": name, "path": str(target), "size": len(data)}


def _ago(ts: float) -> str:
    """相对时间只用在 1 天内；更早的给日期——「137 天前」没人能换算。"""
    t = float(ts or 0)
    d = max(0.0, time.time() - t)
    if d < 60:
        return "刚刚"
    if d < 3600:
        return f"{int(d // 60)} 分钟前"
    if d < 86400:
        return f"{int(d // 3600)} 小时前"
    try:
        dt = datetime.fromtimestamp(t)
    except Exception:
        return "?"
    return dt.strftime("%m-%d") if dt.year == datetime.now().year else dt.strftime("%Y-%m-%d")


_TEXT_EXT = (".md", ".txt", ".json", ".py", ".html", ".js", ".css", ".csv",
             ".yml", ".yaml", ".sql", ".toml", ".ini", ".bat", ".ps1", ".sh")

# 翻目录时跳过这些（缓存/依赖/版本控制目录，进去也找不到能读的东西）
_SKIP_DIRS = {"__pycache__", "node_modules", ".git", ".venv", "venv", ".idea", ".vscode",
              ".pytest_cache", ".mypy_cache", "dist", "build", ".next"}


def _fits_want(path: str, want: str) -> bool:
    """按用途筛扩展名：text 只给能当文本读的，doc 只给 PDF/docx/图片，空=全给。"""
    want = (want or "").strip().lower()
    low = str(path or "").lower()
    if want == "text":
        return low.endswith(_TEXT_EXT)
    if want == "doc":
        return low.endswith(_DOC_EXT)
    return True


def _human_size(n: int) -> str:
    try:
        n = float(n or 0)
    except Exception:
        return "?"
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return (f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}")
        n /= 1024
    return "?"


# R185：目录扫描缓存。`total` 要扫全量才能算出来，每次按键都重扫几万条目不可接受。
# 只缓存「已经过 fs_edit 授权校验」的结果，校验失败的永远不会进缓存——
# 安全边界仍然只在 fs_edit 里，缓存不能成为绕过它的后门。
_DIR_CACHE: dict[str, tuple[float, dict]] = {}
DIR_CACHE_TTL = 8.0


def _list_dir_cached(path: str) -> tuple[dict, bool]:
    """返回 (list_dir 结果, 是否命中缓存)。越界/不存在照样抛给调用方。"""
    from app import fs_edit
    key = str(path or "")
    now = time.time()
    hit = _DIR_CACHE.get(key)
    if hit and now - hit[0] < DIR_CACHE_TTL:
        return hit[1], True
    d = fs_edit.list_dir(key)                 # 授权根校验在这里，失败不写缓存
    _DIR_CACHE[key] = (now, d)
    if len(_DIR_CACHE) > 64:                  # 别让缓存一直长
        for k in sorted(_DIR_CACHE, key=lambda k: _DIR_CACHE[k][0])[:16]:
            _DIR_CACHE.pop(k, None)
    return d, False


def invalidate_dir_cache(path: str = "") -> int:
    """清缓存（写文件/传附件后调用，保证「刚写的文件马上能挑到」）。传空=全清。"""
    if not path:
        n = len(_DIR_CACHE)
        _DIR_CACHE.clear()
        return n
    key = str(path)
    hit = [k for k in _DIR_CACHE if k == key or k.startswith(key.rstrip("\\/") + "\\")
           or k.startswith(key.rstrip("\\/") + "/")]
    for k in hit:
        _DIR_CACHE.pop(k, None)
    return len(hit)


def _mirror_from_blob(file_id, title: str, sha: str, mime: str) -> str:
    """把文件库副本（blob，内容寻址）落一份到**授权根内**，返回可读路径。

    为什么不直接把 `~/.ai-workbench/blobs/<sha>` 给表单：blob 目录不在 `fs_edit` 的授权根里，
    而把 `blobs/` 加进授权根等于让 AI 能直接改写内容寻址仓库——改完 sha 和内容就对不上，
    整个文件库的完整性建立在「blob 只读」上。所以这里走「落一份副本到 ai_uploads/_content」，
    副本可读可改，原件与 blob 仓库一根手指都不碰。
    """
    if not sha:
        return ""
    from app.db import DB_PATH
    src = os.path.abspath(os.path.join(os.path.dirname(DB_PATH), "..", "blobs", sha))
    if not os.path.isfile(src):
        return ""
    ext = os.path.splitext(title or "")[1].lower()
    if not ext:
        ext = {"application/pdf": ".pdf", "text/markdown": ".md", "text/plain": ".txt",
               "application/json": ".json", "text/csv": ".csv",
               "text/html": ".html", "application/xml": ".xml"}.get((mime or "").lower(), ".txt")
    stem = re.sub(r"[^\w\u4e00-\u9fa5.\-]+", "_", os.path.splitext(title or "file")[0])[:40] or "file"
    try:
        dst_dir = UPLOAD_DIR / "_content"
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / f"{file_id}_{stem}{ext}"
        if not dst.is_file() or dst.stat().st_size != os.path.getsize(src):
            shutil.copyfile(src, dst)
        return str(dst)
    except Exception:
        return ""


SEED_DIRS = [p for p in (os.environ.get("AI_SEED_DIRS") or "").split(";") if p.strip()] or [
    r"D:\wasily-work\ai-workbench\docs"]
SEED_EXT = {".md", ".txt", ".csv", ".json", ".log"}


def corpus_stats() -> dict:
    """库里到底有多少「可检索的文字」——0 命中时得能说清是词的问题还是库存的问题。"""
    with get_conn() as conn:
        files = conn.execute("SELECT COUNT(*) n FROM files WHERE deleted_at IS NULL").fetchone()["n"]
        chunks = conn.execute("SELECT COUNT(*) n FROM chunks").fetchone()["n"]
    return {"files": files, "chunks": chunks}


def _relax_terms(q: str) -> list:
    """中文长词拆成相邻二字片段：搜「激光雷达导航」0 命中时，退一步搜「激光/光雷/雷达/达导/导航」。

    注意 FTS 侧本来就是逐词 OR，长句只要有一个片段在库里就不会 0 命中——这条只在
    jieba 把整句切成一个库里没有的长词时才救场，属于兜底而不是主力。
    """
    t = re.sub(r"\s+", "", q or "")
    if len(t) < 3 or not re.search(r"[\u4e00-\u9fa5]", t):
        return []
    out = []
    for i in range(len(t) - 1):
        bg = t[i:i + 2]
        if bg not in out:
            out.append(bg)
    return out[:6]


_VOCAB_CACHE = {"at": 0.0, "words": []}
VOCAB_TTL = 600.0


def suggest_terms(q: str, limit: int = 4, with_kind: bool = False):
    """R188：0 命中时给「你可能想搜」——素材取**文件标题 + 分块小标题**，不扫正文。

    为什么不扫正文：958 个分块 jieba 全量分词要 4.5 s，为了一个空态让用户等 4 秒不值；
    标题与分块小标题只有几 KB，冷 10 ms / 热 0 ms，而且天然就是「这份文件讲什么」的词。

    `with_kind=True` 时返回 `(words, matched)`：`matched=False` 说明 q 与库里任何词都没有
    字面交集，这批词只是「库里最常见的」，措辞必须跟着变，不能硬说「你可能想搜」。
    """
    import time as _t
    if _t.time() - _VOCAB_CACHE["at"] > VOCAB_TTL or not _VOCAB_CACHE["words"]:
        from collections import Counter
        try:
            import jieba
            with get_conn() as conn:
                texts = [r["title"] or "" for r in conn.execute(
                    "SELECT title FROM files WHERE deleted_at IS NULL").fetchall()]
                texts += [r["heading_path"] or "" for r in conn.execute(
                    "SELECT heading_path FROM chunks WHERE heading_path<>'' LIMIT 4000").fetchall()]
            cnt = Counter()
            for t in texts:
                for w in jieba.cut(t):
                    if 2 <= len(w) <= 4 and all("\u4e00" <= ch <= "\u9fa5" for ch in w):
                        cnt[w] += 1
            _VOCAB_CACHE["words"] = cnt.most_common(400)
            _VOCAB_CACHE["at"] = _t.time()
        except Exception:
            return ([], False) if with_kind else []
    qs = {ch for ch in (q or "") if "\u4e00" <= ch <= "\u9fa5"}
    scored = []
    for w, n in _VOCAB_CACHE["words"]:
        if w == q:
            continue
        scored.append((len(qs & set(w)), n, w))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    matched = [w for hit, _n, w in scored if hit][:max(limit, 1)]
    out = (matched or [w for _h, _n, w in scored[:max(limit, 1)]])[:limit]
    return (out, bool(matched)) if with_kind else out


def invalidate_vocab():
    _VOCAB_CACHE["at"] = 0.0
    _VOCAB_CACHE["words"] = []


def seed_corpus(max_files: int = 200, max_bytes: int = 1536 * 1024, dirs=None) -> dict:
    """把一批真实的本地文档导进文件库（幂等）。R188：给「搜不到」一条一键消除的路径。

    为什么长在服务端：用户不该为了「让搜索有东西可搜」去手跑一段 python。目录默认取仓库
    docs/，可用环境变量 `AI_SEED_DIRS`（分号分隔）覆盖。
    """
    from app.importer import import_file

    root_dirs = [d for d in (dirs or SEED_DIRS) if os.path.isdir(d)]
    max_files = max(0, min(2000, int(max_files or 0)))
    cands = []
    for d in root_dirs:
        for dirpath, dirnames, filenames in os.walk(d):
            dirnames[:] = [x for x in dirnames if not x.startswith(".") and x not in _SKIP_DIRS]
            for fn in filenames:
                if os.path.splitext(fn)[1].lower() not in SEED_EXT:
                    continue
                p = os.path.join(dirpath, fn)
                try:
                    sz = os.path.getsize(p)
                except OSError:
                    continue
                if 0 < sz <= max_bytes:
                    cands.append((sz, p))
    cands.sort()                                     # 先导小文件：同等预算下覆盖面最大
    with get_conn() as conn:
        have = {r["original_path"] for r in conn.execute(
            "SELECT original_path FROM files WHERE original_path IS NOT NULL").fetchall()}
    imported, chunks, skipped = 0, 0, 0
    for _sz, p in cands:
        if imported >= max_files:
            break
        if p in have:
            skipped += 1
            continue
        try:
            r = import_file(p, source_type="manual")
        except Exception:
            skipped += 1
            continue
        if r.get("ok"):
            imported += 1
            chunks += int(r.get("chunks") or 0)
            have.add(p)
        else:
            skipped += 1
    st = corpus_stats()
    if imported:
        invalidate_vocab()                           # 新词进来了，建议词表要重建
    return {"scanned": len(cands), "imported": imported, "skipped": skipped,
            "chunks": chunks, "dirs": root_dirs, **st}


def search_content(q: str, want: str = "", limit: int = 30, offset: int = 0) -> dict:
    """R186：按**内容**找文件（不是文件名）。接已有的 chunks_fts 索引。

    长在「记得内容、不记得文件名」这个真实痛点上：目录浏览器只能按名字过滤，
    真要找「哪份文件里写过告警配额」只能靠这个。

    三条硬规则：
    1. **只给真实存在的路径**——索引里的 `original_path` 可能早就被移走/删掉，
       填进表单等于让人点进 not_found，所以逐个 `os.path.exists` 过一遍并统计跳过数；
    2. **按文件去重**，同一个文件命中 5 个分块也只出一条（取最相关的那块的片段）；
    3. `total` 是**去重后的文件数**，和界面口径一致。
    """
    from app import fs_edit
    from app.indexer import search_fts

    q = (q or "").strip()
    limit = max(1, min(100, int(limit or 30)))
    offset = max(0, int(offset or 0))
    if not q:
        return {"mode": "content", "path": "", "parent": None, "crumbs": [], "items": [],
                "total": 0, "has_more": False, "offset": 0, "cached": False,
                "q": "", "note": "内容搜索要给关键词", "skipped": 0, "mirrored": 0,
                "roots": [str(r) for r in fs_edit.roots()]}

    hits = search_fts(q, limit=max(limit * 4, 40)) or []
    relaxed = []
    if not hits:
        # R188：一次没直中就退一步放宽，而不是甩一句「没有匹配」让人自己猜
        relaxed = _relax_terms(q)
        if relaxed:
            hits = search_fts(" ".join(relaxed), limit=max(limit * 4, 40)) or []
    else:
        relaxed = []
    # 一次把所有命中的 file_id 的路径 + 版本副本查出来，别在循环里查库
    ids = sorted({h.get("file_id") for h in hits if h.get("file_id")})
    paths: dict = {}
    if ids:
        with get_conn() as conn:
            marks = ",".join("?" * len(ids))
            for r in conn.execute(
                    "SELECT f.id, f.title, f.original_path, f.mime, v.blob_sha256 "
                    "FROM files f LEFT JOIN file_versions v ON v.id = f.current_version_id "
                    f"WHERE f.id IN ({marks}) AND f.deleted_at IS NULL",
                    tuple(ids)).fetchall():
                paths[r["id"]] = {"title": r["title"], "path": r["original_path"] or "",
                                  "sha": r["blob_sha256"] or "", "mime": r["mime"] or ""}

    files, seen, skipped, mirrored = [], set(), 0, 0
    for h in hits:
        fid = h.get("file_id")
        if not fid or fid in seen:
            continue
        info = paths.get(fid) or {}
        p = (info.get("path") or "").strip()
        copy_note = ""
        if not (p and os.path.isfile(p)):
            # 原件已不在盘上：退到文件库副本，落一份到授权根内再给路径
            p = _mirror_from_blob(fid, info.get("title") or "", info.get("sha") or "",
                                  info.get("mime") or "")
            copy_note = "原件已不在盘上 · "
            if p:
                mirrored += 1
        if not p or not os.path.isfile(p):
            skipped += 1                      # 原件没了、副本也落不下来
            continue
        if want and not _fits_want(p, want):
            skipped += 1                      # 副本也带原扩展名，want 一样按扩展名判
            continue
        seen.add(fid)
        snip = (h.get("chunk_text") or "").replace("\n", " ").strip()
        head = (h.get("heading_path") or "").strip()
        files.append({
            "name": info.get("title") or os.path.basename(p), "path": p, "dir": False,
            "kind": "内容命中" if not copy_note else "文件库副本",
            "sub": copy_note + (head + " · " if head else "") + snip[:70],
            "file_id": fid, "chunk": h.get("chunk_index"), "snippet": snip[:300],
        })

    total = len(files)
    items = files[offset:offset + limit]
    st = corpus_stats()
    suggest, sug_matched = [], False
    if total:
        hint = (f"「{q}」没直中，放宽成 {' / '.join(relaxed[:4])} 后命中 {total} 个文件"
                if relaxed else "")
    elif hits:
        # 有命中但一个可读路径都给不出来：这不是「搜不到」，是原件没了
        hint = (f"索引里有 {len(hits)} 段匹配，但对应文件的原件已不在盘上、"
                f"副本也落不下来（跳过 {skipped} 个）")
    else:
        suggest, sug_matched = suggest_terms(q, 4, with_kind=True)
        # 词列表不塞进 hint：界面上它是可点的 chip，写进文字里会出现两遍
        hint = (f"库里 {st['files']} 个文件 / {st['chunks']} 个分块，没有一段含「{q}」"
                "；也可能是这份文件还没入库——点「补齐语料」把工作区文档导进来再搜。")
    return {"mode": "content", "path": "", "parent": None, "crumbs": [], "items": items,
            "total": total, "has_more": offset + limit < total, "offset": offset,
            "cached": False, "q": q, "note": "", "skipped": skipped, "mirrored": mirrored,
            "relaxed": relaxed, "suggest": suggest, "suggest_matched": sug_matched,
            "corpus": st, "hint": hint,
            "can_seed": bool(SEED_DIRS and any(os.path.isdir(d) for d in SEED_DIRS)),
            "roots": [str(r) for r in fs_edit.roots()]}


def browse_paths(dir_path: str = "", q: str = "", want: str = "", limit: int = 200,
                 offset: int = 0, mode: str = "") -> dict:
    """路径字段的浏览接口（R183）：`dir` 为空给「最近」，给了目录就翻目录。

    目录合法性**完全交给 `fs_edit.list_dir`**（它只认授权根，越界直接抛 FsError）——
    安全边界只能有一处，这里绝不自己拼路径再判断。

    R184：加了 `offset` 与 `total/has_more`。目录条目一次列不完时（`app` 有 183 条），
    前端不再被截断成「看不见的那部分不存在」，而是显示「还有 N 项 · 加载更多」。
    """
    from app import fs_edit
    limit = max(1, min(300, int(limit or 200)))
    offset = max(0, int(offset or 0))
    q = (q or "").strip().lower()

    if (mode or "").strip().lower() == "content":
        # R186：内容搜索走 chunks_fts，跨目录、不看 dir——「记得内容不记得文件名」全靠它
        return search_content(q=q, want=want, limit=limit, offset=offset)

    if not (dir_path or "").strip():
        return {"mode": "recent", "path": "", "parent": None, "crumbs": [],
                "items": recent_paths(limit=12, q=q, want=want),
                "total": None, "has_more": False, "offset": 0, "cached": False,
                "roots": [str(r) for r in fs_edit.roots()]}

    d, cached = _list_dir_cached(dir_path)    # 越界/不存在在 fs_edit 里就抛错
    cur = Path(d["path"])
    # 上一级只在授权根内可用：根的外面（比如 D:\）不该给出入口
    parent = None
    for r in fs_edit.roots():
        if cur == r or r in cur.parents:
            pp = cur.parent
            if pp == r or r in pp.parents:
                parent = str(pp)
            break

    crumbs = []
    for r in fs_edit.roots():
        if cur == r or r in cur.parents:
            crumbs = [{"name": r.name or str(r), "path": str(r)}]
            try:
                rel = cur.relative_to(r)
            except ValueError:
                rel = None
            walk = r
            for part in (rel.parts if rel else ()):
                walk = walk / part
                crumbs.append({"name": part, "path": str(walk)})
            break

    all_items = []
    for e in d["entries"]:
        name = e["name"]
        if name in _SKIP_DIRS or name.startswith("."):
            continue                          # 缓存/依赖目录不进候选：翻进去也找不到要读的文件
        if q and q not in name.lower():
            continue
        if e["dir"]:
            all_items.append({"name": name, "path": e["path"], "dir": True, "kind": "目录", "sub": ""})
        else:
            if not _fits_want(e["path"], want):
                continue
            ext = (e.get("ext") or "").lower()
            kind = "图片" if ext in _IMG_EXT else ("文档" if ext in _DOC_EXT else "文本" if ext in _TEXT_EXT else "文件")
            all_items.append({"name": name, "path": e["path"], "dir": False, "kind": kind,
                              "sub": f"{_human_size(e.get('size'))} · {_ago(e.get('mtime'))}"})

    total = len(all_items)
    items = all_items[offset:offset + limit]
    if cached:
        # 缓存只用来省扫描，不能拿它违反「只列此刻真实存在的文件」：切片内的逐条验真
        # （只验这一屏，最多 limit 条，不是全量）。
        items = [x for x in items if os.path.exists(x["path"])]
    return {"mode": "dir", "path": d["path"], "parent": parent, "crumbs": crumbs,
            "items": items, "total": total, "has_more": offset + limit < total,
            "offset": offset, "cached": cached,
            "roots": [str(r) for r in fs_edit.roots()]}


def recent_paths(limit: int = 10, q: str = "", want: str = "") -> list[dict]:
    """表单里「路径」字段的候选（R182）：最近拖进来的附件 + 文件库原件 + 工作区顶层文件。

    两条硬规则：
    1. **只列此刻真实存在的文件**——列出已删除/已搬走的路径，用户点进去就是 not_found；
    2. `want` 按用途筛（见 `_fits_want`）。选错类型等于白跑一趟。
    """
    limit = max(1, min(30, int(limit or 10)))
    q = (q or "").strip().lower()
    want = (want or "").strip().lower()

    def fits(p: str) -> bool:
        return _fits_want(p, want)

    out: list[dict] = []
    seen: set[str] = set()

    def add(path, label, kind, sub):
        p = str(path or "").strip()
        if not p or p in seen or not os.path.exists(p) or not os.path.isfile(p) or not fits(p):
            return
        seen.add(p)
        out.append({"path": p, "label": label or os.path.basename(p), "kind": kind, "sub": sub})

    try:
        ups = sorted((p for p in UPLOAD_DIR.glob("*/*") if p.is_file()),
                     key=lambda p: p.stat().st_mtime, reverse=True)
    except Exception:
        ups = []
    for p in ups:
        ext = p.suffix.lower()
        kind = "图片" if ext in _IMG_EXT else ("文档" if ext in _DOC_EXT else "附件")
        try:
            sub = "AI 上传 · " + _ago(p.stat().st_mtime)
        except Exception:
            sub = "AI 上传"
        add(p, p.name, kind, sub)
        if len(out) >= limit:
            break

    if len(out) < limit:
        with get_conn() as conn:
            rows = conn.execute(
                "SELECT title, original_path FROM files WHERE deleted_at IS NULL "
                "ORDER BY created_at DESC LIMIT 24").fetchall()
        for r in rows:
            add(r["original_path"], r["title"], "文件库", "文件库 · 原件")
            if len(out) >= limit:
                break

    if len(out) < limit:                      # 兜底：工作区根目录里现成的文本文件
        try:
            from app import fs_edit
            for root in fs_edit.roots()[:2]:
                try:
                    flat = sorted((p for p in Path(root).iterdir() if p.is_file()),
                                  key=lambda p: p.name.lower())
                except Exception:
                    continue
                for p in flat:
                    add(p, p.name, "工作区", "工作区 · " + str(root))
                    if len(out) >= limit:
                        break
                if len(out) >= limit:
                    break
        except Exception:
            pass

    if q:
        out = [x for x in out if q in (x["label"] + " " + x["path"]).lower()]
    return out[:limit]


def rename_session(session_id: int, title: str) -> dict:
    """改标题。空标题拒绝——侧栏里一排「新对话」等于没有侧栏。"""
    name = (title or "").strip()
    if not name:
        raise ValueError("title_required")
    with get_conn() as conn:
        cur = conn.execute("UPDATE ai_sessions SET title=?, updated_at=datetime('now') WHERE id=?",
                           (name[:60], session_id))
        if not cur.rowcount:
            raise KeyError("session_not_found")
        conn.commit()
        return dict(conn.execute("SELECT * FROM ai_sessions WHERE id=?", (session_id,)).fetchone())


def delete_session(session_id: int) -> dict:
    """删会话连同它的消息与动作记录（审计另有 ai_actions 之外的账，这里只清对话本身）。"""
    with get_conn() as conn:
        n = conn.execute("SELECT COUNT(*) AS c FROM ai_messages WHERE session_id=?", (session_id,)).fetchone()["c"]
        conn.execute("DELETE FROM ai_messages WHERE session_id=?", (session_id,))
        conn.execute("DELETE FROM ai_actions WHERE session_id=?", (session_id,))
        cur = conn.execute("DELETE FROM ai_sessions WHERE id=?", (session_id,))
        conn.commit()
    if not cur.rowcount:
        raise KeyError("session_not_found")
    return {"ok": True, "deleted": session_id, "messages": n}


def search_sessions(q: str = "", limit: int = 30) -> list[dict]:
    """按标题或消息正文找会话——用户记得的是「那次查算力的对话」，不是标题。"""
    kw = (q or "").strip()
    with get_conn() as conn:
        if not kw:
            return list_sessions(limit)
        like = "%" + kw + "%"
        rows = conn.execute(
            "SELECT s.*, (SELECT COUNT(*) FROM ai_messages m WHERE m.session_id=s.id) AS msgs "
            "FROM ai_sessions s WHERE s.title LIKE ? OR EXISTS ("
            "  SELECT 1 FROM ai_messages m2 WHERE m2.session_id=s.id AND m2.content LIKE ?) "
            "ORDER BY s.pinned DESC, s.updated_at DESC, s.id DESC LIMIT ?", (like, like, limit)).fetchall()
        return [dict(r) for r in rows]


def history(session_id: int, limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM ai_messages WHERE session_id=? ORDER BY id DESC LIMIT ?",
            (session_id, limit)).fetchall()]
    rows.reverse()
    for r in rows:
        r["meta"] = json.loads(r["meta_json"]) if r.get("meta_json") else None
        r.pop("meta_json", None)
    return rows


def add_user_message(session_id: int, text: str) -> dict:
    with get_conn() as conn:
        mid = conn.execute("INSERT INTO ai_messages(session_id, role, content) VALUES (?, 'user', ?)",
                           (session_id, text)).lastrowid
        row = conn.execute("SELECT title FROM ai_sessions WHERE id=?", (session_id,)).fetchone()
        if row and (row["title"] in ("", "新对话")):
            # 标题只取第一行、并且不要附件清单——侧栏里「看看这个附件 附件： -r38-...」没法看
            head = (text.split("\n\n附件：")[0].strip().splitlines() or [""])[0]
            conn.execute("UPDATE ai_sessions SET title=? WHERE id=?", (head[:24] or "新对话", session_id))
        conn.execute("UPDATE ai_sessions SET updated_at=datetime('now') WHERE id=?", (session_id,))
        conn.commit()
    # R199：用户这句话后台入长记忆（只在值得记的时候），不能等编码——单条约 0.4 s
    try:
        from app import long_memory as _LM
        _LM.ingest_async(session_id, text, "user")
    except Exception:
        pass
    return {"role": "user", "id": mid, "content": text}


def session_usage(session_id: int, ctx_limit: int | None = None) -> dict:
    """R63：这条会话吃了多少上下文。

    不用真分词器（本机没有，也不该为一行进度条装一个）：中文按 1 字≈0.7 token、
    ASCII 按 4 字符≈1 token 粗估，宁可高估一点——高估只会让人早点新开会话，
    低估会让人在超限那轮才发现答非所问。
    """
    with get_conn() as conn:
        rows = conn.execute("SELECT role, content FROM ai_messages WHERE session_id=?",
                            (session_id,)).fetchall()
    chars = 0
    est = 0.0
    for r in rows:
        c = r["content"] or ""
        chars += len(c)
        wide = sum(1 for ch in c if ord(ch) > 127)
        ascii_n = len(c) - wide
        est += wide * 0.7 + ascii_n / 4.0
    limit = int(ctx_limit or os.getenv("AI_CTX", "2048"))
    pct = round(min(1.0, est / limit), 3) if limit else 0.0
    return {"messages": len(rows), "chars": chars, "est_tokens": int(est),
            "ctx_limit": limit, "pct": pct,
            "level": "bad" if pct >= 0.95 else ("warn" if pct >= 0.8 else "ok")}


def export_session(session_id: int, fmt: str = "md") -> tuple[str, str, str]:
    """R63：把一条会话导成可带走的文本。返回 (正文, media_type, 建议文件名)。

    导出要能当交付物用，所以不只正文：工具调用、耗时、来源、用的哪个模型都写进去，
    别人拿到这份 Markdown 能复核「它凭什么这么答」。
    """
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM ai_sessions WHERE id=?", (session_id,)).fetchone()
    if not row:
        raise KeyError("session_not_found")
    s = dict(row)
    msgs = history(session_id, limit=1000)
    title = s.get("title") or "新对话"
    if fmt == "json":
        payload = {"session": s, "messages": msgs, "exported_at": _now_iso()}
        name = f"{_safe_name(title)}-{datetime.now():%Y%m%d}.json"
        return json.dumps(payload, ensure_ascii=False, indent=2), "application/json", name

    lines = [f"# {title}", ""]
    lines.append(f"- 会话 ID：{s['id']}")
    lines.append(f"- 创建 / 更新：{s.get('created_at')} / {s.get('updated_at')}")
    if (s.get("model") or "").strip():
        lines.append(f"- 本会话模型：{s['model']}")
    lines.append(f"- 导出时间：{_now_iso()}")
    lines.append("")
    for m in msgs:
        if m["role"] == "user":
            lines += ["## 我", "", (m["content"] or "").strip(), ""]
            continue
        meta = m.get("meta") or {}
        head = "## 助手"
        bits = []
        if meta.get("model"):
            bits.append(meta["model"])
        if meta.get("elapsed_ms") is not None:
            bits.append(f"{meta['elapsed_ms']} ms")
        if meta.get("degraded"):
            bits.append("降级为工具摘要")
        if bits:
            head += "（" + " · ".join(bits) + "）"
        lines += [head, "", (m["content"] or "").strip(), ""]
        for t in (meta.get("tools") or []):
            ok = "ok" if t.get("ok") else "失败"
            lines.append(f"> 工具 `{t.get('tool')}` · {ok} · {t.get('elapsed_ms')} ms")
            if t.get("text"):
                lines.append(f"> {str(t['text']).splitlines()[0][:200]}")
            lines.append("")
        for r in (meta.get("refs") or []):
            if r.get("kind") == "path":
                lines.append(f"> 来源：`{r.get('path')}`")
            elif r.get("kind") == "kb":
                lines.append(f"> 来源：`{r.get('title')}` 第 {r.get('chunk')} 块"
                             + (f"（{r['heading']}）" if r.get("heading") else ""))
        if meta.get("refs"):
            lines.append("")
    name = f"{_safe_name(title)}-{datetime.now():%Y%m%d}.md"
    return "\n".join(lines).rstrip() + "\n", "text/markdown; charset=utf-8", name


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _safe_name(title: str, cap: int = 40) -> str:
    s = re.sub(r"[\\/:*?\"<>|\r\n\t]+", "_", (title or "").strip()) or "对话"
    return s[:cap]


def actions(session_id: int, limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM ai_actions WHERE session_id=? ORDER BY id DESC LIMIT ?",
            (session_id, limit)).fetchall()]
    for r in rows:
        try:
            r["result"] = json.loads(r["result_json"]) if r.get("result_json") else None
        except Exception:
            r["result"] = None
        r.pop("result_json", None)
    return rows


def skills_catalog() -> list[dict]:
    return [{"name": s["name"], "desc": s["desc"], "params": s["params"], "icon": s["icon"],
             "side_effect": s["side_effect"]} for s in SKILLS.values()]
