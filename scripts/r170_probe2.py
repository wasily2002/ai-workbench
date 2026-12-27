"""R170 probe2：找白盘的宿主。打印 r 0.30~0.95 非实例化圆柱的世界坐标与父链。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


with wb_session(width=1280, height=800, tag="r170b") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__uni3d.surface().mode === 'ground'", 90000)
    s.page.wait_for_timeout(1500)

    out = J(s, """(() => {
      const S = window.__uni3d.surfScene();
      const res = [];
      const v = new THREE.Vector3();
      S.updateMatrixWorld(true);
      S.traverse(o => {
        if (!o.isMesh || o.isInstancedMesh) return;
        const g = o.geometry; if (!g) return;
        if (g.type !== 'CylinderGeometry') return;
        g.computeBoundingSphere();
        const r = g.boundingSphere.radius;
        if (r < 0.30 || r > 0.95) return;
        const m = o.material;
        o.getWorldPosition(v);
        const chain = [];
        let p = o;
        for (let i = 0; i < 4 && p; i++) { chain.push(p.name || p.type); p = p.parent; }
        res.push({ r: +r.toFixed(3), col: m.color ? m.color.getHexString() : '-',
                   x: +v.x.toFixed(2), y: +v.y.toFixed(2), z: +v.z.toFixed(2),
                   chain: chain.join('<'),
                   scl: [+o.scale.x.toFixed(2), +o.scale.y.toFixed(2), +o.scale.z.toFixed(2)] });
      });
      return res.slice(0, 30);
    })()""")
    print("HOST", json.dumps(out, ensure_ascii=False, indent=1), flush=True)
