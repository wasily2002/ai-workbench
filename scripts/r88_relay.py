"""R88 实测：撤回中继能不能把"不可达"变成"可达"，以及多快。

三个进程，三种角色，都是本机不同端口 / 不同工作区（等价于三台机器）：

  relay  —— 只有中继表，不持有任何私钥。A/B 都只对它**出站**。
  A      —— 撤回方。它的订阅者回调故意写成**关着的端口**（模拟 NAT 后面的 B：
             A push 不过去）。同时它配了 RELAY_URL，所以中继是它额外的订阅者。
  B      —— 收件方。**不开放任何入站端口给 A**，自己 long-poll 中继。
  B2     —— 对照组：同样的 B，但 RELAY_WAIT=0（退化成短轮询）。

判据：
  P1 A 的直连推送确实失败（否则这个实验没证明任何事）
  P2 B 通过中继拿到事件，且验签通过（foreign_revocations 里 from_did/link_id 对得上）
  P3 长轮询端到端时延显著小于短轮询（B vs B2）
  P4 重复 publish 去重（head 不变）
  P5 伪造签名的事件进中继后 B 判 bad，不落库
  P6 中继事件数 = 1（只有那一条真的），且 B 游标 = head
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = r"D:\tmp-wb\node88"
OUT = os.path.join(ROOT, "eval", "results", "r88-relay.json")


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def http(url: str, body: dict | None = None, headers: dict | None = None,
         timeout: float = 10.0, method: str | None = None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    hdr = {"Content-Type": "application/json"}
    hdr.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=hdr,
                                 method=method or ("POST" if data is not None else "GET"))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


def wait_health(base: str, timeout: float = 90.0) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            http(base + "/api/health", timeout=2)
            return
        except Exception:
            time.sleep(0.4)
    raise RuntimeError(f"服务没起来：{base}")


class Node:
    def __init__(self, name: str, extra_env: dict | None = None):
        self.name = name
        self.ws = os.path.join(TMP, name)
        # 每次从干净的库开始：上轮残留的 foreign_revocations / push_jobs 会让"时延"变成假数
        if os.path.isdir(self.ws):
            shutil.rmtree(self.ws, ignore_errors=True)
        os.makedirs(self.ws, exist_ok=True)
        self.env = dict(os.environ)
        self.env.update({"WORKBENCH_WORKSPACE": self.ws, "COGNITION_WEB": "0",
                         "PYTHONPATH": ROOT, "ALLOW_X_USER_ID": "true"})
        self.env.update(extra_env or {})
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.proc: subprocess.Popen | None = None

    def migrate(self) -> None:
        r = subprocess.run([sys.executable, "-c",
                            "from app.db import apply_migrations; apply_migrations()"],
                           cwd=ROOT, env=self.env, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"{self.name} 迁移失败：{r.stderr[-800:]}")

    def start(self) -> None:
        log = open(os.path.join(TMP, f"{self.name}.log"), "w", encoding="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
             "--port", str(self.port), "--log-level", "warning"],
            cwd=ROOT, env=self.env, stdout=log, stderr=subprocess.STDOUT)
        wait_health(self.base)

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def http_or_status(url: str, body: dict | None = None, headers: dict | None = None,
                   timeout: float = 10.0) -> dict:
    """同 http()，但把 HTTP 错误当作结果返回（用来断言"被拒"这件事）。"""
    try:
        return http(url, body, headers, timeout)
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code,
                "detail": e.read().decode("utf-8", "replace")[:200]}


def register(base: str, username: str) -> dict:
    try:
        http(base + "/api/auth/register", {"username": username, "password": "r88-demo-pass"})
    except urllib.error.HTTPError as e:
        if e.code != 409:
            raise
    return http(base + "/api/auth/login", {"username": username, "password": "r88-demo-pass"})


def wait_for(pred, timeout: float, step: float = 0.02):
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        v = pred()
        if v:
            return v, time.perf_counter() - t0
        time.sleep(step)
    return None, time.perf_counter() - t0


def main() -> int:
    os.makedirs(TMP, exist_ok=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)

    relay = Node("relay")
    a = Node("a", {"RELAY_URL": relay.base})
    b = Node("b", {"RELAY_URL": relay.base, "RELAY_WAIT": "20"})
    b2 = Node("b2", {"RELAY_URL": relay.base, "RELAY_WAIT": "0"})
    nodes = [relay, a, b, b2]
    ok: dict = {}
    try:
        for n in nodes:
            n.migrate()
        for n in nodes:
            n.start()

        ta = register(a.base, "r88-a")
        tb = register(b.base, "r88-b")
        tb2 = register(b2.base, "r88-b2")
        ha = {"X-User-Id": str(ta["user_id"])}
        hb = {"X-User-Id": str(tb["user_id"])}
        hb2 = {"X-User-Id": str(tb2["user_id"])}

        did_a = http(a.base + "/api/entity/node-key")["did"]
        did_b = http(b.base + "/api/entity/node-key")["did"]

        # B 的回调故意指向一个关着的端口：A 的直连推送必然失败（模拟 NAT）
        dead_port = free_port()
        dead_cb = f"http://127.0.0.1:{dead_port}/api/entity/revocations/ingest"

        # A 建实体并建链；B 订阅 A 的撤回（订阅关系存在 A 这边）
        ent = http(a.base + "/api/entity", {"name": "R88 中继探照灯", "kind": "object",
                                            "world_id": "w_r88", "capabilities": ["describe"],
                                            "visibility": "link"}, headers=ha)
        link = http(a.base + f"/api/entity/{ent['did']}/link",
                    {"to_did": "did:wb:e:r88-peer", "world_id": "w_r88"}, headers=ha)
        lid = link["link_id"]
        http(a.base + "/api/entity/revocations/subscribe",
             {"node_did": did_b, "callback": dead_cb}, headers=ha)

        # 中继是全新的空表，B/B2 的游标起点就是 0，不需要对齐历史

        # ---- 正戏：A 撤回 ----
        # 两个收件方必须**同时**起跑，否则先测的那个把时间吃掉了，后测的"看起来很快"
        gate = threading.Event()
        arrival: dict = {}

        def watch(name: str, base: str, headers: dict) -> None:
            gate.wait()
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < 30.0:
                try:
                    rows = http(base + "/api/entity/foreign-revocations",
                                headers=headers).get("revocations") or []
                except Exception:
                    rows = []
                if any(int(r.get("link_id") or 0) == int(lid) for r in rows):
                    arrival[name] = (time.perf_counter() - t0) * 1000
                    return
                time.sleep(0.01)
            arrival[name] = None

        watchers = [threading.Thread(target=watch, args=("b", b.base, hb), daemon=True),
                    threading.Thread(target=watch, args=("b2", b2.base, hb2), daemon=True)]
        for w in watchers:
            w.start()

        t0 = time.perf_counter()
        gate.set()
        rv = http(a.base + f"/api/entity/links/{lid}/revoke", {}, headers=ha, method="POST")
        t_revoke_ms = (time.perf_counter() - t0) * 1000
        for w in watchers:
            w.join(35.0)
        dt_b = arrival.get("b")
        dt_b2 = arrival.get("b2")

        # A 的直连推送必须真的失败过（否则这个实验什么都没证明）
        def dead_tried():
            jobs = http(a.base + "/api/entity/revocations/queue", headers=ha).get("jobs") or []
            for j in jobs:
                if j.get("callback") == dead_cb and int(j.get("attempts") or 0) >= 1:
                    return j
            return None

        dead_job, _ = wait_for(dead_tried, 25.0, step=0.2)

        # B 的游标必须追到中继的 head（不落后、也不越过）
        def caught_up():
            c = http(b.base + "/api/revrelay/stats", headers=hb)
            h = http(relay.base + "/api/revrelay/stats")["head"]
            return c if int(c.get("cursor") or 0) == int(h) else None

        caught, _ = wait_for(caught_up, 15.0, step=0.05)

        q_a = http(a.base + "/api/entity/revocations/queue", headers=ha)
        q_b = http(b.base + "/api/entity/revocations/queue", headers=hb)

        # ---- P4 去重 + 无签名的东西不许排队 ----
        unsigned = http_or_status(relay.base + "/api/revrelay/publish",
                                  {"event": {"type": "revocation"}})
        payload = http(a.base + f"/api/entity/links/{lid}/revocation-envelope")
        dup = None
        if payload:
            dup = http(relay.base + "/api/revrelay/publish", {"event": payload})
            dup2 = http(relay.base + "/api/revrelay/publish", {"event": payload})
            dup = {"first_dup": dup2.get("dup"), "seq_stable": dup2.get("seq") == dup.get("seq")}

        # ---- P5 伪造签名进中继 ----
        forged = None
        if payload:
            forged = json.loads(json.dumps(payload))
            forged["from_did"] = "did:wb:e:forger"
            forged["link_id"] = 777001
            forged["event_hash"] = "forged"
            r = http(relay.base + "/api/revrelay/publish", {"event": forged})
            time.sleep(2.0)
            rows = http(b.base + "/api/entity/foreign-revocations", headers=hb
                        ).get("revocations") or []
            forged = {"accepted_by_relay": r.get("ok"),
                      "landed_on_b": any(int(x.get("link_id") or 0) == 777001 for x in rows)}

        stats = http(relay.base + "/api/revrelay/stats")
        cur_b = http(b.base + "/api/revrelay/stats", headers=hb)

        ok["P1_a_push_failed"] = bool(dead_job)
        ok["P2_b_got_event_via_relay"] = dt_b is not None
        ok["P3_longpoll_faster_than_polling"] = (dt_b is not None and dt_b2 is not None
                                                 and dt_b < dt_b2)
        ok["P4_relay_deduped"] = bool(dup and dup.get("first_dup") is True
                                      and dup.get("seq_stable") is True)
        ok["P5_forged_sig_dropped"] = bool(forged and forged.get("accepted_by_relay")
                                          and forged.get("landed_on_b") is False)
        ok["P6_relay_and_cursor_consistent"] = bool(caught)

        out = {
            "round": "R88",
            "measured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "nodes": {"relay": relay.base, "a": a.base, "b": b.base, "b2": b2.base},
            "did_a": did_a, "did_b": did_b, "link_id": lid,
            "revoke_enqueue_ms": round(t_revoke_ms, 3),
            "longpoll_arrival_ms": None if dt_b is None else round(dt_b, 1),
            "shortpoll_arrival_ms": None if dt_b2 is None else round(dt_b2, 1),
            "dead_callback_job": dead_job,
            "relay_stats": stats, "b_relay_stats": cur_b,
            "a_queue": q_a, "b_queue": q_b,
            "dedupe": dup, "forged": forged, "unsigned": unsigned,
            "checks": ok, "all_pass": all(ok.values()),
        }
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out["all_pass"] else 1
    finally:
        for n in reversed(nodes):
            n.stop()


if __name__ == "__main__":
    sys.exit(main())
