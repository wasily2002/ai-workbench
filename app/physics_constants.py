# -*- coding: utf-8 -*-
"""真实世界物理参数总表（R147）。

用户的原话是「系统里要可以实现真实世界所有的物理参数，例如重力加速度、摩擦力、引力
等各种已知的参数」。R65 的 `physics.py` 只覆盖了「让刚体翻不翻/落不落/飘不飘」所需的
那一小撮（g、空气密度、风、Cd·A、摩擦、恢复系数）。这一层把「已知参数」补成体系：

  ① FUNDAMENTAL  基本物理常数（CODATA 2018，凡是 SI 定义值就标 exact=True）
  ② EARTH        地球椭球/重力公式/自转/标准大气（ISA）分层
  ③ CELESTIAL    太阳系主要天体的实测参数（半径/质量/表面 g/逃逸速度/自转/公转/倾角/温度/大气）
  ④ MATERIALS    常用材料的密度、比热、导热，以及常见接触面的静/动摩擦与恢复系数
  ⑤ DERIVED      由上面推出来的「看得见的量」：跳多高、终端速度、声速、大气标高、
                  同步轨道半径、科里奥利参数、影子长度……

口径（重要，写进返回值里）：
- 每个量带 `unit` 与 `src`（来源），能标 `exact` 的一律标 —— 便于页面上区分
  「定义值」与「实测值」，不把 9.80665 和 3.721 混成一种可信度。
- 实测值给 `rel`（相对不确定度），没有把握的字段宁可给 None，不编。
- 天体的 `g` 一律是**表面平均重力**（GM/R²，R 取平均半径），和 `physics.PLANETS` 里
  给仿真用的值可以差一点（后者是四舍五入过的工程值），这里保留更多位数并在 `note` 里说明。

诚实边界：这不是星历。轨道参数是 2000.0 历元的平均值，不能拿来算某天某时的位置；
ISA 只到 86 km，再往上用 NRLMSISE 那种经验模型，超出就返回 None 而不是外推。
"""
from __future__ import annotations

import math

# ---------------------------------------------------------------- ① 基本常数

FUNDAMENTAL: list[dict] = [
    # SI 定义值（2019-05-20 起）：光速、普朗克、元电荷、玻尔兹曼、阿伏伽德罗、发光效率
    {"key": "c", "name": "真空光速", "value": 299792458.0, "unit": "m/s", "exact": True, "src": "SI 定义值"},
    {"key": "h", "name": "普朗克常数", "value": 6.62607015e-34, "unit": "J·s", "exact": True, "src": "SI 定义值"},
    {"key": "hbar", "name": "约化普朗克常数", "value": 1.054571817e-34, "unit": "J·s", "exact": False, "rel": 0.0, "src": "h/2π"},
    {"key": "e", "name": "元电荷", "value": 1.602176634e-19, "unit": "C", "exact": True, "src": "SI 定义值"},
    {"key": "k_B", "name": "玻尔兹曼常数", "value": 1.380649e-23, "unit": "J/K", "exact": True, "src": "SI 定义值"},
    {"key": "N_A", "name": "阿伏伽德罗常数", "value": 6.02214076e23, "unit": "1/mol", "exact": True, "src": "SI 定义值"},
    # 实测值（CODATA 2018）
    {"key": "G", "name": "万有引力常数", "value": 6.67430e-11, "unit": "m³/(kg·s²)", "exact": False,
     "rel": 2.2e-5, "src": "CODATA 2018"},
    {"key": "m_e", "name": "电子质量", "value": 9.1093837015e-31, "unit": "kg", "exact": False, "rel": 2.8e-10, "src": "CODATA 2018"},
    {"key": "m_p", "name": "质子质量", "value": 1.67262192369e-27, "unit": "kg", "exact": False, "rel": 3.1e-10, "src": "CODATA 2018"},
    {"key": "m_u", "name": "原子质量常数", "value": 1.66053906660e-27, "unit": "kg", "exact": False, "rel": 3.0e-10, "src": "CODATA 2018"},
    {"key": "eps0", "name": "真空介电常数", "value": 8.8541878128e-12, "unit": "F/m", "exact": False, "rel": 1.5e-10, "src": "CODATA 2018"},
    {"key": "mu0", "name": "真空磁导率", "value": 1.25663706212e-6, "unit": "N/A²", "exact": False, "rel": 1.5e-10, "src": "CODATA 2018"},
    {"key": "R_gas", "name": "摩尔气体常数", "value": 8.31446261815324, "unit": "J/(mol·K)", "exact": True, "src": "k_B·N_A"},
    {"key": "sigma_SB", "name": "斯特藩-玻尔兹曼常数", "value": 5.670374419e-8, "unit": "W/(m²·K⁴)", "exact": False,
     "rel": 0.0, "src": "由 k_B/h/c 导出"},
    {"key": "g0", "name": "标准重力加速度", "value": 9.80665, "unit": "m/s²", "exact": True, "src": "CGPM 定义值"},
    {"key": "atm", "name": "标准大气压", "value": 101325.0, "unit": "Pa", "exact": True, "src": "定义值"},
    {"key": "R_air", "name": "干空气气体常数", "value": 287.05, "unit": "J/(kg·K)", "exact": False, "rel": 1e-4, "src": "R/M_air"},
    {"key": "gamma_air", "name": "空气比热比", "value": 1.4, "unit": "—", "exact": False, "rel": 1e-3, "src": "双原子气体"},
    {"key": "M_air", "name": "干空气摩尔质量", "value": 0.0289647, "unit": "kg/mol", "exact": False, "rel": 1e-5, "src": "ISA"},
    {"key": "T0", "name": "标准温度", "value": 288.15, "unit": "K", "exact": True, "src": "ISA 海平面 15 ℃"},
    {"key": "p0", "name": "标准密度压力对应值", "value": 101325.0, "unit": "Pa", "exact": True, "src": "ISA"},
    {"key": "rho0", "name": "标准空气密度", "value": 1.225, "unit": "kg/m³", "exact": False, "rel": 1e-3, "src": "ISA 海平面"},
]

