"""AI 三维建模内核（R172）：把一句中文变成可渲染的参数化模型。

为什么不是「让模型直接吐 three.js 代码」
--------------------------------------
1. 不可控：同一个词两次生成两套 API 调用，页面一崩全白；
2. 不可改：用户说「腿再细一点」时，没法对一段任意 JS 做手术；
3. 不可存档：世界数据集要落库签名，必须是有 schema 的小 JSON，不是脚本。

所以 DSL 只表达**几何**，不表达程序：

    {
      "rev": 3, "name": "餐椅", "kind": "chair",
      "parts": [ {"t":"box","d":[0.44,0.05,0.44],"p":[0,0.44,0],"m":"wood"} ],
      "xf": {"s":[1,1,1],"ry":0,"t":[0,0,0]},
      "notes": "..."
    }

图元只有 6 种（box / cyl / cone / sph / torus / prism），材质 8 种枚举。
任何前端都能在 100 行内把这个 JSON 变成 mesh。

两级理解
--------
- **确定性编译器**（默认，永远可用）：构件词表 + 尺寸/颜色/材质/数量抽取，
  能覆盖「画一张 1.6 米长的餐桌」「做个红色的单人沙发，腿细一点」这类日常指令；
- `llm_compose()` 是留给本地 GGUF / 云端 provider 的钩子，返回同一份 DSL，
  再由 `normalize()` 校验；不合格就退回确定性编译器，不把坏 JSON 放给前端。

修订（revise）不改 parts，只改顶层 `xf` 与颜色/材质覆盖：
「高一点」= `xf.s[1] *= 1.15`。这样反复微调不会累积几何误差，也能一键复原。
"""
from __future__ import annotations

import math
import re

# ---------------------------------------------------------------- 材质与颜色

MATS = {
    "wood":    {"color": "#7a5230", "roughness": 0.78, "metalness": 0.02},
    "metal":   {"color": "#b9c0c8", "roughness": 0.34, "metalness": 0.86},
    "glass":   {"color": "#8fa7b8", "roughness": 0.10, "metalness": 0.00, "opacity": 0.42},
    "fabric":  {"color": "#6f7f96", "roughness": 0.94, "metalness": 0.00},
    "plastic": {"color": "#d8dde3", "roughness": 0.46, "metalness": 0.00},
    "stone":   {"color": "#9a9a96", "roughness": 0.88, "metalness": 0.00},
    "paint":   {"color": "#dfe3e8", "roughness": 0.30, "metalness": 0.10},
    "rubber":  {"color": "#14171b", "roughness": 0.98, "metalness": 0.00},
    "emit":    {"color": "#ffe6b8", "roughness": 0.40, "metalness": 0.00, "emissive": 0.9},
    # R192：树叶。没有这个材质，树冠只能借 fabric 的灰蓝或 wood 的棕色，
    # 建出来就是"棒棒糖插在木棍上"，一眼假。前端 MDL_MAT 必须同步加同名键。
    "leaf":    {"color": "#3f6b3c", "roughness": 0.92, "metalness": 0.00},
}

COLORS = {
    "红": "#b83227", "橙": "#d97a22", "黄": "#e3b21c", "绿": "#2f7a48", "青": "#1f8a86",
    "蓝": "#2f6bff", "紫": "#7a4fb5", "粉": "#cf5b8a", "白": "#e8e9ec", "灰": "#9aa3ad",
    "黑": "#23282e", "棕": "#7a4b25", "木": "#9c6b3a", "米": "#efe6d5", "银": "#c6ccd4",
    "金": "#c8a24a", "深蓝": "#1c3a6e", "墨绿": "#2b4a3c",
}

MAT_WORDS = [
    ("实木", "wood"), ("原木", "wood"), ("木头", "wood"), ("木质", "wood"), ("木", "wood"),
    ("不锈钢", "metal"), ("金属", "metal"), ("铝", "metal"), ("钢", "metal"), ("铁", "metal"),
    ("玻璃", "glass"), ("布", "fabric"), ("绒", "fabric"), ("棉", "fabric"), ("皮", "fabric"),
    ("塑料", "plastic"), ("亚克力", "plastic"), ("石", "stone"), ("大理石", "stone"),
    ("水泥", "stone"), ("混凝土", "stone"), ("橡胶", "rubber"),
]

NUM_CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


# ---------------------------------------------------------------- 图元构造

def B(w, h, d, x, y, z, m="wood", c=None):
    q = {"t": "box", "d": [r4(w), r4(h), r4(d)], "p": [r4(x), r4(y), r4(z)], "m": m}
    if c:
        q["c"] = c
    return q


def CY(r, h, x, y, z, m="wood", seg=18, c=None):
    q = {"t": "cyl", "d": [r4(r), r4(h), seg], "p": [r4(x), r4(y), r4(z)], "m": m}
    if c:
        q["c"] = c
    return q


def CO(r, h, x, y, z, m="wood", seg=18, c=None):
    q = {"t": "cone", "d": [r4(r), r4(h), seg], "p": [r4(x), r4(y), r4(z)], "m": m}
    if c:
        q["c"] = c
    return q


def SP(r, x, y, z, m="plastic", c=None):
    q = {"t": "sph", "d": [r4(r)], "p": [r4(x), r4(y), r4(z)], "m": m}
    if c:
        q["c"] = c
    return q


def TO(R, r, x, y, z, m="metal", rx=0, c=None):
    q = {"t": "torus", "d": [r4(R), r4(r)], "p": [r4(x), r4(y), r4(z)], "m": m, "rx": rx4(rx)}
    if c:
        q["c"] = c
    return q


def PR(pts, h, x, y, z, m="stone", ry=0.0, c=None):
    q = {"t": "prism", "d": {"pts": pts, "h": r4(h)}, "p": [r4(x), r4(y), r4(z)], "m": m}
    if ry:
        q["ry"] = r4(ry)
    if c:
        q["c"] = c
    return q


def r4(v):
    return round(float(v), 4)


def rx4(v):
    return round(float(v), 4)


def _hidden(parts):
    """同材质合并时的遮挡件不做，这里只留一个占位说明。"""
    return parts


# ---------------------------------------------------------------- 构件目录
# 每个构件：build(P) -> parts；P 里保证有 h/w/d/mat/color。

def _legs(w, d, h, r, m="wood", inset=0.06, square=True):
    out = []
    x = max(0.02, w / 2 - inset)
    z = max(0.02, d / 2 - inset)
    for sx in (-1, 1):
        for sz in (-1, 1):
            if square:
                out.append(B(r * 2, h, r * 2, sx * x, h / 2, sz * z, m))
            else:
                out.append(CY(r, h, sx * x, h / 2, sz * z, m, 12))
    return out


