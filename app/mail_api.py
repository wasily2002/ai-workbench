"""R176 真实邮箱：IMAP 收信 + SMTP 发信 + 联系人与好友。

这一层和 /api/inbox（网页抓取暂存的 captures）是两件事：
- captures 是"把网页/链接存进工作台"，不是邮件，所以看起来总是空的；
- 这里是用户真正的邮箱：登录自己的 IMAP/SMTP，收件箱里出现的就是他邮箱里的信。

凭据只存在本机：授权码用 Fernet 加密落在 ~/.ai-workbench/mail.key + SQLite，
接口永远不把明文或密文回给前端，只回 secret_set 布尔。
"""

import base64
import email
import email.header
import email.policy as email_policy
import email.utils
import html as html_mod
import imaplib
import ipaddress
import os
import poplib
import re
import smtplib
import socket
import sqlite3
import ssl
import time
import urllib.request
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote, urlparse

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

from app.db import get_conn

router = APIRouter()

HOME = Path(os.path.expanduser(os.getenv("WORKBENCH_WORKSPACE", "~/.ai-workbench")))
KEY_PATH = HOME / "mail.key"


# ---------------------------------------------------------------- 凭据加密
def _fernet() -> Fernet:
    HOME.mkdir(parents=True, exist_ok=True)
    if not KEY_PATH.exists():
        KEY_PATH.write_bytes(Fernet.generate_key())
        try:
            os.chmod(KEY_PATH, 0o600)
        except OSError:
            pass
    return Fernet(KEY_PATH.read_bytes())


def _enc(s: str) -> str:
    return _fernet().encrypt(s.encode("utf-8")).decode("ascii") if s else ""


def _dec(s: str) -> str:
    if not s:
        return ""
    try:
        return _fernet().decrypt(s.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


# ---------------------------------------------------------------- 建表
_SCHEMA = """
CREATE TABLE IF NOT EXISTS mail_accounts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  label TEXT, email TEXT, provider TEXT,
  imap_host TEXT, imap_port INTEGER, imap_ssl INTEGER DEFAULT 1,
  smtp_host TEXT, smtp_port INTEGER, smtp_mode TEXT DEFAULT 'ssl',
  username TEXT, secret_enc TEXT,
  created_at TEXT DEFAULT (datetime('now')),
  last_sync_at TEXT, last_error TEXT);

CREATE TABLE IF NOT EXISTS mail_msgs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id INTEGER, folder TEXT DEFAULT 'inbox', uid TEXT,
  msgid TEXT, from_addr TEXT, from_name TEXT, to_addrs TEXT, subject TEXT,
  sent_at TEXT, snippet TEXT, body_text TEXT, body_html TEXT,
  seen INTEGER DEFAULT 0, flagged INTEGER DEFAULT 0, has_att INTEGER DEFAULT 0,
  size INTEGER, fetched_at TEXT DEFAULT (datetime('now')),
  UNIQUE(account_id, folder, uid));

CREATE TABLE IF NOT EXISTS mail_contacts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE, name TEXT, note TEXT, is_friend INTEGER DEFAULT 0,
  friend_user_id INTEGER, created_at TEXT DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS mail_friend_req(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  from_user INTEGER, to_user INTEGER, status TEXT DEFAULT 'pending',
  created_at TEXT DEFAULT (datetime('now')), decided_at TEXT);

CREATE TABLE IF NOT EXISTS mail_atts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  msg_id INTEGER, idx INTEGER, filename TEXT, mime TEXT, size INTEGER,
  path TEXT, is_inline INTEGER DEFAULT 0,
  UNIQUE(msg_id, idx));
"""


def _ensure():
    with get_conn() as c:
        for stmt in [s.strip() for s in _SCHEMA.split(";") if s.strip()]:
            c.execute(stmt)
        # 旧库可能已经建过 mail_atts（没有 cid 列）：补一列，失败就算了
        try:
            c.execute("ALTER TABLE mail_atts ADD COLUMN cid TEXT")
        except sqlite3.Error:
            pass
        c.commit()


_ensure()


# ---------------------------------------------------------------- 服务商预设
PROVIDERS = {
    "qq": {"name": "QQ 邮箱", "imap_host": "imap.qq.com", "imap_port": 993, "imap_ssl": 1,
           "smtp_host": "smtp.qq.com", "smtp_port": 465, "smtp_mode": "ssl",
           "hint": "设置 → 账户 → 开启 IMAP/SMTP 服务，拿「授权码」（不是登录密码）"},
    "163": {"name": "网易 163", "imap_host": "imap.163.com", "imap_port": 993, "imap_ssl": 1,
            "smtp_host": "smtp.163.com", "smtp_port": 465, "smtp_mode": "ssl",
            "hint": "设置 → POP3/SMTP/IMAP → 开启 IMAP，拿「客户端授权密码」"},
    "126": {"name": "网易 126", "imap_host": "imap.126.com", "imap_port": 993, "imap_ssl": 1,
            "smtp_host": "smtp.126.com", "smtp_port": 465, "smtp_mode": "ssl",
            "hint": "同 163：开启 IMAP 后用客户端授权密码"},
    "gmail": {"name": "Gmail", "imap_host": "imap.gmail.com", "imap_port": 993, "imap_ssl": 1,
              "smtp_host": "smtp.gmail.com", "smtp_port": 465, "smtp_mode": "ssl",
              "hint": "Google 账号 → 安全性 → 两步验证后生成「应用专用密码」"},
    "outlook": {"name": "Outlook / Office365", "imap_host": "outlook.office365.com", "imap_port": 993,
                "imap_ssl": 1, "smtp_host": "smtp.office365.com", "smtp_port": 587,
                "smtp_mode": "starttls", "hint": "若开了双重验证，需要「应用密码」"},
    "aliyun": {"name": "阿里云企业邮", "imap_host": "imap.aliyun.com", "imap_port": 993,
               "imap_ssl": 1, "smtp_host": "smtp.aliyun.com", "smtp_port": 465,
               "smtp_mode": "ssl", "hint": "个人版直接填邮箱密码；企业版填登录密码"},
    "exmail": {"name": "腾讯企业邮", "imap_host": "imap.exmail.qq.com", "imap_port": 993,
               "imap_ssl": 1, "smtp_host": "smtp.exmail.qq.com", "smtp_port": 465,
               "smtp_mode": "ssl", "hint": "管理后台开启 IMAP/SMTP，用客户端专用密码"},
    "custom": {"name": "其他（手填服务器）", "imap_host": "", "imap_port": 993, "imap_ssl": 1,
               "smtp_host": "", "smtp_port": 465, "smtp_mode": "ssl",
               "hint": "填服务商给的 IMAP / SMTP 主机与端口"},
}


# ---------------------------------------------------------------- IMAP
def _imap_id(conn):
    """登录前先发 IMAP ID。网易（163/126/yeah）对不发 ID 的客户端会直接判「不安全登录」拒掉，
    QQ 也认这个。失败不致命，吞掉继续。"""
    if "ID" not in imaplib.Commands:
        imaplib.Commands["ID"] = ("NONAUTH", "AUTH", "SELECTED")
    try:
        conn._simple_command("ID", '("name" "ai-workbench" "version" "1.0" '
                                   '"vendor" "wasily" "support-email" "wasily2002@users.noreply.github.com")')
        conn._untagged_response("OK", [None], "ID")
    except Exception:
        pass


def _imap_open(acc, timeout=20):
    host, port = acc["imap_host"], int(acc["imap_port"] or 993)
    if int(acc["imap_ssl"] or 1):
        conn = imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(),
                                 timeout=timeout)
    else:
        conn = imaplib.IMAP4(host, port, timeout=timeout)
        try:
            conn.starttls(ssl_context=ssl.create_default_context())
        except imaplib.IMAP4.error:
            pass
    _imap_id(conn)
    conn.login(acc["username"] or acc["email"], _dec(acc["secret_enc"]))
    return conn


