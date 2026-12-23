"""R67：这个星球现在几点，以及车为什么这么开。

两件事都是"上帝视角"必须能回答的：
1. 昼夜线 —— 城市灯只在夜面亮，太阳方位可由滑杆/深链改；
2. 地表载具的抓地、风阻、极速来自 R65 物理内核的行星参数，
   页面里不再写死 9.8 和 1.225。
"""
import io
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return io.open(ROOT / rel, encoding="utf-8").read()


def test_night_mask_only_lights_the_dark_side():
    s = _read("hud/universe3d.html")
    assert "function addNightSideMask(" in s
    fn = s[s.index("function addNightSideMask("):][:1600]
    # 注入点必须挂在自发光那一步，否则乘了也没用
    assert "#include <emissivemap_fragment>" in fn
    assert "totalEmissiveRadiance *= wbNight" in fn
    # 晨昏线要有过渡带，不能硬切
    assert "smoothstep(0.12, -0.22" in fn
    # 世界法线用行向量乘 viewMatrix（= view 的逆旋转），不额外传 varying
    assert "(vec4(normal, 0.0) * viewMatrix).xyz" in fn
    assert "uniform vec3 uSunDir;" in fn


def test_night_mask_wired_into_earth_material():
    s = _read("hud/universe3d.html")
    apply = s[s.index("function applyEarthTextures("):][:2200]
    assert "addNightSideMask(m)" in apply
    # uSunDir 必须共享同一个 Vector3，改太阳时才能连带更新
    assert "sh.uniforms.uSunDir = { value: SUN_DIR }" in s


def test_sun_can_be_sculpted_by_url_and_slider():
    s = _read("hud/universe3d.html")
    assert "function setSunAzimuth(" in s
    assert "function applySunDeepLink(" in s
    assert "function bindSunSlider(" in s
    assert 'id="scnSun"' in s, "场景面板要有太阳滑杆"
    assert "keyLight.position.copy(SUN_DIR)" in s, "太阳方位必须真的改主光"
    # 深链参数
    assert "q.get('sun')" in s and "q.get('tilt')" in s


def test_vehicle_uses_physics_kernel_constants():
    s = _read("hud/universe3d.html")
    assert "function loadPlanetPhysics(" in s
    assert "/api/physics/planets" in s, "参数必须来自内核接口，不能页面内写死"
    # 行星外观 → 内核行星的显式映射
    assert "PHYS_KIND_MAP" in s
    for k in ("desert: 'mars'", "ice: 'moon'", "ocean: 'earth'"):
        assert k in s

    car = s[s.index("function stepCar(dt)"):][:1800]
    assert "surface.phys" in car
    assert "grip" in car and "airK" in car
    # 抓地曲线在 1g 处取 1（地球最跟脚），不是线性放大
    assert "4 * gr / ((1 + gr) * (1 + gr))" in car
    assert "Math.pow(airK, 0.16)" in car
    assert "id=\"surfPhys\"" in s, "HUD 要能看出这辆车吃的是哪颗星的参数"