def b_plate(P):
    """板类加工件（铝板 / 钢板 / 底板 / 法兰板）：一块板 + 孔位。

    孔不是真挖洞——three.js 前端没有 CSG，这里用**深色圆柱**标出孔位并在 notes 里写明
    「N × φD」，让人看得出来这是要上 CNC/钻床的件，而不是一块实心板。
    """
    w, d, m = P["w"], P["d"], P["mat"]
    t = max(0.002, P.get("t") or min(0.02, max(0.004, min(w, d) * 0.02)))
    out = [B(w, t, d, 0, t / 2, 0, m)]                 # 板坐在地面上，不悬空
    holes = int(P.get("holes") or 0)
    if holes > 0:
        hd = max(0.0015, min(w, d) * 0.05)             # 孔径：按板面短边 5%
        inset = max(hd * 2.2, min(w, d) * 0.08)
        xs = [-w / 2 + inset, w / 2 - inset]
        zs = [-d / 2 + inset, d / 2 - inset]
        up = holes >= 4
        for x in xs:
            for z in (zs if up else zs[:1]):
                # 没有 CSG 挖不出真洞，就在**板顶面**贴一枚深色薄圆盘当孔口，
                # 外面再压一圈金属细环当倒角——立一圈凸出板面的圆柱会被看成螺栓，那是另一种件。
                out.append(CY(hd * 1.22, 0.0005, x, t + 0.0003, z, "metal", 20))
                out.append(CY(hd, 0.0008, x, t + 0.0004, z, "rubber", 20))
        P["hole_d"] = hd
    return out


def b_frame(P):
    """铝型材框架：4 根立柱 + 上下各一圈横梁（截面按尺寸自适应，默认 20–40 mm 型材）。"""
    w, d, h, m = P["w"], P["d"], P["h"], P["mat"]
    prof = P.get("prof") or min(0.04, max(0.02, min(w, d) * 0.05))
    g = prof / 2
    out = []
    for sx in (-1, 1):
        for sz in (-1, 1):
            out.append(B(prof, h, prof, sx * (w / 2 - g), h / 2, sz * (d / 2 - g), m))
    for y in (g, h - g):                               # 上下横框：四边各一根，长度扣掉转角
        out.append(B(w - prof * 2, prof, prof, 0, y, -d / 2 + g, m))
        out.append(B(w - prof * 2, prof, prof, 0, y, d / 2 - g, m))
        out.append(B(prof, prof, d - prof * 2, -w / 2 + g, y, 0, m))
        out.append(B(prof, prof, d - prof * 2, w / 2 - g, y, 0, m))
    for frac in (P.get("shelves") or []):              # 中间层板（按层数均分高度）
        out.append(B(w - prof * 2, 0.008, d - prof * 2, 0, h * frac, 0, m))
    P["prof"] = prof
    return out


def b_table(P):
    h, w, d, m = P["h"], P["w"], P["d"], P["mat"]
    t = max(0.03, h * 0.055)
    out = [B(w, t, d, 0, h - t / 2, 0, m), B(w * 0.94, t * 0.6, d * 0.9, 0, h - t * 1.5, 0, m)]
    out += _legs(w, d, h - t, max(0.018, w * 0.026), m, inset=max(0.05, w * 0.05))
    return out


def b_desk(P):
    p = b_table(P)
    h, w, d, m = P["h"], P["w"], P["d"], P["mat"]
    p.append(B(w * 0.42, h * 0.30, d * 0.82, w * 0.24, h - h * 0.18, 0, m))   # 抽屉柜
    p.append(B(w * 0.40, 0.02, 0.01, w * 0.24, h - h * 0.22, d * 0.42, "metal"))
    return p


def b_chair(P):
    h = P["h"]; w = P.get("w", 0.46); d = P.get("d", 0.48); m = P["mat"]
    sh = h * 0.52
    th = max(0.03, h * 0.045)
    out = [B(w, th, d, 0, sh, 0, m)]
    # 靠背：两根立柱 + 两根横档 + 一块板
    bh = max(h * 0.30, h - sh)          # 椅背从座面一直到标称高度
    out.append(B(w, bh * 0.62, th * 0.9, 0, sh + bh * 0.50, -d / 2 + th * 0.6, m))
    for sx in (-1, 1):
        out.append(B(th * 1.6, bh, th * 1.6, sx * (w / 2 - th), sh + bh / 2, -d / 2 + th * 0.7, m))
    out += _legs(w, d, sh - th, max(0.014, w * 0.032), m, inset=max(0.035, w * 0.07))
    return out


def b_stool(P):
    h = P["h"]; r = P.get("r", 0.17); m = P["mat"]
    out = [CY(r, h * 0.06, 0, h - h * 0.03, 0, m, 24)]
    for i in range(3 if P.get("legs", 4) == 3 else 4):
        a = math.pi * 2 * i / (3 if P.get("legs", 4) == 3 else 4) + math.pi / 4
        out.append(CY(h * 0.022, h * 0.94, math.cos(a) * r * 0.72, h * 0.47,
                      math.sin(a) * r * 0.72, m, 10))
    out.append(TO(r * 0.62, h * 0.012, 0, h * 0.30, 0, m))
    return out


def b_sofa(P):
    h = P["h"]; w = P["w"]; d = P["d"]; m = P["mat"]
    seat = h * 0.44
    out = [B(w, seat * 0.55, d, 0, seat * 0.72, 0, m),
           B(w * 0.96, h * 0.50, d * 0.30, 0, h * 0.72, -d * 0.33, m),   # 靠背
           B(w * 0.04 + 0.08, h * 0.42, d * 0.94, w / 2 - 0.05, h * 0.60, 0, m),
           B(w * 0.04 + 0.08, h * 0.42, d * 0.94, -w / 2 + 0.05, h * 0.60, 0, m)]
    n = 3 if w > 1.6 else 2
    for i in range(n):
        cw = w * 0.94 / n
        out.append(B(cw * 0.9, 0.10, d * 0.72, -w * 0.47 + cw * (i + 0.5), seat * 0.92,
                     d * 0.06, m))
    out += _legs(w * 0.9, d * 0.8, seat * 0.30, 0.022, "metal", inset=0.06)
    return out


def b_bed(P):
    h = P["h"]; w = P["w"]; d = P["d"]; m = P["mat"]
    ladder = h * 0.28
    out = [B(w, ladder, d, 0, ladder / 2, 0, m),
           B(w * 1.02, h * 0.95, d * 0.05, 0, h * 0.48, -d / 2, m),      # 床头板
           B(w * 0.94, h * 0.16, d * 0.94, 0, ladder + h * 0.08, 0, "fabric"),  # 床垫
           B(w * 0.90, h * 0.05, d * 0.72, 0, ladder + h * 0.18, d * 0.10, "fabric")]
    pw = w * 0.34
    for sx in (-1, 1):
        out.append(B(pw, h * 0.09, d * 0.16, sx * w * 0.22, ladder + h * 0.22, -d * 0.30, "fabric"))
    return out


def b_cabinet(P):
    h = P["h"]; w = P["w"]; d = P["d"]; m = P["mat"]
    t = max(0.02, w * 0.03)
    out = [B(w, h, d, 0, h / 2, 0, m)]
    for sx in (-1, 1):
        out.append(B(w * 0.44, h * 0.88, t, sx * w * 0.23, h * 0.53, d / 2, m))
        out.append(CY(0.012, 0.16, sx * w * 0.06, h * 0.55, d / 2 + 0.02, "metal", 10))
    return out


