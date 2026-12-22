"""R50 前端接线：场景面板必须真的能改画面，而不是只多一个好看的框。

这组用例守的是「线接上了」这一类回归——之前踩过一次：面板能开、滑杆能拖，
但 `buildSky` / `terrainShade` 内部各自读 `SURFACE_KINDS`，主题只改了雾和楼，
于是天空还是白天的蓝、地面还是默认的绿。所以这里逐条钉住：
主题进 look、look 进天空与地形、重建后按当前模式摆好可见性、进场前先拿主题。
"""

import io
import os

HTML = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "hud", "universe3d.html")


def _s() -> str:
    return io.open(HTML, encoding="utf-8").read()


def test_scene_entry_and_panel_exist():
    s = _s()
    assert 'id="actScene"' in s                    # 地表 HUD 有「场景」按钮
    assert 'id="scenePanel"' in s
    for el in ("scnPresets", "scnUrl", "scnFile", "scnPrompt", "scnAi",
               "scnSky", "scnHorizon", "scnGround", "scnRoad",
               "scnFog", "scnBldgH", "scnBldgN", "scnCloud",
               "scnApply", "scnSave", "scnReset"):
        assert f'id="{el}"' in s, el


def test_theme_reaches_sky_and_terrain():
    s = _s()
    assert "function themeLook(kind)" in s
    assert "surface.look = look" in s                       # 主题交给天空/地形共用
    # 天空穹顶与地形顶点色都必须先看 surface.look，否则主题只改了雾和楼
    sky = s[s.index("function buildSky(kind)"):][:200]
    assert "surface.look || SURFACE_KINDS[kind]" in sky
    terr = s[s.index("function terrainShade("):][:260]
    assert "surface.look || SURFACE_KINDS[kind]" in terr


def test_theme_loaded_before_scene_build():
    s = _s()
    i = s.index("const boot = ensureHeightfield(t, surface.tier, 20000);")
    seg = s[i:i + 700]
    assert "loadSceneTheme(wid)" in seg
    assert "Promise.all([boot, loadSceneTheme(wid)])" in seg


def test_rebuild_keeps_place_and_visibility():
    s = _s()
    fn = s[s.index("function applySceneTheme(theme)"):]
    fn = fn[:fn.index("// --- 面板 ---")]
    assert "disposeSurfaceScene()" in fn and "buildSurfaceScene(surface.planet, surface.tier)" in fn
    assert "Object.assign(surface, keep)" in fn            # 位置/朝向/在车上都保留
    assert "applySurfaceCamera()" in fn
    # 重建后必须按当前模式摆好「地表 / 球体」，否则站在地面看到的是球体内部
    tail = s[s.index("const onGround = surface.mode === 'ground';"):][:220]
    assert "local.visible = onGround || surface.alt < 320000" in tail
    assert "globeGroup.visible = !local.visible" in tail


def test_theme_drives_fog_buildings_and_clouds():
    s = _s()
    assert "tier.fog * themeFog()" in s
    assert "surface.tier.fog * themeFog() / (1 + surface.alt / 900)" in s
    assert "Number(th.bldgN) || 1" in s and "Number(th.bldgH) || 1" in s
    assert "Number(surface.theme.sprawl) || 1" in s
    assert "Number(surface.theme.cloud) || 1" in s
