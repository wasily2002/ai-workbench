"""P1-3：字段加密、脱敏与留存到期清理。"""
from app.crypto import decrypt, encrypt, mask_email, mask_id, mask_phone
from app.db import get_conn
from app.retention import purge_expired, register_retention


def test_encrypt_roundtrip_and_masks():
    token = encrypt("110101199001011234")
    assert token and token != "110101199001011234"
    assert decrypt(token) == "110101199001011234"
    assert mask_id("110101199001011234").startswith("110")
    assert "****" in mask_phone("13800001234")
    assert mask_email("someone@example.com") == "s***@example.com"


def test_retention_purge():
    with get_conn() as conn:
        r = conn.execute("INSERT INTO realname_verifications(name_masked, id_number_enc) VALUES ('张**', 'enc')")
        ref_id = r.lastrowid
        register_retention(conn, "id_number", "realname_verifications", ref_id)
        conn.execute("UPDATE personal_data_retention SET expires_at=datetime('now','-1 day') WHERE ref_id=?", (ref_id,))
        conn.commit()
    assert purge_expired() >= 1
    with get_conn() as conn:
        row = conn.execute("SELECT id_number_enc FROM realname_verifications WHERE id=?", (ref_id,)).fetchone()
    assert row["id_number_enc"] is None
