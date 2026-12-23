"""R87 跨机可移植性实测：凭证与撤回在两台不同机器之间是否仍然成立。

背景
----
R82–R86 的全部数字都来自同一条机器（甚至同一条 127.0.0.1）。一份观察凭证在
A 机上签、B 机上验，这件事在协议上是设计好的（JWK 随信封走、验签不依赖本机
私钥），但从来没有在**两台不同 OS / 不同 CPU / 不同 Python** 的机器上真的跑过。

异地直连在本轮被网络拓扑挡死（本机在 NAT 后、云侧入站不放行），所以这一轮把
「跨机」从**传输层**挪到**密码学层**来测：

    传输层跨机（不可达，记为负结果）
      └─ 密码学跨机（可测）：B 机签发 → 文件带走 → A 机验签/入库/判死

这不是降级：能不能**互相看见**是网络问题（R88 用中继解决），签出来的东西在
别人机器上**还算不算数**是协议问题，本轮回答后者。

两个角色
--------
owner（B 机，云上）
    建节点身份 → 注册意识体 → 建链 → 观察出凭证 → 撤链 → 导出撤回信封
    → 落盘 bundle.json（只含公钥、凭证、撤回信封，不含任何私钥）

verifier（A 机，本地）
    读 bundle → 直接用 B 的公钥跑一次纯签名校验（绕开 TTL）
    → 走 verify_receipt 看新鲜度契约怎么说 → 篡改对照
    → 以 B 为信任根入库撤回 → revoked_ids → verify_receipt(revoked=) 必须转死

用法
----
    # 云上（B）
    PYTHONPATH=. python scripts/r87_cross_machine.py owner \
        --workspace /home/user/wb-cloud --out eval/results/r87-bundle-cloud.json

    # 本地（A）
    .venv\\Scripts\\python.exe scripts/r87_cross_machine.py verifier \
        --bundle eval/results/r87-bundle-cloud.json \
        --workspace D:\\tmp-wb\\node87 --out eval/results/r87-cross-machine.json
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time

OBSERVER_DID = "did:wb:e:r87-local-observer"


def _bootstrap(workspace: str, node_id: str):
    os.environ["WORKBENCH_WORKSPACE"] = workspace
    os.environ["WORKBENCH_NODE_ID"] = node_id
    os.environ.setdefault("COGNITION_WEB", "0")
    from app.db import apply_migrations
    apply_migrations()
    from app import entity, node_identity  # noqa: F401
    return entity, node_identity


def _env():
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "node": platform.node(),
        "cpu_count": os.cpu_count(),
    }


def role_owner(args) -> dict:
    entity, node_identity = _bootstrap(args.workspace, args.node_id)
    from app.db import get_conn

    did = node_identity.node_did()
    jwk = node_identity.public_jwk()

    with get_conn() as conn:
        ent = entity.register(conn, did, "云上那台", "object", "w_r87",
                              ["describe"], "link", {"note": "r87"}, "")
        ent_did = ent["did"]
        ln = entity.link(conn, ent_did, OBSERVER_DID, did, ["describe"], "w_r87")
        link_id = int(ln["link_id"])

        # 签发延迟：5 次取中位数。云侧 CPU 与本地不同，这才是「异地签发」的成本。
        stamps = []
        receipt = None
        for _ in range(5):
            t0 = time.perf_counter()
            receipt = entity.observe(conn, ent_did, OBSERVER_DID)
            stamps.append((time.perf_counter() - t0) * 1000)
        sign_ms = statistics.median(stamps)

        entity.revoke(conn, link_id, did, "w_r87")
        payload = entity.revocation_payload(conn, link_id)

    bundle = {
        "kind": "r87-cross-machine-bundle",
        "env": _env(),
        "node": {"did": did, "jwk": jwk},
        "entity_did": ent_did,
        "link_id": link_id,
        "observer_did": OBSERVER_DID,
        "receipt": receipt,
        "revocation": payload,
        "owner_timing_ms": {"observe_median": round(sign_ms, 3),
                            "observe_samples": [round(s, 3) for s in stamps]},
        "created_at": int(time.time()),
    }
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(bundle, fh, ensure_ascii=False, indent=1)
    print(f"bundle -> {out}")
    print(json.dumps({"did": did, "entity": ent_did, "link_id": link_id,
                      "observe_median_ms": round(sign_ms, 3)}, ensure_ascii=False))
    return bundle


def role_verifier(args) -> dict:
    with open(args.bundle, encoding="utf-8") as fh:
        bundle = json.load(fh)

    entity, node_identity = _bootstrap(args.workspace, args.node_id)
    from app.db import get_conn

    jwk = bundle["node"]["jwk"]
    receipt = bundle["receipt"]
    payload = bundle["revocation"]
    link_id = int(bundle["link_id"])
    ent_did = bundle["entity_did"]
    owner_did = bundle["node"]["did"]

    proof = receipt.get("proof") or {}
    core = {k: v for k, v in receipt.items()
            if k not in ("proof", "observable", "engine_url", "geo")}
    age_s = int(time.time()) - int(core.get("issued_at") or 0)

    # 1) 纯签名校验：绕开 TTL，只问「这把公钥能不能验这份摘要」。
    t0 = time.perf_counter()
    crypto_ok = node_identity.verify_event(jwk, core.get("world_id", ""),
                                           int(core.get("link_seq") or 0),
                                           proof.get("message"), proof.get("signature"))
    crypto_ms = (time.perf_counter() - t0) * 1000

    # 2) 完整契约：摘要自洽 + 签名 + **新鲜度**。跨机搬运必然超过 TTL，这里要如实暴露。
    t1 = time.perf_counter()
    strict = entity.verify_receipt(receipt, jwk=jwk)
    verify_ms = (time.perf_counter() - t1) * 1000

    # 3) 篡改对照：动一个字段必须失效，否则上面的「有效」没有意义。
    bad = json.loads(json.dumps(receipt))
    bcore = {k: v for k, v in bad.items()
             if k not in ("proof", "observable", "engine_url", "geo")}
    bcore["capabilities"] = list(bcore.get("capabilities") or []) + ["revoke"]
    bad = {**bcore, "proof": bad["proof"]}
    tampered = entity.verify_receipt(bad, jwk=jwk)

    # 4) 跨机撤回：以 B 为信任根入库 → 取该意识体名下的撤回号 → 凭证必须转死。
    with get_conn() as conn:
        entity.trust_add(conn, owner_did, jwk, "r87-cross-machine", "r87")
        t2 = time.perf_counter()
        ing = entity.ingest_revocation(conn, payload)
        ingest_ms = (time.perf_counter() - t2) * 1000
        revoked = entity.revoked_ids(conn, ent_did)
        dead = entity.verify_receipt(receipt, jwk=jwk, trust=entity.trust_map(conn),
                                     revoked=revoked)

    result = {
        "kind": "r87-cross-machine-result",
        "verifier_env": _env(),
        "owner_env": bundle.get("env", {}),
        "signer_did": owner_did,
        "entity_did": ent_did,
        "link_id": link_id,
        "receipt_age_s": age_s,
        "crypto_only": {"ok": bool(crypto_ok), "ms": round(crypto_ms, 3)},
        "strict_verify": {"ok": strict.get("ok"), "reason": strict.get("reason", ""),
                          "ms": round(verify_ms, 3)},
        "tampered_verify": {"ok": tampered.get("ok"),
                            "reason": tampered.get("reason", "")},
        "ingest": ing,
        "ingest_ms": round(ingest_ms, 3),
        "revoked_ids": sorted(revoked),
        "after_revocation": {"ok": dead.get("ok"), "reason": dead.get("reason", "")},
        "owner_timing_ms": bundle.get("owner_timing_ms", {}),
        "checks": {
            "signature_portable": bool(crypto_ok),
            "tamper_rejected": tampered.get("ok") is not True,
            "strict_verify_explained": strict.get("ok") is True
            or strict.get("reason") in ("expired", "valid"),
            "revocation_ingested": bool(ing.get("ok")),
            "receipt_died_on_foreign_node": dead.get("ok") is not True
            and dead.get("reason") == "revoked",
        },
    }
    result["pass"] = all(result["checks"].values())
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1)
    print(f"result -> {out}")
    print(json.dumps(result["checks"], ensure_ascii=False))
    print(json.dumps({"strict": result["strict_verify"],
                      "after": result["after_revocation"],
                      "pass": result["pass"]}, ensure_ascii=False))
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="R87 跨机可移植性实测")
    sub = ap.add_subparsers(dest="role", required=True)

    o = sub.add_parser("owner", help="B 机：签发凭证并导出 bundle")
    o.add_argument("--workspace", required=True)
    o.add_argument("--node-id", default="nodeCloud")
    o.add_argument("--out", default="eval/results/r87-bundle-cloud.json")

    v = sub.add_parser("verifier", help="A 机：验签 + 入库撤回 + 判死")
    v.add_argument("--bundle", default="eval/results/r87-bundle-cloud.json")
    v.add_argument("--workspace", required=True)
    v.add_argument("--node-id", default="nodeR87Local")
    v.add_argument("--out", default="eval/results/r87-cross-machine.json")

    args = ap.parse_args(argv)
    if args.role == "owner":
        bundle = role_owner(args)
        return 0 if bundle.get("receipt") and bundle.get("revocation") else 1
    result = role_verifier(args)
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
