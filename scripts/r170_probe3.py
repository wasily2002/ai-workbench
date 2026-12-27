"""R170 probe3：用射线打到轮心像素，看命中的是谁。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


with wb_session(width=1280, height=800, tag="r170c") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__uni3d.surface().mode === 'ground'", 90000)
    s.page.wait_for_timeout(1200)
    # 站到最近停放车旁（与 r160 的 close 机位一致）
    s.js("""(() => {
      const U = window.__uni3d; if (U.driving()) U.drive(false);
      U.pos(-6.15, -37.8 - 3.1); U.view(-0.12, 0);
      return 'ok'; })()""")
    s.page.wait_for_timeout(1400)

    keys = J(s, "Object.keys(window).filter(k => /wb|uni|three|THREE/i.test(k))")
    print("KEYS", keys, flush=True)

    out = J(s, """(() => {
      const cam = window.__wbCamera || window.__cam || (window.__wbView && window.__wbView.cam);
      if (!cam) return {err: 'no camera'};
      const S = window.__uni3d.surfScene();
      const rc = new THREE.Raycaster();
      const hits = [];
      // 在轮心附近扫 5 个点（1280x800），y 从 0.55~0.75 屏高
      const pts = [[945, 585], [900, 560], [870, 530], [1000, 600], [955, 620]];
      for (const [px, py] of pts) {
        const ndc = new THREE.Vector2(px / 1280 * 2 - 1, -(py / 800 * 2 - 1));
        rc.setFromCamera(ndc, cam);
        const hs = rc.intersectObjects(S.children, true).slice(0, 3).map(h => {
          const m = h.object.material;
          return { d: +h.distance.toFixed(2),
                   type: h.object.type,
                   geo: h.object.geometry ? h.object.geometry.type : '-',
                   col: m && m.color ? m.color.getHexString() : '-',
                   map: m ? !!m.map : false,
                   inst: h.instanceId !== undefined ? h.instanceId : -1 };
        });
        hits.push({px, py, hs});
      }
      return {hits};
    })()""")
    print("RAY", json.dumps(out, ensure_ascii=False, indent=1)[:3500], flush=True)