def _fix_mojibake(s):
    """有些信头是 8bit 裸 GBK/UTF-8 且没标 charset，解出来是一串乱码字符。
    把 str 当 latin-1 还原成字节再按常见中文编码试解，能出中文才采用。"""
    if not s:
        return s
    cjk = sum(1 for ch in s if "\u4e00" <= ch <= "\u9fff")
    if cjk >= 2:
        return s
    try:
        raw = s.encode("latin-1", "strict")
    except Exception:
        return s
    for enc in ("utf-8", "gbk", "gb18030", "big5"):
        try:
            t = raw.decode(enc)
        except Exception:
            continue
        if sum(1 for ch in t if "\u4e00" <= ch <= "\u9fff") >= 2:
            return t
    return s


def _dh(v):
    """解 RFC2047 头（=?utf-8?B?..?=），顺带把 \r\n 折叠的空格并回去。"""
    if not v:
        return ""
    try:
        parts = email.header.decode_header(str(v))
        out = []
        for raw, enc in parts:
            if isinstance(raw, bytes):
                out.append(raw.decode(enc or "utf-8", "replace"))
            else:
                out.append(raw)
        return _fix_mojibake(re.sub(r"\s+", " ", "".join(out)).strip())
    except Exception:
        return str(v)


def _sent_at_of(msg):
    """解析 Date 头成 UTC ISO。注意 parsedate_to_datetime 对 "-0000"/缺时区会返回 naive，
    直接 astimezone(utc) 会被当作本地时间，凭空差出一个时区（本机 +8 就少 8 小时），
    所以 naive 一律先按 UTC 补 tzinfo。"""
    try:
        dt = email.utils.parsedate_to_datetime(str(msg.get("Date") or ""))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    except Exception:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _repair_raw_headers(raw: bytes) -> bytes:
    """有些国产邮件客户端把 GBK 字节直接写进头里（不按 RFC2047 编码），
    email 按 utf-8 解会得到一串 U+FFFD，原始字就丢了。这里先把整段头按 GBK 解出来，
    再把含非 ASCII 的头行重新包成 =?gb18030?B?...?=，交给标准解析器。"""
    sep = b"\r\n\r\n"
    idx = raw.find(sep)
    if idx < 0:
        sep = b"\n\n"
        idx = raw.find(sep)
    if idx < 0:
        return raw
    head, body = raw[:idx], raw[idx:]
    if not any(b > 127 for b in head):
        return raw
    try:
        head.decode("utf-8")
        return raw                      # 头本身就是干净的 utf-8
    except UnicodeDecodeError:
        pass
    try:
        head.decode("gb18030")
    except UnicodeDecodeError:
        return raw
    out = []
    for line in head.split(b"\r\n" if b"\r\n" in head else b"\n"):
        if b":" in line and any(b > 127 for b in line):
            name, _, val = line.partition(b":")
            v = val.strip()
            if v.startswith(b"=?") or not v:
                out.append(line)
                continue
            m = re.match(rb'^"(.*?)"\s*<([^>]*)>$', v) or re.match(rb'^([^<>]*?)\s*<([^>]*)>$', v)
            if m and m.group(1).strip():
                # 地址头只编码显示名，地址本身保持裸 ASCII
                out.append(name + b": =?gb18030?B?" + base64.b64encode(m.group(1).strip())
                           + b"?= <" + m.group(2) + b">")
            else:
                out.append(name + b": =?gb18030?B?" + base64.b64encode(v) + b"?=")
        else:
            out.append(line)
    return (b"\r\n" if b"\r\n" in head else b"\n").join(out) + body


def _parse_msg(raw: bytes):
    return email.message_from_bytes(_repair_raw_headers(raw), policy=email_policy.default)


def _addr_of(a):
    """getaddresses 在 3.12 返回 (name, addr) 元组，旧写法 .addr_spec 会 AttributeError。"""
    spec = getattr(a, "addr_spec", None)
    if spec:
        return spec
    if isinstance(a, tuple) and len(a) > 1:
        return a[1] or ""
    return ""


def _addr_list(v):
    try:
        return ", ".join(x for x in (_addr_of(a) for a in email.utils.getaddresses([str(v or "")])) if x)
    except Exception:
        return str(v or "")


def _first_addr(v):
    try:
        for a in email.utils.getaddresses([str(v or "")]):
            x = _addr_of(a)
            if x:
                return x
    except Exception:
        pass
    return ""


ATT_MAX_SINGLE = 25 * 1024 * 1024     # 单个附件上限
ATT_MAX_TOTAL = 40 * 1024 * 1024      # 单封附件总量上限


