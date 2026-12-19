import hashlib, json, os, sys, urllib.request
sys.path.insert(0, os.getcwd())

BASE = os.getenv("WORKBENCH_API_URL", "http://127.0.0.1:8000")


def post(path, payload):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def build_pipeline(name="demo-effect", version="1.0.0"):
    body = json.dumps({"name": name, "version": version, "nodes": ["spawn", "move", "emit"]},
                      sort_keys=True).encode()
    content_hash = hashlib.sha256(body).hexdigest()
    installed = post("/api/effects/install", {"effect_id": name, "version": version,
                                              "name": name, "content_hash": content_hash})
    return {"effect": installed, "content_hash": content_hash}

if __name__ == "__main__":
    print(json.dumps(build_pipeline(), ensure_ascii=False, indent=2))
