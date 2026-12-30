"""星球容量预算：把「我的星球」的尺寸约束到本机真实能力。

口径（全部真实单位，不做视觉缩放）：
- 星球是球面，面积 A = 4πR²（m²）；地表按 `cell_m` 网格切分，单元数 N = A / cell_m²。
- 存储：N × bytes_per_cell × (1 + 1/4 + 1/16 + …) —— 四级 LOD 金字塔，总系数 4/3。
- 算力：cell 更新/秒。需求 = 渲染活跃单元 × 60fps + 全局模拟单元 / sim_period。
  · 活跃单元 = 视域圆面积 π·view² / cell²（只看身边，与星球总大小无关）；
  · 全局模拟单元 = N / sim_period（持久世界要持续 tick 全表，随 R² 增长）。
- 带宽：需求 = 流式加载（行走速度 / cell × bytes × 预读秒数）+ 变更同步
  （N / sim_period × bytes × 2% 变更率 × 8）+ 对外服务访客（同上 × 访客数）。
- 可用容量 = 本机实测（磁盘可用 × 0.5 预留 / 实测 cell 吞吐 × 0.6 余量 / 声明上行带宽）
  + 外部容量源（云扩展包、联邦节点；按 availability 与是否验证打折）。

三者任一不满足即为「超出自身能力」，不允许保存 —— 这正是用户要的硬约束：
不能声称一颗比本机磁盘还大的星球。要更大，只能真的加容量（买云包 / 拉联邦节点）。
"""
from __future__ import annotations

import json
import math
import os
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone

BYTES_PER_CELL = 64          # 每单元：高程 f32 + 材质索引 u8 + 湿度/温度/粗糙度 f32 + 保护位
PYRAMID = 4.0 / 3.0          # LOD 金字塔总系数（1 + 1/4 + 1/16 + ...）
VIEW_DISTANCE_M = 2000.0     # 视域半径 2 km
SIM_PERIOD_S = 600.0         # 全局模拟周期：每单元 10 分钟 tick 一次
STREAM_SPEED_MPS = 30.0      # 沿线流式加载的移动速度
LOOKAHEAD_S = 4.0            # 预读 4 秒
CHANGE_RATIO = 0.02          # 每个模拟周期只有 2% 单元发生变更需要同步
SERVED_VISITORS = 4          # 默认对外同时服务 4 个访客
DISK_RESERVE = 0.5           # 磁盘只用一半（另一半留给索引/缓存/系统）
COMPUTE_HEADROOM = 0.6       # 本机算力只用 60%
FEDERATED_USE = 0.6          # 已验证**且**真租借成功（写进去读回来）按 60% 计入
VERIFIED_UNLEASED = 0.45     # 只握过手、没真租借：算它有容量但不保证借得出，砍到 45%
UNVERIFIED_USE = 0.35        # 未握手节点按 35% 计入（可能掉线）
MIN_RADIUS_M = 500.0
MAX_RADIUS_M = 6_371_008.8   # 地球平均半径，物理上不设更小限制
CELL_CHOICES = (10000.0, 5000.0, 2000.0, 1000.0, 500.0, 250.0, 100.0, 50.0, 10.0)

DEFAULT_APPEARANCE = {
    "hue": 205, "sat": 0.62, "atmo": 0.55, "clouds": 0.35,
    "rings": False, "ice": 0.25, "roughness": 0.5, "seed": 7,
}
APPEARANCE_RANGES = {
    "hue": (0, 360), "sat": (0.0, 1.0), "atmo": (0.0, 1.0), "clouds": (0.0, 1.0),
    "ice": (0.0, 1.0), "roughness": (0.0, 1.0), "seed": (1, 9999),
}

# 容量扩展包：价格单位为分（本机沙箱记账，不接真实支付通道）
PACKS = {
    "storage_100": {"kind": "storage", "storage_bytes": 100 * 1024 ** 3,
                    "cells_per_sec": 0, "uplink_mbps": 0, "price_cents": 1200,
                    "name": "云存储 100 GB", "days": 30},
    "storage_1000": {"kind": "storage", "storage_bytes": 1000 * 1024 ** 3,
                     "cells_per_sec": 0, "uplink_mbps": 0, "price_cents": 9900,
                     "name": "云存储 1 TB", "days": 30},
    "storage_100000": {"kind": "storage", "storage_bytes": 100000 * 1024 ** 3,
                       "cells_per_sec": 0, "uplink_mbps": 0, "price_cents": 890000,
                       "name": "云存储 100 TB", "days": 30},
    "compute_2e7": {"kind": "compute", "storage_bytes": 0,
                    "cells_per_sec": 2e7, "uplink_mbps": 0, "price_cents": 3900,
                    "name": "云算力 2×10⁷ cell/s", "days": 30},
    "compute_1e10": {"kind": "compute", "storage_bytes": 0,
                     "cells_per_sec": 1e10, "uplink_mbps": 0, "price_cents": 199000,
                     "name": "云算力 1×10¹⁰ cell/s", "days": 30},
    "uplink_200": {"kind": "bandwidth", "storage_bytes": 0,
                   "cells_per_sec": 0, "uplink_mbps": 200.0, "price_cents": 2900,
                   "name": "云带宽 200 Mbit/s", "days": 30},
    "uplink_10000": {"kind": "bandwidth", "storage_bytes": 0,
                     "cells_per_sec": 0, "uplink_mbps": 10000.0, "price_cents": 129000,
                     "name": "云带宽 10 Gbit/s", "days": 30},
}

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": None}
_CACHE_TTL = 300.0

