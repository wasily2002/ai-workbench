"""R193：技能外采 —— 工作台没有的能力，去 GitHub 上找现成项目，登记成可召回的技能卡。

## 为什么接在"缺口"上，而不是随便搜

工作台的 AI 每次听不懂一句话就进 `evolve_gaps`（R31/R33）。这些话里有一类是
**根本没有这种能力**（"帮我翻译这段""把这张图里的表读出来"），靠本地模型对着样本
扩写是补不出来的 —— 那只会造出更像样的错数据。所以缺口分成两条出路：
  · 有同义说法的 → 本地扩写（R32 的 slotify/expand）；
  · 能力本身缺的 → 外采：去 GitHub 找现成项目。

## 只做三件事（不替用户装、不替用户跑）

外部仓库不能"搜到就 pip install"，那是供应链风险：许可不明、维护停了、代码没人看过。
所以这条链路：
  ① 按缺口检索 GitHub，把候选连**打分依据**一起摆出来（星标/许可/最近推送/相关性）；
  ② 用户点"采纳"，登记成一张 `ext.github.<owner>.<name>` 技能卡 —— kind=info 时它只能
     被 AI 召回来说"我会这个，但要先配接口"，**不能执行任何外部代码**；
  ③ 只有用户自己填了 HTTP 调用模板（method/url/参数映射）并显式启用，才成为可执行技能。

## 检索限额

GitHub 未鉴权搜索 10 次/分钟。这里一次 mine 最多打 2 个检索词，词间隔 2 s；
带 `GITHUB_TOKEN` / `WB_GITHUB_TOKEN` 时走鉴权额度。
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from app.db import get_conn

logger = logging.getLogger("workbench.skill_mine")

GH_SEARCH = "https://api.github.com/search/repositories"
UA = "ai-workbench/0.5 (skill-mine)"

# 许可白名单：只把"可商用于闭源产品"的许可算作强信号。GPL 类不算差，但对工作台
# 这种要嵌进产品的形态有传染性风险，分数折半并如实写进 why。
LIC_GOOD = {"mit", "apache-2.0", "bsd-3-clause", "bsd-2-clause", "isc",
            "mpl-2.0", "unlicense", "0bsd", "cc0-1.0"}
LIC_COPYLEFT = {"gpl-3.0", "gpl-2.0", "agpl-3.0", "lgpl-3.0", "sspl-1.0"}


# ---------------------------------------------------------------- 缺口 → 检索词
# 缺口原话是中文（"帮我翻译这段"），GitHub 的检索对中文很不友好。这里是一张
# 手工对照表：只覆盖工作台真的会缺的那几类能力，命中不了就原样搜（至少能试）。
GAP_HINT = [
    (r"翻译|译文|译成|translate", "translation api"),
    (r"识别|ocr|文字|读图|看图|这张图|图里|图片|照片|截图", "ocr text recognition"),
    (r"搜索|联网|上网查|查资料|搜一下", "web search api"),
    (r"爬|抓取|采集|网页内容|正文提取", "web crawler scraper"),
    (r"语音|朗读|配音|tts|转写|字幕", "text to speech speech recognition"),
    (r"视频|剪辑|转码|封面帧", "video processing ffmpeg"),
    (r"表格|excel|报表|数据透视", "excel report generator"),
    (r"图表|可视化|画图|趋势图", "chart visualization"),
    (r"邮件|发信|邮箱|收件", "smtp imap email client"),
    (r"支付|收款|对账|发票", "payment sdk"),
    (r"地图|导航|定位|路线", "maps routing"),
    (r"天气|气温|降雨", "weather api"),
    (r"pdf|文档转换|word 转", "pdf converter"),
    (r"二维码|扫码|条码", "qrcode barcode"),
    (r"定时|提醒|闹钟|计划任务", "scheduler cron"),
    (r"日历|日程|会议", "calendar ics"),
    (r"加密|签名|密码|密钥", "crypto signature"),
    (r"图片生成|画一张|绘图|模型图", "image generation"),
    (r"建模|三维|3d|模型文件", "3d modeling gltf"),
]


def translate_gap(text: str) -> str:
    """缺口原话 → GitHub 检索词。"""
    t = (text or "").strip()
    for pat, q in GAP_HINT:
        if re.search(pat, t, re.I):
            return q
    return t[:60] if t else "ai agent tool"


def is_mapped(text: str) -> bool:
    """这条缺口有没有对上词表（对不上就只能原样搜中文，GitHub 基本搜不出东西）。"""
    t = (text or "").strip()
    return any(re.search(pat, t, re.I) for pat, _ in GAP_HINT)


# ---------------------------------------------------------------- HTTP
def _gh_json(url: str, timeout: int = 18):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/vnd.github+json"})
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("WB_GITHUB_TOKEN")
    if tok:
        req.add_header("Authorization", "Bearer " + tok)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")), None
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8")[:160]
        except Exception:
            pass
        return None, {"code": e.code, "body": body}
    except Exception as e:                                    # 断网 / DNS / 超时
        return None, {"code": 0, "body": str(e)[:160]}


# ---------------------------------------------------------------- 打分
def _days_since(iso: str) -> float:
    if not iso:
        return 9999.0
    try:
        d = datetime.strptime(iso[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - d).total_seconds() / 86400.0
    except Exception:
        return 9999.0


def score_item(it: dict, query: str) -> tuple[float, list[str], float]:
    """给一条 GitHub 搜索结果打分（0~1），同时产出人能读的"为什么"。"""
    name = (it.get("full_name") or "").lower()
    desc = (it.get("description") or "").lower()
    topics = [str(t).lower() for t in (it.get("topics") or [])]
    words = [w for w in re.split(r"[^a-z0-9]+", (query or "").lower()) if len(w) >= 3]

    rel = 0.0
    if words:
        # 按词边界匹配，不用裸子串：否则 "text" 会命中 "TikTok_Text..." 这类，
        # 把一堆不相干的项目顶到"相关 100%"。
        def hit(w: str) -> bool:
            p = re.compile(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])")
            return bool(p.search(name) or p.search(desc) or any(p.search(t) for t in topics))
        rel = len([w for w in words if hit(w)]) / len(words)

    stars = int(it.get("stargazers_count") or 0)
    s_star = min(1.0, math.log10(1 + stars) / 5.0)             # 1e5 星满分，让头部之间有区分

    days = _days_since(it.get("pushed_at") or "")
    if not it.get("pushed_at"):
        # 网页降级源拿不到更新时间。未知不等于"很久没动"，按中性 0.5 计，
        # 并把"未取到"写进 why —— 宁可分数偏低也不编造活跃度。
        s_fresh, fresh_txt = 0.5, "更新时间未取到"
    else:
        s_fresh = 1.0 if days <= 180 else (0.6 if days <= 365 else (0.2 if days <= 730 else 0.0))
        fresh_txt = "最近推送 %.0f 天前" % days

    lic = ((it.get("license") or {}) or {}).get("spdx_id") or ""
    lic_l = lic.lower()
    if lic_l in LIC_GOOD:
        s_lic = 1.0
    elif lic_l in LIC_COPYLEFT:
        s_lic = 0.45
    elif not lic_l or lic_l == "noassertion":
        s_lic = 0.35
    else:
        s_lic = 0.7

    s_clean = 0.0 if (it.get("fork") or it.get("archived") or it.get("disabled")) else 1.0

    score = 0.45 * rel + 0.20 * s_star + 0.15 * s_fresh + 0.10 * s_lic + 0.10 * s_clean

    why = ["相关 %.0f%%（检索词 %s）" % (rel * 100, "/".join(words) or "-"),
           "%d 星" % stars,
           fresh_txt,
           ("许可 " + lic) if lic else "许可未声明"]
    if it.get("fork"):
        why.append("是 fork")
    if it.get("archived"):
        why.append("已归档")
    return round(score, 3), why, round(rel, 3)


# ---------------------------------------------------------------- 检索 + 落库
def _upsert_cand(it: dict, query: str, gap: dict | None):
    score, why, rel = score_item(it, query)
    repo = it.get("full_name") or ""
    if not repo:
        return None
    # 相关度为 0 的搜索结果（检索词一个都没命中）就是噪声：让它落库，界面里就
    # 混进"相关 0%、许可未声明"的莫名其妙项目（实测混进过无关仓库）。
    if rel <= 0:
        return None
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    topics = it.get("topics") or []
    lic = ((it.get("license") or {}) or {}).get("spdx_id")
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO skill_cand(repo, source, query, gap_id, gap_text, title, summary, url, "
            "stars, license, pushed_at, topics_json, score, why_json, state, found_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'new',?,?) "
            "ON CONFLICT(repo) DO UPDATE SET "
            "  title=excluded.title, summary=excluded.summary, url=excluded.url, "
            "  stars=excluded.stars, license=excluded.license, pushed_at=excluded.pushed_at, "
            "  topics_json=excluded.topics_json, score=excluded.score, why_json=excluded.why_json, "
            "  query=excluded.query, gap_id=COALESCE(excluded.gap_id, skill_cand.gap_id), "
            "  gap_text=COALESCE(excluded.gap_text, skill_cand.gap_text), updated_at=excluded.updated_at",
            (repo, "github", query, (gap or {}).get("id"), (gap or {}).get("text"),
             it.get("name") or repo.split("/")[-1], (it.get("description") or "")[:400],
             it.get("html_url"), int(it.get("stargazers_count") or 0), lic,
             it.get("pushed_at"), json.dumps(topics, ensure_ascii=False), score,
             json.dumps(why, ensure_ascii=False), now, now))
        row = conn.execute("SELECT * FROM skill_cand WHERE repo=?", (repo,)).fetchone()
        conn.commit()
    return dict(row) if row else None


def open_gaps(limit: int = 8) -> list[dict]:
    # 缺口表里混着群聊的整段 prompt（多行、上百字）—— 那不是"用户想要什么能力"，
    # 拿来当检索词只会搜出一堆无关项目。这里只要一句话级别的真缺口。
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, text, n, triage, guess_tool FROM evolve_gaps "
            "WHERE status='open' AND length(text) <= 80 AND instr(text, char(10)) = 0 "
            "ORDER BY n DESC, id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        out.append({"id": r["id"], "text": r["text"], "n": r["n"],
                    "triage": r["triage"], "guess_tool": r["guess_tool"],
                    "query": translate_gap(r["text"]), "mapped": is_mapped(r["text"])})
    return out


def _gh_html(url: str, timeout: int = 35, tries: int = 2) -> str:
    """抓 GitHub 网页。这条链路会被运营商/反爬抖掉（实测偶发 read timeout、
    DNS 失败），所以给两次机会，别一次没中就整段失败。"""
    last = None
    for i in range(max(1, tries)):
        if i:
            time.sleep(1.5)
        req = urllib.request.Request(url, headers={
            "User-Agent": UA, "Accept": "text/html,application/xhtml+xml"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            last = e
    raise last if last else RuntimeError("gh_html_failed")


def _topic_slug(query: str) -> str:
    """'text to speech' → 'text-to-speech'：GitHub topic 页的地址形态。"""
    return re.sub(r"[^a-z0-9]+", "-", (query or "").lower()).strip("-")[:60]


def _digits(s: str) -> int:
    try:
        return int(re.sub(r"[^\d]", "", s or "") or 0)
    except Exception:
        return 0


def search_topics(query: str, k: int = 8) -> dict:
    """免鉴权网页源：GitHub 的 topic 聚合页。搜索 API 有 10 次/分钟的匿名额度，
    公网出口 IP 常被别人打满（实测 403 rate limit），这时退到这一路。

    能拿到 name / 描述 / 星标；拿不到许可与最近推送时间 —— 这两项在打分里按
    中性值计，并在 why 里如实标注，绝不猜。
    """
    slug = _topic_slug(query)
    if not slug:
        return {"ok": False, "error": "empty_query", "items": []}
    try:
        h = _gh_html("https://github.com/topics/" + slug)
    except Exception as e:
        return {"ok": False, "error": "topics_fail", "detail": str(e)[:160], "items": []}

    items, seen = [], set()
    for blk in re.findall(r"<article[^>]*>(.*?)</article>", h, re.S):
        m = re.search(r'href="/([\w.-]+/[\w.-]+)"', blk)
        if not m:
            continue
        full = m.group(1)
        if full in seen or full.count("/") != 1:
            continue
        seen.add(full)
        star_m = re.search(r'id="repo-stars-counter-star"[^>]*title="([\d,]+)"', blk)
        desc_m = re.search(r'<p class="[^"]*color-fg-muted[^"]*"[^>]*>\s*(.*?)\s*</p>', blk, re.S)
        desc = re.sub(r"<[^>]+>", "", desc_m.group(1)) if desc_m else ""
        desc = re.sub(r"\s+", " ", desc).strip()
        items.append({
            "full_name": full,
            "html_url": "https://github.com/" + full,
            "description": desc,
            "stargazers_count": _digits(star_m.group(1)) if star_m else 0,
            "pushed_at": None,
            "license": None,
            # 不把 topic slug 当 topics 回填：那等于把检索词塞回项目自己的标签里，
            # 相关性会一律算成 100%（实测 unsloth / OpenMontage 都被顶成"相关 100%"）。
            "topics": [],
            "fork": False,
            "archived": False,
        })
        if len(items) >= max(1, k):
            break
    if not items:
        return {"ok": False, "error": "topics_empty", "note": "topic %s 无项目" % slug, "items": []}
    items.sort(key=lambda x: x["stargazers_count"], reverse=True)
    return {"ok": True, "via": "topics", "topic": slug, "total": len(items), "items": items}


def search_github(query: str, k: int = 8, sort: str = "stars") -> dict:
    # GitHub 检索不认中文：拿中文原话去搜只会得到一堆无关项目。与其装作搜过，
    # 不如直接说清楚要英文词 —— 界面上也据此提示。
    if query and not re.search(r"[A-Za-z]{2,}", query):
        return {"ok": False, "error": "need_english_query", "items": [],
                "note": "「%s」不是英文检索词。GitHub 只认英文关键词，请在上面填一个（如 translation api / ocr / scheduler）。" % query[:30]}
    qs = urllib.parse.urlencode({"q": query, "sort": sort, "order": "desc", "per_page": max(1, min(30, k))})
    data, err = _gh_json(GH_SEARCH + "?" + qs)
    if err:
        # 403/429（额度被占）或网络不通时走网页源，尽量别让"找技能"整条断掉。
        alt = search_topics(query, k)
        if alt.get("ok"):
            alt["note"] = ("API 检索被限流（%s），已改用 GitHub topic 网页源；"
                           "许可以与更新时间未取到" % err.get("code"))
            alt["api_error"] = err
            return alt
        return {"ok": False, "error": "github_" + ("rate" if err.get("code") in (403, 429) else "fail"),
                "detail": err, "note": alt.get("note") or alt.get("error"), "items": []}
    return {"ok": True, "via": "api", "total": data.get("total_count"), "items": data.get("items") or []}



def mine(query: str | None = None, k: int = 8, gap_id: int | None = None,
         max_queries: int = 2) -> dict:
    """按一句话 / 按缺口检索，结果落进候选表。返回本次真的去搜了什么。"""
    plan: list[tuple] = []
    if query:
        plan.append((query.strip(), None))
    else:
        for g in open_gaps(limit=8):
            if gap_id and g.get("id") != gap_id:
                continue
            plan.append((g.get("query") or g.get("text"), g))
            if len(plan) >= max_queries:
                break
    if not plan:
        return {"ok": False, "error": "no_gap", "detail": "缺口清单是空的，直接给个关键词也行"}

    done, added, errs, notes = [], 0, [], []
    budget = float(os.environ.get("WB_MINE_BUDGET") or 45)     # 秒：整轮检索的时间上限
    t0 = time.time()
    for i, (q, g) in enumerate(plan):
        if i:
            if time.time() - t0 > budget:
                notes.append("时间预算到，后面 %d 条缺口这次没搜" % (len(plan) - i))
                break
            time.sleep(1.5)
        r = search_github(q, k=k)
        if not r.get("ok"):
            errs.append({"query": q, "error": r.get("error"), "detail": r.get("detail"),
                         "note": r.get("note")})
            continue
        if r.get("note"):
            notes.append(r["note"])
        n = 0
        for it in r["items"]:
            if _upsert_cand(it, q, g):
                n += 1
        added += n
        done.append({"query": q, "gap_id": (g or {}).get("id"), "via": r.get("via"),
                     "gap_text": (g or {}).get("text"), "total": r.get("total"), "saved": n})

    return {"ok": bool(done), "searched": done, "saved": added, "notes": notes,
            "errors": errs, "candidates": candidates(limit=k * max(1, len(plan)))}


# ---------------------------------------------------------------- 候选/采纳
def candidates(state: str = "new", limit: int = 40) -> list[dict]:
    with get_conn() as conn:
        if state == "all":
            rows = conn.execute("SELECT * FROM skill_cand ORDER BY score DESC LIMIT ?", (limit,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM skill_cand WHERE state=? ORDER BY score DESC LIMIT ?",
                                (state, limit)).fetchall()
    out = []
    for r in rows:
        out.append({"id": r["id"], "repo": r["repo"], "title": r["title"], "summary": r["summary"],
                    "url": r["url"], "stars": r["stars"], "license": r["license"],
                    "pushed_at": r["pushed_at"], "topics": json.loads(r["topics_json"] or "[]"),
                    "score": r["score"], "why": json.loads(r["why_json"] or "[]"),
                    "state": r["state"], "query": r["query"], "gap_id": r["gap_id"],
                    "gap_text": r["gap_text"], "found_at": r["found_at"]})
    return out


def _sid_of(repo: str) -> str:
    return "ext.github." + re.sub(r"[^a-z0-9]+", ".", (repo or "").lower()).strip(".")


def _zh_of(query: str, gap_text: str = "") -> str:
    """给外采技能配一串中文触发词。

    GitHub 上找到的技能名字、描述全是英文，而用户在工作台里说的是中文
    （"把这段读出来"），bigram 重叠为零 → 技能装进来却永远召回不到。
    这里把这件技能"当初是为了解决什么"翻回中文词：缺口原话 + 该检索词在
    GAP_HINT 里对应的那一串中文触发词（正则里的中文全部拆出来）。
    """
    zh = [gap_text or ""]
    # 检索词和 GAP_HINT 的目标词常常只部分相同（"text to speech" 对
    # "text to speech speech recognition"），按词交集取最贴近的一条。
    qw = set(re.split(r"[^a-z0-9]+", (query or "").lower())) - {""}
    best, bestn = None, 0
    for pat, q in GAP_HINT:
        n = len(qw & set(q.lower().split()))
        if n > bestn:
            bestn, best = n, pat
    if best:
        clean = re.sub(r"[\\^$.*+?()[\]{}]", " ", best)
        zh.extend(w for w in re.split(r"[|\s]+", clean) if w)
    # 同一检索词家族（"text to speech speech recognition" 拆开也认）
    for w in re.split(r"\s+", query or ""):
        if len(w) >= 3:
            zh.append(w)
    # 缺口原话整句拆不成词（中文没空格）：按 2 字滑窗切，滤掉虚词。
    # 这样"帮我把这段外语翻译成中文"能贡献 外语/翻译/译成/成中…，下次说
    # "把这段话译成英文"就能命中；而"这段/什么/一下"这类不算数。
    SHALLOW = {"这段", "这段", "什么", "一下", "可以", "帮我", "你能", "怎么",
               "为什", "么样", "是不", "不是", "这个", "那个", "我的", "你的"}
    grams = []
    for seg in re.findall(r"[\u4e00-\u9fa5]{2,}", gap_text or ""):
        for i in range(len(seg) - 1):
            g2 = seg[i:i + 2]
            if g2 not in SHALLOW:
                grams.append(g2)
    zh.extend(grams[:14])
    seen, words = set(), []
    for w in " ".join(zh).split():
        if w and w not in seen:
            seen.add(w)
            words.append(w)
    return " ".join(words)[:240]


def adopt(cand_id: int, kind: str = "info", spec: dict | None = None,
          enabled: int | None = None) -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM skill_cand WHERE id=?", (cand_id,)).fetchone()
        if not row:
            return {"ok": False, "error": "cand_not_found"}
        sid = _sid_of(row["repo"])
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        # 中文触发词随卡片一起落库：召回靠它，否则英文描述永远对不上中文提问
        spec = dict(spec or {})
        spec.setdefault("zh", _zh_of(row["query"] or "", row["gap_text"] or ""))
        # http 型默认不启用：模板是用户手填的，没核对过不能让它自动被 AI 调起来
        on = int(enabled) if enabled is not None else (1 if kind == "info" else 0)
        conn.execute(
            "INSERT INTO skill_ext(sid, cand_id, title, repo, url, kind, spec_json, enabled, "
            "adopted_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(sid) DO UPDATE SET kind=excluded.kind, spec_json=excluded.spec_json, "
            "  enabled=excluded.enabled, updated_at=excluded.updated_at",
            (sid, row["id"], row["title"], row["repo"], row["url"], kind,
             json.dumps(spec, ensure_ascii=False), on, now, now))
        conn.execute("UPDATE skill_cand SET state='adopted', updated_at=? WHERE id=?", (now, cand_id))
        conn.commit()
    ext_skill_map(force=True)
    return {"ok": True, "sid": sid, "kind": kind, "enabled": bool(on)}


def reject(cand_id: int) -> dict:
    with get_conn() as conn:
        conn.execute("UPDATE skill_cand SET state='rejected', "
                     "updated_at=datetime('now') WHERE id=?", (cand_id,))
        conn.commit()
    return {"ok": True, "id": cand_id}


def list_ext() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM skill_ext ORDER BY id DESC").fetchall()
    return [{"sid": r["sid"], "title": r["title"], "repo": r["repo"], "url": r["url"],
             "kind": r["kind"], "enabled": bool(r["enabled"]),
             "spec": json.loads(r["spec_json"] or "{}"),
             "adopted_at": r["adopted_at"]} for r in rows]


def set_ext(sid: str, enabled: bool | None = None, spec: dict | None = None,
            kind: str | None = None) -> dict:
    sets, vals = [], []
    if enabled is not None:
        sets.append("enabled=?"); vals.append(1 if enabled else 0)
    if spec is not None:
        # 合并而不是覆盖：spec 里还躺着中文触发词（zh），界面改接口时只该动
        # method/url/timeout，不该把召回词一起抹掉。
        with get_conn() as conn:
            row = conn.execute("SELECT spec_json FROM skill_ext WHERE sid=?", (sid,)).fetchone()
        merged = json.loads((row["spec_json"] if row else "{}") or "{}")
        merged.update(spec)
        sets.append("spec_json=?"); vals.append(json.dumps(merged, ensure_ascii=False))
    if kind:
        sets.append("kind=?"); vals.append(kind)
    if not sets:
        return {"ok": False, "error": "nothing_to_change"}
    vals.append(sid)
    with get_conn() as conn:
        conn.execute("UPDATE skill_ext SET " + ", ".join(sets) +
                     ", updated_at=datetime('now') WHERE sid=?", vals)
        conn.commit()
    ext_skill_map(force=True)
    return {"ok": True, "sid": sid}


def drop_ext(sid: str) -> dict:
    with get_conn() as conn:
        conn.execute("DELETE FROM skill_ext WHERE sid=?", (sid,))
        conn.commit()
    ext_skill_map(force=True)
    return {"ok": True, "sid": sid}


# ---------------------------------------------------------------- 进 AI 技能表
_EXT_CACHE: dict = {"at": 0.0, "map": {}}


def _run_ext(sid: str, args: dict) -> dict:
    """只有 kind=http 且 enabled 才会被调到这里。模板由用户填：{method,url,headers,args,timeout}。"""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM skill_ext WHERE sid=?", (sid,)).fetchone()
    if not row:
        return {"ok": False, "error": "ext_not_found"}
    if not int(row["enabled"]):
        return {"ok": False, "error": "ext_disabled"}
    if row["kind"] != "http":
        return {"ok": False, "error": "ext_needs_spec",
                "detail": "这个技能只做了能力登记（kind=info）。要真正调用，请在插件页填 HTTP 调用模板。"}
    spec = json.loads(row["spec_json"] or "{}")
    url, method = spec.get("url"), (spec.get("method") or "GET").upper()
    if not url or not re.match(r"^https?://", url):
        return {"ok": False, "error": "ext_bad_url"}
    amap = spec.get("args") or {}
    pairs = {k: args[k] for k in args} if args else {}
    if method == "GET":
        qs = urllib.parse.urlencode({(amap.get(k) or k): v for k, v in pairs.items()})
        url = url + ("&" if "?" in url else "?") + qs if qs else url
        req = urllib.request.Request(url, headers=dict(spec.get("headers") or {}, **{"User-Agent": UA}))
    else:
        body = json.dumps({(amap.get(k) or k): v for k, v in pairs.items()}, ensure_ascii=False).encode()
        req = urllib.request.Request(url, data=body, method=method,
                                     headers=dict(spec.get("headers") or {},
                                                  **{"User-Agent": UA, "Content-Type": "application/json"}))
    try:
        with urllib.request.urlopen(req, timeout=float(spec.get("timeout") or 15)) as r:
            raw = r.read(4000).decode("utf-8", "replace")
        return {"ok": True, "sid": sid, "status": r.status, "body": raw}
    except Exception as e:
        return {"ok": False, "error": "ext_call_failed", "detail": str(e)[:200]}


def ext_skill_map(force: bool = False) -> dict:
    """enabled 的 ext 技能 → ai_kernel 认识的技能卡（自带 run）。20 s 缓存，和 kw_hints 同款。"""
    if not force and time.time() - _EXT_CACHE["at"] < 20:
        return _EXT_CACHE["map"]
    out = {}
    try:
        with get_conn() as conn:
            rows = conn.execute("SELECT * FROM skill_ext WHERE enabled=1").fetchall()
    except Exception:
        rows = []
    for r in rows:
        sid = r["sid"]
        kind = r["kind"] or "info"
        spec = json.loads(r["spec_json"] or "{}")
        params = ", ".join(sorted((spec.get("args") or {}).keys())) if kind == "http" else ""
        desc = ("外采·" + (r["title"] or sid.split(".")[-1]) +
                ("（HTTP 接口，可直接调）" if kind == "http" else "（已登记能力，需先配接口）"))
        out[sid] = {"name": sid, "desc": desc, "params": params, "icon": "⇱",
                    "zh": spec.get("zh") or "",
                    "side_effect": bool(kind == "http" and (spec.get("method") or "GET").upper() != "GET"),
                    "ext": True, "run": (lambda sid=sid: (lambda args=None: _run_ext(sid, args or {})))()}
    _EXT_CACHE.update({"at": time.time(), "map": out})
    return out
