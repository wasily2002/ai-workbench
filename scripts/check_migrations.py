import os, re, sys
sys.path.insert(0, os.getcwd())
from pathlib import Path

MIG = Path("app/migrations")

# Windows CI 默认 GBK/cp1252 控制台会把中文输出打成 UnicodeEncodeError，这里显式切 UTF-8。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# 历史遗留的编号空洞：属于产品决策留白，不是漏文件。
# 新增空洞时不要往这里加，应补齐迁移；这里仅登记既成事实。
KNOWN_GAPS = {
    52: "052 编号历史上未使用（053 起为宇宙/多租户阶段），保留空号以避免与已部署库的版本号冲突",
}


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
        if i not in seen and i not in KNOWN_GAPS:
            bad.append(f"缺号: {i:03d}")
    print(f"迁移文件 {len(names)} 个，最大编号 {prev}")
    for i, why in sorted(KNOWN_GAPS.items()):
        if i not in seen:
            print(f"  [SKIP] 已知空号 {i:03d}：{why}")
    for b in bad:
        print("  [FAIL]", b)
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
