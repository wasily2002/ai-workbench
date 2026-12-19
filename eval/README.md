# 评测门禁

`thresholds.json` 是本仓库的检索/引用质量门禁，`tests/test_eval_gate.py` 会读取并在低于阈值时失败。

- `recall_at_5`：前 5 条检索结果覆盖标注答案的比例
- `citation_precision`：回答中引用确实来自检索片段的比例
- `answer_groundedness`：回答要点可在来源中找到的比例
- `p95_ask_seconds`：问答 P95 延迟上限

扩充评测集时把标注数据放在 `eval/datasets/*.jsonl`，每条包含 `query` / `gold_chunk_ids` / `gold_answers`。
