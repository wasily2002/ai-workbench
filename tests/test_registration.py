"""P0-4：数据集未登记不得发放许可，登记后放行。"""
from app.db import get_conn
from app.licenses import issue_license_for_order
from app.registration import registration_status, submit_registration


def test_dataset_requires_registration():
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO datasets(content_root, owner) VALUES ('/tmp/ds','owner')")
        ds_id = cur.lastrowid
        conn.commit()
    with get_conn() as conn:
        o = conn.execute("INSERT INTO orders(order_type, ref_id, buyer, seller, amount, status) "
                         "VALUES ('dataset', ?, 'b', 's', 10, 'paid')", (str(ds_id),))
        blocked = issue_license_for_order(conn, o.lastrowid)
        conn.commit()
    assert blocked["ok"] is False and blocked["reason"] == "dataset_not_registered"

    reg = submit_registration(ds_id)
    assert reg["ok"] is True and reg["status"] == "registered"

    with get_conn() as conn:
        o2 = conn.execute("INSERT INTO orders(order_type, ref_id, buyer, seller, amount, status) "
                          "VALUES ('dataset', ?, 'b', 's', 10, 'paid')", (str(ds_id),))
        ok = issue_license_for_order(conn, o2.lastrowid)
        conn.commit()
    assert ok["ok"] is True and ok["license_token"]


def test_registration_flow():
    """登记流程成功：指纹 → registration_id/cert_hash 落库，状态可查，重复登记幂等，
    两个内容相同的数据集不会撞 registration_id。"""
    ids = []
    for _ in range(2):
        with get_conn() as conn:
            cur = conn.execute("INSERT INTO datasets(content_root, owner) VALUES ('/tmp/ds-flow','owner')")
            ids.append(cur.lastrowid)
            conn.commit()

    first = submit_registration(ids[0])
    assert first["ok"] is True and first["status"] == "registered"
    assert first["registration_id"].startswith("REG-")
    assert len(first["cert_hash"]) == 64

    again = submit_registration(ids[0])
    assert again.get("idempotent") is True
    assert again["registration_id"] == first["registration_id"]

    second = submit_registration(ids[1])
    assert second["ok"] is True
    assert second["registration_id"] != first["registration_id"]

    st = registration_status(ids[0])
    assert st["dataset"]["registration_status"] == "registered"
    assert len(st["registrations"]) == 1
