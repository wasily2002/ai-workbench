"""地表场景主题（R50）：把「这套场景长什么样」变成一份可保存、可分享、可由图片生成的数据。

为什么值得单独做一层
--------------------
在此之前，地表只有 `SURFACE_KINDS` 里写死的五套观感（earth/ocean/ice/desert/volcanic），
用户想改天色、改楼高、改雾，只能改代码。用户这轮的原话是：
「场景是否可以修改，修改方式可以是多种多样的，可以在网络上一张图贴进去，然后通过平台带的 AI 完善。」

所以这里做三件事：
1. **一份主题 JSON**（天空/地平线/太阳/地面三档色/路面/雾/楼高密度/云量/时段），前端读它重建场景；
2. **从图片生成主题**：Pillow 取上/中/下三段与明度、饱和度、对比度，确定性地映射成主题
   —— 这一步必须确定，否则「同一张图两次生成两个样子」没法验收；
3. **AI 完善**：先用关键词规则保证「夜里一点」「雾气重些」这类话一定生效（模型挂了也有结果），
   再让本机 GGUF 模型写标题/一句话解读，模型不可用时 `degraded=True` 如实回报。

配色映射为什么这么拍
--------------------
一张风景照的实际信息量主要在「上暗下亮」的三段色与整体明度上：天空段决定天空与地平线，
地面段决定草地/沙地/雪地，整体明度决定白天/黄昏/夜晚，对比度决定雾的浓淡。像素级细节
（云形、树影）无法映射到程序化地形上，硬塞只会变成彩色噪点，所以只取低频。
"""

from __future__ import annotations

import io
import json
import math
import os
import re
import time
from pathlib import Path

from app import ai_local
from app.db import get_conn

MAX_IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_DIR = Path(os.path.expanduser(
    os.getenv("WORKBENCH_WORKSPACE", "~/.ai-workbench"))) / "scene_themes"

# 主题字段的取值范围：前端滑杆与后端校验共用一份，避免两边各写一套边界
LIMITS = {
    "sunI": (0.4, 2.4),
    "fog": (0.0, 3.0),
    "bldgH": (0.4, 2.4),
    "bldgN": (0.2, 1.6),
    "sprawl": (0.0, 2.0),
    "cloud": (0.0, 2.5),
}
HOURS = ("dawn", "day", "dusk", "night")


# ---------------- 颜色小工具（全部作用在 0..255 的 int 三元组上） ----------------

