import jieba
from app.db import get_conn

MAX_CHARS = 1200
OVERLAP = 150
STRATEGY_VERSION = "1.0"


def tokenize_zh(text):
    return " ".join(jieba.cut(text or ""))


FTS_KEYWORDS = {"AND", "OR", "NOT", "NEAR"}


def build_match_query(text, prefix=False):
    """把用户输入变成 FTS5 安全的 MATCH 表达式：逐词加引号，OR 连接。

    直接拿 tokenize_zh 的结果去 MATCH，遇到中文/标点（如 "工作台是什么"）会抛
    `fts5: syntax error near ""`，因为空串与裸符号都会被 FTS5 当语法解析。

    prefix=True 用于文件名索引（`files_fts` 用 unicode61 分词，中文整段是一个 token），
    以 `"工作台"*` 形式做前缀匹配，才能命中"工作台说明.md"。
    """
    parts = []
    for tok in tokenize_zh(text).split():
        tok = tok.strip()
        if not tok or tok.upper() in FTS_KEYWORDS:
            continue
        if not any(ch.isalnum() for ch in tok):  # 纯标点（如 "," "!" """）留给 FTS 只会报语法错
            continue
        quoted = '"' + tok.replace('"', '""') + '"'
        parts.append(quoted + "*" if prefix else quoted)
    return " OR ".join(parts)


def split_chunks(text, max_chars=MAX_CHARS, overlap=OVERLAP):
    if not text: return []
    chunks, start, idx = [], 0, 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        chunks.append({"chunk_index": idx, "chunk_text": text[start:end],
                       "heading_path": "", "page_no": None, "start_offset": start,
                       "end_offset": end, "chunk_strategy_version": STRATEGY_VERSION})
        if end == len(text): break
        start = end - overlap; idx += 1
    return chunks


def index_file(file_id, version_id, blob_sha, text):
    chunks = split_chunks(text)
    with get_conn() as conn:
        conn.execute("DELETE FROM chunks WHERE file_id=? AND version_id=?", (file_id, version_id))
        for c in chunks:
            cur = conn.execute(
                """INSERT INTO chunks(file_id, version_id, chunk_index, chunk_text,
                    heading_path, page_no, start_offset, end_offset, chunk_strategy_version)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (file_id, version_id, c["chunk_index"], c["chunk_text"], c["heading_path"],
                 c["page_no"], c["start_offset"], c["end_offset"], c["chunk_strategy_version"]))
            cid = cur.lastrowid
            conn.execute("INSERT INTO chunks_fts(chunk_id, chunk_text, heading_path) VALUES (?,?,?)",
                         (cid, tokenize_zh(c["chunk_text"]), c["heading_path"]))
        conn.commit()
    return len(chunks)


def search_fts(query, limit=20):
    match = build_match_query(query)
    if not match:
        return []
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT c.id, c.file_id, c.version_id, c.chunk_index, c.chunk_text, c.heading_path,
                      c.start_offset, c.end_offset, f.title
               FROM chunks c JOIN chunks_fts fts ON fts.chunk_id = c.id
               LEFT JOIN files f ON f.id = c.file_id
               WHERE chunks_fts MATCH ? LIMIT ?""", (match, limit)).fetchall()
    return [dict(r) for r in rows]


def index_filename(file_id, title, original_path):
    with get_conn() as conn:
        conn.execute("DELETE FROM files_fts WHERE file_id=?", (file_id,))
        conn.execute("INSERT INTO files_fts(file_id, title, original_path) VALUES (?,?,?)",
                     (file_id, title or "", original_path or ""))
        conn.commit()


def search_filename(query, limit=20):
    match = build_match_query(query, prefix=True)
    if not match:
        return []
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT f.id, f.title, f.original_path, f.mime, f.source_type
               FROM files_fts fts JOIN files f ON f.id = fts.file_id
               WHERE files_fts MATCH ? AND f.deleted_at IS NULL LIMIT ?""",
            (match, limit)).fetchall()
    return [dict(r) for r in rows]
