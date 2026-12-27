# -*- coding: utf-8 -*-
"""R188 取证：0 命中不再是一句空话——库里有多少、可能想搜什么、怎么补齐，都要有数字。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import ai_copilot  # noqa: E402

ok, bad = [], []


def chk(name, cond, extra=""):
    (ok if cond else bad).append(name)
    print(("OK   " if cond else "FAIL ") + name + ((" | " + str(extra)) if extra else ""))


print("== 0. 起始库存 ==")
st0 = ai_copilot.corpus_stats()
print("  files=%s chunks=%s" % (st0["files"], st0["chunks"]))

print("\n== 1. 一个库里确实没有的词：不能只是「没有匹配」 ==")
WORD = "饕餮魑魅魍魉"
r0 = ai_copilot.search_content(WORD)
print("  total=%s relaxed=%s suggest=%s" % (r0["total"], r0["relaxed"], r0["suggest"]))
print("  hint:", r0["hint"])
chk("0 命中时给出 hint", bool(r0.get("hint")))
chk("hint 里有库内数字", ("个文件" in r0["hint"] and "个分块" in r0["hint"]))
chk("hint 里说清「也可能是没入库」", "没入库" in r0["hint"])
chk("附带 corpus 口径", r0["corpus"]["files"] == st0["files"])
chk("can_seed=True", r0.get("can_seed") is True)
chk("给出建议词", len(r0["suggest"]) > 0, r0["suggest"])
chk("词列表不重复出现在 hint 里（交给可点的 chip）",
    not any(w in (r0["hint"] or "") for w in r0["suggest"]), r0["hint"][:60])
chk("无字面交集时标记 suggest_matched=False", r0.get("suggest_matched") is False)

print("\n== 2. 建议词是不是库里真有的词 ==")
for w in r0["suggest"][:3]:
    rr = ai_copilot.search_content(w, limit=3)
    print("  建议 %-6s -> total=%s" % (w, rr["total"]))
chk("建议词至少一个能搜到", any(ai_copilot.search_content(w, limit=3)["total"] > 0
                              for w in r0["suggest"]))

print("\n== 3. 建议词要跟着词面走：搜「报价」相关的废词应给出「报价…」类建议 ==")
sg = ai_copilot.suggest_terms("报价单附件")
print("  suggest:", sg)
chk("建议词与词面有交集", any(("报" in w or "价" in w or "单" in w or "附" in w or "件" in w)
                            for w in sg), sg)
sg2, mt2 = ai_copilot.suggest_terms("报价单附件", with_kind=True)
chk("有交集时 matched=True", mt2 is True, (sg2, mt2))
sg3, mt3 = ai_copilot.suggest_terms("饕餮魑魅魍魉", with_kind=True)
chk("无交集时 matched=False", mt3 is False, (sg3, mt3))

print("\n== 4. 长词放宽（兜底，不保证触发）=")
rl = ai_copilot._relax_terms("台账同步机制")
print("  terms:", rl)
chk("拆出相邻二字片段", rl[:3] == ["台账", "账同", "同步"], rl)
chk("2 字词不放宽", ai_copilot._relax_terms("台账") == [])
chk("英文不放宽", ai_copilot._relax_terms("api") == [])
r1 = ai_copilot.search_content("台账同步机制")
print("  total=%s relaxed=%s" % (r1["total"], r1["relaxed"]))
if r1["relaxed"]:
    chk("放宽命中时 hint 说清放宽成什么", "放宽成" in (r1["hint"] or ""))
else:
    chk("没走放宽时 hint 为空（不编话）", r1["hint"] == "", repr(r1["hint"]))

print("\n== 5. 一键补齐语料（幂等） ==")
t0 = time.time()
d1 = ai_copilot.seed_corpus(max_files=200)
print("  scanned=%s imported=%s skipped=%s chunks=%s files=%s/%s  %.0f ms"
      % (d1["scanned"], d1["imported"], d1["skipped"], d1["chunks"], d1["files"], d1["chunks"],
         (time.time() - t0) * 1000))
print("  dirs:", d1["dirs"])
chk("候选被扫到", d1["scanned"] > 0, d1["scanned"])
chk("全部已入库时不重复导（imported=0）", d1["imported"] == 0, d1["imported"])
chk("库内文件数不变", d1["files"] == st0["files"], "%s vs %s" % (d1["files"], st0["files"]))
chk("空跑也回报候选与跳过数", d1["skipped"] == d1["scanned"], (d1["skipped"], d1["scanned"]))

print("\n== 6. 补齐后常见词都能搜到 ==")
for w in ("告警", "配额", "迁移", "回归", "截图", "台账"):
    rr = ai_copilot.search_content(w, limit=5)
    print("  %-4s -> total=%s relaxed=%s" % (w, rr["total"], rr["relaxed"]))
chk("常见词全都能搜到", all(ai_copilot.search_content(w, limit=5)["total"] > 0
                          for w in ("告警", "配额", "迁移", "回归", "截图", "台账")))

print("\n== 7. 建议词表耗时 ==")
ai_copilot.invalidate_vocab()
t1 = time.time()
ai_copilot.suggest_terms("测试")
dt = (time.time() - t1) * 1000
t2 = time.time()
ai_copilot.suggest_terms("测试")
dt2 = (time.time() - t2) * 1000
print("  冷 %.0f ms / 热 %.1f ms" % (dt, dt2))
chk("建议词冷启动 < 800 ms", dt < 800, "%.0f ms" % dt)
chk("建议词命中缓存 < 5 ms", dt2 < 5, "%.2f ms" % dt2)

print("\n== RESULT ==")
print("PASS %d / FAIL %d" % (len(ok), len(bad)))
if bad:
    print("FAILED:", bad)
    print("RESULT R188-FAIL")
else:
    print("RESULT R188-OK")
