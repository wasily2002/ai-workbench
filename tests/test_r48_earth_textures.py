"""R48：星球外观换成真图。

用户的原话是「星球的外观要符合我之前给你的图片效果」——之前那张就是实拍地球
（NASA Blue Marble 那一类）。程序化贴图再怎么调也是「蓝绿球 + 噪声海岸线」，
所以这一轮把地球换成真卫星影像：漫反射 + 法线（地形起伏）+ 云层 + 城市夜景。
非地球类型（海洋/冰/气态/火山/沙漠）仍走程序化，它们的形貌本来就没有唯一真图。
"""
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEX = ROOT / "hud" / "tex"


def _read(rel: str) -> str:
    return io.open(ROOT / rel, encoding="utf-8").read()


def test_earth_texture_files_present():
    want = {
        "earth_atmos_2048.jpg": 300_000,     # 漫反射（真彩色地表）
        "earth_clouds_1024.png": 120_000,    # 云层（带 alpha）
        "earth_lights_2048.png": 300_000,    # 城市夜景
        "earth_normal_2048.jpg": 150_000,    # 法线（地形光照）
    }
    for name, min_bytes in want.items():
        p = TEX / name
        assert p.exists(), f"缺少贴图 {name}"
        assert p.stat().st_size >= min_bytes, f"{name} 太小，可能下载被截断"


def test_html_wires_real_textures():
    s = _read("hud/universe3d.html")
    for name in ("earth_atmos_2048.jpg", "earth_clouds_1024.png",
                 "earth_lights_2048.png", "earth_normal_2048.jpg"):
        assert f"/hud/tex/{name}" in s
    assert "function loadEarthTextures()" in s
    assert "function applyEarthTextures(job)" in s
    # 启动时必须真的去加载，否则贴图永远不生效
    assert "loadEarthTextures();" in s
    # 地球作业优先走真图，不能先烧 CPU 生成程序化贴图
    pump = s[s.index("function pumpPlanetJobs()"):][:1200]
    assert "applyEarthTextures(job)" in pump
    # 真图要挂在材质上：漫反射 + 法线 + 夜景自发光 + 云层
    apply = s[s.index("function applyEarthTextures(job)"):][:1400]
    assert "m.normalMap" in apply and "m.emissiveMap" in apply
    assert "job.cloudMat.map" in apply


def test_static_texture_served(client):
    r = client.get("/hud/tex/earth_atmos_2048.jpg", headers={"X-User-ID": "1"})
    assert r.status_code == 200
    assert len(r.content) >= 300_000
    assert r.headers.get("content-type", "").startswith("image/")
