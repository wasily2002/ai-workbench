"""R247 取证：财务页四个状态（总览/发票与红冲/欧盟反向征收试算/合规清单）。"""
import os
import time
import urllib.request

from scripts.wb_shot import BASE, wb_session

for _ in range(60):
    try:
        urllib.request.urlopen(BASE + "/api/health", timeout=2).read()
        break
    except Exception:
        time.sleep(0.5)

OUT = os.environ.get("WB_SHOT_DIR", r"D:\wbshots")


def cardshot(s, sel, name):
    p = os.path.join(OUT, f"r247-{name}.png")
    s.page.locator(sel).screenshot(path=p, animations="disabled")
    print(f"[{name}] -> {p}")


with wb_session(width=1500, height=1000, tag="r247") as s:
    s.page.goto(BASE + "/hud/finance.html", wait_until="domcontentloaded")
    s.wait("() => document.querySelectorAll('#fxList tbody tr').length>0")
    s.wait("() => document.getElementById('raw').textContent.length>10")
    s.shot("a-finance")

    # 税率试算：欧盟跨境 B2B 反向征收
    s.js("""(() => {
      document.getElementById('qJ').value = 'EU';
      document.getElementById('qAmt').value = 1000;
      document.getElementById('qCross').checked = true;
      document.getElementById('qB2B').checked = true;
      document.getElementById('qBuyerTax').value = 'DE123456789';
      document.getElementById('qRate').value = '';
      document.getElementById('btnTax').click();
      return 1;
    })()""")
    s.wait("() => document.getElementById('taxOut').textContent.indexOf('反向征收')>=0")
    cardshot(s, "#cardTax", "b-tax-eu")

    # 中国价内税试算（价税分离，净额+税额=合计）
    s.js("""(() => {
      document.getElementById('qJ').value='CN';
      document.getElementById('qAmt').value = 1060;
      document.getElementById('qCross').checked = false;
      document.getElementById('qB2B').checked = false;
      document.getElementById('qBuyerTax').value = '';
      document.getElementById('qRate').value = '';
      document.getElementById('btnTax').click();
      return 1;
    })()""")
    s.wait("() => document.getElementById('taxOut').textContent.indexOf('增值税')>=0")
    cardshot(s, "#cardTax", "c-tax-cn")

    # 合规清单 + 对账
    s.wait("() => document.querySelectorAll('#comp .row').length>=5")
    cardshot(s, "#cardComp", "d-compliance")
print("RESULT R247-OK", BASE)
