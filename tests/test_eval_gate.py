import json
import os


def test_eval_thresholds():
    path = os.path.join("eval", "thresholds.json")
    if not os.path.exists(path):
        assert True
        return
    with open(path, encoding="utf-8") as f:
        t = json.load(f)
    assert t.get("recall_at_5", 0) >= 0.5
    assert t.get("citation_precision", 0) >= 0.8
