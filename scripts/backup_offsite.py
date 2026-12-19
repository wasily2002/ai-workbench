import argparse, os, sys, time
sys.path.insert(0, os.getcwd())
from app.backup import simple_backup

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", default=os.getenv("OFFSITE_BUCKET", ""))
    a = ap.parse_args()
    path = simple_backup()
    print("本地备份:", path)
    if not a.dest:
        print("[WARN] 未配置 OFFSITE_BUCKET，跳过异地同步")
        return 0
    target = os.path.join(a.dest, os.path.basename(path))
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    with open(path, "rb") as src, open(target, "wb") as dst:
        dst.write(src.read())
    print("异地副本:", target)
    return 0

if __name__ == "__main__":
    sys.exit(main())
