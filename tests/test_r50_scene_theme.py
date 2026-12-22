"""R50：场景主题（贴图 → 主题、一句话 AI 完善、按世界生效）。

这组用例守的是「说得出就改得动」：
- 同一张图必须得到同一套主题（确定性），否则「我上次那套好看」不可复现；
- 深夜的图必须落成 night、白天必须 day，明度阈值不能两边都落空；
- 「夜里一点」这类话必须让 hour=night 且太阳强度掉下来，模型不可用时也要照样生效；
- 不认识的词必须如实 `degraded`，不能假装改过；
- HTTP 面：图生 → 落库 → 列表可见 → 设为生效 → 参考图能取回 → 删除后不再出现。
"""

import base64
import io
import struct
import zlib

import pytest

from app import scene_theme


def _png(w=64, h=64, top=(30, 40, 90), bottom=(20, 24, 30), mid=None):
    """手搓一张上暗下更暗的渐变 PNG（不依赖外部素材，测试离线可跑）。"""
    from PIL import Image
    im = Image.new("RGB", (w, h))
    px = im.load()
    for y in range(h):
        t = y / max(1, h - 1)
        base = mid or (int(top[0] + (bottom[0] - top[0]) * t),
                       int(top[1] + (bottom[1] - top[1]) * t),
                       int(top[2] + (bottom[2] - top[2]) * t))
        for x in range(w):
            px[x, y] = base
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


BRIGHT = _png(top=(150, 190, 235), bottom=(120, 140, 90))
DARK = _png(top=(12, 14, 30), bottom=(18, 20, 24))


def test_palette_is_deterministic_and_time_of_day():
    a = scene_theme.analyze_image(BRIGHT)
    b = scene_theme.analyze_image(BRIGHT)
    assert a == b                                   # 同一张图两次分析必须一模一样
    dark = scene_theme.analyze_image(DARK)
    assert a["luma"] > dark["luma"]
    tb = scene_theme.theme_from_palette(a, "亮")
    td = scene_theme.theme_from_palette(dark, "暗")
    assert tb["hour"] in ("day", "dawn")
    assert td["hour"] in ("night", "dusk")
    assert tb["sunI"] > td["sunI"]                  # 夜景太阳更弱
    # 配色真的跟着图走：亮图的地面比暗图亮
    assert scene_theme.luma(scene_theme.hex2rgb(tb["ground"][1])) > \
           scene_theme.luma(scene_theme.hex2rgb(td["ground"][1]))


def test_norm_theme_clamps_and_fills():
    th = scene_theme.norm_theme({"sky": "#zzzzzz", "fog": 99, "bldgH": -3, "ground": ["#112233"]}, "x")
    assert th["sky"] == scene_theme.default_theme()["sky"]      # 非法色回默认
    assert th["fog"] == scene_theme.LIMITS["fog"][1]            # 越界夹到上界
    assert th["bldgH"] == scene_theme.LIMITS["bldgH"][0]
    assert len(th["ground"]) == 3                                # 只给一档也补齐三档
    assert th["hour"] in scene_theme.HOURS


def test_refine_keywords_take_effect_without_model():
    base = scene_theme.default_theme("基线")
    night, meta = scene_theme.refine(base, "夜里一点，雾再重些", use_ai=False)
    assert night["hour"] == "night"
    assert night["sunI"] < base["sunI"]
    assert night["fog"] > base["fog"]
    assert "夜" in meta["applied"] and "加雾" in meta["applied"]
    assert meta["ai"] is False

    snow, meta2 = scene_theme.refine(base, "下雪的冬天", use_ai=False)
    assert scene_theme.luma(scene_theme.hex2rgb(snow["ground"][1])) > 0.7
    assert "雪原" in meta2["applied"]

    dense, _ = scene_theme.refine(base, "楼再密一点，市中心那种", use_ai=False)
    assert dense["bldgN"] > base["bldgN"] and dense["bldgH"] > base["bldgH"]


def test_refine_unknown_prompt_is_honest():
    base = scene_theme.default_theme("基线")
    out, meta = scene_theme.refine(base, "把这里变得更适合开派对", use_ai=False)
    assert out["sky"] == base["sky"] and out["hour"] == base["hour"]
    assert meta["degraded"] is True
    assert "没有识别到" in meta["reason"]


def test_api_image_to_theme_and_active(client):
    b64 = base64.b64encode(DARK).decode()
    r = client.post("/api/scene/themes/from_image",
                    json={"world_id": "w_test_r50", "name": "深夜蓝", "image_b64": "data:image/png;base64," + b64,
                          "use_ai": False})
    assert r.status_code == 200, r.text
    created = r.json()
    tid = created["id"]
    assert created["theme"]["hour"] in ("night", "dusk")
    assert created["has_image"] is True
    assert created["palette"]["size"] == [64, 64]

    lst = client.get("/api/scene/themes", params={"world_id": "w_test_r50"}).json()
    assert any(t["id"] == tid for t in lst["themes"])
    assert len(lst["presets"]) >= 6

    assert client.post("/api/scene/themes/active",
                       json={"world_id": "w_test_r50", "theme_id": tid}).json()["active_id"] == tid
    act = client.get("/api/scene/themes/active", params={"world_id": "w_test_r50"}).json()["theme"]
    assert act["id"] == tid and act["theme"]["name"] == created["theme"]["name"]

    img = client.get(f"/api/scene/themes/{tid}/image")
    assert img.status_code == 200 and img.content[:8] == b"\x89PNG\r\n\x1a\n"

    assert client.delete(f"/api/scene/themes/{tid}").status_code == 200
    lst2 = client.get("/api/scene/themes", params={"world_id": "w_test_r50"}).json()
    assert not any(t["id"] == tid for t in lst2["themes"])
    assert client.get("/api/scene/themes/active", params={"world_id": "w_test_r50"}).json()["theme"] is None


def test_api_refine_preview_does_not_save(client):
    base = scene_theme.default_theme("基线")
    r = client.post("/api/scene/themes/refine",
                    json={"theme": base, "prompt": "黄昏，金色的太阳", "use_ai": False})
    assert r.status_code == 200
    out = r.json()
    assert out["theme"]["hour"] == "dusk"
    assert out["meta"]["applied"]
    # 预览不落库
    lst = client.get("/api/scene/themes", params={"world_id": ""}).json()
    assert not any(t["name"] == out["theme"]["name"] and t["source"] == "ai" for t in lst["themes"])


def test_api_rejects_bad_image(client):
    r = client.post("/api/scene/themes/from_image", json={"world_id": "w", "image_url": "file:///etc/passwd"})
    assert r.status_code == 400
    r2 = client.post("/api/scene/themes/from_image",
                     json={"world_id": "w", "image_b64": base64.b64encode(b"not an image").decode()})
    assert r2.status_code == 400
    assert "image_decode_failed" in r2.text
