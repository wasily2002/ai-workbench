"""R89：置信度校准（单调保序）+ 风险—覆盖曲线 —— 把「路由有多像」换成「我多半对」。

问题
----
`cognition.evidence()` 给出的是 5 个离散档：0.92 / 0.80 / 0.60 / 0.38 / 0.15。它衡量的是
**路由有多像**，不是**我答对的概率**。界面把这个数当"可信度"展示，用户自然会读成 92%
—— 这就是过度自信（over-confidence）。ECE（Expected Calibration Error）就是量化它的
唯一标准做法：把预测按置信度分箱，比较"箱内平均置信度"与"箱内实际正确率"。

办法
----
保序回归（PAVA, pool adjacent violators）：把每个档位的经验正确率当成目标，拟合一条
**单调不降**的映射。单调性是硬约束——校准只许改变"我对这个分数有多信"，不许改变
"谁比谁更可信"；如果映射在某处下弯，说明两档的排序本身反了，那要修的是路由，不是校准。

纪律（与 R78/R80 一致）
----------------------
默认**关闭**。只有留出集上达标（见 `docs/R89_REPORT.md` 的判据）才打开；
未拟合、样本不足、单一标签时一律返回原分数，绝不"凭空造一个校准曲线"。

与论文的关系
------------
论文 §4.4 的元认知头要求"判断我知不知道"的模块本身要可测量。`outcome()` 已经把真实
结果回灌成 τ 的更新信号；本模块把同一批 (score, outcome) 用成校准样本——**同一个信号，
两种用途**：τ 管"要不要去查"，校准管"说出来的数有多大把握"。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Iterable

# 拟合所需的最小样本：少于这个数，经验正确率的抖动比校准收益还大
MIN_SAMPLES = 12
# 分箱数：只用于报告 ECE，不参与拟合（拟合是按档位做的，不是按箱）
BINS = 10
STATE_KEY = "calib"


# ---------------- 纯函数（可单独测，不碰数据库） ----------------

def _bucket(pairs: Iterable[tuple[float, int]]) -> list[tuple[float, float, int]]:
    """按分数聚合成 (分数, 正确率, 样本数)，分数升序。"""
    agg: dict[float, list[int]] = {}
    for s, ok in pairs:
        k = round(float(s), 6)
        a = agg.setdefault(k, [0, 0])
        a[0] += 1
        a[1] += int(bool(ok))
    return [(k, v[1] / v[0], v[0]) for k, v in sorted(agg.items())]


def pava(points: list[tuple[float, float, int]]) -> list[tuple[float, float]]:
    """保序回归：把 (分数, 经验正确率, 权重) 压成单调不降的 [(分数, 校准值)]。

    相邻块的正确率若违反单调，就合并成一个块并取加权平均（这是 PAVA 的定义）。
    """
    blocks: list[list[float]] = []            # [sum_w*y, sum_w, x_lo, x_hi]
    for x, y, w in points:
        blocks.append([y * w, float(w), x, x])
        while len(blocks) > 1 and (blocks[-2][0] / blocks[-2][1]) > (blocks[-1][0] / blocks[-1][1]):
            b = blocks.pop()
            a = blocks.pop()
            blocks.append([a[0] + b[0], a[1] + b[1], a[2], b[3]])
    out: list[tuple[float, float]] = []
    for sy, sw, x_lo, x_hi in blocks:
        v = round(sy / sw, 4)
        out.append((x_lo, v))
        if x_hi != x_lo:                      # 合并块：保留右端点，保证插值时台阶完整
            out.append((x_hi, v))
    return out


def apply(score: float | None, table: list[list[float]] | None) -> float | None:
    """按分段线性插值取校准值；表外按端点截断（不外推——外推会造出 >1 或 <0 的置信度）。"""
    if score is None or not table:
        return score
    xs = [float(r[0]) for r in table]
    ys = [float(r[1]) for r in table]
    s = float(score)
    if s <= xs[0]:
        return ys[0]
    if s >= xs[-1]:
        return ys[-1]
    for i in range(1, len(xs)):
        if s <= xs[i]:
            x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
            if x1 == x0:
                return y1
            return round(y0 + (y1 - y0) * (s - x0) / (x1 - x0), 4)
    return ys[-1]


def ece(pairs: list[tuple[float, int]], table: list[list[float]] | None = None,
        bins: int = BINS) -> float:
    """Expected Calibration Error：Σ (n_b/N)·|acc_b − conf_b|。

    `table` 给了就先把每个分数校准再看——所以"校准把 ECE 降了多少"是同一个函数两次调用。
    """
    if not pairs:
        return 0.0
    buckets: dict[int, list[float]] = {}
    for s, ok in pairs:
        conf = apply(s, table) if table else float(s)
        conf = max(0.0, min(1.0, float(conf)))
        b = min(bins - 1, int(conf * bins))
        e = buckets.setdefault(b, [0.0, 0.0, 0])
        e[0] += conf
        e[1] += int(bool(ok))
        e[2] += 1
    n = len(pairs)
    return round(sum(abs(e[1] / e[2] - e[0] / e[2]) * e[2] / n for e in buckets.values()), 4)


def risk_coverage(pairs: list[tuple[float, int]], table: list[list[float]] | None = None,
                  stops: tuple[float, ...] = (0.1, 0.2, 0.3, 0.5, 0.7, 0.9, 1.0)) -> list[dict]:
    """选择性预测曲线：按置信度降序回答，覆盖率达到 c 时的错误率（风险）。

    这是商用上唯一有意义的问法——"我少答一部分，能把错误率压到多少"。
    """
    if not pairs:
        return []
    scored = sorted(((apply(s, table) if table else float(s), int(bool(ok)))
                     for s, ok in pairs), key=lambda t: -t[0])
    out = []
    for c in stops:
        k = max(1, int(round(len(scored) * c)))
        head = scored[:k]
        risk = 1 - sum(ok for _, ok in head) / len(head)
        out.append({"coverage": round(c, 2), "risk": round(risk, 3)})
    return out


def fit(pairs: list[tuple[float, int]]) -> dict:
    """拟合校准表。样本不足或只有单一标签时**拒绝拟合**（返回 ok=False）。"""
    pairs = [(float(s), int(bool(ok))) for s, ok in pairs if s is not None]
    if len(pairs) < MIN_SAMPLES:
        return {"ok": False, "reason": "too_few", "n": len(pairs), "min": MIN_SAMPLES}
    labels = {ok for _, ok in pairs}
    if len(labels) < 2:
        return {"ok": False, "reason": "single_label", "n": len(pairs)}
    pts = _bucket(pairs)
    table = pava(pts)
    return {"ok": True, "n": len(pairs), "levels": len(pts),
            "table": [[x, y] for x, y in table],
            "ece_raw": ece(pairs), "ece_cal": ece(pairs, table),
            "buckets": [{"score": x, "acc": round(y, 3), "n": w} for x, y, w in pts]}


# ---------------- 落库（与认知层共用同一个 SQLite） ----------------

def _load_state() -> dict:
    from app import cognition
    with cognition._db() as c:
        return cognition._state_get(c, STATE_KEY, {}) or {}


def _save_state(state: dict) -> dict:
    from app import cognition
    with cognition._db() as c:
        cognition._state_set(c, STATE_KEY, state)
    return state


def status() -> dict:
    st = _load_state()
    return {"enabled": bool(st.get("enabled")), "fitted": bool(st.get("table")),
            "n": st.get("n", 0), "fit_at": st.get("fit_at"),
            "ece_raw": st.get("ece_raw"), "ece_cal": st.get("ece_cal"),
            "table": st.get("table") or [],
            "criteria": st.get("criteria") or {}}


def calibrate(score: float | None) -> float | None:
    """judge() 的入口：只在「已拟合 且 已启用」时改分数。"""
    st = _load_state()
    if not st.get("enabled") or not st.get("table"):
        return score
    return apply(score, st["table"])


def save_fit(result: dict, enable: bool | None = None, criteria: dict | None = None) -> dict:
    st = _load_state()
    if not result.get("ok"):
        return {"ok": False, "reason": result.get("reason"), "status": status()}
    st.update({"table": result["table"], "n": result["n"], "levels": result["levels"],
               "ece_raw": result["ece_raw"], "ece_cal": result["ece_cal"],
               "fit_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "buckets": result.get("buckets")})
    if enable is not None:
        st["enabled"] = bool(enable)
    if criteria is not None:
        st["criteria"] = criteria
    _save_state(st)
    return {"ok": True, "status": status()}


def set_enabled(on: bool) -> dict:
    st = _load_state()
    if on and not st.get("table"):
        return {"ok": False, "reason": "not_fitted", "status": status()}
    st["enabled"] = bool(on)
    _save_state(st)
    return {"ok": True, "status": status()}


def fit_from_log(limit: int = 2000) -> dict:
    """生产路径：用 `cognition_log` 里带 outcome 的真实结果当样本（同一信号，两种用途）。"""
    from app import cognition
    with cognition._db() as c:
        rows = c.execute("SELECT score, outcome FROM cognition_log"
                         " WHERE outcome IS NOT NULL AND score IS NOT NULL"
                         " ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    pairs = [(float(r["score"]), int(r["outcome"])) for r in rows]
    out = fit(pairs)
    out["source"] = "cognition_log"
    return out


def evaluate(pairs: list[tuple[float, int]], table: list[list[float]] | None = None) -> dict:
    """一组数：ECE、覆盖率—风险曲线、以及在覆盖率 70% 处的两个风险值。"""
    raw = risk_coverage(pairs)
    cal = risk_coverage(pairs, table) if table else None
    at70 = next((r["risk"] for r in raw if r["coverage"] == 0.7), None)
    at70c = next((r["risk"] for r in (cal or []) if r["coverage"] == 0.7), None)
    return {"n": len(pairs), "ece_raw": ece(pairs), "ece_cal": ece(pairs, table),
            "risk@0.7_raw": at70, "risk@0.7_cal": at70c,
            "curve_raw": raw, "curve_cal": cal,
            "buckets": [{"score": x, "acc": round(y, 3), "n": w}
                        for x, y, w in _bucket(pairs)]}


def dumps(state: dict) -> str:
    return json.dumps(state, ensure_ascii=False)
