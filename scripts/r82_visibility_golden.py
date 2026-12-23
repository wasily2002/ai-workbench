"""R82：生成/校验前端镜像用的可见性金标准向量。

用法：
  python scripts/r82_visibility_golden.py --write    # 重算并写入 eval/fixtures/visibility_golden.json
  python scripts/r82_visibility_golden.py            # 只打印，不落盘（CI/自检用）

为什么要有它：前端渲染循环不能每帧回后端问可见性，只能在前端跑一份镜像实现。
两份实现靠同一组向量对齐——`tests/js/visibility.test.mjs` 在 node 侧逐条比对，
`tests/test_r82_visibility_parity.py` 在 Python 侧确认向量与当前后端实现一致。
任何一边改了数学，这两处会同时红。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from app import visibility as v  # noqa: E402

FIXTURE = os.path.join(ROOT, "eval", "fixtures", "visibility_golden.json")

CAM = {"pos": {"x": 0, "y": 1.7, "z": 0}, "yaw": 0.0, "fov_h": 60.0}
UNIT = {"size": {"w": 1, "h": 2, "d": 1}}

CASES = [
    ("front_10m", CAM, {"pose": {"x": 0, "y": 0, "z": -10}, **UNIT}, []),
    ("behind_10m", CAM, {"pose": {"x": 0, "y": 0, "z": 10}, **UNIT}, []),
    ("too_far_6km", CAM, {"pose": {"x": 0, "y": 0, "z": -6000}, **UNIT}, []),
    ("side_60deg", CAM, {"pose": {"x": 8.66, "y": 0, "z": -5}, **UNIT}, []),
    ("wall_blocks", CAM, {"pose": {"x": 0, "y": 0, "z": -20}, **UNIT},
     [{"pose": {"x": 0, "y": 0, "z": -10}, "size": {"w": 8, "h": 3, "d": 0.4}}]),
    ("low_wall_ok", CAM, {"pose": {"x": 0, "y": 4, "z": -20}, **UNIT},
     [{"pose": {"x": 0, "y": 0, "z": -10}, "size": {"w": 8, "h": 1, "d": 0.4}}]),
    ("no_pose", CAM, {"battery": 88}, []),
    ("look_vector", {"pos": {"x": -15, "y": 1.7, "z": -18},
                     "look": {"x": 0.99, "y": -0.11, "z": -0.13}, "fov_h": 60.0},
     {"pose": {"x": 0, "y": 0, "z": -20}, **UNIT},
     [{"pose": {"x": 0, "y": 0, "z": -10}, "size": {"w": 8, "h": 3, "d": 0.4}}]),
    ("pitch_down", {"pos": {"x": 0, "y": 50, "z": 0}, "yaw": 0.0, "pitch": -1.2},
     {"pose": {"x": 0, "y": 0, "z": -20}, "size": {"w": 2, "h": 2, "d": 2}}, []),
    ("edge_in", {"pos": {"x": 0, "y": 0, "z": 0}, "yaw": 0.0, "fov_h": 90.0},
     {"pose": {"x": 0, "y": 0, "z": -10}, "size": {"w": 20, "h": 2, "d": 1}}, []),
]


def build():
    out = []
    for name, cam, tgt, occ in CASES:
        r = v.check(cam, tgt, occ)
        out.append({"name": name, "camera": cam, "target": tgt, "occluders": occ,
                    "expect": {"visible": r["visible"], "reason": r["reason"],
                               "distance": r["distance"]}})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    rows = build()
    for o in rows:
        print(f"  {o['name']:14s} {str(o['expect']['visible']):5s} "
              f"{o['expect']['reason']:16s} {o['expect']['distance']}")
    if a.write:
        os.makedirs(os.path.dirname(FIXTURE), exist_ok=True)
        with open(FIXTURE, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
        print("wrote", FIXTURE, len(rows), "cases")


if __name__ == "__main__":
    main()
