"""R72：跑道 + 风场（把"能飞"补到"能起飞/能进近/能滑跑"）。

本轮自检找出的三个真问题（都在这一轮修掉）：
1. **风永远是 0**：物理内核的 `default_wind` 是三维向量 `[x,y,z]`（对齐 `wind_ms` 的定义），
   页面却按标量 `Number([...])` 解析 → NaN → 0。表现是 HUD 永远"无风"，侧风进近根本不存在。
2. **接地段只会减速**：`air.grounded` 分支只有 -2.2 m/s² 的减速，没有推力、没有抬轮，
   所以"跑道"只能用来落地、永远起飞不了；而起飞初态又正好悬在跑道正上方 200 m。
3. **HUD 说"在跑道上"时其实在 200 m 高空**：`runwayInfo` 只做水平投影判定，
   读起来像已经落上了。改成离地 >12 m 报"跑道上方"，接地滑跑才报"滑跑…剩余…"。

顺带修掉：地表档的提示气泡压住详情卡标题（挪到按钮条上方）。
"""
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _hud() -> str:
    return io.open(ROOT / "hud/universe3d.html", encoding="utf-8").read()


def _fn(s: str, name: str, size: int = 4000) -> str:
    i = s.index("function " + name)
    return s[i:i + size]


def test_runway_geometry_is_metric_and_real_size():
    s = _hud()
    assert "const RWY = { cx: 0, cz: -1150, len: 900, wid: 30, hdg: Math.PI }" in s, \
        "900 m × 30 m 是通航机场跑道量级，米制"
    b = _fn(s, "buildAirfield(group)", 16000)   # R73/R74 加了平台、灯、塔台、机库，函数变长
    assert "BoxGeometry(RWY.wid, 0.3, RWY.len)" in b, "道面用实体板（不是贴图）"
    assert "0xffd166" in b, "边灯自发光，夜里也认得出跑道"
    assert "surface.airfield = g" in b


def test_airfield_is_built_with_the_surface_scene():
    s = _hud()
    assert "buildAirfield(detail);" in s
    i_course = s.index("buildCourse(detail);")
    i_field = s.index("buildAirfield(detail);")
    assert i_course < i_field, "跑道要在城市之后、同一档 detail 里建"


def test_runway_info_projects_along_and_cross():
    s = _hud()
    r = _fn(s, "runwayInfo(x, z)", 1200)
    assert "along" in r and "lat" in r and "remaining" in r and "distToThreshold" in r
    assert "Math.abs(along) <= halfL" in r and "Math.abs(lat) <= halfW" in r, \
        "在跑道面上 = 纵向 ±450 m 且横向 ±15 m"
    assert "fx" in r and "fz" in r, "要给机头对齐用的前向单位矢量"


def test_runway_platform_is_graded_into_terrain():
    s = _hud()
    assert "function terrainBaseRaw(x, z)" in s, "原始地貌单独一层，平整带不能自引用"
    pad = _fn(s, "rwyPadElevation()", 1800)
    # R73：标高改成"平台范围内原始地形最高点 + 2.4 m"（填方场坪），
    # 因为取平均值时围界外的高顶点会被粗三角面架到跑道上空，把跑道整条盖掉。
    assert "terrainBaseRaw(x, z) + terrainCurve(x, z)" in pad, "标高必须取未平整的原始地形"
    assert "hi + 2.4" in pad, "场坪高出原始地形最高点 2.4 m，几何上不可能被地形盖住"
    # R75：高度收敛到 surfaceHeight() 一个入口；terrainBase 只是"去掉曲率的那一层"
    assert "function surfaceHeight(x, z)" in s, "地面高度必须只有一个真值来源"
    assert "if (w >= 1) return rwyPadElevation();" in s, "硬平台内就是场坪标高，不叠曲率"
    assert "return lerp(raw, rwyPadElevation(), w);" in s, "边缘连续过渡"
    p = _fn(s, "runwayPadW(x, z)", 700)
    assert "PAD_HARD_W" in p and "PAD_HARD_L" in p and "PAD_FADE" in p, \
        "硬平台范围要比一个极坐标三角面宽，否则又会架桥"


