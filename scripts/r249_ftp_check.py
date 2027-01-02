"""R249 真 FTP 往返：起一个本地 FTP 服务器，用工作台的连接器连上去列目录、拉文件，
并验证「远程那份原地不动、本地同名加 (2)」。

pyftpdlib 只在本机 2121 端口跑，跑完就关；它只在测试里用，不是运行时依赖。

用法：python scripts/r249_ftp_check.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

SRV_ROOT = Path(tempfile.mkdtemp(prefix="wb_r249_ftp_", dir="D:\\wbshots"))
LOCAL_ROOT = Path(tempfile.mkdtemp(prefix="wb_r249_local_", dir="D:\\wbshots"))
os.environ["WORKBENCH_FS_ROOTS"] = str(LOCAL_ROOT)
os.environ["WORKBENCH_WORKSPACE"] = str(SRV_ROOT / "_ws")
os.environ.setdefault("ALLOW_X_USER_ID", "true")

# 服务器上放一棵小树
(SRV_ROOT / "pub").mkdir()
(SRV_ROOT / "pub" / "spec.txt").write_text("远程规格书 v1\n", encoding="utf-8")
(SRV_ROOT / "pub" / "drawing.step").write_bytes(b"STEP" * 500)
(SRV_ROOT / "pub" / "inner").mkdir()
(SRV_ROOT / "pub" / "inner" / "note.md").write_text("# 子目录里的一份说明\n", encoding="utf-8")

from pyftpdlib.authorizers import DummyAuthorizer  # noqa: E402
from pyftpdlib.handlers import FTPHandler  # noqa: E402
from pyftpdlib.servers import FTPServer  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from app.db import apply_migrations  # noqa: E402

apply_migrations()
from app.main import app  # noqa: E402

c = TestClient(app)
ok, bad = [], []


def chk(name, cond, detail=""):
    (ok if cond else bad).append(name)
    print(("PASS " if cond else "FAIL ") + name + (" " + str(detail) if detail else ""))


def serve():
    auth = DummyAuthorizer()
    auth.add_user("wb", "wb-pass", str(SRV_ROOT), perm="elr")
    h = FTPHandler
    h.authorizer = auth
    h.passive_ports = range(2130, 2140)
    srv = FTPServer(("127.0.0.1", 2121), h)
    threading.Thread(target=srv.serve_forever, kwargs={"timeout": 0.2}, daemon=True).start()
    return srv


srv = serve()
time.sleep(0.8)

r = c.post("/api/fm/conns", json={"name": "本地测试 FTP", "proto": "ftp", "host": "127.0.0.1",
                                  "port": 2121, "username": "wb", "secret": "wb-pass",
                                  "root_path": "/pub", "passive": True})
cid = r.json().get("id")
chk("conn saved", bool(cid), r.text[:120])

t = c.post(f"/api/fm/conns/{cid}/test").json()
chk("ftp test ok", t.get("ok") is True, t)

d = c.get(f"/api/fm/conns/{cid}/list", params={"path": "/pub"}).json()
names = sorted(e["name"] for e in d.get("entries", []))
chk("ftp list", "spec.txt" in names and "inner" in names, names)

# 导入单文件
p = c.post(f"/api/fm/conns/{cid}/pull", json={"remote_paths": ["/pub/spec.txt"],
                                             "local_dir": str(LOCAL_ROOT)}).json()
chk("ftp pull file", (LOCAL_ROOT / "spec.txt").is_file()
    and (LOCAL_ROOT / "spec.txt").read_text(encoding="utf-8").startswith("远程规格书"),
    p.get("failed"))
chk("remote untouched", (SRV_ROOT / "pub" / "spec.txt").is_file())

# 再导入一次：本地同名要加 (2)，不覆盖
c.post(f"/api/fm/conns/{cid}/pull", json={"remote_paths": ["/pub/spec.txt"],
                                          "local_dir": str(LOCAL_ROOT)})
chk("pull dedupe", (LOCAL_ROOT / "spec (2).txt").is_file(),
    sorted(x.name for x in LOCAL_ROOT.iterdir()))

# 导目录（含子目录）
p = c.post(f"/api/fm/conns/{cid}/pull", json={"remote_paths": ["/pub/inner"],
                                             "local_dir": str(LOCAL_ROOT), "recurse": True}).json()
chk("ftp pull dir", (LOCAL_ROOT / "inner" / "note.md").is_file(), p.get("failed"))
chk("server dir untouched", (SRV_ROOT / "pub" / "inner" / "note.md").is_file())

# 坏密码要老实失败
c.post("/api/fm/conns", json={"id": cid, "name": "x", "proto": "ftp", "host": "127.0.0.1",
                              "port": 2121, "username": "wb", "secret": "wrong",
                              "root_path": "/pub", "passive": True})
t = c.post(f"/api/fm/conns/{cid}/test").json()
chk("bad password reported", t.get("ok") is False and "530" in str(t.get("error")), t.get("error"))

srv.close_all()
print("\n== %d passed, %d failed ==" % (len(ok), len(bad)))
for b in bad:
    print(" - " + b)
shutil.rmtree(str(SRV_ROOT), ignore_errors=True)
shutil.rmtree(str(LOCAL_ROOT), ignore_errors=True)
sys.exit(1 if bad else 0)
