"""切片 5：中文查询必须能检索（回归：FTS5 syntax error near ""）。"""
from app.db import get_conn
from app.indexer import build_match_query, index_file, index_filename, search_fts, search_filename
from app.import_api import *  # noqa: F401,F403  确保 importer 侧常量已加载


def test_build_match_query_is_fts_safe():
    assert build_match_query("工作台是什么") == '"工作台" OR "是" OR "什么"'
    assert build_match_query("") == ""
    assert build_match_query("AND OR NOT") == ""
    # 纯标点 token 必须被丢掉，否则 FTS5 报 syntax error
    assert build_match_query('他说"你好"') == '"他" OR "说" OR "你好"'
    assert build_match_query("Hello, world!") == '"Hello" OR "world"'


def test_chinese_query_hits_chunk():
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO files(title, original_path, mime, source_type) "
                           "VALUES ('笔记','/tmp/a.md','text/markdown','file')")
        fid = cur.lastrowid
        v = conn.execute("INSERT INTO file_versions(file_id, blob_sha256, size) VALUES (?,?,?)",
                         (fid, "sha-test", 10))
        vid = v.lastrowid
        conn.execute("UPDATE files SET current_version_id=? WHERE id=?", (vid, fid))
        conn.commit()
    index_file(fid, vid, "sha-test", "这是工作台的说明文档，讲清楚了本地优先的检索方式。")
    index_filename(fid, "工作台说明", "/tmp/a.md")

    hits = search_fts("工作台")
    assert any(h["file_id"] == fid for h in hits)
    # 之前这里会抛 sqlite3.OperationalError: fts5: syntax error near ""
    assert search_fts("工作台是什么") is not None
    assert any(h["id"] == fid for h in search_filename("工作台说明"))
