import os, sys

LOG = os.path.expanduser(os.getenv("WORKBENCH_WORKSPACE", "~/.ai-workbench") + "/logs/tray.log")

def main():
    if not os.path.exists(LOG):
        print("[WARN] 暂无托盘日志:", LOG)
        return 0
    text = open(LOG, encoding="utf-8", errors="ignore").read()
    errors = [l for l in text.splitlines() if "ERROR" in l or "Traceback" in l]
    print(f"托盘日志 {len(text.splitlines())} 行，错误 {len(errors)} 行")
    for e in errors[-10:]:
        print(" ", e)
    return 1 if errors else 0

if __name__ == "__main__":
    sys.exit(main())
