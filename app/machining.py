# -*- coding: utf-8 -*-
"""加工方式库：把「真实世界怎么做」变成可算的工序链（R175）。

用户要的不是一句「可以用 CNC」，而是**每一种真实加工方式**都能被选中、被算出参数、
被看见刀在走、被算出要多久。所以这里做三件事：

1) 材料与刀具的真实量级参数（不是编的整数）：木材 / 铝 / 钢 / 不锈钢 / 黄铜 /
   亚克力 / MDF / 大理石，各自的推荐切削速度 vc、每齿进给 fz、单位切削力 kc。
2) 15 种工艺：CNC 铣削（面铣/开槽/轮廓/钻孔）、CNC 车削、带锯、手锯、圆锯、
   台锯、钻孔、CNC 雕刻、手工凿刻、激光雕刻、砂磨、刨削、折弯、水刀、线切割。
3) 由「做什么」推出工序链（route）：下料 → 基准面 → 成形 → 特征 → 精修，
   每步给 n / vf / ap / ae / MRR / Ra / 时间 / 余量，并附「为什么这么排」。

公式一律用机械加工通行的口径，不写死表格数字：
    n   = 1000·vc / (π·D)                 主轴转速 r/min
    vf  = fz·z·n                          进给速度 mm/min
    MRR = ap·ae·vf                        材料去除率 mm³/min
    t   = V_removed / MRR                 时间 min
    Ra  ≈ fz² / (8·rε) · 1000             μm（刀尖圆弧近似，仅铣/车）
锯切/水刀/激光按「切口宽度 × 板厚 × 进给」算时间。
"""
from __future__ import annotations

import math

# ---------------------------------------------------------------------------
# 材料：vc 推荐区间（硬质合金刀）、fz 每齿进给、kc 单位切削力 N/mm²
# 数值取机械加工手册常见量级：铝高速、钢中速、不锈钢低速、木材极高
# ---------------------------------------------------------------------------
MATS = {
    "wood_pine": {"name": "松木", "vc": (600, 1000), "fz": (0.20, 0.40), "kc": 20,
                  "ra0": 6.3, "grain": True},
    "wood_oak": {"name": "橡木", "vc": (500, 900), "fz": (0.15, 0.35), "kc": 26,
                 "ra0": 6.3, "grain": True},
    "mdf": {"name": "密度板 MDF", "vc": (500, 900), "fz": (0.15, 0.30), "kc": 22,
            "ra0": 3.2, "grain": False},
    "alu6061": {"name": "铝 6061", "vc": (300, 500), "fz": (0.05, 0.12), "kc": 700,
                "ra0": 1.6, "grain": False},
    "brass": {"name": "黄铜 H62", "vc": (200, 320), "fz": (0.05, 0.10), "kc": 900,
              "ra0": 1.6, "grain": False},
    "steel_q235": {"name": "钢 Q235", "vc": (90, 130), "fz": (0.04, 0.08), "kc": 1800,
                   "ra0": 1.6, "grain": False},
    "steel_45": {"name": "钢 45#", "vc": (80, 120), "fz": (0.03, 0.07), "kc": 2000,
                 "ra0": 1.6, "grain": False},
    "ss304": {"name": "不锈钢 304", "vc": (50, 80), "fz": (0.02, 0.05), "kc": 2200,
              "ra0": 3.2, "grain": False},
    "acrylic": {"name": "亚克力", "vc": (200, 400), "fz": (0.08, 0.20), "kc": 60,
                "ra0": 0.8, "grain": False},
    "marble": {"name": "大理石", "vc": (60, 120), "fz": (0.05, 0.10), "kc": 1200,
               "ra0": 1.6, "grain": False},
}

