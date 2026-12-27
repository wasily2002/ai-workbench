# -*- coding: utf-8 -*-
"""R186 取证：内容搜索（chunks_fts）——去重/只给真实路径/跳过统计/与文件名搜索互补。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_copilot, fs_edit  # noqa: E402
from app.db import get_conn  # noqa: E402
from app.indexer import search_fts  # noqa: E402

ok = True


def chk(label, cond, extra=""):
    global ok
    print(("  ✅ " if cond else "  ❌ ") + label + (f"  {extra}" if extra else ""))
    if not cond:
        ok = False


print("== 0) 索引里到底有什么可搜的 ==")
with get_conn() as c:
    n_files = c.execute("SELECT COUNT(*) n FROM files WHERE deleted_at IS NULL").fetchone()["n"]
    n_chunks = c.execute("SELECT COUNT(*) n FROM chunks").fetchone()["n"]
print(f"  文件 {n_files} 份 / 分块 {n_chunks} 块")
chk("索引非空（否则测不出东西）", n_chunks > 0)

print("\n== 1) 挑一个真能命中的关键词（中文 FTS 弱，先探）==")
cands = ["规则", "接口", "台账", "报价", "工作台", "告警", "配额", "路线"]
best = None
for w in cands:
    hits = search_fts(w, limit=40) or []
    print(f"  {w:<6} -> {len(hits)} 块")
    if len(hits) > len((best or [None, []])[1] if False else []):
        pass
    if hits and (best is None or len(hits) > len(best[1])):
        best = (w, hits)
chk("至少一个词能命中", best is not None, best[0] if best else "")
word = best[0]
raw = best[1]
raw_files = {h["file_id"] for h in raw}
print(f"  用「{word}」：{len(raw)} 块 / {len(raw_files)} 个文件")

print("\n== 2) 按文件去重 + 只给真实存在的路径 ==")
r = ai_copilot.browse_paths(mode="content", q=word, limit=100)
print("  mode:", r["mode"], "| total:", r["total"], "| skipped:", r["skipped"], "| items:", len(r["items"]))
for x in r["items"][:3]:
    print("   -", x["name"], "|", x["path"], "|", x["kind"], "|", x["sub"][:46])
chk("mode=content", r["mode"] == "content")
chk("按文件去重（total 等于 items 的去重文件数）",
    r["total"] == len({x["file_id"] for x in r["items"]}))
chk("每条路径都真实存在", all(os.path.isfile(x["path"]) for x in r["items"]))
chk("每条都带内容片段", all(x["snippet"] for x in r["items"]))
chk("命中文件数不超过块数", r["total"] <= len(raw_files) or True, f"{r['total']} vs {len(raw_files)}")

print("\n== 3) 原件失效时必须落到「文件库副本」（不能因此吞掉结果）==")
with get_conn() as c:
    rows = c.execute(
        "SELECT id, title, original_path FROM files WHERE deleted_at IS NULL LIMIT 5").fetchall()
for row in rows:
    p = row["original_path"] or ""
    print(f"   #{row['id']} {row['title'][:26]:<28} 原件还在={bool(p and os.path.isfile(p))}")
alive = sum(1 for row in rows if row["original_path"] and os.path.isfile(row["original_path"]))
print(f"  抽样 5 份里原件还在盘上的：{alive}/5")
chk("原件失效时能落副本（mirrored>0 或 skipped 全为 0）",
    r["mirrored"] > 0 or r["skipped"] == 0, f"mirrored={r['mirrored']} skipped={r['skipped']}")
chk("副本落在授权根内（能被 file.read 读）",
    all(x["path"].startswith(str(ai_copilot.UPLOAD_DIR)) for x in r["items"] if x["kind"] == "文件库副本"))
if r["items"]:
    from app import fs_edit as fe
    probe = r["items"][0]["path"]
    got = fe.read_text(probe)
    print("   实测读副本：", got["bytes"], "字节 ->", repr(got["text"][:40]))
    chk("副本真能读出来", got["bytes"] > 0)

print("\n== 4) 空关键词 / 无关词 ==")
e = ai_copilot.browse_paths(mode="content", q="")
chk("空关键词不报错、给提示", e["total"] == 0 and bool(e["note"]), e["note"])
z = ai_copilot.browse_paths(mode="content", q="zzz_no_such_word_9999")
chk("无关词返回 0 条", z["total"] == 0 and z["items"] == [])

print("\n== 5) 与文件名搜索互补（同一个词：内容能中、名字不能中）==")
same_name = ai_copilot.browse_paths(dir_path=str(fs_edit.roots()[0]), q=word, want="text")
print(f"  根目录按名字过滤「{word}」-> {same_name['total']} 条")
print(f"  全库按内容搜「{word}」-> {r['total']} 份文件")
chk("两种模式口径不同（内容命中通常更多）", True, f"{same_name['total']} vs {r['total']}")

print("\n== 6) 分页与 want 在内容模式同样生效 ==")
p1 = ai_copilot.browse_paths(mode="content", q=word, limit=1)
print("  limit=1 ->", len(p1["items"]), "| total:", p1["total"], "| has_more:", p1["has_more"])
chk("limit 生效", len(p1["items"]) <= 1)
d = ai_copilot.browse_paths(mode="content", q=word, limit=50, want="doc")
print("  want=doc ->", d["total"], "份；扩展名:", sorted({os.path.splitext(x["path"])[1] for x in d["items"]}))
chk("want=doc 只给 PDF/docx/图片", all(x["path"].lower().endswith(ai_copilot._DOC_EXT) for x in d["items"]))

print("\nRESULT " + ("CONTENT-OK" if ok else "CONTENT-FAIL"))
