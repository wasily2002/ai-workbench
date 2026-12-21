"""算力外包的可验证层（R22）：任务单规范化、摘要、节点签名、抽样重算。

为什么这样设计
--------------
工作台之间互借算力时，「结果对不对」不能靠信任声明。这里只用三样东西：

1. **spec**：任务单的全部输入（例如 `res/span/cx/cz/relief/seed`）。规范化后取 SHA-256，
   得到 `spec_digest`；任何人拿同一份 spec 都能重算出同一份结果。
2. **result_digest**：结果字节的 SHA-256。节点回报摘要，平台按抽样率用本地实现真算一遍比对。
3. **sig**：节点用 ed25519 私钥对 `spec_digest + "\n" + result_digest` 签名。
   签名只回答「这份结果是谁交的」，摘要比对才回答「算得对不对」——两者不能互相替代：
   没有签名，冒名者可以替别人刷积分；没有重算，签了名的假结果照样进缓存。

抽样策略
--------
首单 100% 重算，通过后按信誉降：`sample_rate = max(0.05, 0.5 ** passed_streak)`。
一次不过直接回到 1.0，并把该节点本轮积分清零（惩罚比分红重要）。
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

try:  # ed25519 是可选依赖：没装 cryptography 时退化为「仅摘要校验、签名标记 unsupported」
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    _HAVE_ED = True
except Exception:  # pragma: no cover
    _HAVE_ED = False

# 平台认定为「可外包」的任务类型；每种的 units 由难度函数给定
KINDS = ("heightfield",)


def canonical(obj: Any) -> str:
    """规范化 JSON：键排序、紧凑分隔符、UTF-8。跨进程 / 跨语言都应得到同一串字节。"""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def spec_digest(spec: dict) -> str:
    return sha256_hex(canonical(spec))


def normalize_spec(kind: str, raw: dict) -> dict:
    """把任意来源的任务参数收敛成唯一写法（数值统一成 int/float，去掉无关键）。"""
    if kind not in KINDS:
        raise ValueError(f"unsupported_kind:{kind}")
    if kind == "heightfield":
        span = float(raw.get("span", 200_000.0))
        res = int(raw.get("res", 129))
        if not (33 <= res <= 513):
            raise ValueError("res_out_of_range")
        if not (1_000.0 <= span <= 20_000_000.0):
            raise ValueError("span_out_of_range")
        return {
            "kind": "heightfield",
            "span": round(span, 3),
            "res": res,
            "cx": round(float(raw.get("cx", 0.0)), 3),
            "cz": round(float(raw.get("cz", 0.0)), 3),
            "relief": round(float(raw.get("relief", 2333.0)), 3),
            "seed": int(raw.get("seed", 1)),
        }
    raise ValueError(f"unsupported_kind:{kind}")


def units_for(spec: dict) -> int:
    """难度权重：一个 129² 的高程瓦片记 1 分，按采样点数的平方根线性放大。"""
    if spec.get("kind") == "heightfield":
        res = int(spec.get("res", 129))
        return max(1, round((res * res) / (129 * 129)))
    return 1


# ---------- 真实重算 ----------

def recompute(spec: dict) -> bytes:
    """按 spec 在本机重算一遍，返回结果字节。这是「抽样校验」的唯一依据。"""
    if spec.get("kind") == "heightfield":
        from app.heightfield_api import build_grid
        return build_grid(spec["span"], spec["res"], spec["cx"], spec["cz"],
                          spec["relief"], spec["seed"])
    raise ValueError(f"unsupported_kind:{spec.get('kind')}")


def recompute_digest(spec: dict) -> str:
    return sha256_hex(recompute(spec))


# ---------- 签名 ----------

def sign_payload(private_key_hex: str, spec_dg: str, result_dg: str) -> str:
    """节点侧：对 spec_digest + '\\n' + result_digest 签名，返回 hex。"""
    if not _HAVE_ED:
        raise RuntimeError("ed25519_unavailable")
    msg = f"{spec_dg}\n{result_dg}".encode("utf-8")
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(private_key_hex))
    return key.sign(msg).hex()


def verify_signature(public_key_hex: str, spec_dg: str, result_dg: str, sig_hex: str) -> bool:
    if not _HAVE_ED:
        return False
    if not (public_key_hex and sig_hex):
        return False
    msg = f"{spec_dg}\n{result_dg}".encode("utf-8")
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex)).verify(
            bytes.fromhex(sig_hex), msg)
        return True
    except (InvalidSignature, ValueError):
        return False


def public_key_of(private_key_hex: str) -> str:
    """节点侧：从私钥导出公钥（注册时上报）。"""
    if not _HAVE_ED:
        raise RuntimeError("ed25519_unavailable")
    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(private_key_hex)).public_key().public_bytes_raw().hex()


def sample_rate(submitted: int, passed: int) -> float:
    """抽样率：没交过 100%，之后按连续通过次数指数降，下限 5%。"""
    if submitted <= 0:
        return 1.0
    streak = max(0, passed)
    return max(0.05, 0.5 ** min(streak, 6))


def should_sample(rate: float, task_id: int, spec_dg: str) -> bool:
    """确定性抽样：同一任务总得到同一结论（重放 / 复核时不会自相矛盾）。"""
    if rate >= 1.0:
        return True
    h = int(sha256_hex(f"{spec_dg}:{task_id}")[:8], 16) / 0xFFFFFFFF
    return h < rate


def decode_payload(payload_b64: str, expect_bytes: int | None = None) -> bytes:
    raw = base64.b64decode(payload_b64, validate=True)
    if expect_bytes is not None and len(raw) != expect_bytes:
        raise ValueError(f"payload_size:{len(raw)}!={expect_bytes}")
    return raw
