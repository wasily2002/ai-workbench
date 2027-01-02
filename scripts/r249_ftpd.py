"""R249 取证用：本机跑一个只读 FTP（127.0.0.1:2121，账号 wb / wb-pass），
根目录 D:\\wbshots\\r249ws\\remote。只在截图/手测时临时起，跑完 terminate。

pyftpdlib 是测试期依赖，不是工作台运行时依赖。
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.handlers import FTPHandler
from pyftpdlib.servers import FTPServer

ROOT = Path(r"D:\wbshots\r249ws\remote")

FILES = {
    "pub/spec-A1023 上盖 规格书.md": "# 规格书 A1023 上盖\n\n材料 6061-T6，表面阳极氧化。\n",
    "pub/2026-12 铝件 报价单.pdf": b"%PDF-1.4 remote-fake",
    "pub/backup/site-2026-12.zip": b"PK" + b"Z" * 20000,
    "pub/backup/readme.txt": "服务器上的旧备份说明。\n".encode(),
}


def build():
    for rel, body in FILES.items():
        p = ROOT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body if isinstance(body, bytes) else body.encode())


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    build()
    auth = DummyAuthorizer()
    auth.add_user("wb", "wb-pass", str(ROOT), perm="elr")
    handler = FTPHandler
    handler.authorizer = auth
    handler.passive_ports = range(2130, 2140)
    server = FTPServer(("127.0.0.1", 2121), handler)
    print("FTP up on 127.0.0.1:2121, root", ROOT, flush=True)
    try:
        server.serve_forever(timeout=0.3)
    except KeyboardInterrupt:
        pass
