"""R74：进近/起飞深链真的能用 + 机场有塔台机库停机坪 + 抬轮速度按星球重力缩放。

这一轮的三类真问题：

1. **`?approach=1` / `?takeoff=1` 单独打开会停在星图或步行状态**。
   R73 的结论"approach 必须叠加 fly"其实是个误会：真正的缺口是
   `autoDriveWhenReady()` 只由 drive/fly 触发，且它自己用 500 ms 轮询去 startAir()。
   轮询在低性能机或无头验收里会漏拍（地表构建 8–12 s，虚拟时间却跑得飞快），
   表现就是飞机永远不出现。
   修法：`wantEnter` 把 approach/takeoff 也算进来；就绪后的动作改成 `surface.entry`
   帧内一次性状态机，`autoDriveWhenReady` 只负责"把地表起起来"这一件事，两套机制不再抢。

2. **机场只有一块板**：没有塔台、机库、停机坪、风向袋。
   R74 补齐，并且第一版把整组建筑摆在跑道中点 —— 站在跑道头看过去，
   130×220 m 的停机坪在掠射角下被压成一条 1 px 的红线（染色实验证实）。
   建筑要摆在**起飞端**才看得见，这是机位选择问题，不是几何问题。

3. **抬轮速度写死 34 m/s**：火星 g=3.721、月球 g=1.62，同一条跑道不该用地球 Vr。
   按升力平衡 L = W ⇒ v² ∝ g 缩放。
"""
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _hud() -> str:
    return io.open(ROOT / "hud/universe3d.html", encoding="utf-8").read()


def _fn(s: str, name: str, size: int = 4000) -> str:
    i = s.index("function " + name)
    return s[i:i + size]


def test_approach_and_takeoff_enter_the_surface_by_themselves():
    s = _hud()
    assert "const wantEnter = wantDrive || wantFly || !!driveQuery.get('approach') || !!driveQuery.get('takeoff');" in s, \
        "?approach=1 / ?takeoff=1 必须自己触发落地表，不能依赖叠加 fly=1"
    assert "if (wantEnter) {" in s and "surface.entry = { air:" in s


def test_entry_is_a_frame_state_machine_not_a_poll():
    s = _hud()
    f = _fn(s, "frame(t)", 1600)
    assert "surface.entry && surface.mode === 'ground'" in f, \
        "就绪后的起飞/上车必须在帧内一次性执行，轮询会漏拍"
    a = _fn(s, "autoDriveWhenReady", 1200)
    assert "startAir()" not in a and "toggleDrive" not in a, \
        "轮询只负责把地表起起来，不许再抢着起飞（会把飞机反复重置）"


def test_land_fast_covers_demo_entries():
    s = _hud()
    assert "const LAND_FAST = !!driveQuery.get('land') || RWY_APPROACH || TAKEOFF_DEMO;" in s, \
        "进近/起飞演示要跳过下潜动画：演示的是跑道，不是下潜过程"


def test_airfield_has_tower_hangar_ramp_and_windsock():
    s = _hud()
    b = _fn(s, "buildAirfield(group)", 12000)
    # 米制尺寸：塔台 22 m、机库 32×22×11 m、停机坪 130×220 m、滑行道 15 m
    assert "BoxGeometry(5, 22, 5)" in b, "塔台 22 m"
    assert "BoxGeometry(9, 3.6, 9)" in b, "指挥室 9 m 见方"
    assert "BoxGeometry(32, 11, 22)" in b, "机库 32×22×11 m"
    assert "BoxGeometry(130, 0.34, 220)" in b, "停机坪 130×220 m"
    assert ", 15), matConc)" in b, "滑行道 15 m 宽（A 型滑行道标准）"
    assert "surface.windsock = pivot" in b, "风向袋要给每帧转向留句柄"
    assert "clZ = RWY.cz - 330" in b, "整组建筑摆在起飞端，否则掠射角下只剩 1 px"


def test_windsock_follows_wind():
    s = _hud()
    u = _fn(s, "updateSurfaceHud()", 12000)
    assert "surface.windsock.rotation.y" in u and "Math.atan2(-surface.wind.z, surface.wind.x)" in u
    assert "surface.windsock.rotation.z" in u and "clamp(s / 8, 0, 1)" in u, \
        "静风 70° 下垂、≥8 m/s 接近水平"


def test_vr_scales_with_planet_gravity():
    s = _hud()
    v = _fn(s, "vrSpeed()", 400)
    assert "34 * Math.sqrt(" in v and "surface.phys" in v, "v² ∝ g：以地球 34 m/s 标定"
    step = _fn(s, "stepAir(dt)", 9000)
    assert "const vr = vrSpeed();" in step and "air.v > vr" in step, \
        "接地段抬轮判据必须用本星 Vr，不能写死 34"
    assert "air.v > 34 && air.thr > 0.5" not in step, "旧的地球常数判据要清掉"


def test_glidepath_uses_distance_to_threshold_not_rollout():
    """R74：进近时下滑道距离必须用"到入口的距离"。

    之前用 `rwy.remaining`（到远端入口 = 剩余可用跑道）当下滑距离：
    1.09 km 外明明高于 3° 下滑道，HUD 却报"偏低 33 m"，PAPI 也跟着全红（假告警）。
    """
    s = _hud()
    u = _fn(s, "updateSurfaceHud()", 14000)
    assert "const gpDist = Math.max(0, air.grounded ? rwy.remaining : rwy.distToThreshold);" in u
    assert "const gpWant = gpDist * Math.tan(3 * Math.PI / 180) + 15;" in u
    assert "rwy.remaining) * Math.tan(3 * Math.PI / 180)" not in u, "旧口径要清掉"
    assert "const wantP = gpWant;" in u, "PAPI 必须和 HUD 用同一个下滑道基准，否则仪表互相打架"


def test_no_debug_hooks_left():
    s = _hud()
    for hook in ("afdbg", "rwydbg"):
        assert hook not in s, f"{hook} 是排查用的染色开关，交付前必须删干净"
