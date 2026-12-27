"""分别测 163 的 POP3S(995) 与 IMAPS(993) 登录，判断到底哪个服务没开。不打印授权码。"""
import imaplib
import poplib
import ssl
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import get_conn
from app import mail_api as M

with get_conn() as c:
    acc = dict(c.execute("SELECT * FROM mail_accounts ORDER BY id DESC LIMIT 1").fetchone())
user, pw = acc["username"] or acc["email"], M._dec(acc["secret_enc"])
ctx = ssl.create_default_context()

print("== POP3S 995 ==")
try:
    p = poplib.POP3_SSL("pop.163.com", 995, context=ctx, timeout=20)
    p.user(user)
    r = p.pass_(pw)
    n, sz = p.stat()
    print("POP3 OK:", r, "msgs=", n, "size=", sz)
    print("uidl sample:", p.uidl().splitlines()[:3])
    p.quit()
except Exception as e:
    print("POP3 失败:", type(e).__name__, e)

print("== IMAPS 993 (ID + login) ==")
try:
    conn = imaplib.IMAP4_SSL("imap.163.com", 993, ssl_context=ctx, timeout=20)
    M._imap_id(conn)
    conn.login(user, pw)
    typ, dat = conn.select("INBOX", readonly=True)
    print("IMAP OK:", typ, dat)
    print("search:", conn.uid("search", None, "ALL")[1][0][:120])
    conn.logout()
except Exception as e:
    print("IMAP 失败:", type(e).__name__, e)
