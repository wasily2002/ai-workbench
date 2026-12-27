# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.indexer import search_fts  # noqa: E402

for q in ("报价", "客户", "台账", "工作台", "会议", "规则", "接口"):
    hits = search_fts(q, limit=3)
    print(q, "->", len(hits or []), [h.get("title") for h in (hits or [])][:3])