def b_shelf(P):
    h = P["h"]; w = P["w"]; d = P["d"]; m = P["mat"]
    n = P.get("shelves", 5)
    t = 0.028
    out = [B(t, h, d, -w / 2 + t / 2, h / 2, 0, m), B(t, h, d, w / 2 - t / 2, h / 2, 0, m),
           B(w, h, t * 0.6, 0, h / 2, -d / 2 + t * 0.3, m)]
    for i in range(n):
        y = h * (i + 0.5) / n
        out.append(B(w - t * 2, t, d, 0, y, 0, m))
        # 书：三束不同高度的色块，让书架不空
        for k in range(3):
            bw = (w - t * 2) / 3.6
            bx = -w * 0.30 + k * (bw + 0.02)
            bh = h / n * (0.52 + 0.16 * ((i * 3 + k) % 3))
            out.append(B(bw, bh, d * 0.62, bx, y + t / 2 + bh / 2, 0,
                         "fabric", ["#8d5b3f", "#42607f", "#7d6b4f"][k]))
    return out


def b_lamp(P):
    h = P["h"]; r = P.get("r", 0.12); m = P["mat"]
    out = [CY(r * 0.9, h * 0.05, 0, h * 0.025, 0, m, 24),
           CY(r * 0.10, h * 0.68, 0, h * 0.38, 0, "metal", 12),
           CO(r * 1.15, h * 0.30, 0, h * 0.82, 0, "fabric", 24),
           SP(r * 0.30, 0, h * 0.74, 0, "emit")]
    return out


def b_floorlamp(P):
    h = P["h"]; r = P.get("r", 0.20)
    return [CY(r * 0.9, h * 0.02, 0, h * 0.01, 0, "metal", 24),
            CY(r * 0.06, h * 0.72, 0, h * 0.38, 0, "metal", 12),
            CO(r, h * 0.28, 0, h * 0.86, 0, "fabric", 24),
            SP(r * 0.28, 0, h * 0.80, 0, "emit")]


def b_vase(P):
    h = P["h"]; r = P.get("r", 0.10); m = P["mat"]
    pts = []
    prof = [(0.0, 0.0), (0.55, 0.0), (0.75, 0.10), (1.0, 0.32), (0.82, 0.55),
            (0.55, 0.78), (0.62, 0.94), (0.70, 1.0)]
    for i, (rr, yy) in enumerate(prof):
        pts.append([r * rr, 0 if i == 0 else yy * h])
    return [CY(r * 0.55, 0.02, 0, 0.01, 0, m, 20),
            {"t": "lathe", "d": {"pts": [[round(x, 4), round(y, 4)] for x, y in pts]},
             "p": [0, 0, 0], "m": m}]


def b_cup(P):
    h = P["h"]; r = P.get("r", 0.04); m = P["mat"]
    return [{"t": "lathe", "m": m, "p": [0, 0, 0],
             "d": {"pts": [[0, 0], [r, 0], [r, h * 0.92], [r * 0.96, h],
                            [r * 0.86, h], [r * 0.86, h * 0.10], [0, h * 0.10]]}},
            TO(r * 0.42, r * 0.10, r * 1.02, h * 0.55, 0, m)]


def b_stairs(P):
    h = P["h"]; w = P["w"]; d = P["d"]; n = P.get("steps", 8); m = P["mat"]
    out = []
    rh = h / n
    rd = d / n
    for i in range(n):
        out.append(B(w, rh * (i + 1), rd, 0, rh * (i + 1) / 2, -d / 2 + rd * (i + 0.5), m))
    return out


def b_arch(P):
    h = P["h"]; w = P["w"]; d = P["d"]; m = P["mat"]
    t = w * 0.14
    out = [B(t, h * 0.62, d, -w / 2 + t / 2, h * 0.31, 0, m),
           B(t, h * 0.62, d, w / 2 - t / 2, h * 0.31, 0, m),
           B(w, t, d, 0, h * 0.62 + t / 2, 0, m)]
    seg = 9
    for i in range(seg):
        a0 = math.pi * i / seg
        a1 = math.pi * (i + 1) / seg
        am = (a0 + a1) / 2
        x0 = math.cos(a0) * (w / 2 - t / 2)
        x1 = math.cos(a1) * (w / 2 - t / 2)
        y0 = math.sin(a0) * (h * 0.38)
        y1 = math.sin(a1) * (h * 0.38)
        cx, cy = (x0 + x1) / 2, h * 0.62 + (y0 + y1) / 2
        len_ = math.hypot(x1 - x0, y1 - y0) or 0.01
        out.append({"t": "box", "d": [round(len_ * 1.06, 4), round(t, 4), round(d, 4)],
                    "p": [round(cx, 4), round(cy, 4), 0], "m": m,
                    "rz": round(am - math.pi / 2, 4)})
    return out


def b_railing(P):
    h = P["h"]; w = P["w"]; m = P.get("mat", "metal")
    out = [B(w, 0.05, 0.05, 0, h, 0, m), B(w, 0.03, 0.03, 0, h * 0.55, 0, m)]
    n = max(2, int(w / 0.14))
    for i in range(n + 1):
        x = -w / 2 + w * i / n
        out.append(CY(0.011, h, x, h / 2, 0, m, 8))
    for sx in (-1, 1):
        out.append(B(0.06, h * 1.04, 0.06, sx * w / 2, h * 0.52, 0, m))
    return out


def b_house(P):
    h = P["h"]; w = P["w"]; d = P["d"]; m = P["mat"]
    wall = min(1.0, h / 6.0) * 0.7 + 0.3
    body_h = h * 0.66
    out = [B(w, body_h, d, 0, body_h / 2, 0, "stone", P.get("color")),
           B(w * 0.16, body_h * 0.62, 0.04, 0, body_h * 0.31, d / 2, "wood"),   # 门
           B(w * 0.20, body_h * 0.24, 0.04, -w * 0.30, body_h * 0.62, d / 2, "glass"),
           B(w * 0.20, body_h * 0.24, 0.04, w * 0.30, body_h * 0.62, d / 2, "glass")]
    roof_h = h - body_h
    # 人字屋顶：两块斜板
    half = d / 2
    slope = math.atan2(roof_h, half)
    plate = math.hypot(roof_h, half)
    for sz in (-1, 1):
        out.append({"t": "box", "d": [round(w * 1.06, 4), 0.05, round(plate * 1.02, 4)],
                    "p": [0, round(body_h + roof_h / 2, 4), round(sz * half / 2, 4)],
                    "m": "wood", "rx": round(sz * slope, 4)})
    for sx in (-1, 1):
        out.append(PR([[-half, 0], [half, 0], [0, roof_h]], 0.03,
                      sx * w / 2 * 1.03, body_h, 0, "stone", math.pi / 2))
    return out, wall


def b_tower(P):
    h = P["h"]; w = P["w"]; m = P.get("mat", "stone")
    out = []
    seg = 6
    for i in range(seg):
        t = i / seg
        ww = w * (1.0 - 0.55 * t)
        out.append(B(ww, h / seg, ww, 0, h * (t + 0.5 / seg), 0, m))
    out.append(CO(w * 0.34, h * 0.10, 0, h * 1.04, 0, "metal", 6))
    return out