# 工艺库。kind 决定前端画什么刀、走什么轨迹。
PROCS = {
    "cnc_face": {
        "name": "CNC 面铣（立铣刀）", "kind": "mill", "tool": "立铣刀",
        "desc": "多齿立铣刀平行往复走刀，把毛坯削到目标厚度，最常用的一道基准面。",
        "ra": 1.6, "tol": 0.05, "heat": "低（可干切）",
    },
    "cnc_slot": {
        "name": "CNC 开槽（立铣刀）", "kind": "mill", "tool": "立铣刀",
        "desc": "刀径即槽宽，沿槽中心线分层下切；槽宽由刀具决定，不是走轮廓。",
        "ra": 3.2, "tol": 0.05, "heat": "低",
    },
    "cnc_profile": {
        "name": "CNC 铣轮廓（外形）", "kind": "mill", "tool": "立铣刀",
        "desc": "沿外形偏置走一圈，留 0.2–0.5 mm 精修余量再落刀到底。",
        "ra": 3.2, "tol": 0.05, "heat": "低",
    },
    "cnc_drill": {
        "name": "钻床 / CNC 钻孔", "kind": "drill", "tool": "麻花钻",
        "desc": "定心 → 钻穿 → 退刀。深径比 > 4 要分段啄钻排屑。",
        "ra": 6.3, "tol": 0.10, "heat": "中（需切削液，钢件）",
    },
    "lathe": {
        "name": "CNC 车削（外圆）", "kind": "lathe", "tool": "外圆车刀",
        "desc": "工件旋转、刀具直线进给，适合回转体：轴、套、圆榫。",
        "ra": 1.6, "tol": 0.02, "heat": "中",
    },
    "bandsaw": {
        "name": "带锯下料", "kind": "saw", "tool": "带锯条",
        "desc": "连续锯条切直线，切口窄（kerf 1.0–1.5 mm），下料首选。",
        "ra": 12.5, "tol": 0.5, "heat": "低",
    },
    "handsaw": {
        "name": "手锯", "kind": "saw", "tool": "手锯（锯路 0.8 mm）",
        "desc": "靠锯齿逐齿刮削，慢但不需要电；长料容易跑偏，要给划线余量。",
        "ra": 25.0, "tol": 1.0, "heat": "无",
    },
    "tablesaw": {
        "name": "台锯 / 圆锯", "kind": "saw", "tool": "硬质合金锯片",
        "desc": "高速旋转锯齿切断，切口平直（kerf 2.5–3.2 mm），适合板材开料。",
        "ra": 6.3, "tol": 0.2, "heat": "低",
    },
    "cnc_carve": {
        "name": "CNC 雕刻（锥形刻刀）", "kind": "carve", "tool": "V 形刻刀 / 球刀",
        "desc": "按字形或图案位图逐行扫描，切深 0.3–1.5 mm；锥刀可出尖角。",
        "ra": 6.3, "tol": 0.10, "heat": "低",
    },
    "chisel": {
        "name": "手工凿刻", "kind": "carve", "tool": "平凿 / 圆凿",
        "desc": "木槌敲凿逐层剔料，方向必须顺着木纹；深浅靠手感，不可能等高。",
        "ra": 25.0, "tol": 0.5, "heat": "无",
    },
    "laser": {
        "name": "激光雕刻 / 切割", "kind": "laser", "tool": "CO₂ 激光",
        "desc": "光斑 0.1–0.2 mm，非接触、无切削力；边缘有 0.2 mm 烧蚀黑边。",
        "ra": 3.2, "tol": 0.05, "heat": "高（热影响区 0.2 mm）",
    },
    "sanding": {
        "name": "砂磨（逐级目数）", "kind": "sanding", "tool": "砂纸 80→180→240",
        "desc": "逐级换目数，每一级把上一级的划痕磨掉；跳级会留下刮痕。",
        "ra": 3.2, "tol": 0.20, "heat": "无",
    },
    "planer": {
        "name": "刨削（手刨 / 压刨）", "kind": "planer", "tool": "刨刀",
        "desc": "刀刃沿木纹掀起薄木片，出光面；逆纹会撕裂，所以要顺着纹理走。",
        "ra": 3.2, "tol": 0.3, "heat": "无",
    },
    "bend": {
        "name": "折弯（钣金）", "kind": "bend", "tool": "折弯机上模",
        "desc": "按内圆角 R 与板厚 t 选模；回弹 1°–3°，要过弯补偿。",
        "ra": 3.2, "tol": 0.30, "heat": "无",
    },
    "waterjet": {
        "name": "水刀切割", "kind": "waterjet", "tool": "0.3 mm 喷嘴 + 石榴砂",
        "desc": "冷切割、无热影响，能切钢也能切石；厚板上会留下 1°–2° 锥度。",
        "ra": 6.3, "tol": 0.20, "heat": "无",
    },
    "wire_edm": {
        "name": "线切割（电火花）", "kind": "edm", "tool": "0.2 mm 钼丝",
        "desc": "导电材料专用，靠放电蚀除；精度最高（±0.01 mm），但只能切通。",
        "ra": 1.6, "tol": 0.01, "heat": "微小",
    },
}

