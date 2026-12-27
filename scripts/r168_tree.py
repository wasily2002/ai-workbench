# -*- coding: utf-8 -*-
"""R168 树冠取证（v2）：相机站到树正南 9 m 抬头看冠，避免树被切成半边。"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
from wb_shot import wb_session, login

J = lambda s, code: json.loads(s.js('(() => JSON.stringify(%s))()' % code))


def cam(s, px, pz, pitch, yaw, ms=900):
    s.js("(() => { const U = window.__uni3d; if (U.driving && U.driving()) U.drive(false);"
         " U.pos(%f, %f); U.view(%f, %f); return 'ok'; })()" % (px, pz, pitch, yaw))
    s.page.wait_for_timeout(ms)


with wb_session(width=1280, height=800, tag='r168') as s:
    tok = login()
    s.goto_world(tier='mid', token=tok, land=True)

    info = J(s, """(() => {
      const tr = window.__uni3d.trees()[0];
      const n = Math.min(tr.count, 400);
      const M = new THREE.Matrix4(), v = new THREE.Vector3();
      const out = [];
      for (let i = 0; i < n; i++) {
        tr.getMatrixAt(i, M); v.setFromMatrixPosition(M);
        out.push({x: +v.x.toFixed(2), z: +v.z.toFixed(2)});
      }
      out.sort((a, b) => (a.x * a.x + a.z * a.z) - (b.x * b.x + b.z * b.z));
      return {tier: window.__uni3d.treeTier(), near: out.slice(0, 4)};
    })()""")
    print('TREE', json.dumps(info, ensure_ascii=False), flush=True)

    near = info['near']
    for k, t in enumerate(near[:2]):
        cam(s, t['x'], t['z'] + 9.0, 0.30, 0, 1000)
        s.shot('tree%d' % k)
    t = near[0]
    cam(s, t['x'] + 1.0, t['z'] + 3.5, 0.62, 0, 1000)
    s.shot('tree-near')
    cam(s, t['x'] + 1.2, t['z'] + 1.4, 0.95, 0, 1000)
    s.shot('crown-up')
    cam(s, 0, 96, -0.06, 0, 1000)
    s.shot('street')
    print('PERF', json.dumps(J(s, """(() => ({tris: window.__wbRenderer.info.render.triangles,
      calls: window.__wbRenderer.info.render.calls}))()"""), ensure_ascii=False), flush=True)