# 上行带宽实测结果（进程内保存）
#   local_mbps  = 本机网络栈上界（回环灌包，永远不可能超过它，但也不代表运营商出口）
#   remote_mbps = 向真实对端上传测出的出口带宽（这才是「对外能提供多少」）
# 计入容量的口径：有出口实测用出口；没有就用声明值。本机栈只作上界展示与钳制。
_uplink_state: dict = {"local_mbps": None, "remote_mbps": None,
                       "local_detail": None, "remote_detail": None, "at": 0.0}


def uplink_state() -> dict:
    with _lock:
        return dict(_uplink_state)


def set_uplink_state(kind: str, mbps: float | None, detail: dict | None) -> dict:
    with _lock:
        k = "local_mbps" if kind == "local" else "remote_mbps"
        _uplink_state[k] = (round(float(mbps), 2) if mbps else None)
        _uplink_state["local_detail" if kind == "local" else "remote_detail"] = detail
        _uplink_state["at"] = time.time()
        _cache["at"] = 0.0
        return dict(_uplink_state)


def usable_uplink(declared: float) -> tuple:
    """返回 (计入容量的上行 Mbit/s, 来源标签)。

    出口实测优先，但**对端是本机回环时不算**（那只是本机栈，不经过运营商）；
    其次声明值。本机栈只当上界。
    """
    st = uplink_state()
    detail = st.get("remote_detail") or {}
    remote = st.get("remote_mbps")
    if remote and not detail.get("loopback"):
        local = st.get("local_mbps")
        if local and remote > local:
            return float(local), "measured_remote_clamplocal"
        return float(remote), "measured_remote"
    return float(declared), "declared"



# ---------------------------------------------------------------- 实测本机能力