def b_robot(P):
    """人形机器人：躯干 + 肩板 + 球头 + 双臂（肩/上臂/肘/前臂/手）+ 双腿（大腿/膝/小腿/脚）。

    R172 那版的问题都在这儿修掉了：
    - 肩板 0.90s 宽，是躯干的 2.1 倍，看着像挂衣架 → 收到 0.58s，宽度只比躯干多一个肩膀；
    - 上臂在 x=0.30s、前臂在 x=0.34s，两段对不齐，侧面看有 4 cm 台阶 → 统一 0.27s；
    - 上臂顶 1.26s 接不到肩 1.34s、前臂底 0.43s 接不上手，全是断开的悬空段 → 补肩/肘/膝三个球，
      并把每段的中心与长度按「上段的底 = 下段的顶」重排；
    - 球头半径 0.15s 中心 1.60s，顶到 1.75s，比标称 1.70s 高出去 5 cm → 中心 1.545s、半径 0.145s。
    """
    h = P["h"]; s = h / 1.7
    m = P.get("mat", "metal")
    out = [B(0.40 * s, 0.52 * s, 0.25 * s, 0, 1.10 * s, 0, m),                 # 躯干
           B(0.58 * s, 0.09 * s, 0.24 * s, 0, 1.35 * s, 0, m),                 # 肩板
           SP(0.145 * s, 0, 1.545 * s, 0, "plastic"),                          # 头
           B(0.20 * s, 0.05 * s, 0.02 * s, 0, 1.56 * s, 0.137 * s, "emit"),    # 眼带
           CY(0.05 * s, 0.10 * s, 0, 1.42 * s, 0, m)]                          # 颈
    for sx in (-1, 1):
        x = sx * 0.27 * s
        out += [SP(0.062 * s, x, 1.31 * s, 0, m),                              # 肩关节
                CY(0.048 * s, 0.42 * s, x, 1.12 * s, 0, m),                    # 上臂
                SP(0.052 * s, x, 0.90 * s, 0, m),                              # 肘
                CY(0.042 * s, 0.40 * s, x, 0.68 * s, 0, m),                    # 前臂
                SP(0.058 * s, x, 0.46 * s, 0, "plastic"),                      # 手
                CY(0.068 * s, 0.42 * s, sx * 0.115 * s, 0.63 * s, 0, m),       # 大腿
                SP(0.072 * s, sx * 0.115 * s, 0.42 * s, 0, m),                 # 膝
                CY(0.055 * s, 0.40 * s, sx * 0.115 * s, 0.21 * s, 0, m),       # 小腿
                B(0.15 * s, 0.06 * s, 0.25 * s, sx * 0.115 * s, 0.03 * s, 0.035 * s, "rubber")]
    return out


def b_car(P):
    h = P["h"]; w = P.get("w", 1.86); d = P.get("d", 4.6); m = "paint"
    c = P.get("color") or "#c8ccd2"
    out = [B(w, h * 0.42, d, 0, h * 0.38, 0, m, c),
           B(w * 0.92, h * 0.30, d * 0.50, 0, h * 0.68, -d * 0.04, m, c),
           B(w * 0.86, h * 0.22, d * 0.40, 0, h * 0.66, -d * 0.05, "glass"),
           B(w * 0.98, h * 0.08, d * 0.10, 0, h * 0.30, -d * 0.50, "paint", c),
           B(w * 0.98, h * 0.08, d * 0.10, 0, h * 0.32, d * 0.50, "paint", c)]
    for sx in (-1, 1):
        for sz in (-1, 1):
            out.append(CY(0.33, 0.22, sx * (w / 2 - 0.10), 0.33, sz * d * 0.32, "rubber", 20))
    return out


def b_planter(P):
    h = P["h"]; r = P.get("r", 0.26); m = P.get("mat", "stone")
    out = [CY(r, h, 0, h / 2, 0, m, 24),
           CY(r * 0.88, 0.06, 0, h - 0.03, 0, "wood", 24),
           CY(0.03, h * 0.55, 0, h + h * 0.27, 0, "wood", 8)]
    for i in range(5):
        a = math.pi * 2 * i / 5
        out.append(SP(r * 0.28, math.cos(a) * r * 0.5, h + h * 0.62, math.sin(a) * r * 0.5, "wood"))
    return out


def b_bench(P):
    h = P["h"]; w = P["w"]; m = P.get("mat", "wood")
    out = [B(w, 0.05, 0.44, 0, h * 0.52, 0, m), B(w, 0.05, 0.14, 0, h * 0.86, -0.18, m)]
    for sx in (-1, 1):
        out.append(B(0.05, h * 0.52, 0.40, sx * w * 0.40, h * 0.26, 0, "metal"))
        out.append(B(0.05, h * 0.34, 0.05, sx * w * 0.40, h * 0.70, -0.18, "metal"))
    return out


def b_streetlamp(P):
    h = P["h"]; m = "metal"
    out = [CY(0.09, h * 0.06, 0, h * 0.03, 0, m, 16),
           CY(0.055, h * 0.94, 0, h * 0.5, 0, m, 12),
           B(0.06, 0.06, 0.72, 0, h * 0.96, 0.30, m),
           B(0.34, 0.10, 0.44, 0, h * 0.92, 0.62, m),
           {"t": "box", "d": [0.30, 0.03, 0.40], "p": [0, round(h * 0.865, 4), 0.62],
            "m": "emit"}]
    return out


def b_fountain(P):
    h = P["h"]; r = P.get("r", 1.2); m = "stone"
    out = [CY(r, h * 0.28, 0, h * 0.14, 0, m, 32),
           CY(r * 0.84, 0.04, 0, h * 0.26, 0, "glass", 32),
           CY(r * 0.14, h * 0.34, 0, h * 0.48, 0, m, 16),
           CY(r * 0.42, 0.06, 0, h * 0.66, 0, m, 24),
           CY(0.05, h * 0.28, 0, h * 0.80, 0, "glass", 12),
           SP(0.10, 0, h * 0.96, 0, "glass")]
    return out


def b_tree(P):
    """树：树干三段 + 分枝 + 冠层。

    为什么要"叠层"而不是一个球：只画一个球，远处看就是棒棒糖；
    真实树冠是下宽上窄、层与层重叠的。针叶（松/柏/杉）用锥叠，阔叶用球叠。
    冠层用 leaf 材质（R192 新增），借 fabric/wood 会变成灰蓝或棕色。
    """
    h = float(P.get("h", 5.0))
    tr = float(P.get("r") or max(0.10, min(0.40, h * 0.038)))
    conifer = bool(P.get("conifer"))
    col = P.get("leaf_color") or None
    trunk_h = h * (0.55 if conifer else 0.42)
    out = [CY(tr * 1.45, trunk_h * 0.28, 0, trunk_h * 0.14, 0, "wood", 14),
           CY(tr * 1.10, trunk_h * 0.40, 0, trunk_h * 0.50, 0, "wood", 14),
           CY(tr * 0.88, trunk_h * 0.34, 0, trunk_h * 0.84, 0, "wood", 14)]
    if conifer:
        # 针叶：4 层锥。顶层锥尖要正好落在 h 上（不然用户说 8 米、量出来 8.22），
        # 所以顶部锥心按 h - 层高/2 反算，而不是按比例估。
        n = 4
        ph = h * 0.30
        y0 = trunk_h * 0.70
        y1 = h - ph / 2.0
        for i in range(n):
            f = i / float(n - 1)
            base_r = h * (0.24 - 0.13 * f)
            out.append(CO(max(0.06, base_r), ph, 0, y0 + (y1 - y0) * f, 0, "leaf", 14, col))
    else:
        # 阔叶：三根斜上分枝 + 三层球冠。顶层球心 = h - 半径，球顶正好触到 h。
        for i in range(3):
            a = i * 2 * math.pi / 3 + 0.5
            out.append(CY(tr * 0.52, h * 0.20, math.cos(a) * h * 0.07,
                          trunk_h * 0.98, math.sin(a) * h * 0.07, "wood", 10))
        # 冠层：一个核心球 + 一圈绕轴线错位的小球 + 顶球。
        # 为什么不是 3~4 个大球叠加：半径接近、球心也近，融合后就是一个光滑蛋形
        # （用户的原话是"棒棒糖"）。行道树那种"云团"轮廓，是很多小球错位咬出来的。
        core_r = h * 0.26
        ycore = h * 0.58
        out.append(SP(core_r, 0, ycore, 0, "leaf", col))
        n = 10
        rads = (0.17, 0.15, 0.14)
        bands = (-0.10, 0.06, 0.16)
        for i in range(n):
            a = i * 2 * math.pi / n + 0.35
            rad = rads[i % 3]
            out.append(SP(h * rad,
                         math.cos(a) * h * 0.22,
                         ycore + h * bands[i % 3],
                         math.sin(a) * h * 0.22, "leaf", col))
        # 顶球：球心取 h - 半径，球顶正好触 h（量树高才是用户说的那个数）
        rt = h * 0.12
        out.append(SP(rt, 0, h - rt, 0, "leaf", col))
    return out


