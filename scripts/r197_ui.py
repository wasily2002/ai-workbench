# -*- coding: utf-8 -*-
"""R197 UI 自检：插件页「自动挑技能 → 沙箱实测 → 通过才装」闭环。

真会联网下载（codeload），所以只跑一个真实仓库 + 一条干跑；
跑完把沙箱里的东西删掉，别留在 C 盘。
"""
import json
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from wb_shot import wb_session       # noqa: E402

BASE = "http://127.0.0.1:8013"
SHOT = ROOT / "docs/screenshots"
BOX = Path.home() / ".ai-workbench" / "sandbox" / "skills"
STORE = Path.home() / ".ai-workbench" / "skills"
OUT, ok_all = [], True


def say(flag, name, extra=""):
    global ok_all
    if not flag:
        ok_all = False
    OUT.append(("PASS" if flag else "FAIL") + "  " + name + ("  " + str(extra) if extra else ""))


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode("utf-8"))


# 跑前清掉会挡住断言的旧状态
for d in (BOX, ):
    for p in list(d.glob("*")) if d.exists() else []:
        shutil.rmtree(p, ignore_errors=True)

with wb_session(width=1440, height=1000) as s:
    pg = s.page
    pg.goto(BASE + "/hud/plugins.html", wait_until="domcontentloaded")
    pg.wait_for_timeout(2000)

    # ---- 1. 界面有这块东西 ----
    say(pg.locator("#autoNeed").count() == 1, "插件页有「缺什么能力」输入框")
    say(pg.locator("text=沙箱实测").count() >= 1, "有沙箱实测说明")
    say(pg.locator("text=只有 usable 才能「装进技能库」").count() >= 1, "说明里讲清了准入条件")
    pg.locator("#mineCard").scroll_into_view_if_needed()
    pg.wait_for_timeout(500)
    s.shot("r197-a-sandbox-ui")

    # ---- 2. 空输入不该发请求 ----
    pg.click("text=先体检（不装）")
    pg.wait_for_timeout(800)
    say("先说缺什么能力" in (pg.inner_text("#toast") or ""), "空输入被拦住，不发请求")

    # ---- 3. 真实跑一次自动挑（干跑，不装）----
    pg.fill("#autoNeed", "read text from pdf file")
    pg.click("text=先体检（不装）")
    done = False
    for _ in range(90):
        pg.wait_for_timeout(1000)
        t = pg.inner_text("#autoOut") or ""
        if ("没找到能用的" in t) or ("体检通过" in t) or ("失败" in t):
            done = True
            break
    say(done, "干跑有了结论（不是一直转圈）")
    res = pg.inner_text("#autoOut")
    OUT.append("autoOut: " + res.replace("\n", " | ")[:400])
    say(("没找到能用的" in res) or ("体检通过" in res), "结论只有「找到/没找到」两种，不含糊")
    say("试过" in res or "·" in res or "要点成功装上去" in res, "给了逐步证据")
    pg.locator("#autoOut").scroll_into_view_if_needed()
    pg.wait_for_timeout(400)
    s.shot("r197-b-auto-dryrun")

    # ---- 4. 单仓库体检：一条 reject 路径（这个仓库没有 py 也没有 SKILL.md）----
    f = post("/api/skills/sandbox/fetch", {"repo": "ManojKumarPatnaik/Major-project-list"})
    say(f.get("ok") is True, "能下到沙箱", "%s 个文件 / %.2f MB" % (f.get("files"), (f.get("bytes") or 0) / 1048576))
    v = json.loads(urllib.request.urlopen(
        BASE + "/api/skills/sandbox/%s/verdict" % f["slug"], timeout=120).read().decode())
    say(v.get("verdict") == "reject", "这种仓库被判 reject", v.get("verdict"))
    say(any("SKILL.md" in r for r in (v.get("reasons") or [])), "理由说清为什么")
    OUT.append("verdict reasons: " + " ; ".join(v.get("reasons") or [])[:220])

    # ---- 5. 不合格的 promote 必须被拒 ----
    p2 = post("/api/skills/sandbox/%s/promote" % f["slug"], {"confirm": True})
    say(p2.get("ok") is False, "不合格的 promote 被拒", p2.get("error"))
    say(not (STORE / f["slug"]).exists(), "正式技能库里没多出东西")

    # ---- 6. 候选卡上的「体检」按钮在 ----
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_timeout(2200)
    n = pg.locator("#candList button:has-text('体检')").count()
    OUT.append("candList 体检按钮数: %s" % n)
    say(n >= 1, "候选卡带「体检」按钮（能直接点着试）")
    if n:
        pg.locator("#candList button:has-text('体检')").first.scroll_into_view_if_needed()
        pg.wait_for_timeout(300)
        s.shot("r197-c-cand-check")

# 清沙箱，别占 C 盘
for p in list(BOX.glob("*")) if BOX.exists() else []:
    shutil.rmtree(p, ignore_errors=True)
left = [p.name for p in BOX.glob("*")] if BOX.exists() else []
say(not left, "跑完清空了沙箱", left)
free = shutil.disk_usage("C:\\").free / 1073741824
OUT.append("C: free %.2f GB" % free)
say(free > 0.3, "C 盘还剩得住", "%.2f GB" % free)

OUT.append("")
OUT.append("RESULT " + ("R197-UI-OK" if ok_all else "R197-UI-FAIL"))
print("\n".join(OUT))
