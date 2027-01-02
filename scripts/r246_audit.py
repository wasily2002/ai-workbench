"""R246 取证：工单已删干净，状态页只剩五张卡，接口一律 404。

用法：
  $env:WB_BASE='http://127.0.0.1:8057'; python scripts/r246_audit.py
"""
import json
import os
import sys
import urllib.request
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.wb_shot import BASE, api, wb_session  # noqa: E402

GONE = [
    "/api/admin/tickets",
    "/api/admin/tickets/1",
    "/api/admin/tickets/sla/summary",
    "/api/admin/oncall",
    "/api/oncall/current",
]


def status_of(path):
    try:
        with urllib.request.urlopen(BASE + path, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:  # noqa: BLE001
        return str(e)


def main():
    out = {"base": BASE, "gone_api": {}, "page": {}}
    for p in GONE:
        out["gone_api"][p] = status_of(p)

    out["tasks"] = api("GET", "/api/tasks/registered")
    names = [t.get("name") for t in (out["tasks"].get("items") or out["tasks"].get("tasks") or [])]
    out["tasks"]["names"] = names
    out["no_ticket_task"] = not [n for n in names if n and "ticket" in n]

    with wb_session(width=1500, height=960, tag="r246") as s:
        s.page.goto(BASE + "/hud/status.html", wait_until="domcontentloaded")
        s.wait("document.querySelectorAll('.card').length >= 5")
        s.page.wait_for_timeout(1200)
        out["page"] = {
            "cards": s.js("document.querySelectorAll('.card').length"),
            "titles": s.js("Array.from(document.querySelectorAll('.card h2')).map(e=>e.textContent.trim())"),
            "nav_width": s.js("(document.querySelector('#hudNav')||{}).offsetWidth || 0"),
            "has_ticket_text": s.js("document.body.innerText.indexOf('工单') >= 0"),
            "health_pill": s.js("(document.getElementById('healthPill')||{}).textContent || ''"),
            "task_sum": s.js("(document.getElementById('task-sum')||{}).textContent || ''"),
            "sla_card": s.js("!!document.getElementById('sla')"),
        }
        p = s.shot("a-status")
        out["shot"] = str(p)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
