# -*- coding: utf-8 -*-
"""R183 取证：路径浏览器（最近 / 翻目录 / 搜索 / want 筛选 / 授权根边界）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_copilot, fs_edit  # noqa: E402

ok = True


def chk(label, cond, extra=""):
    global ok
    print(("  ✅ " if cond else "  ❌ ") + label + (f"  {extra}" if extra else ""))
    if not cond:
        ok = False


print("== 1) 空 dir = 「最近」 ==")
r = ai_copilot.browse_paths()
print("  mode:", r["mode"], "| items:", len(r["items"]), "| roots:", r["roots"])
chk("mode=recent", r["mode"] == "recent")
chk("有候选", len(r["items"]) > 0)
chk("给了根，前端才能「打开工作区」", bool(r["roots"]))

print("\n== 2) 翻工作区根 ==")
root = str(fs_edit.roots()[0])
d = ai_copilot.browse_paths(dir_path=root)
print("  path:", d["path"], "| parent:", d["parent"], "| items:", len(d["items"]))
dirs = [x for x in d["items"] if x["dir"]]
files = [x for x in d["items"] if not x["dir"]]
print("  目录:", [x["name"] for x in dirs][:8])
print("  文件:", [(x["name"], x["sub"]) for x in files[:4]])
chk("mode=dir", d["mode"] == "dir")
chk("有目录项也有文件项", bool(dirs) and bool(files))
chk("根的上一级被挡住（D:\\ 不在授权根内）", d["parent"] is None)
chk("面包屑只有一层", len(d["crumbs"]) == 1, str(d["crumbs"]))
chk("文件带大小与时间", all(x["sub"] for x in files))

print("\n== 3) 逐级进子目录（ai-workbench → app）+ 搜索 ==")
def _child(path, name):
    return next((x["path"] for x in ai_copilot.browse_paths(dir_path=path)["items"]
                 if x["dir"] and x["name"] == name), None)


repo_dir = _child(root, "ai-workbench")
app_dir = _child(repo_dir, "app") if repo_dir else None
print("  repo:", repo_dir, "| app:", app_dir)
if not app_dir:
    chk("找到 ai-workbench/app 目录", False)
else:
    a = ai_copilot.browse_paths(dir_path=app_dir)
    print("  面包屑:", [c["name"] for c in a["crumbs"]], "| parent:", a["parent"])
    print("  items:", len(a["items"]), [x["name"] for x in a["items"]][:6])
    chk("面包屑三层（wasily-work/ai-workbench/app）", len(a["crumbs"]) == 3)
    chk("上一级 = 仓库根", a["parent"] == repo_dir)
    sa = ai_copilot.browse_paths(dir_path=app_dir, q="ai_copilot", want="text")
    print("  q=ai_copilot ->", [x["name"] for x in sa["items"]])
    chk("搜索命中 ai_copilot.py", any(x["name"].lower() == "ai_copilot.py" for x in sa["items"]))

print("\n== 4) want 筛选 ==")
t = ai_copilot.browse_paths(dir_path=root, want="text")
print("  want=text:", len(t["items"]), "目录", sum(1 for x in t["items"] if x["dir"]))
chk("want=text 时文件全是文本类",
    all(x["dir"] or x["path"].lower().endswith(ai_copilot._TEXT_EXT) for x in t["items"]))
up = str(fs_edit.roots()[-1])
doc = ai_copilot.browse_paths(dir_path=up, want="doc")
print(f"  want=doc @ {up}:", [(x["name"], x["kind"]) for x in doc["items"][:4]])
chk("want=doc 时文件全是 PDF/docx/图片",
    all(x["dir"] or x["path"].lower().endswith(ai_copilot._DOC_EXT) for x in doc["items"]))

print("\n== 5) 授权根边界（越界必须拒）==")
for bad in (r"C:\Windows", r"C:\Users", "D:\\", r"C:\Windows\System32"):
    try:
        ai_copilot.browse_paths(dir_path=bad)
        chk(f"拒绝 {bad}", False, "居然放行了")
    except fs_edit.FsError as e:
        chk(f"拒绝 {bad}", True, e.code)
    except Exception as e:
        chk(f"拒绝 {bad}", True, f"{type(e).__name__}: {e}")

print("\n== 6) 不存在的目录 ==")
try:
    ai_copilot.browse_paths(dir_path=os.path.join(root, "__no_such_dir_182__"))
    chk("拒绝不存在的目录", False)
except fs_edit.FsError as e:
    chk("拒绝不存在的目录", True, e.code)
except Exception as e:
    chk("拒绝不存在的目录", True, f"{type(e).__name__}")

print("\n== 7) 挑一个真文件填进去还能读 ==")
pick = None
if app_dir:
    pick = next((x for x in ai_copilot.browse_paths(dir_path=app_dir, q="ai_copilot", want="text")["items"]
                 if x["name"] == "ai_copilot.py"), None)
if pick:
    sid = ai_copilot.create_session("R183 浏览自检")["id"]
    evs = list(ai_copilot.respond_events(sid, "", allow_tools=True,
                                         force_calls=[{"tool": "file.read", "args": {"path": pick["path"]}}]))
    tool = next((e for e in evs if e.get("type") == "tool"), {})
    print("  ", str(tool.get("text"))[:110])
    chk("浏览器挑出来的文件能读", bool(tool.get("ok")))
else:
    chk("有可测文件", False)

print("\nRESULT " + ("BROWSE-OK" if ok else "BROWSE-FAIL"))