def _bench_cells_per_sec() -> float:
    """用真实的地表 tick 运算测「每秒能更新多少个 cell」。

    算法与世界上真正跑的一步一致：高程松弛 + 湿度扩散 + 温度平均（float32 逐单元）。
    取 5 次的中位数：单次测量会被其它进程抢占 CPU，抖动能到几倍，中位数才稳。
    """
    try:
        import numpy as np
    except Exception:
        return 2.0e6
    n = 300_000
    h = np.random.rand(n).astype(np.float32)
    m = np.random.rand(n).astype(np.float32)
    t = np.random.rand(n).astype(np.float32)
    rates = []
    for _ in range(5):
        iters = 20
        t0 = time.perf_counter()
        for _ in range(iters):
            h = h * np.float32(0.98) + np.float32(0.02)
            m = m * np.float32(0.90) + h * np.float32(0.10)
            t = (h + m) * np.float32(0.5)
            np.clip(t, 0.0, 1.0, out=t)
        dt = time.perf_counter() - t0
        if dt > 0:
            rates.append((n * iters) / dt)
    if not rates:
        return 2.0e6
    rates.sort()
    return float(rates[len(rates) // 2])


def _bench_disk_mbps(sample_dir: str | None = None) -> float:
    """实测顺序读吞吐（32 MB 临时文件）。没有可写目录时返回 0（表示未测）。"""
    d = sample_dir or os.environ.get("WORKBENCH_WORKSPACE") or os.getcwd()
    try:
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "_planet_budget_probe.bin")
        chunk = b"\0" * (1024 * 1024)
        with open(p, "wb") as f:
            for _ in range(32):
                f.write(chunk)
        total = 0
        t0 = time.perf_counter()
        with open(p, "rb") as f:
            while True:
                b = f.read(1024 * 1024)
                if not b:
                    break
                total += len(b)
        dt = time.perf_counter() - t0
        try:
            os.remove(p)
        except Exception:
            pass
        return round(total / (1024 ** 2) / dt, 1) if dt > 0 else 0.0
    except Exception:
        return 0.0


def measure_local(force: bool = False, sample_dir: str | None = None) -> dict:
    """本机真实能力实测（带 300s 缓存）。所有字段标注 measured / declared。"""
    with _lock:
        if not force and _cache["data"] and (time.time() - _cache["at"]) < _CACHE_TTL:
            return _cache["data"]
    root = os.environ.get("WORKBENCH_WORKSPACE") or os.getcwd()
    probe = sample_dir or root
    try:
        du = shutil.disk_usage(probe)
        disk_free, disk_total = int(du.free), int(du.total)
    except Exception:
        disk_free = disk_total = 0
    ram_total = ram_avail = 0
    cores = os.cpu_count() or 1
    try:
        import psutil
        vm = psutil.virtual_memory()
        ram_total, ram_avail = int(vm.total), int(vm.available)
        cores = psutil.cpu_count(logical=True) or cores
    except Exception:
        pass
    cells = _bench_cells_per_sec()
    disk_mbps = _bench_disk_mbps(probe)
    # 上行带宽：出口实测 > 声明值；本机栈实测只作「不可能超过」的上界与展示。
    try:
        declared = float(os.environ.get("WB_PLANET_UPLINK_MBPS", "20") or 20)
    except Exception:
        declared = 20.0
    uplink, uplink_source = usable_uplink(declared)
    st = uplink_state()
    data = {
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "probe_dir": probe,
        "disk_free_bytes": disk_free,
        "disk_total_bytes": disk_total,
        "disk_read_mbps": disk_mbps,
        "ram_total_bytes": ram_total,
        "ram_available_bytes": ram_avail,
        "cpu_cores": cores,
        "cell_ops_per_sec": round(cells, 0),
        "uplink_mbps": uplink,
        "uplink_source": uplink_source,
        "uplink_declared_mbps": declared if not os.environ.get("WB_PLANET_UPLINK_MBPS") else None,
        "uplink_local_cap_mbps": st.get("local_mbps"),
        "uplink_remote_mbps": st.get("remote_mbps"),
        "uplink_remote_loopback": bool((st.get("remote_detail") or {}).get("loopback")),
        "uplink_remote_endpoint": (st.get("remote_detail") or {}).get("endpoint"),
        "uplink_probe": {"local": st.get("local_detail"), "remote": st.get("remote_detail")},
        "notes": [
            "磁盘可用量、磁盘读吞吐、CPU cell 吞吐、内存为实测",
            ("上行带宽为出口实测 %s Mbit/s" % uplink) if uplink_source.startswith("measured")
            else "上行带宽为声明值 %s Mbit/s（没测出口）" % uplink,
            ("本机网络栈上界 %s Mbit/s（回环实测，真实对外不会超过它）" % st.get("local_mbps"))
            if st.get("local_mbps") else "本机网络栈未测",
            ("出口测的是本机回环对端 %s，不算公网上行，仅作上界" % ((st.get("remote_detail") or {}).get("endpoint")))
            if (st.get("remote_detail") or {}).get("loopback") else
            ("出口实测对端 %s" % ((st.get("remote_detail") or {}).get("endpoint"))
             if st.get("remote_mbps") else "出口未测（点「测出口」需要一个不在本机的节点）"),
        ],
    }
    with _lock:
        _cache["at"] = time.time()
        _cache["data"] = data
    return data


# ---------------------------------------------------------------- 上行带宽实测

def probe_uplink_local(nbytes: int = 8 * 1024 ** 2, timeout: float = 12.0) -> dict:
    """本机网络栈上行吞吐：起一个只读丢弃的 TCP 监听，往它灌 nbytes，量真实传输速率。

    这测的是**这台机器能吐出去的字节上限**（含协议栈与缓冲），不等于运营商给你的公网上行；
    但对「自己这台机器能提供多少对外带宽」是真实测量，且不需要外部服务。
    """
    import socket
    import socketserver

    class _Sink(socketserver.BaseRequestHandler):
        def handle(self):
            n = 0
            try:
                self.request.settimeout(timeout)
                while True:
                    b = self.request.recv(1 << 20)
                    if not b:
                        break
                    n += len(b)
            except Exception:
                pass
            self.server.recv_bytes = n

    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Sink)
    srv.daemon_threads = True
    srv.recv_bytes = 0
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    th.start()
    payload = b"\0" * (256 * 1024)
    sent = 0
    t0 = time.perf_counter()
    try:
        s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
        while sent < nbytes:
            s.sendall(payload)
            sent += len(payload)
        s.shutdown(socket.SHUT_WR)
        s.close()
    except Exception as e:
        srv.shutdown()
        return {"ok": False, "reason": "send_failed: %s" % e, "mbps": 0.0}
    dt = time.perf_counter() - t0
    # 等对端读完（短等，避免把读侧算进上行）
    for _ in range(200):
        if srv.recv_bytes >= sent:
            break
        time.sleep(0.01)
    srv.shutdown()
    srv.server_close()
    mbps = (sent * 8 / 1e6) / dt if dt > 0 else 0.0
    return {"ok": True, "mbps": round(mbps, 2), "bytes": sent, "seconds": round(dt, 3),
            "recv_bytes": srv.recv_bytes, "target": "127.0.0.1:%d" % port}


def _is_loopback_endpoint(endpoint: str) -> bool:
    try:
        import urllib.parse
        host = (urllib.parse.urlparse(endpoint).hostname or "").lower()
        return host in ("127.0.0.1", "localhost", "::1", "0.0.0.0") or host.startswith("127.")
    except Exception:
        return False


