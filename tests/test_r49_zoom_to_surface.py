"""R49：从轨道到地面是一条连续的「看地球」路径。

用户的原话：「我要实现的是在外界如同看地球一样的由远及近的观看方式」。
原来的行为是：轨道上看到一颗小蓝球 → 按 E 硬切到 42 km 高空 → 8.5 s 落到地面。
切场景时大小突变，中间 10–20 km 那一档既没有卫星图细节、也没有街道，
按时间线性抬头还会把画面糊成一锅绿。

这一轮的验收点：
1. 起始高度由「轨道上这颗球的角直径」反推（切场景时大小不变）；
2. 高度按几何级数下降（时间基本花在最后几公里，不泡在 10–20 km）；
3. 地表球体用与轨道同一套真实贴图，并把世界锚点转到球体正上方（落点就是那座城）；
4. 出大气层后没有天空穹顶、没有雾，星空随相机 far 等比缩放。
"""
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return io.open(ROOT / rel, encoding="utf-8").read()


def test_start_altitude_matches_orbit_angular_size():
    s = _read("hud/universe3d.html")
    fn = s[s.index("function approachStartAlt"):]
    fn = fn[: fn.index("\n  }\n") + 4]
    assert "camera.position.distanceTo" in fn          # 必须真的量当前相机距离
    assert "Math.asin" in fn                            # 角半径反推
    assert "R / Math.sin(ang) - R" in fn                # h = R/sinα - R
    body = s[s.index("function enterSurface(t)"):][:2600]
    assert "approachStartAlt(t, surface.R)" in body
    assert "surface.startAlt = startAlt" in body


def test_altitude_uses_geometric_progression():
    s = _read("hud/universe3d.html")
    step = s[s.index("function stepSurface(dt)"):][:2600]
    assert "Math.pow(to / from, Math.pow(k, 0.55))" in step
    # 下潜必须从 startAlt 起算，否则远端白算了
    assert "surface.startAlt || 0" in step
    # 俯角按高度走，不再按时间线性抬头
    assert "Math.log10(Math.max(1, a / 800))" in step


def test_surface_globe_uses_real_textures_and_anchor():
    s = _read("hud/universe3d.html")
    assert "function anchorQuat(geo)" in s
    seg = s[s.index("const globeJob ="):][:900]
    assert "anchorQuat(surface.geo)" in seg
    assert "applyEarthTextures(globeJob)" in seg
    # 云层也要跟着转，否则云和大陆错位
    assert "gClouds.quaternion.copy(globe.quaternion)" in s


def test_space_has_no_sky_dome_no_fog():
    s = _read("hud/universe3d.html")
    assert "surface.alt > 150000 ? 0 : surface.tier.fog" in s
    assert "surface.sky.visible = !(surface.alt != null && surface.alt > 150000)" in s
    assert "surface.globeStars.scale.setScalar(st)" in s
    # 高空 near 必须跟着高度放大，否则深度精度崩
    assert "surface.alt > 2e6 ? Math.max(5, surface.alt * 0.5)" in s


def test_surface_actions_hidden_during_descent():
    s = _read("hud/universe3d.html")
    fn = s[s.index("function syncDriveBtn()"):][:700]
    assert "row.style.display" in fn and "surface.mode === 'ground'" in fn
    step = s[s.index("function stepSurface(dt)"):]
    step = step[:step.index("if (surface.mode !== 'ground') return;")]
    assert "syncDriveBtn();" in step     # 下潜每帧同步，落地立刻出现