def _decode_part(part):
    """正文解码。声明了 charset 就照它解；解出一堆 U+FFFD 说明声明是错的（常见 GBK 冒充 utf-8），
    用原始字节按中文编码再试一遍，谁替换符少用谁。"""
    try:
        s = part.get_content()
    except Exception:
        s = ""
    if s and s.count("\ufffd") <= 2:
        return s
    payload = b""
    try:
        payload = part.get_payload(decode=True) or b""
    except Exception:
        return s
    best, best_bad = s, s.count("\ufffd") if s else 999
    for enc in ("gb18030", "utf-8", "big5"):
        try:
            t = payload.decode(enc)
        except Exception:
            continue
        bad = t.count("\ufffd")
        if bad < best_bad:
            best, best_bad = t, bad
    return best


def _body_of(msg):
    """取纯文本优先，没有就退回 HTML 去标签；顺手把附件收出来。

    附件不塞数据库：解码后落盘到 ~/.ai-workbench/mail_atts/<msg_id>/，库里只存路径与元信息。
    超大附件跳过（只标记 has_att），避免一封 100MB 的信把工作区撑爆。
    """
    text, html = "", ""
    atts = []
    total = 0
    idx = 0
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        disp = str(part.get("Content-Disposition") or "")
        fname = part.get_filename()
        if fname:
            try:
                fname = _dh(fname)
            except Exception:
                pass
        is_att = bool(fname) or ("attachment" in disp.lower())
        if is_att:
            try:
                data = part.get_payload(decode=True) or b""
            except Exception:
                data = b""
            if data and total + len(data) <= ATT_MAX_TOTAL and len(data) <= ATT_MAX_SINGLE:
                total += len(data)
                raw_cid = str(part.get("Content-ID") or "").strip().strip("<>")
                atts.append((fname or f"attachment-{idx + 1}", ctype, data,
                             1 if "inline" in disp.lower() else 0, raw_cid))
                idx += 1
            continue
        if ctype == "text/plain" and not text:
            text = _decode_part(part)
        elif ctype == "text/html" and not html:
            html = _decode_part(part)
    if not text and html:
        text = _html_to_text(html)
    return text, html, atts


