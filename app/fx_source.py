"""R254：汇率接真实源（不再靠演示值过日子）。

为什么必须真实
--------------
财务中心的报表、发票折算、税务申报全走 `fx_rates`。之前库里只有一条 `seed:2027-01-02`
的演示汇率（USD/CNY 7.18 之类手填数），来源写着 `seed:`，报表上却照用 —— 这在资方尽调
或者申报时是硬伤：税率可以按规则算，汇率不能凭记忆填。

口径（与 `app/fx.py` 保持一致，不改变记账规则）
--------------------------------------------
- 只写**真实报价日**的汇率行：`as_of` 取提供方公布的报价日期（不是「我什么时候拉的」），
  这样「按业务日取不晚于当日最近一条」依然成立，事后也能复盘当天到底用的哪个数。
- `source` 标记来源：`live:open.er-api.com` / `live:currency-api`；手工改的记 `manual`，
  演示种子记 `seed:<日期>`。三类都能在界面上区分。
- **手工改过的行不会被自动刷新覆盖**（`ON CONFLICT ... WHERE source NOT LIKE 'manual%'`）：
  财务手工校正优先，机器只是补缺。
- 拉不到就明确失败、把错误留在缓存里给界面展示，绝不悄悄退回演示值。

缓存与频率
----------
快照缓存在 `settings['fin.fx.live']`。TTL 6 小时：报价方本身就是按日更新，拉太勤没意义，
还可能被限流。界面打开财务页时会顺手「过期就后台拉一次」，不阻塞首屏。
"""
from __future__ import annotations

import json
import threading
import urllib.request
from datetime import datetime, timedelta, timezone

from app.db import get_conn
from app.tax_rules import CURRENCIES

SETTING_KEY = "fin.fx.live"
TTL_HOURS = 6
TIMEOUT = 8

_LOCK = threading.Lock()