def b_tent(P):
    h = P["h"]; w = P["w"]; d = P["d"]; m = P.get("mat", "fabric")
    return [PR([[-d / 2, 0], [d / 2, 0], [0, h]], w, 0, 0, 0, m),
            B(0.04, h * 0.6, 0.04, -w / 2, h * 0.1, -d / 2, "metal"),
            B(0.04, h * 0.6, 0.04, w / 2, h * 0.1, -d / 2, "metal")]


def b_billboard(P):
    h = P["h"]; w = P["w"]; m = "metal"
    out = [CY(0.07, h * 0.86, -w * 0.30, h * 0.43, 0, m, 12),
           CY(0.07, h * 0.86, w * 0.30, h * 0.43, 0, m, 12),
           B(w, h * 0.40, 0.10, 0, h * 0.72, 0, "plastic"),
           B(w * 0.94, h * 0.34, 0.02, 0, h * 0.72, 0.07, "paint", P.get("color") or "#2f6bff")]
    return out


CATALOG = {
    "plate":   {"names": ["铝板", "钢板", "法兰板", "底板", "垫板", "盖板", "平板", "安装板"],
                "build": b_plate, "d": {"w": 0.60, "d": 0.40, "t": 0.008}, "mat": "metal"},
    "frame":   {"names": ["铝型材框架", "型材框架", "铝型材", "龙门架", "框架", "机架", "支架", "架子"],
                "build": b_frame, "d": {"w": 0.60, "d": 0.40, "h": 1.20}, "mat": "metal"},
    "table":   {"names": ["餐桌", "饭桌", "茶几", "咖啡桌", "圆桌", "方桌", "长桌", "矮桌",
                         "边几", "角几", "桌子", "桌"], "build": b_table,
                "d": {"h": 0.75, "w": 1.20, "d": 0.70}, "mat": "wood"},
    "desk":    {"names": ["办公桌", "电脑桌", "书桌", "写字台", "工作台"], "build": b_desk,
                "d": {"h": 0.75, "w": 1.40, "d": 0.70}, "mat": "wood"},
    "chair":   {"names": ["餐椅", "椅子", "靠背椅", "椅"], "build": b_chair,
                "d": {"h": 0.90, "w": 0.46, "d": 0.48}, "mat": "wood"},
    "stool":   {"names": ["圆凳", "板凳", "凳子", "凳"], "build": b_stool,
                "d": {"h": 0.45, "r": 0.17}, "mat": "wood"},
    "sofa":    {"names": ["沙发", "三人沙发", "长沙发"], "build": b_sofa,
                "d": {"h": 0.85, "w": 2.00, "d": 0.90}, "mat": "fabric"},
    "bed":     {"names": ["双人床", "单人床", "床"], "build": b_bed,
                "d": {"h": 0.60, "w": 1.50, "d": 2.00}, "mat": "wood"},
    "cabinet": {"names": ["衣柜", "储物柜", "柜子", "柜"], "build": b_cabinet,
                "d": {"h": 1.80, "w": 0.90, "d": 0.50}, "mat": "wood"},
    "shelf":   {"names": ["书架", "书柜", "置物架", "货架"], "build": b_shelf,
                "d": {"h": 2.00, "w": 0.90, "d": 0.32}, "mat": "wood"},
    "lamp":    {"names": ["台灯", "桌面灯", "灯"], "build": b_lamp,
                "d": {"h": 0.55, "r": 0.12}, "mat": "metal"},
    "floorlamp": {"names": ["落地灯", "立灯"], "build": b_floorlamp,
                  "d": {"h": 1.65, "r": 0.22}, "mat": "metal"},
    "vase":    {"names": ["花瓶", "花樽"], "build": b_vase,
                "d": {"h": 0.35, "r": 0.10}, "mat": "plastic"},
    "cup":     {"names": ["水杯", "杯子", "杯"], "build": b_cup,
                "d": {"h": 0.11, "r": 0.04}, "mat": "plastic"},
    "stairs":  {"names": ["楼梯", "台阶", "踏步"], "build": b_stairs,
                "d": {"h": 1.50, "w": 1.20, "d": 2.40, "steps": 8}, "mat": "stone"},
    "arch":    {"names": ["拱门", "牌坊", "门洞"], "build": b_arch,
                "d": {"h": 3.00, "w": 2.20, "d": 0.35}, "mat": "stone"},
    "railing": {"names": ["栏杆", "护栏", "扶手"], "build": b_railing,
                "d": {"h": 1.05, "w": 2.00}, "mat": "metal"},
    "house":   {"names": ["小房子", "别墅", "房子", "小屋", "住宅", "屋"], "build": b_house,
                "d": {"h": 5.00, "w": 7.00, "d": 8.00}, "mat": "stone"},
    "tower":   {"names": ["塔楼", "高塔", "塔"], "build": b_tower,
                "d": {"h": 30.0, "w": 8.00}, "mat": "stone"},
    "robot":   {"names": ["机器人", "机甲", "人形机器人"], "build": b_robot,
                "d": {"h": 1.70}, "mat": "metal"},
    "car":     {"names": ["小汽车", "汽车", "轿车", "车"], "build": b_car,
                "d": {"h": 1.45, "w": 1.86, "d": 4.60}, "mat": "paint"},
    "planter": {"names": ["花盆", "花池", "种植箱"], "build": b_planter,
                "d": {"h": 0.60, "r": 0.26}, "mat": "stone"},
    "bench":   {"names": ["长椅", "公园椅", "条凳"], "build": b_bench,
                "d": {"h": 0.85, "w": 1.80}, "mat": "wood"},
    "streetlamp": {"names": ["路灯", "街灯"], "build": b_streetlamp,
                   "d": {"h": 8.00}, "mat": "metal"},
    "fountain": {"names": ["喷泉", "水池"], "build": b_fountain,
                 "d": {"h": 1.20, "r": 1.20}, "mat": "stone"},
    "tent":    {"names": ["帐篷", "天幕"], "build": b_tent,
                "d": {"h": 2.00, "w": 2.20, "d": 2.60}, "mat": "fabric"},
    "billboard": {"names": ["广告牌", "指示牌", "招牌"], "build": b_billboard,
                  "d": {"h": 4.00, "w": 3.00}, "mat": "metal"},
    # R192：树。名字按长度排序匹配，所以「行道树」「香樟」不会被「树」抢先。
    "tree":    {"names": ["行道树", "香樟", "梧桐", "银杏", "松树", "柏树", "杉树",
                         "树木", "大树", "小树", "树"],
                "build": b_tree, "d": {"h": 6.00, "r": 0.22}, "mat": "wood"},
}

