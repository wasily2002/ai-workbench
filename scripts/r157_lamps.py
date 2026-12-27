"""R157：车流灯语 —— 车在减速/停时尾灯要亮，要并线绕障时转向灯要闪。

R155 让车流会绕开路面障碍了，但整条街上没有一盏灯跟着变：车在 6 m 外停死、
打方向绕过去，从后面看还是「一辆匀速的铁盒子在平移」。真实世界读「这辆车想干什么」
靠的全是灯。

场景照 R155 的 C2（双侧堵死）：在一条车道上并排摆两只桶，车宽 1.86 > 桶间 1.9 m 的通过宽度，
车流必须停住并往一侧绕。

A 基线  采样一组「什么都没发生」时的灯态（允许红灯刹车灯已亮）
B 机位  先把玩家车摆到目标车道侧后方的第三人称机位（groundPose 会重启车流，必须先摆）
C 摆障  重启后再挑一辆沿 z 的车，在它前方 8 m 并排摆两只桶，记 index
D 采样  每 0.1 s 记：该车 v / avoid / turn / brake，以及全局多少车在刹、多少车在打灯；
        车停住且已打灯那一刻直接截图（不再动相机 —— 动相机会重启车流，目标车就没了）
E 判据  ①出现过 brake=true ②出现过 turn≠0 ③turn 与 avoid 同号
        （车身局部 ±x 经 yaw 转到世界后，local 与 avoidT·dir 反号才是「灯指着车要去的那一侧」；
          反了等于往左并线打右灯，比不打灯更糟）
"""
import json
import sys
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
with wb_session(width=1280, height=800, tag="r157") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__wbPhy && window.__wbPhy.stat().ready === true", 90000)
    s.js("() => String(window.__wbVeh.start())")
    s.js("() => JSON.stringify(window.__wbVeh.groundPose(0, 96, 0))")
    run(s, 1.6)

    # ---------- A：基线 ----------
    base = J(s, "window.__wbVeh.lamps()")
    print("A 基线：在刹 %d 辆 / 在打灯 %d 辆 / blinkOn=%s"
          % (len([o for o in base["cars"] if o["brake"]]),
             len([o for o in base["cars"] if o["turn"]]), base["blinkOn"]), flush=True)

    # ---------- B：摆桶 ----------
    # 不能再动玩家车（groundPose 会连车流一起重启，目标车直接被甩到远处），
    # 机位留到截图那一刻用步行相机摆。
    setup = J(s, """(() => {
      const V = window.__wbVeh;
      const bins = (V.props(3000) || []).filter(o => o.k === 1).slice(0, 2);
      if (bins.length < 2) return { err: 'not enough bins' };
      const cars = V.cars().filter(c => c.alongZ && c.dir < 0
                 && Math.abs(c.t) < 300 && Math.abs(c.road) < 300);
      if (!cars.length) return { err: 'no car' };
      const c = cars.sort((a, b) => Math.abs(a.t) - Math.abs(b.t))[0];
      // 在车前方 12 m 摆两只桶，横向 ±0.95：车宽 1.86，这个缝过不去
      const zc = c.t + c.dir * 12.0;
      const x0 = c.road + c.lane;
      const gy = 9.01;
      const r1 = V.propPlace(bins[0].mi, x0 - 0.95, gy + 0.8, zc);
      const r2 = V.propPlace(bins[1].mi, x0 + 0.95, gy + 0.8, zc);
      return { car: c.i, alongZ: c.alongZ, road: c.road, lane: c.lane, dir: c.dir,
               t0: +c.t.toFixed(2), x0: +x0.toFixed(2), zc: +zc.toFixed(2),
               r1: String(r1), r2: String(r2), mi: [bins[0].mi, bins[1].mi] };
    })()""")
    print("B 摆障碍:", setup, flush=True)
    if not setup or "err" in setup:
        print("RESULT", json.dumps({"ok": False, "reason": "setup"}), flush=True)
        out = {"ok": False}
    else:
        ci = setup["car"]
        run(s, 0.4)
        print("   障碍:", json.dumps(J(s, "window.__wbVeh.blocks()"), ensure_ascii=False), flush=True)

        # ---------- C：采样 ----------
        # 车是渐进逼近桶前 6.5 m 的（目标速度 (blkA−6.5)·0.9），实测要 ~20 s 才靠近到
        # blkT 破 1.2 开始打灯，所以采样给到 40 s。打灯窗口只有几帧时还要等 blinkOn 的
        # 亮相位（共相位 1.3 Hz，亮 420 / 周期 760 ms），故先拍一张兜底，再在亮相位覆盖。
        sample = []
        shotN = 0
        for i in range(400):
            snap = J(s, f"""(() => {{
              const L = window.__wbVeh.lamps();
              const me = L.cars.filter(o => o.i === {ci})[0] || null;
              const R = window.__wbVeh.cars().filter(o => o.i === {ci})[0] || null;
              return {{ blinkOn: L.blinkOn, phase: L.phase,
                        brakeN: L.cars.filter(o => o.brake).length,
                        turnN: L.cars.filter(o => o.turn).length,
                        me: me, t: R ? R.t : null, v: R ? R.v : null,
                        avoid: R ? R.avoid : null, blkT: R ? R.blkT : null }};
            }})()""")
            sample.append(snap)
            me = snap["me"] or {}
            lit = me.get("turn") and me.get("blkT", 0) > 1.3
            if lit and (snap["blinkOn"] or shotN == 0):
                # 相机走**步行态**摆机位：驾驶态下 pos/view 不生效（相机死跟车尾），
                # 而 groundPose 会连车流一起重启、目标车直接消失（实测三次都拍空）。
                # 步行态 pos(x,z) 把眼高放到地面 +1.7 m，view(pitch,yaw) 定朝向，
                # yaw = atan2(−dx, −dz)（页面里 yaw=0 就是面朝 −z）。
                # 站到目标车亮灯那一侧（局部 +x 经 yaw 转到世界）的侧后方 4.9 m。
                cam = J(s, f"""(() => {{
                  const V = window.__wbVeh, U = window.__uni3d;
                  if (U.driving()) U.drive(false);
                  const c = V.cars().filter(o => o.i === {ci})[0];
                  if (!c) return {{ err: 'gone' }};
                  const x = c.road + c.lane, z = c.t;
                  const sx = c.lane < 0 ? -1 : 1;
                  const px = x + sx * 3.4, pz = z - c.dir * 6.2;
                  U.pos(px, pz);
                  U.view(-0.06, Math.atan2(-(x - px), -(z - pz)));
                  const S = U.surface();
                  return {{ px: +px.toFixed(2), pz: +pz.toFixed(2),
                            tx: +x.toFixed(2), tz: +z.toFixed(2),
                            mode: S.mode, spx: +S.px.toFixed(2), spz: +S.pz.toFixed(2),
                            spy: +S.py.toFixed(2), yaw: +S.yaw.toFixed(3) }};
                }})()""")
                print("   相机:", json.dumps(cam, ensure_ascii=False), flush=True)
                # 落地瞬间「下潜完成」那段代码会无条件把 px/pz 写回出生点 (0, 96)，
                # 而且是在 pos() 生效之后的帧里执行 —— 实测 pos 设完读得对，等 1.4 s 再读
                # 就退回 (0, 96)，截图永远是出生点视角。所以这里反复压机位直到它不再被改写。
                for _ in range(6):
                    s.page.wait_for_timeout(350)
                    st = J(s, "(() => { const S = window.__uni3d.surface();"
                              " return { px: +S.px.toFixed(1), pz: +S.pz.toFixed(1) }; })()")
                    if abs(st["px"] - cam["px"]) < 0.8 and abs(st["pz"] - cam["pz"]) < 0.8:
                        break
                    s.js(f"""(() => {{
                      const U = window.__uni3d, V = window.__wbVeh;
                      const c = V.cars().filter(o => o.i === {ci})[0];
                      if (!c) return 'gone';
                      const x = c.road + c.lane, z = c.t;
                      const sx = c.lane < 0 ? -1 : 1;
                      const px = x + sx * 3.4, pz = z - c.dir * 6.2;
                      U.pos(px, pz);
                      U.view(-0.06, Math.atan2(-(x - px), -(z - pz)));
                      return 'reset';
                    }})()""")
                print("   等后:", json.dumps(J(s, "(() => { const S = window.__uni3d.surface();"
                                                   " return { px: +S.px.toFixed(1), pz: +S.pz.toFixed(1),"
                                                   " py: +S.py.toFixed(1), yaw: +S.yaw.toFixed(2),"
                                                   " drv: window.__uni3d.driving() }; })()"),
                                           ensure_ascii=False), flush=True)
                s.shot("lamps" if snap["blinkOn"] else "lamps-b")
                print("   [lamps] 拍：停 %.1f s / 打灯 %+d / avoid %.2f / blinkOn=%s → %s"
                      % (me["blkT"], me["turn"], me["avoid"], snap["blinkOn"],
                         "lamps" if snap["blinkOn"] else "lamps-b"), flush=True)
                shotN += 1
                if snap["blinkOn"]:
                    break
            run(s, 0.1)

        brakes = [o for o in sample if (o["me"] or {}).get("brake")]
        turns = [o for o in sample if (o["me"] or {}).get("turn")]
        print("D 采样（目标车 idx=%d）：" % ci, flush=True)
        for k in range(0, len(sample), 8):
            o = sample[k]
            me = o["me"] or {}
            print("   t=%4.1fs v=%5.2f avoid=%5.2f blkT=%4.2f brake=%s turn=%+d | 全场 刹%d 灯%d blink=%s"
                  % (k * 0.1, o["v"] if o["v"] is not None else -9,
                     o["avoid"] if o["avoid"] is not None else -9,
                     o["blkT"] if o["blkT"] is not None else -9,
                     me.get("brake"), me.get("turn") or 0,
                     o["brakeN"], o["turnN"], o["blinkOn"]), flush=True)

        signBad = [o for o in turns
                   if (o["me"]["avoid"] or 0) * o["me"]["turn"] < 0 and abs(o["me"]["avoid"]) > 0.5]
        ok = bool(brakes) and bool(turns) and not signBad
        out = {"ok": ok, "brakeFrames": len(brakes), "turnFrames": len(turns),
               "signBad": len(signBad), "shot": shotN > 0, "carIdx": ci,
               "brakeMax": max([o["brakeN"] for o in sample] or [0]),
               "turnMax": max([o["turnN"] for o in sample] or [0])}
        print("RESULT", json.dumps(out, ensure_ascii=False), flush=True)

print("OUT", json.dumps(out, ensure_ascii=False))