PROVIDERS = (
    # (名字, 地址, 解析器键)
    ("open.er-api.com", "https://open.er-api.com/v6/latest/CNY", "erapi"),
    ("currency-api", "https://latest.currency-api.pages.dev/v1/currencies/cny.json", "cnytable"),
)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _http_json(url: str):
    req = urllib.request.Request(url, headers={
        "User-Agent": "ai-workbench-fx/1.0 (+local)",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def _parse(kind: str, payload: dict) -> dict:
    """统一返回 {'as_of': 'YYYY-MM-DD', 'per_cny': {CODE: 1 CNY 值多少 CODE}}。"""
    if kind == "erapi":
        if payload.get("result") not in (None, "success"):
            raise ValueError("provider_error:" + str(payload.get("error-type") or payload.get("result")))
        rates = payload.get("rates") or {}
        ts = payload.get("time_last_update_unix")
        if ts:
            as_of = datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%d")
        else:
            as_of = (payload.get("time_last_update_utc") or "")[:16]
            as_of = datetime.strptime(as_of, "%a, %d %b %Y").strftime("%Y-%m-%d") if as_of else _today()
        return {"as_of": as_of, "per_cny": {k.upper(): float(v) for k, v in rates.items()}}
    if kind == "cnytable":
        table = payload.get("cny") or {}
        if not table:
            raise ValueError("empty_table")
        as_of = str(payload.get("date") or _today())[:10]
        return {"as_of": as_of, "per_cny": {k.upper(): float(v) for k, v in table.items()}}
    raise ValueError("unknown_provider_kind")


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def fetch_once() -> dict:
    """按顺序试提供方，第一个成功的就用；全失败抛最后一次的错误。"""
    last = None
    for name, url, kind in PROVIDERS:
        try:
            parsed = _parse(kind, _http_json(url))
            # 只保留财务在用的币种，别把整张 170 币种表塞进库
            want = set(CURRENCIES) - {"CNY"}
            per_cny = {c: parsed["per_cny"][c] for c in want if c in parsed["per_cny"]}
            if not per_cny:
                raise ValueError("no_wanted_currency")
            return {"ok": True, "provider": name, "as_of": parsed["as_of"],
                    "fetched_at": _now(), "per_cny": per_cny, "error": None}
        except Exception as e:  # 网络失败/格式变了都走这里，换下一个源
            last = f"{name}: {e}"
    raise RuntimeError(last or "no_provider")


def _save_setting(snap: dict) -> None:
    with get_conn() as conn:
        conn.execute("INSERT INTO settings(key,value) VALUES (?,?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (SETTING_KEY, json.dumps(snap, ensure_ascii=False)))
        conn.commit()


def cached() -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (SETTING_KEY,)).fetchone()
    if not row or not row["value"]:
        return None
    try:
        return json.loads(row["value"])
    except Exception:
        return None


def _age_hours(snap: dict) -> float | None:
    try:
        t = datetime.strptime(snap.get("fetched_at") or "", "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:
        return None
    return (datetime.now(timezone.utc) - t).total_seconds() / 3600.0


def apply(snap: dict) -> int:
    """把快照写成 `base=某币, quote=CNY` 的汇率行；手工行不覆盖。返回写入行数。"""
    as_of = snap.get("as_of") or _today()
    source = "live:" + str(snap.get("provider") or "unknown")
    rows = 0
    with get_conn() as conn:
        for code, per_cny in (snap.get("per_cny") or {}).items():
            try:
                per_cny = float(per_cny)
            except Exception:
                continue
            if per_cny <= 0:
                continue
            rate = round(1.0 / per_cny, 8)          # 1 单位外币 = 多少 CNY
            cur = conn.execute(
                """INSERT INTO fx_rates(base, quote, rate, as_of, source, created_at)
                   VALUES (?,?,?,?,?,datetime('now'))
                   ON CONFLICT(base, quote, as_of) DO UPDATE SET
                     rate=excluded.rate, source=excluded.source
                   WHERE fx_rates.source LIKE 'live:%' OR fx_rates.source LIKE 'seed:%'""",
                (code, "CNY", rate, as_of, source))
            rows += cur.rowcount or 0
        conn.commit()
    return rows


def refresh(force: bool = True) -> dict:
    """拉一次真实汇率并落库；缓存未过期且不强制时直接返回缓存。"""
    snap = cached()
    if not force and snap and snap.get("ok"):
        age = _age_hours(snap)
        if age is not None and age < TTL_HOURS:
            return status()
    with _LOCK:
        try:
            snap = fetch_once()
            written = apply(snap)
            snap["written"] = written
            _save_setting(snap)
        except Exception as e:
            old = cached() or {}
            snap = {**old, "ok": False, "fetched_at": _now(), "error": str(e)}
            _save_setting(snap)
    return status()


def refresh_in_background_if_stale() -> bool:
    """过期就起一个后台线程去拉，不阻塞请求。返回是否起了线程。"""
    snap = cached()
    if snap and snap.get("ok"):
        age = _age_hours(snap)
        if age is not None and age < TTL_HOURS:
            return False
        # 上次拉失败后 30 分钟内不再反复重试，避免每次开页面都卡在外网超时上
        if age is not None and not snap.get("ok") and age < 0.5:
            return False
    threading.Thread(target=lambda: refresh(force=True), daemon=True).start()
    return True


def status() -> dict:
    """给界面看的口径：真实源有没有、报价日、还差哪些币种、有没有还在用演示值。"""
    snap = cached() or {}
    age = _age_hours(snap) if snap else None
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT base, quote, rate, as_of, source FROM fx_rates ORDER BY as_of DESC, id DESC"
        ).fetchall()
    latest: dict[str, dict] = {}
    for r in rows:                       # 每个币种取「最新一条」看它是不是还在用演示值
        latest.setdefault(r["base"], dict(r))
    seeded = sorted([c for c, r in latest.items() if str(r["source"] or "").startswith("seed:")])
    live = sorted([c for c, r in latest.items() if str(r["source"] or "").startswith("live:")])
    manual = sorted([c for c, r in latest.items() if str(r["source"] or "").startswith("manual")])
    missing = sorted([c for c in CURRENCIES if c != "CNY" and c not in latest])
    return {
        "ok": bool(snap.get("ok")),
        "provider": snap.get("provider"),
        "as_of": snap.get("as_of"),
        "fetched_at": snap.get("fetched_at"),
        "age_hours": None if age is None else round(age, 2),
        "ttl_hours": TTL_HOURS,
        "error": snap.get("error"),
        "written": snap.get("written"),
        "is_demo": bool(seeded),         # 还有演示值 → 界面必须黄灯
        "seeded": seeded,
        "live": live,
        "manual": manual,
        "missing": missing,
        "providers": [p[0] for p in PROVIDERS],
    }
