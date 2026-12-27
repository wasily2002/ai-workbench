"""R170 probe5：把挡在轮心前方的那个 InstancedMesh 全部参数打印出来。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


with wb_session(width=1280, height=800, tag="r170e") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__uni3d.surface().mode === 'ground'", 90000)
    s.page.wait_for_timeout(1200)
    s.js("""(() => { const U = window.__uni3d; if (U.driving()) U.drive(false);
      U.pos(-6.15, -37.8 - 3.1); U.view(-0.12, 0); return 'ok'; })()""")
    s.page.wait_for_timeout(1400)

    out = J(s, """(() => {
      const cam = window.__wbView.camera;
      const S = window.__uni3d.surfScene();
      const rc = new THREE.Raycaster();
      rc.setFromCamera(new THREE.Vector2(945 / 1280 * 2 - 1, -(585 / 800 * 2 - 1)), cam);
      const hs = rc.intersectObjects(S.children, true).slice(0, 4);
      const P = window.__uni3d.surface();
      return hs.map(h => {
        const o = h.object, m = o.material, g = o.geometry;
        const reg = Object.keys(P).filter(k => P[k] === o);
        return { d: +h.distance.toFixed(2), inst: h.instanceId === undefined ? -1 : h.instanceId,
                 type: o.type, reg: reg, geo: g ? g.type : '-',
                 gp: g && g.parameters ? g.parameters : null,
                 mat: m ? m.type : '-', col: m && m.color ? m.color.getHexString() : '-',
                 op: m ? m.opacity : -1, tr: m ? !!m.transparent : false,
                 bl: m ? (m.blending === undefined ? -1 : m.blending) : -1,
                 dep: m ? m.depthWrite : null, ro: o.renderOrder,
                 vis: o.visible, mapped: m ? !!m.map : false };
      });
    })()""")
    print("DETAIL", json.dumps(out, ensure_ascii=False, indent=1)[:3000], flush=True)
