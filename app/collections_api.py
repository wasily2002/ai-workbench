import json
from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()

@router.get("/api/collections")
def list_collections():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM collections").fetchall()]

@router.post("/api/collections")
def create_collection(body: dict):
    # 必须存合法 JSON：此前用 str(dict) 落库，读取方 json.loads 会直接失败
    rule = body.get("rule", {})
    rule_json = json.dumps(rule, ensure_ascii=False, sort_keys=True)
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO collections(name, rule_json) VALUES (?,?)",
                           (body.get("name", ""), rule_json))
        conn.commit()
        return {"id": cur.lastrowid, "name": body.get("name", "")}
