"""R170 probe：白色圆盘到底是什么。

现象：停放车每个轮心处有一个直径约 1.0 m 的纯白正圆，把轮胎完全盖住 ——
轮胎材质是 0x14161a（近黑），屏幕上却是白的。先读真实场景，不猜。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


with wb_session(width=1280, height=800, tag="r170") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__uni3d.surface().mode === 'ground'", 90000)
    s.page.wait_for_timeout(1500)

    out = J(s, """(() => {
      const S = window.__uni3d.surfScene();
      const rows = [];
      const c = new THREE.Vector3();
      S.traverse(o => {
        if (!(o.isMesh || o.isInstancedMesh)) return;
        const g = o.geometry; if (!g) return;
        g.computeBoundingSphere();
        const bs = g.boundingSphere;
        const m = o.material;
        const cols = Array.isArray(m) ? m.map(x => x && x.color ? x.color.getHexString() : '-') : [(m && m.color) ? m.color.getHexString() : '-'];
        rows.push({
          geo: g.type,
          r: +bs.radius.toFixed(3),
          inst: o.isInstancedMesh ? o.count : 0,
          mat: Array.isArray(m) ? 'multi' : m.type,
          col: cols[0],
          map: Array.isArray(m) ? !!m[0].map : !!m.map,
          vis: o.visible,
        });
      });
      // 只留「半径 0.4~0.9 的圆盘类」和所有 InstancedMesh
      const disk = rows.filter(r => /Circle|Cylinder/.test(r.geo) && r.r > 0.3 && r.r < 1.0);
      const inst = rows.filter(r => r.inst > 0);
      return {total: rows.length, disk: disk.slice(0, 20), inst: inst.slice(0, 30)};
    })()""")
    print("PROBE", json.dumps(out, ensure_ascii=False, indent=1)[:4000], flush=True)

    # 白车实例的最外层 group 结构
    out2 = J(s, """(() => {
      const S = window.__uni3d.surfScene();
      const names = [];
      S.children.forEach((o, i) => names.push({i: i, type: o.type, name: o.name || '',
        n: o.children ? o.children.length : 0}));
      return {children: names};
    })()""")
    print("SCENE", json.dumps(out2, ensure_ascii=False)[:2500], flush=True)
