/* R82 · 几何可见性（前端镜像）
 *
 * 这是 app/visibility.py 的 JS 版本：同一套判据、同一套原因码、同一套米制约定。
 * 为什么允许存在两份实现：渲染循环在浏览器里逐帧跑，不能回后端问一次「这一帧看得见吗」。
 * 怎么保证两份不走形：`eval/fixtures/visibility_golden.json` 由 Python 生成，
 * `tests/js/visibility.test.mjs` 逐条比对——任何一边改了数学，两边测试同时红。
 *
 * 约定（与后端一致）：
 *   pos  {x,y,z} 米；yaw 弧度（0 = 朝 -Z）；pitch 抬头为正；fov_h 度或弧度在 camera 里给的是「度」；
 *   pose 是**底面中心**，size 是包围盒长宽高；缺 pose 一律判不可见。
 * 原因码：in_view | out_of_frustum | occluded | too_far | no_pose | no_camera
 */

export const DEFAULT_FOV_H = 60;
export const DEFAULT_NEAR = 0.5;
export const DEFAULT_FAR = 5000;

export function cameraFrom(d) {
  if (!d) return null;
  const p = d.pos || {};
  const look = d.look || d.forward || {};
  let yaw = d.yaw;
  let pitch = d.pitch || 0;
  if (yaw === undefined || yaw === null) {
    const fx = Number(look.x ?? 0) || 0;
    const fz = Number(look.z ?? -1) || -1;
    yaw = Math.atan2(fx, -fz);
    if (look.y !== undefined && look.y !== null) {
      pitch = Math.asin(Math.max(-1, Math.min(1, Number(look.y))));
    }
  }
  return {
    x: Number(p.x ?? 0) || 0, y: Number(p.y ?? 0) || 0, z: Number(p.z ?? 0) || 0,
    yaw: Number(yaw) || 0, pitch: Number(pitch) || 0,
    fov_h: ((d.fov_h ?? DEFAULT_FOV_H) * Math.PI) / 180,
    near: d.near ?? DEFAULT_NEAR, far: d.far ?? DEFAULT_FAR,
  };
}

export function forwardOf(cam) {
  const cp = Math.cos(cam.pitch);
  return [Math.sin(cam.yaw) * cp, Math.sin(cam.pitch), -Math.cos(cam.yaw) * cp];
}

export function basisOf(cam) {
  const right = [Math.cos(cam.yaw), 0, Math.sin(cam.yaw)];
  const f = forwardOf(cam);
  const up = [
    f[1] * right[2] - f[2] * right[1],
    f[2] * right[0] - f[0] * right[2],
    f[0] * right[1] - f[1] * right[0],
  ];
  const n = Math.hypot(up[0], up[1], up[2]) || 1;
  return [right, [up[0] / n, up[1] / n, up[2] / n]];
}

export function boxFrom(state) {
  if (!state) return null;
  const pose = state.pose || {};
  if (pose.x === undefined || pose.y === undefined || pose.z === undefined) return null;
  const size = state.size || {};
  const w = Number(size.w ?? 1), h = Number(size.h ?? 1), d = Number(size.d ?? 1);
  return {
    cx: Number(pose.x), cy: Number(pose.y) + h / 2, cz: Number(pose.z),
    hx: Math.max(w, 1e-3) / 2, hy: Math.max(h, 1e-3) / 2, hz: Math.max(d, 1e-3) / 2,
  };
}

