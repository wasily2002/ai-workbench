"""R26：微观（厘米级）—— 正逆解要准、抓取要真判、够不着要说够不着。"""

import math

from app import micro

START = [0.35, 0.0, 0.02]
GOAL = [0.15, 0.25, 0.02]


def test_fk_is_consistent_and_respects_second_link():
    home = micro.fk(micro.HOME)
    assert len(home["joints"]) == 6 and len(home["tip"]) == 3
    # 逆解出来的姿态回代正解，必须落到同一个点（FK/IK 互为逆）
    r = micro.ik([0.30, 0.10, 0.12])
    assert r["ok"] and r["err_mm"] < 1.0
    assert abs(math.dist(micro.fk(r["joints"])["tip"], [0.30, 0.10, 0.12])) < 0.002


def test_ik_reaches_grid_of_targets_within_5mm():
    worst = 0.0
    for x in (0.18, 0.28, 0.38, 0.48):
        for y in (-0.15, 0.0, 0.15):
            for z in (0.03, 0.12, 0.25):
                r = micro.ik([x, y, z])
                assert r["ok"], (x, y, z, r)
                assert r["err_mm"] <= micro.ERR_TOL_MM
                worst = max(worst, r["err_mm"])
    assert worst < 1.0, f"最差末端误差 {worst} mm"


def test_ik_reports_unreachable_instead_of_guessing():
    r = micro.ik([1.9, 0.0, 0.3])
    assert r["ok"] is False
    assert r["err_mm"] > 50


def test_joint_limits_are_respected():
    q = [999.0, -999.0, 999.0, -999.0, -90.0, 999.0]
    c = micro.clamp_joints(q)
    for v, j in zip(c, micro.JOINTS):
        assert j["min"] - 1e-9 <= v <= j["max"] + 1e-9


def test_pick_and_place_is_grasped_not_approximated():
    p = micro.plan_pick(START, GOAL)
    assert p["ok"] is True and p["grasp_ok"] is True
    assert p["max_err_mm"] <= micro.ERR_TOL_MM
    names = [s["name"] for s in p["steps"]]
    assert names == ["approach", "grasp", "lift", "above_goal", "place"]
    # 每一步的正解都必须回到它声明的目标（不许"关节动了就算"）
    for s in p["steps"]:
        tip = micro.fk(s["joints"])["tip"]
        assert math.dist(tip, s["target"]) < 0.006, (s["name"], tip, s["target"])


def test_blocked_goal_is_refused_with_a_reason():
    boxes = [[[0.10, 0.20, 0.0], [0.20, 0.30, 0.5]]]      # 正好压在目标上方
    p = micro.plan_pick(START, GOAL, boxes=boxes)
    assert p["ok"] is False
    assert "撞" in p["reason"]
    assert p["steps"], "前面几段已经走通，应保留已完成的段"


def test_below_table_is_a_collision():
    # θ2 = 80°（限位上界）会把大臂压到桌面以下；腕点竖直向下 0.18 m 后指尖穿桌
    assert micro.collides([0.0, 80.0, 0.0, 0.0, -90.0, 0.0])["hit"] is True
    assert micro.collides([0.0, 20.0, -35.0, 0.0, -90.0, 0.0])["hit"] is False


def test_api_pick_saves_and_lists_task(client):
    r = client.post("/api/micro/pick", json={"start": START, "goal": GOAL}).json()
    assert r["ok"] is True and r["task_id"]
    assert r["plan_digest"] and len(r["plan_digest"]) == 64
    lst = client.get("/api/micro/tasks").json()["tasks"]
    assert lst and lst[0]["id"] == r["task_id"] and lst[0]["grasp_ok"] is True
    # 同样的输入 → 同样的计划摘要（可复算、可交给别的节点重算）
    r2 = client.post("/api/micro/pick", json={"start": START, "goal": GOAL, "save": False}).json()
    assert r2["plan_digest"] == r["plan_digest"]


def test_arm_endpoint_and_copilot_skill(client):
    a = client.get("/api/micro/arm").json()
    assert len(a["joints"]) == 6 and a["envelope"]["tol_mm"] == micro.ERR_TOL_MM
    from app import ai_copilot
    assert "arm.pick" in {s["name"] for s in ai_copilot.skills_catalog()}
    calls = ai_copilot.plan("把积木从 0.35 0 0.02 搬到 0.15 0.25 0.02")
    assert calls and calls[0]["tool"] == "arm.pick"
    assert calls[0]["args"]["start"] == [0.35, 0.0, 0.02]
