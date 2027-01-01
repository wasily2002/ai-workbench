# -*- coding: utf-8 -*-
"""R225 门牌号 + 区块链存证 取证脚本（API ∩ UI 双通道）。

跑法（先起服务，见 docs/R225_REPORT.md）：
    $env:WB_BASE='http://127.0.0.1:8035'
    $env:WB_SHOT_DIR='D:\wbshots'
    $env:PYTHONPATH='D:\wasily-work\ai-workbench'
    .\.venv\Scripts\python.exe scripts\r225_chain.py

判定原则：**每条结论都要有一个能失败的量**。
- API 侧量真实返回值（高度、摘要、错误码、verify 的逐项 ok）；
- UI 侧量「页面里的数据对象」与「画布像素」——不是看截图顺眼；
- 篡改检测真的去改一行库，确认 verify 会掉下来，再还原。
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("WB_BASE", "http://127.0.0.1:8035")

from wb_shot import BASE, api, wb_session  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DB = Path(os.environ["WORKBENCH_WORKSPACE"]) / "index" / "metadata.db"
OUT = ROOT / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)

PASS, FAIL = [], []


def check(name: str, ok: bool, detail: str = "") -> bool:
    (PASS if ok else FAIL).append(name)
    print(("PASS " if ok else "FAIL ") + name + (" | " + detail if detail else ""))
    return ok


def sm3(s: str) -> str:
    return hashlib.new("sm3", s.encode("utf-8")).hexdigest()


def raw(method: str, path: str, body: dict | None = None, token: str = ""):
    """返回 (status, json)。需要看 400 里的 detail 时用它 ——
    wb_shot.api 走 urllib，非 2xx 只抛 "HTTP Error 400" 把业务错误码吞掉。"""
    import urllib.error
    import urllib.request
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, {"detail": str(e)}


def err_of(payload: dict) -> str:
    d = payload.get("detail", payload)
    return json.dumps(d, ensure_ascii=False) if not isinstance(d, str) else d


def main() -> int:
    user, pwd = "r225demo", "r225-demo-pass"
    try:
        api("POST", "/api/auth/register",
            {"username": user, "password": pwd, "display_name": "R225 演示"})
    except Exception:
        pass
    tok = api("POST", "/api/auth/login", {"username": user, "password": pwd})["token"]

    # ---------------------------------------------------------------- API 侧
    s0 = api("GET", "/api/chain/stats")
    check("① 初始链状态可读（高度/算法真实返回）",
          "height" in s0 and s0["hash_alg"] in ("sm3", "sha256"),
          f"height={s0['height']} alg={s0['hash_alg']} pending={s0['pending']}")

    # 每次跑用不同的门牌号（DB 不复位也能重跑）；重复登记那一项用同一个名字验唯一性
    SFX = os.getenv("R225_SUF") or str(int(__import__('time').time()))[-4:]
    Z, L = f"r225-zs{SFX}", f"r225-ls{SFX}"
    a1 = api("POST", "/api/chain/address/register",
             {"addr": Z, "display_name": "张三"}, tok)
    a2 = api("POST", "/api/chain/address/register",
             {"addr": L, "display_name": "李四"}, tok)
    ok = a1["ok"] and a2["ok"] and a1["height"] == a2["height"] - 1
    check("② 门牌号登记即入块（高度连续递增）", ok,
          f"{a1['addr']}@#{a1['height']} · {a2['addr']}@#{a2['height']}")

    st, dup_p = raw("POST", "/api/chain/address/register", {"addr": Z}, tok)
    dup = err_of(dup_p) if st >= 400 else ""
    check("③ 门牌号唯一性由链上登记保证（重复被拒）",
          st == 400 and "addr_taken" in dup, f"HTTP {st} {dup}")

    body = "R225 测试正文：合同摘要见附件，本机留存，不入链。"
    m1 = api("POST", "/api/chain/mail/send",
             {"from": a1["addr"], "to": a2["addr"], "subject": "第一封门牌号邮件",
              "body": body}, tok)
    check("④ 门牌号直投成功且摘要入块", m1["ok"] and m1["height"] >= 3,
          f"msgid={m1['msgid']} height=#{m1['height']} digest={m1['body_digest'][:16]}…")
    check("⑤ 正文摘要可被收件人独立复算（SM3 一致）",
          m1["body_digest"] == sm3(body), f"sm3(body)={sm3(body)[:16]}…")

    inbox = api("GET", f"/api/chain/mail/list?folder=inbox&addr={a2['addr']}", tok)
    check("⑥ 收件箱按门牌号可读（含链上高度）",
          any(x["msgid"] == m1["msgid"] and x["height"] == m1["height"]
              for x in inbox["items"]),
          f"{inbox['count']} 封")

    scan_pii = api("POST", "/api/chain/mail/scan",
                   {"subject": "证照", "body": "身份证号 110101199003071234 请核对"})
    check("⑦ 预审：明文个人敏感信息 → 提示复核（不拦发）",
          scan_pii["result"] == "review" and any(h["type"] == "pii" for h in scan_pii["hits"]),
          json.dumps(scan_pii["hits"], ensure_ascii=False)[:70])

    scan_bad = api("POST", "/api/chain/mail/scan",
                   {"subject": "违规", "body": "这是绝密材料的摘要"})
    st_b, blocked_p = raw("POST", "/api/chain/mail/send",
                          {"from": a1["addr"], "to": a2["addr"], "subject": "违规",
                           "body": "这是绝密材料的摘要"}, tok)
    blocked = err_of(blocked_p) if st_b >= 400 else ""
    check("⑧ 预审：涉密词 → 阻断，且发送接口拒绝落库",
          scan_bad["result"] == "block" and st_b == 400 and "content_blocked" in blocked,
          f"{scan_bad['hits']} · send=HTTP {st_b} {blocked[:40]}")

    rev = api("POST", "/api/chain/address/revoke", {"addr": a2["addr"]}, tok)
    st_r, to_rev_p = raw("POST", "/api/chain/mail/send",
                         {"from": a1["addr"], "to": a2["addr"], "subject": "x", "body": "y"}, tok)
    to_rev = err_of(to_rev_p) if st_r >= 400 else ""
    check("⑨ 撤销是终态：撤销后往该号发信被拒",
          rev["ok"] and st_r == 400 and "to_addr_revoked" in to_rev,
          f"HTTP {st_r} {to_rev}")

    batch_ok = 0
    for i in range(3):
        r = api("POST", "/api/chain/tx",
                {"kind": "evidence_anchor",
                 "payload": {"ref": f"r225-demo-{i}", "digest": sm3(f"demo-{i}")},
                 "seal": False}, tok)
        batch_ok += 1 if r.get("ok") else 0
    sealed = api("POST", "/api/chain/seal", {}, tok)
    check("⑩ 攒批出块：3 笔交易打同一块，Merkle 树才长出层级",
          batch_ok == 3 and sealed.get("ok") and sealed.get("tx_count") == 3,
          f"#{sealed.get('height')} txs={sealed.get('tx_count')} merkle={str(sealed.get('merkle'))[:16]}…")
    batch_height = sealed.get("height")

    v1 = api("GET", "/api/chain/verify")
    check("⑪ 整链校验 10 项全通过（含 Merkle/块签名/交易签名/状态重放）",
          v1["ok"] and len(v1["checks"]) == 10,
          f"{v1['height']} 块 {v1['tx_total']} 笔 · " +
          ",".join(f"{c['name']}={c['ok']}" for c in v1["checks"]))

    # ---- 篡改检测：真的改一行库，看校验会不会掉下来
    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row
    row = con.execute("SELECT txid,payload FROM chain_txs WHERE kind='mail_anchor' "
                      "AND status='sealed'").fetchone()
    orig = row["payload"]
    tampered = orig.replace('"att_count":0', '"att_count":1')
    con.execute("UPDATE chain_txs SET payload=? WHERE txid=?", (tampered, row["txid"]))
    con.commit()
    v2 = api("GET", "/api/chain/verify")
    bad = [c["name"] for c in v2["checks"] if not c["ok"]]
    con.execute("UPDATE chain_txs SET payload=? WHERE txid=?", (orig, row["txid"]))
    con.commit()
    v3 = api("GET", "/api/chain/verify")
    check("⑫ 篡改一字节即被校验抓到（tx_digest 失败），还原后恢复",
          (not v2["ok"]) and "tx_digest" in bad and v3["ok"], f"失败项={bad}")

    comp = api("GET", "/api/chain/compliance")
    filing_before = comp["filing"]["filing_no"]
    check("⑬ 合规面板逐项由代码事实推出（未备案时如实标红）",
          comp["items"] and all(("ok" in i and "policy" in i) for i in comp["items"]),
          f"score={comp['score']} 待补={[i['key'] for i in comp['items'] if not i['ok']]}")

    if not filing_before:
        f = api("POST", "/api/chain/compliance/filing",
                {"filing_no": "（演示）京网信备 1101080000000000 号",
                 "operator": "R225 演示主体"}, tok)
        comp2 = api("GET", "/api/chain/compliance")
        check("⑭ 回填备案号后合规项转绿，且写链留痕", comp2["score"] == "9/9",
              f"{comp['score']} → {comp2['score']} · head=#{f['seal'].get('height')}")
    else:
        check("⑭ 回填备案号后合规项转绿，且写链留痕", comp["score"] == "9/9",
              f"已备案 {filing_before}")

    exp = api("GET", "/api/chain/export")
    imp = api("POST", "/api/chain/import", {"blocks": exp["blocks"]}, tok)
    check("⑮ 导出/追块：已存在的块被跳过、无一被误拒（幂等）",
          imp["added"] == 0 and imp["skipped"] == len(exp["blocks"]) and not imp["rejected"],
          f"export={len(exp['blocks'])} added={imp['added']} skipped={imp['skipped']}")

    # ---------------------------------------------------------------- UI 侧
    heights = [x["height"] for x in api("GET", "/api/chain/blocks?limit=200")["items"]]
    with wb_session(width=1500, height=1000, tag="r225") as s:
        s.page.goto(BASE + "/hud/blank.html", wait_until="domcontentloaded")
        s.page.evaluate("t => localStorage.setItem('wb_token', t)", tok)
        errors: list[str] = []
        s.page.on("pageerror", lambda e: errors.append(str(e)))
        s.page.goto(BASE + "/hud/chain3d.html", wait_until="domcontentloaded")
        s.wait("() => window.WBCHAIN && window.WBCHAIN.picked() > 0", 60000)
        # 面板是异步填的（refreshAll 里依次取五个接口），截图前必须等它落地
        s.wait("() => document.getElementById('panel').textContent.length > 40", 20000)
        picked = s.js("() => window.WBCHAIN.picked()")
        st = s.js("() => window.WBCHAIN.state()")
        check("⑯ 三维视图渲染的方块数 == 链上块数（不是装饰动画）",
              picked == len(heights) and st["stats"]["height"] == max(heights),
              f"picked={picked} chain={len(heights)} head=#{st['stats']['height']}")
        s.shot("a-chain3d")

        shot = Path(os.environ.get("WB_SHOT_DIR", r"D:\wbshots")) / "r225-a-chain3d.png"
        try:
            from PIL import Image
            im = Image.open(shot).convert("RGB")
            px = im.resize((300, 200)).load()
            nonbg = 0
            for y in range(200):
                for x in range(300):
                    r, g, b = px[x, y]
                    if abs(r - 8) + abs(g - 12) + abs(b - 22) > 26:
                        nonbg += 1
            ratio = nonbg / (300 * 200)
        except Exception as e:
            ratio = -1.0
            print("pixel check skipped:", e)
        check("⑰ 画布确实画出了东西（非背景像素占比）", ratio > 0.15,
              f"{ratio*100:.1f}% 非背景像素")

        s.js(f"() => window.WBCHAIN.select({batch_height})")
        s.wait("() => (window.WBCHAIN.state().selected || 0) > 0", 20000)
        s.page.wait_for_timeout(900)
        nodes = s.js("() => window.WBCHAIN.treeNodes()")
        detail_ok = "Merkle" in s.js("() => document.getElementById('panel').textContent")
        # 3 笔交易 → 叶子 3 + 父 2 + 根 1 = 6 个树节点 + 引线若干
        check("⑱ 点方块展开该块 Merkle 树（3 笔交易 → 6 个树节点，面板有块详情）",
              nodes >= 6 and detail_ok, f"treeNodes={nodes} block=#{batch_height}")
        s.shot("b-merkle")

        s.js("() => window.WBCHAIN.tab('addr')")
        s.page.wait_for_timeout(400)
        addrtxt = s.js("() => document.getElementById('panel').textContent")
        check("⑲ 门牌号面板列出链上登记（含高度）",
              a1["addr"] in addrtxt and "已撤销" in addrtxt, "含有效与已撤销两种状态")
        s.shot("c-addresses")

        s.js("() => window.WBCHAIN.tab('mail')")
        s.page.wait_for_timeout(600)
        mailtxt = s.js("() => document.getElementById('panel').textContent")
        check("⑳ 邮件面板显示入链高度与正文摘要",
              "第一封门牌号邮件" in mailtxt and "已入链" in mailtxt,
              "读的是 /api/chain/mail/list")
        s.shot("d-mail")

        s.js("() => window.WBCHAIN.tab('gov')")
        s.page.wait_for_timeout(500)
        govtxt = s.js("() => document.getElementById('panel').textContent")
        check("㉑ 合规面板 9 项可读，含法律依据行",
              "区块链信息服务备案" in govtxt and "网络安全法" in govtxt,
              f"含「{comp2['score'] if not filing_before else comp['score']}」徽标")
        s.shot("e-compliance")

        check("㉒ 全程无 JS 运行时错误", not errors, str(errors[:2]))

    lines = []
    lines.append("R225 门牌号 + 区块链存证 自检")
    lines.append(f"时间 {__import__('datetime').datetime.now().isoformat(timespec='seconds')}")
    lines.append(f"服务 {BASE}  库 {DB}")
    lines.append(f"通过 {len(PASS)} / {len(PASS) + len(FAIL)}")
    lines.append("")
    for n in PASS:
        lines.append("PASS  " + n)
    for n in FAIL:
        lines.append("FAIL  " + n)
    (OUT / "r225-selftest.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n== {len(PASS)}/{len(PASS)+len(FAIL)} PASS -> {OUT / 'r225-selftest.txt'}")
    return 0 if not FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())
