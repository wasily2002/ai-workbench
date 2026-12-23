"""R70：飞行档（微软飞行模拟那一档的最小可用切片）。

自检发现的缺口：宇宙—星球—地面三级里，只有地面有载具。
"飞行"是愿景点名的档位，也是把「上帝视角 ↔ 第一人称」连起来的那一环。

做法守两条：
1. 力必须按物理来（升力 L = ½ρv²S·CL、失速迎角、协调转弯 ω = g·tanφ/v），
   不能直接改位置假装在飞；
2. 与地面档共用同一份物理内核（g / air_density）与同一套相机、深链、HUD 网格。
"""
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _hud() -> str:
    return io.open(ROOT / "hud/universe3d.html", encoding="utf-8").read()


def _fn(s: str, name: str, size: int = 4000) -> str:
    i = s.index("function " + name)
    return s[i:i + size]


def test_aircraft_is_real_world_scale():
    s = _hud()
    line = [l for l in s.splitlines() if "AIR_WING_S =" in l][0]
    assert "AIR_WING_S = 16.2" in line, "翼面积 16.2 m²（塞斯纳 172 级）"
    assert "AIR_MASS = 1043" in line, "质量 1043 kg"
    assert "AIR_TMAX = 3600" in line
    assert "AIR_A_STALL = 0.26" in s, "失速迎角 ≈ 15°"


def test_aircraft_mesh_has_real_dimensions():
    s = _hud()
    m = _fn(s, "planeMesh()", 2600)
    assert "BoxGeometry(11, 0.16, 1.6)" in m, "翼展 11 m（172 翼展 11.0 m）"
    assert "BoxGeometry(1.1, 1.25, 8.3)" in m, "机身长 8.3 m（172 全长 8.28 m）"
    assert "prop" in m and "fin" in m


def test_lift_drag_stall_are_physical():
    s = _hud()
    a = _fn(s, "stepAir(dt)", 16000)   # R74 接地段变长（Vr 缩放），切片要够
    # 动压 → 升力 / 阻力
    assert "0.5 * rho * air.v * air.v" in a
    assert "q * AIR_WING_S * CL" in a and "q * AIR_WING_S * CD" in a
    # 失速：超过临界迎角升力塌 45%
    assert "AIR_A_STALL" in a and "1 - 0.45 * stall" in a
    # 迎角 = 机身俯仰 - 航迹角
    assert "air.pitch - air.gamma" in a
    # 推力随空气密度衰减（高海拔飞不动）
    assert "Math.pow(clamp(rho / 1.225, 0.05, 3), 0.7)" in a
    # 协调转弯：ω = g·tanφ / v
    assert "Math.tan(air.roll)) / Math.max(30, air.v)" in a


def test_aircraft_uses_same_physics_kernel():
    s = _hud()
    a = _fn(s, "stepAir(dt)", 1200)
    assert "surface.phys || { g: 9.80665, air: 1.225 }" in a, "重力/空气来自物理内核，不写死"
    assert "AIR_MASS * ph.g" in a


def test_landing_hands_back_to_ground_tier():
    s = _hud()
    st = _fn(s, "stopAir(landed)", 1600)
    assert "surface.car.x = air.x" in st and "surface.car.z = air.z" in st, "落地交回同一台车、同一坐标"
    a = _fn(s, "stepAir(dt)", 16000)
    # R72 把着陆判据做成跑道感知的：跑道上 -4.2 m/s，草地 -3.6 m/s
    assert "const vsLimit = rwy.on ? -4.2 : -3.6" in a and "air.vs > vsLimit" in a, "着陆判据：下降率 + 姿态"
    assert "Math.abs(air.roll) < 0.22" in a
    assert "air.crashed" in a and "stopAir(true)" in a


def test_camera_has_chase_and_cockpit():
    s = _hud()
    cam = _fn(s, "applySurfaceCamera()", 6000)
    assert "air.on && air.mesh" in cam
    assert "air.mesh.visible = false" in cam, "座舱视角要藏机身，否则看的是箱体内壁"
    assert "const narrow = innerWidth <= 760" in cam, "窄屏详情卡占下半屏，机位要压低"
    # R73：地面档机位收口 —— 原来 back 26+、lift 7.5 会让机身只有几十像素；
    # 现在 back 20+min(10)、lift 2.6/3.4+min(6, agl*0.03)，配合 fov 60+ 保持机身占屏
    assert "air.v * 0.1" in cam or "Math.min(10, air.v * 0.08)" in cam, "追尾距离随速度小幅增大"
    assert "Math.min(6, agl * 0.03)" in cam, "离地越高机位才抬，地面档不吊着看"
    assert "c.updateProjectionMatrix()" in cam, "改 fov 必须更新投影矩阵，否则不起作用"


def test_hud_swaps_to_flight_rows():
    s = _hud()
    assert 'id="airSpd"' in s and 'id="airAlt"' in s and 'id="airVs"' in s and 'id="airAtt"' in s
    assert 'class="srow carrow"' in s and 'class="srow airrow"' in s
    hud = _fn(s, "updateSurfaceHud()", 5200)
    assert "surface.hudAirOn !== airOn" in hud, "行级切换只做一次，别每帧改 style"
    assert "⚠失速" in hud and "油门" in hud


def test_keys_and_buttons_for_flight():
    s = _hud()
    assert "KeyQ: 'yawL', KeyE: 'yawR'" in s, "飞行档方向舵"
    assert "if (e.code === 'KeyT' && surface.mode === 'ground')" in s
    assert 'id="actFly"' in s and "on('actFly'" in s
    assert "fb.textContent = air.on ? '落地（T）' : '起飞（T）'" in s


def test_deep_links_fly_pause_cam():
    s = _hud()
    assert "const wantFly = !!driveQuery.get('fly')" in s
    assert "const holdSim = !!driveQuery.get('pause')" in s
    assert "driveQuery.get('cam')" in s
    warp = s[s.index("function stepSurface(dt)"):s.index("function updateSurfaceHud()")]
    assert "if (air.on) { for (let i = 0; i < n && air.on; i++) stepAir(1 / 60); }" in warp, "warp 复用固定步长"
    assert "if (wantFly && !air.on && surface.car) startAir();" in warp
    assert "if (!holdSim) stepAir(dt);" in warp, "?pause=1 定格"


def test_exit_surface_stops_flight():
    s = _hud()
    ex = _fn(s, "exitSurface()", 700)
    assert "air.on = false; air.mesh = null;" in ex, "回轨道必须停飞，否则下一颗星球沿用旧姿态"