# 最长优先匹配，避免「沙发」被「发」类词抢先、也避免「餐桌」匹配成「桌」后丢掉 w/d 默认
_NAMES = sorted(
    [(n, k) for k, v in CATALOG.items() for n in v["names"]],
    key=lambda kv: -len(kv[0]),
)

CN_LABEL = {
    "plate": "板件", "frame": "型材框架",
    "table": "餐桌", "desk": "办公桌", "chair": "椅子", "stool": "圆凳", "sofa": "沙发",
    "bed": "床", "cabinet": "柜子", "shelf": "书架", "lamp": "台灯", "floorlamp": "落地灯",
    "vase": "花瓶", "cup": "杯子", "stairs": "楼梯", "arch": "拱门", "railing": "栏杆",
    "house": "房子", "tower": "塔楼", "robot": "机器人", "car": "小车", "planter": "花盆",
    "bench": "长椅", "streetlamp": "路灯", "fountain": "喷泉", "tent": "帐篷",
    "billboard": "广告牌", "tree": "树",
}


# ---------------------------------------------------------------- 尺寸与语义抽取

_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(毫米|厘米|公分|米|mm|cm|m|公里|km)", re.I)
# R189：不带单位的乘法串（600×400×10 / 60x40）
_MUL_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[×xX*]\s*(\d+(?:\.\d+)?)(?:\s*[×xX*]\s*(\d+(?:\.\d+)?))?")
_DIM = {"高": "h", "高度": "h", "宽": "w", "宽度": "w", "长": "d", "长度": "d",
        "深": "d", "深度": "d", "直径": "r", "半径": "r"}


def _to_m(v, unit):
    u = unit.lower()
    if u in ("毫米", "mm"):
        return v / 1000.0
    if u in ("厘米", "公分", "cm"):
        return v / 100.0
    if u in ("公里", "km"):
        return v * 1000.0
    return v


def parse_sizes(text):
    """抽出 {h/w/d/r: 米}。带前置维度词的优先绑到该维度，剩下的按构件默认序补。

    R189：补一条「不带单位的乘法串」（`600×400×10`）——家具的米制尺寸都远小于 20，
    所以这种串里**任一数 > 20 就整体按毫米**；不这么判，一块 600×400 的铝板会变成 600 米。
    """
    out = {}
    spare = []
    taken = []

    def _free(a, b):
        return all(b <= x or a >= y for x, y in taken)

    for m in _SIZE_RE.finditer(text):
        v = _to_m(float(m.group(1)), m.group(2))
        head = text[max(0, m.start() - 4):m.start()]
        tail = text[m.end():m.end() + 2]
        key = None
        for word in ("高度", "宽度", "长度", "深度", "直径", "半径", "高", "宽", "长", "深"):
            if head.endswith(word) or tail.startswith(word):
                key = _DIM[word]
                break
        if key:
            if key in ("直径",) or key == "r":
                out["r"] = v / 2.0 if head.endswith("直径") else v
            else:
                out[key] = v
        else:
            spare.append(v)
        taken.append((m.start(), m.end()))

    for m in _MUL_RE.finditer(text):
        if not _free(m.start(), m.end()):
            continue                                   # 被带单位的那段盖住了，别算两遍
        vals = [float(m.group(i)) for i in (1, 2, 3) if m.group(i)]
        k = 0.001 if any(v > 20 for v in vals) else 1.0
        spare += [round(v * k, 4) for v in vals]
        taken.append((m.start(), m.end()))
    return out, spare


def parse_color(text):
    # 长词优先：「深蓝」不能先被「蓝」吃掉
    for w in sorted(COLORS, key=lambda x: -len(x)):
        if w + "色" in text or w in text:
            if w == "木" and "木" not in text:
                continue
            return COLORS[w], w
    return None, None


def parse_mat(text):
    for w, m in MAT_WORDS:
        if w in text:
            return m, w
    return None, None


def parse_count(text):
    m = re.search(r"(\d+)\s*(个|张|把|只|台|座|盏|根|排)", text)
    if m:
        return max(1, min(12, int(m.group(1))))
    for cn, n in NUM_CN.items():
        if cn + "个" in text or cn + "张" in text or cn + "把" in text or cn + "排" in text:
            return n
    return 1


def detect_kind(text):
    for name, kind in _NAMES:
        if name in text:
            return kind, name
    return None, None


# ---------------------------------------------------------------- 组装


# 程度词：说「超大」不该让模型自己猜米数，直接在默认尺寸上乘
_DEG = [("超大", 1.45), ("巨大", 1.45), ("特大", 1.40), ("大号", 1.30), ("大型", 1.30),
        ("迷你", 0.62), ("小巧", 0.70), ("小号", 0.72), ("小型", 0.72), ("微型", 0.55)]
_LOW = [("低矮", 0.72), ("矮", 0.74), ("低", 0.80)]


def parse_degree(text):
    """{整体倍数, 高度倍数}：没说的维度返回 1.0。"""
    k_all = 1.0
    for w, k in _DEG:
        if w in text:
            k_all = k
            break
    k_h = 1.0
    for w, k in _LOW:
        if w in text:
            k_h = k
            break
    return k_all, k_h


_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "八": 8}


def parse_holes(text):
    """孔数：四角各一个 / 4 个孔 / 六个孔。没提孔就 0——不能默认给孔，那是编出来的工艺。"""
    if "孔" not in text and "螺孔" not in text and "螺丝" not in text:
        return 0
    if "四角" in text or "四个" in text or "4 个" in text or "4个" in text:
        return 4
    m = re.search(r"(\d+)\s*个\s*(?:孔|螺)", text)
    if m:
        return max(1, min(12, int(m.group(1))))
    for cn, n in _CN_NUM.items():
        if cn + "个" in text:
            return n
    return 4 if "孔" in text else 0


