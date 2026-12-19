import os, re, sys
sys.path.insert(0, os.getcwd())
from pathlib import Path

MIG = Path("app/migrations")

def main():
    names = sorted(p.name for p in MIG.glob("*.sql"))
    bad = []
    seen = set()
    prev = 0
    for n in names:
        m = re.match(r"^(\d+)_", n)
        if not m:
            bad.append(f"命名不合规: {n}")
            continue
        v = int(m.group(1))
        if v in seen:
            bad.append(f"编号重复: {v}")
        seen.add(v)
        if v < prev:
            bad.append(f"顺序倒挂: {n}")
        prev = v
    for i in range(1, prev + 1):
        if i not in seen:
            bad.append(f"缺号: {i:03d}")
    print(f"迁移文件 {len(names)} 个，最大编号 {prev}")
    for b in bad:
        print("  [FAIL]", b)
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