def test_wind_is_parsed_as_vector_not_scalar():
    s = _hud()
    w = _fn(s, "setWind(w)", 1600)
    assert "Array.isArray(w)" in w and "w[0]" in w and "w[2]" in w, \
        "物理内核给的是 [x,y,z]，按分量读，不能再 Number([...])"
    assert "Math.hypot(vx, vz)" in w, "speed 是合矢量大小"
    assert "WIND_OVERRIDE" in w, "?wind=N 可覆盖行星风（验收/演示用）"


def test_planet_wind_defaults_are_physical():
    import app.physics as P

    earth = P.PLANETS["earth"]["default_wind"]
    moon = P.PLANETS["moon"]["default_wind"]
    mars = P.PLANETS["mars"]["default_wind"]
    assert len(earth) == 3 and (earth[0] ** 2 + earth[2] ** 2) ** 0.5 > 1.0, \
        "地球常态风不该是静风，否则侧风进近无从谈起"
    assert moon == [0.0, 0.0, 0.0], "月球没有大气，风恒为 0"
    assert mars[0] > earth[0], "火星尘暴季常态风比地球大"
    env = P.env_for("earth")
    assert env["wind_ms"] == [float(x) for x in earth]


def test_grounded_branch_has_thrust_and_liftoff():
    s = _hud()
    step = _fn(s, "stepAir(dt)", 7000)
    g = step[step.index("if (air.grounded) {"):step.index("// 杆量：W/S 俯仰")]
    assert "AIR_TMAX / AIR_MASS" in g, "接地段要有推力加速度（否则永远起飞不了）"
    assert "keys.has('brake') ? 7.5 : 0" in g, "刹车才是 7.5 m/s²"
    assert "air.v > vr && air.thr > 0.5" in g, "抬轮速度用本星 Vr（R74 起按重力缩放）且油门在线"
    assert "air.takeoffAssist = 4" in g, "离地后 4 s 抬轮引导，否则松杆就拍回跑道"
    assert "air.grounded = false; air.onRwy = false;" in g, "抬轮即转入飞行分支"


def test_touchdown_idles_throttle_and_keeps_rollout():
    s = _hud()
    step = _fn(s, "stepAir(dt)", 7000)
    t = step[step.index("const vsLimit"):]
    assert "air.thr = Math.min(air.thr, 0.05)" in t, \
        "接地必须收油门，否则滑跑段会被推力重新推过抬轮速度又飞起来"
    assert "air.grounded = true; air.onRwy = true;" in t
    assert "stopAir(true)" in t, "停稳后再交回地面档"
    assert "rwy.on ? -4.2 : -3.6" in t, "跑道比草地宽容 0.6 m/s"


def test_hud_separates_runway_above_from_rollout():
    s = _hud()
    assert 'id="airRwy"' in s and 'id="airWind"' in s
    u = _fn(s, "updateSurfaceHud()", 9000)
    assert "跑道上方" in u and "滑跑 " in u, "高空过顶 ≠ 已接地"
    assert "侧风" in u and ("逆风" in u), "风要分解成侧风 / 逆风"
    assert "air.gs" in u, "空速与地速要分开显示（风致漂移）"


def test_deep_links_for_wind_approach_and_takeoff():
    s = _hud()
    assert "driveQuery.has('wind')" in s
    assert "driveQuery.get('approach')" in s
    assert "driveQuery.get('takeoff')" in s
    start = _fn(s, "startAir()", 2200)
    assert "RWY_APPROACH" in start and "1200" in start, "进近摆在入口外 1.2 km 的 3° 下滑道"
    assert "TAKEOFF_DEMO" in start and "air.thr = 1" in start, "起飞从跑道头满油门"


def test_toast_does_not_cover_surface_card():
    s = _hud()
    assert "body.surface-mode .toast" in s, "地表档提示气泡要让开详情卡"
    i = s.index("body.surface-mode .toast")
    css = s[i:i + 200]
    assert "bottom" in css and "top:auto" in css
