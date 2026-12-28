"""R200 后端自检：把 P7 的两条断链接上。

① P7-1 表格查看：xlsx 真解析（此前当文本读 → 乱码）。覆盖 `.xlsx` 多表、`.csv`、
   `.xls` 明确不支持、非表格拒绝，以及 HTTP 接口 `/api/files/{id}/sheet`。
② P7-2 对话入口：`view.open` / `org.scan` / `org.apply` 三个技能 + 三条路由规则，
   并且 `org.apply` 必须是 side_effect（要先过确认条）。

用临时 workspace（WORKBENCH_WORKSPACE），绝不碰用户的真实 metadata.db。
"""
import io
import os
import sys
import traceback

WS = r"D:\wbshots\r200ws"
os.environ["WORKBENCH_WORKSPACE"] = WS
os.makedirs(WS, exist_ok=True)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0
NOTES = []


def ck(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name} {extra}")
    else:
        FAIL += 1
        print(f"FAIL {name} {extra}")


def make_xlsx(path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "报价"
    ws.append(["零件", "数量", "单价"])
    ws.append(["轴套", 12, 35.5])
    ws.append(["法兰", 4, 128])
    ws2 = wb.create_sheet("台账")
    ws2.append(["号", "状态"])
    ws2.append(["A-1", "已发"])
    wb.save(path)
    return path


def main():
    from app.db import apply_migrations
    apply_migrations(verbose=False)

    # ---------- ① _read_sheet 纯函数 ----------
    from app.viewer_api import _read_sheet
    xp = os.path.join(WS, "r200_price.xlsx")
    make_xlsx(xp)
    d = _read_sheet(xp, ".xlsx", limit=200, title="报价单.xlsx")
    ck("xlsx ok", d.get("ok") is True, d.get("error"))
    names = [s["name"] for s in d.get("sheets") or []]
    ck("xlsx 工作表名", names[:2] == ["报价", "台账"], names)
    rows = (d["sheets"][0]["rows"] if d.get("sheets") else [])
    ck("xlsx 首行表头", rows[0][:3] == ["零件", "数量", "单价"], rows[0] if rows else None)
    ck("xlsx 数值保留", len(rows) == 3 and rows[1][1] == "12", rows[1] if len(rows) > 1 else None)
    ck("xlsx 第二个表也有数据", (d["sheets"][1]["rows"] or [])[:1] == [["号", "状态"]],
       (d["sheets"][1]["rows"] or [])[:1])
    ck("xlsx 不返回二进制乱码", "PK" not in str(rows), str(rows)[:20])

    csvp = os.path.join(WS, "r200_a.csv")
    with open(csvp, "w", encoding="utf-8", newline="") as f:
        f.write('名,值\n"带,逗号",1\n')
    dc = _read_sheet(csvp, ".csv", limit=200, title="a.csv")
    ck("csv ok", dc.get("ok") is True and dc["sheets"][0]["rows"][1] == ["带,逗号", "1"],
       dc["sheets"][0]["rows"] if dc.get("sheets") else None)

    xls = os.path.join(WS, "r200_old.xls")
    open(xls, "wb").write(b"\xd0\xcf\x11\xe0fake")
    dx = _read_sheet(xls, ".xls", title="old.xls")
    ck("xls 明确不支持", dx.get("ok") is False and dx.get("error") == "xls_unsupported", dx.get("detail"))

    dp = os.path.join(WS, "r200_a.png")
    open(dp, "wb").write(b"\x89PNG\r\n")
    ck("非表格拒绝", _read_sheet(dp, ".png", title="a.png").get("error") == "not_spreadsheet")

    # ---------- ② HTTP 接口（TestClient，同一临时库） ----------
    from app.importer import import_file
    r = import_file(xp, source_type="upload", tenant_id="default")
    fid = r.get("file_id") or r.get("id")
    ck("导入 xlsx 成功", bool(fid), r)

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    resp = client.get(f"/api/files/{fid}/sheet?limit=200", headers={"X-Tenant-Id": "default"})
    ck("GET /sheet 200", resp.status_code == 200, resp.status_code)
    j = resp.json()
    ck("接口返回解析结果", j.get("ok") is True and j.get("sheet_count") == 2,
       f"sheet_count={j.get('sheet_count')} ms={j.get('ms')}")
    ck("接口有耗时字段", isinstance(j.get("ms"), int), j.get("ms"))

    plan = client.get(f"/api/files/{fid}/view-plan", headers={"X-Tenant-Id": "default"}).json()
    ck("view-plan 落到 view.sheet",
       (plan.get("viewer") or {}).get("plugin_id") == "view.sheet",
       (plan.get("viewer") or {}).get("plugin_id"))

    cross = client.get(f"/api/files/{fid}/sheet", headers={"X-Tenant-Id": "t_other"})
    ck("跨租户拿不到", cross.status_code == 404, cross.status_code)

    # ---------- ③ 技能 + 路由 ----------
    from app import ai_copilot as cop
    ck("view.open 已注册", "view.open" in cop.SKILLS)
    ck("org.scan 已注册", "org.scan" in cop.SKILLS)
    ck("org.apply 是 side_effect", cop.SKILLS.get("org.apply", {}).get("side_effect") is True)

    out = cop.s_view_open({"name": "r200_price.xlsx"})
    ck("view.open 说清查看器", "view.sheet" in (out.get("card", {}).get("items", [{}])[2].get("v", "") if out.get("card") else "")
       or "表格查看器" in (out.get("text") or ""), (out.get("text") or "")[:60])
    ck("view.open 带可点引用", bool(out.get("refs")), out.get("refs"))

    scan = cop.s_org_scan({"limit": 400})
    ck("org.scan 出结论", bool(scan.get("text")) and ("扫了" in scan["text"]), scan["text"][:60])

    p1 = cop.plan("打开报价单.xlsx 看看")
    ck("路由 打开xlsx → view.open", p1 and p1[0]["tool"] == "view.open", p1)
    ck("路由把文件名带上", p1 and p1[0]["args"].get("name") == "报价单.xlsx", p1[0]["args"] if p1 else None)

    p2 = cop.plan("帮我整理一下文件")
    ck("路由 整理文件 → org.scan", p2 and p2[0]["tool"] == "org.scan", p2)

    p3 = cop.plan("执行整理")
    ck("路由 执行整理 → org.apply", p3 and p3[0]["tool"] == "org.apply", p3)

    p4 = cop.plan("打开 app/main.py 看看")
    ck("源码文件仍走 file.read", p4 and p4[0]["tool"] == "file.read", p4)

    # 真跑一次 apply，验证可逆动作真的落地（临时库，随便删）
    before = 0
    with cop.get_conn() as conn:
        before = conn.execute("SELECT COUNT(*) c FROM files WHERE deleted_at IS NULL").fetchone()["c"]
    app_out = cop.s_org_apply({"max": 20})
    with cop.get_conn() as conn:
        runs = conn.execute("SELECT COUNT(*) c FROM ai_organize_runs").fetchone()["c"]
    ck("org.apply 真执行并留痕", runs >= 1, f"runs={runs} files_before={before}")
    ck("org.apply 回话可读", "整理完了" in (app_out.get("text") or "") or "什么都没改" in (app_out.get("text") or ""),
       (app_out.get("text") or "")[:60])

    print(f"\nRESULT PASS={PASS} FAIL={FAIL}")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        print(f"\nRESULT PASS={PASS} FAIL={FAIL} (exception)")