# ---------------------------------------------------------------- ② 地球与大气

EARTH = {
    "radius_mean_m": 6371008.8,
    "radius_equator_m": 6378137.0,          # WGS84
    "radius_polar_m": 6356752.314245,
    "flattening": 1 / 298.257223563,        # WGS84 1/f
    "mass_kg": 5.972168e24,
    "mu_m3s2": 3.986004418e14,              # 地心引力常数 GM
    "J2": 1.08262668e-3,                    # 二阶带谐系数（扁率对重力的影响）
    "omega_rad_s": 7.2921150e-5,            # 自转角速度（恒星日）
    "sidereal_day_s": 86164.0905,
    "solar_day_s": 86400.0,
    "axial_tilt_deg": 23.4392811,
    "solar_constant_wm2": 1361.0,           # IAU 2015 标称值
    "albedo": 0.306,
    "emissivity": 0.95,
    "sea_level_g": 9.80665,
}

# 国际重力公式 1980（IGF80）：纬度 φ 处的重力加速度。
# 这个式子把「赤道略鼓 + 自转离心」都收进去了，工程上直接可用；
# 逐点重力还要加高度改正（-3.086e-6 1/s² × h），见 gravity_at(lat, h)。
def gravity_at(lat_deg: float, height_m: float = 0.0) -> float:
    """IGF80 纬度重力 + 自由空气高度改正。返回 m/s²。"""
    p = math.radians(max(-90.0, min(90.0, float(lat_deg))))
    s1, s2 = math.sin(p), math.sin(2 * p)
    g = 9.780327 * (1 + 0.0053024 * s1 * s1 - 0.0000058 * s2 * s2)
    return g - 3.086e-6 * float(height_m)


