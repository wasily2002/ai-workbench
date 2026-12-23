"""R73：把"跑道看得见、机身看得见、进近有指引"这三件事锁死。

这一轮自检出来的真问题（每个都是先量后修）：

1. **道面沥青整条不显示**，只剩中线虚线和边灯。
   根因不是几何位置，而是**两套标高基准不一致**：
   道面板用 `gy + 0.18`（`groundY = 地形基准 + 星球曲率`），
   平台网格（apron）用 `rwyPadElevation()` 绝对值，
   两者在本场差 0.6 m，道面顶面反而压在平台下面 0.2 m 以上，于是被整块平台盖住。
   修法：`buildAirfield()` 内一律以 `padY` 为基准（`const gy = padY`），
   并且 `groundY()` 在硬平台内直接返回 `rwyPadElevation()`，不再叠曲率。

2. **地形把机场埋掉 / 三角面架桥**：极坐标网格 1 km 半径上一格 50–150 m，
   只压平顶点时三角面会跨过围界把跑道盖在土里。
   修法：硬平台加宽（PAD_HARD_W/L）+ 极坐标地形在围界内**开天窗**（inPadHole）+
   apron 自带细分填洞，并且场坪标高抬到原始地形最高点 +2.4 m（填方场坪）。

3. **地面档追尾机位太远**：机身只有几十像素。修法见 `applySurfaceCamera()`。

4. **进近没有灯**：补 300 m 进近灯列、门槛灯、左侧 4 组 PAPI（高白低红，3° 下滑道）、
   入口「27」编号。

5. **侧风进近没有偏流角读数**：HUD 风行补 `偏流 N°左/右`（crab = atan2(cross, tas)）。
"""
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _hud() -> str:
    return io.open(ROOT / "hud/universe3d.html", encoding="utf-8").read()


def _fn(s: str, name: str, size: int = 4000) -> str:
    i = s.index("function " + name)
    return s[i:i + size]


def test_airfield_uses_one_elevation_datum():
    s = _hud()
    b = _fn(s, "buildAirfield(group)", 1200)
    assert "const padY = rwyPadElevation();" in b
    assert "const gy = padY;" in b, \
        "道面/标线/灯必须与平台网格同一基准，否则道面会被 apron 盖住（R73 真因）"
    slab = _fn(s, "buildAirfield(group)", 9000)
    assert "slab.position.set(RWY.cx, gy + 0.18, RWY.cz)" in slab


def test_ground_y_is_flat_inside_the_apron():
    s = _hud()
    # R75：groundY 只是 surfaceHeight 的别名，场坪内直接返回场坪标高（不叠星球曲率）
    assert "function surfaceHeight(x, z)" in s
    sh = _fn(s, "surfaceHeight(x, z)", 700)
    assert "if (w >= 1) return rwyPadElevation();" in sh, "场坪是平的，不能再叠星球曲率"
    assert "lerp(raw, rwyPadElevation(), w)" in sh, "边缘要连续过渡，不能断层"
    g = _fn(s, "groundY(x, z)", 300)
    assert "return surfaceHeight(x, z);" in g, "groundY 必须是别名，不许再自己算一套"


def test_terrain_has_a_hole_under_the_airfield():
    s = _hud()
    assert "const inPadHole = (x, z) =>" in s
    assert "PAD_HARD_W - 20" in s and "PAD_HARD_L - 20" in s, "天窗比平台小 20 m，边缘压在地形上不出缝"
    t = _fn(s, "buildPolarTerrain", 9000)
    assert "if (inPadHole(" in t, "极坐标地形在围界内不发射三角面，改由 apron 填洞"


def test_apron_mesh_fills_the_hole():
    s = _hud()
    b = _fn(s, "buildAirfield(group)", 9000)
    assert "new THREE.PlaneGeometry(AW, AL, 12, 30)" in b, "平台自带细分，才能在边缘做裙边"
    assert "lerp(Math.min(terr, padY - 1.2), padY + 0.02, k)" in b
    assert "polygonOffset:" not in b and "polygonOffsetFactor:" not in b, \
        "不能用 polygonOffset：负偏移会让平台压过只高 0.2 m 的道面，跑道整条消失（实测复现过）"


def test_airfield_rebuilds_when_terrain_moves():
    s = _hud()
    assert "function syncAirfield(dt)" in s
    sy = _fn(s, "syncAirfield(dt)", 1600)
    assert "surface.airfieldY" in sy and "Math.abs(" in sy, "标高差超过阈值就重建，避免行星数据异步到达后永久错位"
    assert "0.25" in sy


def test_runway_has_edges_dashes_and_approach_lights():
    s = _hud()
    b = _fn(s, "buildAirfield(group)", 9000)
    assert "RWY.wid / 2 - 0.9" in b, "跑道两侧要有边线（30 m 宽真跑道必有）"
    assert "appM" in b and "emissiveIntensity: 1.6" in b, "进近灯列是自发光白灯"
    assert "rwyEntryZ + i * 30" in b, "入口外每 30 m 一组，共 300 m"
    assert "0x35d07f" in b, "门槛灯前两盏是绿的（真跑道同款）"
    assert "surface.papiMats" in b and "papiMats" in b


def test_papi_colour_follows_glidepath():
    s = _hud()
    u = _fn(s, "updateSurfaceHud()", 9000)
    assert "Math.tan(3 * Math.PI / 180)" in u, "3° 下滑道"
    assert "0xff2b2b" in u, "低于下滑道亮红"
    assert "white" in u and "papiMats" in u


def test_head_wind_reports_crab_angle():
    s = _hud()
    u = _fn(s, "updateSurfaceHud()", 9000)
    assert "Math.atan2(" in u and "57.2958" in u, "偏流角用 atan2(侧向分量, 空速) 换度数"
    assert "偏流" in u and "左" in u and "右" in u


def test_chase_camera_frames_the_aircraft_on_ground():
    s = _hud()
    cam = _fn(s, "applySurfaceCamera()", 4000)
    assert "20 + Math.min(10, air.v * 0.08)" in cam, "追尾距离 20–30 m，机身才占得住画面"
    assert "Math.min(6, agl * 0.03)" in cam, "抬升随离地高度，地面档不吊着看"
    assert "60 + Math.min(10, air.v * 0.08)" in cam, "fov 60–70，滑跑时视野略放大"


def test_no_debug_dye_left_in_shipping_code():
    s = _hud()
    assert "rwydbg" not in s, "染色探针是排查用的，交付前必须删干净（否则用户能看到蓝跑道）"
