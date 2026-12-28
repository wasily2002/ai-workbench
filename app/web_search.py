# -*- coding: utf-8 -*-
"""R195：真联网搜索（输入框的「联网」开关 / web.search 技能）。

为什么不接一个「搜索 API」：这台机器没有任何搜索引擎的 key，也不该为了一个开关去申请账号。
所以走**公共搜索结果页**：先 Bing（cn.bing.com，国内可达、页面结构稳定），不成就退 360。

三条纪律（前两轮吃过亏）：
1. **不假装成功**：任何一个源都失败时，返回 `ok: False` + 每个源的真实失败原因，
   界面上就是「搜不了，原因是…」。绝不编造几条结果是搜索出来的。
2. **不编摘要**：摘要只从结果页里配对；配不上就留空，不拿标题硬凑。
3. **不越界**：只抓 http/https 公网页面，拒绝 localhost / 内网段 / file://，
   防止「联网」被当成读本机的后门。
"""
from __future__ import annotations

import re
import time
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
           "Accept": "text/html,application/xhtml+xml"}

_CACHE: dict[tuple, tuple] = {}          # (kind, key) -> (ts, value)
CACHE_TTL = 120.0


def _cache_get(kind: str, key: str):
    v = _CACHE.get((kind, key))
    if not v:
        return None
    ts, val = v
    if time.time() - ts > CACHE_TTL:
        _CACHE.pop((kind, key), None)
        return None
    return val


def _cache_put(kind: str, key: str, val):
    _CACHE[(kind, key)] = (time.time(), val)
    if len(_CACHE) > 200:
        for k in list(_CACHE)[:80]:
            _CACHE.pop(k, None)


def _get(url: str, timeout: float = 15.0) -> tuple[bool, str, str]:
    """返回 (ok, html_text, err)。所有网络问题都在这里变成一句人话。"""
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        for enc in ("utf-8", "gb18030"):
            try:
                return True, raw.decode(enc), ""
            except UnicodeDecodeError:
                continue
        return True, raw.decode("utf-8", "replace"), ""
    except urllib.error.HTTPError as e:
        return False, "", "HTTP %s" % e.code
    except urllib.error.URLError as e:
        return False, "", "连不上：%s" % (getattr(e, "reason", e),)
    except Exception as e:
        return False, "", "%s: %s" % (type(e).__name__, e)


_TAG = re.compile(r"<[^>]+>")