def _html_to_text(h):
    t = re.sub(r"<(script|style)[\s\S]*?</\1>", "", h, flags=re.I)
    t = re.sub(r"<br\s*/?>|</p>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    t = html_mod.unescape(t)          # &#23527; 这类实体必须还原，否则摘要里全是乱码
    t = re.sub(r"&nbsp;", " ", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


_DANGER_TAGS = re.compile(r"<(script|iframe|object|embed|form|meta|link)\b[\s\S]*?</\1>", re.I)
_DANGER_OPEN = re.compile(r"<(script|iframe|object|embed|form|meta|link)\b[^>]*>", re.I)


def _safe_name(name: str) -> str:
    name = re.sub(r"[\\/:*?\"<>|\r\n\t]", "_", name or "").strip() or "file"
    return name[:120]


def _sanitize_html(h: str, msg_id: int, show_imgs: bool = False) -> str:
    """给 iframe 用的 HTML：去脚本/表单/框架，去 on* 事件与 javascript:，
    外链图片一律改走本机代理（挡掉追踪像素，也不泄露你的 IP）。"""
    if not h:
        return ""
    h = _DANGER_TAGS.sub("", h)
    h = _DANGER_OPEN.sub("", h)
    h = re.sub(r"\son[a-z]+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", h, flags=re.I)
    h = re.sub(r"(href|src)\s*=\s*([\"'])\s*javascript:[^\"']*\2", r"\1=\"#\"", h, flags=re.I)

    def _img(mm):
        url = (mm.group(2) or "").strip()
        if url.startswith("cid:"):
            cid = url[4:].strip().strip("<>")
            return f'src="/api/mail/cid?m={msg_id}&cid={quote(cid, safe="")}"'
        if url.startswith("data:"):
            return 'src="" data-blocked="1"'
        if url.startswith(("http://", "https://")):
            return f'src="/api/mail/img?m={msg_id}&u={quote(url, safe="")}"'
        return 'src="" data-blocked="1"'

    h = re.sub(r'src\s*=\s*(["\'])([^"\']*)\1', _img, h, flags=re.I)
    h = re.sub(r'\ssrcset\s*=\s*(["\'])[^"\']*\1', "", h, flags=re.I)
    if not show_imgs:
        # 默认不加载任何图片：追踪像素靠这个挡掉；用户点「显示图片」才走 imgs=1 重渲染
        h = re.sub(r"<img\b", '<img data-hide="1"', h, flags=re.I)
    inject = ('<style>body{background:#0a1322;color:#e6eefc;font:13px/1.8 "Noto Sans SC",'
              'system-ui,sans-serif;word-break:break-word;margin:0;padding:2px 4px}'
              'a{color:#7fb0ff}img{max-width:100%;height:auto}img[data-hide="1"]{display:none}'
              'table{max-width:100%}blockquote{border-left:2px solid #2b3a52;margin:6px 0;'
              'padding-left:10px;color:#a9b8d0}</style>'
              '<base target="_blank">')
    return "<!DOCTYPE html><html><head><meta charset=\"utf-8\">" + inject + "</head><body>" + h + "</body></html>"


def _att_dir(msg_id: int) -> Path:
    d = HOME / "mail_atts" / str(msg_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ingest_atts(msg_id: int, atts, conn=None) -> int:
    """落附件。conn 传入时复用调用方事务——否则同一 db 文件开第二个写连接会 database is locked。"""
    if not atts:
        return 0
    d = _att_dir(msg_id)
    if conn is None:
        with get_conn() as c:
            return _ingest_atts(msg_id, atts, conn=c)
    for i, (name, mime, data, inline, cid) in enumerate(atts):
        safe = _safe_name(name)
        p = d / f"{i:02d}-{safe}"
        try:
            p.write_bytes(data)
        except OSError:
            continue
        conn.execute("""INSERT OR REPLACE INTO mail_atts(msg_id, idx, filename, mime, size, path, is_inline, cid)
                     VALUES (?,?,?,?,?,?,?,?)""",
                  (msg_id, i, safe, mime, len(data), str(p), inline, cid or ""))
    conn.commit()
    return len(atts)



def _after_ingest(c, msg_id, folder_key=None):
    """R240：新信落库后补 `folder_key` / 会话线程 / 全文索引。

    邮件工作台按 `folder_key` 分文件夹、按 `thread_id` 折会话、按 FTS 搜正文 —— 这三样
    由 `mail_workbench.index_msg` 一次补齐。补齐失败只影响本地管理能力，不该让收信中段，
    所以这里吞异常只打日志。
    """
    if not msg_id:
        return
    try:
        from app.mail_workbench import index_msg
        if folder_key:
            c.execute("UPDATE mail_msgs SET folder_key=? WHERE id=? AND "
                      "(folder_key IS NULL OR folder_key='')", (folder_key, msg_id))
        index_msg(c, msg_id)
    except Exception as e:
        print("[mail] index skipped:", type(e).__name__, e)


def _sync_imap(acc, limit=30, folder="INBOX"):
    conn = _imap_open(acc)
    added = 0
    try:
        typ, _ = conn.select(folder, readonly=True)
        if typ != "OK":
            raise RuntimeError(f"打不开文件夹 {folder}")
        typ, data = conn.uid("search", None, "ALL")
        uids = (data[0] or b"").split() if typ == "OK" else []
        uids = uids[-int(limit):]
        # 一次往返把整箱 FLAGS 拿回来（不下正文），让「已读 / 星标」跟服务器一致；
        # 否则界面上的未读数只是本地自己数出来的，和手机/网页上的读态对不上。
        try:
            typ_f, data_f = conn.uid("fetch", b"1:*", "(UID FLAGS)")
            if typ_f == "OK":
                with get_conn() as cf:
                    n_upd = 0
                    for item in (data_f or []):
                        # 只取 FLAGS 时 imaplib 直接给 bytes（没有 literal），取正文时才是 (meta, body) 元组
                        head = item[0] if isinstance(item, tuple) else item
                        if isinstance(head, bytes):
                            meta = head.decode("utf-8", "replace")
                        else:
                            meta = str(head or "")
                        mu = re.search(r"UID (\d+)", meta)
                        if not mu:
                            continue
                        up = meta.upper()
                        cur_f = cf.execute(
                            "UPDATE mail_msgs SET seen=?, flagged=? WHERE account_id=? AND folder='inbox' AND uid=?",
                            (1 if "\\SEEN" in up else 0, 1 if "\\FLAGGED" in up else 0,
                             acc["id"], mu.group(1)))
                        n_upd += cur_f.rowcount or 0
                    cf.commit()
                    print("[imap] flags synced rows=%d" % n_upd)
        except Exception as e:
            print("[imap] flags sync skipped:", type(e).__name__, e)
        with get_conn() as c:
            for uid in reversed(uids):
                u = uid.decode()
                if c.execute("SELECT id FROM mail_msgs WHERE account_id=? AND folder=? AND uid=?",
                             (acc["id"], "inbox", u)).fetchone():
                    continue
                typ, raw = conn.uid("fetch", uid, "(RFC822 FLAGS)")
                if typ != "OK" or not raw or not isinstance(raw[0], tuple):
                    continue
                meta = raw[0][0]
                meta = meta.decode("utf-8", "replace") if isinstance(meta, bytes) else str(meta or "")
                seen = 1 if "\\SEEN" in meta.upper() else 0
                flagged = 1 if "\\FLAGGED" in meta.upper() else 0
                msg = _parse_msg(raw[0][1])
                # 之前靠 POP3 兜底收过的信，uid 是 "pop3:UIDL"，换 IMAP 后会以另一套 uid 再来一遍。
                # 用 msgid（没有就 subject+时间）认出同一封，把旧行改挂到 IMAP uid 上，避免整箱重复。
                mid = str(msg.get("Message-ID") or "").strip()
                subj = _dh(msg.get("Subject"))
                sent0 = _sent_at_of(msg)
                old = None
                if mid:
                    old = c.execute("SELECT id FROM mail_msgs WHERE account_id=? AND folder='inbox' "
                                    "AND msgid=? AND uid<>?", (acc["id"], mid, u)).fetchone()
                if not old:
                    old = c.execute("SELECT id FROM mail_msgs WHERE account_id=? AND folder='inbox' "
                                    "AND uid LIKE 'pop3:%' AND subject=? AND sent_at=?",
                                    (acc["id"], subj, sent0)).fetchone()
                if old:
                    c.execute("UPDATE mail_msgs SET uid=?, seen=?, flagged=?, "
                              "msgid=CASE WHEN msgid='' OR msgid IS NULL THEN ? ELSE msgid END WHERE id=?",
                              (u, seen, flagged, mid, old["id"]))
                    continue
                text, html, atts = _body_of(msg)
                sent = sent0
                cur = c.execute(
                    """INSERT OR IGNORE INTO mail_msgs(account_id, folder, uid, msgid, from_addr,
                       from_name, to_addrs, subject, sent_at, snippet, body_text, body_html,
                       seen, flagged, has_att, size)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (acc["id"], "inbox", u, str(msg.get("Message-ID") or ""),
                     _first_addr(msg.get("From")),
                     _dh(email.utils.parseaddr(str(msg.get("From") or ""))[0]),
                     _addr_list(msg.get("To")), _dh(msg.get("Subject")), sent,
                     re.sub(r"\s+", " ", text)[:240], text, html,
                     seen, flagged, 1 if atts else 0, len(raw[0][1])))
                if cur.lastrowid:
                    _ingest_atts(cur.lastrowid, atts, conn=c)
                    _after_ingest(c, cur.lastrowid, "inbox")
                added += 1
            c.execute("UPDATE mail_accounts SET last_sync_at=?, last_error=NULL WHERE id=?",
                      (datetime.now(timezone.utc).isoformat(timespec="seconds"), acc["id"]))
            c.commit()
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    return added


# ---------------------------------------------------------------- POP3 兜底
def _pop_host(acc):
    """IMAP 主机名换 pop. 前缀；没有 imap. 就用 smtp. 换，再不行按域名猜。"""
    for k in ("imap_host", "smtp_host"):
        h = (acc[k] or "").strip()
        if h.startswith(("imap.", "smtp.")):
            return "pop." + h.split(".", 1)[1]
    return ""


def _sync_pop3(acc, limit=30):
    """IMAP 不可用时用 POP3S 收信。只读不删：不在服务器上打 DELE，靠 UIDL 去重。"""
    host = _pop_host(acc)
    if not host:
        raise RuntimeError("推导不出 POP3 主机，无法兜底收信")
    port = 995
    try:
        port = int(acc["pop3_port"] or 995)
    except Exception:
        port = 995
    p = poplib.POP3_SSL(host, port, context=ssl.create_default_context(), timeout=30)
    added = 0
    try:
        p.user(acc["username"] or acc["email"])
        p.pass_(_dec(acc["secret_enc"]))
        _resp, lines, _oct = p.uidl()
        uids = {}
        for line in lines:
            parts = line.decode("ascii", "replace").split()
            if len(parts) >= 2:
                uids[int(parts[0])] = parts[1]      # 序号 -> UIDL
        seqs = sorted(uids)[-int(limit):]
        with get_conn() as c:
            for seq in reversed(seqs):
                u = "pop3:" + uids[seq]
                if c.execute("SELECT id FROM mail_msgs WHERE account_id=? AND folder=? AND uid=?",
                             (acc["id"], "inbox", u)).fetchone():
                    continue
                try:
                    _r, rlines, _o = p.retr(seq)
                except Exception:
                    continue
                raw = b"\r\n".join(rlines)
                try:
                    msg = _parse_msg(raw)
                    text, html, atts = _body_of(msg)
                except Exception:
                    continue
                sent = _sent_at_of(msg)
                cur = c.execute(
                    """INSERT OR IGNORE INTO mail_msgs(account_id, folder, uid, msgid, from_addr,
                       from_name, to_addrs, subject, sent_at, snippet, body_text, body_html,
                       seen, flagged, has_att, size)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (acc["id"], "inbox", u, str(msg.get("Message-ID") or ""),
                     _first_addr(msg.get("From")),
                     _dh(email.utils.parseaddr(str(msg.get("From") or ""))[0]),
                     _addr_list(msg.get("To")), _dh(msg.get("Subject")), sent,
                     re.sub(r"\s+", " ", text)[:240], text, html,
                     0, 0, 1 if atts else 0, len(raw)))
                if cur.lastrowid:
                    _ingest_atts(cur.lastrowid, atts, conn=c)
                    _after_ingest(c, cur.lastrowid, "inbox")
                added += 1
            c.commit()
    finally:
        try:
            p.quit()
        except Exception:
            pass
    return added


def _sync_account(acc, limit=30, folder="INBOX"):
    """先走 IMAP；IMAP 被拒（典型：163 只开了 POP3/SMTP 没开 IMAP/SMTP）就退到 POP3S。
    返回 (新增封数, 实际协议, IMAP 的错误信息)。"""
    imap_err = None
    try:
        return _sync_imap(acc, limit=limit, folder=folder), "imap", None
    except Exception as e:
        imap_err = f"{type(e).__name__}: {e}"
        if str(folder).upper() != "INBOX":
            raise
    try:
        added = _sync_pop3(acc, limit=limit)
    except Exception as e2:
        raise RuntimeError(f"IMAP {imap_err} ／ POP3 {type(e2).__name__}: {e2}")
    with get_conn() as c:
        c.execute("UPDATE mail_accounts SET last_error=? WHERE id=?",
                  (f"IMAP 失败：{imap_err} / POP3 OK（本次收信 {added} 封）", acc["id"]))
        c.commit()
    return added, "pop3", imap_err


# ---------------------------------------------------------------- SMTP
def _smtp_send(acc, to, cc, subject, body, in_reply_to="", atts=None, html=None, bcc=""):
    """atts: [(filename, mime, bytes)]；html 传了就走 text+html 双段，纯文本仍保留给不支持 HTML 的客户端。

    bcc 只进 SMTP 的信封收件人（`RCPT TO`），不进任何头 —— 密送的意义就在这儿。
    """
    msg = EmailMessage()
    msg["From"] = f"{acc['label'] or acc['email']} <{acc['email']}>" if acc["label"] else acc["email"]
    msg["To"] = to
    if cc:
        msg["Cc"] = cc
    msg["Subject"] = subject
    msg["Date"] = email.utils.formatdate(localtime=False)
    # 自己带 Message-ID，发出后能回报给调用方（报价单回环靠它去重）
    msg["Message-ID"] = email.utils.make_msgid(domain=(acc["email"].split("@")[-1] or "ai-workbench"))
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    msg.set_content(body or "")
    if html:
        msg.add_alternative(html, subtype="html")
    for name, mime, data in (atts or []):
        maintype, _, subtype = (mime or "application/octet-stream").partition("/")
        msg.add_attachment(data, maintype=maintype or "application",
                           subtype=subtype or "octet-stream", filename=name)

    host, port = acc["smtp_host"], int(acc["smtp_port"] or 465)
    user, pw = acc["username"] or acc["email"], _dec(acc["secret_enc"])
    rcpts = [x.strip() for x in _addr_list(f"{to or ''}, {cc or ''}, {bcc or ''}").split(",")
             if x.strip()]
    if not rcpts:
        raise RuntimeError("收件人地址为空")
    if (acc["smtp_mode"] or "ssl") == "starttls":
        s = smtplib.SMTP(host, port, timeout=25)
        s.ehlo()
        s.starttls(context=ssl.create_default_context())
        s.ehlo()
    else:
        s = smtplib.SMTP_SSL(host, port, timeout=25, context=ssl.create_default_context())
    try:
        s.login(user, pw)
        s.send_message(msg, to_addrs=rcpts)
    finally:
        try:
            s.quit()
        except Exception:
            pass
    return msg.get("Message-ID") or ""


# ---------------------------------------------------------------- 接口
def _acct(account_id=None):
    with get_conn() as c:
        if account_id:
            r = c.execute("SELECT * FROM mail_accounts WHERE id=?", (account_id,)).fetchone()
        else:
            r = c.execute("SELECT * FROM mail_accounts ORDER BY id LIMIT 1").fetchone()
    return dict(r) if r else None


@router.get("/api/mail/config")
def mail_config():
    with get_conn() as c:
        accs = [dict(r) for r in c.execute(
            """SELECT id,label,email,provider,imap_host,imap_port,smtp_host,smtp_port,
                      smtp_mode,username,created_at,last_sync_at,last_error,
                      length(secret_enc) AS seclen
               FROM mail_accounts ORDER BY id""").fetchall()]
        facts = [dict(r) for r in c.execute(
            "SELECT id,email,name,note,is_friend,friend_user_id FROM mail_contacts ORDER BY name,email")]
    for a in accs:
        a["secret_set"] = bool(a.pop("seclen", 0))
        err = a.get("last_error") or ""
        # IMAP 被拒但 POP3 能登：不算坏，收信照样能走
        a["recv_via"] = ("pop3" if "POP3 OK" in err else "") if err else "imap"
    return {"accounts": accs, "contacts": facts, "providers": PROVIDERS}


@router.post("/api/mail/accounts")
def mail_add_account(body: dict):
    provider = body.get("provider") or "custom"
    p = PROVIDERS.get(provider, PROVIDERS["custom"])
    host_imap = body.get("imap_host") or p["imap_host"]
    host_smtp = body.get("smtp_host") or p["smtp_host"]
    if not (host_imap and host_smtp):
        return {"ok": False, "error": "IMAP / SMTP 主机不能为空"}
    with get_conn() as c:
        cur = c.execute(
            """INSERT INTO mail_accounts(label,email,provider,imap_host,imap_port,imap_ssl,
                 smtp_host,smtp_port,smtp_mode,username,secret_enc)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (body.get("label") or "", body.get("email") or "", provider, host_imap,
             int(body.get("imap_port") or p["imap_port"]), 1 if body.get("imap_ssl", p["imap_ssl"]) else 0,
             host_smtp, int(body.get("smtp_port") or p["smtp_port"]),
             body.get("smtp_mode") or p["smtp_mode"],
             body.get("username") or body.get("email") or "", _enc(body.get("secret") or "")))
        acct_id = cur.lastrowid
        c.commit()
    t = mail_test(acct_id)
    return {"ok": True, "id": acct_id, "test": t}


@router.post("/api/mail/accounts/{acct_id}/secret")
def mail_set_secret(acct_id: int, body: dict):
    """补填 / 更换授权码：只改密文，改完立刻测一次。"""
    secret = (body.get("secret") or "").strip()
    if not secret:
        return {"ok": False, "error": "授权码不能为空"}
    with get_conn() as c:
        r = c.execute("SELECT id FROM mail_accounts WHERE id=?", (acct_id,)).fetchone()
        if not r:
            return {"ok": False, "error": "账号不存在"}
        c.execute("UPDATE mail_accounts SET secret_enc=?, last_error='' WHERE id=?",
                  (_enc(secret), acct_id))
        c.commit()
    t = _probe(_acct(acct_id))  # _probe 自己会把 last_error 写回
    return {"ok": True, "test": t}


@router.delete("/api/mail/accounts/{acct_id}")
def mail_del_account(acct_id: int):
    with get_conn() as c:
        c.execute("DELETE FROM mail_accounts WHERE id=?", (acct_id,))
        c.execute("DELETE FROM mail_msgs WHERE account_id=?", (acct_id,))
        c.commit()
    return {"ok": True}


@router.post("/api/mail/accounts/{acct_id}/test")
def mail_test(acct_id: int):
    acc = _acct(acct_id)
    if not acc:
        return {"ok": False, "error": "账号不存在"}
    return _probe(acc)


def _probe(acc):
    out = {"imap": "", "pop3": "", "smtp": ""}
    imap_ok = pop3_ok = smtp_ok = False
    t0 = time.time()
    try:
        conn = _imap_open(acc)
        typ, _ = conn.select("INBOX", readonly=True)
        conn.logout()
        imap_ok = True
        out["imap"] = f"OK（{int((time.time() - t0) * 1000)} ms）"
    except Exception as e:
        out["imap"] = f"失败：{type(e).__name__}: {e}"
    if not imap_ok:
        # IMAP 不通时探一下 POP3：163 常见「只开了 POP3/SMTP」，这时照样能收信
        t0 = time.time()
        host = _pop_host(acc)
        try:
            if not host:
                raise RuntimeError("推导不出 POP3 主机")
            p = poplib.POP3_SSL(host, 995, context=ssl.create_default_context(), timeout=20)
            p.user(acc["username"] or acc["email"])
            p.pass_(_dec(acc["secret_enc"]))
            n = p.stat()[0]
            p.quit()
            pop3_ok = True
            out["pop3"] = f"OK（{int((time.time() - t0) * 1000)} ms，服务器 {n} 封）"
        except Exception as e:
            out["pop3"] = f"失败：{type(e).__name__}: {e}"
    ok = imap_ok or pop3_ok
    t0 = time.time()
    try:
        host, port = acc["smtp_host"], int(acc["smtp_port"] or 465)
        if (acc["smtp_mode"] or "ssl") == "starttls":
            s = smtplib.SMTP(host, port, timeout=20)
            s.ehlo(); s.starttls(context=ssl.create_default_context()); s.ehlo()
        else:
            s = smtplib.SMTP_SSL(host, port, timeout=20, context=ssl.create_default_context())
        s.login(acc["username"] or acc["email"], _dec(acc["secret_enc"]))
        s.quit()
        smtp_ok = True
        out["smtp"] = f"OK（{int((time.time() - t0) * 1000)} ms）"
    except Exception as e:
        out["smtp"] = f"失败：{type(e).__name__}: {e}"
    ok = (imap_ok or pop3_ok) and smtp_ok
    if imap_ok and smtp_ok:
        err_msg = ""
    elif pop3_ok and smtp_ok:
        # 留着这段说明：前端据此显示「已通 · 走 POP3 收信」
        err_msg = f"IMAP {out['imap']} / POP3 {out['pop3']} / SMTP {out['smtp']}"
    else:
        err_msg = f"IMAP {out['imap']} / POP3 {out['pop3']} / SMTP {out['smtp']}"
    with get_conn() as c:
        c.execute("UPDATE mail_accounts SET last_error=? WHERE id=?", (err_msg, acc["id"]))
        c.commit()
    return {"ok": ok, **out}


@router.post("/api/mail/{acct_id}/sync")
def mail_sync(acct_id: int, limit: int = 30):
    acc = _acct(acct_id)
    if not acc:
        return {"ok": False, "error": "未配置邮箱账号，先到设置里加一个"}
    try:
        n, proto, imap_err = _sync_account(acc, limit=limit)
        with get_conn() as c:
            c.execute("UPDATE mail_accounts SET last_sync_at=? WHERE id=?",
                      (datetime.now(timezone.utc).isoformat(timespec="seconds"), acct_id))
            c.commit()
        note = ""
        if proto == "pop3":
            note = "IMAP 登录被拒，已改用 POP3 收信（163 的「POP3/SMTP」与「IMAP/SMTP」是两个独立开关）"
        # R240：新拉下来的信按规则归一次档（只对没跑过规则的信，重复同步不会二次动作）
        rules = {}
        try:
            from app.mail_workbench import apply_rules_to_new
            rules = apply_rules_to_new(acct_id)
        except Exception as e:
            rules = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        return {"ok": True, "added": n, "total": mail_count(acct_id),
                "proto": proto, "note": note, "imap_error": imap_err or "", "rules": rules}
    except Exception as e:
        with get_conn() as c:
            c.execute("UPDATE mail_accounts SET last_error=? WHERE id=?",
                      (f"{type(e).__name__}: {e}", acct_id))
            c.commit()
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def mail_count(acct_id):
    with get_conn() as c:
        r = c.execute("SELECT COUNT(*) FROM mail_msgs WHERE account_id=? AND folder='inbox'",
                      (acct_id,)).fetchone()
    return r[0] if r else 0


@router.get("/api/mail/list")
def mail_list(q: str = "", account_id: int = 0, limit: int = 80, folder: str = "inbox"):
    folder = "sent" if folder == "sent" else "inbox"
    sql = ("SELECT id,account_id,from_addr,from_name,to_addrs,subject,sent_at,snippet,"
           "seen,flagged,has_att FROM mail_msgs WHERE folder=?")
    args = [folder]
    if account_id:
        sql += " AND account_id=?"
        args.append(account_id)
    if q:
        sql += " AND (subject LIKE ? OR from_addr LIKE ? OR from_name LIKE ? OR snippet LIKE ?)"
        args += [f"%{q}%"] * 4
    sql += " ORDER BY sent_at DESC, id DESC LIMIT ?"
    args.append(int(limit))
    with get_conn() as c:
        rows = [dict(r) for r in c.execute(sql, args).fetchall()]
    unread = sum(1 for r in rows if not r["seen"])
    return {"items": rows, "unread": unread}


@router.get("/api/mail/msg/{msg_id}")
def mail_msg(msg_id: int, imgs: int = 0):
    with get_conn() as c:
        r = c.execute("SELECT * FROM mail_msgs WHERE id=?", (msg_id,)).fetchone()
        if not r:
            return {"ok": False, "error": "not_found"}
        c.execute("UPDATE mail_msgs SET seen=1 WHERE id=?", (msg_id,))
        atts = [dict(a) for a in c.execute(
            "SELECT id,filename,mime,size,is_inline FROM mail_atts WHERE msg_id=? ORDER BY idx",
            (msg_id,)).fetchall()]
        c.commit()
    d = dict(r)
    d["body_html_safe"] = _sanitize_html(d.get("body_html") or "", msg_id, show_imgs=bool(imgs))
    d["atts"] = atts
    return {"ok": True, **d}


@router.get("/api/mail/att/{att_id}")
def mail_att(att_id: int):
    with get_conn() as c:
        a = c.execute("SELECT * FROM mail_atts WHERE id=?", (att_id,)).fetchone()
    if not a:
        return Response("not found", status_code=404, media_type="text/plain; charset=utf-8")
    p = Path(a["path"])
    if not p.exists():
        return Response("附件文件不在磁盘上（可能已被清理），请对该邮件重新拉取",
                        status_code=410, media_type="text/plain; charset=utf-8")
    return FileResponse(str(p), filename=a["filename"], media_type=a["mime"] or "application/octet-stream")


@router.get("/api/mail/cid")
def mail_cid(m: int = 0, cid: str = ""):
    """正文里 cid:xxx 的内嵌图，从附件里按 Content-ID 找。"""
    if not cid:
        return Response("", status_code=404)
    with get_conn() as c:
        a = c.execute("SELECT * FROM mail_atts WHERE msg_id=? AND lower(cid)=lower(?)",
                      (m, cid)).fetchone()
    if not a or not Path(a["path"]).exists():
        return Response("", status_code=404)
    return FileResponse(a["path"], media_type=a["mime"] or "image/png")


def _is_public_host(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(socket.gethostbyname(host))
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved)
    except Exception:
        return False


@router.get("/api/mail/img")
def mail_img(m: int = 0, u: str = ""):
    """图片代理：正文里外链图片走本机拉，挡追踪像素（对方拿不到你的 IP）。"""
    parsed = urlparse(u)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return Response("bad url", status_code=400, media_type="text/plain; charset=utf-8")
    # http://127.0.0.1 这类内网地址一律拒绝，避免被拿来当跳板
    if not _is_public_host(parsed.hostname):
        return Response("blocked", status_code=403, media_type="text/plain; charset=utf-8")
    try:
        req = urllib.request.Request(u, headers={
            "User-Agent": "Mozilla/5.0 (compatible; AIWorkbench/176)",
            "Accept": "image/*"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            ct = resp.headers.get("Content-Type", "image/png")
            data = resp.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            return Response("too large", status_code=413, media_type="text/plain; charset=utf-8")
        if not ct.lower().startswith("image/"):
            return Response("not an image", status_code=415, media_type="text/plain; charset=utf-8")
        return Response(data, media_type=ct, headers={"Cache-Control": "max-age=86400"})
    except Exception as e:
        return Response(f"fetch failed: {e}", status_code=502, media_type="text/plain; charset=utf-8")


@router.post("/api/mail/msg/{msg_id}/refetch")
def mail_refetch(msg_id: int):
    """对已收过的信再拉一次原始报文：补附件、补 HTML 正文（旧版本收的信没有落附件）。"""
    with get_conn() as c:
        mm = c.execute("SELECT * FROM mail_msgs WHERE id=?", (msg_id,)).fetchone()
    if not mm:
        return {"ok": False, "error": "not_found"}
    if mm["folder"] != "inbox":
        return {"ok": False, "error": "只有收件箱里的信能重新拉取"}
    acc = _acct(mm["account_id"])
    if not acc:
        return {"ok": False, "error": "这个信的邮箱账号已被删除"}
    try:
        conn = _imap_open(acc)
    except Exception as e:
        return {"ok": False, "error": f"连不上邮箱：{type(e).__name__}: {e}"}
    try:
        conn.select("INBOX", readonly=True)
        typ, raw = conn.uid("fetch", str(mm["uid"]).encode(), "(RFC822)")
        if typ != "OK" or not raw or not isinstance(raw[0], tuple):
            return {"ok": False, "error": "服务器上没有这封了（可能已在邮箱里被删除）"}
        msg = _parse_msg(raw[0][1])
        text, html, atts = _body_of(msg)
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    with get_conn() as c:
        c.execute("""UPDATE mail_msgs SET body_text=?, body_html=?, has_att=?,
                     snippet=CASE WHEN snippet='' OR snippet IS NULL THEN ? ELSE snippet END
                     WHERE id=?""",
                  (text, html, 1 if atts else 0, re.sub(r"\s+", " ", text)[:240], msg_id))
        c.commit()
    n = _ingest_atts(msg_id, atts)
    return {"ok": True, "atts": n, "has_html": bool(html)}


@router.delete("/api/mail/msg/{msg_id}")
def mail_msg_delete(msg_id: int):
    with get_conn() as c:
        c.execute("DELETE FROM mail_msgs WHERE id=?", (msg_id,))
        c.commit()
    return {"ok": True}


@router.post("/api/mail/send")
def mail_send(body: dict):
    acct = _acct(body.get("account_id"))
    if not acct:
        return {"ok": False, "error": "未配置邮箱账号"}
    to = body.get("to") or ""
    subject = body.get("subject") or "(无主题)"
    text = body.get("body") or ""
    cc = body.get("cc") or ""
    if not to.strip():
        return {"ok": False, "error": "收件人不能为空"}
    try:
        mid = _smtp_send(acct, to, cc, subject, text, body.get("in_reply_to") or "")
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with get_conn() as c:
        cur = c.execute(
            """INSERT INTO mail_msgs(account_id, folder, uid, msgid, from_addr, from_name,
                 to_addrs, subject, sent_at, snippet, body_text, seen)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,1)""",
            (acct["id"], "sent", f"local-{int(time.time()*1000)}", mid,
             acct["email"], acct["label"] or acct["email"], to, subject, now,
             re.sub(r"\s+", " ", text)[:240], text))
        _after_ingest(c, cur.lastrowid, "sent")
        c.commit()
    return {"ok": True, "smtp_message_id": mid}


# ---------------------------------------------------------------- 联系人 / 好友
@router.get("/api/mail/contacts")
def contacts_list():
    with get_conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM mail_contacts ORDER BY is_friend DESC, name, email").fetchall()]
    return {"items": rows}


@router.post("/api/mail/contacts")
def contact_add(body: dict):
    em = (body.get("email") or "").strip().lower()
    if not em:
        return {"ok": False, "error": "邮箱不能为空"}
    with get_conn() as c:
        c.execute("INSERT OR IGNORE INTO mail_contacts(email,name,note) VALUES (?,?,?)",
                  (em, body.get("name") or "", body.get("note") or ""))
        c.execute("UPDATE mail_contacts SET name=COALESCE(NULLIF(?,''),name), note=COALESCE(NULLIF(?,''),note) WHERE email=?",
                  (body.get("name") or "", body.get("note") or "", em))
        c.commit()
    return {"ok": True}


@router.delete("/api/mail/contacts/{cid}")
def contact_del(cid: int):
    with get_conn() as c:
        c.execute("DELETE FROM mail_contacts WHERE id=?", (cid,))
        c.commit()
    return {"ok": True}


@router.post("/api/mail/friends/request")
def friend_request(body: dict):
    """按工作台用户的邮箱加好友：对方在自己的收件箱里能看到这条请求。"""
    em = (body.get("email") or "").strip().lower()
    me = int(body.get("me") or 0)
    if not em:
        return {"ok": False, "error": "邮箱不能为空"}
    with get_conn() as c:
        u = c.execute("SELECT id, username, display_name, email FROM users WHERE lower(email)=?",
                      (em,)).fetchone()
        if not u:
            # 对方还不是工作台用户：只存联系人，好友关系等他也注册后再建
            c.execute("INSERT OR IGNORE INTO mail_contacts(email,name) VALUES (?,?)", (em, ""))
            c.commit()
            return {"ok": False, "error": "这个邮箱还不是工作台用户，已存为联系人；等他注册后可以再加好友",
                    "saved_contact": True}
        if int(u["id"]) == me:
            return {"ok": False, "error": "不能加自己"}
        if c.execute("SELECT id FROM mail_friend_req WHERE from_user=? AND to_user=? AND status='pending'",
                     (me, u["id"])).fetchone():
            return {"ok": False, "error": "已经发过请求，等对方确认"}
        c.execute("INSERT INTO mail_friend_req(from_user,to_user) VALUES (?,?)", (me, u["id"]))
        c.commit()
    return {"ok": True, "to": u["display_name"] or u["username"]}


@router.get("/api/mail/friends")
def friends_list(me: int = 0):
    with get_conn() as c:
        reqs = [dict(r) for r in c.execute(
            """SELECT r.id, r.from_user, r.created_at, u.display_name, u.username, u.email
               FROM mail_friend_req r JOIN users u ON u.id=r.from_user
               WHERE r.to_user=? AND r.status='pending'""", (me,)).fetchall()]
        frids = [dict(r) for r in c.execute(
            """SELECT c.id, c.email, c.name, c.friend_user_id, u.display_name
               FROM mail_contacts c LEFT JOIN users u ON u.id=c.friend_user_id
               WHERE c.is_friend=1""").fetchall()]
    return {"pending": reqs, "friends": frids}


@router.post("/api/mail/friends/reply")
def friend_reply(body: dict):
    rid = int(body.get("req_id") or 0)
    accept = bool(body.get("accept"))
    with get_conn() as c:
        r = c.execute("SELECT * FROM mail_friend_req WHERE id=?", (rid,)).fetchone()
        if not r:
            return {"ok": False, "error": "请求不存在"}
        c.execute("UPDATE mail_friend_req SET status=?, decided_at=datetime('now') WHERE id=?",
                  ("accepted" if accept else "declined", rid))
        if accept:
            for uid, other in ((r["to_user"], r["from_user"]), (r["from_user"], r["to_user"])):
                u = c.execute("SELECT email, display_name, username FROM users WHERE id=?",
                              (other,)).fetchone()
                if not u or not u["email"]:
                    continue
                c.execute("""INSERT INTO mail_contacts(email,name,is_friend,friend_user_id)
                             VALUES (?,?,1,?) ON CONFLICT(email) DO UPDATE SET
                             is_friend=1, friend_user_id=excluded.friend_user_id""",
                          (u["email"].lower(), u["display_name"] or u["username"], other))
        c.commit()
    return {"ok": True, "accepted": accept}
