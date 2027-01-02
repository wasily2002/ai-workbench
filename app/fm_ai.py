"""R249：让 AI 管文件 —— 「说一句，先出计划，确认才动」。

为什么不是「一句话直接执行」
------------------------------
文件操作的代价是非对称的：删错一个目录、覆盖一个文件，没有「撤销键」能让你满意。
所以这里的每一句话都先被解析成**一串具体步骤**（每条带绝对路径与后果），
前端把步骤列出来，用户点确认才真动。解析不出来就老实说「我没听懂，能这样说…」，
而不是猜一个动作去执行。

解析用**确定性规则**（正则 + 目录探路），不调大模型：文件路径这种精确的东西，
规则错了能复现、能改；模型错了只能重试。
"""
from __future__ import annotations

import re
from pathlib import Path

from app import files_manage as fm
from app import fs_edit
from app.fs_edit import FsError

def _home() -> str:
    return fm.roots()["home"]


def _find_one(name: str, scope: str = "") -> str | None:
    """把「这句里的名字」落到一个真实路径：先按原名/相对默认目录，再按名字搜（唯一命中才认）。"""
    name = _clean(name)
    if not name:
        return None
    for cand in (name, str(Path(scope) / name) if scope else ""):
        if not cand:
            continue
        try:
            return str(fs_edit.resolve(cand, must_exist=True))
        except FsError:
            continue
    try:
        hits = fm.search(scope=scope, q=name, limit=8)
    except FsError:
        return None
    exact = [h for h in hits["hits"] if h["name"] == name or h["name"] == name + Path(name).suffix]
    if len(exact) == 1:
        return exact[0]["path"]
    if len(hits["hits"]) == 1:
        return hits["hits"][0]["path"]
    return None


def _dir_of(text: str, default: str) -> str:
    """从「到 X / 去 X / 进 X」里取目标目录；**句子里没有这个标记就用默认目录**。"""
    m = re.search(r"(?:到|去|进|放进|放到|移进|移至)\s*(.+)$", text or "")
    if not m:
        return default
    t = _clean(m.group(1))
    if not t:
        return default
    hit = _find_one(t, default)
    if hit:
        p = Path(hit)
        if p.is_dir():
            return str(p)
    try:                       # 目标目录还不存在：允许「先建一个再放进去」
        cand = t if Path(t).is_absolute() else str(Path(default) / t)
        return str(fs_edit.resolve(cand, must_exist=False))
    except FsError:
        return default


def _dest(text: str, default: str) -> str:
    """「复制/移动」的落点：这段文字本身就是目录名（前面的「到/去/进」已被动词正则吃掉）。"""
    t = _clean(text)
    if not t:
        return default
    hit = _find_one(t, default)
    if hit and Path(hit).is_dir():
        return str(Path(hit))
    try:
        cand = t if Path(t).is_absolute() else str(Path(default) / t)
        return str(fs_edit.resolve(cand, must_exist=False))
    except FsError:
        return default


_VERB = re.compile(
    r"^(?:把|将|请|帮我|麻烦)?\s*(?P<name>.+?)\s*"
    r"(?P<verb>复制|拷贝|移动|挪|重命名|改名|更名为|改名为|改为|改成|删除|删掉|删了|移到回收站)\s*"
    r"(?:为|成|到|去|进)?\s*(?P<rest>.*)$")
_COPY = ("复制", "拷贝")
_MOVE = ("移动", "挪")
_RENAME = ("重命名", "改名", "更名为", "改名为", "改为", "改成")
_DEL = ("删除", "删掉", "删了", "移到回收站")


def _clean(s: str) -> str:
    return (s or "").strip().strip('"「」“”\'').strip()


