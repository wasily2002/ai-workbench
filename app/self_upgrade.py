# -*- coding: utf-8 -*-
"""R194：AI 的自我升级 —— 提案、确认、生效、回滚。

口径（和用户对齐过的那句话）：

    「也可以告诉他我需要对他升级，它也可以按照我的指令升级，这个事需要确认的」

所以这里没有"AI 自己悄悄改自己"这条路：任何改动都是

    对话里的一句指令 → try_parse() 解析成**结构化的提案** → 落 self_upgrade(proposed)
      → 页面上的提案卡 → 用户点「确认生效」 → apply() 落库 → 留下 version_id → 可回滚

四类可执行的改动（都真实改变行为，都能验证）：

    kw       "以后我说『出货』就是导出报表"        → 写进路由词表，下次这句直接命中技能
    persona  "说话再简短点，别用敬语"              → 拼进副驾的系统提示
    default  "以后读数默认 200 行"                 → 技能默认参数，用户没给就用它
    note     没解析出具体改动（"给自己加个导出功能"）→ 记为待办，回话要求说清改哪一项

为什么不做"AI 自己写代码改自己"：那需要模型稳定产出可执行补丁、还要有测试与回滚闸门。
在这个工作台上没有验证过的补丁闸门，自动写代码改自己的风险远大于收益（用户明确要求确认）。
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone

from app.db import get_conn

KINDS = ("kw", "persona", "default", "note")

# 技能名 → 中文（提案里给人看的，不要露出 files.search 这种 id）
_LABEL = {}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _conn():
    return get_conn()


# ---------------------------------------------------------------- 解析指令
# 只认明确的句式。宁可漏（当普通对话处理），不要错——把这句「以后我说 A 就是 B」
# 误判成别的动作，用户会觉得 AI 擅自改了自己的行为。
RE_KW = [
    re.compile(r"(?:^|[，。；、：:\s])以后我说\s*[「\"'“]?([^」\"'”，。]{1,14})[」\"'”]?\s*(?:就|等于|代表)\s*(?:是|做|执行|调用|用)?\s*([^\n，。]{1,40})"),
    re.compile(r"(?:^|[，。；、：:\s])记一下?[:：]\s*[「\"'“]?([^」\"'”，。]{1,14})[」\"'”]?\s*(?:=|→|->|就是)\s*([^\n，。]{1,40})"),
]
RE_PERSONA = [
    # 「说话再简短一点」「以后回话别用敬语」「回答要更短」——口语里跟在一堆可选助词后面，
    # 不能用固定的 更|别|少 列表卡住，否则「再简短」这种最常见说法会漏。
    re.compile(r"(?:以后|今后)?(?:你)?(?:说话|回复|回答|回话)(?:的时候|时)?\s*(?:要|请|再|更|别|不要|少|多|尽量|务必|必须)*[^\n。]{2,40}"),
    re.compile(r"^(?:记住|设定)[:：]?\s*(?:你的)?(?:人格|人设|性格|语气|风格)[:：]?\s*([^\n]{2,60})"),
]
RE_DEFAULT = [
    # 动词和对象分开抓：「以后读文件默认 lines=200」里「读」是判断属于哪个技能的关键线索，
    # 只抓「文件」的话会和「检索文件」撞车。
    re.compile(r"(?:^|[，。；、：:\s])以后\s*(读|看|列|查|执行|改|写|跑)?\s*([^\s，。]{0,12}?)默认(?:参数)?[:：]?\s*([a-zA-Z_]{2,20})\s*[=＝]\s*([^\n，。]{1,40})"),
    re.compile(r"(?:^|[，。；、：:\s])设置默认[:：]?\s*([a-zA-Z_.]{2,30})\s+([a-zA-Z_]{2,20})\s*[=＝]\s*([^\n，。]{1,40})"),
]
RE_UPGRADE_HINT = re.compile(r"升级|给自己加|帮你加|加个功能|加一个功能|学一个新技能|自我迭代|更新自己")

# 「我要给你升级：以后我说 X 就是 Y」——真正的内容在冒号后面。这句引子必须先剥掉，
# 否则整句会被当成一句笼统的「升级」，只剩一条待办。
RE_UP_PREFIX = re.compile(
    r"^(?:我?(?:要|想|需要|准备)?(?:给你|帮你|替你把|把你自己|对自己)?(?:做(?:个|一个)?(?:升级|迭代)|升级|迭代|自我迭代|进化)"
    r"|帮我(?:升级|迭代)|给你(?:自己)?(?:升级|迭代)|升级一下|升级|自我迭代|迭代一下)"
    r"\s*[:：，,。、]?\s*")


def _strip_prefix(t: str) -> str:
    for _ in range(3):
        t2 = RE_UP_PREFIX.sub("", t, count=1).strip()
        if t2 == t:
            break
        t = t2
    # 行尾的「…，这个要你确认」这类补白不影响解析，交给正则自然截断
    return t


def _grams(s: str) -> set:
    s = re.sub(r"[^\u4e00-\u9fff0-9a-zA-Z]", "", s or "").lower()
    if len(s) < 2:
        return {s} if s else set()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _tool_by_label(phrase: str, verb: str = "") -> tuple[str, float]:
    """按技能的名字+描述做中文二元组覆盖率匹配。

    为什么要有这一层：`ai_kernel.recall` 是给「整句话该走哪个技能」标定的，门槛偏高；
    而这里拿到的是「导出报表 / 读文件」这种**短语**，常在门槛下方。因为提案还要用户
    点确认才生效，提案阶段可以略宽一点，让模型先拟出来给人看。

    `verb` 是「读 / 看 / 写 / 查」这类动词：短语里的动词命中技能描述时额外加分——
    否则「读文件」会因为「文件」这个词同时出现在 workspace.overview 的描述里而绑错。
    """
    try:
        from app import ai_copilot
        sk = ai_copilot.SKILLS
    except Exception:
        return "", 0.0
    pg = _grams(phrase)
    if not pg:
        return "", 0.0
    best, bs = "", 0.0
    for name, s in sk.items():
        desc = s.get("desc") or ""
        dg = _grams(name.replace(".", "") + " " + desc)
        if not dg:
            continue
        sc = len(pg & dg) / float(len(pg))
        if verb and verb in desc:
            sc += 0.3
        if sc > bs:
            best, bs = name, sc
    return best, min(bs, 1.0)


LABEL_MIN = 0.4


def _tool_by_phrase(phrase: str, verb: str = "") -> tuple[str, float]:
    """把"导出报表 / 看文件 / 算力积分"这类说法对到一个真实技能上。

    先走 AI 内核的召回（它本来就知道「这句话该找哪个技能」）；召不回或分低时，
    再按技能描述做短语匹配。两者都不成就返回空——那就该说"没听懂要接到哪个技能"，不能乱绑。
    """
    try:
        from app import ai_kernel
        hits = ai_kernel.recall(phrase, k=3)
    except Exception:
        hits = []
    # 有明确动词时以动词为准：「读文件」的动词是「读」，只有 file.read / doc.read
    # 的描述里会写「读」。纯召回会被 workspace.overview 的「文件」抢走。
    if verb:
        t1, s1 = _tool_by_label(phrase, verb=verb)
        if t1 and s1 >= LABEL_MIN:
            return t1, s1
    if hits:
        best = hits[0]
        tool, score = best.get("tool") or "", float(best.get("score") or 0)
        if tool and score >= 0.6:
            return tool, score
    t2, s2 = _tool_by_label(phrase, verb=verb)
    if t2 and s2 >= LABEL_MIN:
        return t2, s2
    if hits:
        return hits[0].get("tool") or "", float(hits[0].get("score") or 0)
    return "", 0.0


def _skill_names() -> set:
    try:
        from app import ai_copilot
        return set(ai_copilot.SKILLS)
    except Exception:
        return set()


def _coerce(v):
    """「200」要变成 200 —— 技能参数是要直接喂给 int() 的，字符串会让它们炸。"""
    s = str(v).strip()
    if s.lower() in ("true", "yes", "on"):
        return True
    if s.lower() in ("false", "no", "off"):
        return False
    try:
        return int(s)
    except Exception:
        pass
    try:
        return float(s)
    except Exception:
        return s


def try_parse(text: str) -> dict | None:
    """一句话 → 提案（不落库）。返回 None 表示这不是一条升级指令。"""
    t = (text or "").strip()
    if not t or len(t) > 240:
        return None
    orig = t

    for rx in (RE_KW[0], RE_KW[1], RE_PERSONA[0], RE_PERSONA[1], RE_DEFAULT[0], RE_DEFAULT[1]):
        if rx.search(t):
            break
    else:
        t = _strip_prefix(t)

    for rx in RE_KW:
        m = rx.search(t)
        if m:
            word, target = m.group(1).strip(), m.group(2).strip()
            tool, score = _tool_by_phrase(target)
            if not tool or score < 0.4:
                return {"kind": "note", "title": "记住说法「%s」" % word,
                        "payload": {"word": word, "target": target, "tool": tool, "score": round(score, 2)},
                        "why": "我认不出「%s」对应哪个技能（最高分 %s 是 %s），先把说法记下来，"
                               "你告我接哪个技能我就绑上" % (target, round(score, 2), tool or "无")}
            return {"kind": "kw", "title": "「%s」→ %s" % (word, tool),
                    "payload": {"word": word, "tool": tool, "target": target},
                    "why": "以后你说到「%s」，我直接走 %s（当前对这句话的召回分 %.2f）" % (word, tool, score)}

    for rx in RE_PERSONA:
        m = rx.search(t)
        if m:
            text_val = _strip_prefix(t)
            return {"kind": "persona", "title": "调整说话方式",
                    "payload": {"text": text_val},
                    "why": "这条会拼进我的系统提示，之后每轮回复都按它来；不满意可以一键回滚"}

    m = RE_DEFAULT[0].search(t)
    if m:
        verb, hint, key, val = (m.group(1) or "").strip(), (m.group(2) or "").strip(), m.group(3), m.group(4).strip()
        target = verb + hint
        tool, score = _tool_by_phrase(target or key, verb=verb)
        if not tool:
            return {"kind": "note", "title": "记默认参数 %s=%s" % (key, val),
                    "payload": {"key": key, "value": val, "hint": target},
                    "why": "我不知道 %s 该属于哪个技能。说得具体点，比如「以后读文件默认 lines=200」" % (target or key)}
        return {"kind": "default", "title": "%s 默认 %s=%s" % (tool, key, val),
                "payload": {"tool": tool, "args": {key: _coerce(val)}},
                "why": "以后调 %s 时你没指定 %s，就用 %s（召回依据分 %.2f）" % (tool, key, val, score)}
    m = RE_DEFAULT[1].search(t)
    if m:
        tool, key, val = m.group(1), m.group(2), m.group(3).strip()
        if tool not in _skill_names():
            return {"kind": "note", "title": "记默认参数 %s %s=%s" % (tool, key, val),
                    "payload": {"tool": tool, "key": key, "value": val},
                    "why": "技能表里没有 %s，先记下来，你确认技能名后我再绑" % tool}
        return {"kind": "default", "title": "%s 默认 %s=%s" % (tool, key, val),
                "payload": {"tool": tool, "args": {key: _coerce(val)}},
                "why": "以后调 %s 时你没指定 %s，就用 %s" % (tool, key, val)}

    if RE_UPGRADE_HINT.search(orig):
        return {"kind": "note", "title": "升级待办：%s" % orig[:24],
                "payload": {"text": orig},
                "why": "这类话我还没法直接落成一处改动。能立刻生效的有三种，你说一种我马上拟提案："
                       "①「以后我说 X 就是 Y」把说法接到技能 ②「说话再简短点」改我的语气 "
                       "③「以后读数默认 200 行」改技能默认参数。要装新技能去插件页「从 GitHub 找技能」。"}
    return None


# ---------------------------------------------------------------- 落库
def propose(text: str, session_id: int | None = None) -> dict | None:
    p = try_parse(text)
    if not p:
        return None
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO self_upgrade(kind,title,payload_json,why,status,session_id,source_text,created_at) "
            "VALUES (?,?,?,?,'proposed',?,?,?)",
            (p["kind"], p["title"], json.dumps(p["payload"], ensure_ascii=False), p["why"],
             session_id, text, _now()))
        c.commit()
        row = c.execute("SELECT * FROM self_upgrade WHERE id=?", (cur.lastrowid,)).fetchone()
    return _row(row)


def _row(r) -> dict:
    return {"id": r["id"], "kind": r["kind"], "title": r["title"],
            "payload": json.loads(r["payload_json"] or "{}"), "why": r["why"],
            "status": r["status"], "version_id": r["version_id"],
            "prev_version_id": r["prev_version_id"],
            "source_text": r["source_text"], "created_at": r["created_at"],
            "applied_at": r["applied_at"]}


def get(item_id: int) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM self_upgrade WHERE id=?", (item_id,)).fetchone()
    return _row(r) if r else None


def listing(status: str = "", limit: int = 30) -> list[dict]:
    with _conn() as c:
        if status:
            rows = c.execute("SELECT * FROM self_upgrade WHERE status=? ORDER BY id DESC LIMIT ?",
                             (status, limit)).fetchall()
        else:
            rows = c.execute("SELECT * FROM self_upgrade ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_row(r) for r in rows]


# ---------------------------------------------------------------- 生效
def _apply_kw(payload: dict, item_id: int) -> dict:
    """把「说法 → 技能」写进路由词表：读当前 active 版本，加词，存成新版本。"""
    from app import ai_kernel
    word, tool = (payload.get("word") or "").strip(), (payload.get("tool") or "").strip()
    if not word or not tool:
        return {"ok": False, "error": "payload_incomplete"}
    if tool not in ai_kernel._skills():
        return {"ok": False, "error": "tool_not_found", "detail": "技能 %s 不在技能表里" % tool}
    with _conn() as c:
        cur = c.execute("SELECT * FROM ai_kernel_versions WHERE kind='router' AND active=1 "
                        "ORDER BY id DESC LIMIT 1").fetchone()
        body = json.loads(cur["body_json"]) if cur else {"few_shots": [], "kw_hints": {}}
        prev_id = cur["id"] if cur else 0
        hints = dict(body.get("kw_hints") or {})
        hints[word] = tool
        body["kw_hints"] = hints
        # 新版本沿用上版分数，note 标明来源是「自升级」，便于在版本列表里分辨
        c.execute("UPDATE ai_kernel_versions SET active=0 WHERE kind='router'")
        cc = c.execute("INSERT INTO ai_kernel_versions(kind,body_json,score,hit,total,active,note,created_at) "
                       "VALUES ('router',?,?,?,?,1,?,?)",
                       (json.dumps(body, ensure_ascii=False),
                        (cur["score"] if cur else 0), (cur["hit"] if cur else 0),
                        (cur["total"] if cur else 0), "自升级 #%d：%s → %s" % (item_id, word, tool), _now()))
        vid = cc.lastrowid
        c.commit()
    ai_kernel._HINT_CACHE.update({"at": 0.0, "map": {}})     # 让 recall 立刻读到新词
    return {"ok": True, "version_id": vid, "prev_version_id": prev_id, "word": word, "tool": tool}


def _set_setting(key: str, value: str) -> None:
    with _conn() as c:
        c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        c.commit()


def _get_setting(key: str, default: str = "") -> str:
    with _conn() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return (r["value"] if r else default) or default


def persona_text() -> str:
    return _get_setting("selfup.persona", "")


def default_args(tool: str) -> dict:
    try:
        m = json.loads(_get_setting("selfup.defaults", "{}") or "{}")
    except Exception:
        return {}
    if not isinstance(m, dict):
        return {}
    v = m.get(tool)
    return v if isinstance(v, dict) else {}


def apply(item_id: int, confirm: bool = False) -> dict:
    """确认生效。confirm 必须显式为真——这是用户那句「这个事需要确认的」的落点。"""
    if not confirm:
        return {"ok": False, "error": "need_confirm",
                "detail": "改的是我自己的行为，要你点确认才生效"}
    it = get(item_id)
    if not it:
        return {"ok": False, "error": "not_found"}
    if it["status"] == "applied":
        return {"ok": False, "error": "already_applied"}
    p = it["payload"]

    if it["kind"] == "kw":
        r = _apply_kw(p, item_id)
        if not r.get("ok"):
            return r
        vid, prev = r["version_id"], r["prev_version_id"]
        note = "词表加「%s → %s」，版本 %s（上一版 %s 可回滚）" % (p.get("word"), p.get("tool"), vid, prev)
    elif it["kind"] == "persona":
        _set_setting("selfup.persona", p.get("text") or "")
        vid, prev, note = 0, 0, "说话方式已更新"
    elif it["kind"] == "default":
        m = {}
        try:
            m = json.loads(_get_setting("selfup.defaults", "{}") or "{}")
        except Exception:
            m = {}
        tool = p.get("tool") or ""
        cur = dict(m.get(tool) or {})
        cur.update(p.get("args") or {})
        m[tool] = cur
        _set_setting("selfup.defaults", json.dumps(m, ensure_ascii=False))
        vid, prev, note = 0, 0, "%s 的默认参数已更新" % tool
    elif it["kind"] == "note":
        vid, prev, note = 0, 0, "已记为待办"
    else:
        return {"ok": False, "error": "bad_kind"}

    with _conn() as c:
        c.execute("UPDATE self_upgrade SET status='applied', version_id=?, prev_version_id=?, applied_at=? "
                  "WHERE id=?", (vid, prev, _now(), item_id))
        c.commit()
    return {"ok": True, "id": item_id, "kind": it["kind"], "note": note,
            "version_id": vid, "prev_version_id": prev}


def reject(item_id: int) -> dict:
    with _conn() as c:
        c.execute("UPDATE self_upgrade SET status='rejected' WHERE id=? AND status='proposed'", (item_id,))
        c.commit()
    return {"ok": True, "id": item_id}


def rollback(item_id: int) -> dict:
    """回滚一条已生效的改动。

    kw   → 把 router 切回上一版（版本还在，切回去即原样）；
    persona / default → 清掉对应设定。
    """
    it = get(item_id)
    if not it:
        return {"ok": False, "error": "not_found"}
    if it["status"] != "applied":
        return {"ok": False, "error": "not_applied"}
    if it["kind"] == "kw":
        prev = it.get("prev_version_id") or 0
        if not prev:
            return {"ok": False, "error": "no_prev_version", "detail": "这条是首次建词表，没有更早的版本可退"}
        with _conn() as c:
            r = c.execute("SELECT kind FROM ai_kernel_versions WHERE id=?", (prev,)).fetchone()
            if not r:
                return {"ok": False, "error": "prev_missing"}
            c.execute("UPDATE ai_kernel_versions SET active=0 WHERE kind='router'")
            c.execute("UPDATE ai_kernel_versions SET active=1 WHERE id=?", (prev,))
            c.commit()
        from app import ai_kernel
        ai_kernel._HINT_CACHE.update({"at": 0.0, "map": {}})
    elif it["kind"] == "persona":
        _set_setting("selfup.persona", "")
    elif it["kind"] == "default":
        tool = (it["payload"] or {}).get("tool") or ""
        m = {}
        try:
            m = json.loads(_get_setting("selfup.defaults", "{}") or "{}")
        except Exception:
            m = {}
        m.pop(tool, None)
        _set_setting("selfup.defaults", json.dumps(m, ensure_ascii=False))

    with _conn() as c:
        c.execute("UPDATE self_upgrade SET status='rolled_back' WHERE id=?", (item_id,))
        c.commit()
    return {"ok": True, "id": item_id, "status": "rolled_back"}


def summary() -> dict:
    """设置页/内核面板上的一行状态：几件提案在等确认、几件生效、当前人格。"""
    with _conn() as c:
        rows = c.execute("SELECT status, COUNT(*) n FROM self_upgrade GROUP BY status").fetchall()
    by = {r["status"]: r["n"] for r in rows}
    return {"proposed": by.get("proposed", 0), "applied": by.get("applied", 0),
            "rejected": by.get("rejected", 0), "rolled_back": by.get("rolled_back", 0),
            "persona": persona_text(),
            "defaults": json.loads(_get_setting("selfup.defaults", "{}") or "{}")}