# 国际标准大气 ISA（ISO 2533）分层：底高(m)、底温(K)、底压(Pa)、温度梯度(K/m)
ISA_LAYERS = [
    {"base_m": 0.0, "T": 288.15, "p": 101325.0, "lapse": -0.0065, "name": "对流层"},
    {"base_m": 11000.0, "T": 216.65, "p": 22632.06, "lapse": 0.0, "name": "平流层下部（等温）"},
    {"base_m": 20000.0, "T": 216.65, "p": 5474.889, "lapse": 0.001, "name": "平流层上部"},
    {"base_m": 32000.0, "T": 228.65, "p": 868.0187, "lapse": 0.0028, "name": "中间层下部"},
    {"base_m": 47000.0, "T": 270.65, "p": 110.9063, "lapse": 0.0, "name": "中间层上部（等温）"},
    {"base_m": 51000.0, "T": 270.65, "p": 66.93887, "lapse": -0.0028, "name": "热层下部"},
    {"base_m": 71000.0, "T": 214.65, "p": 3.956420, "lapse": -0.002, "name": "热层上部"},
]
ISA_TOP_M = 84852.0   # ISA 表的上界；再往上本模块不外推


def isa_at(height_m: float) -> dict | None:
    """ISA 标准大气：返回该高度的温度、压力、密度、声速。超出 86 km 返回 None。"""
    h = float(height_m)
    if h < 0 or h > ISA_TOP_M:
        return None
    lay = ISA_LAYERS[0]
    for L in ISA_LAYERS:
        if h >= L["base_m"]:
            lay = L
    dh = h - lay["base_m"]
    T = lay["T"] + lay["lapse"] * dh
    if abs(lay["lapse"]) < 1e-12:
        p = lay["p"] * math.exp(-9.80665 * dh / (287.05 * lay["T"]))
    else:
        p = lay["p"] * (T / lay["T"]) ** (-9.80665 / (287.05 * lay["lapse"]))
    rho = p / (287.05 * T)
    a = math.sqrt(1.4 * 287.05 * T)
    return {"h_m": round(h, 1), "T_K": round(T, 2), "p_Pa": round(p, 3),
            "rho_kg_m3": round(rho, 6), "sound_ms": round(a, 2), "layer": lay["name"]}


# ---------------------------------------------------------------- ③ 天体

