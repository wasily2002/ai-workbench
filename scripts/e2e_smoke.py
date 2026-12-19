import os, sys, urllib.request, json
sys.path.insert(0, os.getcwd())
try:
    with urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=5) as r:
        print(json.loads(r.read()))
except Exception as e:
    print("server not running:", e); sys.exit(1)
