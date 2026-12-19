import base64, hashlib, json, os
from datetime import datetime, timezone
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from app.db import get_conn

KEY_PATH = os.path.expanduser("~/.ai-workbench/keys/snapshot_ed25519.key")


def _get_keypair():
    if os.path.exists(KEY_PATH):
        with open(KEY_PATH, "rb") as f: priv = serialization.load_pem_private_key(f.read(), password=None)
    else:
        os.makedirs(os.path.dirname(KEY_PATH), exist_ok=True)
        priv = ed25519.Ed25519PrivateKey.generate()
        with open(KEY_PATH, "wb") as f:
            f.write(priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    pub_pem = priv.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return priv, pub_pem


def _canonical(payload):
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def create_compliance_snapshot(conn, order_id, payment_id):
    existing = conn.execute("SELECT id FROM compliance_snapshots WHERE order_id=? ORDER BY id DESC LIMIT 1",
                            (order_id,)).fetchone()
    if existing: return {"id": existing["id"], "idempotent": True}
    order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    payment = dict(conn.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone() or {})
    contract = conn.execute("SELECT * FROM contracts WHERE order_id=? ORDER BY id DESC LIMIT 1", (order_id,)).fetchone()
    rule = conn.execute("SELECT * FROM rule_acceptances WHERE order_id=? ORDER BY id DESC LIMIT 1", (order_id,)).fetchone()
    snapshot = {
        "order_id": order_id, "order_type": order["order_type"],
        "amount": float(order["amount"]), "currency": order["currency"],
        "buyer": order["buyer"], "seller": order["seller"],
        "payment_provider": payment.get("provider"), "payment_trade_no": payment.get("provider_trade_no"),
        "contract_hash": contract["contract_hash"] if contract else None,
        "rule_version": rule["rule_version"] if rule else None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }
    payload_bytes = _canonical(snapshot)
    digest = hashlib.sha256(payload_bytes).hexdigest()
    priv, pub_pem = _get_keypair()
    sig = base64.b64encode(priv.sign(payload_bytes)).decode()
    cur = conn.execute(
        "INSERT INTO compliance_snapshots(order_id, payment_id, hash, snapshot_json, signature, public_key) VALUES (?,?,?,?,?,?)",
        (order_id, payment_id, digest, payload_bytes.decode("utf-8"), sig, pub_pem))
    return {"id": cur.lastrowid, "hash": digest}


def verify_snapshot(snapshot_id):
    with get_conn() as conn:
        row = conn.execute("SELECT hash, snapshot_json, signature, public_key FROM compliance_snapshots WHERE id=?",
                           (snapshot_id,)).fetchone()
    if not row: return {"valid": False, "reason": "not_found"}
    payload = row["snapshot_json"].encode("utf-8")
    if hashlib.sha256(payload).hexdigest() != row["hash"]:
        return {"valid": False, "reason": "hash_mismatch"}
    try:
        pub = serialization.load_pem_public_key(row["public_key"].encode("utf-8"))
        pub.verify(base64.b64decode(row["signature"]), payload)
        return {"valid": True}
    except Exception as e: return {"valid": False, "reason": f"signature_invalid:{e}"}