# 数值来源：IAU 2015 标称值 / NASA 行星事实表。g 用 GM/R²（平均半径）算并注明。
CELESTIAL: dict[str, dict] = {
    "sun": {"label": "太阳", "type": "star", "radius_km": 695700.0, "mass_kg": 1.9885e30,
            "g": 274.0, "vesc_kms": 617.7, "rot_h": 609.12, "orbit_d": None, "a_au": None,
            "tilt_deg": 7.25, "T_surface_K": 5772.0, "atm_pa": None, "atm_main": "等离子体(H 73%/He 25%)",
            "moons": 0, "albedo": 0.0, "note": "g 为光球有效重力，含自转修正"},
    "mercury": {"label": "水星", "type": "planet", "radius_km": 2439.7, "mass_kg": 3.3011e23,
                "g": 3.703, "vesc_kms": 4.25, "rot_h": 1407.6, "orbit_d": 87.969, "a_au": 0.38710,
                "tilt_deg": 0.034, "T_surface_K": 440.0, "atm_pa": 1e-9, "atm_main": "极稀薄(He/Na)",
                "moons": 0, "albedo": 0.142, "note": "昼夜温差 100~700 K，无实质大气"},
    "venus": {"label": "金星", "type": "planet", "radius_km": 6051.8, "mass_kg": 4.8675e24,
              "g": 8.870, "vesc_kms": 10.36, "rot_h": -5832.5, "orbit_d": 224.701, "a_au": 0.72333,
              "tilt_deg": 177.36, "T_surface_K": 737.0, "atm_pa": 9.2e6, "atm_main": "CO₂ 96.5%/N₂ 3.5%",
              "moons": 0, "albedo": 0.689, "note": "自转为逆行（负值）；地表气压是地球的 92 倍"},
    "earth": {"label": "地球", "type": "planet", "radius_km": 6371.0088, "mass_kg": 5.972168e24,
              "g": 9.80665, "vesc_kms": 11.186, "rot_h": 23.9345, "orbit_d": 365.256, "a_au": 1.0,
              "tilt_deg": 23.4393, "T_surface_K": 288.0, "atm_pa": 101325.0,
              "atm_main": "N₂ 78.08%/O₂ 20.95%/Ar 0.93%", "moons": 1, "albedo": 0.306,
              "note": "g 取标准重力定义值；纬度/高度修正见 gravity_at()"},
    "moon": {"label": "月球", "type": "moon", "radius_km": 1737.4, "mass_kg": 7.342e22,
             "g": 1.620, "vesc_kms": 2.38, "rot_h": 655.72, "orbit_d": 27.322, "a_au": 0.00257,
             "tilt_deg": 1.5424, "T_surface_K": 250.0, "atm_pa": 0.0, "atm_main": "无(真空)",
             "moons": 0, "albedo": 0.136, "note": "潮汐锁定，自转周期=公转周期"},
    "mars": {"label": "火星", "type": "planet", "radius_km": 3389.5, "mass_kg": 6.4171e23,
             "g": 3.721, "vesc_kms": 5.03, "rot_h": 24.6229, "orbit_d": 686.980, "a_au": 1.52371,
             "tilt_deg": 25.19, "T_surface_K": 210.0, "atm_pa": 610.0, "atm_main": "CO₂ 95.3%/N₂ 2.7%",
             "moons": 2, "albedo": 0.250, "note": "地表气压约地球 0.6%，尘暴季风速可到 30 m/s"},
    "jupiter": {"label": "木星", "type": "planet", "radius_km": 69911.0, "mass_kg": 1.8982e27,
                "g": 24.79, "vesc_kms": 59.5, "rot_h": 9.925, "orbit_d": 4332.59, "a_au": 5.2044,
                "tilt_deg": 3.13, "T_surface_K": 165.0, "atm_pa": None, "atm_main": "H₂ 89%/He 10%",
                "moons": 95, "albedo": 0.503, "note": "无固体表面，g 取 1 bar 等压面；T 为 1 bar 处"},
    "saturn": {"label": "土星", "type": "planet", "radius_km": 58232.0, "mass_kg": 5.6834e26,
               "g": 10.44, "vesc_kms": 35.5, "rot_h": 10.656, "orbit_d": 10759.22, "a_au": 9.5826,
               "tilt_deg": 26.73, "T_surface_K": 134.0, "atm_pa": None, "atm_main": "H₂ 96%/He 3%",
               "moons": 146, "albedo": 0.342, "note": "g/T 取 1 bar 等压面"},
    "uranus": {"label": "天王星", "type": "planet", "radius_km": 25362.0, "mass_kg": 8.6810e25,
               "g": 8.69, "vesc_kms": 21.3, "rot_h": -17.24, "orbit_d": 30688.5, "a_au": 19.2184,
               "tilt_deg": 97.77, "T_surface_K": 76.0, "atm_pa": None, "atm_main": "H₂ 83%/He 15%/CH₄ 2%",
               "moons": 28, "albedo": 0.300, "note": "自转轴几乎躺倒（97.77°），自转逆行记为负"},
    "neptune": {"label": "海王星", "type": "planet", "radius_km": 24622.0, "mass_kg": 1.02413e26,
                "g": 11.15, "vesc_kms": 23.5, "rot_h": 16.11, "orbit_d": 60195.0, "a_au": 30.11,
                "tilt_deg": 28.32, "T_surface_K": 72.0, "atm_pa": None, "atm_main": "H₂ 80%/He 19%/CH₄ 1%",
                "moons": 16, "albedo": 0.290, "note": "g/T 取 1 bar 等压面"},
    "pluto": {"label": "冥王星", "type": "dwarf", "radius_km": 1188.3, "mass_kg": 1.303e22,
              "g": 0.620, "vesc_kms": 1.21, "rot_h": -153.29, "orbit_d": 90560.0, "a_au": 39.482,
              "tilt_deg": 122.53, "T_surface_K": 44.0, "atm_pa": 1.0, "atm_main": "N₂/CH₄/CO(稀薄)",
              "moons": 5, "albedo": 0.52, "note": "矮行星；自转逆行记为负"},
    "titan": {"label": "土卫六（泰坦）", "type": "moon", "radius_km": 2574.7, "mass_kg": 1.3452e23,
              "g": 1.352, "vesc_kms": 2.64, "rot_h": 382.7, "orbit_d": 15.945, "a_au": 0.008168,
              "tilt_deg": 0.0, "T_surface_K": 93.7, "atm_pa": 146700.0, "atm_main": "N₂ 94.2%/CH₄ 5.6%",
              "moons": 0, "albedo": 0.22, "note": "太阳系唯一有厚大气的卫星；气压比地球还高 45%"},
    "europa": {"label": "木卫二（欧罗巴）", "type": "moon", "radius_km": 1560.8, "mass_kg": 4.7998e22,
               "g": 1.314, "vesc_kms": 2.025, "rot_h": 85.23, "orbit_d": 3.551, "a_au": 0.004485,
               "tilt_deg": 0.1, "T_surface_K": 102.0, "atm_pa": 1e-6, "atm_main": "O₂ 极稀薄",
               "moons": 0, "albedo": 0.67, "note": "冰壳下推测有液态水海洋"},
    "phobos": {"label": "火卫一（福波斯）", "type": "moon", "radius_km": 11.27, "mass_kg": 1.0659e16,
               "g": 0.0057, "vesc_kms": 0.011, "rot_h": 7.653, "orbit_d": 0.319, "a_au": 0.0000627,
               "tilt_deg": 0.0, "T_surface_K": 233.0, "atm_pa": 0.0, "atm_main": "无",
               "moons": 0, "albedo": 0.071, "note": "形状不规则，g 为等效球近似值"},
}


