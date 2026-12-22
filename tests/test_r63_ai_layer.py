"""R63：AI 对话层最后四项的验收——引用来源、上下文用量、会话导出、LoRA 留出评测。

为什么这些测试要单独一个文件
----------------------------
这四项有一个共同点：**很容易做成"看起来有、其实没用"**。
引用做成装饰芯片、用量条永远显示 3%、导出只导标题、评测拿训练集自己夸自己——
页面上都很好看。所以这里断言的都不是"接口 200"，而是：
引用必须能定位到真的块、用量必须随对话增长、导出必须带得出工具与耗时、留出集与训练集必须**不相交**。
"""

from __future__ import annotations

import json

from app import ai_copilot, lora_data, lora_eval, tool_alias


# ---------- 引用来源 ----------

def test_collect_refs_dedupes_and_filters():
    tools = [
        {"tool": "files.search", "refs": [
            {"kind": "kb", "file_id": 7, "version_id": 7, "chunk": 2, "title": "a.md"},
            {"kind": "kb", "file_id": 7, "version_id": 7, "chunk": 2, "title": "a.md"},   # 同一块
            {"kind": "kb", "file_id": None, "chunk": 3},                                  # 没有坐标，丢掉
            {"kind": "spirit", "x": 1},                                                   # 未知类型，丢掉
        ]},
        {"tool": "file.read", "refs": [{"kind": "path", "path": r"D:\wb\README.md", "title": "README.md"}]},
        {"tool": "files.search", "refs": [{"kind": "kb", "file_id": 9, "version_id": 9, "chunk": 0}]},
    ]
    refs = ai_copilot._collect_refs(tools)
    keys = [(r["kind"], r.get("file_id"), r.get("chunk"), r.get("path")) for r in refs]
    assert keys == [("kb", 7, 2, None), ("path", None, None, r"D:\wb\README.md"), ("kb", 9, 0, None)]
    assert refs[0]["tool"] == "files.search"


def test_collect_refs_caps_at_12():
    many = [{"kind": "kb", "file_id": i, "version_id": i, "chunk": i} for i in range(40)]
    assert len(ai_copilot._collect_refs([{"tool": "files.search", "refs": many}])) == 12


def test_search_skill_returns_locatable_refs(client):
    """检索技能必须带「文件 + 版本 + 块号」三件套，少一个都点不回原文。"""
    up = client.post("/api/files/upload", files={
        "files": ("refs.md", b"# R63 refs\n\nThe citation chip must point to a real chunk.\n" * 8,
                  "text/markdown")})
    assert up.status_code == 200
    fid = up.json()["results"][0]["file_id"]

    from app import indexer
    hits = indexer.search_fts("citation", limit=3)
    assert hits, "上传后应当能检索到"

    out = ai_copilot.s_files_search({"query": "citation"})
    assert out["refs"], "检索结果必须带来源"
    r = out["refs"][0]
    assert r["kind"] == "kb" and r["file_id"] == fid
    assert r["chunk"] is not None and r["version_id"] is not None
    # 坐标是真的：按它去取，能取回同一块正文
    got = client.get(f"/api/files/{r['file_id']}/versions/{r['version_id']}/chunk?chunk={r['chunk']}")
    assert got.status_code == 200
    assert got.json()["chunk_text"]


# ---------- 上下文用量 ----------

def test_usage_grows_with_messages(client):
    s = client.post("/api/ai/sessions", json={}).json()
    sid = s["id"]
    u0 = client.get(f"/api/ai/sessions/{sid}/usage").json()
    assert u0["messages"] == 0 and u0["est_tokens"] == 0 and u0["level"] == "ok"

    ai_copilot.add_user_message(sid, "请把这周的算力账本核一遍，按节点分组，标出超支的" * 3)
    u1 = client.get(f"/api/ai/sessions/{sid}/usage").json()
    assert u1["messages"] == 1 and u1["est_tokens"] > 0
    assert u1["ctx_limit"] >= 512
    assert 0 < u1["pct"] <= 1

    ai_copilot.add_user_message(sid, "再补一句")
    u2 = client.get(f"/api/ai/sessions/{sid}/usage").json()
    assert u2["chars"] > u1["chars"] and u2["est_tokens"] > u1["est_tokens"]


