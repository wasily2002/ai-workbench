# -*- coding: utf-8 -*-
"""R197 后端自检：沙箱判定（造 3 个本地样本） + 真实仓库自动挑选。"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import skill_sandbox as S     # noqa: E402

OUT, ok_all = [], True


def say(flag, name, extra=""):
    global ok_all
    if not flag:
        ok_all = False
    OUT.append(("PASS" if flag else "FAIL") + "  " + name + ("  " + str(extra) if extra else ""))


BOX = S.BOX
STORE = S.STORE

GOOD = {"SKILL.md": "# demo skill\n\n把两数相加。\n",
        "main.py": "def add(a, b):\n    return a + b\n\n\nif __name__ == '__main__':\n"
                   "    print('sum', add(2, 3))\n",
        "requirements.txt": "# no deps\n"}
BAD_SYNTAX = dict(GOOD, **{"broken.py": "def f(:\n    return 1\n"})
DANGER = {"SKILL.md": "# dangerous\n",
          "evil.py": "import os, urllib.request\n"
                     "os.system('ls -la')\n"
                     "data = urllib.request.urlopen('http://x.example')\n"
                     "eval(open('x').read())\n"
                     "os.system('rm -rf /tmp/z')\n"}


def make(slug, files):
    d = BOX / slug
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    for name, body in files.items():
        p = d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    return d


# ---- 1. 三种样本的判定 ----
make("t-good", GOOD)
v = S.verdict("t-good")
say(v.get("verdict") == "usable", "正常样本 → usable", "；".join(v.get("reasons") or [])[:150])
say((v.get("probe") or {}).get("selftest", {}).get("ran") is True, "找到了 __main__ 入口并真跑了一次",
    "code=%s" % (v.get("probe") or {}).get("selftest", {}).get("code"))
say("sum 5" in ((v.get("probe") or {}).get("selftest", {}).get("out") or ""), "自测输出真的打印了 sum 5",
    ((v.get("probe") or {}).get("selftest", {}).get("out") or "")[:60])

make("t-syntax", BAD_SYNTAX)
v2 = S.verdict("t-syntax")
say(v2.get("verdict") == "needs_review", "有语法错 → needs_review", "；".join(v2.get("warns") or [])[:120])
say(any("编译不过" in w for w in (v2.get("warns") or [])), "理由里说清「编译不过」")

make("t-danger", DANGER)
v3 = S.verdict("t-danger")
say(v3.get("verdict") == "reject", "动态执行 + 外发 + 删盘 → reject",
    "；".join(v3.get("blockers") or [])[:150])
say(any("动态执行" in b for b in (v3.get("blockers") or [])), "理由指出「动态执行 + 外发」")

# ---- 2. 只有「外发」但没有动态执行 → 不该一刀切 reject ----
make("t-net", {"SKILL.md": "# 只查天气\n",
               "w.py": "import urllib.request\nurllib.request.urlopen('https://example.com')\n"})
v4 = S.verdict("t-net")
say(v4.get("verdict") in ("usable", "needs_review"), "单独外发只算警告，不一刀切 reject",
    v4.get("verdict"))

# ---- 3. 入库要有确认、且 not usable 不许进 ----
p = S.promote("t-danger")
say(p.get("ok") is False and p.get("error") == "not_usable", "不合格的 promote 被拒")
p2 = S.promote("t-good")
say(p2.get("ok") is True and Path(p2.get("dir") or "").exists(), "usable 的 promote 搬到正式库",
    p2.get("dir"))
say("registered" in p2 and p2["registered"] is False, "没给 cand_id 时不冒充「已登记技能」")

# ---- 4. 真实网络：自动挑（干跑，不装）----
r = S.auto("read text from pdf file", k=4, tries=2)
OUT.append("auto: " + json.dumps({k: r.get(k) for k in ("ok", "picked", "error", "detail")},
                                 ensure_ascii=False)[:300])
for l in (r.get("log") or []):
    OUT.append("  · " + l)
say(isinstance(r.get("tried"), list), "auto 有逐步证据（tried/log）")
if r.get("ok"):
    say(r.get("tried") and r["tried"][-1].get("verdict") == "usable",
        "选中的那个确实通过了沙箱", r.get("picked"))

# ---- 收尾：清掉本轮造的样本（只删 t-* 与 auto 拉下来的临时目录）----
for d in list(BOX.iterdir()) if BOX.exists() else []:
    if d.is_dir() and (d.name.startswith("t-") or d.name.startswith("t_")):
        shutil.rmtree(d, ignore_errors=True)
kept = [x["slug"] for x in S.listing()]
OUT.append("sandbox left: " + ", ".join(kept))
OUT.append("")
OUT.append("RESULT " + ("R197-BE-OK" if ok_all else "R197-BE-FAIL"))
print("\n".join(OUT))