# 工艺 × 材料是否成立。不成立要如实拒绝并给替代，不能"什么都能切"。
ALLOW = {
    "cnc_face": {"wood_pine", "wood_oak", "mdf", "alu6061", "brass", "steel_q235",
                 "steel_45", "ss304", "acrylic"},
    "cnc_slot": {"wood_pine", "wood_oak", "mdf", "alu6061", "brass", "steel_q235",
                 "steel_45", "ss304", "acrylic"},
    "cnc_profile": {"wood_pine", "wood_oak", "mdf", "alu6061", "brass", "steel_q235",
                    "steel_45", "ss304", "acrylic", "marble"},
    "cnc_drill": {"wood_pine", "wood_oak", "mdf", "alu6061", "brass", "steel_q235",
                  "steel_45", "ss304", "acrylic"},
    "lathe": {"wood_pine", "wood_oak", "alu6061", "brass", "steel_q235", "steel_45", "ss304"},
    "bandsaw": {"wood_pine", "wood_oak", "mdf", "alu6061", "brass", "acrylic"},
    "handsaw": {"wood_pine", "wood_oak", "mdf"},
    "tablesaw": {"wood_pine", "wood_oak", "mdf", "acrylic"},
    "cnc_carve": {"wood_pine", "wood_oak", "mdf", "alu6061", "brass", "acrylic"},
    "chisel": {"wood_pine", "wood_oak"},
    "laser": {"wood_pine", "wood_oak", "mdf", "acrylic"},
    "sanding": {"wood_pine", "wood_oak", "mdf", "alu6061", "brass", "steel_q235",
                "steel_45", "ss304", "acrylic", "marble"},
    "planer": {"wood_pine", "wood_oak"},
    "bend": {"alu6061", "brass", "steel_q235", "steel_45", "ss304"},
    "waterjet": {"alu6061", "brass", "steel_q235", "steel_45", "ss304", "marble", "acrylic"},
    "wire_edm": {"alu6061", "brass", "steel_q235", "steel_45", "ss304"},
}

# 每种工艺的「最小能做多大/多细」限制，用来在工序链里做合理性检查
LIMITS = {
    "cnc_face": {"min_feature": 1.0, "min_thickness": 0.8},
    "cnc_slot": {"min_feature": 1.0, "min_thickness": 0.8},
    "cnc_carve": {"min_feature": 0.3, "min_thickness": 1.0},
    "laser": {"min_feature": 0.1, "min_thickness": 0.0},
    "wire_edm": {"min_feature": 0.05, "min_thickness": 0.0},
    "waterjet": {"min_feature": 0.3, "min_thickness": 0.0},
    "sanding": {"min_feature": 0.0, "min_thickness": 0.0},
}


