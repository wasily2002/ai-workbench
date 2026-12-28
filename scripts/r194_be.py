# -*- coding: utf-8 -*-
"""R194 后端自检：自升级（解析/提案/确认生效/回滚）+ 工作台版本与查更新。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import apply_migrations, get_conn          # noqa: E402
from app import self_upgrade as SU                     # noqa: E402
from app import wb_upgrade as U                        # noqa: E402
from app import ai_kernel                              # noqa: E402

FAIL = []


def ck(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  | " + str(detail)) if detail else ""))
    if not cond:
        FAIL.append(name)


def main():
    apply_migrations(dry_run=False, verbose=False)
    with get_conn() as conn:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(self_upgrade)")}
    ck("migration.105", {"id", "kind", "payload_json", "status"} & cols ==
       {"id", "kind", "payload_json", "status"}, sorted(cols))

    # 1) 解析：说法→技能
    p1 = SU.try_parse("以后我说找文件就是检索文件")
    ck("parse.kw", p1 and p1["kind"] == "kw", p1)
    # 2) 解析：说话方式
    p2 = SU.try_parse("说话再简短一点，别超过两句")
    ck("parse.persona", p2 and p2["kind"] == "persona", p2)
    # 3) 解析：默认参数
    p3 = SU.try_parse("以后读文件默认 lines=200")
    ck("parse.default", p3 and p3["kind"] == "default", p3)
    # 4) 不是升级指令
    ck("parse.none", SU.try_parse("今天深圳天气怎么样") is None)

    before = json.dumps(ai_kernel.kw_hints(), ensure_ascii=False)
    prop = SU.propose("以后我说找文件就是检索文件", None)
    ck("propose.saved", prop and prop["id"] > 0 and prop["status"] == "proposed",
       (prop or {}).get("id"))

    # 5) 未确认 → 不生效
    r = SU.apply(prop["id"], confirm=False)
    ck("apply.need_confirm", r.get("error") == "need_confirm", r)
    ck("apply.no_side_effect", json.dumps(ai_kernel.kw_hints(), ensure_ascii=False) == before)

    # 6) 确认 → 落库 + router 出现新版本
    r = SU.apply(prop["id"], confirm=True)
    ck("apply.ok", r.get("ok") and r.get("version_id"), r)
    after = ai_kernel.kw_hints()
    ck("apply.kw_effective", json.dumps(after, ensure_ascii=False) != before,
       {k: v for k, v in after.items() if k not in json.loads(before)})
    hit = ai_kernel.recall("找文件", 3)
    ck("apply.recalled", bool(hit), hit[:1])

    # 7) 回滚 → 词表回到上一版
    r2 = SU.rollback(prop["id"])
    ck("rollback.ok", r2.get("ok"), r2)
    ck("rollback.restored", json.dumps(ai_kernel.kw_hints(), ensure_ascii=False) == before)

    # 8) persona 生效文本
    pp = SU.propose("说话再简短一点，别超过两句", None)
    ck("persona.proposed", bool(pp), pp)
    SU.apply(pp["id"], confirm=True)
    t = SU.persona_text()
    ck("persona.applied", bool(t), t)
    from app.ai_copilot import system_prompt
    ck("persona.in_prompt", bool(t) and t in system_prompt(), system_prompt()[:120])

    # 9) 默认参数注入
    pd = SU.propose("以后读文件默认 lines=200")
    ck("default.proposed", bool(pd), pd)
    SU.apply(pd["id"], confirm=True)
    tool_d = (pd or {}).get("payload", {}).get("tool")
    got = SU.default_args(tool_d) if tool_d else {}
    ck("default.args", got.get("lines") == 200 and isinstance(got.get("lines"), int), got)

    s = SU.summary()
    ck("summary", isinstance(s, dict) and "proposed" in s and "persona" in s, list(s)[:6])

    # 10) 工作台版本
    v = U.version_info()
    ck("wb.version", v.get("ok") and len(v.get("short") or "") >= 7, v.get("short"))
    # 11) 查更新（离线也算通过，只要如实报错）
    c = U.check()
    ck("wb.check", ("ok" in c) and (c.get("ok") or c.get("error")), {k: c.get(k) for k in ("ok", "behind", "error")})
    # 12) 未确认不升级
    u = U.apply(confirm=False)
    ck("wb.upgrade.need_confirm", u.get("error") == "need_confirm")

    print("\n" + ("RESULT R194-BE-OK" if not FAIL else "RESULT R194-BE-FAIL " + ",".join(FAIL)))


if __name__ == "__main__":
    main()
