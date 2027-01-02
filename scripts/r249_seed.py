"""R249 种子：造一棵「像真在用」的目录树，给截图与手测用。

不写进仓库的数据目录，全部落在 D:\\wbshots\\r249ws\\files（随手可删）。
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(r"D:\wbshots\r249ws\files")

TREE = {
    "图纸": {
        "A-1023 上盖 v3.step": b"STEP-fake",
        "A-1023 上盖 v3.stl": b"S" * 4000,
        "B-2048 底座.dwg": b"DWG" * 900,
        "装配说明.md": "# 装配说明\n\n1. 先装底座\n2. 再压上盖\n3. 扭矩 2.4 N·m\n",
    },
    "报价单": {
        "2026-12 铝件 200 件.xlsx": b"XLSX" * 3000,
        "2026-12 铝件 200 件 报价.pdf": b"%PDF-1.4 fake",
        "客户清单.csv": "客户,金额,状态\n致远时代,128000,已确认\n华南精工,46900,待确认\n".encode(),
    },
    "归档": {"2026-11": {}, "2026-10": {}},
    "下载": {
        "gongcha-logo.png": b"\x89PNG\r\n\x1a\n" + b"P" * 2000,
        "会议录音 2027-01-02.mp3": b"ID3" + b"A" * 9000,
        "site-backup.zip": b"PK" + b"Z" * 50000,
        "readme.txt": "这是从服务器拉下来的旧备份说明。\n".encode(),
    },
    "程序": {"cnc-plan.exe": b"MZ" + b"E" * 7000, "notes.py": b"print('hello')\n"},
}
FILES_AT_ROOT = {
    "工作台说明.md": "# 文件页怎么用\n\n- 双击文件夹进去\n- 右键有全部动作\n- 删除只进回收站\n",
    "2027 计划.txt": "一月：文件管理器 / 二月：财务对账 / 三月：门牌号链\n".encode(),
}


def build():
    if ROOT.exists():
        shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True)
    for name, body in FILES_AT_ROOT.items():
        (ROOT / name).write_bytes(body if isinstance(body, bytes) else body.encode())
    for d, files in TREE.items():
        p = ROOT / d
        p.mkdir(parents=True, exist_ok=True)
        for f, body in files.items():
            target = p / f
            if isinstance(body, dict):          # 嵌套的空目录
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.write_bytes(body if isinstance(body, bytes) else body.encode())
    # 造一点时间差，好让「修改时间」列看起来真实
    import time
    t = time.time()
    for i, f in enumerate(sorted(ROOT.rglob("*"))):
        if f.is_file():
            os.utime(f, (t - i * 36000, t - i * 36000))
    n = sum(1 for f in ROOT.rglob("*") if f.is_file())
    print(f"seeded {n} files under {ROOT}")
    return ROOT


if __name__ == "__main__":
    os.environ["WORKBENCH_FS_ROOTS"] = str(ROOT)
    build()
