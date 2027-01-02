# -*- coding: utf-8 -*-
"""R250 取证用演示数据：造一批「看起来像真的」邮件 + 一个已连通账号 + 默认签名。

只用临时库（WB_WORKSPACE 指到 D:\wbshots\r250ws），不碰你真实的邮件库。
跑法：
    $env:WORKBENCH_WORKSPACE='D:\wbshots\r250ws'
    $env:WB_ROOTS='D:\wbshots\r250ws\files'
    .\.venv\Scripts\python.exe scripts\r250_seed.py
"""
from __future__ import annotations

import os
import shutil
import struct
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

WS = Path(os.environ.get("WORKBENCH_WORKSPACE") or r"D:\wbshots\r250ws")
ROOT = Path(os.environ.get("WB_ROOTS") or (WS / "files"))
ATT = WS / "att"

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def make_png(path: Path, w: int = 640, h: int = 360, tint=(70, 130, 220)):
    """画一张带渐变的示意图，够当「图纸缩略图」看。"""
    rows = b""
    for y in range(h):
        row = b"\x00"
        for x in range(w):
            r = int(tint[0] * (0.5 + 0.5 * x / w))
            g = int(tint[1] * (0.6 + 0.4 * y / h))
            b = min(255, tint[2] + int(40 * y / h))
            if 40 < x < w - 40 and 40 < y < h - 40 and (x - w // 2) ** 2 / (w / 2 - 40) ** 2 + \
                    (y - h // 2) ** 2 / (h / 2 - 40) ** 2 < 1:
                r, g, b = 240, 246, 255
            row += bytes((r, g, b))
        rows += row

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(PNG_SIG + chunk(b"IHDR", ihdr) +
                     chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


def main():
    for d in (WS / ".ai-workbench", ATT, ROOT):
        d.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("WORKBENCH_WORKSPACE", str(WS))
    os.environ.setdefault("WORKBENCH_FS_ROOTS", str(ROOT))

    from app.db import apply_migrations, get_conn
    from app import mail_api as MA
    from app import mail_workbench as MW
    from app import mail_client as MC

    apply_migrations()
    now = datetime.now(timezone.utc)

    def ts(minutes_ago):
        return (now - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")

    with get_conn() as c:
        c.execute("DELETE FROM mail_atts")
        c.execute("DELETE FROM mail_msgs")
        c.execute("DELETE FROM mail_folders")
        c.execute("DELETE FROM mail_accounts")
        c.execute("DELETE FROM mail_contacts")
        c.execute("DELETE FROM mail_signatures")
        c.execute("DELETE FROM mail_fts")
        c.commit()

    with get_conn() as c:
        cur = c.execute(
            """INSERT INTO mail_accounts(label,email,provider,imap_host,imap_port,imap_ssl,
                 smtp_host,smtp_port,smtp_mode,username,secret_enc,last_sync_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("工作邮箱", "zhang@szzysd.com", "exmail", "imap.exmail.qq.com", 993, 1,
             "smtp.exmail.qq.com", 465, "ssl", "zhang@szzysd.com",
             MA._enc("demo-secret"), ts(12)))
        acc = cur.lastrowid
        c.commit()

    make_png(ATT / "装配示意图.png")
    (ATT / "报价说明.txt").write_text(
        "铝件 200 件 · 交期 12 天\n单价按 6061 材质、机时费率 68 元/时试算。\n", encoding="utf-8")

    rows = [
        # (folder, from_name, from_addr, subject, minutes_ago, seen, starred, att, html, snippet)
        ("inbox", "许薇", "xuwei@szzysd.com", "本周排产与报价单确认", 25, 0, 1, ["装配示意图.png"],
         "<p>张工：</p><p>附件是这周的排产与图纸，麻烦核一下 <b>200 件铝件</b> 的交期。</p>"
         "<ul><li>周三前出首件</li><li>周五整批交付</li></ul><p>许薇</p>", "附件是这周的排产与图纸"),
        ("inbox", "刘颖", "liuying@szzysd.com", "回复：报价说明补充", 70, 0, 0, ["报价说明.txt"],
         None, "报价单里的机时费率我按 68 元算的"),
        ("inbox", "财务共享中心", "ap@szzysd.com", "9 月对账单", 180, 1, 0, [],
         "<p>本月对账明细见系统，合计 <b>¥46,800.00</b>。</p>", "本月对账明细见系统"),
        ("inbox", "系统通知", "no-reply@workbench.local", "你的门牌号已上链", 300, 1, 0, [],
         None, "门牌号 zy:szzysd:12 已写入第 3 个区块"),
        ("inbox", "Gerry Tan", "gerry@aleefpaws.com", "Bamban sample schedule", 1400, 1, 1, [],
         "<p>Hi Zhang,</p><p>The sample of <i>Bamban</i> will be ready next Tuesday.</p>", "sample ready next Tuesday"),
        ("inbox", "招聘平台", "jobs@example.com", "本周与你相关的 6 个机会", 2600, 1, 0, [],
         None, "软件架构师 · 深圳 · 30-45K"),
        ("inbox", "可疑发件人", "billing@szzysd-pay.com", "【重要】账户即将冻结，请立即验证", 60, 0, 0, [],
         "<p>请点击链接验证账户，否则 24 小时内冻结。</p>", "请立即验证账户"),
        ("sent", "我", "zhang@szzysd.com", "回复：报价单 v3", 90, 1, 0, [],
         "<p>按 200 件报，含税单价 <b>¥86.40</b>，交期 12 天。</p>", "按 200 件报，含税单价 86.40"),
        ("sent", "我", "zhang@szzysd.com", "Re: Bamban sample schedule", 1300, 1, 0, [],
         None, "Noted, we will confirm the tooling by Friday."),
        ("trash", "广告", "promo@spam.example", "双十一模具折扣", 4000, 1, 0, [],
         None, "模具全场 5 折"),
    ]
    with get_conn() as c:
        for (folder, fn, fa, subj, mins, seen, star, atts, html, snip) in rows:
            cur = c.execute(
                """INSERT INTO mail_msgs(account_id,folder,folder_key,uid,msgid,from_addr,from_name,
                     to_addrs,subject,sent_at,snippet,body_text,body_html,seen,starred,has_att,size)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (acc, folder, folder, "u%d" % (mins), "<%d@demo>" % mins, fa, fn,
                 "zhang@szzysd.com", subj, ts(mins), snip,
                 (html or "").replace("<p>", "").replace("</p>", "\n").replace("<b>", "")
                 .replace("</b>", "").replace("<ul>", "").replace("</ul>", "")
                 .replace("<li>", "· ").replace("</li>", "\n").replace("<i>", "")
                 .replace("</i>", "") or snip,
                 html, seen, star, 1 if atts else 0, 2400 + mins))
            mid = cur.lastrowid
            for i, name in enumerate(atts):
                p = ATT / name
                mime = "image/png" if p.suffix == ".png" else "text/plain"
                c.execute("""INSERT INTO mail_atts(msg_id,idx,filename,mime,size,path)
                             VALUES (?,?,?,?,?,?)""",
                          (mid, i, name, mime, p.stat().st_size, str(p)))
            MW.index_msg(c, mid)
        c.commit()

    # 会话：同一 thread 的 3 封（主题相同 → _thread_for 会归到一起）
    with get_conn() as c:
        for i, (who, mins) in enumerate([("许薇", 220), ("我", 200), ("许薇", 150)]):
            fol = "sent" if who == "我" else "inbox"
            cur = c.execute(
                """INSERT INTO mail_msgs(account_id,folder,folder_key,uid,msgid,from_addr,from_name,
                     to_addrs,subject,sent_at,snippet,body_text,seen)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1)""",
                (acc, fol, fol, "t%d" % i, "<t%d@demo>" % i,
                 "zhang@szzysd.com" if who == "我" else "xuwei@szzysd.com", who,
                 "zhang@szzysd.com", "铝件 200 件报价", ts(mins),
                 "来回第 %d 封" % (i + 1), "来回第 %d 封" % (i + 1)))
            c.commit()
            MW.index_msg(c, cur.lastrowid)
        c.commit()
    MW.reindex_all()

    # 默认签名 + 两个联系人
    MC.sig_save({"name": "正式签名",
                 "html": "<p>张铁铮 · 机械设计/软件架构<br>深圳市致远时代制造有限公司<br>"
                         "手机 138-0000-0000 · zhang@szzysd.com</p>",
                 "is_default": True})
    MC.sig_save({"name": "短签名", "html": "<p>张铁铮 · 致远时代</p>"})
    MC.contact_add("xuwei@szzysd.com", "许薇")
    MC.contact_add("liuying@szzysd.com", "刘颖")
    MC.contact_add("gerry@aleefpaws.com", "Gerry Tan")

    # 一个自定义文件夹 + 一封归档信，验证「移动/文件夹」这条路
    r = MW.folder_add("报价归档")
    with get_conn() as c:
        c.execute("UPDATE mail_msgs SET folder_key=? WHERE subject LIKE '%报价单 v3%'", (r["key"],))
        c.commit()

    print("seeded ->", WS)
    print("accounts  =", len(MC.sig_list()["items"]), "signatures")
    from app.mail_workbench import folder_list
    for f in folder_list()["items"]:
        print("  %-8s %-6s total=%-3s unread=%s" % (f["key"], f["kind"], f["total"], f["unread"]))


if __name__ == "__main__":
    main()
