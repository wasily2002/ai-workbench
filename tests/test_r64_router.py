"""R64-2 路由器提分：工具表必须与真实技能集一致，提示词必须列全 20 个 id。"""

import json

from app import lora_data


def test_router_tools_match_real_skills():
    from app import ai_copilot  # 导入即注册 SKILLS

    ids = {n for n, _ in lora_data.ROUTER_TOOLS}
    assert ids == set(ai_copilot.SKILLS.keys()), (ids ^ set(ai_copilot.SKILLS.keys()))
    assert len(ids) == 20


def test_router_sys_lists_every_tool_and_forbids_renaming():
    s = lora_data.ROUTER_SYS
    for name, _desc in lora_data.ROUTER_TOOLS:
        assert name in s, name
    for token in ("原样复制", "禁止改写", "tool\":null", "例："):
        assert token in s, token
    # 关键：示例里必须出现「只回一行 JSON」的实体，模型才知道格式
    assert s.count('{"tool"') >= 3
    # 0.5B 在 CPU 上训，提示词太长会把进程训死；这里卡一个上界
    assert len(s) < 700, len(s)


def test_env_failures_are_not_taught_as_negative(client):
    """工具名正确但执行失败（环境问题）不能进训练集当「别调工具」的负例。"""
    from app.db import get_conn

    rows = [
        ("环境失败样本-目录不存在", "file.read", "{}", 0),
        ("编了个不存在的工具-算个积分", "compute.ledger", "{}", 0),
        ("正常路由样本-现在几点", "time.now", "{}", 1),
    ]
    with get_conn() as conn:
        for text, tool, args, ok in rows:
            conn.execute("INSERT INTO evolve_samples(text, text_key, tool, args_json, ok, source,"
                         " created_at) VALUES (?,?,?,?,?,?, datetime('now'))",
                         (text, text.replace("-", ""), tool, args, ok, "test"))
        conn.commit()

    got, _skipped = lora_data._from_router(500)
    answers = {m["messages"][1]["content"]: m["messages"][2]["content"] for m in got}
    assert "环境失败样本-目录不存在" not in answers          # 直接丢弃
    assert json.loads(answers["编了个不存在的工具-算个积分"])["tool"] is None
    assert json.loads(answers["正常路由样本-现在几点"])["tool"] == "time.now"
