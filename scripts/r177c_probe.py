"""用库里真实账号测 IMAP/SMTP 登录（加了 IMAP ID 之后），不打印任何授权码。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import get_conn
from app import mail_api as M

with get_conn() as c:
    acc = c.execute("SELECT * FROM mail_accounts ORDER BY id DESC LIMIT 1").fetchone()
if not acc:
    print("没有账号")
    sys.exit(1)
acc = dict(acc)
print("account:", acc["email"], acc["provider"], "secret_len=", len(acc["secret_enc"]))
t = M._probe(acc)
print("IMAP:", t["imap"])
print("SMTP:", t["smtp"])
print("ALL_OK:", t["ok"])
