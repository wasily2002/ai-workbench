"""几何可见性判定（R81）：把「见到就存在」从数据准入补到物理可见。

R65 的 `entity.observe` 只回答了「我有没有权限知道它」；R81 补另一半——
「我这一帧到底能不能看见它」。两者是**与**的关系：

    observable = 数据准入（链/scope/public）  AND  几何可见（视锥 + 遮挡 + 距离）

三者都是真实世界尺寸：相机与包围盒一律用米（与 `hud/universe3d.html` 的世界坐标同源），
不引入任何游戏化缩放。判据只依赖向量运算，单次 ~10 μs，可以放在每帧的剔除里。

不做的事：不做像素级遮挡（那属于渲染器）、不做材质/透明、不做 LOD 判定。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

DEFAULT_FOV_H = math.radians(60.0)      # 水平视场角，与 3D 端相机一致
DEFAULT_NEAR = 0.5                      # 米
DEFAULT_FAR = 5000.0                    # 米（地平线裁切，不是绘制距离）


@dataclass(frozen=True)
class Camera:
    x: float
    y: float
    z: float
    yaw: float = 0.0            # 弧度，绕 +Y 轴；0 = 朝 -Z
    pitch: float = 0.0          # 弧度，抬头为正
    fov_h: float = DEFAULT_FOV_H
    near: float = DEFAULT_NEAR
    far: float = DEFAULT_FAR

    def forward(self) -> tuple[float, float, float]:
        cp = math.cos(self.pitch)
        return (math.sin(self.yaw) * cp, math.sin(self.pitch), -math.cos(self.yaw) * cp)

    def basis(self) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """(right, up)：由 yaw/pitch 导出的正交基。"""
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        right = (cy, 0.0, sy)
        f = self.forward()
        up = (f[1] * right[2] - f[2] * right[1],
              f[2] * right[0] - f[0] * right[2],
              f[0] * right[1] - f[1] * right[0])
        n = math.sqrt(sum(c * c for c in up)) or 1.0
        return right, (up[0] / n, up[1] / n, up[2] / n)


def camera_from(d: dict | None) -> Camera | None:
    if not d:
        return None
    if isinstance(d, Camera):
        return d
    pos = d.get("pos") or {}
    look = d.get("look") or d.get("forward") or {}
    yaw = d.get("yaw")
    pitch = d.get("pitch", 0.0)
    if yaw is None:
        # 允许直接给朝向向量，省掉调用方算角度
        fx = float(look.get("x", 0.0)) or 0.0
        fz = float(look.get("z", -1.0)) or -1.0
        yaw = math.atan2(fx, -fz)
        if look.get("y") is not None:
            pitch = math.asin(max(-1.0, min(1.0, float(look["y"]))))
    return Camera(
        x=float(pos.get("x", 0.0)), y=float(pos.get("y", 0.0)), z=float(pos.get("z", 0.0)),
        yaw=float(yaw), pitch=float(pitch),
        fov_h=float(d.get("fov_h", math.degrees(DEFAULT_FOV_H)) * math.pi / 180.0),
        near=float(d.get("near", DEFAULT_NEAR)), far=float(d.get("far", DEFAULT_FAR)))


@dataclass(frozen=True)
class Box:
    cx: float
    cy: float
    cz: float
    hx: float
    hy: float
    hz: float

    @property
    def center(self) -> tuple[float, float, float]:
        return (self.cx, self.cy, self.cz)

    @property
    def extent(self) -> tuple[float, float, float]:
        return (self.hx, self.hy, self.hz)


def box_from(state: dict | None) -> Box | None:
    """从意识体 state 里取真实尺寸的包围盒。

    约定（米）：`pose:{x,y,z}` 是**底面中心**（与 3D 端地面高度口径一致），
    `size:{w,h,d}` 是包围盒长宽高。缺省 1 m 立方，但缺 pose 时返回 None——
    宁可判不可见，也不要凭空造一个坐标。
    """
    if not state:
        return None
    pose = state.get("pose") or {}
    if not {"x", "y", "z"} <= set(pose):
        return None
    size = state.get("size") or {}
    w = float(size.get("w", 1.0))
    h = float(size.get("h", 1.0))
    d = float(size.get("d", 1.0))
    x, y, z = float(pose["x"]), float(pose["y"]), float(pose["z"])
    return Box(x, y + h / 2.0, z, max(w, 1e-3) / 2.0, max(h, 1e-3) / 2.0, max(d, 1e-3) / 2.0)


def in_frustum(cam: Camera, box: Box) -> bool:
    f = cam.forward()
    r, u = cam.basis()
    cx, cy, cz = box.center
    vx, vy, vz = cx - cam.x, cy - cam.y, cz - cam.z
    dist = math.sqrt(vx * vx + vy * vy + vz * vz)
    if dist < cam.far and dist > 1e-6:
        dirv = (vx / dist, vy / dist, vz / dist)
        ang = math.acos(max(-1.0, min(1.0, sum(a * b for a, b in zip(dirv, f)))))
        radius = math.sqrt(box.hx ** 2 + box.hy ** 2 + box.hz ** 2)
        margin = math.atan2(radius, dist) if dist > 0 else math.pi
        if ang - margin > cam.fov_h / 2.0:
            return False
    # 精确判定：三轴分离，逐面裁剪（含近远平面）
    radius = math.sqrt(box.hx ** 2 + box.hy ** 2 + box.hz ** 2)
    proj_f = vx * f[0] + vy * f[1] + vz * f[2]
    if proj_f + radius < cam.near or proj_f - radius > cam.far:
        return False                                # 整个盒子在近平面之前 / 远平面之后
    if proj_f <= cam.near:
        return True                                 # 相机贴在盒子上：按可见处理，交给遮挡
    half_w = math.tan(cam.fov_h / 2.0) * proj_f     # 该深度处的半宽
    for axis in (r, u):
        proj_c = vx * axis[0] + vy * axis[1] + vz * axis[2]
        proj_e = abs(axis[0]) * box.hx + abs(axis[1]) * box.hy + abs(axis[2]) * box.hz
        if abs(proj_c) - proj_e > half_w:
            return False
    return True


def _segment_box_t(origin, target, box: Box) -> float | None:
    """线段 origin→target 与 AABB 的最近相交参数 t（0..1）；不相交返回 None。"""
    ox, oy, oz = origin
    dx, dy, dz = target[0] - ox, target[1] - oy, target[2] - oz
    tmin, tmax = 0.0, 1.0
    for o, d, c, h in ((ox, dx, box.cx, box.hx), (oy, dy, box.cy, box.hy),
                       (oz, dz, box.cz, box.hz)):
        lo, hi = c - h, c + h
        if abs(d) < 1e-9:
            if o < lo or o > hi:
                return None
            continue
        t1, t2 = (lo - o) / d, (hi - o) / d
        if t1 > t2:
            t1, t2 = t2, t1
        tmin, tmax = max(tmin, t1), min(tmax, t2)
        if tmin > tmax:
            return None
    return tmin


def occluded(cam: Camera, target: Box, occluders: list[Box]) -> bool:
    """从相机到目标中心的视线是否被别的实体挡住。

    目标本身不参与遮挡（否则自己挡自己）；只认 t < 1 且入点在目标表面之前。
    先做一次**距离粗筛**：比目标还远的盒子不可能挡住它——这一步把 50 个遮挡物
    的逐面测试压到个位数，是 `check` 能进每帧剔除的关键。
    """
    o = (cam.x, cam.y, cam.z)
    tgt = target.center
    dx, dy, dz = tgt[0] - o[0], tgt[1] - o[1], tgt[2] - o[2]
    tdist2 = dx * dx + dy * dy + dz * dz
    tdist = math.sqrt(tdist2)
    for b in occluders:
        if b is target:
            continue
        bx, by, bz = b.center[0] - o[0], b.center[1] - o[1], b.center[2] - o[2]
        reach = tdist + b.hx + b.hy + b.hz
        if bx * bx + by * by + bz * bz > reach * reach:
            continue                                # 比目标还远，挡不到
        t = _segment_box_t(o, tgt, b)
        if t is not None and 1e-4 < t < 0.999:
            return True
    return False


def check(camera: dict | Camera | None, target_state: dict | None,
          occluder_states: list[dict] | None = None,
          target_box: Box | None = None,
          occluder_boxes: list[Box] | None = None) -> dict:
    """几何可见性总入口。返回 {visible, reason, distance, ...}，永不抛异常。

    性能口径（本机实测，R81）：直接传 state 字典时每次要解析 51 个覆盖体，约
    **205 μs/次**；先用 `box_from` 把世界缓存成 `Box`（2.5 μs/次），走
    `target_box` / `occluder_boxes` 这条路约 **59 μs/次**（50 个遮挡物全在视线上）。
    渲染循环必须走预建路，更大的场景由调用方先做广相（视锥外先排掉）。
    """
    cam = camera_from(camera) if not isinstance(camera, Camera) else camera
    if cam is None:
        return {"visible": True, "reason": "no_camera", "distance": None}
    box = target_box if target_box is not None else box_from(target_state)
    if box is None:
        return {"visible": False, "reason": "no_pose", "distance": None}
    dx, dy, dz = box.center[0] - cam.x, box.center[1] - cam.y, box.center[2] - cam.z
    dist = round(math.sqrt(dx * dx + dy * dy + dz * dz), 2)
    if dist > cam.far:
        return {"visible": False, "reason": "too_far", "distance": dist}
    if not in_frustum(cam, box):
        return {"visible": False, "reason": "out_of_frustum", "distance": dist}
    if occluder_boxes is None:
        boxes = [b for b in (box_from(s) for s in (occluder_states or [])) if b is not None]
    else:
        boxes = occluder_boxes
    if boxes and occluded(cam, box, boxes):
        return {"visible": False, "reason": "occluded", "distance": dist}
    return {"visible": True, "reason": "in_view", "distance": dist}
