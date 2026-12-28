# -*- coding: utf-8 -*-
"""R197.1：沙箱搬到 D 盘 + 7 天自动清的取证。"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
from app import skill_sandbox as S  # noqa: E402

OUT, ok = [], True


def say(f, n, e=""):
    global ok
    if not f:
        ok = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


say(S.BOX.drive.upper() == "D:", "沙箱在 D 盘", S.BOX)
say(S.STORE.drive.upper() == "D:", "正式技能库在 D 盘", S.STORE)
say(not Path.home().joinpath(".ai-workbench", "sandbox").exists(), "C 盘旧沙箱目录已不存在")
say(S.STORE.joinpath("t-good", "SKILL.md").exists(), "C 盘那份 t-good 已搬过来")

# 造一个 8 天没动的目录，看 gc 会不会清
old = S.BOX / "zz-old-fixture"
(old).mkdir(parents=True, exist_ok=True)
(old / "a.py").write_text("print(1)\n", encoding="utf-8")
t = time.time() - 9 * 86400
os.utime(old, (t, t))
fresh = S.BOX / "zz-fresh-fixture"
fresh.mkdir(parents=True, exist_ok=True)
(fresh / "b.py").write_text("print(2)\n", encoding="utf-8")

r = S.gc()
say(r["ok"] and "zz-old-fixture" in r["removed"], "9 天没动的被清掉", r.get("detail") or r.get("removed"))
say(fresh.exists(), "新下的不会被误清")

# fetch 之前会不会顺手 gc 一次
import shutil
shutil.rmtree(fresh, ignore_errors=True)
f = S.fetch("ManojKumarPatnaik/Major-project-list")
say(f.get("ok") is True, "能下到 D 盘沙箱", "%s 个文件 / %.2f MB" % (f.get("files"), (f.get("bytes") or 0) / 1048576))
say(str(f.get("dir", "")).upper().startswith("D:"), "落盘路径在 D 盘", f.get("dir"))
v = S.verdict(f["slug"])
say(v.get("verdict") == "reject", "判定还是 reject（判定逻辑没被搬动影响）", v.get("verdict"))

shutil.rmtree(S.BOX / f["slug"], ignore_errors=True)
say(not list(S.BOX.glob("zz-*")), "清掉测试残留")
free = shutil.disk_usage("C:\\").free / 1073741824
OUT.append("C: free %.2f GB | D: free %.2f GB" % (free, shutil.disk_usage("D:\\").free / 1073741824))

OUT.append("")
OUT.append("RESULT " + ("R197P-BE-OK" if ok else "R197P-BE-FAIL"))
print("\n".join(OUT))
