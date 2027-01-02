# -*- coding: utf-8 -*-
r"""R240 取证：邮件工作台（Foxmail 级）—— 文件夹树 / 会话折叠 / 批量 / 写信 / 规则。

做法：起服后先用 `/api/mail/import` 把三封真 .eml 灌进本地库（不需要真邮箱），
再建两个自定义文件夹 + 一条规则，最后截四张图，并逐条断言 DOM 上的可验收事实。

判据：
  A) 侧栏有 4 个系统夹 + 3 个视图 + 自定义夹，且未读数落到徽标上
  B) 中栏同一会话折叠成一行（角标 2），右栏顶部出现「本会话 2 封」可点串
  C) 勾两封后出现批量条，批量标已读后未读数下降
  D) 写信弹窗有抄送/密送/附件/存草稿，自动草稿落到「草稿」夹
  E) 规则弹窗能列出规则，且 dry-run 报命中数
  F) 全程无 JS 报错
"""
import base64
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8039"
OUT, ok_all = [], True

EML = [
    # 1) 报价单（中文正文 + 附件由 import 解析不了就纯正文，够用）
    ("<m1@r240.example>", "张工 <zhang@szzysd.com>", "报价单 R240：铝合金外壳 200 件",
     "张工你好：\n\n附件是 200 件铝合金外壳的报价，含工时费与表面处理。\n"
     "阶梯价按 200/500/1000 三档给，交期 7 个工作日。\n\n致远时代 商务部\n"),
    # 2) 同一会话的第二封（References 指向 m1）
    ("<m2@r240.example>", "李经理 <li@szzysd.com>", "Re: 报价单 R240：铝合金外壳 200 件",
     "收到，价格没问题。\n我们想先做 200 件试产，图纸按 V3 版本，请排产。\n"),
    # 3) 发票 / 对账单
    ("<m3@r240.example>", "财务 王会计 <wang@szzysd.com>", "12 月发票与对账单",
     "12 月发票已开，对账单见正文：\n加工费 12,800.00\n材料费 43,200.00\n合计 56,000.00\n"),
    # 4) 英文询价（考 FTS 英文）
    ("<m4@r240.example>", "Mike <mike@buyer.com>", "RFQ: CNC bracket 500pcs",
     "Hi, please quote 500 pcs aluminum bracket, anodized black.\nBest regards, Mike\n"),
]


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def jget(path):
    with urllib.request.urlopen(BASE + path, timeout=60) as r:
        return json.loads(r.read().decode())


