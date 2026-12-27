"""R155：车流避让路面障碍 —— 把一只垃圾桶踢到车道上，看车流是不是真的停下来再绕过去。

测的不是「桶怎么飞过去的」（R154 已经验过），而是**反向**：
障碍物进了车道之后，kinematic 车流会不会像以前那样照直碾过去。

  A 目标    找一条 alongZ 车道，挑离它最近、靠城中心的桶
  B 踢过去  给桶横向速度，让它飞 8~10 m 落进车道
  C 采样    90 帧 × 0.1 s：blocks / 每辆车的 (t, v, blkT, avoid)
  D 判据    最近那辆车 v→0（停住）、blkT>1.2（停够时间）、|avoid|>2.2（真的绕了）
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402

TICK = ("() => { for (let i = 0; i < 6; i++) window.__wbPhy.tick(1 / 120);"
        " window.__wbVeh.stepPeds(1 / 20); return 'ok'; }")


def run(s, sec):
    for _ in range(max(1, int(round(sec / 0.05)))):
        s.js(TICK)


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


out = {}
with wb_session(width=1280, height=800, tag="r155") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__wbPhy && window.__wbPhy.stat().ready === true", 90000)
    s.js("() => { window.__wbVeh.start(); return 'ok'; }")
    s.wait("() => window.__wbVeh && window.__wbVeh.trf && window.__wbVeh.trf().on === true", 60000)
    run(s, 1.0)

    # ---------- A：挑桶 + 找车道 ----------
    pick = J(s, """(() => {
      const V = window.__wbVeh;
      const cars = V.cars().filter(c => c.alongZ && Math.abs(c.t) < 70 && c.v > 4);
      const bins = V.props(100000).filter(p => p.k === 1);
      if (!cars.length || !bins.length) return { err: 'no car/bin' };
      // 选跑得最快的那辆，把它前方 26 m 的车道中心当落点
      cars.sort((a, b) => b.v - a.v);
      const c = cars[0];
      const laneX = c.road + c.lane;
      const tz = c.t + c.dir * 10;
      let bp = bins[0];
      for (const p of bins) if (Math.abs(p.x) + Math.abs(p.z) < Math.abs(bp.x) + Math.abs(bp.z)) bp = p;
      return { mi: bp.mi, x: +laneX.toFixed(2), z: +tz.toFixed(2), carT: c.t, idx: c.i,
               carDir: c.dir, carV: +c.v.toFixed(2), road: c.road, lane: c.lane };
    })()""")
    print("A 目标:", pick)
    if not pick or "err" in pick:
        print("RESULT", json.dumps({"ok": False, "reason": "no target"}))
    else:
        # ---------- B：把桶摆到车道上（模拟「被撞飞的桶滚进车道」的终态） ----------
        s.js(f"() => window.__wbVeh.propPlace({pick['mi']}, {pick['x']}, 10.4, {pick['z']})")
        run(s, 1.2)
        landed = J(s, f"window.__wbVeh.propOne({pick['mi']})")
        print("B 落点:", landed)

        # ---------- C：全程只盯「那一辆」车 ----------
        # 之前是「取离障碍最近的车」，车流是连续流，前车通过后下一辆顶上，
        # 统计会把几辆车混在一起，结论来回摆。改成锁死 index，从头跟到尾。
        CIDX = pick["idx"]
        OX, OZ = pick["x"], pick["z"]
        probe1 = """(() => {
          const cars = window.__wbVeh.cars();
          const c = cars.find(o => o.i === %d);
          if (!c) return { nb: 0, n: null };
          const lat = c.alongZ ? Math.abs(%f - c.x) : Math.abs(%f - c.z);
          const d = c.alongZ ? (%f - c.z) * c.dir : (%f - c.x) * c.dir;
          return { nb: 1, n: { d: +d.toFixed(2), v: c.v, blkT: c.blkT, avoid: c.avoid, lat: +lat.toFixed(2) } };
        })()""" % (CIDX, OX, OZ, OZ, OX)
        sample = []
        for i in range(230):
            sample.append(J(s, probe1))
            run(s, 0.1)

        vs = [o["n"]["v"] for o in sample if o["n"]]
        blks = [o["n"]["blkT"] for o in sample if o["n"]]
        avs = [o["n"]["avoid"] for o in sample if o["n"]]
        dmin = min([o["n"]["d"] for o in sample if o["n"]] or [999])
        nframe = sum(1 for o in sample if o["nb"] > 0)
        print("C 采样: 有障碍的帧 %d/%d" % (nframe, len(sample)))
        if vs:
            print("   最小前距 %.2f m / v min %.2f max %.2f / blkT max %.2f / |avoid| max %.2f"
                  % (dmin, min(vs), max(vs), max(blks), max(abs(a) for a in avs)))
        for k, o in enumerate(sample):
            if k % 6:
                continue
            n = o["n"]
            if n:
                print("   t=%4.1fs nb=%d d=%5.2f v=%5.2f blkT=%4.2f avoid=%5.2f"
                      % (k * 0.1, o["nb"], n["d"], n["v"], n["blkT"], n["avoid"]))

        ok_stop = bool(vs) and min(vs) < 1.0
        ok_hold = bool(blks) and max(blks) > 1.25
        ok_avoid = bool(avs) and max(abs(a) for a in avs) > 2.5
        ok_pass = bool(vs) and dmin < -1.0

        # ---------- C2：换一条车道，左右各堵一只 → 无路可绕，必须停死 ----------
        s.js(f"() => {{ window.__c1lane = {pick['road'] + pick['lane']:.2f}; return 'ok'; }}")
        # 单侧障碍时车会「边减速边打方向」，减速到 0.5 m/s 左右就贴着过去了，
        # 这其实是更好的驾驶行为，但证明不了「停死」这个能力存在。
        # 所以再来一组：车道左右各放一只桶，车没有可绕的缝，只能停住等。
        p2 = J(s, """(() => {
      const V = window.__wbVeh;
      const skip = window.__c1lane || 1e9;
      const cars = V.cars().filter(c => c.alongZ && Math.abs(c.t) < 250 && c.v > 3 &&
                                        Math.abs(c.road + c.lane - skip) > 25);
      const bins = V.props(100000).filter(p => p.k === 1);
      if (cars.length < 1 || bins.length < 2) return { err: 'few' };
      cars.sort((a, b) => b.v - a.v);
      const c = cars[0];
      return { a: bins[0].mi, b: bins[1].mi, laneX: +(c.road + c.lane).toFixed(2), idx: c.i,
               z: +(c.t + c.dir * 14).toFixed(2), v: +c.v.toFixed(2), dir: c.dir };
    })()""")
        print("C2 双堵:", p2)
        v2 = []
        if p2 and "err" not in p2:
            s.js(f"() => window.__wbVeh.propPlace({p2['a']}, {p2['laneX'] - 1.75:.2f}, 10.4, {p2['z']:.2f})")
            s.js(f"() => window.__wbVeh.propPlace({p2['b']}, {p2['laneX'] + 1.75:.2f}, 10.4, {p2['z']:.2f})")
            run(s, 0.8)
            probe2 = """(() => {
              const cars = window.__wbVeh.cars();
              const c = cars.find(o => o.i === %d);
              if (!c) return { nb: 0, n: null };
              const lat = c.alongZ ? Math.abs(%f - c.x) : Math.abs(%f - c.z);
              const d = c.alongZ ? (%f - c.z) * c.dir : (%f - c.x) * c.dir;
              return { nb: 1, n: { d: +d.toFixed(2), v: c.v, blkT: c.blkT, avoid: c.avoid, lat: +lat.toFixed(2) } };
            })()""" % (p2["idx"], p2["laneX"], p2["z"], p2["z"], p2["laneX"])
            for i in range(160):
                o = J(s, probe2)
                if o["n"]:
                    v2.append(o["n"])
                run(s, 0.1)
            if v2:
                print("  双堵: dmin %.2f / vmin %.2f / blkTmax %.2f / |avoid|max %.2f"
                      % (min(o["d"] for o in v2), min(o["v"] for o in v2),
                         max(o["blkT"] for o in v2), max(abs(o["avoid"]) for o in v2)))
                for k in range(0, len(v2), 15):
                    o = v2[k]
                    print("   t=%4.1fs d=%5.2f v=%5.2f blkT=%4.2f avoid=%5.2f"
                          % (k * 0.1, o["d"], o["v"], o["blkT"], o["avoid"]))
        ok_stop2 = bool(v2) and min(o["v"] for o in v2) < 0.1

        out = {"ok": ok_stop and ok_hold and ok_avoid and ok_pass and ok_stop2,
               "stop": ok_stop, "hold": ok_hold, "avoid": ok_avoid, "pass": ok_pass,
               "stop2": ok_stop2,
               "vmin": round(min(vs), 2) if vs else None,
               "blkTmax": round(max(blks), 2) if blks else None,
               "avoidMax": round(max(abs(a) for a in avs), 2) if avs else None,
               "dmin": None if dmin > 900 else round(dmin, 2),
               "v2min": round(min(o["v"] for o in v2), 2) if v2 else None,
               "landed": landed}
        print("RESULT", json.dumps(out, ensure_ascii=False))

        # ---------- 截图 ----------
        # 头几版都拍不到「车停在桶前」：走路相机 view() 的 yaw 约定一直没摸清，
        # 站在侧上方时障碍常常在画面外。改用第三人称：把玩家车摆到桶后面 9 m、
        # 车头朝车流方向，追尾相机一定能同时框住 桶 + 停着的那辆车。
        s.js("() => { try { window.__uni3d.drive(false); } catch (e) {} try { window.__uni3d.drive(true); } catch (e) {} return 'ok'; }")
        run(s, 0.3)
        ix = (p2.get("laneX", 0) if p2 and "err" not in p2 else (landed["x"] if landed else 0))
        iz = (p2.get("z", 0) if p2 and "err" not in p2 else (landed["z"] if landed else 0))
        dz = (p2.get("dir", -1) if p2 and "err" not in p2 else -1)
        yaw_car = 3.14159265 if dz > 0 else 0.0
        s.js(f"() => window.__wbVeh.groundPose({ix:.2f}, {iz - dz * 9:.2f}, {yaw_car:.4f})")
        run(s, 0.8)
        s.shot("avoid")
        print("[avoid]")
        s.js("() => { try { window.__wbVeh.stop(); } catch (e) {} try { window.__uni3d.drive(false); } catch (e) {} return 'ok'; }")
        run(s, 0.3)
        for k, (dx, dz2, yaw) in enumerate([(9, 8, 2.35), (-9, 8, 3.93)]):
            s.js(f"() => {{ window.__uni3d.pos({ix + dx:.2f}, {iz + dz2:.2f}); return 'ok'; }}")
            s.js(f"() => {{ window.__uni3d.view(-0.34, {yaw}); return 'ok'; }}")
            run(s, 0.3)
            s.shot(f"avoid{k}")
            print("[avoid%d]" % k)

print("OUT", json.dumps(out, ensure_ascii=False))




