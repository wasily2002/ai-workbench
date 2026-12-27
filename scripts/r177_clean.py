"""清理 r177 截图用的演示邮件（uid=DEMO-177）与其附件目录。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import shutil

from app.db import get_conn
from app import mail_api as M

with get_conn() as c:
    ids = [r[0] for r in c.execute("SELECT id FROM mail_msgs WHERE uid='DEMO-177'").fetchall()]
    for i in ids:
        c.execute("DELETE FROM mail_atts WHERE msg_id=?", (i,))
        c.execute("DELETE FROM mail_msgs WHERE id=?", (i,))
        shutil.rmtree(M._att_dir(i), ignore_errors=True)
    c.execute("DELETE FROM mail_accounts WHERE label='演示邮箱'")
    c.commit()
print("cleaned demo msgs:", ids)