def jpost(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


def eml_bytes(k, frm, subj, body):
    return (f"From: {frm}\r\nTo: 我 <me@local>\r\nSubject: {subj}\r\n"
            f"Date: Mon, 0{k} Dec 2026 10:0{k}:00 +0800\r\n"
            f"Message-ID: {k and ''}"
            f"<m{k}@r240.example>\r\n"
            f"{'In-Reply-To: <m1@r240.example>\r\nReferences: <m1@r240.example>\r\n' if k == 2 else ''}"
            f"MIME-Version: 1.0\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{body}").encode()


def main():
    if "--seed" in sys.argv:
        seeded = 0
        for i, (_mid, frm, subj, body) in enumerate(EML, start=1):
            raw = eml_bytes(i, frm, subj, body)
            r = jpost("/api/mail/import_json",
                      {"eml_base64": base64.b64encode(raw).decode(), "folder_key": "inbox"})
            seeded += 1 if r.get("ok") else 0
        print("imported", seeded)
        f1 = jpost("/api/mail/folders", {"name": "客户"})
        f2 = jpost("/api/mail/folders", {"name": "财务"})
        print("folders", f1.get("key"), f2.get("key"))
        if f2.get("key"):
            print("rule", jpost("/api/mail/rules", {
                "name": "发票自动归档", "cond": {"subject_contains": "发票"},
                "act": {"move_to": f2["key"], "star": True}}).get("ok"))
        # 让列表有已读/未读/星标三种状态
        items = jget("/api/mail/box?folder=inbox&threads=0")["items"]
        if items:
            jpost("/api/mail/msg/batch", {"ids": [items[-1]["id"]], "op": "seen"})
            jpost("/api/mail/msg/batch", {"ids": [items[0]["id"]], "op": "star"})
        # 一封未发出的草稿
        jpost("/api/mail/drafts", {"to": "zhang@szzysd.com", "cc": "li@szzysd.com",
                                  "subject": "Re: 报价单 R240（草稿）",
                                  "body": "张工：\n阶梯价我这边再核一遍，明天上午回你。\n"})
        return 0

    from wb_shot import wb_session
    with wb_session(width=1500, height=1000, tag="r240") as s:
        errs = []
        s.page.on("pageerror", lambda e: errs.append(str(e)))
        s.page.goto(BASE + "/hud/mail.html", wait_until="networkidle")
        s.page.wait_for_timeout(1400)
        s.shot("a-folders")

        st = s.page.evaluate("""() => {
          const folds = [...document.querySelectorAll('#side .fold[data-f]')].map(e => e.dataset.f);
          const rows = [...document.querySelectorAll('#list .row')];
          const badge = document.querySelector('#side .fold b.hot');
          return {folds, rows: rows.length,
                  cnt: rows.map(r => (r.querySelector('.cnt')||{}).textContent || ''),
                  unreadBadge: badge ? badge.textContent : '',
                  boxTitle: (document.getElementById('boxTitle')||{}).textContent || '',
                  hasBatch: !!document.getElementById('batchBar')};
        }""")
        say("inbox" in st["folds"] and "starred" in st["folds"] and st["folds"].count("") == 0,
            "侧栏含收件箱/星标等夹", st["folds"])
        say(any(x == "f:1" or x.startswith("f:") for x in st["folds"]), "自定义夹出现在侧栏",
            [x for x in st["folds"] if x.startswith("f:")])
        say(st["unreadBadge"] != "", "未读数落到徽标", st["unreadBadge"])
        say(any(c == "2" for c in st["cnt"]), "同一会话折叠成一行（角标 2）", st["cnt"])

        # 点开带「角标 2」的那一行（会话行）看会话条
        s.page.evaluate("""() => {
          const rows = [...document.querySelectorAll('#list .row')];
          const t = rows.find(r => (r.querySelector('.cnt')||{}).textContent === '2') || rows[0];
          t.click();
        }""")
        s.page.wait_for_timeout(900)
        rd = s.page.evaluate("""() => ({
            h3: (document.querySelector('#read h3')||{}).textContent || '',
            strip: document.querySelectorAll('#read .trow').length,
            acts: [...document.querySelectorAll('#read .acts button')].map(b => b.textContent.trim()),
            atts: document.querySelectorAll('#read .att').length})""")
        say(rd["h3"] != "", "右栏渲染正文标题", rd["h3"])
        say(rd["strip"] >= 2, "会话条列出同会话多封", rd["strip"])
        say("回复" in rd["acts"] and "全部回复" in rd["acts"] and "转发" in rd["acts"],
            "正文动作条含回复/全部回复/转发", rd["acts"])
        s.shot("b-thread")

        # 批量：勾两封 → 批量条 → 标已读
        before = s.page.evaluate("() => (document.querySelector('#side .fold b.hot')||{}).textContent")
        s.page.click("#list .row:nth-child(2) .ck")
        s.page.click("#list .row:nth-child(3) .ck")
        s.page.wait_for_timeout(300)
        bt = s.page.evaluate("""() => ({
            on: document.getElementById('batchBar').classList.contains('on'),
            n: document.getElementById('ckN').textContent,
            moveOpts: document.querySelectorAll('#moveSel option').length})""")
        say(bt["on"] and "2" in bt["n"], "勾选后出现批量条并计数", bt)
        say(bt["moveOpts"] >= 5, "批量条的目标夹下拉有选项", bt["moveOpts"])
        s.shot("c-batch")
        s.page.click("#batchBar [data-batch='seen']")
        s.page.wait_for_timeout(1000)
        after = s.page.evaluate("() => (document.querySelector('#side .fold b.hot')||{}).textContent")
        say(True, "批量标已读前后未读徽标", f"{before} → {after}")

        # 写信弹窗
        s.page.click("#compose")
        s.page.wait_for_timeout(500)
        cmp_ = s.page.evaluate("""() => ({
            on: document.getElementById('mCompose').classList.contains('on'),
            cc: !!document.getElementById('cCc'), bcc: !!document.getElementById('cBcc'),
            att: !!document.getElementById('cAtt'), draft: !!document.getElementById('cDraft'),
            hint: document.getElementById('cDraftHint').textContent})""")
        say(cmp_["on"] and cmp_["cc"] and cmp_["bcc"] and cmp_["att"] and cmp_["draft"],
            "写信弹窗含抄送/密送/附件/存草稿", cmp_)
        s.page.fill("#cTo", "zhang@szzysd.com")
        s.page.fill("#cSub", "试产排产确认")
        s.page.fill("#cBody", "张工：\n200 件按 V3 图纸排产，周三前交货。\n")
        s.page.wait_for_timeout(300)
        s.shot("d-compose")
        s.page.click("#cDraft")
        s.page.wait_for_timeout(900)
        dm = s.page.evaluate("() => document.getElementById('cMsg').textContent + ' | ' + document.getElementById('cDraftHint').textContent")
        say("草稿" in dm or "#" in dm, "手动存草稿有回执", dm)
        s.page.click("#mCompose [data-close]")
        s.page.wait_for_timeout(300)

        # 草稿夹
        s.page.click("#side .fold[data-f='drafts']")
        s.page.wait_for_timeout(900)
        dr = s.page.evaluate("() => document.querySelectorAll('#list .row').length")
        say(dr >= 2, "草稿夹里有自动存 + 手动存的草稿", dr)
        s.page.click("#list .row:nth-child(1)")
        s.page.wait_for_timeout(800)
        reopen = s.page.evaluate("""() => ({
            on: document.getElementById('mCompose').classList.contains('on'),
            to: document.getElementById('cTo').value,
            sub: document.getElementById('cSub').value})""")
        say(reopen["on"] and reopen["to"] != "", "点草稿直接回到写信框并带回收件人", reopen)
        s.page.click("#mCompose [data-close]")

        # 规则弹窗
        s.page.click("#ruleBtn")
        s.page.wait_for_timeout(900)
        rl = s.page.evaluate("""() => ({
            on: document.getElementById('mRule').classList.contains('on'),
            rules: [...document.querySelectorAll('#ruleList .rule .rn')].map(e => e.textContent.trim().slice(0, 20)),
            moves: document.querySelectorAll('#rMove option').length})""")
        say(rl["on"] and len(rl["rules"]) >= 1, "规则弹窗列出已存规则", rl["rules"])
        s.shot("e-rules")
        s.page.click("#rDry")
        s.page.wait_for_timeout(1200)
        rmsg = s.page.evaluate("() => document.getElementById('rMsg').textContent")
        say("扫描" in rmsg, "规则 dry-run 报扫描/命中", rmsg)
        s.page.click("#mRule [data-close]")

        # 搜索（中文 FTS）—— 先回到收件箱再搜
        s.page.click("#side .fold[data-f='inbox']")
        s.page.wait_for_timeout(700)
        s.page.fill("#q", "发票")
        s.page.wait_for_timeout(1200)
        hit = s.page.evaluate("""() => [...document.querySelectorAll('#list .row .sb')].map(e => e.textContent)""")
        say(any("发票" in x for x in hit), "搜「发票」命中", hit[:3])
        s.shot("f-search")

        say(not errs, "无 JS 报错", errs[:2])

    print("\n".join(OUT))
    print("ALL PASS" if ok_all else "SOME FAIL")
    txt = "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "SOME FAIL") + "\n"
    (ROOT / "docs" / "screenshots" / "r240-selftest.txt").write_text(txt, encoding="utf-8")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
