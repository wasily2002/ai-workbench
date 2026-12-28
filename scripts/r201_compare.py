# -*- coding: utf-8 -*-
"""R201 取证：对比「纯字面」与「混合召回」在同一批查询上的命中差异，输出 markdown 表格。

只读，直接打服务 8013（真实库 957 段向量索引）。
"""
import json
import sys
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8013"
QUERIES = [
    "备份聊天记录",          # 语料里写的是「会话导出 Markdown」→ 字面不中、语义该中
    "服务器风扇",            # 字面强命中，验证不退化
    "未成年支付拦截",
    "怎么把 AI 拉进群",
    "开票要交多少税",
]


def call(q, mode):
    u = f"{BASE}/api/search?q={urllib.parse.quote(q)}&limit=6&mode={mode}"
    with urllib.request.urlopen(u, timeout=300) as r:
        return json.loads(r.read().decode())


def main():
    lines = ["| 查询 | 纯字面 top1 | 混合 top1 | 混合 top3 来源 | 向量耗时 |",
             "|---|---|---|---|---|"]
    for q in QUERIES:
        a = call(q, "fts")
        b = call(q, "auto")
        h1 = a["hits"][0]["title"] if a["hits"] else "（无命中）"
        b1 = b["hits"][0]["title"] if b["hits"] else "（无命中）"
        srcs = " / ".join(f"{x['matched_by']}:{x['title'][:18]}" for x in b["hits"][:3])
        lines.append(f"| {q} | {h1} | {b1} | {srcs} | {b['vec'].get('total_ms')} ms |")
    out = "\n".join(lines)
    print(out)
    open(r"D:\wbshots\r201_compare.md", "w", encoding="utf-8").write(out)


if __name__ == "__main__":
    sys.exit(main())
