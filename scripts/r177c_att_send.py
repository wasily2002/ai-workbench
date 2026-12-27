"""造一封真带附件的信发给自己，验证「真信 + 附件下载」端到端。"""
import io
import smtplib
import ssl
import sys
import time
import urllib.request
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import get_conn
from app import mail_api as M

with get_conn() as c:
    acc = dict(c.execute("SELECT * FROM mail_accounts ORDER BY id DESC LIMIT 1").fetchone())

subj = "R177c 附件自测 %d" % int(time.time())
csv = ("工序,设备,工时(min),刀具\n"
       "下料,带锯床,6.5,M42 锯条\n"
       "粗铣,立式加工中心 VMC850,14.2,φ12 四刃立铣刀\n"
       "精铣,立式加工中心 VMC850,9.8,φ6 球刀\n"
       "钻孔,立加+钻夹头,5.1,φ8 麻花钻\n"
       "去毛刺,钳工台,3.0,锉刀\n").encode("utf-8-sig")

_logo = Path(r"D:\wbshots\cid-logo.png")
png = _logo.read_bytes()

msg = EmailMessage()
msg["From"] = acc["email"]
msg["To"] = acc["email"]
msg["Subject"] = subj
msg["Date"] = __import__("email.utils", fromlist=["x"]).formatdate(localtime=False)
msg.set_content("这封是附件自测信。\n\n附件一：工序卡.csv（5 道工序）\n附件二：r177c-logo.png（16x16 样本）\n\n点开附件能下载到本地，说明真信附件链路是通的。")
msg.add_attachment(csv, maintype="text", subtype="csv", filename="工序卡.csv")
msg.add_attachment(png, maintype="image", subtype="png", filename="r177c-logo.png")

host, port = acc["smtp_host"], int(acc["smtp_port"] or 465)
user, pw = acc["username"] or acc["email"], M._dec(acc["secret_enc"])
s = smtplib.SMTP_SSL(host, port, timeout=30, context=ssl.create_default_context())
try:
    s.login(user, pw)
    s.send_message(msg, to_addrs=[acc["email"]])
finally:
    try:
        s.quit()
    except Exception:
        pass
print("SEND OK", subj, "| csv", len(csv), "B | png", len(png), "B")

added, proto, err = M._sync_account(acc, limit=8)
print("sync:", proto, "added:", added)
with get_conn() as c:
    row = c.execute("SELECT id, has_att FROM mail_msgs WHERE subject LIKE ? ORDER BY id DESC LIMIT 1",
                    (subj + "%",)).fetchone()
    print("msg:", dict(row) if row else None)
    if row:
        atts = [dict(x) for x in c.execute(
            "SELECT id, filename, mime, size FROM mail_atts WHERE msg_id=?", (row["id"],)).fetchall()]
        for a in atts:
            print("  att #%s %s %s %sB" % (a["id"], a["filename"], a["mime"], a["size"]))
        # 走 HTTP 下载验证
        for a in atts:
            url = "http://127.0.0.1:8013/api/mail/att/%s" % a["id"]
            try:
                rsp = urllib.request.urlopen(url, timeout=20)
                body = rsp.read()
                print("  GET %s -> %s %dB" % (url.split("/")[-1], rsp.status, len(body)))
            except Exception as e:
                print("  GET FAIL", e)