def plan(text: str, scope: str = "") -> dict:
    """把一句中文变成可确认的计划。返回 {ok, steps, need, ask}。

    解析是**顺序**的：先认「把 A 动词 B」这种带宾语的句子（动词表在 `_VERB` 里，
    长动词放前面，避免「移动到」被当成「移动」），再认无宾语的「新建/整理/找/统计」。
    名字里如果刚好含动词字（比如「复制清单.xlsx」），会被切错——这时 `_find_one`
    找不到文件，会直接问你，而不会拿错文件去执行。
    """
    t = (text or "").strip()
    if not t:
        return {"ok": False, "ask": "说一句要做什么，例如「新建文件夹 图纸」或「把 报价.xlsx 复制到 归档」"}
    base = fs_edit.resolve(scope, must_exist=True) if (scope or "").strip() else Path(_home())
    base_s = str(base)

    m = _VERB.match(t)
    if m:
        name, verb, rest = _clean(m.group("name")), m.group("verb"), _clean(m.group("rest"))
        src = _find_one(name, base_s)
        if not src:
            return {"ok": False, "ask": f"没找到「{name}」。名字要写全，或者先搜一下它在哪。"}
        if verb in _COPY or verb in _MOVE:
            if not rest:
                return {"ok": False, "ask": f"「{name}」要{'复制' if verb in _COPY else '移动'}到哪里？"}
            dest = _dest(rest, base_s)
            act = "copy" if verb in _COPY else "move"
            return {"ok": True, "kind": act,
                    "steps": [{"action": act,
                               "label": ("复制" if act == "copy" else "移动")
                                        + f"「{Path(src).name}」到「{dest}」",
                               "args": {"sources": [src], "dest_dir": dest, "on_conflict": "rename"}}]}
        if verb in _RENAME:
            if not rest:
                return {"ok": False, "ask": f"「{name}」要改成什么名字？"}
            return {"ok": True, "kind": "rename",
                    "steps": [{"action": "rename",
                               "label": f"把「{Path(src).name}」改名为「{rest}」",
                               "args": {"path": src, "name": rest}}]}
        if verb in _DEL:
            return {"ok": True, "kind": "delete",
                    "steps": [{"action": "delete",
                               "label": f"把「{Path(src).name}」移进回收站（可还原）",
                               "args": {"paths": [src]}}]}

    # 新建文件夹
    m = re.match(r"^(?:新建|创建|建)\s*(?:一个|个)?\s*(?:文件夹|目录|子目录)?\s*[「“\"']?(.+?)[」”\"']?"
                 r"\s*(?:文件夹|目录)?\s*$", t)
    if m:
        name = _clean(m.group(1))
        parent = _dir_of(t, base_s)          # 有「到 X」就用 X，否则就在当前目录建
        return {"ok": True, "kind": "mkdir",
                "steps": [{"action": "mkdir",
                           "label": f"在「{Path(parent).name or parent}」里新建文件夹「{name}」",
                           "args": {"path": parent, "name": name}}]}

    # 按类型整理
    m = re.match(r"^(?:把|将)?\s*(.+?)\s*(?:按类型|按扩展名|按分类)?\s*整理(?:一下|下)?\s*$", t)
    if m:
        target = _find_one(_clean(m.group(1)), base_s) or base_s
        if not Path(target).is_dir():
            return {"ok": False, "ask": f"「{target}」不是目录。"}
        return _plan_organize(target)

    # 搜索
    m = re.match(r"^(?:找|搜|搜索|查找|找一下)\s*(?:一下)?\s*(.+?)\s*$", t)
    if m:
        q = _clean(m.group(1))
        return {"ok": True, "kind": "search", "search": {"scope": base_s, "q": q},
                "steps": [{"action": "search", "label": f"在「{base.name}」里找名字含「{q}」的条目",
                           "args": {"scope": base_s, "q": q}}]}

    # 占用统计
    if re.search(r"(占用|统计|多大|占多少|空间)", t):
        return {"ok": True, "kind": "stats", "stats": {"scope": base_s},
                "steps": [{"action": "stats", "label": f"统计「{base.name}」各类文件占用",
                           "args": {"scope": base_s}}]}

    return {"ok": False, "ask": "没听懂。能这样说：\n"
                              "· 新建文件夹 图纸\n"
                              "· 把 报价.xlsx 复制到 归档\n"
                              "· 把 旧版 移动到 归档/2026\n"
                              "· 把 旧版 删除\n"
                              "· 把 下载 按类型整理\n"
                              "· 找 报价\n"
                              "· 统计占用"}


def _plan_organize(target: str) -> dict:
    """按类型整理：只对**文件**分桶，目录不动；同名冲突自动加 (2)。"""
    listing = fm.list_dir(target, sort="name")
    groups: dict[str, list[str]] = {}
    for e in listing["entries"]:
        if e["dir"]:
            continue
        groups.setdefault(e["kind"], []).append(e["path"])
    steps = []
    for kind, paths in sorted(groups.items()):
        sub = str(Path(target) / kind)
        if not Path(sub).exists():
            steps.append({"action": "mkdir", "label": f"新建文件夹「{kind}」", "args": {"path": target, "name": kind}})
        steps.append({"action": "move",
                      "label": f"把 {len(paths)} 个{kind}移进「{kind}」",
                      "args": {"sources": paths, "dest_dir": sub, "on_conflict": "rename"}})
    if not steps:
        return {"ok": False, "ask": f"「{Path(target).name}」里没有可整理的文件（只有目录或空目录）。"}
    return {"ok": True, "kind": "organize", "target": target, "steps": steps,
            "note": "只动这个目录里的文件，子目录原地不动；重名自动加 (2)，不覆盖。"}


def execute(steps: list[dict], actor: str = "ai") -> dict:
    """真执行计划里的步骤（前端已在列表里让用户逐条看过）。"""
    results = []
    for st in steps or []:
        act = st.get("action")
        args = st.get("args") or {}
        try:
            if act == "mkdir":
                r = fm.mkdir(args.get("path") or "", args.get("name") or "", actor=actor)
            elif act == "rename":
                r = fm.rename(args.get("path") or "", args.get("name") or "", actor=actor)
            elif act == "copy":
                r = fm.copy_paths(args.get("sources") or [], args.get("dest_dir") or "",
                                  on_conflict=args.get("on_conflict") or "rename", actor=actor)
            elif act == "move":
                r = fm.move_paths(args.get("sources") or [], args.get("dest_dir") or "",
                                  on_conflict=args.get("on_conflict") or "rename", actor=actor)
            elif act == "delete":
                r = fm.delete_paths(args.get("paths") or [], actor=actor)
            else:
                r = {"ok": False, "error": f"不认识的步骤：{act}"}
        except FsError as e:
            r = {"ok": False, "error": e.message}
        except Exception as e:
            r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        r["action"] = act
        r["label"] = st.get("label") or ""
        results.append(r)
    ok = all(x.get("ok") for x in results) if results else False
    return {"ok": ok, "results": results}
