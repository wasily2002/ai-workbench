"""R69：四轮底盘（真正的轴距/轮距/质心高/弹簧）。

R68 之前的载具只是"一个点贴地"：
- 坡道只沿车头取两点，左右轮压不压石头、车身侧倾多少，全都不知道；
- 油门一脚下去，重量不会往后坐，前轮抓地不变，于是"大油门拐弯不推头"；
- HUD 只有坡度/横向 g，看不出底盘在工作。

R69 换成按真实尺寸采样四轮（轴距 2.7 m / 轮距 1.56 m / 质心高 0.55 m），
再让载荷转移、左右轮荷、车身俯仰侧倾都从这套采样里出。
这些数字全部是米制的真实尺寸，符合"引擎里所有尺寸按真实世界"这条总纲。
"""
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _hud() -> str:
    return io.open(ROOT / "hud/universe3d.html", encoding="utf-8").read()


def _fn(s: str, name: str, size: int = 4000) -> str:
    i = s.index("function " + name)
    return s[i:i + size]


def test_chassis_dimensions_are_real_world_metric():
    s = _hud()
    line = [l for l in s.splitlines() if "CAR_WB =" in l and "const" in l]
    assert line, "底盘尺寸必须是具名常量，不能散落成魔法数"
    decl = line[0]
    for const, value in (
        ("CAR_WB", "2.7"),       # 轴距 m（紧凑型轿车）
        ("CAR_TRACK", "1.56"),   # 轮距 m
        ("CAR_HCG", "0.55"),     # 质心高 m
        ("CAR_KSPRING", "5.2"),  # 弹簧刚度折算（压缩量 → 载荷）
    ):
        assert f"{const} = {value}" in decl, f"{const} 必须是真实米制量"


def test_wheel_rig_samples_four_corners():
    s = _hud()
    rig = _fn(s, "wheelRig(car)")
    # 车头/右向基向量，四角 = 中心 ± 轴距/2 ± 轮距/2
    assert "Math.sin(car.yaw)" in rig and "Math.cos(car.yaw)" in rig
    assert "CAR_WB / 2" in rig and "CAR_TRACK / 2" in rig
    for corner in ("hFL", "hFR", "hRL", "hRR"):
        assert corner in rig
    assert "groundY(" in rig, "每个角都要真采高程场，不能用平面近似"
    # 俯仰 = 前后轴高差 / 轴距；侧倾 = 左右高差 / 轮距
    assert "Math.atan2(front - rear, CAR_WB)" in rig
    assert "Math.atan2(left - right, CAR_TRACK)" in rig
    # 轴荷比、左右载荷比由四轮压缩量归一化得出
    assert "frontShare" in rig and "leftShare" in rig
    assert "loads" in rig


def test_rig_is_cached_so_idle_frames_do_not_recompute():
    s = _hud()
    rig = _fn(s, "wheelRig(car)")
    assert "rigCache" in rig, "原地怠速时不该每帧重算 4 次高程场"
    assert "Math.abs(ck.x - car.x) < 0.05" in rig
    # 换星球/换地形后必须作废，否则会沿用旧城的四轮高度
    assert "rigCache = null;" in s


def test_longitudinal_load_transfer_moves_weight_to_rear():
    s = _hud()
    car = _fn(s, "stepCar(dt)", 3200)
    assert "const accel = dt > 1e-4 ? (car.v - vPrev) / dt : 0" in car
    # ΔFz = m·a·hcg / 轴距 —— 量纲上就是「轴荷比」的无量纲增量
    assert "accel * CAR_HCG / (ph.g * CAR_WB)" in car
    assert "clamp(accel * CAR_HCG / (ph.g * CAR_WB), -0.45, 0.45)" in car
    assert "const frontShare = clamp(rig.frontShare - transfer" in car
    # 加速（accel > 0）→ transfer > 0 → 前轴变轻，符合物理方向
    assert "car.frontShare = frontShare" in car
    # 前轮变轻 → 转向抓地下降（大油门推头）
    assert "steerGrip" in car and "frontShare / 0.5" in car


def test_lateral_limit_uses_left_right_share():
    s = _hud()
    car = _fn(s, "stepCar(dt)", 3600)
    assert "rig.leftShare" in car, "横向极限要看左右轮荷，不能只用总质量"
    assert "mu * ph.g * Math.cos(slope) * latShare" in car


def test_body_attitude_comes_from_four_wheel_delta():
    s = _hud()
    car = _fn(s, "stepCar(dt)", 5200)
    assert "rotation.x = car.pitch" in car and "rotation.z = car.roll" in car
    assert "(-rig.pitch - (car.pitch || 0))" in car
    assert "(-rig.roll + lean" in car
    assert "Math.min(1, dt * 6)" in car, "悬挂姿态要一阶低通，不能瞬时贴坡"
    # 车身高度吃四轮平均 + 压缩量弹跳
    assert "rig.body" in car and "rig.loads" in car
    assert "rig.body + surface.eye" in car


def test_hud_shows_axle_load_and_suspension():
    s = _hud()
    assert 'id="surfAxle"' in s and 'id="surfSusp"' in s
    hud = _fn(s, "updateSurfaceHud()", 3600)
    assert "前 ${Math.round(fs * 100)}% / 后" in hud
    assert "carNow.frontShare" in hud, "HUD 要显示带加速度的实时轴荷，不是静态几何值"
    assert "fmtRad(carNow.pitch)" in hud and "fmtRad(carNow.roll)" in hud
    # -0.00 这种负零对用户没有意义
    assert "function fmtRad(" in s


def test_deep_links_land_and_warp_are_deterministic():
    s = _hud()
    assert "const LAND_FAST = !!driveQuery.get('land')" in s
    # R70 把它收紧到 0.05 s：近乎瞬时落地，截图/分享链接不再赌下潜动画的时长
    assert "if (LAND_FAST) surface.descendSec = 0.05" in s
    assert "warpLeft" in s and "driveQuery.get('warp')" in s
    warp = s[s.index("function stepSurface(dt)"):s.index("function updateSurfaceHud()")]
    assert "stepCar(1 / 60)" in warp, "?warp=N 必须固定步长，同一 URL 同一结果"


def test_drive_deep_link_lives_in_simulation_not_camera():
    s = _hud()
    cam = _fn(s, "applySurfaceCamera()", 700)
    assert "wantDrive" not in cam, "相机函数不该改仿真状态"
    warp = s[s.index("function stepSurface(dt)"):s.index("function updateSurfaceHud()")]
    assert "if (wantDrive && !surface.driving && surface.car)" in warp
