"""R93-5：语料自训检索编码器（PPMI + 截断 SVD），并与词面基线同口径对打。

**为什么自己训**：本机没有 CUDA、也下不动任何预训练模型（R78/R80 已实测：在线句向量
14.7 s/次，1.5B 当编码器 r@8 勉强但 r@1 崩）。所以唯一可用的"语义"来源是**语料自己**：
把「词—段」共现矩阵做正点互信息（PPMI）加权后截断 SVD，得到每个词的稠密向量；
段的向量 = 段内词的 tf-idf 加权平均。这等价于 LSA/词向量版的检索，参数量只有
词表 × 128（约 190 万浮点，7.6 MB），训练时间在 CPU 上是秒级。

**判据（与 R78/R80/R91 同一套，先量再决定）**：
1. 域内 hit@1 / hit@3 / hit@8 不能低于词面基线（R90：11/24）；
2. 域外（cal-25..34）必须仍然拒识（命中率不升高）；
3. 单次查询延迟 < 150 ms（用户可感知的商用门槛）。

三条全过才允许翻默认开关；否则如实记为负结果，默认保持 off。

用法：
    python scripts\\r93_encoder.py            # 训练 + 评测 + 写 eval/results/r93-encoder.json
    python scripts\\r93_encoder.py --dim 192  # 试别的维度
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
from pathlib import Path

os.environ.setdefault("COGNITION_WEB", "0")

import numpy as np  # noqa: E402

from app import cognition as cog  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "eval" / "results" / "r93-encoder.json"
DATASET = ROOT / "eval" / "datasets" / "cognition_calib.jsonl"


def load_eval() -> list[dict]:
    rows = []
    for line in DATASET.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def build(dim: int = 128):
    """返回 (vocab, W_word, doc_vecs, secs, idf)。

    矩阵规模：词表 ~15k × 段 ~5.5k，用 scipy 稀疏 → 稠密 SVD（截 128 维）。
    内存峰值 ≈ 15k×128 float32 ≈ 7.6 MB，本机毫无压力。
    """
    from scipy.sparse import csr_matrix
    from scipy.sparse.linalg import svds

    secs = cog._corpus()
    sets, idf, hi = cog._tok_index(secs)
    vocab = {w: i for i, w in enumerate(sorted(idf))}
    n_doc, n_voc = len(sets), len(vocab)
    rows, cols, vals = [], [], []
    for d, s in enumerate(sets):
        for w in s:
            j = vocab.get(w)
            if j is None:
                continue
            rows.append(d)
            cols.append(j)
            vals.append(1.0)          # 二值共现（段内出现即 1），PPMI 只看共现不看频次
    X = csr_matrix((vals, (rows, cols)), shape=(n_doc, n_voc), dtype=np.float32)

    # PPMI：pmi = log( p(w,d) / (p(w)p(d)) )，负值截 0。等价于 log( count*N / (row*col) )
    total = float(X.sum())
    if total <= 0:
        raise RuntimeError("空语料")
    colsum = np.asarray(X.sum(axis=0)).ravel()          # 每词出现段数
    rowsum = np.asarray(X.sum(axis=1)).ravel()          # 每段词数
    Xc = X.tocoo()
    pmi = np.log((Xc.data * total) / (colsum[Xc.col] * rowsum[Xc.row]) + 1e-12)
    keep = pmi > 0
    P = csr_matrix((pmi[keep], (Xc.row[keep], Xc.col[keep])),
                   shape=(n_doc, n_voc), dtype=np.float32)
    k = min(dim, min(P.shape) - 1)
    U, S, Vt = svds(P, k=k)
    order = np.argsort(-S)
    # 段向量：U·S 归一化；词向量：Vt 转置归一化。查询走词向量平均。
    doc_vecs = U[:, order] * S[order]
    word_vecs = Vt[order].T.copy()
    doc_vecs /= (np.linalg.norm(doc_vecs, axis=1, keepdims=True) + 1e-9)
    word_vecs /= (np.linalg.norm(word_vecs, axis=1, keepdims=True) + 1e-9)
    return vocab, word_vecs, doc_vecs.astype(np.float32), secs, idf


def query_vec(q: str, vocab, word_vecs, idf) -> np.ndarray | None:
    toks = [w for w in cog._content_tokens(q) if w in vocab]
    if not toks:
        return None
    v = np.zeros(word_vecs.shape[1], dtype=np.float32)
    for w in toks:
        v += word_vecs[vocab[w]] * idf.get(w, 1.0)
    n = np.linalg.norm(v)
    return v / n if n > 0 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dim", type=int, default=128)
    ap.add_argument("--topk", type=int, default=8)
    args = ap.parse_args()

    t0 = time.perf_counter()
    vocab, word_vecs, doc_vecs, secs, idf = build(args.dim)
    t_build = time.perf_counter() - t0
    print(f"训练完成：词表 {len(vocab)} · 段 {len(secs)} · dim {word_vecs.shape[1]} · {t_build:.1f}s")

    rows = load_eval()
    hit = {1: 0, 3: 0, 8: 0}
    n_in = 0
    lat = []
    details = []
    ood_hit = 0
    n_ood = 0
    for r in rows:
        q = r["query"]
        t0 = time.perf_counter()
        v = query_vec(q, vocab, word_vecs, idf)
        if v is None:
            sims = np.zeros(len(secs), dtype=np.float32)
        else:
            sims = doc_vecs @ v
        top = np.argpartition(-sims, args.topk)[: args.topk]
        top = top[np.argsort(-sims[top])]
        lat.append((time.perf_counter() - t0) * 1000)
        # 命中口径与 R90 完全一致：答案串出现在 top-k 的**段文本**里
        texts = [secs[i][1].lower() for i in top]
        expects = [e.lower() for e in (r.get("expect") or [])]
        if r.get("label") == 1 or expects:
            n_in += 1
            best = None
            for rank, t in enumerate(texts, 1):
                if any(e in t for e in expects):
                    best = rank
                    break
            if best is not None:
                for k in (1, 3, 8):
                    if best <= k:
                        hit[k] += 1
            details.append({"id": r.get("id"), "q": q, "expect": expects,
                            "rank": best,
                            "top1": os.path.basename(secs[top[0]][0]) if len(top) else None,
                            "top1_sim": round(float(sims[top[0]]), 3)})
        else:
            n_ood += 1
            # 域外只看"顶 1 相似度是否高到会被当答案"：>0.55 视为误召（与 SEM_MIN 同口径）
            if len(top) and float(sims[top[0]]) > 0.55:
                ood_hit += 1
                details.append({"id": r.get("id"), "q": q, "ood": True,
                                "top1": os.path.basename(secs[top[0]][0]),
                                "top1_sim": round(float(sims[top[0]]), 3)})

    res = {
        "dim": int(word_vecs.shape[1]), "vocab": len(vocab), "docs": len(secs),
        "build_s": round(t_build, 1),
        "in_domain": {"n": n_in, "hit1": hit[1], "hit3": hit[3], "hit8": hit[8]},
        "baseline_lexical_hit8": 11,          # R90 实测（域内 24 题）
        "out_of_domain": {"n": n_ood, "false_hit": ood_hit},
        "latency_ms": {"p50": round(float(np.percentile(lat, 50)), 1),
                       "p95": round(float(np.percentile(lat, 95)), 1)},
        "threshold_sweep": [],
        "details": details,
    }

    # 阈值扫描：这套向量能不能**单独当答案门**？把域内通过率与域外误召一起看。
    # 结论写在 R93 报告里：域外最高相似度 0.955 > 域内中位数 0.703 → 不可分。
    sims_in = [d["top1_sim"] for d in details if "ood" not in d and d["top1_sim"] is not None]
    sims_ood = [d["top1_sim"] for d in details if d.get("ood")]
    for t in (0.30, 0.40, 0.50, 0.55, 0.60, 0.65, 0.70, 0.80):
        res["threshold_sweep"].append({
            "t": t,
            "in_pass": sum(1 for s in sims_in if s >= t),
            "ood_false": sum(1 for s in sims_ood if s >= t),
        })
    res["separable"] = bool(sims_ood and sims_in and max(sims_ood) < min(sims_in))
    res["sim_stats"] = {"in_max": max(sims_in) if sims_in else None,
                        "in_median": round(float(np.median(sims_in)), 3) if sims_in else None,
                        "ood_max": max(sims_ood) if sims_ood else None}
    gate = {
        "beats_baseline": hit[8] > res["baseline_lexical_hit8"],
        "ood_safe": ood_hit == 0,
        "fast_enough": res["latency_ms"]["p95"] < 150,
        # 单向量 LSA 只有在「域外最高分 < 域内最低分」时才可能单独当答案门；
        # 否则它只能做**词面门之后的排序器**，不能决定"答不答"。
        "separable": res["separable"] and all(x["ood_false"] == 0 for x in res["threshold_sweep"]),
    }
    res["gate"] = gate
    res["verdict"] = "on" if all(gate.values()) else "off"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("in_domain", "out_of_domain", "latency_ms", "gate", "verdict")},
                     ensure_ascii=False, indent=1))
    print("→", OUT)


if __name__ == "__main__":
    main()
