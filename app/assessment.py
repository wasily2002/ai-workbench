"""重要数据评估（P0-3）：对数据集做影响评估，结论落库并回写 datasets.important_data。"""
import hashlib
import json
from datetime import datetime, timezone

from app.db import get_conn

QUESTIONS = [
    ("scale", "是否达到重要数据规模（如 10 万人以上个人信息 / 1 万人以上敏感个人信息）"),
    ("domain", "是否属于行业领域重要数据目录范围"),
    ("export", "是否存在向境外提供的情形"),
    ("impact", "泄露是否可能危害国家安全、经济运行或公共利益"),
]


def _score(answers):
    return sum(1 for a in answers.values() if a)


def assess(dataset_id, answers=None, assessor_id=None, note=""):
    answers = answers or {}
    with get_conn() as conn:
        ds = conn.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if not ds:
            return {"ok": False, "reason": "dataset_not_found"}
        score = _score(answers)
        conclusion = "important_data" if score >= 2 else ("normal_data" if score == 0 else "review_needed")
        report = {"dataset_id": dataset_id, "answers": answers, "score": score,
                  "conclusion": conclusion, "questions": [q[1] for q in QUESTIONS],
                  "note": note, "assessed_at": datetime.now(timezone.utc).isoformat()}
        report_hash = hashlib.sha256(json.dumps(report, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        cur = conn.execute(
            """INSERT INTO data_assessments(dataset_id, assessor_id, assessment_type, conclusion,
                report_json, report_hash, completed_at) VALUES (?,?, 'important_data', ?,?,?, datetime('now'))""",
            (dataset_id, assessor_id, conclusion, json.dumps(report, ensure_ascii=False), report_hash))
        conn.execute("UPDATE datasets SET important_data=? WHERE id=?",
                     (1 if conclusion == "important_data" else 0, dataset_id))
        conn.commit()
    return {"id": cur.lastrowid, "conclusion": conclusion, "score": score, "report_hash": report_hash}


def latest(dataset_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM data_assessments WHERE dataset_id=? ORDER BY id DESC LIMIT 1",
                           (dataset_id,)).fetchone()
    return dict(row) if row else None


def is_important(dataset_id):
    row = latest(dataset_id)
    return bool(row and row["conclusion"] == "important_data")
