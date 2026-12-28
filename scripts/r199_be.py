# -*- coding: utf-8 -*-
"""R199 自检（后端）：长记忆 —— 自动入库判据、混检召回、副驾接线、JSON 容错。

用独立临时库（WB_LONGMEM_DB），不碰真实记忆；句向量用本机 1.5B（真编码）。
"""
import os
import sys
import time

DB = r"D:\wbshots\r199_mem.db"
os.environ["WB_LONGMEM_DB"] = DB
for suf in ("", "-wal", "-shm"):
    if os.path.exists(DB + suf):
        os.remove(DB + suf)

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
from app import long_memory as LM     # noqa: E402
from app import ai_copilot as A       # noqa: E402
from app import model_tiers as M      # noqa: E402

OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


# ---------- 1. 自动入库判据 ----------
say(LM._worth("我的车床是 2019 年的沈阳机床 CAK4085，卡盘 8 寸") is True, "陈述事实 → 入库")
say(LM._worth("今天几号") is False, "「今天几号」→ 不入库")
say(LM._worth("帮我打开 D 盘的报价单文件") is False, "一次性操作指令 → 不入库")
say(LM._worth("你为什么不用 LoRA 当执行器") is False, "疑问句 → 不入库")
say(LM._worth("记住以后报价都按 8 小时一班算") is True, "「记住…」→ 入库（且置顶）")

# ---------- 2. 写入 / 去重 / 置顶 ----------
t0 = time.time()
r1 = LM.remember("我的车床是 2019 年的沈阳机床 CAK4085，卡盘 8 寸", pinned=True)
r2 = LM.remember("公司报价默认按 8 小时一班、加工费 85 元每小时算")
r3 = LM.remember("客户博世那边要求公差按 GB/T 1804-m")
OUT.append("三条入库 %.1fs" % (time.time() - t0))
say(r1["ok"] and r1["vec"], "置顶记忆入库并编码出向量", r1.get("model"))
dup = LM.remember("我的车床是 2019 年的沈阳机床 CAK4085，卡盘 8 寸")
say(dup.get("dup") is True and dup.get("id") == r1["id"], "同文本重复记 → 不新增", dup)
st = LM.stats()
say(st["rows"] == 3 and st["pinned"] == 1, "库里 3 条、置顶 1 条", st)

# ---------- 3. 混检召回 ----------
t0 = time.time()
q1 = LM.recall("我车床卡盘多大")
ms1 = int((time.time() - t0) * 1000)
hits = q1.get("hits") or []
say(bool(hits) and "卡盘" in hits[0]["text"], "「卡盘多大」召回车床那条", hits[0]["text"][:30] if hits else "")
q2 = LM.recall("报价按几小时一班")
h2 = q2.get("hits") or []
say(bool(h2) and "8 小时一班" in h2[0]["text"], "「几小时一班」召回报价那条", h2[0]["text"][:24] if h2 else "")
q3 = LM.recall("今天天气怎么样")
say(len(q3.get("hits") or []) == 0 or all(x["lit"] < 0.3 for x in q3["hits"]),
    "无关问题不乱召回", [(x["text"][:12], x["score"]) for x in (q3.get("hits") or [])])
OUT.append("recall: %s ms · median_cos=%s · embed=%s" % (ms1, q1.get("median_cos"), q1.get("embed")))
blk = LM.block_of(hits)
say("长期记忆里跟这轮相关的" in blk and "卡盘" in blk, "上下文块拼得出来", blk[:60])

# ---------- 4. 副驾接线：技能 + 规则 + meta ----------
c = A.plan("记住：我的车床是 2019 年的沈阳机床 CAK4085，卡盘 8 寸")
say(bool(c) and c[0]["tool"] == "mem.remember", "「记住 x」走 mem.remember", c)
c2 = A.plan("你还记得我车床卡盘多大吗")
say(bool(c2) and c2[0]["tool"] == "mem.recall", "「你还记得…吗」走 mem.recall", c2)
r = A.s_mem_recall({"q": "车床卡盘"})
say("CAK4085" in r["text"], "mem.recall 真把内容找出来了", r["text"][:70].replace("\n", " "))
r = A.s_mem_remember({"text": "以后报价统一用人民币含税价"})
say("记住了" in r["text"], "mem.remember 落库并回执", r["text"][:50])

sid = A.create_session("r199 be")["id"]
# 故意记一条跟「工作台里有什么」字面/语义都相关的：这句会走 workspace.overview 的主路径
LM.remember("工作台里除了文件和世界，还有算力外包账本和任务板两块", pinned=True)
reply = A.respond(sid, "看一下工作台里有什么", confirm=False)
meta = reply.get("meta") or {}
OUT.append("reply meta.memory: " + str(meta.get("memory"))[:200])
say("memory" in meta, "主路径回话的 meta 里有 memory 键")
say(len(meta.get("memory") or []) >= 1, "回话 meta 里带上了命中的长记忆")
say((meta.get("memory_ms") or 0) > 0, "记录了记忆检索耗时", meta.get("memory_ms"))

# ---------- 5. JSON 容错（对象裹数组） ----------
steps = M._parse_steps('{"steps": [{"goal": "读表格列名"}, {"goal": "写一行样例"}]}')
say(bool(steps) and len(steps) == 2, "对象裹数组能解出来", steps)
steps2 = M._parse_steps('好的，我拆成：\n```json\n[{"goal": "第一步"}]\n```')
say(bool(steps2) and steps2[0]["goal"] == "第一步", "代码块里的数组仍能解", steps2)
say(M._parse_steps("我拆不出来") is None, "不是 JSON 就返回 None（不编步骤）")

# ---------- 6. 删单条 / 清空留置顶 ----------
f = LM.forget(r3["id"])
say(f["ok"], "删单条成功")
cl = LM.clear(keep_pinned=True)
st2 = LM.stats()
say(cl["deleted"] >= 1 and st2["rows"] == st2["pinned"] >= 1,
    "清空只清非置顶", {"rows": st2["rows"], "pinned": st2["pinned"], "deleted": cl["deleted"]})

OUT.append("")
OUT.append("RESULT " + ("R199-BE-OK" if ok_all else "R199-BE-FAIL"))
print("\n".join(OUT))
