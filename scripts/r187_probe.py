# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.indexer import tokenize_zh, build_match_query, search_fts
from app.db import get_conn

for w in ("客户", "台账", "报价", "工作台"):
    q = build_match_query(w)
    print(repr(w), "-> jieba", repr(tokenize_zh(w)), "| match", repr(q), "| search_fts", len(search_fts(w, 20)))
    with get_conn() as c:
        bare = c.execute("SELECT COUNT(*) n FROM chunks_fts WHERE chunks_fts MATCH ?", (w,)).fetchone()["n"]
        quoted = c.execute("SELECT COUNT(*) n FROM chunks_fts WHERE chunks_fts MATCH ?", ('"%s"' % w,)).fetchone()["n"]
        print("   bare", bare, "| quoted", quoted)
        if bare:
            for r in c.execute("SELECT c.chunk_text, f.title FROM chunks c JOIN chunks_fts fts ON fts.chunk_id=c.id "
                               "JOIN files f ON f.id=c.file_id WHERE chunks_fts MATCH ? LIMIT 3", (w,)):
                print("    ->", r["title"], "|", r["chunk_text"][:70].replace("\n", " "))
