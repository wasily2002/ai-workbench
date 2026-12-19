from app.db import get_conn

def request_approval(type_, ref_id, requester_id):
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO approval_requests(type, ref_id, requester_id) VALUES (?,?,?)",
                           (type_, ref_id, requester_id))
        conn.commit()
        return {"id": cur.lastrowid, "status": "pending"}

def decide(approval_id, approver_id, approve, comment=""):
    with get_conn() as conn:
        conn.execute("UPDATE approval_requests SET status=?, approver_id=?, comment=?, decided_at=datetime('now') WHERE id=?",
                     ("approved" if approve else "rejected", approver_id, comment, approval_id))
        conn.commit()
    return {"id": approval_id, "status": "approved" if approve else "rejected"}

def is_approved(type_, ref_id):
    with get_conn() as conn:
        row = conn.execute("SELECT status FROM approval_requests WHERE type=? AND ref_id=? ORDER BY id DESC LIMIT 1",
                           (type_, ref_id)).fetchone()
    return bool(row and row["status"] == "approved")