export function inFrustum(cam, box) {
  const f = forwardOf(cam);
  const [r, u] = basisOf(cam);
  const vx = box.cx - cam.x, vy = box.cy - cam.y, vz = box.cz - cam.z;
  const dist = Math.hypot(vx, vy, vz);
  const radius = Math.hypot(box.hx, box.hy, box.hz);
  if (dist > cam.far && dist > 1e-6) {
    const ang = Math.acos(Math.max(-1, Math.min(1,
      (vx / dist) * f[0] + (vy / dist) * f[1] + (vz / dist) * f[2])));
    const margin = Math.atan2(radius, dist);
    if (ang - margin > cam.fov_h / 2) return false;
  }
  const projF = vx * f[0] + vy * f[1] + vz * f[2];
  if (projF + radius < cam.near || projF - radius > cam.far) return false;
  if (projF <= cam.near) return true;
  const halfW = Math.tan(cam.fov_h / 2) * projF;
  for (const axis of [r, u]) {
    const projC = vx * axis[0] + vy * axis[1] + vz * axis[2];
    const projE = Math.abs(axis[0]) * box.hx + Math.abs(axis[1]) * box.hy
      + Math.abs(axis[2]) * box.hz;
    if (Math.abs(projC) - projE > halfW) return false;
  }
  return true;
}

function segmentBoxT(o, tgt, box) {
  let tmin = 0, tmax = 1;
  const axes = [[o[0], tgt[0] - o[0], box.cx, box.hx], [o[1], tgt[1] - o[1], box.cy, box.hy],
    [o[2], tgt[2] - o[2], box.cz, box.hz]];
  for (const [orig, dir, c, h] of axes) {
    const lo = c - h, hi = c + h;
    if (Math.abs(dir) < 1e-9) {
      if (orig < lo || orig > hi) return null;
      continue;
    }
    let t1 = (lo - orig) / dir, t2 = (hi - orig) / dir;
    if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
    tmin = Math.max(tmin, t1);
    tmax = Math.min(tmax, t2);
    if (tmin > tmax) return null;
  }
  return tmin;
}

export function occluded(cam, target, occluders) {
  const o = [cam.x, cam.y, cam.z];
  const tgt = [target.cx, target.cy, target.cz];
  const tdist = Math.hypot(tgt[0] - o[0], tgt[1] - o[1], tgt[2] - o[2]);
  for (const b of occluders) {
    if (b === target) continue;
    const reach = tdist + b.hx + b.hy + b.hz;
    const bd = Math.hypot(b.cx - o[0], b.cy - o[1], b.cz - o[2]);
    if (bd > reach) continue;
    const t = segmentBoxT(o, tgt, b);
    if (t !== null && t > 1e-4 && t < 0.999) return true;
  }
  return false;
}

/** 总入口。返回 {visible, reason, distance}；不抛异常。 */
export function check(camera, targetState, occluderStates) {
  const cam = camera && camera.fov_h !== undefined && camera.near !== undefined
    ? camera : cameraFrom(camera);
  if (!cam) return { visible: true, reason: "no_camera", distance: null };
  const box = boxFrom(targetState);
  if (!box) return { visible: false, reason: "no_pose", distance: null };
  const dist = Math.round(Math.hypot(box.cx - cam.x, box.cy - cam.y, box.cz - cam.z) * 100) / 100;
  if (dist > cam.far) return { visible: false, reason: "too_far", distance: dist };
  if (!inFrustum(cam, box)) return { visible: false, reason: "out_of_frustum", distance: dist };
  const boxes = (occluderStates || []).map(boxFrom).filter(Boolean);
  if (boxes.length && occluded(cam, box, boxes)) {
    return { visible: false, reason: "occluded", distance: dist };
  }
  return { visible: true, reason: "in_view", distance: dist };
}

/** 批量剔除：预建一次 Box，逐帧只做判定（渲染循环走这个）。 */
export function cull(cam, states, occluderBoxes) {
  const boxes = (occluderBoxes || []).filter(Boolean);
  const out = [];
  for (const s of states) {
    const b = boxFrom(s.state || s);
    if (!b) { out.push({ id: s.id, visible: false, reason: "no_pose" }); continue; }
    const r = check(cam, s.state || s, []);
    if (!r.visible) { out.push({ id: s.id, visible: false, reason: r.reason }); continue; }
    const blocked = occluded(cam, b, boxes);
    out.push({ id: s.id, visible: !blocked, reason: blocked ? "occluded" : "in_view" });
  }
  return out;
}
