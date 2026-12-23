/* R82：JS 镜像与 Python 的对照测试（node --test tests/js）
 *
 * 金标准向量由 Python 侧生成（scripts/gen_visibility_golden.py 的产物已在仓库里）。
 * 每条只比 visible / reason / distance（距离容差 0.01 m）。
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { check, boxFrom, cameraFrom, cull } from "../../hud/visibility.js";

const here = dirname(fileURLToPath(import.meta.url));
const goldenPath = join(here, "..", "..", "eval", "fixtures", "visibility_golden.json");
const cases = JSON.parse(readFileSync(goldenPath, "utf8"));

test("金标准向量逐条一致", () => {
  assert.ok(cases.length >= 8, "向量数量太少，说明生成脚本没跑");
  for (const c of cases) {
    const r = check(c.camera, c.target, c.occluders);
    assert.equal(r.visible, c.expect.visible, `${c.name} visible`);
    assert.equal(r.reason, c.expect.reason, `${c.name} reason`);
    if (c.expect.distance === null) {
      assert.equal(r.distance, null, `${c.name} distance`);
    } else {
      assert.ok(Math.abs(r.distance - c.expect.distance) <= 0.01,
        `${c.name} distance ${r.distance} vs ${c.expect.distance}`);
    }
  }
});

test("底面中心口径与后端一致", () => {
  const b = boxFrom({ pose: { x: 1, y: 2, z: 3 }, size: { w: 2, h: 4, d: 6 } });
  assert.equal(b.cx, 1);
  assert.equal(b.cz, 3);
  assert.equal(b.cy, 4);
  assert.equal(b.hy, 2);
});

test("朝向向量可替代 yaw", () => {
  const cam = cameraFrom({ pos: { x: 0, y: 0, z: 0 }, look: { x: 0, y: 0, z: -1 } });
  assert.ok(Math.abs(cam.yaw) < 1e-9);
  const r = check(cam, { pose: { x: 0, y: 0, z: -10 }, size: { w: 1, h: 1, d: 1 } });
  assert.equal(r.reason, "in_view");
});

test("批量剔除：预建 Box 与逐条判定结论一致", () => {
  const cam = cameraFrom({ pos: { x: 0, y: 1.7, z: 0 }, yaw: 0, fov_h: 60 });
  const wall = boxFrom({ pose: { x: 0, y: 0, z: -10 }, size: { w: 8, h: 3, d: 0.4 } });
  const states = [
    { id: "front", state: { pose: { x: 0, y: 0, z: -20 }, size: { w: 1, h: 2, d: 1 } } },
    { id: "behind", state: { pose: { x: 0, y: 0, z: 20 }, size: { w: 1, h: 2, d: 1 } } },
    { id: "side", state: { pose: { x: 30, y: 0, z: -5 }, size: { w: 1, h: 2, d: 1 } } },
    { id: "nopo", state: { battery: 1 } },
  ];
  const out = cull(cam, states, [wall]);
  const byId = Object.fromEntries(out.map((o) => [o.id, o]));
  assert.equal(byId.front.visible, false, "被墙挡住");
  assert.equal(byId.front.reason, "occluded");
  assert.equal(byId.behind.visible, false);
  assert.equal(byId.side.visible, false);
  assert.equal(byId.nopo.reason, "no_pose");
});