# 机床能力上限：理论公式会算出 25 万转、150 m/min 这种"纸上参数"，
# 真实机床到不了。这里按机床类型钳住，避免给出无法执行的数。
SPINDLE_MAX = {           # r/min
    "wood_pine": 24000, "wood_oak": 24000, "mdf": 24000, "acrylic": 18000,
    "alu6061": 12000, "brass": 12000, "marble": 12000,
    "steel_q235": 8000, "steel_45": 8000, "ss304": 6000,
}
VF_MAX = {                # mm/min
    "wood_pine": 8000, "wood_oak": 8000, "mdf": 8000, "acrylic": 5000,
    "marble": 1500, "alu6061": 3000, "brass": 3000,
    "steel_q235": 2000, "steel_45": 1800, "ss304": 1200,
}


def _pick(vc_pair, level=0.6):
    lo, hi = vc_pair
    return lo + (hi - lo) * level


def rpm(vc, dia, mat_key=None):
    n = int(round(1000.0 * vc / (math.pi * max(dia, 0.1))))
    if mat_key:
        n = min(n, SPINDLE_MAX.get(mat_key, 12000))
    return max(1, n)


def _fz_scale(dia):
    """每齿进给随刀径变：Ø50 面铣能吃 0.15 mm/齿，Ø6 只能 0.03。
    不按刀径缩放，大面铣会算出 60 mm/min 这种慢得离谱的进给。"""
    return min(3.0, max(0.45, math.sqrt(max(dia, 0.5) / 8.0)))


def mill_step(mat_key, proc, dia, z, ap, ae, L, W, depth, vc_level=0.6, fz_level=0.5):
    """一次走刀（一层）的参数与时间。L×W 是这一层要扫的面积，depth 是这一层切深。"""
    m = MATS[mat_key]
    vc = _pick(m["vc"], vc_level)
    fz = _pick(m["fz"], fz_level) * _fz_scale(dia)
    n = rpm(vc, dia, mat_key)
    vf = int(round(fz * z * n))
    vf = max(1, min(vf, VF_MAX.get(mat_key, 2000)))
    fz = vf / max(n * z, 1)                # 进给被钳后，实际每齿进给要回算，不能虚报
    mrr = ap * ae * vf                     # mm³/min
    vol = L * W * depth                    # mm³ 这一层要削掉的体积
    t = vol / max(mrr, 1e-6)
    # 走刀长度：平行往复，行数 = W/ae，每行 L
    lines = max(1.0, W / max(ae, 1e-6))
    path_mm = lines * L
    return {
        "proc": proc, "tool": PROCS[proc]["tool"], "dia": round(dia, 2), "z": z,
        "vc": round(vc, 1), "fz": round(fz, 3), "n": n, "vf": vf,
        "ap": round(ap, 2), "ae": round(ae, 2),
        "mrr_cm3": round(mrr / 1000.0, 2),
        "path_m": round(path_mm / 1000.0, 2),
        "time_min": round(t, 2),
        "ra": PROCS[proc]["ra"], "tol": PROCS[proc]["tol"],
    }


def saw_step(mat_key, proc, thick, length, kerf):
    """锯切：时间 = 切长 / 进给速度。木材带锯 1200 mm/min、手锯 60 行程/min × 3 mm、
    台锯 4000 mm/min（板材）。"""
    m = MATS[mat_key]
    feed = {"bandsaw": (400, 1200), "handsaw": (80, 200), "tablesaw": (2000, 5000)}[proc]
    v = _pick(feed, 0.5)
    if mat_key in ("alu6061", "brass"):
        v = v * 0.35                       # 金属要慢很多
    t = length / max(v, 1)
    return {
        "proc": proc, "tool": PROCS[proc]["tool"], "kerf": kerf, "thick": thick,
        "feed_mm_min": int(round(v)), "time_min": round(t, 2),
        "ra": PROCS[proc]["ra"], "tol": PROCS[proc]["tol"],
        "note": ("切口 " + str(kerf) + " mm 要算进下料尺寸" if kerf else ""),
    }


