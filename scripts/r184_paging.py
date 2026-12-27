# -*- coding: utf-8 -*-
"""R184 取证：目录分页（offset/total/has_more）+ 相对时间只在 1 天内。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_copilot, fs_edit  # noqa: E402

ok = True


def chk(label, cond, extra=""):
    global ok
    print(("  ✅ " if cond else "  ❌ ") + label + (f"  {extra}" if extra else ""))
    if not cond:
        ok = False


print("== 1) 时间显示：>1 天给日期，不给「N 天前」 ==")
now = time.time()
for hours, label in ((0.5, "30 分钟前"), (3, "3 小时前"), (30, "1 天多"), (24 * 200, "200 天前")):
    got = ai_copilot._ago(now - hours * 3600)
    print(f"  {label:<10} -> {got}")
chk("1 天内仍是相对时间", "分钟前" in ai_copilot._ago(now - 1800) and "小时前" in ai_copilot._ago(now - 3 * 3600))
d30 = ai_copilot._ago(now - 30 * 3600)
chk("30 小时前给日期（MM-DD）", len(d30) == 5 and d30[2] == "-", d30)
chk("200 天前不出现「天前」", "天前" not in ai_copilot._ago(now - 24 * 3600 * 200))

print("\n== 2) 分页：app 目录（183 项）按 50 切片 ==")
root = str(fs_edit.roots()[0])


def _child(path, name):
    return next((x["path"] for x in ai_copilot.browse_paths(dir_path=path)["items"]
                 if x["dir"] and x["name"] == name), None)


app_dir = _child(_child(root, "ai-workbench"), "app")
full = ai_copilot.browse_paths(dir_path=app_dir, limit=300)
total = full["total"]
print("  total:", total, "| 一次取完:", len(full["items"]), "| has_more:", full["has_more"])
chk("total 等于全量条目数", total == len(full["items"]))
chk("limit=300 时 has_more=False", full["has_more"] is False)

pages, off, seen = [], 0, []
for _ in range(20):
    p = ai_copilot.browse_paths(dir_path=app_dir, limit=50, offset=off)
    pages.append(p)
    seen.extend(x["path"] for x in p["items"])
    if not p["has_more"]:
        break
    off += 50
print("  页数:", len(pages), "| 各页条数:", [len(p["items"]) for p in pages])
print("  末页 has_more:", pages[-1]["has_more"], "| 去重后:", len(set(seen)))
chk("按 50 切片翻完不丢不重", len(seen) == total and len(set(seen)) == total)
chk("末页 has_more=False", pages[-1]["has_more"] is False)
chk("中间页 has_more=True", pages[0]["has_more"] is True)

print("\n== 3) 分页 + 搜索组合 ==")
s1 = ai_copilot.browse_paths(dir_path=app_dir, q="_api", limit=3)
s2 = ai_copilot.browse_paths(dir_path=app_dir, q="_api", limit=300)
print("  q=_api total:", s2["total"], "| 首屏:", [x["name"] for x in s1["items"]], "| has_more:", s1["has_more"])
chk("首屏被 limit 截住", len(s1["items"]) == 3 and s1["total"] > 3)
chk("同名 q 下 total 与全量一致", s1["total"] == len(s2["items"]))
chk("越界 offset 返回空但不报错",
    ai_copilot.browse_paths(dir_path=app_dir, limit=10, offset=total + 500)["items"] == [])

print("\n== 4) 最近模式不带分页字段（不能误显示「加载更多」）==")
rc = ai_copilot.browse_paths()
print("  mode:", rc["mode"], "| total:", rc["total"], "| has_more:", rc["has_more"], "| items:", len(rc["items"]))
chk("recent: total=None", rc["total"] is None)
chk("recent: has_more=False", rc["has_more"] is False)

print("\nRESULT " + ("PAGING-OK" if ok else "PAGING-FAIL"))
