"""R246：工单（ticket / SLA / 值班表）已整体删除，不再是「撤下但保留」。

用户口径：工单这套东西没意义，代码要删干净。因此这里钉住四件事：
1. 模块与页面文件不存在（不是被 import 报错兜住）；
2. 原来的接口一律 404（不是 403 也不是「空列表」）；
3. 后台任务表里没有工单巡检线程（否则日志里天天刷不存在的东西）；
4. 前端（状态页 / 旧外壳 / 管理台）不再出现「工单」字样。
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GONE_API = (
    ("get", "/api/admin/tickets"),
    ("post", "/api/admin/tickets"),
    ("get", "/api/admin/tickets/1"),
    ("get", "/api/admin/tickets/sla/summary"),
    ("post", "/api/admin/tickets/sla/sweep"),
    ("get", "/api/admin/oncall"),
    ("get", "/api/oncall/current"),
)


def _missing(module):
    return importlib.util.find_spec(module) is None


def test_ticket_modules_are_deleted():
    for m in ("app.tickets_sla", "app.oncall", "app.oncall_api"):
        assert _missing(m), f"{m} 应该已经删除"


def test_ticket_endpoints_are_404(client):
    for method, path in GONE_API:
        r = getattr(client, method)(path)
        assert r.status_code == 404, f"{method.upper()} {path} 应 404，实际 {r.status_code}"


def test_no_ticket_sweep_task():
    from app.tasks_boot import TASKS
    names = [t[0] for t in TASKS]
    assert not [n for n in names if "ticket" in n], names


def test_no_ticket_ui_left():
    # R251：web/app.html、web/admin.html 已被删除（收壳进工作台），扫的对象改成现在真正在的页面
    for rel in ("hud/status.html", "hud/admin.html", "hud/mail.html"):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            text = f.read()
        assert "工单" not in text, f"{rel} 里还留着「工单」"
        assert "ticket" not in text.lower(), f"{rel} 里还留着 ticket 代码"


def test_settlement_diff_records_without_ticket(client):
    """对账仍有差异记录，但走 recon 记录本身，不再建单。"""
    from app.db import get_conn
    from app.settlement import reconcile_batch, submit_split_for_order

    with get_conn() as conn:
        cur = conn.execute("INSERT INTO orders(order_type, ref_id, buyer, seller, amount, status) "
                           "VALUES ('effect','r246','b','s',100,'paid')")
        order_id = cur.lastrowid
        for account, amount, role in (("seller", 80, "seller"), ("platform", 20, "platform")):
            conn.execute("INSERT INTO revenue_splits(order_id, account, amount, role) VALUES (?,?,?,?)",
                         (order_id, account, amount, role))
        conn.commit()

    batch_id = submit_split_for_order(order_id)["batch_id"]
    rec = reconcile_batch(batch_id, provider_total=95)
    assert rec["status"] == "diff"
    assert abs(rec["diff"] - (-5.0)) < 1e-6
    assert "ticket_id" not in rec and "ticket_created" not in rec

    with get_conn() as conn:
        row = conn.execute("SELECT status FROM settlement_reconciliations WHERE id=?", (rec["recon_id"],)).fetchone()
    assert row["status"] == "diff"