def test_usage_level_turns_warn_and_bad(client):
    s = client.post("/api/ai/sessions", json={}).json()
    sid = s["id"]
    base = ai_copilot.session_usage(sid)["ctx_limit"]
    # 灌到超过 80% 与 95%：细条要变色，靠的就是这两个档
    ai_copilot.add_user_message(sid, "测试" * int(base * 0.9))
    lvl = ai_copilot.session_usage(sid)["level"]
    assert lvl in ("warn", "bad")
    ai_copilot.add_user_message(sid, "测试" * int(base))
    assert ai_copilot.session_usage(sid)["level"] == "bad"


def test_usage_404(client):
    assert client.get("/api/ai/sessions/999999/usage").status_code == 404


# ---------- 会话导出 ----------

def _seed_session(client) -> int:
    s = client.post("/api/ai/sessions", json={}).json()
    sid = s["id"]
    ai_copilot.add_user_message(sid, "工作台里有什么")
    from app.db import get_conn
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO ai_messages(session_id, role, content, meta_json) VALUES (?,?,?,?)",
            (sid, "assistant", "三个世界已就绪。", json.dumps({
                "model": "lora:wb-sft-v2", "elapsed_ms": 1234,
                "tools": [{"tool": "workspace.overview", "ok": True, "elapsed_ms": 12,
                           "text": "nodes=3", "card": None}],
                "refs": [{"kind": "path", "path": r"D:\wb\R63_PLAN.md", "title": "R63_PLAN.md"}],
            }, ensure_ascii=False)))
        conn.commit()
    return sid


def test_export_markdown_has_tools_and_sources(client):
    sid = _seed_session(client)
    r = client.get(f"/api/ai/sessions/{sid}/export?fmt=md")
    assert r.status_code == 200
    assert "text/markdown" in r.headers["content-type"]
    assert "filename*=UTF-8''" in r.headers["content-disposition"]
    body = r.text
    assert body.startswith("# ")                      # 标题
    assert "## 我" in body and "## 助手" in body
    assert "lora:wb-sft-v2" in body and "1234 ms" in body
    assert "`workspace.overview`" in body             # 工具名与耗时
    assert "R63_PLAN.md" in body                       # 来源路径


def test_export_json_roundtrip(client):
    sid = _seed_session(client)
    d = client.get(f"/api/ai/sessions/{sid}/export?fmt=json").json()
    assert d["session"]["id"] == sid
    assert len(d["messages"]) == 2
    assert d["messages"][1]["meta"]["tools"][0]["tool"] == "workspace.overview"


def test_export_bad_fmt_and_missing(client):
    sid = _seed_session(client)
    assert client.get(f"/api/ai/sessions/{sid}/export?fmt=pdf").status_code == 400
    assert client.get("/api/ai/sessions/999999/export?fmt=md").status_code == 404


# ---------- LoRA 留出集 ----------

def _item(kind: str, ask: str, ans: str) -> dict:
    sysmsg = {"router": lora_data.ROUTER_SYS, "copilot": lora_data.COPILOT_SYS,
              "group": lora_data.GROUP_SYS}[kind]
    return {"messages": [{"role": "system", "content": sysmsg},
                         {"role": "user", "content": ask},
                         {"role": "assistant", "content": ans}]}


def test_split_is_deterministic_and_disjoint():
    items = [_item("router", f"第 {i} 句完全不同的话", json.dumps({"tool": "files.search"}))
             for i in range(200)]
    tr1, ev1 = lora_eval.split_train_eval(items, 30)
    tr2, ev2 = lora_eval.split_train_eval(list(reversed(items)), 30)
    assert {lora_eval.item_key(x) for x in ev1} == {lora_eval.item_key(x) for x in ev2}
    assert {lora_eval.item_key(x) for x in tr1}.isdisjoint({lora_eval.item_key(x) for x in ev1})
    assert 0 < len(ev1) <= 30 and len(tr1) + len(ev1) == 200


