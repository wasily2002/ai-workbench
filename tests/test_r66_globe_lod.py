"""R66：星图上的星球是「真球」，不是压暗的圆图。

用户连续三轮的原话是「星球不像 Google 地球」。根因不在贴图质量，
而在 LOD 只有两档：轨道档一律用 `chainSprite()`（故意压暗 + ⛓ 链上快照角标），
真地球贴图（day/clouds/normal/specular）根本没有显示的机会。

这一轮的验收点：
1. LOD 三档，中间新增 `globe` 档：`globe` 与 `engine` 都显示真球 mesh/云/大气/光环，
   只有引擎真离线才回落到 `chain` 精灵；
2. 海面高光用 specular 贴图反相生成 roughnessMap，并且 roughness 有下限，
   否则纯镜面会把太阳反光烧成一块白斑；
3. 轨道相机（`viewOrbit`）可以绕某个星体看，`H`/「视角归位」统一走 `resetCamera()`；
4. `?view=orbit|approach` 深链能被无头浏览器直接验收；
5. 760px 以下不再让 5 块面板盖住星球（手机端可用性）。
"""
import io
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return io.open(ROOT / rel, encoding="utf-8").read()


def test_three_lod_tiers_and_globe_shows_real_mesh():
    s = _read("hud/universe3d.html")
    assert "lod === 'globe'" in s or "lod==='globe'" in s, "必须有中间档 globe"
    upd = s[s.index("function updatePlanetLods("):][:2200]
    assert "'globe'" in upd, "updatePlanetLods 要产出 globe 档"
    assert "r * 14" in upd or "r*14" in upd, "进档距离沿用 r*14"
    setter = s[s.index("function setPlanetLod("):][:1600]
    # globe 档必须显示真球本体，否则又退回贴邮票
    assert "lod === 'chain'" in setter or "lod==='chain'" in setter
    assert "mesh" in setter and "clouds" in setter


def test_ocean_specular_becomes_roughness_with_floor():
    s = _read("hud/universe3d.html")
    assert "function invertToRoughness(" in s
    fn = s[s.index("function invertToRoughness("):][:1200]
    # 下限本身在 R67 调过（46 → 96，太阳反光从"白斑"改成"软高光"），
    # 断言"存在下限且落在合理区间"，不锁死具体数值。
    m = re.search(r"Math\.round\((\d+) \+ \(1 - Math\.min\(1, spec", fn)
    assert m, "roughness 必须有下限，避免镜面烧白"
    assert 40 <= int(m.group(1)) <= 140
    apply = s[s.index("function applyEarthTextures("):][:1800]
    assert "roughnessMap" in apply
    assert "metalness = 0.0" in apply or "metalness=0.0" in apply
    assert "specular" in s, "EARTH_TEX 要带上 specular 贴图地址"


def test_atmosphere_limb_tuned():
    s = _read("hud/universe3d.html")
    assert "uStrength: { value: 1.32 }" in s, "边缘光强度按截图回收过"
    assert "uPow: { value: 3.0 }" in s


def test_orbit_camera_and_reset():
    s = _read("hud/universe3d.html")
    assert "const viewOrbit" in s
    cam = s[s.index("function updateCamera("):][:2600]
    assert "viewOrbit.target" in cam
    assert "function resetCamera(" in s
    # H 键与按钮都必须走同一个归位函数，不能再各写一份
    assert "resetCamera()" in s
    assert s.count("resetCamera()") >= 2


def test_view_deeplink_orbit_and_approach():
    s = _read("hud/universe3d.html")
    assert "function applyViewDeepLink(" in s
    fn = s[s.index("function applyViewDeepLink("):][:2600]
    assert "view" in fn and "orbit" in fn and "approach" in fn
    assert "focus" in fn
    assert "viewOrbit.target" in fn


def test_mobile_layout_keeps_planet_visible():
    s = _read("hud/universe3d.html")
    m = re.search(r"@media \(max-width:760px\)\{(.*?)\n  \}\n</style>", s, re.S)
    assert m, "必须有 760px 断点"
    block = m.group(1)
    for sel in (".status", ".missions", ".events", ".radar-wrap", ".lodtip"):
        assert sel in block, f"{sel} 在手机上要让位给画面"
    assert ".detail{" in block and "max-height:40vh" in block
    assert ".lockbar.show" in block, "锁信息条会和详情卡重叠，窄屏隐藏"
