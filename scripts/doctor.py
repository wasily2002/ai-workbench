import os, sys
sys.path.insert(0, os.getcwd())

VERSION_RULE = "本地 3.12 可用 / CI 固定 3.11 / 生产统一 3.11，禁止 3.13"


def check(label, fn):
    try: print(f"[OK] {label}: {fn()}"); return True
    except Exception as e: print(f"[FAIL] {label}: {e}"); return False


def check_python_version():
    v = sys.version_info
    if v < (3, 11):
        print(f"[FAIL] Python {v.major}.{v.minor} < 3.11（{VERSION_RULE}）")
        return False
    print(f"[OK] python version: {v.major}.{v.minor}.{v.micro}")
    if v >= (3, 13):
        print(f"[WARN] Python {v.major}.{v.minor}: PyMuPDF/pytesseract 轮子可能不全（{VERSION_RULE}）")
    return True


def main():
    ok = check_python_version()
    ok &= check("workspace", lambda: os.path.expanduser(os.getenv("WORKBENCH_WORKSPACE", "~/.ai-workbench")))
    for mod in ["fastapi", "uvicorn", "cryptography", "jieba"]:
        try: __import__(mod)
        except ImportError: print(f"[WARN] missing {mod}")
    try: __import__("pymupdf")
    except ImportError: print("[WARN] pymupdf not installed")
    try: __import__("pystray")
    except ImportError: print("[WARN] pystray not installed")
    try:
        from app.db import DB_PATH, migration_status
        st = migration_status()
        print(f"[OK] db: {DB_PATH} applied={len(st['applied'])} pending={len(st['pending'])}")
    except Exception as e:
        print(f"[WARN] db not ready: {e}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