def probe_uplink_remote(endpoint: str, nbytes: int = 4 * 1024 ** 2, timeout: float = 20.0) -> dict:
    """对真实对端上传 nbytes，测「出口上行」。对端需实现 POST /api/planet/upstream-probe。

    对端在**本机回环**时得到的只是本机栈的另一个数（不经过运营商），
    这种结果标记 `loopback=True`，只作上界参考、不计入容量。
    """
    import urllib.request
    url = endpoint.rstrip("/") + "/api/planet/upstream-probe"
    payload = b"\0" * nbytes
    req = urllib.request.Request(url, data=payload, method="POST",
                                 headers={"Content-Type": "application/octet-stream",
                                          "x-probe-bytes": str(nbytes)})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            dt = time.perf_counter() - t0
            body = r.read(400)
        info = json.loads(body.decode("utf-8", "ignore") or "{}")
    except Exception as e:
        return {"ok": False, "reason": "upload_failed: %s" % e, "mbps": 0.0, "endpoint": endpoint}
    got = int(info.get("bytes") or nbytes)
    mbps = (got * 8 / 1e6) / dt if dt > 0 else 0.0
    return {"ok": True, "mbps": round(mbps, 2), "bytes": got, "seconds": round(dt, 3),
            "endpoint": endpoint, "remote_ms": info.get("ms"),
            "loopback": _is_loopback_endpoint(endpoint)}


def measure_uplink(mode: str = "local", endpoint: str | None = None,
                   mb: float = 8.0) -> dict:
    """跑一次上行实测并写入 uplink 状态（mode=local 本机栈 / remote 真实出口）。"""
    nbytes = int(max(1.0, min(32.0, mb)) * 1024 ** 2)
    if mode == "remote":
        if not endpoint:
            return {"ok": False, "reason": "endpoint_required"}
        r = probe_uplink_remote(endpoint, nbytes=nbytes)
        if r.get("ok"):
            set_uplink_state("remote", r["mbps"], r)
        return r
    r = probe_uplink_local(nbytes=nbytes)
    if r.get("ok"):
        set_uplink_state("local", r["mbps"], r)
    return r


# ---------------------------------------------------------------- 联邦节点真实握手

NODE_SECRET_ENV = "WB_PLANET_NODE_SECRET"


