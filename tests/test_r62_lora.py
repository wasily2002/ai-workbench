"""R62：真 LoRA —— 数据、训练、推理、接口、界面各钉一条。

这里**不假装训练**：真跑训练要几分钟，测试只覆盖能确定的部分——
构图口径、参数校验、依赖探测不拖死接口、`lora:` 模型名真的路由到 LoRA 推理、
适配器能列出来/能删/能设为当前模型。真正的训练结果由 `lora_jobs`/`lora_adapters` 记录。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from app import ai_local, lora_data, lora_serve, lora_train
from app.db import get_conn


def _seed_samples(n=30):
    conn = get_conn()
    for i in range(n):
        conn.execute(
            "INSERT INTO evolve_samples(text, text_key, tool, args_json, ok, source, created_at) "
            "VALUES (?,?,?,?,?,?,datetime('now'))",
            (f"把第 {i} 张图纸的孔位核一下", f"k{i}", "file.read",
             json.dumps({"path": f"D:/wasily-work/dwg{i}.pdf"}), 1, "test"))
    conn.commit()


def test_dataset_builds_from_real_sources(client):
    Path(lora_data.DATA_DIR).mkdir(parents=True, exist_ok=True)
    (Path(lora_data.DATA_DIR) / "sft.jsonl").unlink(missing_ok=True)
    _seed_samples(21)
    d = lora_data.build(limit=60)
    assert d["total"] >= 8
    assert d["by_source"]["router"] >= 8
    lines = Path(d["path"]).read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    assert first["messages"][0]["role"] == "system"
    assert first["messages"][-1]["role"] == "assistant", "SFT 集最后一段必须是 assistant"


def test_dataset_api_rejects_small_limit(client):
    assert client.post("/api/lora/dataset", json={"limit": 3}).status_code == 400


def test_stats_endpoint_shape(client):
    d = client.get("/api/lora/stats").json()
    assert {"data", "train", "serve", "adapters", "jobs"} <= set(d)
    assert "estimate" in d["data"] and "bases" in d["train"]


def test_stats_is_fast_does_not_import_torch(client):
    """首屏接口不能因为 import torch 卡 8 秒——这条是防回归的。"""
    t0 = time.time()
    client.get("/api/lora/stats")
    assert time.time() - t0 < 3.0


def test_train_rejects_bad_params(client):
    base = lora_train.list_bases()
    path = base[0]["path"] if base else "D:/nope"
    assert client.post("/api/lora/jobs", json={"base_model": "D:/nope"}).status_code == 400
    assert client.post("/api/lora/jobs", json={"base_model": path, "steps": 0}).status_code == 400
    assert client.post("/api/lora/jobs", json={"base_model": path, "r": 99}).status_code == 400
    assert client.post("/api/lora/jobs", json={"base_model": path, "lr": 5}).status_code == 400


def test_preflight_reports_peft():
    p = lora_train.preflight()
    assert p["ready"] is True and p["peft"]
    assert isinstance(p["bases"], list)


def test_ids_normalizes_three_shapes():
    assert lora_train._ids([1, 2, 3]) == [1, 2, 3]
    assert lora_train._ids([[4, 5]]) == [4, 5]

    class BatchLike:
        def get(self, k, d=None):
            return [7, 8] if k == "input_ids" else d
    assert lora_train._ids(BatchLike()) == [7, 8]


def test_encode_masks_prompt():
    class Tok:
        def apply_chat_template(self, msgs, tokenize=True, add_generation_prompt=False):
            return [1, 2, 3] if add_generation_prompt else [1, 2, 3, 4, 5]
    ex = lora_train._encode(Tok(), [{"role": "user", "content": "x"},
                                    {"role": "assistant", "content": "y"}])
    assert ex["labels"] == [-100, -100, -100, 4, 5], "只学 assistant 那段"


def _fake_adapter(name="smoke1"):
    d = Path.home() / ".ai-workbench" / "lora" / "adapters" / name
    d.mkdir(parents=True, exist_ok=True)
    with get_conn() as conn:
        conn.execute("INSERT OR REPLACE INTO lora_adapters(name, base_model, dir, samples, steps, "
                     "final_loss) VALUES (?,?,?,?,?,?)",
                     (name, "D:/base", str(d), 122, 24, 0.4312))
        conn.commit()
    return name


def test_adapter_shows_up_as_model(client):
    name = _fake_adapter()
    names = [m["name"] for m in ai_local.list_models()]
    assert f"lora:{name}" in names
    assert ai_local.model_state(f"lora:{name}")["exists"] is True
    r = ai_local.use_model(f"lora:{name}")
    assert r["lora"] is True and r["model"] == f"lora:{name}"


def test_chat_routes_lora_to_serve(monkeypatch):
    name = _fake_adapter("route1")
    monkeypatch.setattr(lora_serve, "chat", lambda m, msgs, mx, tp: "来自 LoRA 的回答")
    text, meta = ai_local.chat([{"role": "user", "content": "hi"}], model=f"lora:{name}")
    assert text == "来自 LoRA 的回答" and meta["lora"] is True


def test_chat_lora_failure_is_reported(monkeypatch):
    name = _fake_adapter("route2")

    def boom(*a, **k):
        raise RuntimeError("no adapter")
    monkeypatch.setattr(lora_serve, "chat", boom)
    text, meta = ai_local.chat([{"role": "user", "content": "hi"}], model=f"lora:{name}")
    assert text == "" and meta["ok"] is False and "no adapter" in meta["error"]


def test_adapters_api_and_delete(client):
    name = _fake_adapter("api1")
    d = client.get("/api/lora/adapters").json()
    assert any(a["name"] == name for a in d["adapters"])
    assert client.post(f"/api/lora/adapters/{name}/use").json()["ok"] is True
    assert client.delete(f"/api/lora/adapters/{name}").json()["ok"] is True
    assert client.delete(f"/api/lora/adapters/{name}").status_code == 404


def test_jobs_list_and_cancel_unknown(client):
    assert "jobs" in client.get("/api/lora/jobs").json()
    assert client.post("/api/lora/jobs/999999/cancel").status_code == 404
    assert client.get("/api/lora/jobs/999999").status_code == 404


def test_stale_job_marked_interrupted():
    with get_conn() as conn:
        jid = conn.execute("INSERT INTO lora_jobs(base_model, status, steps) "
                           "VALUES ('D:/base','running',10)").lastrowid
        conn.commit()
    lora_train._sweep_stale()
    row = lora_train.job_detail(jid)
    assert row["status"] == "failed" and "中断" in row["err"]


def test_ui_panel_present(client):
    html = client.get("/hud/evolve.html").text
    for token in ('id="loraBuild"', 'id="loraBase"', 'id="loraTrain"', 'id="loraAdapters"',
                  'id="loraRun"', 'id="loraProg"', "__lora"):
        assert token in html, token


def test_pin_survives_restart(monkeypatch, tmp_path):
    """R62.1：选中的适配器要落盘，服务重启后不能悄悄退回 GGUF。"""
    name = _fake_adapter("pin1")
    pin = tmp_path / "lora" / "pin.json"
    monkeypatch.setattr(ai_local, "_pin_file", lambda: pin)
    monkeypatch.setattr(ai_local, "_LORA_PIN", "", raising=False)
    ai_local.use_model(f"lora:{name}")
    assert pin.exists() and ai_local._read_pin() == f"lora:{name}"
    monkeypatch.setattr(ai_local, "_LORA_PIN", ai_local._read_pin(), raising=False)
    assert ai_local.current_model_name() == f"lora:{name}"
    assert ai_local.status()["model"] == f"lora:{name}"


def test_pin_cleared_when_gguf_chosen(monkeypatch, tmp_path):
    _fake_adapter("pin2")
    pin = tmp_path / "lora" / "pin.json"
    monkeypatch.setattr(ai_local, "_pin_file", lambda: pin)
    monkeypatch.setattr(ai_local, "_LORA_PIN", "lora:pin2", raising=False)
    gguf = (ai_local.find_models() or [{}])[0]
    if not gguf.get("name"):
        return
    ai_local.use_model(gguf["name"])
    assert ai_local._LORA_PIN == "" and pin.exists()
    assert ai_local._read_pin() == ""


def test_dataset_dir_follows_workspace(monkeypatch, tmp_path):
    """R62.1：语料目录必须跟着工作区，跑测试不能把真实 sft.jsonl 覆盖掉。"""
    from app import lora_data
    monkeypatch.setenv("WORKBENCH_WORKSPACE", str(tmp_path))
    assert lora_data._dir() == tmp_path / "lora"
    monkeypatch.delenv("WORKBENCH_WORKSPACE", raising=False)
    assert ".ai-workbench" in str(lora_data._dir())


def test_stale_pin_dropped_on_read(monkeypatch, tmp_path):
    """pin 指向一个不存在的适配器（被删 / 测试塞的假名字）时，重启后按"没选"处理。"""
    pin = tmp_path / "lora" / "pin.json"
    pin.parent.mkdir(parents=True, exist_ok=True)
    pin.write_text('{"model": "lora:已经删掉的名字"}', encoding="utf-8")
    monkeypatch.setattr(ai_local, "_pin_file", lambda: pin)
    assert ai_local._read_pin() == ""
    real = _fake_adapter("alive1")
    pin.write_text(f'{{"model": "lora:{real}"}}', encoding="utf-8")
    assert ai_local._read_pin() == f"lora:{real}"


def test_lora_row_marked_current(monkeypatch, tmp_path):
    name = _fake_adapter("cur1")
    pin = tmp_path / "lora" / "pin.json"
    monkeypatch.setattr(ai_local, "_pin_file", lambda: pin)
    monkeypatch.setattr(ai_local, "_LORA_PIN", "", raising=False)
    ai_local.use_model(f"lora:{name}")
    rows = {m["name"]: m["current"] for m in ai_local.list_models()}
    assert rows.get(f"lora:{name}") is True
    assert sum(1 for v in rows.values() if v) == 1
