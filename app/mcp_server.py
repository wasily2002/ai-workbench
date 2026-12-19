import logging
from app.config import settings
from app.db import get_conn

logger = logging.getLogger("workbench.mcp")


def _log_call(tool, args, result):
    try:
        with get_conn() as conn:
            conn.execute("INSERT INTO mcp_call_log(tool, args, result) VALUES (?,?,?)",
                         (tool, str(args)[:500], result[:500]))
            conn.commit()
    except Exception: pass


def search_knowledge(query, limit=5):
    from app.indexer import search_fts
    r = search_fts(query, limit)
    _log_call("search_knowledge", {"query": query}, f"{len(r)} hits")
    return r


def get_file(file_id):
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
        return dict(r) if r else {}


def list_recent(limit=20):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, title, mime, source_type, created_at FROM files WHERE deleted_at IS NULL ORDER BY id DESC LIMIT ?",
            (limit,)).fetchall()]


def timeline_query(from_="", to="", type_="", limit=50):
    with get_conn() as conn:
        sql = "SELECT * FROM events WHERE 1=1"
        params = []
        if type_: sql += " AND type=?"; params.append(type_)
        if from_: sql += " AND created_at>=?"; params.append(from_)
        if to: sql += " AND created_at<=?"; params.append(to)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def try_run_mcp():
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        logger.warning("FastMCP not installed"); return None
    mcp = FastMCP("ai-workbench")
    mcp.tool()(search_knowledge); mcp.tool()(get_file)
    mcp.tool()(list_recent); mcp.tool()(timeline_query)
    # D4：写工具只在 MCP_WRITE_TOOLS=true 时暴露（默认关，避免客户端误写）
    if getattr(settings, "MCP_WRITE_TOOLS", False):
        mcp.tool()(create_file_via_mcp)
        mcp.tool()(create_capture_via_mcp)
        mcp.tool()(add_tag_via_mcp)
    return mcp


# ---------------- D4：MCP 写工具 ----------------

def create_file_via_mcp(path: str, source_type: str = "mcp"):
    """导入一个本地文件到工作台（受 WORKBENCH_ROOTS 扫描范围限制）。"""
    from app.importer import import_file
    r = import_file(path, source_type=source_type)
    _log_call("create_file_via_mcp", {"path": path}, str(r)[:200])
    return r


def create_capture_via_mcp(url: str, title: str = "", content_md: str = ""):
    """把网页/文本 capture 进收件箱（幂等键为新建的 client_capture_id）。"""
    import secrets
    cid = secrets.token_hex(16)
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO captures(url, title, content_md, client_capture_id) VALUES (?,?,?,?)",
            (url, title, content_md, cid))
        conn.commit()
    _log_call("create_capture_via_mcp", {"url": url}, f"id={cur.lastrowid}")
    return {"capture_id": cur.lastrowid, "client_capture_id": cid}


def add_tag_via_mcp(file_id: int, tag: str):
    """给文件打标签（标签不存在则建）。"""
    with get_conn() as conn:
        r = conn.execute("SELECT id FROM tags WHERE name=?", (tag,)).fetchone()
        tid = r["id"] if r else conn.execute("INSERT INTO tags(name) VALUES (?)", (tag,)).lastrowid
        conn.execute("INSERT OR IGNORE INTO file_tags(file_id, tag_id) VALUES (?,?)", (file_id, tid))
        conn.commit()
    _log_call("add_tag_via_mcp", {"file_id": file_id, "tag": tag}, "ok")
    return {"file_id": file_id, "tag": tag}
