"""R156：行人躲车 —— 玩家车冲过来时，人行道上的人应该侧身让开，而不是等被撞飞。

R151~R155 把车流、行人、桶都接进了物理，车流那侧已经会绕障（R155）。
人这一侧一直是死的：车冲上来，人照直走，直到被撞飞（R152）。

场景：沿 z 的 x=0 大街，西侧人行道（x=-8.2）。把人摆到一段 26 m 内没有
桶/栓/灯杆的街段上（否则车先被构件卡住，冲不到人身边，实验无效），
车从人身后 16 m 以 25 km/h 追上去。

判据：
  1) av 涨到 ≥1.0 m（真让开了，不是抖一下）
  2) 全程 down=false（让开了就没被撞倒）
  3) PDR.hits 不增加
"""
import json
import math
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
with wb_session(width=1280, height=800, tag="r156") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__wbPhy && window.__wbPhy.stat().ready === true", 90000)
    s.js("() => String(window.__wbVeh.start())")
    # 照 R152 的顺序：start → groundPose 落城区 → 推帧让 stepPeds 写满 px/pz。
    # 刻意不调 __uni3d.drive()：驾驶态下行人的 px/pz 不刷新。
    s.js("() => JSON.stringify(window.__wbVeh.groundPose(0, 96, 0))")
    run(s, 1.6)
    print("   池:", json.dumps(J(s, "window.__wbVeh.pdr()"), ensure_ascii=False), flush=True)

    # ---------- A：找一段干净街段（x=-8.2 人行道，z ∈ [za, za+26] 无构件） ----------
    seg = J(s, """(() => {
      const props = window.__wbVeh.props(3000)
        .filter(o => o.x > -11.2 && o.x < -5.6)
        .map(o => o.z).sort((a, b) => a - b);
      let best = null;
      for (let z0 = -160; z0 <= 120; z0 += 2) {
        let ok = true;
        for (const pz of props) if (pz > z0 - 4 && pz < z0 + 30) { ok = false; break; }
        if (!ok) continue;
        // 别落在路口上（路口 ±6 m 内人会想更街）—— CITY_ROAD_STEP 在 mid 档是 48 m
        const nearJ = Math.abs(((z0 % 48) + 48) % 48) < 10;
        if (nearJ) continue;
        best = z0; break;
      }
      if (best == null) return { err: 'no clean segment' };
      return { z0: best, props: props.length };
    })()""")
    print("A 空街段:", seg, flush=True)
    if not seg or "err" in seg:
        print("RESULT", json.dumps({"ok": False, "reason": "no segment"}), flush=True)
    else:
        pedIdx = J(s, "window.__wbVeh.peds(5000)[0].idx")
        pz0 = seg["z0"] + 12.0            # 人在空段中部
        s.js(f"() => window.__wbVeh.pedPlace({pedIdx}, true, 0.0, -8.2, {pz0:.2f}, 1)")
        run(s, 0.4)
        P0 = J(s, f"window.__wbVeh.pedOne({pedIdx})")
        print(f"B 摆人 idx={pedIdx}:", P0, flush=True)

        # ---------- C：车从人身后 16 m，25 km/h 追上去 ----------
        carZ = pz0 - 16.0
        s.js(f"() => JSON.stringify(window.__wbVeh.groundPose(-8.2, {carZ:.2f}, 3.14159265))")
        run(s, 0.4)
        r0 = J(s, "window.__wbVeh.rig()")
        print(f"   摆车: x={r0['x']:.2f} z={r0['z']:.2f}", flush=True)
        s.js("() => { window.__wbVeh.setVel(0, 0, 6.9); return 'ok'; }")

        sample = []
        shot = False
        for i in range(90):
            sample.append(J(s, f"""(() => {{
              const P = window.__wbVeh.pedOne({pedIdx});
              const R = window.__wbVeh.rig();
              const pd = window.__wbVeh.pdr();
              return {{ av: P ? P.av : null, down: P ? P.down : null,
                        x: P ? P.x : null, z: P ? P.z : null,
                        d: P ? +Math.hypot(P.x - R.x, P.z - R.z).toFixed(2) : null,
                        vz: +R.z.toFixed(2), hits: pd.hits,
                        haz: window.__wbVeh.pedHaz(), dbg: window.__wbVeh.pedDbg({pedIdx}) }};
            }})()"""))
            o = sample[-1]
            # 车擦身而过那一刻切第三人称拍一张（早拍车还没到，晚拍人已经走远）
            if not shot and o["d"] is not None and o["d"] < 2.6 and not o["down"]:
                s.js("() => { try { window.__uni3d.drive(false); } catch (e) {}"
                     " try { window.__uni3d.drive(true); } catch (e) {} return 'ok'; }")
                run(s, 0.12)
                s.shot("pedavoid")
                print("   [pedavoid] 拍到，d=%.2f av=%.2f" % (o["d"], o["av"]), flush=True)
                shot = True
            run(s, 0.1)

        avs = [abs(o["av"]) for o in sample if o["av"] is not None]
        downed = any(o["down"] for o in sample)
        h0, h1 = sample[0]["hits"], sample[-1]["hits"]
        dmin = min([o["d"] for o in sample if o["d"] is not None] or [999])
        print("C 采样:", flush=True)
        for k in range(0, len(sample), 5):
            o = sample[k]
            print("   t=%4.1fs av=%5.2f d=%6.2f down=%s hits=%s vz=%6.2f dbg=%s"
                  % (k * 0.1, o["av"] if o["av"] is not None else -9,
                     o["d"] if o["d"] is not None else -9, o["down"], o["hits"],
                     o["vz"], o.get("dbg")), flush=True)

        avMax = max(avs) if avs else 0.0
        ok = avMax >= 1.0 and not downed and (h1 == h0)
        out = {"ok": ok, "avMax": round(avMax, 2), "dmin": round(dmin, 2) if dmin < 900 else None,
               "downed": downed, "hitDelta": h1 - h0, "pedIdx": pedIdx, "shot": shot}
        print("RESULT", json.dumps(out, ensure_ascii=False), flush=True)

    if not out.get("shot"):
        s.js("() => { try { window.__uni3d.drive(false); } catch (e) {}"
             " try { window.__uni3d.drive(true); } catch (e) {} return 'ok'; }")
        run(s, 0.3)
        s.shot("pedavoid")
        print("[pedavoid] fallback", flush=True)

print("OUT", json.dumps(out, ensure_ascii=False))

print("OUT", json.dumps(out, ensure_ascii=False))
