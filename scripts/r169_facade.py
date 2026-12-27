# -*- coding: utf-8 -*-
"""R169 立面取证：街景 / 斜看两侧立面 / 单栋正面近景。"""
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


with wb_session(width=1280, height=800, tag='r169') as s:
    tok = login()
    s.goto_world(tier='mid', token=tok, land=True)

    info = J(s, """(() => {
      const b = (window.__uni3d.surfaceBuildings() || []);
      const near = b.map(v => ({x: +(v.x || 0).toFixed(1), z: +(v.z || 0).toFixed(1),
                                h: +(v.h || 0).toFixed(1), hw: +(v.hw || 0).toFixed(1),
                                hd: +(v.hd || 0).toFixed(1)}))
                    .sort((p, q) => (p.x*p.x + p.z*p.z) - (q.x*q.x + q.z*q.z)).slice(0, 6);
      return {n: b.length, near};
    })()""")
    print('BLD', json.dumps(info, ensure_ascii=False), flush=True)

    cam(s, 0, 96, -0.06, 0, 1100)
    s.shot('street')
    cam(s, 12, 70, 0.28, -0.95, 1100)
    s.shot('facade-side')
    cam(s, -16, 40, 0.42, 1.15, 1100)
    s.shot('facade-side2')
    # 单栋正面：挑一栋矮楼（h 18–40），站到东侧 12 m，两个 yaw 各拍一张
    # （yaw 的世界朝向在本页不直观，正反各拍一张必然有一张正对楼面）
    low = [v for v in info['near'] if 18 <= v['h'] <= 40] or info['near']
    b = sorted(low, key=lambda v: v['h'])[0]
    cam(s, b['x'] + b['hw'] + 12, b['z'], 0.30, 1.5708, 1100)
    s.shot('facade-one')
    cam(s, b['x'] + b['hw'] + 12, b['z'], 0.30, -1.5708, 1100)
    s.shot('facade-two')
    print('PERF', json.dumps(J(s, """(() => ({tris: window.__wbRenderer.info.render.triangles,
      calls: window.__wbRenderer.info.render.calls,
      trees: window.__wbRenderer.info.render.triangles}))()"""), ensure_ascii=False), flush=True)
