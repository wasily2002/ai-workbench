# -*- coding: utf-8 -*-
"""R248 截图用种子：造一个「像真的」邮箱对话场景（不连任何真实服务器）。

做出来的东西：
  · 一个邮箱账号（example.com，不是真账号，保证不会误发）
  · 三条对话：一条客户询价（AI 已回）、一条同事问进度（AI 已回两轮）、
    一条私人约饭（**不**符合自动回信条件，用来看「仅收不发」的标记）
  · 把邮件池灌好，再用 mail_driver.ingest() 走真实归集逻辑，不手插会话表
"""
from __future__ import annotations

import os

os.environ.setdefault("PYTHONPATH", r"D:\wasily-work\ai-workbench")

from app.db import get_conn, apply_migrations
from app import mail_driver


def msg(conn, aid, subject, body, *, who, name, direction="in", when="2027-01-02T09:00:00+00:00"):
    folder = "sent" if direction == "out" else "inbox"
    from_addr = aid and ("me@example.com" if direction == "out" else who)
    cur = conn.execute(
        """INSERT INTO mail_msgs(account_id, folder, uid, msgid, from_addr, from_name, to_addrs,
             subject, sent_at, snippet, body_text, seen)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,1)""",
        (aid, folder, f"seed-{abs(hash((subject, body, direction))) % 10**12}", f"<seed-{abs(hash(body)) % 10**12}@example.com>",
         from_addr, ("我" if direction == "out" else name),
         (who if direction == "out" else "me@example.com"), subject, when,
         (body or "")[:80].replace("\n", " "), body))
    return cur.lastrowid


def main():
    apply_migrations()
    with get_conn() as c:
        c.execute("DELETE FROM mail_conv_msgs")
        c.execute("DELETE FROM mail_convs")
        c.execute("DELETE FROM mail_accounts")
        c.execute("DELETE FROM mail_msgs")
        aid = c.execute(
            """INSERT INTO mail_accounts(label,email,provider,imap_host,imap_port,imap_ssl,
                 smtp_host,smtp_port,smtp_mode,username,secret_enc,last_sync_at)
               VALUES ('张工','me@example.com','custom','imap.example.com',993,1,
                 'smtp.example.com',465,'ssl','me@example.com','seed','2027-01-02T09:40:00+00:00')""").lastrowid

        # ① 客户询价：带 [WB] 标记，AI 回了一封
        msg(c, aid, "铝件 200 件报价 [WB]", "张工您好：\n附件是这批铝件的图纸，200 件，"
            "希望下周能看到报价和交期。\n—— 客户 王磊", who="wang@client-example.com", name="王磊",
            when="2027-01-02T09:02:00+00:00")
        msg(c, aid, "Re: 铝件 200 件报价 [WB]", "王磊您好，收到了。这批 200 件我看过图纸，"
            "按 6061 铝、三轴加工走，单价和交期我核完今天下午发您一版正式报价。",
            who="wang@client-example.com", name="王磊", direction="out",
            when="2027-01-02T09:06:00+00:00")

        # ② 同事问进度：带 [WB]，两轮
        msg(c, aid, "排产进度 [WB]", "张工，三号线的排产表今天能给我吗？明早要给客户确认。",
            who="liu@example.com", name="刘颖", when="2027-01-02T09:20:00+00:00")
        msg(c, aid, "Re: 排产进度 [WB]", "刘颖，表在做，今天 18:00 前发你，先按三号线满负荷那版。",
            who="liu@example.com", name="刘颖", direction="out", when="2027-01-02T09:26:00+00:00")
        msg(c, aid, "Re: 排产进度 [WB]", "好，另外把二号线检修那两天也标进去。",
            who="liu@example.com", name="刘颖", when="2027-01-02T09:35:00+00:00")

        # ③ 私人邮件：不带标记 —— 应该显示「仅收不发」
        msg(c, aid, "周末一起吃个饭", "老张，周六中午有空吗？带上孩子一起。",
            who="friend@example.com", name="老朋友", when="2027-01-02T09:38:00+00:00")

        c.commit()

    r = mail_driver.ingest(limit=50)
    mail_driver.save_cfg({"enabled": True, "allow_mode": "tag", "subject_tag": "[WB]",
                          "max_turns": 6, "interval_sec": 120,
                          "signature": "（此回复由 AI 工作台自动发出，直接回这封邮件即可继续对话）"})
    with get_conn() as c:
        convs = c.execute("SELECT id, subject, peer_addr FROM mail_convs ORDER BY id").fetchall()
    print("ingest:", r)
    for x in convs:
        print("conv:", x["id"], x["subject"], "|", x["peer_addr"], "|",
              mail_driver.should_drive(x["peer_addr"], x["subject"]))


if __name__ == "__main__":
    main()
