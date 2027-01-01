# -*- coding: utf-8 -*-
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, wb_session

JS = """() => {
  const u = window.__uni3d;
  if (!u) return {err:'no uni3d'};
  const c = u.camera;
  const kids = (c.children || []).map(o => o.type + ':' + (o.name || ''));
  const grp = (c.children || []).find(o => o.type === 'Group');
  let proj = null;
  if (grp && u.THREE) {
    const v = new u.THREE.Vector3();
    grp.getWorldPosition(v);
    const p2 = v.clone().project(c);
    proj = {world: v.toArray().map(n => +n.toFixed(2)), ndc: [p2.x, p2.y, p2.z].map(n => +n.toFixed(3))};
  }
  return {camKids: kids, groupChildren: grp ? grp.children.map(o => o.type) : null,
          proj, fov: c.fov, near: c.near, far: c.far,
          canvases: document.querySelectorAll('canvas').length,
          visible: grp ? grp.visible : null};
}"""

with wb_session(width=1440, height=900, tag="r174dbg") as s:
    p = s.page
    p.goto(BASE + "/hud/universe3d.html?enter=1", wait_until="load")
    p.wait_for_function("() => typeof window.__uni3d === 'object'", timeout=90000)
    p.wait_for_timeout(9000)
    import json
    print(json.dumps(p.evaluate(JS), ensure_ascii=False, indent=1))
    print("worldsite loaded:", p.evaluate("() => !!window.WBWin"))
    p.screenshot(path=r"D:\wbshots\r174dbg-world.png")
