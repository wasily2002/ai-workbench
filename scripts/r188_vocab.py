# -*- coding: utf-8 -*-
import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.db import get_conn

with get_conn() as c:
    for t in ("chunks_fts_vocab", "files_fts_vocab"):
        try:
            n = c.execute("SELECT COUNT(*) n FROM %s" % t).fetchone()["n"]
            print(t, "exists rows=", n)
            for r in c.execute("SELECT term, doc FROM %s ORDER BY doc DESC LIMIT 12" % t):
                print("   ", r["term"], r["doc"])
        except Exception as e:
            print(t, "NO ->", e)

    t0 = time.time()
    txt = " ".join(r["chunk_text"] for r in c.execute("SELECT chunk_text FROM chunks LIMIT 400"))
    print("text chars", len(txt))
    import jieba
    words = [w for w in jieba.cut(txt) if 2 <= len(w) <= 4 and all("\u4e00" <= ch <= "\u9fa5" for ch in w)]
    from collections import Counter
    cnt = Counter(words)
    print("jieba 400 chunks: %.0f ms, vocab=%d" % ((time.time() - t0) * 1000, len(cnt)))
    print("top:", cnt.most_common(15))
