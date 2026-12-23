"""R68：尺度感与地表物理标定。

两条都是"上帝视角"的自证：
1. 星球之间要有比例尺 —— 没有它，"1.6 万 km" 只是一串数字；
2. 地表载具要有坡道、轮胎摩擦圆、悬挂姿态 —— 之前是"贴地滑行"，
   爬 30° 坡和跑平路一个加速度，最不像真车。
"""
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return io.open(ROOT / rel, encoding="utf-8").read()


def test_scale_bar_uses_camera_geometry():
    s = _read("hud/universe3d.html")
    assert "function updateScaleBar()" in s
    fn = s[s.index("function updateScaleBar()"):][:2000]
    # px/单位 = (H/2) / (tan(fov/2) · 距离)，再除以 KM_PER_U 换成 km
    assert "Math.tan(fov / 2)" in fn
    assert "pxPerU / KM_PER_U" in fn
    # 刻度取 1/2/5×10^n，保证数字人读得懂
    assert "SCALE_NICE" in fn and "Math.log10" in fn
    # 轨道相机看的是锁定星体，不是飞船
    assert "viewOrbit.target ||" in fn
    # 每帧更新 + 地表模式隐藏（地表有自己的米制 HUD）
    assert "updateScaleBar();" in s
    assert "body.surface-mode .scalebar{display:none}" in s
    assert 'id="scaleBar"' in s


def test_vehicle_has_slope_gravity_component():
    s = _read("hud/universe3d.html")
    car = s[s.index("function stepCar(dt)"):][:2600]
    # R69：坡道不再沿车头取两点，改为四轮采样的前后轴高差（见 test_r69_*）
    assert "const slope = rig.slope" in car
    assert "groundY(" in s[s.index("function wheelRig(car)"):][:1600]
    # 上坡吃速度、下坡还给车：沿坡方向的重力分量
    assert "car.v -= ph.g * Math.sin(slope) * dt" in car
    assert "car.slope = slope" in car
    # 滚阻用重力法向分量，不是固定 1.2
    assert "Math.cos(slope)" in car


def test_friction_circle_limits_lateral_acceleration():
    s = _read("hud/universe3d.html")
    car = s[s.index("function stepCar(dt)"):][:3600]
    assert "const latMax = Math.max(0.6, mu * ph.g" in car, "横向极限 = μ·g·cosθ"
    assert "latNeed > latMax" in car
    assert "car.slip" in car, "超出抓地要标记打滑（HUD 会显示）"
    assert "car.latG" in car, "横向 g 要能被读到，否则没法标定"
    # 推头：转向角速度被压回抓地极限
    assert "latMax / Math.abs(car.v)" in car


def test_suspension_pitch_roll_follows_ground():
    s = _read("hud/universe3d.html")
    car = s[s.index("function stepCar(dt)"):][:5200]
    assert "car.pitch" in car and "car.roll" in car
    assert "rotation.x = car.pitch" in car and "rotation.z = car.roll" in car
    # 一阶低通，不能瞬贴坡面
    assert "Math.min(1, dt * 6)" in car


def test_hud_exposes_slope_and_lateral_g():
    s = _read("hud/universe3d.html")
    assert 'id="surfSlope"' in s and 'id="surfLatG"' in s
    hud = s[s.index("function updateSurfaceHud()"):][:3600]
    assert "Math.tan(sl) * 100" in hud, "坡度用百分比，开车的人都看百分比"
    assert "carNow.latG" in hud and "打滑" in hud


def test_deep_link_drive_is_idempotent_and_can_hold_keys():
    s = _read("hud/universe3d.html")
    # ?drive=1 由 stepSurface 兜底补挂挡，不再依赖一次性 setTimeout 轮询
    assert "const wantDrive = !!driveQuery.get('drive')" in s
    assert "holdKeys" in s
    assert "if (wantDrive && !surface.driving && surface.car)" in s
    assert "for (const k of holdKeys) keys.add(k)" in s
