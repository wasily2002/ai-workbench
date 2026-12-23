"""R71：座舱 + 六联仪表（把 R70 的"飞行档"补到能当第一人称用的程度）。

本轮自检出的两个真问题（都在这一轮修掉）：
1. 座舱视角只有一台裸相机：没有仪表台、没有风挡框、没有仪表 —— 看着不像在驾驶舱里；
2. `?fly=1` 的 500 ms 轮询兜底无条件 `startAir()`：每半秒把已经在飞的飞机
   重置回起飞初态（俯仰/油门/坐标全丢），表现就是"按住杆飞机不动、失速永远不出现"。

六联仪表按真实通航机（C172）的六个基本表来：空速 / 姿态 / 高度 / 升降率 / 航向 / 油门，
另加 3° 下滑道参考刻度（vs_ideal = −v·tan3°），失速时红框常亮 + 抖杆。
"""
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _hud() -> str:
    return io.open(ROOT / "hud/universe3d.html", encoding="utf-8").read()


def _fn(s: str, name: str, size: int = 4000) -> str:
    i = s.index("function " + name)
    return s[i:i + size]


def test_cockpit_shell_exists_and_is_metric():
    s = _hud()
    m = _fn(s, "cockpitMesh()", 2200)
    # 仪表台 / 遮光罩 / 左右立柱 / 顶框（米制，按眼点相对位置摆）
    assert "dash" in m and "glareshield" in m and "topBar" in m
    assert "1.16" in m and "0.62" in m, "仪表台宽 1.16 m、立柱 ±0.62 m（C172 座舱量级）"
    assert "side: THREE.DoubleSide" in m, "内壳要双面，否则从里面看不到"


def test_cockpit_mesh_wired_into_flight_state():
    s = _hud()
    start = _fn(s, "startAir()", 1400)
    assert "air.cock = cockpitMesh()" in start, "起飞时按需创建内壳"
    # R72 之后 stepAir 长了（多出起飞滑跑段），按函数体整体取，别用固定窗口切
    step = _fn(s, "stepAir(dt)", 9000)
    assert "air.cock.position.set(air.x, air.y, air.z)" in step
    assert "air.cock.rotation.set(air.pitch, air.yaw, -air.roll, 'YXZ')" in step, "内壳跟随同一姿态"


def test_cockpit_only_visible_in_cockpit_camera():
    s = _hud()
    cam = _fn(s, "applySurfaceCamera()", 4200)
    cock = cam[:cam.index("} else {")]
    tail = cam[cam.index("} else {"):]
    assert "air.cock.visible = true" in cock
    assert "air.cock.visible = false" in tail
    assert "air.mesh.visible = false" in cock, "进座舱要藏外壳，否则会看到自己的机身内壁"


def test_six_pack_canvas_is_in_the_shell():
    s = _hud()
    assert 'id="sixpack"' in s
    i = s.index('id="sixpack"')
    tag = s[s.rindex("<canvas", 0, i):s.index("</canvas>", i)]
    assert 'display:none' in tag, "默认隐藏，只在座舱视角显示"
    assert "position:fixed" in tag and "z-index:6" in tag


def test_six_pack_has_the_six_real_gauges():
    s = _hud()
    d = _fn(s, "drawSixPack()", 6000)
    for label in ("空速", "姿态", "高度", "升降", "航向", "油门"):
        assert label in d, "六联表缺 " + label
    assert "const KT = 1.943844" in s, "m/s → 节 用 1.943844"
    assert "(air.v * KT).toFixed(0)" in d, "空速表用节"
    assert "air.y % 1000" in d, "高度表按 1000 m 一圈"


def test_attitude_indicator_matches_roll_and_pitch():
    s = _hud()
    d = _fn(s, "drawSixPack()", 6000)
    assert "g.rotate(air.roll)" in d, "地平线随滚转"
    assert "clamp(air.pitch * 90" in d, "地平线随俯仰平移"
    assert "#2b6ea8" in d and "#6b4a2a" in d, "天蓝 / 地棕"


def test_three_degree_glidepath_is_real_physics():
    s = _hud()
    d = _fn(s, "drawSixPack()", 6000)
    assert "-air.v * Math.tan(3 * Math.PI / 180)" in d, "vs_ideal = −v·tan3°"


def test_stall_warning_is_steady_and_loud():
    s = _hud()
    d = _fn(s, "drawSixPack()", 6000)
    assert "if (air.stall > 0.15)" in d
    assert "strokeRect" in d and "#ff4d4d" in d, "红框要常亮（闪烁单独负责抓注意力）"
    assert "'失速'" in d
    assert "setTimeout" not in d, "仪表按帧画，不能挂定时器"


def test_stick_shaker_in_cockpit_view():
    s = _hud()
    cam = _fn(s, "applySurfaceCamera()", 4200)
    i = cam.index("air.stall > 0.15")
    seg = cam[i:i + 420]
    assert "Math.random()" in seg, "失速要抖相机（抖杆器）"


def test_sixpack_survives_narrow_screen():
    s = _hud()
    p = _fn(s, "placeSixPack(cv)", 900)
    assert "innerWidth <= 760" in p
    assert "cv.style.top = '96px'" in p and "cv.style.bottom = 'auto'" in p, "手机挪到左上"
    assert "cv.style.bottom = '150px'" in p, "宽屏贴左下（避开右侧详情卡）"


def test_stop_air_hides_cockpit_and_gauges():
    s = _hud()
    stop = _fn(s, "stopAir(landed)", 1200)
    assert "air.cock.visible = false" in stop
    assert "six.style.display = 'none'" in stop
    ex = s[s.index("function exitSurface"):]
    ex = ex[:ex.index("function ", 20)]
    assert "air.cock = null" in ex, "回轨道要清掉座舱，否则下一颗星球沿用旧姿态"


def test_fly_deeplink_no_longer_resets_a_live_flight():
    """回归：500 ms 轮询无条件 startAir() 会把在飞的飞机每半秒重置一次。

    R74 起这条保障升级为"轮询里干脆不再起飞"：起飞由 frame() 的一次性状态机负责，
    并且 `if (!air.on)` 这一层幂等判断仍在动作执行处。
    """
    s = _hud()
    i = s.index("surface.entry && surface.mode === 'ground'")
    assert i > 0, "起飞动作要收口到帧内状态机"
    seg = s[i:i + 400]
    assert "if (!air.on) startAir();" in seg, "已经在飞就不许再 startAir（幂等）"
    a = s[s.index("function autoDriveWhenReady"):s.index("function autoDriveWhenReady") + 900]
    assert "startAir()" not in a, "轮询只负责落地表，不再抢着起飞"


def test_stall_demo_hook_is_demo_only():
    s = _hud()
    assert "const STALL_DEMO = !!driveQuery.get('stall')" in s
    start = _fn(s, "startAir()", 1600)
    assert "if (STALL_DEMO)" in start
    assert "air.pitch = 0.5" in start and "air.gamma = -0.12" in start, "直接给到 >15° 迎角"


def test_chain_snapshot_accepts_non_canvas_images():
    """回归：地球卫星图是 ImageBitmap，直接 getContext 会抛 TypeError，链上快照整条丢掉。"""
    s = _hud()
    b = _fn(s, "bakeChainSnapshot(", 600)
    assert "toCanvasSrc(" in b
    h = _fn(s, "toCanvasSrc(", 500)
    assert "typeof img.getContext === 'function'" in h
    assert "drawImage(img, 0, 0, w, h)" in h