def test_split_dedupes_same_question_across_sources():
    ask = "同一句话出现在两个来源里会被算两次吗"
    items = [_item("router", ask, json.dumps({"tool": "files.search"})),
             _item("copilot", ask, "会，所以要去重")]
    ev = lora_eval.split_train_eval(items, 30)[1]
    ev_all = lora_eval.split_train_eval(items * 1, 30)[1]
    assert len({lora_eval.item_key(x) for x in ev_all}) == len(ev_all)
    # 这条问句落不落在留出桶里是哈希决定的，但无论哪边，都不能两边都有
    tr = lora_eval.split_train_eval(items, 30)[0]
    assert not ({lora_eval.item_key(x) for x in tr} & {lora_eval.item_key(x) for x in ev_all})
    assert len(ev) + len(tr) == 2


def test_kind_and_gold_extraction():
    it = _item("router", "找 报价", json.dumps({"tool": "files.search", "args": {"query": "报价"}}))
    assert lora_eval.kind_of(it) == "router"
    assert lora_eval._gold(it)[0] == "files.search"
    ni = _item("router", "这事不存在", json.dumps({"tool": None, "args": {}}))
    assert lora_eval._gold(ni)[0] == ""
    assert lora_eval.kind_of(_item("group", "q", "a")) == "group"


def test_coverage_metric_behaves():
    gold = "三个世界已就绪，节点数是三"
    assert lora_eval._coverage(gold, gold) == 1.0
    assert lora_eval._coverage(gold, "完全无关的另一段内容") < lora_eval.REPLY_HIT
    assert lora_eval._coverage("", "任何东西") == 0.0


def test_holdout_file_frozen(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_WORKSPACE", str(tmp_path))
    items = [_item("router", f"第 {i} 句完全不同的测试话术", json.dumps({"tool": "file.read"}))
             for i in range(120)]
    first = lora_eval.ensure_holdout(items=items, n=20)
    assert first["count"] > 0
    before = lora_eval.holdout_path().read_text(encoding="utf-8")
    second = lora_eval.ensure_holdout(items=items, n=20)
    assert second["frozen"] is True
    assert lora_eval.holdout_path().read_text(encoding="utf-8") == before
    row = json.loads(before.splitlines()[0])
    assert set(row) >= {"id", "kind", "gold_tool", "gold_reply", "messages"}


def test_eval_run_without_model_reports_error_honestly(monkeypatch):
    """没有适配器时必须如实报空/失败，不能编一个分数出来。"""
    monkeypatch.setenv("WORKBENCH_WORKSPACE", "")
    monkeypatch.setattr(lora_eval, "load_holdout", lambda: [])
    out = lora_eval.run("no-such-adapter")
    assert out["total"] == 0 and out["passed"] == 0
    assert out["tool_acc"] is None and "留出集为空" in out["note"]


# ---------- 工具名约束（tool_alias） ----------

def test_remap_real_ids_pass_through():
    known = tool_alias.known_tools()
    assert "file.read" in known
    assert tool_alias.remap("file.read", known) == "file.read"


def test_remap_the_names_the_model_actually_emitted():
    """这 15 个名字是 wb-sft-v2 在留出集上真实吐出来的（见 docs/R63_REPORT.md）。

    它们全都有唯一对应的工作台工具；映射不上就说明表漏了。
    """
    known = tool_alias.known_tools()
    pairs = {
        "math": "world.locate", "open": "file.read", "rooms": "room.list",
        "find": "files.search", "search": "files.search", "notebook": "file.write",
        "go_to_meeting_room": "room.route", "viewTask": "compute.board",
        "roomList": "room.list", "calculation": "compute.stats", "show": "compute.stats",
        "date": "time.now", "location": "world.locate", "queryPrice": "files.search",
        "get_node_performance": "compute.stats",
    }
    for raw, want in pairs.items():
        assert tool_alias.remap(raw, known) == want, raw


def test_remap_unknown_and_empty_are_refused():
    known = tool_alias.known_tools()
    assert tool_alias.remap("", known) == ""
    assert tool_alias.remap(None, known) == ""
    assert tool_alias.remap("teleport", known) == ""
    # 永远只吐封闭集里的名字
    for raw in ("open", "show", "rooms", "whatever"):
        assert tool_alias.remap(raw, known) in (known + [""])
