# -*- coding: utf-8 -*-
"""R198 界面自检：装第三方技能前的自绘确认窗（不是浏览器 confirm）。"""
import json
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
from wb_shot import wb_session       # noqa: E402
from app import skill_sandbox as S  # noqa: E402

BASE = "http://127.0.0.1:8013"
OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def fetch_one(repo):
    req = urllib.request.Request(BASE + "/api/skills/sandbox/fetch",
                                data=json.dumps({"repo": repo}).encode(),
                                headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode())


# 造一个「能装」的沙箱样本：有 SKILL.md + 能跑的入口，这样才点得到「装进技能库」
for p in list(S.BOX.glob("*")) if S.BOX.exists() else []:
    shutil.rmtree(p, ignore_errors=True)
good = S.BOX / "r198-good"
good.mkdir(parents=True, exist_ok=True)
(good / "SKILL.md").write_text("# r198 fixture\n\n加法工具，自测可跑。\n", encoding="utf-8")
(good / "main.py").write_text("def add(a, b):\n    return a + b\n\n"
                              "if __name__ == '__main__':\n    print('sum', add(2, 3))\n",
                              encoding="utf-8")
(good / "requirements.txt").write_text("", encoding="utf-8")
shutil.rmtree(S.STORE / "r198-good", ignore_errors=True)

with wb_session(width=1440, height=1000) as s:
    pg = s.page
    pg.goto(BASE + "/hud/plugins.html", wait_until="domcontentloaded")
    pg.wait_for_timeout(2200)

    # 复刻 boxCheck 的结论卡，但数据取自本地 fixture（不真下载）
    pg.evaluate("""async () => {
      const v = await (await fetch('/api/skills/sandbox/r198-good/verdict')).json();
      const out = document.getElementById('boxOut');
      const [txt, col] = VD[v.verdict];
      out.innerHTML = '<div style="border:1px solid var(--line);border-radius:10px;padding:10px">'
        + '<b>r198-good</b> → <b style="color:' + col + '">' + txt + '</b>'
        + '<div class="meta">' + (v.reasons||[]).join('<br>') + '</div>'
        + '<div class="btns" style="margin-top:8px">'
        + (v.verdict === 'usable' ? '<button class="primary" id="r198Promote">装进技能库</button>' : '')
        + '</div></div>';
      document.getElementById('r198Promote').onclick = () => promoteBox('r198-good', 0);
    }""")
    pg.wait_for_timeout(600)
    say(pg.locator("#r198Promote").count() == 1, "合格样本出现「装进技能库」按钮")

    # 点它：应该弹自绘窗，而不是直接发请求
    pg.click("#r198Promote")
    pg.wait_for_timeout(1200)
    say(pg.locator(".wbm .box").count() == 1, "点「装进技能库」先弹自绘确认窗")
    say(not (S.STORE / "r198-good").exists(), "弹窗还开着时没有真的装")
    body = pg.inner_text(".wbm .box")
    OUT.append("dialog: " + body.replace("\n", " | ")[:300])
    for k in ("装进技能库？", "体检结论", "落地位置", "D:\\ai-workbench\\skills", "警告"):
        say(k in body, "弹窗里写了「%s」" % k)
    s.shot("r198-a-confirm")

    # Esc 应该等于取消，且不留东西
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(700)
    say(pg.locator(".wbm .box").count() == 0, "Esc 关掉弹窗")
    say(not (S.STORE / "r198-good").exists(), "Esc 之后也没装")

    # 再点一次，走「确认装上」
    pg.evaluate("document.getElementById('r198Promote').click()")
    pg.wait_for_timeout(1000)
    pg.click(".wbm [data-a='yes']")
    done = False
    for _ in range(20):
        pg.wait_for_timeout(500)
        if (S.STORE / "r198-good" / "SKILL.md").exists():
            done = True
            break
    say(done, "确认后才真的落到 D 盘技能库", str(S.STORE / "r198-good"))
    say(pg.locator(".wbm .box").count() == 0, "确认后弹窗自动关")

# 收尾：把 fixture 清掉，别污染正式库
shutil.rmtree(S.STORE / "r198-good", ignore_errors=True)
shutil.rmtree(S.BOX / "r198-good", ignore_errors=True)
say(not (S.STORE / "r198-good").exists(), "测试样本已从正式库移除")

OUT.append("")
OUT.append("RESULT " + ("R198-UI-OK" if ok_all else "R198-UI-FAIL"))
print("\n".join(OUT))