def drill_step(mat_key, dia, depth, count=1):
    m = MATS[mat_key]
    vc = _pick(m["vc"], 0.45)              # 钻孔比铣削保守
    n = rpm(vc, dia, mat_key)
    f = max(0.02, dia * 0.02)              # 每转进给 ≈ 0.02·D
    vf = min(f * n, VF_MAX.get(mat_key, 2000) * 0.8)
    t = depth / max(vf, 1e-6) * count
    if mat_key in ("wood_pine", "wood_oak", "mdf"):
        t *= 3.0                            # 木工钻要退屑、定位，实际比理论慢
    if depth / dia > 4:
        t *= 1.6                            # 啄钻排屑，要退刀
    return {
        "proc": "cnc_drill", "tool": "麻花钻 Ø" + str(dia), "dia": dia, "n": n,
        "vf": int(round(vf)), "peck": depth / dia > 4, "count": count,
        "time_min": round(t, 2), "ra": 6.3, "tol": 0.10,
    }


def carve_step(mat_key, area_w, area_h, depth, row=0.3):
    """雕刻：逐行扫描。真实刻字只走笔画（覆盖率 ~35%），不是铺满整个盒子；
    行距 0.3 mm 是常规精细刻，0.1 mm 只用于照片级浮雕。"""
    m = MATS[mat_key]
    vc = _pick(m["vc"], 0.45)
    n = rpm(vc, 1.0, mat_key)
    vf = min(max(300, int(round(0.06 * 4 * n))), 3000)
    rows = area_h / row
    path = rows * area_w * 0.35            # 只算笔画经过的路径
    vol = area_w * area_h * depth * 0.30
    mrr = row * 0.2 * vf * 0.5 * 2.5   # ×2.5：V 形刻刀只在中心到底，等效截面远小于矩形
    t = max(path / vf, vol / max(mrr, 1e-6))
    return {
        "proc": "cnc_carve", "tool": PROCS["cnc_carve"]["tool"], "n": n,
        "vf": vf, "row_mm": row, "depth": round(depth, 2),
        "path_m": round(path / 1000.0, 2), "time_min": round(t, 1),
        "ra": 6.3, "tol": 0.10,
    }


def sand_step(mat_key, area_m2_units, levels=(80, 180, 240)):
    """砂磨：每级都要覆盖全表面，面积越大越慢；木材经验 1 m²/级 ≈ 3 min 手磨。"""
    per = {"wood_pine": 3.0, "wood_oak": 5.0, "mdf": 3.5,
           "alu6061": 6.0, "brass": 6.0, "steel_q235": 8.0, "steel_45": 8.0,
           "ss304": 12.0, "acrylic": 4.0, "marble": 9.0}[mat_key]
    t = per * area_m2_units * len(levels)
    return {
        "proc": "sanding", "tool": "砂纸 " + "→".join(str(x) for x in levels),
        "grits": list(levels), "area_m2": round(area_m2_units, 3),
        "time_min": round(t, 1), "ra": 3.2, "tol": 0.20,
        "note": "跳级会在表面留上一级划痕，必须逐级换",
    }