def _params(kind, text):
    spec = CATALOG[kind]
    P = dict(spec["d"])
    P["mat"] = spec["mat"]
    sized, spare = parse_sizes(text)
    for k, v in sized.items():
        if k == "r":
            P["r"] = v
        elif k in P:
            P[k] = v
        else:
            P[k] = v
    if spare:
        # 没带维度词的数值：按该构件的「主尺寸」一次填一个。
        # R189：加工件的书写习惯是「长×宽×厚 / 长×宽×高」，家具是「高→宽→长」，两套不能混用，
        # 否则 600×400×10 的板会立起来、800×600×1200 的框架会把 1200 当成进深。
        if "t" in P:
            keys = ("w", "d", "t")
        elif kind == "frame":
            keys = ("w", "d", "h")
        else:
            keys = ("h", "w", "d", "r")
        order = [k for k in keys if k in P and k not in sized]
        for v in spare:
            if not order:
                break
            P[order.pop(0)] = v
    cm, cword = parse_color(text)
    mm, mword = parse_mat(text)
    if mm:
        P["mat"] = mm
    if cm:
        P["color"] = cm
    if kind == "plate":
        P["holes"] = parse_holes(text)
    P["count"] = parse_count(text)
    # 程度词：只压没被显式写数字的维度
    k_all, k_h = parse_degree(text)
    if k_all != 1.0 or k_h != 1.0:
        for key in ("w", "d"):
            if key in P and key not in sized:
                P[key] = round(P[key] * k_all, 3)
        if "h" in P and "h" not in sized:
            P["h"] = round(P["h"] * k_all * k_h, 3)
        if "r" in P and "r" not in sized:
            P["r"] = round(P["r"] * max(0.6, k_all ** 0.6), 3)
    # 沙发人数是尺寸语义，不是数量：“双人沙发”= 一张 1.6 m 的沙发
    if kind == "sofa":
        if "单人" in text:
            P["w"] = min(P.get("w", 2.0), 0.95)
        elif "双人" in text:
            P["w"] = 1.62 if "w" not in sized else P["w"]
        elif "三人" in text:
            P["w"] = 2.20 if "w" not in sized else P["w"]
    # R192：针叶树（松/柏/杉）用锥叠冠，阔叶用球叠冠。这是形体分岔，不是尺寸项。
    if kind == "tree" and re.search(r"松|柏|杉|针叶|雪松|塔松", text):
        P["conifer"] = 1
    return P


def _scatter(parts, n, w, d):
    """多个同款：横排，间距按占地面积算，避免插在一起。"""
    if n <= 1:
        return parts
    span = max(w, d) * 1.25
    out = []
    for i in range(n):
        dx = (i - (n - 1) / 2.0) * span
        for q in parts:
            r = dict(q)
            r["p"] = [round(q["p"][0] + dx, 4), q["p"][1], q["p"][2]]
            out.append(r)
    return out


def compose(prompt, base=None):
    """一句中文 → 模型。base 不为空时视为「在现有模型上继续改」。"""
    text = (prompt or "").strip()
    if base:
        return revise(base, text)

    kind, word = detect_kind(text)
    notes = []
    if not kind:
        # 没有构件词：给一个体块，并明说这是占位
        P = {"h": 1.0, "w": 1.0, "d": 1.0, "mat": "plastic"}
        sized, spare = parse_sizes(text)
        for k, v in sized.items():
            P[k] = v
        for i, v in enumerate(spare):
            P[("h", "w", "d")[min(i, 2)]] = v
        cm, _ = parse_color(text)
        mm, _ = parse_mat(text)
        if mm:
            P["mat"] = mm
        parts = [B(P["w"], P["h"], P["d"], 0, P["h"] / 2, 0, P["mat"], cm)]
        notes.append("没识别出具体构件，先给一个可继续修改的体块")
        kind = "block"
        label = "体块"
    else:
        P = _params(kind, text)
        res = CATALOG[kind]["build"](P)
        parts = res[0] if isinstance(res, tuple) else res
        w = P.get("w", P.get("r", 0.5) * 2)
        d = P.get("d", P.get("r", 0.5) * 2)
        if P["count"] > 1:
            parts = _scatter(parts, P["count"], w, d)
            notes.append("共 %d 个" % P["count"])
        label = CN_LABEL.get(kind, word)

    model = {
        "rev": 1,
        "kind": kind,
        "name": label,
        "parts": parts,
        "xf": {"s": [1, 1, 1], "ry": 0, "t": [0, 0, 0]},
        "params": {k: v for k, v in P.items() if isinstance(v, (int, float, str))},
        "notes": "；".join(notes),
    }
    return model, _reply(model, prompt)


def _bbox(parts):
    xs, ys, zs = [], [], []
    for q in parts:
        t = q["t"]
        p = q["p"]
        d = q["d"]
        if t == "box":
            hw, hh, hd = d[0] / 2, d[1] / 2, d[2] / 2
        elif t in ("cyl", "cone"):
            hw = hd = d[0]
            hh = d[1] / 2
        elif t == "sph":
            hw = hd = hh = d[0]
        elif t == "torus":
            hw = hd = d[0] + d[1]
            hh = d[1]
        elif t == "lathe":
            hw = hd = max(x for x, _ in d["pts"])
            hh = max(y for _, y in d["pts"]) / 2
        elif t == "prism":
            xs_ = [q2[0] for q2 in d["pts"]]
            hw = max(abs(min(xs_)), abs(max(xs_)))
            hd = d["h"] / 2
            hh = max(q2[1] for q2 in d["pts"]) / 2
        else:
            continue
        # 绕竖轴转过 90° 的件，X/Z 跨度要互换（房子山墙的挤出板就是这种）
        _ry = q.get("ry") or 0
        if _ry and abs(math.sin(_ry)) > 0.7:
            hw, hd = hd, hw
        xs += [p[0] - hw, p[0] + hw]
        ys += [p[1] - hh, p[1] + hh]
        zs += [p[2] - hd, p[2] + hd]
    if not xs:
        return {"w": 0, "h": 0, "d": 0, "tris": 0}
    return {"w": round(max(xs) - min(xs), 3), "h": round(max(ys) - min(ys), 3),
            "d": round(max(zs) - min(zs), 3)}


def _reply(model, prompt):
    bb = _bbox(model["parts"])
    s = model["xf"]["s"]
    n = len(model["parts"])
    holes = int((model.get("params") or {}).get("holes") or 0)
    # 孔口在几何上是「圆盘 + 倒角环」两个件，但用户说的是「几个孔」——
    # 报「9 个部件」会让人以为多了 4 个零件，这里按人话分开数。
    what = ("板 1 件 + %d 个孔位（φ%.1f mm）" % (holes, (model["params"].get("hole_d") or 0) * 1000)
            if holes else "%d 个部件" % n)
    return ("已建「%s」：%s，%.2f × %.2f × %.2f m%s。可以直接说「再高一点」「换成木头的」「腿细一点」。"
            % (model["name"], what, bb["w"] * s[0], bb["h"] * s[1], bb["d"] * s[2],
               "（" + model["notes"] + "）" if model.get("notes") else ""))


# ---------------------------------------------------------------- 对话式修订

