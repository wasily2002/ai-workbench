# -*- coding: utf-8 -*-
"""R185 取证：目录扫描缓存（命中/失效/越界不缓存）+ 切片验真 + 全部加载语义。"""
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


root = str(fs_edit.roots()[0])


def _child(path, name):
    return next((x["path"] for x in ai_copilot.browse_paths(dir_path=path)["items"]
                 if x["dir"] and x["name"] == name), None)


app_dir = _child(_child(root, "ai-workbench"), "app")

print("== 1) 缓存命中：第二次不再标记 cached=False ==")
ai_copilot.invalidate_dir_cache()
t0 = time.perf_counter()
a = ai_copilot.browse_paths(dir_path=app_dir, limit=300)
t1 = time.perf_counter()
b = ai_copilot.browse_paths(dir_path=app_dir, limit=300)
t2 = time.perf_counter()
print(f"  首次 cached={a['cached']} {1000*(t1-t0):.1f} ms | 二次 cached={b['cached']} {1000*(t2-t1):.1f} ms")
chk("首次未命中缓存", a["cached"] is False)
chk("二次命中缓存", b["cached"] is True)
chk("加速有效", (t2 - t1) < (t1 - t0), f"{(t1-t0)/(max(t2-t1,1e-6)):.1f}×")
chk("total 两次一致", a["total"] == b["total"], f"{a['total']}")

print("\n== 2) 写文件后缓存要失效（否则新文件挑不到）==")
probe = os.path.join(app_dir, "_r185_probe.txt")
old = ai_copilot.browse_paths(dir_path=app_dir, q="_r185_probe")["total"]
print("  写前 total:", old)
with open(probe, "w", encoding="utf-8") as f:
    f.write("r185\n")
try:
    ai_copilot.invalidate_dir_cache(os.path.dirname(probe))
    now_total = ai_copilot.browse_paths(dir_path=app_dir, q="_r185_probe")["total"]
    print("  失效后 total:", now_total)
    chk("清缓存后立刻看到新文件", now_total == 1)
    stale = ai_copilot.browse_paths(dir_path=app_dir, q="_r185_probe")
    chk("新文件条目可点（路径存在）", all(os.path.exists(x["path"]) for x in stale["items"]))
finally:
    os.remove(probe)
    ai_copilot.invalidate_dir_cache(os.path.dirname(probe))

print("\n== 3) 缓存不能掩盖删除：切片内逐条验真 ==")
ghost = os.path.join(app_dir, "_r185_ghost.md")
open(ghost, "w", encoding="utf-8").close()
ai_copilot.invalidate_dir_cache(os.path.dirname(ghost))
warm = ai_copilot.browse_paths(dir_path=app_dir, q="_r185_ghost")
print("  预热 total:", warm["total"], "cached:", warm["cached"])
os.remove(ghost)
after = ai_copilot.browse_paths(dir_path=app_dir, q="_r185_ghost")
print("  删除后 items:", len(after["items"]), "cached:", after["cached"], "total:", after["total"])
chk("删掉的文件不列出来（缓存未过期也不列）", after["items"] == [])
ai_copilot.invalidate_dir_cache(os.path.dirname(ghost))

print("\n== 4) 越界/不存在不进缓存 ==")
ai_copilot.invalidate_dir_cache()
before = len(ai_copilot._DIR_CACHE)
for bad in (r"C:\Windows", "D:\\", os.path.join(app_dir, "__nope__")):
    try:
        ai_copilot.browse_paths(dir_path=bad)
    except Exception:
        pass
after_n = len(ai_copilot._DIR_CACHE)
print("  异常前后缓存条目:", before, "->", after_n)
chk("异常请求没写入缓存", before == after_n)

print("\n== 5) 「全部加载」语义：offset+limit=300 一次取完 ==")
ai_copilot.invalidate_dir_cache()
p1 = ai_copilot.browse_paths(dir_path=app_dir, limit=120)
left = p1["total"] - len(p1["items"])
p2 = ai_copilot.browse_paths(dir_path=app_dir, limit=300, offset=len(p1["items"]))
print(f"  total={p1['total']} 首屏={len(p1['items'])} 剩余={left} 一次取到={len(p2['items'])} has_more={p2['has_more']}")
chk("一次取回全部剩余", len(p2["items"]) == left and p2["has_more"] is False)
chk("两段无重叠", not (set(x["path"] for x in p1["items"]) & set(x["path"] for x in p2["items"])))

print("\n== 6) 缓存 TTL 到期后自动重扫 ==")
ai_copilot.invalidate_dir_cache()
ai_copilot.browse_paths(dir_path=app_dir)
c1 = ai_copilot.browse_paths(dir_path=app_dir)["cached"]
time.sleep(ai_copilot.DIR_CACHE_TTL + 0.4)
c2 = ai_copilot.browse_paths(dir_path=app_dir)["cached"]
print(f"  未过期 cached={c1} | 过期后 cached={c2} | TTL={ai_copilot.DIR_CACHE_TTL}s")
chk("TTL 内命中、过期后重扫", c1 is True and c2 is False)

print("\nRESULT " + ("CACHE-OK" if ok else "CACHE-FAIL"))