# ---------------------------------------------------------------------------
# 工序链：由「做什么」推到「怎么做」。这是用户真正想要的那一层 ——
# 不是给一个工艺名，而是给一条能在车间照着做的顺序。
# ---------------------------------------------------------------------------
def build_route(mat_key, L, W, T, features, proc_hint=None):
    """
    features: 子集 of {"face","slot","profile","hole","carve","edge","bend"}
    L/W/T 单位 mm。
    """
    m = MATS[mat_key]
    steps, notes = [], []

    def add(s, label, why):
        s["label"] = label
        s["why"] = why
        steps.append(s)

    # 石材单独一条链：不能用立铣刀"铣基准面"。真实做法是水刀下料 + 金刚石磨边 + 抛光。
    if mat_key == "marble":
        cut_len = L * 2 + W * 2
        add({"proc": "waterjet", "tool": PROCS["waterjet"]["tool"], "feed_mm_min": 800,
             "depth": T, "time_min": round(cut_len / 800.0, 1), "ra": 6.3, "tol": 0.2},
            "水刀下料 / 切形", "石材不吃铣刀，用 0.3 mm 喷嘴加石榴砂冷切；厚板会留 1°–2° 锥度")
        per_edge = cut_len / 1000.0
        add({"proc": "waterjet", "tool": "金刚石磨边轮 Ø100", "n": 4500, "vf": 600,
             "time_min": round(per_edge * 4.5, 1), "ra": 1.6, "tol": 0.2},
            "金刚石磨边", "水刀切口是毛的，要靠金刚石磨轮走一遍，进给 600 mm/min 左右")
        add({"proc": "sanding", "tool": "抛光轮 + 抛光膏", "area_m2": round(L * W / 1e6, 3),
             "time_min": round(L * W / 1e6 * 25, 1), "ra": 0.4, "tol": 0.2},
            "抛光", "由粗到细换抛光膏，1 m² 约 25 min；不追求镜面就省这一步")
        total = sum(s.get("time_min") or 0 for s in steps)
        return {"mat": mat_key, "mat_name": m["name"], "size": [L, W, T], "steps": steps,
                "total_min": round(total, 1), "total_h": round(total / 60.0, 2),
                "notes": notes + ["石材工序不含吊装与找平；大板必须两人以上上料"]}

    # 1) 下料：按材料选锯
    if mat_key in ("wood_pine", "wood_oak"):
        kerf = 1.2
        add(saw_step(mat_key, "bandsaw", T, L + 30, kerf), "下料（带锯）",
            "木料留 30 mm 余量好夹持；带锯切口窄、不崩边")
        if mat_key == "wood_oak":
            notes.append("橡木硬，带锯进给压到 400 mm/min 左右，快了会烧锯条")
    elif mat_key == "mdf":
        add(saw_step(mat_key, "tablesaw", T, L + 20, 3.0), "开料（台锯）",
            "MDF 用台锯出直边，kerf 3 mm 要算进尺寸")
    elif mat_key == "marble":
        add({"proc": "waterjet", "tool": PROCS["waterjet"]["tool"], "time_min":
             round((L * 2 + W * 2) / 800.0, 1), "ra": 6.3, "tol": 0.2},
            "下料（水刀）", "石材不能铣削下料，水刀冷切不留热应力")
    else:
        kerf = 1.5
        add(saw_step(mat_key, "bandsaw", T, L + 10, kerf), "下料（带锯）",
            "金属留 10 mm 余量；带锯切铝要降低进给，避免粘刀")

    # 2) 基准面
    if "face" in features or True:
        dia = 50 if mat_key not in ("acrylic",) else 20
        ap = 0.5 if T < 3 else 1.5
        add(mill_step(mat_key, "cnc_face", dia, 4, ap, dia * 0.7,
                      L, W, T * 0.15), "铣基准面",
            "先出一张平的面当基准，后面所有尺寸都量它；" + str(ap) + " mm 一层，避免让刀")

    # 3) 轮廓 / 开槽
    if "profile" in features:
        dia = 6 if mat_key in ("alu6061", "brass", "steel_q235", "steel_45", "ss304") else 12
        add(mill_step(mat_key, "cnc_profile", dia, 2, min(T, 3.0), dia * 0.4,
                      (L + W) * 2, dia, T), "铣外形轮廓",
            "沿外形偏置走一圈，留 0.3 mm 精修余量，最后一刀到底")
    if "slot" in features:
        dia = 6
        add(mill_step(mat_key, "cnc_slot", dia, 2, 1.0, dia,
                      L, dia, min(T * 0.6, 6)), "开槽",
            "槽宽 = 刀径 6 mm；分层下切，每层 1 mm，深槽要吹屑")

    # 4) 孔
    if "hole" in features:
        d = drill_step(mat_key, 6, T, max(4, int((L * W) / 20000)))
        add(d, "钻孔 Ø6",
            "先定心再钻穿；深径比超过 4 要啄钻排屑" +
            ("，钢件必须给切削液" if mat_key in ("steel_q235", "steel_45", "ss304") else ""))

    # 5) 折弯
    if "bend" in features:
        add({"proc": "bend", "tool": PROCS["bend"]["tool"] + " R" + str(round(T * 1.0, 1)),
             "angle": 90, "springback_deg": 2.0, "time_min": round(0.5 + L / 2000.0, 1),
             "ra": 3.2, "tol": 0.30},
            "折弯 90°",
            "内圆角取 1×板厚；回弹按 2° 过弯补偿，模具 R 要跟着板厚换")

    # 6) 雕刻
    if "carve" in features:
        add(carve_step(mat_key, L * 0.5, W * 0.25, 0.8, row=0.4), "雕刻文字 / 图案",
            "锥刀刻字，行距 0.15 mm，切深 0.8 mm；" +
            ("木头顺纹刻不崩边" if m.get("grain") else "亚克力要降转速防止粘刀"))

    # 7) 精修
    area = (L * W * 2 + (L + W) * 2 * T) / 1e6     # m²
    add(sand_step(mat_key, area), "去毛刺 / 砂磨",
        "逐级 80→180→240，把铣痕磨掉；金属件只去毛刺不追求光面")

    total = sum(s.get("time_min") or 0 for s in steps)
    return {
        "mat": mat_key, "mat_name": m["name"], "size": [L, W, T],
        "steps": steps, "total_min": round(total, 1),
        "total_h": round(total / 60.0, 2),
        "notes": notes + [
            "时间只算切削/走刀，不含装夹、换刀、测量；实际按 ×1.3–1.6 报",
            "精度取该工艺的常规可达值，不写" + "±0.001 这类宣传口径",
        ],
    }