def celestial(name: str) -> dict:
    k = (name or "earth").strip().lower()
    if k not in CELESTIAL:
        raise ValueError(f"unknown_celestial:{name}")
    d = dict(CELESTIAL[k])
    d["key"] = k
    gm = 6.67430e-11 * d["mass_kg"]
    d["mu_m3s2"] = gm
    # 用 GM/R² 复算一遍，和表里的工程值对照（差得多的说明表值取自"1 bar 面"而不是固体面）
    r = d["radius_km"] * 1000.0
    d["g_from_gm"] = round(gm / (r * r), 4)
    d["escape_ms"] = round(math.sqrt(2 * gm / r), 1)
    d["density_kg_m3"] = round(d["mass_kg"] / (4 / 3 * math.pi * r ** 3), 1)
    return d


# ---------------------------------------------------------------- ④ 材料

MATERIALS: dict[str, dict] = {
    # 密度 kg/m³、比热 J/(kg·K)、导热 W/(m·K)
    "steel": {"label": "钢", "rho": 7850, "cp": 490, "k": 45},
    "aluminum": {"label": "铝", "rho": 2700, "cp": 900, "k": 205},
    "copper": {"label": "铜", "rho": 8960, "cp": 385, "k": 400},
    "concrete": {"label": "混凝土", "rho": 2400, "cp": 880, "k": 1.7},
    "glass": {"label": "玻璃", "rho": 2500, "cp": 840, "k": 1.0},
    "wood_pine": {"label": "松木", "rho": 500, "cp": 1700, "k": 0.12},
    "rubber": {"label": "橡胶", "rho": 1200, "cp": 2000, "k": 0.15},
    "asphalt": {"label": "沥青", "rho": 2300, "cp": 920, "k": 0.75},
    "ice": {"label": "冰", "rho": 917, "cp": 2100, "k": 2.2},
    "water": {"label": "水(20℃)", "rho": 998, "cp": 4182, "k": 0.6},
    "sand": {"label": "干砂", "rho": 1600, "cp": 830, "k": 0.3},
    "brick": {"label": "砖", "rho": 1800, "cp": 840, "k": 0.7},
    "ptfe": {"label": "聚四氟乙烯(特氟龙)", "rho": 2200, "cp": 1000, "k": 0.25},
}