def _text(html: str) -> str:
    s = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", html or "", flags=re.I)
    s = _TAG.sub(" ", s)
    s = (s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<")
          .replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'"))
    # R195：Bing 摘要里混着 &ensp; / &#0183; 这类实体，不解就是「2026年12月2日&ensp;&#0183;」
    try:
        import html as _html
        s = _html.unescape(s)
    except Exception:
        pass
    return re.sub(r"\s+", " ", s).strip()


# ------------------------------------------------------------------ 搜索源
BLOCK_BING = re.compile(r'<li class="b_algo"[^>]*>([\s\S]*?)(?=<li class="b_algo"|</ol>)', re.I)
A_BING = re.compile(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>', re.I)
P_BING = re.compile(r'<p[^>]*>([\s\S]*?)</p>', re.I)


def _clean_bing_url(u: str) -> str:
    """Bing 会把结果包成 cn.bing.com/ck/a?...&u=a1<base64/带前缀的地址>，能解就解。"""
    if "bing.com/ck/a" not in u:
        return u
    q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
    raw = (q.get("u") or [""])[0]
    if raw.startswith("a1"):
        raw = raw[2:]
    try:
        import base64
        pad = "=" * (-len(raw) % 4)
        return base64.urlsafe_b64decode(raw + pad).decode("utf-8", "replace") or u
    except Exception:
        return u


def search_bing(q: str, k: int = 5) -> dict:
    url = "https://cn.bing.com/search?" + urllib.parse.urlencode({"q": q, "setlang": "zh-CN", "ensearch": "0"})
    ok, html, err = _get(url)
    if not ok:
        return {"ok": False, "source": "bing", "error": err}
    items = []
    for blk in BLOCK_BING.findall(html)[:k * 2]:
        m = A_BING.search(blk)
        if not m:
            continue
        href = _clean_bing_url(m.group(1))
        title = _text(m.group(2))
        if not title or not href.startswith("http"):
            continue
        p = P_BING.search(blk)
        snip = _text(p.group(1))[:260] if p else ""
        items.append({"title": title, "url": href, "snippet": snip})
        if len(items) >= k:
            break
    if not items:
        return {"ok": False, "source": "bing", "error": "页面里没解析出结果（可能被反爬换了版式）"}
    return {"ok": True, "source": "bing", "items": items}


BLOCK_360 = re.compile(r'<li class="res-list[^"]*"[^>]*>([\s\S]*?)</li>', re.I)
A_360 = re.compile(r'<a[^>]+href="(https?://[^"]+)"[^>]*>([\s\S]*?)</a>', re.I)


def search_360(q: str, k: int = 5) -> dict:
    url = "https://www.so.com/s?" + urllib.parse.urlencode({"q": q})
    ok, html, err = _get(url)
    if not ok:
        return {"ok": False, "source": "360", "error": err}
    items, seen = [], set()
    for blk in BLOCK_360.findall(html):
        m = A_360.search(blk)
        if not m:
            continue
        href, title = m.group(1), _text(m.group(2))
        if not title or href in seen or "so.com" in href:
            continue
        seen.add(href)
        p = P_BING.search(blk)
        items.append({"title": title, "url": href,
                      "snippet": (_text(p.group(1))[:260] if p else "")})
        if len(items) >= k:
            break
    if not items:
        return {"ok": False, "source": "360", "error": "页面里没解析出结果"}
    return {"ok": True, "source": "360", "items": items}


# 「帮我/搜一下/网上查查/联网查…」这类外壳词，不进检索词，否则结果全是「帮我」
_LEAD = re.compile(r"^(?:请|麻烦|帮我|帮忙|给我|你)?\s*(?:上网|联网|网上|在网上)?\s*"
                   r"(?:搜一下|搜搜|搜|查一下|查查|查询|查|检索|找一下|找找|看看|看一下)\s*")


def clean_query(text: str, limit: int = 120) -> str:
    q = (text or "").strip()
    q = _LEAD.sub("", q)
    q = re.sub(r"^(?:一下|下|关于|有关)[:：，,\s]*", "", q)
    q = re.sub(r"[？?！!。，,\s]+$", "", q)
    return q[:limit].strip()


def search(q: str, k: int = 5) -> dict:
    """主入口。按 bing → 360 依次尝试，全失败就如实说失败。"""
    q = (q or "").strip()
    if not q:
        return {"ok": False, "error": "empty_query", "detail": "要搜什么？给我一句话。"}
    hit = _cache_get("search", q + "|" + str(k))
    if hit:
        return {**hit, "cached": True}
    t0 = time.time()
    tries = []
    for fn in (search_bing, search_360):
        r = fn(q, k)
        tries.append({"source": r.get("source"), "ok": r.get("ok"), "error": r.get("error")})
        if r.get("ok"):
            out = {**r, "query": q, "took_ms": int((time.time() - t0) * 1000), "tries": tries}
            _cache_put("search", q + "|" + str(k), out)
            return out
    return {"ok": False, "query": q, "error": "all_sources_failed", "tries": tries,
            "detail": "；".join("%s：%s" % (t["source"], t["error"]) for t in tries),
            "took_ms": int((time.time() - t0) * 1000)}


# ------------------------------------------------------------------ 打开网页
PRIVATE_HOST = re.compile(
    r"^(?:localhost|127\.|0\.0\.0\.0|10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.|169\.254\.|\[?::1\]?$)", re.I)


def fetch_page(url: str, limit: int = 4000) -> dict:
    """抓一个公网页面的正文（去标签），给「联网读一下这个链接」。"""
    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        return {"ok": False, "error": "bad_scheme", "detail": "只接受 http/https 的网址。"}
    host = urllib.parse.urlparse(url).hostname or ""
    if PRIVATE_HOST.search(host) or host in ("", "localhost"):
        return {"ok": False, "error": "private_host",
                "detail": "这是本机/内网地址，联网读网页不碰内网。"}
    hit = _cache_get("page", url)
    if hit:
        return {**hit, "cached": True}
    ok, html, err = _get(url, timeout=20.0)
    if not ok:
        return {"ok": False, "error": "fetch_failed", "detail": err}
    title = ""
    mt = re.search(r"<title[^>]*>([\s\S]*?)</title>", html, re.I)
    if mt:
        title = _text(mt.group(1))[:120]
    body = _text(html)
    out = {"ok": True, "url": url, "title": title, "chars": len(body),
           "text": body[:limit], "truncated": len(body) > limit}
    _cache_put("page", url, out)
    return out


def render(r: dict, k: int = 5) -> str:
    """把搜索结果变成给模型/给人看的一段话。失败也照实写。"""
    if not r.get("ok"):
        return ("搜索没成功：" + (r.get("detail") or r.get("error") or "未知原因")
                + "。这不是「没搜到」，是搜索源不可用。")
    head = "（%s 搜「%s」，%s ms）" % (r.get("source"), r.get("query"), r.get("took_ms"))
    lines = [head]
    for i, it in enumerate(r.get("items") or [], 1):
        lines.append("%d. %s\n   %s\n   %s" % (i, it["title"], it["url"], it.get("snippet") or "（无摘要）"))
    return "\n".join(lines)
