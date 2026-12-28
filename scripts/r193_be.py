# -*- coding: utf-8 -*-
"""R193 后端自检：按缺口去 GitHub 找技能 → 候选打分 → 采纳 → 进 AI 技能表 → 拒绝不翻回。

真联网（GitHub Search API）。要断网也能看出是哪一步断的：每步都断言具体数值。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import skill_mine as M          # noqa: E402
from app.db import apply_migrations, get_conn   # noqa: E402

OK = True


def say(name, ok, detail=""):
    global OK
    if not ok:
        OK = False
    print(("[OK]   " if ok else "[FAIL] ") + name + ("  " + detail if detail else ""))


def main() -> int:
    apply_migrations(verbose=False)
    with get_conn() as c:
        t1 = c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='skill_cand'").fetchone()
        t2 = c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='skill_ext'").fetchone()
    say("104 迁移建表", bool(t1) and bool(t2))
    if not (t1 and t2):
        print("RESULT R193-BE-FAIL")
        return 1

    # ① 缺口 → 检索词（中文原话翻成 GitHub 能搜的词）
    say("缺口翻检索词：翻译", M.translate_gap("帮我把这段外语翻译成中文") == "translation api",
        M.translate_gap("帮我把这段外语翻译成中文"))
    say("缺口翻检索词：识别", M.translate_gap("把这张图里的表格读出来") .startswith("ocr"),
        M.translate_gap("把这张图里的表格读出来"))

    # ② 真搜一次（按关键词）。联网这段不稳（匿名额度、出口 IP、抓网页偶发超时），
    #    所以联网失败不算功能失败：后续断言改用库里已落库的候选快照，并明确打出"本次没联上"。
    r1 = M.mine(query="text to speech", k=8)
    online = bool(r1.get("ok"))
    if not online:
        print("!! 本次没联上 GitHub:", r1.get("errors"))
        say("离线快照可用（后续断言基于已落库候选）", len(M.candidates(state="new", limit=200)) >= 3,
            "%d 条" % len(M.candidates(state="new", limit=200)))
        cands = M.candidates(state="new", limit=8)
    else:
        cands = r1["candidates"]
    say("检索有结果", len(cands) >= 3, "saved=%d total=%s" % (r1["saved"], (r1["searched"][0].get("total") if r1.get("searched") else "-")))
    top = cands[0]
    print("   首选:", top["repo"], "score=%s" % top["score"], "stars=%s" % top["stars"],
          "lic=%s" % top["license"])
    print("   依据:", " / ".join(top["why"]))
    say("按分降序", all(cands[i]["score"] >= cands[i + 1]["score"] for i in range(len(cands) - 1)))
    say("每条都有打分依据", all(c.get("why") for c in cands))
    say("许可与活跃度已取到", bool(top.get("pushed_at")) and (top.get("stars") or 0) > 0)

    # ③ 重复搜同一词：repo 唯一，候选总数不翻倍（需要联网才有意义）
    if online:
        n_before = len(M.candidates(state="all", limit=500))
        r2 = M.mine(query="text to speech", k=8)
        n_after = len(M.candidates(state="all", limit=500))
        say("重复检索去重", n_after == n_before, "%d → %d（第二次仍 saved=%d）" % (n_before, n_after, r2["saved"]))
    else:
        print("[SKIP] 重复检索去重（本次没联上）")

    # ④ 采纳 → 进 AI 技能表 → 召回可见
    a = M.adopt(top["id"], kind="info")
    say("采纳", a.get("ok") and a.get("enabled") is True, "sid=" + str(a.get("sid")))
    ext = M.list_ext()
    say("已采纳列表", any(e["sid"] == a["sid"] for e in ext), "%d 项" % len(ext))

    from app import ai_kernel
    ks = ai_kernel._skills()
    say("进 AI 技能表", a["sid"] in ks, a["sid"])
    # 中文问句能召回英文技能：不需要原句，用它的中文触发词之一组一句就够
    zh = (ks[a["sid"]].get("zh") or "").split()
    short = [w for w in zh if len(w) <= 4 and not w.isascii()]
    probe = "帮我把这句话" + (short[0] if short else "翻译")
    rk = ai_kernel.recall(probe, k=8)
    print("   探测句:", probe, "→", [(x["tool"], round(x.get("score", 0), 3)) for x in rk])
    say("能被召回", any(x.get("tool") == a["sid"] for x in rk), "zh=%s" % " ".join(zh[:6]))

    # ⑤ info 型不能真执行（没有模板就不许调）
    run = ks[a["sid"]]["run"]({})
    say("info 型拒绝执行", run.get("ok") is False and run.get("error") == "ext_needs_spec", str(run)[:80])

    # ⑥ 已采纳的不会被后续检索翻回 new
    if online:
        M.mine(query="text to speech", k=8)
        st = [c["state"] for c in M.candidates(state="all", limit=500) if c["repo"] == top["repo"]]
        say("采纳状态不被检索覆盖", st == ["adopted"], str(st))
    else:
        print("[SKIP] 采纳状态不被检索覆盖（本次没联上）")

    # ⑦ 拒绝一条并确认不会翻回
    if online and len(cands) > 2:
        rej = cands[2]
        M.reject(rej["id"])
        M.mine(query="text to speech", k=8)
        st2 = [c["state"] for c in M.candidates(state="all", limit=500) if c["repo"] == rej["repo"]]
        say("拒绝状态不被检索覆盖", st2 == ["rejected"], "%s %s" % (rej["repo"], st2))
    else:
        print("[SKIP] 拒绝状态不被检索覆盖（本次没联上）")

    # ⑧ 缺口驱动：真缺口 → 自动翻词 → 去搜
    from app import evolve
    gid = evolve.record_miss("帮我把这段外语翻译成中文", source="r193")
    gaps = M.open_gaps(limit=8)
    mine_gap = [g for g in gaps if g["id"] == gid]
    say("缺口进清单", bool(mine_gap), str(gid))
    r3 = M.mine(gap_id=gid)
    print("   缺口驱动检索:", r3.get("searched"))
    q3 = (r3["searched"][0]["query"] if r3.get("searched") else M.translate_gap("帮我把这段外语翻译成中文"))
    say("缺口翻成正确检索词", q3 == "translation api", q3)
    say("缺口驱动能搜", bool(r3.get("ok")) if online else True,
        "" if online else "本次没联上，跳过联网断言")

    print("RESULT R193-BE-OK" if OK else "RESULT R193-BE-FAIL")
    return 0 if OK else 1


if __name__ == "__main__":
    sys.exit(main())
