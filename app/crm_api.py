"""商机（CRM）——把「邮件」接成一条能跑单的商业链路。

链路：客户 → 询盘(邮件进) → 报价单(xlsx 附件发出) → 跟进 → 成交/丢单。
只用一张 SQLite 库（~/.ai-workbench/index/metadata.db），报价单落 ~/.ai-workbench/crm_quotes/。

设计要点
- 不碰平台内部的 orders/invoices（那是数字商品交易），外贸/加工这类对外接单单独一套表，互不干扰。
- 来信关联靠 crm_clients.email ↔ mail_msgs.from_addr 直接匹配，不需要用户手动挂。
- 报价单是服务端生成的 xlsx，发送时当附件走真实 SMTP；正文同时给纯文本与 HTML 两段。
"""
from __future__ import annotations

import base64
import io
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from pydantic import BaseModel

from .db import get_conn
from . import mail_api as M

router = APIRouter()

HOME = Path(os.path.expanduser("~/.ai-workbench"))
QB = HOME / "crm_quotes"

STAGES = [
    ("inquire", "询盘"),
    ("quoted", "已报价"),
    ("followup", "跟进中"),
    ("won", "已成交"),
    ("lost", "丢单"),
]
STAGE_MAP = dict(STAGES)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS crm_clients(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL DEFAULT '',
  company TEXT DEFAULT '',
  email TEXT DEFAULT '',
  phone TEXT DEFAULT '',
  wechat TEXT DEFAULT '',
  source TEXT DEFAULT '',
  tags TEXT DEFAULT '',
  note TEXT DEFAULT '',
  created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS crm_deals(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id INTEGER NOT NULL DEFAULT 0,
  title TEXT NOT NULL DEFAULT '',
  stage TEXT NOT NULL DEFAULT 'inquire',
  amount REAL DEFAULT 0,
  currency TEXT DEFAULT 'CNY',
  qty INTEGER DEFAULT 0,
  spec TEXT DEFAULT '',
  quote_no TEXT DEFAULT '',
  quote_at TEXT,
  quote_file TEXT DEFAULT '',
  next_follow_at TEXT DEFAULT '',
  last_in_at TEXT,
  last_out_at TEXT,
  note TEXT DEFAULT '',
  created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS crm_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  deal_id INTEGER DEFAULT 0,
  client_id INTEGER DEFAULT 0,
  kind TEXT DEFAULT '',
  title TEXT DEFAULT '',
  body TEXT DEFAULT '',
  msg_id INTEGER DEFAULT 0,
  created_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_crm_deal_client ON crm_deals(client_id);
CREATE INDEX IF NOT EXISTS ix_crm_ev_deal ON crm_events(deal_id);
CREATE INDEX IF NOT EXISTS ix_crm_client_email ON crm_clients(email);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sign_mail() -> str:
    """报价单落款邮箱：环境变量优先，否则取已配置的第一个真实账号。"""
    v = (os.getenv("CRM_SIGN_MAIL") or "").strip()
    if v:
        return v
    try:
        with get_conn() as c:
            r = c.execute("SELECT email FROM mail_accounts ORDER BY id LIMIT 1").fetchone()
            if r and r["email"]:
                return str(r["email"])
    except Exception:
        pass
    return ""


def _ensure():
    with get_conn() as c:
        c.executescript(_SCHEMA)
        c.commit()


_ensure()


def _ev(c, deal_id, client_id, kind, title, body="", msg_id=0):
    c.execute("INSERT INTO crm_events(deal_id,client_id,kind,title,body,msg_id,created_at) VALUES (?,?,?,?,?,?,?)",
              (deal_id or 0, client_id or 0, kind, title, body or "", msg_id or 0, _now()))


# ---------------------------------------------------------------- 客户
class ClientIn(BaseModel):
    name: str = ""
    company: str = ""
    email: str = ""
    phone: str = ""
    wechat: str = ""
    source: str = ""
    tags: str = ""
    note: str = ""


@router.get("/api/crm/clients")
def clients_list(q: str = ""):
    sql = "SELECT * FROM crm_clients"
    args: List[Any] = []
    if q:
        sql += " WHERE name LIKE ? OR company LIKE ? OR email LIKE ?"
        args = [f"%{q}%"] * 3
    sql += " ORDER BY id DESC"
    with get_conn() as c:
        rows = [dict(r) for r in c.execute(sql, args)]
    return {"items": rows}


@router.post("/api/crm/clients")
def client_add(b: ClientIn):
    em = (b.email or "").strip().lower()
    with get_conn() as c:
        if em:
            dup = c.execute("SELECT id FROM crm_clients WHERE lower(email)=?", (em,)).fetchone()
            if dup:
                return {"ok": False, "error": "这个邮箱已经在客户里了", "id": dup["id"]}
        t = _now()
        cur = c.execute(
            "INSERT INTO crm_clients(name,company,email,phone,wechat,source,tags,note,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (b.name.strip() or em, b.company, em, b.phone, b.wechat, b.source, b.tags, b.note, t, t))
        c.commit()
        cid = cur.lastrowid
        _ev(c, 0, cid, "client", "建档", f"{b.company or b.name} <{em}>")
        c.commit()
    return {"ok": True, "id": cid}


@router.patch("/api/crm/clients/{cid}")
def client_update(cid: int, b: ClientIn):
    with get_conn() as c:
        if not c.execute("SELECT id FROM crm_clients WHERE id=?", (cid,)).fetchone():
            return {"ok": False, "error": "客户不存在"}
        c.execute("""UPDATE crm_clients SET name=?,company=?,email=?,phone=?,wechat=?,source=?,tags=?,note=?,
                     updated_at=? WHERE id=?""",
                  (b.name, b.company, (b.email or "").strip().lower(), b.phone, b.wechat, b.source,
                   b.tags, b.note, _now(), cid))
        c.commit()
    return {"ok": True}


@router.delete("/api/crm/clients/{cid}")
def client_delete(cid: int):
    with get_conn() as c:
        n = c.execute("SELECT count(*) n FROM crm_deals WHERE client_id=?", (cid,)).fetchone()["n"]
        if n:
            return {"ok": False, "error": f"这个客户下面还有 {n} 个商机，先删商机"}
        c.execute("DELETE FROM crm_clients WHERE id=?", (cid,))
        c.commit()
    return {"ok": True}


# ---------------------------------------------------------------- 商机
class DealIn(BaseModel):
    client_id: int = 0
    title: str = ""
    stage: str = "inquire"
    amount: float = 0
    currency: str = "CNY"
    qty: int = 0
    spec: str = ""
    next_follow_at: str = ""
    note: str = ""


@router.post("/api/crm/deals")
def deal_add(b: DealIn):
    with get_conn() as c:
        cl = c.execute("SELECT * FROM crm_clients WHERE id=?", (b.client_id,)).fetchone()
        if not cl:
            return {"ok": False, "error": "先选一个客户"}
        st = b.stage if b.stage in STAGE_MAP else "inquire"
        t = _now()
        cur = c.execute(
            """INSERT INTO crm_deals(client_id,title,stage,amount,currency,qty,spec,next_follow_at,note,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (b.client_id, b.title.strip() or "新商机", st, float(b.amount or 0), b.currency or "CNY",
             int(b.qty or 0), b.spec, b.next_follow_at, b.note, t, t))
        c.commit()
        did = cur.lastrowid
        _ev(c, did, b.client_id, "create", "建立商机", b.title or "")
        c.commit()
    return {"ok": True, "id": did}


@router.patch("/api/crm/deals/{did}")
def deal_update(did: int, b: DealIn):
    with get_conn() as c:
        old = c.execute("SELECT * FROM crm_deals WHERE id=?", (did,)).fetchone()
        if not old:
            return {"ok": False, "error": "商机不存在"}
        if b.stage in STAGE_MAP and b.stage != old["stage"]:
            _ev(c, did, old["client_id"], "stage",
                f"{STAGE_MAP.get(old['stage'], old['stage'])} → {STAGE_MAP[b.stage]}")
        st = b.stage if b.stage in STAGE_MAP else old["stage"]
        c.execute("""UPDATE crm_deals SET client_id=?,title=?,stage=?,amount=?,currency=?,qty=?,spec=?,
                     next_follow_at=?,note=?,updated_at=? WHERE id=?""",
                  (b.client_id or old["client_id"], b.title or old["title"], st, float(b.amount or 0),
                   b.currency or old["currency"], int(b.qty or 0), b.spec, b.next_follow_at, b.note,
                   _now(), did))
        c.commit()
    return {"ok": True, "stage": st}


@router.delete("/api/crm/deals/{did}")
def deal_delete(did: int):
    with get_conn() as c:
        c.execute("DELETE FROM crm_deals WHERE id=?", (did,))
        c.execute("DELETE FROM crm_events WHERE deal_id=?", (did,))
        c.commit()
    return {"ok": True}


class EventIn(BaseModel):
    kind: str = "note"
    title: str = ""
    body: str = ""


@router.post("/api/crm/deals/{did}/event")
def deal_event(did: int, b: EventIn):
    with get_conn() as c:
        d = c.execute("SELECT * FROM crm_deals WHERE id=?", (did,)).fetchone()
        if not d:
            return {"ok": False, "error": "商机不存在"}
        _ev(c, did, d["client_id"], b.kind or "note", b.title or "备忘", b.body)
        c.commit()
    return {"ok": True}


@router.get("/api/crm/deals/{did}")
def deal_detail(did: int):
    with get_conn() as c:
        d = c.execute("SELECT * FROM crm_deals WHERE id=?", (did,)).fetchone()
        if not d:
            return {"ok": False, "error": "商机不存在"}
        d = dict(d)
        cl = c.execute("SELECT * FROM crm_clients WHERE id=?", (d["client_id"],)).fetchone()
        cl = dict(cl) if cl else {}
        evs = [dict(r) for r in c.execute(
            "SELECT * FROM crm_events WHERE deal_id=? ORDER BY id DESC LIMIT 60", (did,))]
        mails = []
        if cl.get("email"):
            mails = [dict(r) for r in c.execute(
                """SELECT id,from_addr,from_name,subject,sent_at,has_att,folder,snippet FROM mail_msgs
                   WHERE lower(from_addr)=? ORDER BY sent_at DESC LIMIT 20""",
                (cl["email"].lower(),))]
    return {"ok": True, "deal": d, "client": cl, "events": evs, "mails": mails,
            "stages": [{"key": k, "label": v} for k, v in STAGES]}


# ---------------------------------------------------------------- 看板
@router.get("/api/crm/board")
def board():
    with get_conn() as c:
        rows = [dict(r) for r in c.execute(
            """SELECT d.*, cl.name AS client_name, cl.company, cl.email FROM crm_deals d
               LEFT JOIN crm_clients cl ON cl.id=d.client_id ORDER BY d.updated_at DESC, d.id DESC""")]
        clients_n = c.execute("SELECT count(*) n FROM crm_clients").fetchone()["n"]
    today = datetime.now().strftime("%Y-%m-%d")
    cols = []
    for k, label in STAGES:
        items = [r for r in rows if r["stage"] == k]
        cols.append({
            "key": k, "label": label, "count": len(items),
            "amount": round(sum(float(r["amount"] or 0) for r in items), 2),
            "items": items,
        })
    open_amount = round(sum(float(r["amount"] or 0) for r in rows if r["stage"] not in ("won", "lost")), 2)
    won = [r for r in rows if r["stage"] == "won"]
    due = [r for r in rows if r["stage"] not in ("won", "lost") and r["next_follow_at"] and r["next_follow_at"] <= today]
    return {
        "ok": True, "columns": cols, "clients": clients_n, "deals": len(rows),
        "kpi": {"open_amount": open_amount,
                "won_amount": round(sum(float(r["amount"] or 0) for r in won), 2),
                "won_count": len(won),
                "due_count": len(due)},
        "today": today,
    }


@router.get("/api/crm/followups")
def followups(days: int = 7):
    end = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d")
    with get_conn() as c:
        rows = [dict(r) for r in c.execute(
            """SELECT d.*, cl.name AS client_name, cl.company, cl.email FROM crm_deals d
               LEFT JOIN crm_clients cl ON cl.id=d.client_id
               WHERE d.stage NOT IN ('won','lost') AND d.next_follow_at<>'' AND d.next_follow_at<=?
               ORDER BY d.next_follow_at""", (end,))]
    return {"items": rows, "until": end, "today": datetime.now().strftime("%Y-%m-%d")}


# ---------------------------------------------------------------- 来信自动关联
@router.post("/api/crm/sync")
def sync_replies():
    """把「客户邮箱发来的信」挂到对应商机上。已挂过的靠 (kind='mail_in', msg_id) 去重。"""
    linked = 0
    with get_conn() as c:
        clients = {r["email"].lower(): dict(r) for r in c.execute(
            "SELECT * FROM crm_clients WHERE email<>''")}
        if not clients:
            return {"ok": True, "linked": 0}
        seen = {r["msg_id"] for r in c.execute("SELECT msg_id FROM crm_events WHERE kind='mail_in'")}
        mails = [dict(r) for r in c.execute(
            """SELECT id,from_addr,from_name,subject,sent_at,snippet,has_att FROM mail_msgs
               WHERE folder='inbox' ORDER BY sent_at DESC LIMIT 400""")]
        for m in mails:
            if m["id"] in seen:
                continue
            cl = clients.get((m["from_addr"] or "").lower())
            if not cl:
                continue
            deals = [dict(r) for r in c.execute(
                "SELECT * FROM crm_deals WHERE client_id=? AND stage NOT IN ('lost')", (cl["id"],))]
            if not deals:
                _ev(c, 0, cl["id"], "mail_in", f"来信：{(m['subject'] or '')[:60]}",
                    m["snippet"] or "", m["id"])
                linked += 1
                continue
            for d in deals:
                _ev(c, d["id"], cl["id"], "mail_in", f"来信：{(m['subject'] or '')[:60]}",
                    m["snippet"] or "", m["id"])
                c.execute("UPDATE crm_deals SET last_in_at=CASE "
                          "WHEN last_in_at IS NULL OR last_in_at='' OR last_in_at<? THEN ? "
                          "ELSE last_in_at END, updated_at=? WHERE id=?",
                          (m["sent_at"] or "", m["sent_at"] or "", _now(), d["id"]))
                linked += 1
        c.commit()
    return {"ok": True, "linked": linked}


# ---------------------------------------------------------------- 报价单 xlsx
def _quote_no(c) -> str:
    day = datetime.now().strftime("%y%m%d")
    n = c.execute("SELECT count(*) n FROM crm_deals WHERE quote_no LIKE ?", (f"QT-{day}-%",)).fetchone()["n"]
    return f"QT-{day}-{n + 1:03d}"


def _build_quote_xlsx(deal, client, items, tax_rate=13.0, valid_days=15, lead_days=20, note="") -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    QB.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "报价单"
    ws.sheet_view.showGridLines = False

    ink, blue = "1F2937", "1E4FD8"
    thin = Side(style="thin", color="D6DEEB")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells("A1:F1")
    ws["A1"] = "报 价 单"
    ws["A1"].font = Font(size=20, bold=True, color=ink)
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 34

    ws.merge_cells("A2:F2")
    ws["A2"] = "Quotation / Price List"
    ws["A2"].font = Font(size=10, color="6B7A90")
    ws["A2"].alignment = Alignment(horizontal="center")

    meta = [
        ("报价单号", deal.get("quote_no") or "", "日期", datetime.now().strftime("%Y-%m-%d")),
        ("客户", client.get("company") or client.get("name") or "", "联系人", client.get("name") or ""),
        ("项目", deal.get("title") or "", "有效期", f"{valid_days} 天"),
    ]
    r = 4
    for k1, v1, k2, v2 in meta:
        ws.cell(r, 1, k1).font = Font(size=10, color="6B7A90")
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=3)
        ws.cell(r, 2, v1).font = Font(size=10, bold=True, color=ink)
        ws.cell(r, 4, k2).font = Font(size=10, color="6B7A90")
        ws.merge_cells(start_row=r, start_column=5, end_row=r, end_column=6)
        ws.cell(r, 5, v2).font = Font(size=10, bold=True, color=ink)
        r += 1

    r += 1
    head = ["序号", "项目名称", "规格 / 工艺", "数量", "单价(元)", "金额(元)"]
    for i, h in enumerate(head, start=1):
        cell = ws.cell(r, i, h)
        cell.font = Font(size=10, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=blue)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = box
    ws.row_dimensions[r].height = 24
    head_row = r
    r += 1

    subtotal = 0.0
    for i, it in enumerate(items, start=1):
        qty = float(it.get("qty") or 0)
        up = float(it.get("unit_price") or 0)
        amt = round(qty * up, 2)
        subtotal += amt
        ws.cell(r, 1, i)
        name = str(it.get("name") or "")
        ws.cell(r, 2, name)
        ws.cell(r, 3, str(it.get("spec") or ""))
        ws.cell(r, 4, qty)
        ws.cell(r, 5, up).number_format = "#,##0.00"
        ws.cell(r, 6, amt).number_format = "#,##0.00"
        for col in range(1, 7):
            cell = ws.cell(r, col)
            cell.border = box
            cell.font = Font(size=10, color=ink)
            if col >= 4:
                cell.alignment = Alignment(horizontal="right")
            elif col in (1, 3):
                cell.alignment = Alignment(horizontal="center")
        ws.row_dimensions[r].height = 22
        r += 1

    tax = round(subtotal * float(tax_rate or 0) / 100.0, 2)
    total = round(subtotal + tax, 2)

    def total_row(label, value, bold=False, fill=None):
        nonlocal r
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
        c1 = ws.cell(r, 1, label)
        c1.alignment = Alignment(horizontal="right")
        c1.font = Font(size=10, bold=bold, color=ink)
        c2 = ws.cell(r, 6, value)
        c2.number_format = "#,##0.00"
        c2.font = Font(size=11 if bold else 10, bold=bold, color=blue if bold else ink)
        for col in range(1, 7):
            ws.cell(r, col).border = box
            if fill:
                ws.cell(r, col).fill = PatternFill("solid", fgColor=fill)
        r += 1

    total_row("合计（未税）", subtotal)
    total_row(f"税额（{tax_rate:g}%）", tax)
    total_row("价税合计", total, bold=True, fill="EEF4FF")

    r += 1
    terms = [
        ("交期", f"确认后 {lead_days} 个工作日"),
        ("付款", "预付 50%，发货前付清尾款"),
        ("运输", "含税含运费（国内），出口另议"),
    ]
    for k, v in terms:
        ws.cell(r, 1, k).font = Font(size=10, color="6B7A90")
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)
        ws.cell(r, 2, v).font = Font(size=10, color=ink)
        r += 1
    if note:
        r += 1
        ws.cell(r, 1, "备注").font = Font(size=10, color="6B7A90")
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)
        ws.cell(r, 2, note).font = Font(size=10, color=ink)
        ws.cell(r, 2).alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[r].height = 44
        r += 1

    r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
    sign = ws.cell(r, 1, "报价方：AI 工作台 · 商务邮箱 " + _sign_mail())
    sign.font = Font(size=9, color="8A97AB")

    widths = [6, 30, 26, 10, 14, 16]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    safe = re.sub(r"[^\w\u4e00-\u9fa5-]+", "_", (deal.get("quote_no") or "quote"))[:40]
    path = QB / f"{safe}.xlsx"
    wb.save(path)
    return path


class QuoteIn(BaseModel):
    items: List[Dict[str, Any]] = []
    tax_rate: float = 13.0
    valid_days: int = 15
    lead_days: int = 20
    note: str = ""


@router.post("/api/crm/deals/{did}/quote")
def make_quote(did: int, b: QuoteIn):
    if not b.items:
        return {"ok": False, "error": "至少填一行报价明细"}
    with get_conn() as c:
        d = c.execute("SELECT * FROM crm_deals WHERE id=?", (did,)).fetchone()
        if not d:
            return {"ok": False, "error": "商机不存在"}
        d = dict(d)
        cl = c.execute("SELECT * FROM crm_clients WHERE id=?", (d["client_id"],)).fetchone()
        cl = dict(cl) if cl else {}
        qno = d["quote_no"] or _quote_no(c)
        d["quote_no"] = qno
        c.execute("UPDATE crm_deals SET quote_no=?, quote_at=?, updated_at=? WHERE id=?",
                  (qno, _now(), _now(), did))
        c.commit()
    try:
        path = _build_quote_xlsx(d, cl, b.items, b.tax_rate, b.valid_days, b.lead_days, b.note)
    except Exception as e:
        return {"ok": False, "error": f"生成 xlsx 失败：{type(e).__name__}: {e}"}
    subtotal = round(sum(float(i.get("qty") or 0) * float(i.get("unit_price") or 0) for i in b.items), 2)
    tax = round(subtotal * b.tax_rate / 100.0, 2)
    total = round(subtotal + tax, 2)
    with get_conn() as c:
        c.execute("UPDATE crm_deals SET quote_file=?, amount=?, stage=CASE WHEN stage='inquire' THEN 'quoted' "
                  "ELSE stage END, updated_at=? WHERE id=?", (str(path), total, _now(), did))
        _ev(c, did, d["client_id"], "quote", f"生成报价单 {qno}",
            f"价税合计 {total:,.2f} 元（{len(b.items)} 项）")
        c.commit()
    subject = f"报价单 {qno}｜{d['title']}｜{(cl.get('company') or cl.get('name') or '')}"
    body = (
        f"您好 {cl.get('name') or ''}：\n\n"
        f"按您的要求做了报价（{qno}，{len(b.items)} 项），价税合计 {total:,.2f} 元，"
        f"含 {b.tax_rate:g}% 增值税，有效期 {b.valid_days} 天，确认后 {b.lead_days} 个工作日交货。\n\n"
        f"明细见附件《{path.name}》。如有数量或工艺调整，回我一句就改。\n\n"
        f"顺颂商祺"
    )
    return {"ok": True, "quote_no": qno, "file": str(path), "filename": path.name,
            "size": path.stat().st_size, "subtotal": subtotal, "tax": tax, "total": total,
            "mail": {"subject": subject, "body": body}}


def _quote_html(deal, client, total, qno, body_text):
    def esc(s):
        return re.sub(r"[<>&]", lambda m: {"<": "&lt;", ">": "&gt;", "&": "&amp;"}[m.group(0)], str(s or ""))

    lines = "".join(f"<p style='margin:0 0 10px'>{esc(l)}</p>" for l in (body_text or "").split("\n") if l.strip())
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"></head>
<body style="margin:0;padding:18px;background:#f6f8fb;font-family:'Noto Sans SC',system-ui,-apple-system,'PingFang SC','Microsoft YaHei',sans-serif">
<div style="max-width:640px;margin:0 auto;background:#fff;border:1px solid #e3e9f2;border-radius:12px;overflow:hidden">
  <div style="background:#111a2e;color:#eaf1ff;padding:18px 22px">
    <div style="font-size:12px;letter-spacing:2px;color:#8ab4ff">QUOTATION</div>
    <div style="font-size:19px;font-weight:700;margin-top:4px">{esc(deal.get('title'))}</div>
    <div style="font-size:12px;color:#93a4c4;margin-top:6px">报价单号 {esc(qno)} · 价税合计 {total:,.2f} 元</div>
  </div>
  <div style="padding:20px 22px;color:#26303f;font-size:14px;line-height:1.65">{lines}</div>
  <div style="padding:12px 22px;border-top:1px solid #eef2f8;color:#8a97ab;font-size:12px">
    附件为 Excel 报价单，可直接填回数量与交期。
  </div>
</div></body></html>"""


class SendIn(BaseModel):
    subject: str = ""
    body: str = ""
    attach_quote: bool = True
    account_id: int = 0


@router.post("/api/crm/deals/{did}/send")
def send_deal_mail(did: int, b: SendIn):
    with get_conn() as c:
        d = c.execute("SELECT * FROM crm_deals WHERE id=?", (did,)).fetchone()
        if not d:
            return {"ok": False, "error": "商机不存在"}
        d = dict(d)
        cl = c.execute("SELECT * FROM crm_clients WHERE id=?", (d["client_id"],)).fetchone()
        cl = dict(cl) if cl else {}
    to = (cl.get("email") or "").strip()
    if not to:
        return {"ok": False, "error": "这个客户还没填邮箱"}
    acc = M._acct(b.account_id or None)
    if not acc:
        return {"ok": False, "error": "还没配置邮箱账号"}
    atts = []
    if b.attach_quote and d.get("quote_file") and Path(d["quote_file"]).exists():
        p = Path(d["quote_file"])
        atts.append((p.name, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", p.read_bytes()))
    subject = b.subject or f"报价单 {d.get('quote_no') or ''}｜{d.get('title') or ''}"
    body = b.body or f"您好 {cl.get('name') or ''}：\n\n报价单见附件，如有调整回我一句。\n\n顺颂商祺"
    try:
        mid = M._smtp_send(acc, to, "", subject, body, atts=atts,
                           html=_quote_html(d, cl, float(d.get("amount") or 0), d.get("quote_no") or "", body))
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    # 存一份到「已发送」，让邮件页能看到自己发出去的每一封
    with get_conn() as c:
        c.execute("""INSERT INTO mail_msgs(account_id, folder, uid, msgid, from_addr, from_name,
                     to_addrs, subject, sent_at, snippet, body_text, seen, flagged, has_att, size)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,1,0,?,?)""",
                  (acc["id"], "sent", f"crm-{int(datetime.now().timestamp() * 1000)}", mid,
                   acc["email"], acc.get("label") or acc["email"], to, subject, _now(),
                   re.sub(r"\s+", " ", body)[:240], body, 1 if atts else 0, len(body)))
        c.execute("UPDATE crm_deals SET last_out_at=?, updated_at=? WHERE id=?", (_now(), _now(), did))
        _ev(c, did, d["client_id"], "mail_out", f"发出：{subject[:60]}",
            ("附件 " + "、".join(a[0] for a in atts)) if atts else body[:200])
        c.commit()
    return {"ok": True, "message_id": mid, "to": to, "atts": [a[0] for a in atts]}
