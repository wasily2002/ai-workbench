"""R170 probe4：拿到相机再打射线。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


with wb_session(width=1280, height=800, tag="r170d") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__uni3d.surface().mode === 'ground'", 90000)
    s.page.wait_for_timeout(1200)
    s.js("""(() => { const U = window.__uni3d; if (U.driving()) U.drive(false);
      U.pos(-6.15, -37.8 - 3.1); U.view(-0.12, 0); return 'ok'; })()""")
    s.page.wait_for_timeout(1400)

    shape = J(s, """(() => {
      const V = window.__wbView;
      const o = {};
      for (const k in V) { const v = V[k]; o[k] = (v && v.isCamera) ? 'CAMERA' : (typeof v); }
      return o;
    })()""")
    print("VIEW", json.dumps(shape, ensure_ascii=False)[:1200], flush=True)

    out = J(s, """(() => {
      const V = window.__wbView;
      let cam = null;
      for (const k in V) if (V[k] && V[k].isCamera) cam = V[k];
      if (!cam) return {err: 'still none'};
      const S = window.__uni3d.surfScene();
      const rc = new THREE.Raycaster();
      const pts = [[945, 585], [900, 560], [870, 530], [1000, 600], [955, 620]];
      const hits = [];
      for (const p of pts) {
        const ndc = new THREE.Vector2(p[0] / 1280 * 2 - 1, -(p[1] / 800 * 2 - 1));
        rc.setFromCamera(ndc, cam);
        const hs = rc.intersectObjects(S.children, true).slice(0, 4).map(h => {
          const m = h.object.material;
          return { d: +h.distance.toFixed(2), t: h.object.type,
                   geo: h.object.geometry ? h.object.geometry.type : '-',
                   col: m && m.color ? m.color.getHexString() : '-',
                   map: m ? !!m.map : false,
                   inst: h.instanceId !== undefined ? h.instanceId : -1 };
        });
        hits.push({p: p, hs: hs});
      }
      return {hits};
    })()""")
    print("RAY", json.dumps(out, ensure_ascii=False, indent=1)[:3500], flush=True)