REV_RULES = [
    # (正则, 说明, 动作)
    (r"高(一点|点|些)|加高|再高|高些", "整体加高 15%", lambda m: _scale(m, 1, 1.15, 1)),
    (r"矮(一点|点|些)|降(低|一点)|再矮", "整体压低 15%", lambda m: _scale(m, 1, 0.87, 1)),
    (r"宽(一点|点|些)|加宽|再宽", "整体加宽 15%", lambda m: _scale(m, 1.15, 1, 1)),
    (r"窄(一点|点|些)|再窄|瘦(一点|点)", "整体收窄 15%", lambda m: _scale(m, 0.87, 1, 1)),
    (r"长(一点|点|些)|加长", "整体加长 15%", lambda m: _scale(m, 1, 1, 1.15)),
    (r"短(一点|点|些)|缩短", "整体缩短 15%", lambda m: _scale(m, 1, 1, 0.87)),
    (r"大(一点|点|些)|放大|更大", "整体放大 20%", lambda m: _scale(m, 1.20, 1.20, 1.20)),
    (r"小(一点|点|些)|缩小|更小", "整体缩小 20%", lambda m: _scale(m, 0.83, 0.83, 0.83)),
    (r"细(一点|点|些)", "细腿：筋件半径 -25%", lambda m: _thin(m, 0.75)),
    (r"粗(一点|点|些)|加粗", "粗腿：筋件半径 +25%", lambda m: _thin(m, 1.30)),
    (r"转(一下|一点|个方向)|旋转", "绕竖轴转 15°", lambda m: _rotate(m, 15)),
    (r"还原|重置|重来|复原", "回到初始比例", lambda m: _reset(m)),
    (r"倒(过来|下)|翻(过来|倒)", "整体翻转 180°", lambda m: _flip(m)),
]


def _scale(m, sx, sy, sz):
    m["xf"]["s"] = [round(m["xf"]["s"][0] * sx, 4), round(m["xf"]["s"][1] * sy, 4),
                    round(m["xf"]["s"][2] * sz, 4)]
    return m


def _thin(m, k):
    for q in m["parts"]:
        if q["t"] == "cyl" and "d" in q:
            r = q["d"][0]
            if r < 0.35 * max(q["d"][1], 0.01):     # 细长件才当腿
                q["d"][0] = round(r * k, 4)
        elif q["t"] == "box" and "d" in q:
            # 方腿：两向都细、且接近竖直 → 按“腿”处理，只缩截面不缩长度
            dx, dy, dz = q["d"]
            if dy > 3 * max(dx, dz) and abs(dx - dz) < 0.35 * max(dx, dz):
                q["d"][0] = round(dx * k, 4)
                q["d"][2] = round(dz * k, 4)
    return m


def _rotate(m, deg):
    m["xf"]["ry"] = round((m["xf"].get("ry", 0) + deg) % 360, 2)
    return m


def _reset(m):
    m["xf"] = {"s": [1, 1, 1], "ry": 0, "t": [0, 0, 0]}
    return m


def _flip(m):
    m["xf"]["ry"] = round((m["xf"].get("ry", 0) + 180) % 360, 2)
    return m


def revise(model, prompt):
    m = {"rev": model.get("rev", 1) + 1, "kind": model.get("kind"),
         "name": model.get("name"), "parts": [dict(q) for q in model.get("parts", [])],
         "xf": dict(model.get("xf") or {"s": [1, 1, 1], "ry": 0, "t": [0, 0, 0]}),
         "params": dict(model.get("params") or {}), "notes": model.get("notes", "")}
    # xf 可能缺键（外部传进来的模型）
    m["xf"].setdefault("s", [1, 1, 1])
    m["xf"].setdefault("ry", 0)
    m["xf"].setdefault("t", [0, 0, 0])
    text = (prompt or "").strip()
    done = []
    # 颜色先做：一句话里既有「换颜色」又有「高一点」时两条都要生效
    cm, cword = parse_color(text)
    mm0, mword0 = parse_mat(text)
    if "木" in (mword0 or "") and "色" not in text:
        cm = None                       # “换成木头的”说的是材质，不是刷木色
    if cm and (("换" in text or "改" in text or "变" in text or "要" in text)
               or re.search(r"改成|换成|涂成|做成|弄成", text)) or (cm and "色" in text and len(text) <= 10):
        for q in m["parts"]:
            q["c"] = cm
        done.append("全部改成%s色" % cword)
    mm, mword = parse_mat(text)
    if mm and re.search(r"换成|改成|做成|用|变", text):
        for q in m["parts"]:
            q["m"] = mm
        done.append("材质改成%s" % mword)
    for pat, desc, act in REV_RULES:
        if re.search(pat, text):
            act(m)
            done.append(desc)
    if not done:
        # 没命中任何修订词：试着当作「加一个构件」或「换一个对象」
        kind, word = detect_kind(text)
        if kind and kind != m.get("kind"):
            return compose(text)
        if kind and kind == m.get("kind"):
            return compose(text)
        done.append("没听懂要怎么改，模型保持原样")
    m["notes"] = "；".join(done)
    bb = _bbox(m["parts"])
    s = m["xf"]["s"]
    reply = "改好了：%s。当前 %.2f × %.2f × %.2f m。" % (
        "、".join(done), bb["w"] * s[0], bb["h"] * s[1], bb["d"] * s[2])
    return m, reply


# ---------------------------------------------------------------- 校验

_TYPES = {"box", "cyl", "cone", "sph", "torus", "prism", "lathe"}


def normalize(model):
    """任何来源（LLM/前端/落库）的模型都必须过这一关，坏的一律抛 ValueError。"""
    if not isinstance(model, dict):
        raise ValueError("model must be dict")
    parts = model.get("parts")
    if not isinstance(parts, list) or not parts or len(parts) > 400:
        raise ValueError("parts 数量非法")
    clean = []
    for q in parts:
        if not isinstance(q, dict) or q.get("t") not in _TYPES:
            raise ValueError("未知图元")
        p = q.get("p") or [0, 0, 0]
        if not (isinstance(p, list) and len(p) == 3):
            raise ValueError("p 非法")
        d = q.get("d")
        if d is None:
            raise ValueError("缺尺寸")
        if q["t"] != "prism" and q["t"] != "lathe":
            if not (isinstance(d, list) and len(d) >= 1):
                raise ValueError("d 非法")
            d = [max(0.0005, min(500.0, float(x))) for x in d]
        elif q["t"] == "lathe":
            d = {"pts": [[max(-50, min(50, float(a))), max(-50, min(50, float(b)))]
                         for a, b in d["pts"]][:80]}
        else:
            d = {"pts": [[max(-50, min(50, float(a))), max(-50, min(50, float(b)))]
                         for a, b in d["pts"]][:80],
                 "h": max(0.0005, min(200.0, float(d["h"])))}
        mat = q.get("m") if q.get("m") in MATS else "wood"
        nq = {"t": q["t"], "d": d, "p": [max(-1e4, min(1e4, float(v))) for v in p],
              "m": mat}
        if q.get("c"):
            c = str(q["c"])
            if re.fullmatch(r"#[0-9a-fA-F]{3,8}", c):
                nq["c"] = c
        for ax in ("rx", "ry", "rz"):
            if q.get(ax):
                nq[ax] = round(float(q[ax]), 4)
        clean.append(nq)
    xf = model.get("xf") or {}
    s = xf.get("s") or [1, 1, 1]
    out = {
        "rev": int(model.get("rev") or 1),
        "kind": str(model.get("kind") or "block")[:32],
        "name": str(model.get("name") or "模型")[:32],
        "parts": clean,
        "xf": {"s": [max(0.05, min(20.0, float(v))) for v in s],
               "ry": float(xf.get("ry") or 0),
               "t": [float(v) for v in (xf.get("t") or [0, 0, 0])]},
        "params": model.get("params") if isinstance(model.get("params"), dict) else {},
        "notes": str(model.get("notes") or "")[:200],
    }
    return out
