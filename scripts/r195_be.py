# -*- coding: utf-8 -*-
"""R195 后端自检：联网搜索 + 补丁闸门（不碰正式文件，最后把测试补丁全部丢弃/回滚）。"""
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
BASE = "http://127.0.0.1:8013"
OUT = []
ok_all = True


def say(flag, name, extra=""):
    global ok_all
    if not flag:
        ok_all = False
    OUT.append(("PASS" if flag else "FAIL") + "  " + name + ("  " + str(extra) if extra else ""))


def get(path, timeout=60):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


# ---- 1. 联网搜索 ----
se = get("/api/web/self-test")
say(bool(se.get("ok")), "web.self-test 有源可用", "source=%s" % se.get("source"))
r = get("/api/web/search?q=%E5%8C%97%E4%BA%AC%20%E6%95%85%E5%AE%AB&k=3")
items = r.get("items") or []
say(r.get("ok") is True and len(items) >= 2, "/api/web/search 返回结果",
    "n=%d src=%s %sms" % (len(items), r.get("source"), r.get("took_ms")))
say(any("故宫" in (i.get("title", "") + i.get("snippet", "")) for i in items),
    "结果与查询相关（含「故宫」）", " | ".join(i["title"][:14] for i in items[:2]))
fp = get("/api/web/fetch?url=" + urllib.parse.quote(items[0]["url"], safe=""))
say(fp.get("ok") is True and (fp.get("chars") or 0) > 200, "抓原网页正文可读",
    "chars=%s title=%s" % (fp.get("chars"), (fp.get("title") or "")[:20]))
bad = get("/api/web/fetch?url=http%3A%2F%2F127.0.0.1%3A8013%2Fapi%2Fhealth")
say(bad.get("ok") is False, "内网地址被拒", bad.get("error"))

# ---- 2. 补丁闸门：入口拒绝的三类 ----
p = post("/api/selfpatch/propose", {"edits": [
    {"path": "app/web_search.py", "find": "MIN_none_placeholder", "replace": "x"}]})
say(p.get("ok") is False and p.get("error") == "find_not_found", "原文不存在 → 拒", p.get("error"))
p = post("/api/selfpatch/propose", {"edits": [
    {"path": "app/migrations/105_self_upgrade.sql", "find": "CREATE TABLE", "replace": "X"}]})
say(p.get("ok") is False, "改数据库迁移 → 拒", p.get("error"))
p = post("/api/selfpatch/propose", {"edits": [
    {"path": "../evil.py", "find": "aaaaaa", "replace": "b"}]})
say(p.get("ok") is False, "越界路径 → 拒", p.get("error"))
p = post("/api/selfpatch/propose", {"edits": [
    {"path": "app/web_search.py", "find": "if ", "replace": "when "}]})
say(p.get("ok") is False and p.get("error") in ("bad_edits", "find_not_unique"),
    "片段太短/多处命中 → 拒", p.get("error"))

# ---- 3. 补丁闸门：一条真的能改的（改完立刻回滚）----
target = "app/web_search.py"
sample = "CACHE_TTL = 120.0"
txt = (ROOT / target).read_text(encoding="utf-8")
say(txt.count(sample) == 1, "样本原文在文件里唯一命中", sample)
good = post("/api/selfpatch/propose", {"edits": [
    {"path": target, "find": sample, "replace": "CACHE_TTL = 120.0   # r195 gate probe"}],
    "why": "R195 闸门自检"})
say(good.get("ok") is True, "构造一条合法补丁", "#%s" % (good.get("patch") or {}).get("id"))
pid = (good.get("patch") or {}).get("id")
if pid:
    v = post("/api/selfpatch/%d/verify" % pid, {})
    say(v.get("ok") is True, "副本上验证通过", "items=%d" % len(v.get("items") or []))
    a0 = post("/api/selfpatch/%d/apply" % pid, {"confirm": False})
    say(a0.get("ok") is False and a0.get("error") == "need_confirm", "不点确认 → 不落盘")
    a = post("/api/selfpatch/%d/apply" % pid, {"confirm": True})
    say(a.get("ok") is True, "确认后写入并编译通过", a.get("files"))
    say((ROOT / target).read_text(encoding="utf-8").count("r195 gate probe") == 1, "文件确实变了")
    rb = post("/api/selfpatch/%d/rollback" % pid, {})
    say(rb.get("ok") is True, "回滚成功", rb.get("files"))
    say((ROOT / target).read_text(encoding="utf-8").count("r195 gate probe") == 0, "回滚后原样恢复")

# ---- 4. 语法错的新文必须被拦 ----
orig = 'CACHE_TTL = 120.0'
syntax_bad = post("/api/selfpatch/propose", {"edits": [
    {"path": target, "find": orig, "replace": "CACHE_TTL = ((( 120.0"}]})
if syntax_bad.get("ok") is True:
    pid2 = (syntax_bad.get("patch") or {}).get("id")
    v2 = post("/api/selfpatch/%d/verify" % pid2, {})
    say(v2.get("ok") is False, "语法错的新文被验证拦下",
        ((v2.get("items") or [{}])[0]).get("detail", "")[:70])
    post("/api/selfpatch/%d/reject" % pid2, {})
else:
    say(False, "语法错样本连提案都没进来", syntax_bad.get("error"))

# ---- 5. 对话侧的识别 ----
from app import ai_copilot as ac
calls = ac.plan("帮我上网查一下 2026 年诺贝尔文学奖")
say(any(c["tool"] == "web.search" for c in calls), "plan() 识别「上网查」→ web.search",
    ",".join(c["tool"] for c in calls))
calls2 = ac.plan(r"查一下 D:\wbshots\r195.txt")
say(not any(c["tool"] == "web.search" for c in calls2), "带盘符的「查一下」不误判为上网",
    ",".join(c["tool"] for c in calls2))
from app import self_patch
pp = self_patch.try_parse('打个补丁：app/web_search.py 把「CACHE_TTL = 120.0」换成「CACHE_TTL = 120.0」')
say(bool(pp and pp.get("kind") == "patch"), "对话里认出补丁指令",
    "%s / %s" % ((pp or {}).get("path"), (pp or {}).get("find")))

# ---- 收尾：清掉自检留下的补丁记录（只清本次样本）----
s = get("/api/selfpatch/summary")
OUT.append("summary " + json.dumps(s, ensure_ascii=False))
OUT.append("")
OUT.append("RESULT " + ("R195-BE-OK" if ok_all else "R195-BE-FAIL"))
print("\n".join(OUT))