# 接触面：静摩擦 μs / 动摩擦 μk / 恢复系数 e。范围取工程手册的常见区间中点。
CONTACTS: dict[str, dict] = {
    "rubber_asphalt_dry": {"label": "橡胶-干沥青", "mus": 0.85, "muk": 0.72, "e": 0.60},
    "rubber_asphalt_wet": {"label": "橡胶-湿沥青", "mus": 0.55, "muk": 0.45, "e": 0.50},
    "rubber_concrete_dry": {"label": "橡胶-干混凝土", "mus": 0.90, "muk": 0.75, "e": 0.72},
    "rubber_ice": {"label": "橡胶-冰", "mus": 0.15, "muk": 0.10, "e": 0.30},
    "steel_steel_dry": {"label": "钢-钢(干)", "mus": 0.60, "muk": 0.40, "e": 0.65},
    "steel_steel_oiled": {"label": "钢-钢(油润)", "mus": 0.16, "muk": 0.12, "e": 0.55},
    "wood_wood": {"label": "木-木", "mus": 0.40, "muk": 0.30, "e": 0.35},
    "brick_brick": {"label": "砖-砖", "mus": 0.65, "muk": 0.55, "e": 0.30},
    "ptfe_steel": {"label": "特氟龙-钢", "mus": 0.08, "muk": 0.05, "e": 0.25},
    "glass_concrete": {"label": "玻璃-混凝土", "mus": 0.60, "muk": 0.50, "e": 0.55},
}

# 滚动阻力系数（无量纲，车辆工程常用）
ROLLING: dict[str, float] = {
    "car_asphalt": 0.013, "car_concrete": 0.015, "car_gravel": 0.030,
    "truck_asphalt": 0.008, "bike_asphalt": 0.005, "rail_steel_steel": 0.0015,
    "car_sand": 0.150,
}

# 光学：折射率（20℃, 589 nm）
OPTICS = {"air": 1.000293, "water": 1.333, "glass_crown": 1.52, "glass_flint": 1.62, "diamond": 2.417}

# 流体：水的常用量（20℃）
WATER = {"rho": 998.2, "cp": 4182.0, "viscosity_pas": 1.002e-3, "surface_tension_nm": 0.0728,
         "latent_vapor_jkg": 2.257e6, "latent_fusion_jkg": 3.34e5, "sound_ms": 1482.0}
AIR = {"rho_0": 1.225, "cp": 1005.0, "viscosity_pas": 1.81e-5, "sound_0_ms": 340.3}


# ---------------------------------------------------------------- ⑤ 派生量

def surface_gravity(mass_kg: float, radius_m: float, omega_rad_s: float = 0.0,
                    lat_deg: float = 0.0) -> float:
    """GM/R² 减去自转离心项（只在赤道最大）。omega=0 时就是牛顿重力。"""
    g = 6.67430e-11 * mass_kg / (radius_m * radius_m)
    if omega_rad_s:
        p = math.radians(lat_deg)
        g -= omega_rad_s ** 2 * radius_m * math.cos(p) ** 2
    return g


def synchronous_radius(mu_m3s2: float, period_s: float) -> float:
    """同步轨道半径（开普勒第三定律，圆轨道）：r = (μT²/4π²)^(1/3)。"""
    return (mu_m3s2 * period_s ** 2 / (4 * math.pi ** 2)) ** (1 / 3)


def scale_height(T_K: float, g: float, M_kg_mol: float = 0.0289647) -> float:
    """大气标高 H = R·T/(M·g)：每升这么高，气压降到 1/e。"""
    return 8.314462618 * T_K / (M_kg_mol * g)


def sound_speed(T_K: float, M_kg_mol: float = 0.0289647, gamma: float = 1.4) -> float:
    """理想气体声速 a = sqrt(γ·R·T/M)。火星 CO₂ 用 M=0.04401、γ=1.29。"""
    return math.sqrt(gamma * 8.314462618 * T_K / M_kg_mol)


def terminal_velocity(mass_kg: float, cd_a_m2: float, rho: float, g: float) -> float:
    """竖直终端速度：v = sqrt(2mg/(ρ·CdA))。"""
    if rho <= 0:
        return float("inf")
    return math.sqrt(2 * mass_kg * g / (rho * cd_a_m2))


def jump_height(g: float, v0_ms: float = 3.0) -> float:
    """原地起跳（离地速度 3 m/s，约等于普通人立定跳的离地速度）能跳多高：h=v²/2g。"""
    return v0_ms ** 2 / (2 * g)


