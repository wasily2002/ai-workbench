"""本地守护进程：生成/复用节点身份，应用迁移，announce 到 DHT，然后起 API。

用法：
    .\.venv\Scripts\python.exe daemon\main.py
首次运行会在 `~/.ai-workbench/` 下生成 `node_id` 与 `node_token`，
并通过 `WORKBENCH_NODE_ID` / `WORKBENCH_NODE_TOKEN` 注入当前进程（子进程继承）。
"""
import os
import sys
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

NODE_ID_PATH = os.path.expanduser("~/.ai-workbench/node_id")
NODE_TOKEN_PATH = os.path.expanduser("~/.ai-workbench/node_token")


def ensure_node_identity():
    os.makedirs(os.path.dirname(NODE_ID_PATH), exist_ok=True)
    if not os.path.exists(NODE_ID_PATH):
        with open(NODE_ID_PATH, "w", encoding="utf-8") as f:
            f.write(f"n_{uuid.uuid4().hex[:16]}")
    if not os.path.exists(NODE_TOKEN_PATH):
        with open(NODE_TOKEN_PATH, "w", encoding="utf-8") as f:
            f.write(uuid.uuid4().hex)
    with open(NODE_ID_PATH, encoding="utf-8") as f:
        node_id = f.read().strip()
    with open(NODE_TOKEN_PATH, encoding="utf-8") as f:
        node_token = f.read().strip()
    os.environ.setdefault("WORKBENCH_NODE_ID", node_id)
    os.environ.setdefault("WORKBENCH_NODE_TOKEN", node_token)
    return node_id, node_token


def boot():
    node_id, _ = ensure_node_identity()
    from app.db import apply_migrations
    print("[daemon] migrations:", apply_migrations(verbose=False).get("failed") or "ok")
    endpoint = os.getenv("WORKBENCH_API_URL", f"http://127.0.0.1:{os.getenv('WORKBENCH_API_PORT', '8000')}")
    try:
        from app.dht_p2p import announce_node
        announce_node(node_id, endpoint, {"role": "daemon"})
        print(f"[daemon] node {node_id} announced at {endpoint}")
    except Exception as e:
        print(f"[daemon] dht announce skipped: {e}")
    import uvicorn
    port = int(os.getenv("WORKBENCH_API_PORT", "8000"))
    uvicorn.run("app.main:app", host="0.0.0.0", port=port, reload=False)


if __name__ == "__main__":
    boot()
