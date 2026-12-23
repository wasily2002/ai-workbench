"""验收矩阵（25 项）——手册口径切片 0–2 全量验收 + 修复实施单 v1.1 三项（FIX）。

用法：
    python scripts\\acceptance_matrix.py            # 需要服务在 http://127.0.0.1:8000 运行
    WORKBENCH_API_URL=http://127.0.0.1:8000 python scripts\\acceptance_matrix.py

两部分：
  * HTTP 探测（1/2/20/21）：直接打运行中的服务，验证"真跑起来的进程"
  * 测试映射（其余 18 项）：一次性跑 pytest 并解析 junitxml，把 22 项与用例一一对应
"""
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

sys.path.insert(0, os.getcwd())

from app.db import _list_migration_files  # noqa: E402

BASE = os.getenv("WORKBENCH_API_URL", "http://127.0.0.1:8000")
PY = sys.executable
# 迁移条数以 app/migrations 实际文件数为准：新增迁移不该让矩阵固定项飘红
EXPECTED_MIGRATIONS = len(_list_migration_files())

# (编号, 名称, 类型, 目标)
MATRIX = [
    (1, "health ok", "http", "/api/health", lambda d: d.get("ok") is True),
    (2, f"schema 已到 {EXPECTED_MIGRATIONS} 且无待应用", "http", "/api/health",
     # R92：「schema_versions」是 schema_migrations 的行数，缺号（052）会让人误以为是版本；
     # 真正的判据是「有没有待应用的迁移」，由 /api/health 的 schema_pending 直说。
     lambda d: d.get("schema_pending") == [] and d.get("schema_ok") is True),
    (3, "支付宝裸 base64 公钥兼容", "test", "tests/test_payment_crypto.py::test_alipay_bare_base64_key"),
    (4, "回调时间窗超时被拒", "test", "tests/test_payment_crypto.py::test_alipay_time_skew_rejected"),
    (5, "微信证书回调 success", "test", "tests/test_payment_crypto.py::test_wechat_cert_callback_success"),
    (6, "电子签 CA 回调更新 sign_status", "test", "tests/test_esign_gate.py::test_esign_callback_updates_sign_status"),
    (7, "门禁拦截未签/未实名/未确认/未支付", "test", "tests/test_esign_gate.py::test_gate_blocks_unsigned_unverified_unconfirmed"),
    (8, "门禁条件齐备后放行", "test", "tests/test_esign_gate.py::test_gate_passes_when_all_conditions_met"),
    (9, "退款撤销许可 + 发票红冲", "test", "tests/test_refund_redflush.py::test_refund_revokes_license_and_red_flushes_invoice"),
    (10, "退款幂等", "test", "tests/test_refund_idempotent.py::test_refund_idempotent"),
    (11, "分账提交 + 对账", "test", "tests/test_settlement.py::test_split_submit_and_reconcile"),
    (12, "未登记数据集许可被拒 403", "test", "tests/test_registration.py::test_dataset_requires_registration"),
    (13, "登记流程成功", "test", "tests/test_registration.py::test_registration_flow"),
    (14, "5 次错误登录锁定 423", "test", "tests/test_auth.py::test_lockout_after_failed_attempts"),
    (15, "Bearer token 越权 403", "test", "tests/test_rbac_bearer.py::test_rbac_with_bearer"),
    (16, "高风险操作审批链", "test", "tests/test_rbac_approval.py::test_approval_flow"),
    (17, "隐私字段加密/脱敏/留存", "test", "tests/test_privacy.py::test_encrypt_roundtrip_and_masks"),
    (18, "LWW 远写胜出", "test", "tests/test_sync_lww.py::test_remote_wins_with_higher_clock"),
    (19, "AI 回答带 ai_generated 标识", "test", "tests/test_ai_label.py::test_answer_carries_ai_label"),
    (20, "文件列表可用", "http", "/api/files/list", lambda d: isinstance(d, list)),
    (21, "下单出 OTN 单号", "http", "/api/commerce/orders", "POST"),
    (22, "证据包 build + verify（防篡改）", "test", "tests/test_evidence_pack_verify.py::test_evidence_pack_verify"),
    (23, "FIX-1 鉴权中间件 + /metrics 先拦后计", "test", "tests/test_fix_1_8.py::test_auth_middleware_blocks_unauthenticated"),
    (24, "FIX-2 collections rule_json / batch_tag 一次性撤销", "test", "tests/test_fix_1_8.py::test_batch_tag_undo_is_one_time"),
    (25, "FIX-3 合同签署双路径验签 + 证据包双哈希", "test", "tests/test_fix_1_8.py::test_compliance_pack_create_and_verify"),
    # R93：五类降级（库/中继/模型/语料/任务）以前各说各话，坏在哪只能靠人猜。
    # 现在只有一个出口：/api/selfcheck 必须五类俱全，且给出总判定。
    (26, "五类降级统一出口 /api/selfcheck", "http", "/api/selfcheck",
     lambda d: len(d.get("items", [])) == 5
     and d.get("level") in ("ok", "warn", "bad")
     and all(i.get("name") and i.get("detail") for i in d.get("items", []))),
]


def _http(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status, json.loads(r.read().decode())


def _run_pytest(nodeids):
    xml_path = os.path.join(tempfile.gettempdir(), "acceptance_junit.xml")
    if os.path.exists(xml_path):
        os.remove(xml_path)
    cmd = [PY, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider",
           f"--junitxml={xml_path}", *nodeids]
    proc = subprocess.run(cmd, cwd=os.getcwd(), capture_output=True, text=True)
    results = {}
    if os.path.exists(xml_path):
        for case in ET.parse(xml_path).getroot().iter("testcase"):
            failed = any(child.tag in ("failure", "error") for child in case)
            skipped = any(child.tag == "skipped" for child in case)
            results[f"{case.get('classname')}.{case.get('name')}"] = (
                "FAIL" if failed else ("SKIP" if skipped else "PASS"))
    return results, proc


def _key(nodeid):
    path, name = nodeid.split("::")
    mod = path.replace("/", ".").replace(".py", "")
    return f"{mod}.{name}"


def main():
    test_items = [m for m in MATRIX if m[2] == "test"]
    results, proc = _run_pytest([m[3] for m in test_items])
    if not results:
        print("[WARN] pytest 未产出 junitxml，测试映射项全部记 FAIL")
        print(proc.stdout[-2000:], proc.stderr[-1000:])

    rows, failed = [], 0
    for no, name, kind, target, *rest in MATRIX:
        ok, detail = False, ""
        try:
            if kind == "http":
                if target == "/api/commerce/orders":
                    status, data = _http("POST", target, {"order_type": "effect", "ref_id": "demo",
                                                          "buyer": "b", "seller": "s", "amount": "9.90"})
                    ok = status == 200 and str(data.get("out_trade_no", "")).startswith("OTN")
                else:
                    status, data = _http("GET", target)
                    ok = status == 200 and bool(rest[0](data))
            else:
                st = results.get(_key(target), "FAIL")
                ok = st == "PASS"
                detail = "" if ok else st
        except Exception as e:
            detail = f"{type(e).__name__}: {e}"
        rows.append((no, name, ok, detail))
        failed += 0 if ok else 1

    width = max(len(n) for _, n, _, _ in rows)
    for no, name, ok, detail in rows:
        tag = "PASS" if ok else f"FAIL {detail}"
        print(f"{str(no).rjust(2)}. {name.ljust(width)}  {tag}")
    print(f"\n通过 {len(rows) - failed}/{len(rows)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

