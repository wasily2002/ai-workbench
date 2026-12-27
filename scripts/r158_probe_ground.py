"""R158 探针：车到底坐在哪一层上 —— 车流 y = groundY+0.02，路面 mesh 在哪一层？

用户报告「车轮子都跑地面下边去了」。先量三件事：
  1. groundY(x,z) 车流用的地形高度
  2. 场景里所有 PlaneGeometry 实例网格的 y（路面/人行道/标线各就各位）
  3. cityY 与 groundY 的差
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


with wb_session(width=900, height=620, tag="r158p") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__wbPhy && window.__wbPhy.stat().ready === true", 90000)
    s.page.wait_for_timeout(2500)

    print("groundY:", J(s, "window.__uni3d.groundProbe([[116.5,20],[0,96],[120,0]])"), flush=True)

    print("planes:", json.dumps(J(s, """(() => {
      const S = window.__uni3d.surfScene();
      const out = [];
      S.traverse(o => {
        if (!o.isInstancedMesh) return;
        const g = o.geometry;
        if (!g || g.type !== 'PlaneGeometry') return;
        const a = o.instanceMatrix.array;
        const ys = [];
        for (let i = 0; i < Math.min(o.count, 4); i++) ys.push(+a[i * 16 + 13].toFixed(3));
        out.push({ n: o.count, ys: ys, mat: (o.material && o.material.name) || '' });
      });
      return out;
    })()"""), ensure_ascii=False)[:1200], flush=True)

    print("cars:", json.dumps(J(s, """(() => {
      const V = window.__wbVeh;
      const c = V.cars().filter(o => o.alongZ && Math.abs(o.t) < 300)[0];
      return c ? { t: c.t, road: c.road, lane: c.lane, gy: c.gy } : null;
    })()"""), ensure_ascii=False), flush=True)

print("done")