def hex2rgb(h: str) -> tuple[int, int, int]:
    h = (h or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6 or re.search(r"[^0-9a-fA-F]", h):
        raise ValueError(f"bad color: {h!r}")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb2hex(c) -> str:
    r, g, b = (max(0, min(255, int(round(v)))) for v in c[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def mix(a, b, t: float):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def shade(c, k: float):
    """k<1 压暗，k>1 提亮（线性，不做 gamma——主题色用于标准材质，gamma 会把中性灰拉偏）。"""
    return tuple(v * k for v in c)


def saturate(c, k: float):
    l = 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]
    return tuple(l + (v - l) * k for v in c)


def warmth(c) -> float:
    """冷暖指标：−1 全蓝 … +1 全橙。"""
    r, g, b = c
    return max(-1.0, min(1.0, (r - b) / 255.0))


def luma(c) -> float:
    return (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255.0


# ---------------- 主题归一化 ----------------

def default_theme(name: str = "默认地球") -> dict:
    return {
        "name": name,
        "sky": "#2f6fb5", "horizon": "#cfe3f5", "sun": "#fff0d4",
        "sunI": 1.65,
        "ground": ["#324a2a", "#4e6438", "#706a54"],
        "road": "#272b31", "walk": "#555a62", "line": "#bfa05a",
        "fog": 1.0,
        "bldgH": 1.0, "bldgN": 1.0, "sprawl": 1.0, "cloud": 1.0,
        "hour": "day", "water": True,
        "note": "标准地球白天：蓝天、草绿、沥青路面",
    }


def _clampf(v, lo, hi, dflt):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return dflt
    if not math.isfinite(v):
        return dflt
    return max(lo, min(hi, v))


def norm_theme(raw: dict | None, name: str = "未命名") -> dict:
    """任何来源（图生/手调/AI/历史数据）都从这里过一遍：字段缺就补默认，越界就夹住。"""
    d = default_theme(name)
    if not isinstance(raw, dict):
        return d
    out = dict(d)
    for k in ("sky", "horizon", "sun", "road", "walk", "line"):
        if k in raw:
            try:
                out[k] = rgb2hex(hex2rgb(str(raw[k])))
            except ValueError:
                pass
    g = raw.get("ground")
    if isinstance(g, (list, tuple)) and len(g) >= 3:
        stops = []
        for c in g[:3]:
            try:
                stops.append(rgb2hex(hex2rgb(str(c))))
            except ValueError:
                stops.append(d["ground"][len(stops)])
        out["ground"] = stops
    for k, (lo, hi) in LIMITS.items():
        out[k] = round(_clampf(raw.get(k), lo, hi, d[k]), 3)
    out["hour"] = raw.get("hour") if raw.get("hour") in HOURS else d["hour"]
    out["water"] = bool(raw.get("water", d["water"]))
    nm = str(raw.get("name") or name)[:40]
    out["name"] = nm or name
    out["note"] = str(raw.get("note") or d["note"])[:200]
    return out


# ---------------- 从图片提取配色 ----------------

def analyze_image(data: bytes) -> dict:
    """取上/中/下三段色 + 明度/饱和度/对比度。输入是图片字节，输出是纯数据（可 JSON 化）。"""
    from PIL import Image

    im = Image.open(io.BytesIO(data))
    im = im.convert("RGB")
    w, h = im.size
    im = im.resize((48, 48))
    raw = im.tobytes()
    px = [tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)]

    def band(y0, y1):
        acc = [0.0, 0.0, 0.0]
        n = 0
        for y in range(int(48 * y0), max(int(48 * y1), int(48 * y0) + 1)):
            for x in range(48):
                c = px[y * 48 + x]
                acc[0] += c[0]; acc[1] += c[1]; acc[2] += c[2]
                n += 1
        if not n:
            return (128.0, 128.0, 128.0)
        return (acc[0] / n, acc[1] / n, acc[2] / n)

    top = band(0.0, 0.30)
    mid = band(0.30, 0.52)
    bot = band(0.55, 1.0)
    ls = [luma(c) for c in px]
    mean = sum(ls) / len(ls)
    var = sum((v - mean) ** 2 for v in ls) / len(ls)
    sats = []
    for c in px[::3]:
        mx, mn = max(c), min(c)
        sats.append(0.0 if mx == 0 else (mx - mn) / mx)
    return {
        "size": [w, h],
        "sky": [round(v, 1) for v in top],
        "horizon": [round(v, 1) for v in mid],
        "ground": [round(v, 1) for v in bot],
        "luma": round(mean, 3),
        "contrast": round(math.sqrt(var), 3),
        "sat": round(sum(sats) / len(sats), 3),
        "warmth": round(warmth(bot), 3),
    }


def theme_from_palette(pal, name: str = "图生场景") -> dict:
    """配色 → 主题。规则是确定的：同一张图永远得到同一套主题。"""
    sky = pal.get("sky") or [110, 140, 180]
    hor = pal.get("horizon") or [200, 215, 230]
    gnd = pal.get("ground") or [80, 96, 62]
    L = float(pal.get("luma", 0.5))
    C = float(pal.get("contrast", 0.12))
    S = float(pal.get("sat", 0.25))

    # 天空：图片的天空段往往含云，直接拿来会发灰；提亮 + 加一点饱和，才像天
    sky_c = saturate(shade(sky, 1.0 + (0.5 - L) * 0.35), 1.0 + (0.35 - S) * 0.6)
    hor_c = mix(hor, (255, 255, 255), 0.18 * (1.0 - L))
    # 地面：图片的地面段常常偏暗（拍的都是阴影里的草），中档直接用它，低档压暗、高档提亮
    g_mid = saturate(gnd, 1.0 + (0.30 - S) * 0.8)
    g_low = shade(g_mid, 0.62)
    g_high = mix(shade(g_mid, 1.22), (196, 190, 172), 0.22)
    # 路面：地面色的去饱和暗版，城市不会突然跳出一个不属于这张图的沥青色
    asphalt = mix(saturate(g_mid, 0.25), (34, 37, 42), 0.72)
    walk = mix(saturate(g_mid, 0.18), (86, 92, 100), 0.7)

    # 明度定时段
    if L >= 0.58:
        hour = "day"
    elif L >= 0.40:
        hour = "dawn" if warmth(sky) > -0.05 else "dusk"
    elif L >= 0.26:
        hour = "dusk"
    else:
        hour = "night"
    # 对比度低 = 阴天/雾；对比度高 = 通透
    fog = 1.55 - C * 4.0
    fog = max(0.35, min(2.2, fog))
    if hour == "night":
        fog = min(2.4, fog + 0.35)
    # 暖图太阳偏橙、冷图偏白
    w = warmth(g_mid) * 0.6 + warmth(sky) * 0.4
    sun = mix((255, 244, 226), (255, 196, 138) if w > 0 else (226, 238, 255), abs(w) * 0.9)
    sunI = {"day": 1.65, "dawn": 1.35, "dusk": 1.25, "night": 0.55}[hour]

    # 画面越「密」（对比高、饱和高），楼群越密越高；夜景反而更需要灯光密度
    bldg_n = 0.85 + (C * 2.2) + (S * 0.4)
    th = {
        "name": name[:40],
        "sky": rgb2hex(sky_c), "horizon": rgb2hex(hor_c), "sun": rgb2hex(sun), "sunI": round(sunI, 2),
        "ground": [rgb2hex(g_low), rgb2hex(g_mid), rgb2hex(g_high)],
        "road": rgb2hex(asphalt), "walk": rgb2hex(walk), "line": "#bfa05a",
        "fog": round(fog, 2),
        "bldgH": round(0.85 + S * 0.5, 2), "bldgN": round(min(1.6, bldg_n), 2),
        "sprawl": round(0.8 + C * 2.0, 2), "cloud": round(0.7 + (1.0 - C) * 1.2, 2),
        "hour": hour,
        "water": True,
        "note": f"从图片提取：天空 {rgb2hex(sky_c)} · 地面 {rgb2hex(g_mid)} · 明度 {L:.2f} → {hour}",
    }
    return norm_theme(th, name)


# ---------------- 一句话「AI 完善」 ----------------

# 关键词表：先保证「说得出就改得动」，模型只负责写解读文字。
_RULES = [
    (r"夜|晚间|月亮|night|星空|赛博|cyber", "night"),
    (r"黄昏|日落|夕阳|dusk|sunset|傍晚", "dusk"),
    (r"清晨|早晨|黎明|dawn|sunrise|日出", "dawn"),
    (r"白天|正午|晴|day|noon|明亮", "day"),
    (r"雾|霾|雨|mist|fog|rain|潮湿|阴", "fog+"),
    (r"通透|清晰|干燥|clear|crisp", "fog-"),
    (r"雪|冬|snow|冰", "snow"),
    (r"沙|漠|戈壁|desert|黄沙", "desert"),
    (r"森|林|草|绿|forest|jungle|green", "forest"),
    (r"高楼|密集|市中心|城市|塔|downtown|tower|dense|skyline", "dense"),
    (r"空旷|郊|乡|村|sparse|rural|empty", "sparse"),
    (r"冷|蓝|清爽|cool|blue|icy", "cool"),
    (r"暖|橙|金|日落金|warm|orange|golden", "warm"),
    (r"更亮|加亮|bright", "brighter"),
    (r"更暗|压暗|dark", "darker"),
]


def keywords(prompt: str) -> list[str]:
    p = (prompt or "").lower()
    hits = []
    for pat, tag in _RULES:
        if re.search(pat, p):
            hits.append(tag)
    return hits


def refine(theme: dict, prompt: str, use_ai: bool = True) -> tuple[dict, dict]:
    """一句话完善。返回 (新主题, meta)。meta 里如实写清哪一步生效了、模型有没有参与。"""
    th = norm_theme(theme)
    hits = keywords(prompt)
    applied = []
    sky = hex2rgb(th["sky"])
    hor = hex2rgb(th["horizon"])
    sun = hex2rgb(th["sun"])
    g = [hex2rgb(c) for c in th["ground"]]
    road = hex2rgb(th["road"])

    for tag in hits:
        if tag == "night":
            sky = mix(sky, (16, 22, 44), 0.72)
            hor = mix(hor, (28, 34, 62), 0.62)
            sun = (190, 210, 255); th["sunI"] = 0.45
            g = [shade(c, 0.55) for c in g]
            road = shade(road, 0.6)
            th["hour"] = "night"; th["cloud"] = max(0.4, th["cloud"] * 0.5)
            th["fog"] = min(2.4, th["fog"] + 0.2)
            applied.append("夜")
        elif tag == "dusk":
            sky = mix(sky, (58, 62, 110), 0.45)
            hor = mix(hor, (238, 158, 96), 0.55)
            sun = (255, 184, 112); th["sunI"] = 1.15
            g = [mix(c, (120, 96, 74), 0.35) for c in g]
            th["hour"] = "dusk"
            applied.append("黄昏")
        elif tag == "dawn":
            sky = mix(sky, (96, 122, 176), 0.35)
            hor = mix(hor, (238, 214, 206), 0.5)
            sun = (255, 226, 200); th["sunI"] = 1.3
            th["hour"] = "dawn"
            applied.append("清晨")
        elif tag == "day":
            th["hour"] = "day"; th["sunI"] = max(1.5, th["sunI"])
            applied.append("白天")
        elif tag == "fog+":
            th["fog"] = min(3.0, th["fog"] * 1.6 + 0.2)
            hor = mix(hor, (226, 230, 232), 0.5)
            applied.append("加雾")
        elif tag == "fog-":
            th["fog"] = max(0.0, th["fog"] * 0.55 - 0.1)
            applied.append("减雾")
        elif tag == "snow":
            g = [mix(c, (238, 242, 248), 0.78) for c in g]
            road = mix(road, (150, 156, 164), 0.45)
            hor = mix(hor, (226, 236, 246), 0.5)
            applied.append("雪原")
        elif tag == "desert":
            g = [mix(c, (208, 176, 124), 0.72) for c in g]
            hor = mix(hor, (238, 222, 196), 0.45)
            applied.append("沙地")
        elif tag == "forest":
            g = [mix(saturate(c, 1.35), (52, 86, 40), 0.55) for c in g]
            applied.append("植被")
        elif tag == "dense":
            th["bldgN"] = min(1.6, th["bldgN"] + 0.35)
            th["bldgH"] = min(2.4, th["bldgH"] + 0.35)
            th["sprawl"] = min(2.0, th["sprawl"] + 0.25)
            applied.append("加密楼群")
        elif tag == "sparse":
            th["bldgN"] = max(0.2, th["bldgN"] - 0.3)
            th["bldgH"] = max(0.4, th["bldgH"] - 0.2)
            th["sprawl"] = max(0.0, th["sprawl"] - 0.3)
            applied.append("减楼")
        elif tag == "cool":
            sky = mix(sky, (40, 76, 150), 0.35); hor = mix(hor, (198, 220, 240), 0.4)
            g = [mix(c, (60, 96, 90), 0.25) for c in g]
            applied.append("冷调")
        elif tag == "warm":
            sky = mix(sky, (150, 120, 130), 0.28); hor = mix(hor, (244, 200, 150), 0.5)
            sun = mix(sun, (255, 190, 120), 0.6)
            g = [mix(c, (150, 118, 78), 0.28) for c in g]
            applied.append("暖调")
        elif tag == "brighter":
            g = [shade(c, 1.16) for c in g]; th["sunI"] = min(2.4, th["sunI"] + 0.2)
            applied.append("提亮")
        elif tag == "darker":
            g = [shade(c, 0.86) for c in g]; th["sunI"] = max(0.4, th["sunI"] - 0.2)
            applied.append("压暗")

    th["sky"] = rgb2hex(sky); th["horizon"] = rgb2hex(hor); th["sun"] = rgb2hex(sun)
    th["ground"] = [rgb2hex(c) for c in g]; th["road"] = rgb2hex(road)
    th = norm_theme(th)
    meta = {"rule_hits": hits, "applied": applied, "ai": False, "degraded": False,
            "prompt": (prompt or "")[:200]}
    if not hits:
        meta["degraded"] = True
        meta["reason"] = "没有识别到可执行的场景词（试：夜色/黄昏/雾/雪/沙漠/更密的楼/冷一点）"

    # 模型只做「命名 + 一句话解读」：参数已经由规则落定，避免 1.5B 抖出非法 JSON
    if use_ai:
        try:
            txt, info = ai_local.chat([
                {"role": "system", "content": "你是场景美术。只输出一行中文：不超过 14 个字的场景名，"
                                              "一个竖线，然后不超过 30 字的一句话画面描述。"},
                {"role": "user", "content": f"现在的场景参数：{json.dumps({k: th[k] for k in ('sky','ground','hour','fog')}, ensure_ascii=False)}。"
                                            f"用户要求：{prompt}"},
            ], max_tokens=64, temperature=0.4)
            meta["ai"] = bool(info.get("ok"))
            meta["ai_ms"] = info.get("elapsed_ms")
            if info.get("ok") and txt:
                parts = re.split(r"[|｜]", txt.replace("\n", " "), maxsplit=1)
                name = parts[0].strip("「」 []\"'·-").strip()
                if 2 <= len(name) <= 16:
                    th["name"] = name
                if len(parts) > 1 and parts[1].strip():
                    th["note"] = parts[1].strip()[:120]
        except Exception as e:          # 模型不可用绝不影响主题本身
            meta["ai"] = False
            meta["ai_error"] = str(e)[:120]
    return th, meta


# ---------------- 预设 ----------------

PRESETS = [
    {"name": "标准地球·白天", "source": "preset", "theme": default_theme("标准地球·白天")},
    {"name": "黄昏金", "source": "preset", "theme": norm_theme({
        "name": "黄昏金", "sky": "#4a4a78", "horizon": "#ee9e60", "sun": "#ffb870", "sunI": 1.2,
        "ground": ["#5a4a34", "#7a6444", "#a08a62"], "road": "#2a2724", "walk": "#6a5f52",
        "fog": 1.15, "bldgH": 1.15, "bldgN": 1.0, "cloud": 1.3, "hour": "dusk",
        "note": "低太阳角，地平线暖橙，长影子"})},
    {"name": "赛博夜", "source": "preset", "theme": norm_theme({
        "name": "赛博夜", "sky": "#0b1024", "horizon": "#1c2a52", "sun": "#9ab8ff", "sunI": 0.4,
        "ground": ["#12161e", "#1c222c", "#2a3240"], "road": "#14161a", "walk": "#22262c",
        "line": "#6affd6", "fog": 1.5, "bldgH": 1.5, "bldgN": 1.35, "cloud": 0.4, "hour": "night",
        "note": "深夜蓝黑，天空无云，楼更密"})},
    {"name": "雪原", "source": "preset", "theme": norm_theme({
        "name": "雪原", "sky": "#3f6f92", "horizon": "#dfeaf4", "sun": "#eaf4ff", "sunI": 1.35,
        "ground": ["#b8c8d6", "#dfe8f0", "#f4f8fc"], "road": "#8a929c", "walk": "#a8b2bc",
        "fog": 1.4, "bldgH": 0.9, "bldgN": 0.8, "cloud": 1.6, "hour": "day",
        "note": "高纬冬景，地面近白，雾偏冷"})},
    {"name": "沙漠黄昏", "source": "preset", "theme": norm_theme({
        "name": "沙漠黄昏", "sky": "#7a5a3c", "horizon": "#f0c890", "sun": "#ffe0a8", "sunI": 1.3,
        "ground": ["#8a6a44", "#c09a66", "#e6c79a"], "road": "#5a4a38", "walk": "#8a7458",
        "fog": 0.8, "bldgH": 0.85, "bldgN": 0.7, "sprawl": 0.6, "cloud": 0.6, "hour": "dusk",
        "note": "干热沙地，通透，楼稀"})},
    {"name": "阴雨城", "source": "preset", "theme": norm_theme({
        "name": "阴雨城", "sky": "#7c8894", "horizon": "#c2cad2", "sun": "#dfe6ee", "sunI": 0.95,
        "ground": ["#3e4a38", "#586a4a", "#7a8470"], "road": "#22262a", "walk": "#4e565c",
        "fog": 2.1, "bldgH": 1.1, "bldgN": 1.1, "cloud": 2.0, "hour": "day",
        "note": "阴天低对比，雾重，沥青湿黑"})},
]


# ---------------- 落库 ----------------

def _theme_dir() -> Path:
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    return IMAGE_DIR


def save_theme(world_id: str | None, theme: dict, source: str = "manual",
               image: bytes | None = None, palette: dict | None = None,
               image_ext: str = "png") -> dict:
    th = norm_theme(theme)
    w = world_id or ""
    img_name = None
    row_id = None
    with get_conn() as conn:
        cur = conn.execute("SELECT id, image_file FROM scene_themes WHERE world_id=? AND name=?",
                           (w, th["name"]))
        row = cur.fetchone()
        if row:
            row_id = row["id"]
            img_name = row["image_file"]
        if image:
            if not img_name:
                img_name = f"{int(time.time() * 1000)}_{re.sub(r'[^0-9a-zA-Z]', '', w)[:12]}.{image_ext}"
            path = _theme_dir() / img_name
            path.write_bytes(image)
        if row_id:
            conn.execute(
                "UPDATE scene_themes SET theme_json=?, source=?, image_file=?, palette_json=?, note=?,"
                " updated_at=datetime('now') WHERE id=?",
                (json.dumps(th, ensure_ascii=False), source, img_name,
                 json.dumps(palette, ensure_ascii=False) if palette else None, th["note"], row_id))
        else:
            conn.execute(
                "INSERT INTO scene_themes(world_id, name, theme_json, source, image_file, palette_json, note)"
                " VALUES (?,?,?,?,?,?,?)",
                (w, th["name"], json.dumps(th, ensure_ascii=False), source, img_name,
                 json.dumps(palette, ensure_ascii=False) if palette else None, th["note"]))
            row_id = conn.execute("SELECT last_insert_rowid() id").fetchone()["id"]
    return {"id": row_id, "world_id": w, "theme": th, "source": source,
            "has_image": bool(img_name)}


def _row_to_item(r) -> dict:
    try:
        th = json.loads(r["theme_json"])
    except Exception:
        th = default_theme(r["name"])
    return {"id": r["id"], "world_id": r["world_id"], "name": r["name"], "theme": norm_theme(th, r["name"]),
            "source": r["source"], "has_image": bool(r["image_file"]),
            "note": r["note"], "updated_at": r["updated_at"]}


def list_themes(world_id: str | None) -> dict:
    w = world_id or ""
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM scene_themes WHERE world_id=? ORDER BY updated_at DESC, id DESC",
                            (w,)).fetchall()
        act = conn.execute("SELECT theme_id FROM scene_theme_active WHERE world_id=?", (w,)).fetchone()
    return {"world_id": w,
            "themes": [_row_to_item(r) for r in rows],
            "active_id": act["theme_id"] if act else None,
            "presets": [{"name": p["name"], "theme": p["theme"]} for p in PRESETS]}


def get_theme(theme_id: int) -> dict | None:
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM scene_themes WHERE id=?", (theme_id,)).fetchone()
    return _row_to_item(r) if r else None


def active_theme(world_id: str | None) -> dict | None:
    w = world_id or ""
    with get_conn() as conn:
        r = conn.execute("SELECT t.* FROM scene_theme_active a JOIN scene_themes t ON t.id=a.theme_id"
                         " WHERE a.world_id=?", (w,)).fetchone()
    return _row_to_item(r) if r else None


def set_active(world_id: str | None, theme_id: int | None) -> dict:
    w = world_id or ""
    with get_conn() as conn:
        if theme_id is None:
            conn.execute("DELETE FROM scene_theme_active WHERE world_id=?", (w,))
            return {"world_id": w, "active_id": None}
        row = conn.execute("SELECT id FROM scene_themes WHERE id=?", (theme_id,)).fetchone()
        if not row:
            raise KeyError("theme_not_found")
        conn.execute("INSERT INTO scene_theme_active(world_id, theme_id) VALUES (?,?)"
                     " ON CONFLICT(world_id) DO UPDATE SET theme_id=excluded.theme_id,"
                     " updated_at=datetime('now')", (w, theme_id))
    return {"world_id": w, "active_id": theme_id}


def delete_theme(theme_id: int) -> bool:
    with get_conn() as conn:
        r = conn.execute("SELECT image_file FROM scene_themes WHERE id=?", (theme_id,)).fetchone()
        if not r:
            return False
        conn.execute("DELETE FROM scene_theme_active WHERE theme_id=?", (theme_id,))
        conn.execute("DELETE FROM scene_themes WHERE id=?", (theme_id,))
        f = r["image_file"]
    if f:
        try:
            (_theme_dir() / f).unlink()
        except OSError:
            pass
    return True


def image_bytes(theme_id: int) -> tuple[bytes, str] | None:
    with get_conn() as conn:
        r = conn.execute("SELECT image_file FROM scene_themes WHERE id=?", (theme_id,)).fetchone()
    if not r or not r["image_file"]:
        return None
    p = _theme_dir() / r["image_file"]
    if not p.exists():
        return None
    ext = p.suffix.lstrip(".").lower() or "png"
    mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
            "webp": "image/webp"}.get(ext, "image/png")
    return p.read_bytes(), mime