def node_secret() -> str:
    """节点间共享信任根：env 优先；否则在 workspace 里生成并复用的本机密钥文件。"""
    s = os.environ.get(NODE_SECRET_ENV)
    if s:
        return s
    root = os.environ.get("WORKBENCH_WORKSPACE") or os.getcwd()
    p = os.path.join(root, ".planet_node_secret")
    try:
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                v = f.read().strip()
                if v:
                    return v
        import binascii
        v = binascii.hexlify(os.urandom(24)).decode()
        os.makedirs(root, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(v)
        return v
    except Exception:
        return "wb-planet-default-secret"


def attest_answer(secret: str, node_id: str, nonce: str, ts: str,
                  storage_bytes: float, cells_per_sec: float, uplink_mbps: float) -> str:
    """签名串：node_id|nonce|ts|storage|cells|uplink，HMAC-SHA256。"""
    import hashlib
    import hmac
    msg = "%s|%s|%s|%.0f|%.0f|%.3f" % (node_id, nonce, ts,
                                       float(storage_bytes), float(cells_per_sec),
                                       float(uplink_mbps))
    return hmac.new(secret.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()


def local_attestation(node_id: str, nonce: str, ts: str) -> dict:
    """本机作为节点应答：给出自己**实测**的容量 + 签名，供对端校验。"""
    loc = measure_local()
    cap = {
        "storage_bytes": float(loc["disk_free_bytes"]) * DISK_RESERVE,
        "cells_per_sec": float(loc["cell_ops_per_sec"]) * COMPUTE_HEADROOM,
        "uplink_mbps": float(loc["uplink_mbps"]),
    }
    return {
        "node_id": node_id, "nonce": nonce, "ts": ts,
        "capacity": cap,
        "uplink_source": loc.get("uplink_source"),
        "measured_at": loc.get("measured_at"),
        "answer": attest_answer(node_secret(), node_id, nonce, ts,
                                cap["storage_bytes"], cap["cells_per_sec"], cap["uplink_mbps"]),
        "algo": "HMAC-SHA256(node_id|nonce|ts|storage|cells|uplink)",
    }


def verify_node(endpoint: str, node_id: str, timeout: float = 6.0,
                max_age_s: float = 120.0) -> dict:
    """向对端要一份带签名的证明：nonce 必须原样回显、签名要用共享密钥对上、ts 要新鲜。

    通过后返回对端**自己实测**的容量（不是我们手填的），这才是「真实握手」。
    """
    import secrets
    import urllib.parse
    import urllib.request
    nonce = secrets.token_hex(8)
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    url = endpoint.rstrip("/") + "/api/planet/attest?" + urllib.parse.urlencode(
        {"nonce": nonce, "ts": ts, "node_id": node_id or ""})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            body = r.read(4000)
        dt = (time.perf_counter() - t0) * 1000.0
        info = json.loads(body.decode("utf-8", "ignore") or "{}")
    except Exception as e:
        return {"ok": False, "reason": "unreachable: %s" % e, "latency_ms": None,
                "nonce": nonce, "endpoint": endpoint}
    latency = round(dt, 1)
    if str(info.get("nonce") or "") != nonce:
        return {"ok": False, "reason": "nonce_mismatch", "latency_ms": latency,
                "nonce": nonce, "endpoint": endpoint}
    try:
        from datetime import datetime as _dt
        their = _dt.fromisoformat(str(info.get("ts")).replace("Z", "+00:00"))
        skew = abs((datetime.now(timezone.utc) - their).total_seconds())
    except Exception:
        skew = 1e9
    if skew > max_age_s:
        return {"ok": False, "reason": "stale_ts", "latency_ms": latency, "skew_s": skew,
                "nonce": nonce, "endpoint": endpoint}
    cap = info.get("capacity") or {}
    try:
        sto = float(cap.get("storage_bytes") or 0)
        cel = float(cap.get("cells_per_sec") or 0)
        upl = float(cap.get("uplink_mbps") or 0)
    except Exception:
        return {"ok": False, "reason": "bad_capacity", "latency_ms": latency,
                "nonce": nonce, "endpoint": endpoint}
    expect = attest_answer(node_secret(), str(info.get("node_id") or node_id), nonce,
                           str(info.get("ts")), sto, cel, upl)
    if str(info.get("answer") or "") != expect:
        return {"ok": False, "reason": "bad_signature", "latency_ms": latency,
                "nonce": nonce, "endpoint": endpoint}
    return {"ok": True, "reason": "ok", "latency_ms": latency, "nonce": nonce,
            "endpoint": endpoint, "attest": info,
            "capacity": {"storage_bytes": sto, "cells_per_sec": cel, "uplink_mbps": upl}}


# ---------------------------------------------------------------- 真租借：写得进、读得回

def shard_sig(key: str, sha_hex: str) -> str:
    """写分片的授权签名：HMAC(secret, key|sha256(body))，节点用它决定收不收这块数据。"""
    import hashlib
    import hmac
    return hmac.new(node_secret().encode("utf-8"),
                    ("%s|%s" % (key, sha_hex)).encode("utf-8"), hashlib.sha256).hexdigest()


def lease_check(endpoint: str, node_id: str, mb: float = 8.0, shards: int = 4,
                timeout: float = 20.0) -> dict:
    """向对端真租借：写 N 片随机数据进去、再逐片读回来比对 sha256、最后删掉。

    这一步证明的不是「对端说自己有 9 GB」，而是「它真的收得下、真的取得回、哈希一致」。
    同时顺带拿到两个真数：写入上行 Mbit/s、读回下行 Mbit/s、以及对端报的剩余空间。
    """
    import hashlib
    import secrets
    import urllib.request

    total = int(max(1.0, min(64.0, mb)) * 1024 ** 2)
    n = max(1, int(shards))
    chunk = max(64 * 1024, total // n)
    run = secrets.token_hex(6)
    base = endpoint.rstrip("/")
    written, readback, keys, frees = 0, 0, [], []
    up_t = down_t = 0.0
    ok_sha = True
    for i in range(n):
        key = "lease-%s-%02d" % (run, i)
        body = os.urandom(chunk)
        sha = hashlib.sha256(body).hexdigest()
        req = urllib.request.Request(
            base + "/api/planet/shard/" + key, data=body, method="PUT",
            headers={"Content-Type": "application/octet-stream",
                     "x-planet-sig": shard_sig(key, sha),
                     "x-planet-node": node_id or ""})
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                info = json.loads(r.read(2000).decode("utf-8", "ignore") or "{}")
            up_t += time.perf_counter() - t0
        except Exception as e:
            return {"ok": False, "reason": "write_failed: %s" % e, "endpoint": endpoint}
        written += int(info.get("bytes") or 0)
        if info.get("sha256") != sha:
            ok_sha = False
        if info.get("disk_free_bytes"):
            frees.append(float(info["disk_free_bytes"]))
        keys.append(key)
        # 读回来核对
        req2 = urllib.request.Request(base + "/api/planet/shard/" + key, method="GET")
        t1 = time.perf_counter()
        try:
            with urllib.request.urlopen(req2, timeout=timeout) as r2:
                back = r2.read()
            down_t += time.perf_counter() - t1
        except Exception as e:
            return {"ok": False, "reason": "read_back_failed: %s" % e, "endpoint": endpoint}
        readback += len(back)
        if hashlib.sha256(back).hexdigest() != sha:
            ok_sha = False

    # 清理：真租借不该留下垃圾
    deleted = 0
    for key in keys:
        req3 = urllib.request.Request(
            base + "/api/planet/shard/" + key, method="DELETE",
            headers={"x-planet-sig": shard_sig(key, "delete"), "x-planet-node": node_id or ""})
        try:
            with urllib.request.urlopen(req3, timeout=timeout) as r3:
                if json.loads(r3.read(500).decode() or "{}").get("deleted"):
                    deleted += 1
        except Exception:
            pass
    up_mbps = (written * 8 / 1e6) / up_t if up_t > 0 else 0.0
    down_mbps = (readback * 8 / 1e6) / down_t if down_t > 0 else 0.0
    return {
        "ok": bool(ok_sha and written > 0 and readback == written),
        "reason": "ok" if ok_sha else "sha_mismatch",
        "endpoint": endpoint, "node_id": node_id,
        "bytes": written, "read_bytes": readback, "shards": n, "deleted": deleted,
        "up_mbps": round(up_mbps, 2), "down_mbps": round(down_mbps, 2),
        "free_bytes": min(frees) if frees else 0.0,
        "run": run,
    }


# ---------------------------------------------------------------- 需求模型

def cells_for(radius_m: float, cell_m: float) -> float:
    return 4.0 * math.pi * (radius_m ** 2) / (cell_m ** 2)


def requirements(radius_m: float, cell_m: float, bytes_per_cell: int = BYTES_PER_CELL,
                 sim_period_s: float = SIM_PERIOD_S) -> dict:
    """给定半径与网格尺寸，算真实需求（字节 / cell per s / Mbit per s）。"""
    n = cells_for(radius_m, cell_m)
    storage = n * bytes_per_cell * PYRAMID
    active = math.pi * (VIEW_DISTANCE_M ** 2) / (cell_m ** 2)
    render_ops = active * 60.0
    sim_ops = n / sim_period_s
    compute = render_ops + sim_ops
    stream_bytes_s = (STREAM_SPEED_MPS / cell_m) * bytes_per_cell * LOOKAHEAD_S
    sync_bytes_s = (n / sim_period_s) * bytes_per_cell * CHANGE_RATIO
    bandwidth_mbps = (stream_bytes_s * (1 + SERVED_VISITORS) + sync_bytes_s) * 8 / 1e6
    return {
        "radius_m": radius_m,
        "cell_m": cell_m,
        "surface_m2": 4.0 * math.pi * radius_m ** 2,
        "cells": n,
        "active_cells": active,
        "storage_bytes": storage,
        "storage_gb": storage / 1024 ** 3,
        "compute_cells_per_sec": compute,
        "render_cells_per_sec": render_ops,
        "sim_cells_per_sec": sim_ops,
        "bandwidth_mbps": bandwidth_mbps,
        "stream_bytes_s": stream_bytes_s,
        "sync_bytes_s": sync_bytes_s,
    }


def effective_sources(conn, now: str | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT * FROM planet_capacity_sources ORDER BY id").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        if d.get("expires_at") and str(d["expires_at"]) <= now:
            d["expired"] = True
            d["usable_storage_bytes"] = 0
            d["usable_cells_per_sec"] = 0.0
            d["usable_uplink_mbps"] = 0.0
            out.append(d)
            continue
        if d.get("kind") == "cloud":
            # 云扩展包按购买的 SLA 计（availability 由包本身给出，默认 1.0），不打联邦折扣
            k = float(d.get("availability") or 1.0)
        else:
            if d.get("verified") and d.get("lease_ok"):
                k = FEDERATED_USE
            elif d.get("verified"):
                k = VERIFIED_UNLEASED
            else:
                k = UNVERIFIED_USE
            k *= float(d.get("availability") or 0.0)
            # 真租借过：可用存储再被「对端自己报的剩余空间」封顶
            freed = d.get("lease_free_bytes")
            if d.get("lease_ok") and freed:
                d["storage_bytes"] = min(float(d.get("storage_bytes") or 0), float(freed))
        d["expired"] = False
        d["usable_storage_bytes"] = float(d.get("storage_bytes") or 0) * k
        d["usable_cells_per_sec"] = float(d.get("cells_per_sec") or 0) * k
        d["usable_uplink_mbps"] = float(d.get("uplink_mbps") or 0) * k
        out.append(d)
    return out


def capacity(conn, force_measure: bool = False) -> dict:
    """聚合可用容量：本机实测 + 外部容量源（打折后）。"""
    local = measure_local(force=force_measure)
    srcs = effective_sources(conn)
    storage = local["disk_free_bytes"] * DISK_RESERVE + sum(s["usable_storage_bytes"] for s in srcs)
    compute = local["cell_ops_per_sec"] * COMPUTE_HEADROOM + sum(s["usable_cells_per_sec"] for s in srcs)
    uplink = local["uplink_mbps"] + sum(s["usable_uplink_mbps"] for s in srcs)
    return {
        "local": local,
        "sources": srcs,
        "storage_bytes": storage,
        "storage_gb": storage / 1024 ** 3,
        "compute_cells_per_sec": compute,
        "uplink_mbps": uplink,
        "local_only": {
            "storage_bytes": local["disk_free_bytes"] * DISK_RESERVE,
            "compute_cells_per_sec": local["cell_ops_per_sec"] * COMPUTE_HEADROOM,
            "uplink_mbps": local["uplink_mbps"],
        },
    }


def ceilings(caps: dict, cell_m: float, bytes_per_cell: int = BYTES_PER_CELL) -> dict:
    """在给定网格尺寸下，各维度允许的最大半径（m），取最小值为硬上限。"""
    # 存储：N·b·4/3 = S → N = S·3/(4b) → R = sqrt(N·c²/(4π))
    n_storage = caps["storage_bytes"] * 3.0 / (4.0 * bytes_per_cell)
    r_storage = math.sqrt(max(n_storage, 0) * cell_m ** 2 / (4.0 * math.pi))
    # 算力：active·60 + N/period = C → N = (C - active·60)·period
    active = math.pi * VIEW_DISTANCE_M ** 2 / cell_m ** 2
    n_compute = max((caps["compute_cells_per_sec"] - active * 60.0) * SIM_PERIOD_S, 0)
    r_compute = math.sqrt(n_compute * cell_m ** 2 / (4.0 * math.pi))
    # 带宽：(stream·(1+v) + N/period·b·2%)·8/1e6 = B → N 上限
    stream = (STREAM_SPEED_MPS / cell_m) * bytes_per_cell * LOOKAHEAD_S
    per_mbps_bytes = 1e6 / 8
    budget_bytes = caps["uplink_mbps"] * per_mbps_bytes - stream * (1 + SERVED_VISITORS)
    n_band = max(budget_bytes / (bytes_per_cell * CHANGE_RATIO) * SIM_PERIOD_S, 0)
    r_band = math.sqrt(n_band * cell_m ** 2 / (4.0 * math.pi))
    order = [("storage", r_storage), ("compute", r_compute), ("bandwidth", r_band)]
    binding = min(order, key=lambda kv: kv[1])
    return {
        "cell_m": cell_m,
        "max_radius_m": min(max(binding[1], 0.0), MAX_RADIUS_M),
        "max_radius_km": min(max(binding[1], 0.0), MAX_RADIUS_M) / 1000.0,
        "binding": binding[0],
        "per_dim": {k: v for k, v in order},
    }


def evaluate(radius_m: float, cell_m: float, caps: dict,
             bytes_per_cell: int = BYTES_PER_CELL) -> dict:
    """校验一个规格是否在本机能力内；失败时给出缺口与最小补救。"""
    req = requirements(radius_m, cell_m, bytes_per_cell)
    dims = {
        "storage": {
            "label": "存储", "need": req["storage_bytes"], "cap": caps["storage_bytes"],
            "unit": "bytes",
            "shortfall": max(req["storage_bytes"] - caps["storage_bytes"], 0.0),
        },
        "compute": {
            "label": "算力", "need": req["compute_cells_per_sec"],
            "cap": caps["compute_cells_per_sec"], "unit": "cell/s",
            "shortfall": max(req["compute_cells_per_sec"] - caps["compute_cells_per_sec"], 0.0),
        },
        "bandwidth": {
            "label": "带宽", "need": req["bandwidth_mbps"], "cap": caps["uplink_mbps"],
            "unit": "Mbit/s",
            "shortfall": max(req["bandwidth_mbps"] - caps["uplink_mbps"], 0.0),
        },
    }
    failing = [k for k, d in dims.items() if d["shortfall"] > 0]
    for d in dims.values():
        d["ratio"] = (d["need"] / d["cap"]) if d["cap"] > 0 else None
        d["ok"] = d["shortfall"] <= 0
    cem = ceilings(caps, cell_m, bytes_per_cell)
    return {
        "req": req,
        "dims": dims,
        "ok": not failing,
        "failing": failing,
        "binding": (max(failing, key=lambda k: dims[k]["shortfall"] / (dims[k]["cap"] or 1))
                    if failing else None),
        "max_radius_m": cem["max_radius_m"],
        "max_radius_km": cem["max_radius_km"],
        "ceiling_binding": cem["binding"],
        "headroom": {"radius_m": cem["max_radius_m"] - radius_m},
    }


def remedy(eval_res: dict) -> list[dict]:
    """缺口 → 需要买什么/拉什么，用真实差额算数量，不凑整夸大。

    量级大时切到大包装（100 TB / 1×10¹⁰ cell·s⁻¹ / 10 Gbit·s⁻¹），
    避免出现「1 TB 包 ×406」这种没法下单的清单。
    """
    out = []
    d = eval_res["dims"]
    if d["storage"]["shortfall"] > 0:
        gb = d["storage"]["shortfall"] / 1024 ** 3
        pack = "storage_100000" if gb > 20000 else "storage_1000"
        unit = PACKS[pack]["storage_bytes"] / 1024 ** 3
        out.append({"dim": "storage", "need_gb": round(gb, 1),
                    "packs": [{"pack": pack, "count": max(1, math.ceil(gb / unit))}],
                    "text": f"再补 {gb:.1f} GB 存储"})
    if d["compute"]["shortfall"] > 0:
        ops = d["compute"]["shortfall"]
        pack = "compute_1e10" if ops > 4e8 else "compute_2e7"
        unit = PACKS[pack]["cells_per_sec"]
        out.append({"dim": "compute", "need_cells_per_sec": round(ops, 0),
                    "packs": [{"pack": pack, "count": max(1, math.ceil(ops / unit))}],
                    "text": f"再补 {ops/1e6:.1f}×10⁶ cell/s 算力"})
    if d["bandwidth"]["shortfall"] > 0:
        mb = d["bandwidth"]["shortfall"]
        pack = "uplink_10000" if mb > 4000 else "uplink_200"
        unit = PACKS[pack]["uplink_mbps"]
        out.append({"dim": "bandwidth", "need_mbps": round(mb, 1),
                    "packs": [{"pack": pack, "count": max(1, math.ceil(mb / unit))}],
                    "text": f"再补 {mb:.1f} Mbit/s 上行带宽"})
    return out


def suggest_packs(dims: dict) -> list[dict]:
    """按差额推荐扩容包（返回带价格的清单，供 UI 直接下单）。

    `dims` 可以只含失败的维度（部分字典），缺的维度按 0 缺口处理。
    """
    full = dict(dims or {})
    for k in ("storage", "compute", "bandwidth"):
        full.setdefault(k, {"shortfall": 0.0})
    out = []
    for item in remedy({"dims": full}):
        for p in item["packs"]:
            meta = PACKS.get(p["pack"], {})
            out.append({"pack": p["pack"], "count": p["count"], "name": meta.get("name"),
                        "price_cents": meta.get("price_cents", 0) * p["count"],
                        "unit_cents": meta.get("price_cents", 0)})
    return out


# ---------------------------------------------------------------- 规格与外观

def normalize_appearance(raw) -> dict:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except Exception:
            raw = {}
    if not isinstance(raw, dict):
        raw = {}
    out = dict(DEFAULT_APPEARANCE)
    for k, (lo, hi) in APPEARANCE_RANGES.items():
        if k not in raw:
            continue
        try:
            v = float(raw[k])
        except Exception:
            continue
        out[k] = int(round(max(lo, min(hi, v)))) if k in ("hue", "seed") else round(max(lo, min(hi, v)), 3)
    if isinstance(raw.get("rings"), bool):
        out["rings"] = raw["rings"]
    return out


def get_spec(conn, world_id: str) -> dict:
    row = conn.execute("SELECT * FROM planet_specs WHERE world_id=?", (world_id,)).fetchone()
    if not row:
        return {
            "world_id": world_id, "radius_m": 800_000.0, "cell_m": 1000.0,
            "bytes_per_cell": BYTES_PER_CELL, "appearance": dict(DEFAULT_APPEARANCE),
            "version": 0, "custom": False, "updated_at": None, "updated_by": None,
        }
    d = dict(row)
    d["appearance"] = normalize_appearance(d.get("appearance_json"))
    d["custom"] = True
    d.pop("appearance_json", None)
    return d


def save_spec(conn, world_id: str, radius_m: float, cell_m: float,
              appearance: dict, user_id: int, bytes_per_cell: int = BYTES_PER_CELL) -> dict:
    app = normalize_appearance(appearance)
    cur = get_spec(conn, world_id)
    ver = int(cur.get("version") or 0) + 1
    conn.execute(
        """INSERT INTO planet_specs(world_id, radius_m, cell_m, bytes_per_cell,
             appearance_json, version, updated_by, updated_at)
           VALUES(?,?,?,?,?,?,?,datetime('now'))
           ON CONFLICT(world_id) DO UPDATE SET
             radius_m=excluded.radius_m, cell_m=excluded.cell_m,
             bytes_per_cell=excluded.bytes_per_cell, appearance_json=excluded.appearance_json,
             version=planet_specs.version+1, updated_by=excluded.updated_by,
             updated_at=datetime('now')""",
        (world_id, float(radius_m), float(cell_m), int(bytes_per_cell),
         json.dumps(app, ensure_ascii=False), ver, str(user_id)))
    conn.commit()
    return get_spec(conn, world_id)


def world_owner(conn, world_id: str) -> int | None:
    try:
        row = conn.execute(
            "SELECT user_id FROM world_members WHERE world_id=? AND role='owner'", (world_id,)).fetchone()
        if row and row["user_id"]:
            return int(row["user_id"])
        row = conn.execute("SELECT created_by FROM worlds WHERE world_id=?", (world_id,)).fetchone()
        if row and row["created_by"]:
            return int(row["created_by"])
    except Exception:
        pass
    return None


def snapshot(conn, caps: dict) -> None:
    try:
        conn.execute(
            "INSERT INTO planet_capacity_snapshots(local_json, total_json) VALUES(?,?)",
            (json.dumps(caps["local"], ensure_ascii=False),
             json.dumps({"storage_bytes": caps["storage_bytes"],
                         "compute_cells_per_sec": caps["compute_cells_per_sec"],
                         "uplink_mbps": caps["uplink_mbps"]}, ensure_ascii=False)))
        conn.commit()
    except Exception:
        pass
