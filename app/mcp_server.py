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
    return mcp
