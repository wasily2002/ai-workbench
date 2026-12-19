def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_create_order(client):
    r = client.post("/api/commerce/orders", json={
        "order_type": "effect", "ref_id": "demo", "buyer": "b", "seller": "s", "amount": "9.90"})
    assert r.status_code == 200
    assert r.json()["out_trade_no"].startswith("OTN")


def test_import_search(client, tmp_path):
    md = tmp_path / "test.md"
    md.write_text("# 标题\n这是测试内容", encoding="utf-8")
    r = client.post("/api/files/import", json={"path": str(md)})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    r2 = client.get("/api/search?q=测试")
    assert r2.status_code == 200


def test_rule_lifecycle(client):
    r = client.post("/api/rules", json={"type": "platform", "version": "1.0", "body": "x"})
    rid = r.json()["id"]
    client.post(f"/api/rules/{rid}/publish")
    client.post(f"/api/rules/{rid}/activate")
    active = client.get("/api/rules/active").json()
    assert any(a["id"] == rid for a in active)