def route_by_hint(mat_key, L, W, T, hint=""):
    """把用户的说法映射成 features。这是"想做哪种加工"的入口。"""
    h = (hint or "").lower()
    feats = set()
    if any(k in hint for k in ("雕", "刻字", "刻花", "刻图", "刻")):
        feats.add("carve")
    if any(k in hint for k in ("锯", "下料", "开料", "切断", "断料")):
        pass  # 下料本来就是第一步
    if any(k in hint for k in ("槽", "开槽", "凹槽")):
        feats.add("slot")
    if any(k in hint for k in ("孔", "钻孔", "打孔")):
        feats.add("hole")
    if any(k in hint for k in ("轮廓", "外形", "异形", "切形")):
        feats.add("profile")
    if any(k in hint for k in ("折弯", "弯", "钣金")):
        feats.add("bend")
    if not feats:
        feats = {"face"}
    return build_route(mat_key, L, W, T, feats)


def catalog():
    """给前端列出所有工艺与材料，含哪些材料能做哪些工艺。"""
    mats = [{"key": k, "name": v["name"], "vc": v["vc"], "kc": v["kc"]}
            for k, v in MATS.items()]
    procs = []
    for k, v in PROCS.items():
        procs.append({
            "key": k, "name": v["name"], "kind": v["kind"], "tool": v["tool"],
            "desc": v["desc"], "ra": v["ra"], "tol": v["tol"], "heat": v["heat"],
            "mats": sorted(ALLOW.get(k, set())),
        })
    return {"mats": mats, "procs": procs}


def feasibility(mat_key, proc):
    """能不能做 + 为什么不能。用户明确要"真实世界的所有方式"，那就必须说清楚边界。"""
    if mat_key not in MATS:
        return {"ok": False, "reason": "未知材料"}
    if proc not in PROCS:
        return {"ok": False, "reason": "未知工艺"}
    if mat_key in ALLOW.get(proc, set()):
        return {"ok": True, "note": PROCS[proc]["desc"], "ra": PROCS[proc]["ra"],
                "tol": PROCS[proc]["tol"]}
    # 给替代方案，而不是一句不行
    alts = [PROCS[p]["name"] for p in ALLOW if mat_key in ALLOW[p] and p != proc][:3]
    return {"ok": False,
            "reason": PROCS[proc]["name"] + " 做不了 " + MATS[mat_key]["name"],
            "alts": alts}