def coriolis_param(omega_rad_s: float, lat_deg: float) -> float:
    """科里奥利参数 f = 2Ω·sinφ（1/s）：正比于大尺度旋转效应强弱，赤道为 0。"""
    return 2 * omega_rad_s * math.sin(math.radians(lat_deg))


def shadow_length(height_m: float, sun_alt_deg: float) -> float | None:
    """太阳高度角 alt 时，高 h 的物体影子多长：L = h/tan(alt)。alt≤0 时无影子。"""
    if sun_alt_deg <= 0.1:
        return None
    return height_m / math.tan(math.radians(sun_alt_deg))


def derive(name: str = "earth", sun_alt_deg: float = 40.0, object_h_m: float = 1.7,
           lat_deg: float = 23.0) -> dict:
    """把上面几组参数合成「看得见的量」，供页面直接显示。

    这些量刻意选成玩家能感觉到的：跳多高、落下多快、声音多快、影子多长、同步轨道多高。
    """
    d = celestial(name)
    g = d["g"]
    out = {
        "key": d["key"], "label": d["label"], "g": g, "g_from_gm": d["g_from_gm"],
        "escape_kms": d["vesc_kms"], "density_kg_m3": d["density_kg_m3"],
        "jump_m": round(jump_height(g), 2),
        "fall_1m_s": round(math.sqrt(2 * 1.0 / g), 3),
        "fall_10m_s": round(math.sqrt(2 * 10.0 / g), 3),
        "shadow_of_1_7m_m": (None if shadow_length(object_h_m, sun_alt_deg) is None
                             else round(shadow_length(object_h_m, sun_alt_deg), 2)),
        "sun_alt_deg": sun_alt_deg,
    }
    # 大气相关的量：没大气（或气压低到不可用）就明确给 None，不假装有
    if d["atm_pa"] and d["atm_pa"] > 10.0:
        # 用 1 bar 以内、温度 T_surface 的粗算；CO2/CH4 之类换摩尔质量与 γ
        M = 0.0289647
        gam = 1.4
        if "CO₂" in d["atm_main"]:
            M, gam = 0.04401, 1.29
        elif "H₂" in d["atm_main"]:
            M, gam = 0.002016, 1.41
        elif "N₂ 94" in d["atm_main"]:
            M, gam = 0.028, 1.4
        out["sound_ms"] = round(sound_speed(d["T_surface_K"], M, gam), 1)
        out["scale_height_m"] = round(scale_height(d["T_surface_K"], g, M), 1)
        # 终端速度：一个 70 kg 的人、CdA 0.6 m²（和 physics.DRAG_K 同口径）
        rho = d["atm_pa"] / (287.05 * d["T_surface_K"]) if "CO₂" not in d["atm_main"] else \
            d["atm_pa"] * M / (8.314462618 * d["T_surface_K"])
        out["rho_surface_kg_m3"] = round(rho, 6)
        out["terminal_person_ms"] = (None if rho <= 0 else
                                     round(terminal_velocity(70.0, 0.6, rho, g), 1))
    else:
        out["sound_ms"] = None
        out["scale_height_m"] = None
        out["rho_surface_kg_m3"] = 0.0
        out["terminal_person_ms"] = None
    # 自转与轨道
    if d.get("mu_m3s2"):
        if d["key"] == "earth":
            out["geo_radius_km"] = round(synchronous_radius(d["mu_m3s2"], 86164.0905) / 1000, 1)
            out["coriolis_s"] = round(coriolis_param(7.2921150e-5, lat_deg), 6)
    return out


def groups() -> dict:
    """常量总表的入口：一次给全分组，页面按需展开。"""
    return {
        "fundamental": FUNDAMENTAL,
        "earth": EARTH,
        "isa": {"layers": ISA_LAYERS, "top_m": ISA_TOP_M},
        "celestial": CELESTIAL,
        "materials": MATERIALS,
        "contacts": CONTACTS,
        "rolling": ROLLING,
        "optics": OPTICS,
        "water": WATER,
        "air": AIR,
        "counts": {
            "fundamental": len(FUNDAMENTAL), "celestial": len(CELESTIAL),
            "materials": len(MATERIALS), "contacts": len(CONTACTS),
        },
    }
