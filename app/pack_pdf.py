"""R202：证据包 PDF 正本 —— 把 zip 里的分项 JSON 排成一本人能看、能盖章、能传阅的正本。

设计口径（为什么这么做）：

1. **PDF 必须由包内容生成，不能另查库。** 否则库里改了合同状态、PDF 还写着旧结论，
   正本就和证据包对不上。这里的唯一输入是 zip 里的 `manifest.json`（+ 包自身的 zip 摘要），
   所以「PDF 与包同源」是可以自证的：PDF 上印的 manifest sha256 就是包里那个文件的 sha256。
2. **用 PyMuPDF 而不是 reportlab/weasyprint/浏览器打印。** 后三者要装新 wheel（C 盘没空间）
   或起 Chromium（4 GB 内存吃不消）。PyMuPDF 已在环境里，且自带 CJK 字体（`china-s`），
   不用外挂字体文件，中文直接能排。
3. **正本是派生物，可重生成。** 公证回执回填后重新生成一份即可（旧文件覆盖），
   不需要维护"PDF 的版本史"——zip 里的 manifest 才是唯一事实来源。
"""
from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone

import pymupdf as fitz

FONT = "cjk"               # 页内注册名（见 _doc_font）
PAGE_W, PAGE_H = 595, 842  # A4 pt
M = 50                     # 页边距
BOTTOM = PAGE_H - 70

# 内置的 `china-s` 是等宽全角字体：ASCII（数字、英文）会被按全角撑开，
# 一眼看上去字间距被拉散（第一版就是这么丑的）。改用系统 TTF/GLB 字体，
# 中英文各按本身宽度排。逐级回退，找不到就退回 china-s（能出来，只是丑）。
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",     # 微软雅黑：正文最舒服
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\Deng.ttf",
]
_FONTFILE, _FONT = "", None


def _doc_font():
    """惰性挑一个可用的系统中文字体；返回 (fontfile, pymupdf.Font|None)。"""
    global _FONTFILE, _FONT
    if _FONTFILE or _FONT is not None:
        return _FONTFILE, _FONT
    for p in FONT_CANDIDATES:
        if not os.path.exists(p):
            continue
        try:
            _FONT = fitz.Font(fontfile=p)
            _FONTFILE = p
            return _FONTFILE, _FONT
        except Exception:
            continue
    return "", None


def _tlen(text: str, size: float) -> float:
    ff, f = _doc_font()
    if f is not None:
        return f.text_length(text, size)
    return fitz.get_text_length(text, fontname="china-s", fontsize=size)


def _put(page, xy, text, size, color=(0, 0, 0)):
    """统一的落字口：有系统字体就用它，没有就退回内置 CJK。"""
    ff, _f = _doc_font()
    if ff:
        page.insert_text(xy, text, fontname=FONT, fontfile=ff, fontsize=size, color=color)
    else:
        page.insert_text(xy, text, fontname="china-s", fontsize=size, color=color)


def _sha_group(h: str) -> str:
    """哈希按 16 字符一行切成 4 行，方便人眼逐行核对（也避免折行把哈希切断在半截）。"""
    h = (h or "").strip()
    if not h:
        return "—"
    return "\n".join(h[i:i + 16] for i in range(0, len(h), 16))


def _wrap(text: str, size: float, width: float) -> list[str]:
    """按真实字宽折行（中文按字符折，英文按空格折）。"""
    text = (text or "").replace("\r", "")
    out: list[str] = []
    for para in text.split("\n"):
        if not para.strip():
            out.append("")
            continue
        line = ""
        for ch in para:
            if _tlen(line + ch, size) <= width:
                line += ch
            else:
                out.append(line)
                line = ch
        out.append(line)
    return out


class _Doc:
    """极简竖排文档：游标下移，越界自动翻页。"""

    def __init__(self):
        self.doc = fitz.open()
        self.page = None
        self.y = 0
        self._new_page()

    def _new_page(self):
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.y = M

    def space(self, h=8):
        self.y += h

    def need(self, h):
        if self.y + h > BOTTOM:
            self._new_page()

    def title(self, text, size=20):
        self.need(size + 24)
        _put(self.page, (M, self.y + size), text, size, color=(0.08, 0.12, 0.20))
        self.y += size + 12
        self.page.draw_line(fitz.Point(M, self.y), fitz.Point(PAGE_W - M, self.y), color=(0.2, 0.3, 0.5), width=1.2)
        self.y += 10

    def h2(self, text, size=12.5):
        # 预留「标题 + 至少两行正文」的高度：否则标题会孤零零吊在页底，
        # 内容全翻到下一页（第一版「四、实名校验」就是这样分开的）。
        self.need(size + 18 + 30)
        _put(self.page, (M, self.y + size), text, size, color=(0.12, 0.24, 0.45))
        self.y += size + 6
        self.page.draw_line(fitz.Point(M, self.y), fitz.Point(PAGE_W - M, self.y), color=(0.75, 0.8, 0.88), width=0.7)
        self.y += 8

    def kv(self, k, v, size=9.5, kw=104, gray=False):
        """两列：左标签右值，值折行续行缩进对齐。

        折行的整块要么都留在本页、要么整体挪到下一页：否则像 sha256 这种 4 行值
        会被页脚切成「下一页顶部几行没有标签的哈希」，读者根本不知道那是什么。
        """
        lines = _wrap(str(v), size, PAGE_W - 2 * M - kw)
        if len(lines) <= 8 and self.y + 15 * len(lines) > BOTTOM:
            self._new_page()
        for i, ln in enumerate(lines):
            self.need(16)
            if i == 0:
                _put(self.page, (M, self.y + size), k, size, color=(0.35, 0.38, 0.45))
            _put(self.page, (M + kw, self.y + size), ln, size,
                 color=(0.55, 0.58, 0.62) if gray else (0.08, 0.10, 0.14))
            self.y += 15

    def para(self, text, size=9.5, color=(0.10, 0.12, 0.16)):
        for ln in _wrap(text, size, PAGE_W - 2 * M):
            self.need(15)
            _put(self.page, (M, self.y + size), ln, size, color=color)
            self.y += 14

    def footer(self, left: str):
        n = self.doc.page_count
        for i, page in enumerate(self.doc):
            page.draw_line(fitz.Point(M, PAGE_H - 50), fitz.Point(PAGE_W - M, PAGE_H - 50),
                           color=(0.8, 0.83, 0.88), width=0.7)
            _put(page, (M, PAGE_H - 34), left, 7.5, color=(0.45, 0.48, 0.55))
            _put(page, (PAGE_W - M - 52, PAGE_H - 34), f"第 {i + 1} / {n} 页", 7.5,
                 color=(0.45, 0.48, 0.55))

    def save(self, path):
        # 嵌入的是整份系统中文字体（msyh.ttc 十几 MB），必须做子集化，
        # 否则一个两页的正本会变成 12 MB。子集后通常 100–200 KB。
        try:
            self.doc.subset_fonts(verbose=False)
        except Exception:
            pass
        self.doc.save(path, garbage=4, deflate=True)
        n = self.doc.page_count
        self.doc.close()
        return n


def _money(a, cur="CNY"):
    try:
        return f"{float(a):,.2f} {cur or ''}".strip()
    except Exception:
        return str(a)


def build(manifest: dict, pack_id: int, zip_sha256: str, notary: dict | None = None,
          out_path: str = "", manifest_sha256: str = "") -> dict:
    """把 manifest 排成正本 PDF。返回 {path, sha256, pages, bytes}。"""
    order = manifest.get("order") or {}
    contract = manifest.get("contract") or {}
    rules = manifest.get("rule_acceptances") or []
    kyc = manifest.get("realname_verifications") or []
    pays = manifest.get("payments") or []
    notary = notary or {}

    d = _Doc()
    d.title("证据包正本 · Evidence Pack")
    d.kv("证据包编号", f"PACK-{pack_id:06d}")
    d.kv("关联订单", f"#{order.get('id')} / {order.get('out_trade_no') or '—'}")
    d.kv("交易标的", f"{order.get('order_type') or '—'} · ref={order.get('ref_id')} v{order.get('ref_version') or '-'}")
    d.kv("买方 / 卖方", f"{order.get('buyer') or '—'}  →  {order.get('seller') or '—'}")
    d.kv("金额", _money(order.get("amount"), order.get("currency")))
    d.kv("订单状态", order.get("status") or "—")
    d.kv("生成时间（UTC）", manifest.get("generated_at") or "—")
    d.space(6)
    d.h2("零、完整性摘要")
    d.kv("zip 包摘要 sha256", _sha_group(zip_sha256), gray=True)
    d.kv("manifest sha256", _sha_group(manifest_sha256), gray=True)
    d.para("核对方法：对包内 manifest.json 取 sha256 应等于上一行；对整个 zip 文件取 sha256 应等于 zip 行。"
           "两者都对上，说明本正本与证据包逐字节一致、未被改动。", size=8.5, color=(0.35, 0.38, 0.45))

    d.space(4)
    d.h2("一、交易门禁检查")
    checks = [
        ("合同存在", bool(order.get("contract_hash") or contract.get("contract_hash"))),
        ("合同已签署", (contract.get("sign_status") == "signed")),
        ("规则已确认", bool(rules)),
        ("已实名核验", any(int(k.get("consent_given") or 0) == 1 for k in kyc)),
        ("已支付", order.get("status") == "paid"),
    ]
    for name, ok in checks:
        # 用 √ / × 而不是 ✔ / ✘：微软雅黑与黑体都缺这两个 U+2714/U+2718 字形，
        # 排出来会变成「□」，验收时一眼就露馅。
        d.kv(name, "√ 通过" if ok else "× 未满足", gray=not ok)
    passed = sum(1 for _n, ok in checks if ok)
    d.kv("结论", f"{passed}/{len(checks)} 项满足" + ("，可作交易证据" if passed == len(checks) else "，尚不可作完整交易证据"))

    d.space(4)
    d.h2("二、合同")
    if contract:
        d.kv("合同编号", f"#{contract.get('id')}")
        d.kv("合同哈希", _sha_group(contract.get("contract_hash")))
        d.kv("签署方式 / 状态", f"{contract.get('sign_provider') or '—'} / {contract.get('sign_status') or '—'}")
        d.kv("签署时间", contract.get("signed_at") or "—")
        d.kv("签署证书", (contract.get("signer_cert") or "—")[:120])
        d.kv("时间戳令牌", (contract.get("timestamp_token") or "—")[:120])
    else:
        d.para("此订单未生成合同记录。", color=(0.6, 0.3, 0.3))

    d.space(4)
    d.h2("三、规则确认")
    if rules:
        for r in rules:
            d.kv(f"规则 v{r.get('rule_version')}", f"用户 #{r.get('user_id')} 于 {r.get('accepted_at')} 确认")
    else:
        d.para("无规则确认记录。", color=(0.6, 0.3, 0.3))

    d.space(4)
    d.h2("四、实名核验")
    if kyc:
        for k in kyc:
            d.kv("姓名（脱敏）", k.get("name_masked") or "—")
            d.kv("证件号摘要", _sha_group(str(k.get("id_hash") or ""))[:72])
            d.kv("核验渠道单号", k.get("provider_tx_id") or "—")
            d.kv("同意条款 / 时间", f"{'是' if int(k.get('consent_given') or 0) == 1 else '否'} / {k.get('created_at') or '—'}")
    else:
        d.para("无实名核验记录。", color=(0.6, 0.3, 0.3))

    d.space(4)
    d.h2("五、支付流水")
    if pays:
        for p in pays:
            d.kv(f"{p.get('provider') or '渠道'} #{p.get('id')}",
                 f"{_money(p.get('amount'), order.get('currency'))} · {p.get('status')} · 单号 {p.get('provider_trade_no') or '—'} · {p.get('created_at')}")
    else:
        d.para("无支付流水记录。", color=(0.6, 0.3, 0.3))

    d.space(4)
    d.h2("六、合规快照与许可")
    snap = (manifest.get("snapshot") or [None])[0] if isinstance(manifest.get("snapshot"), list) else manifest.get("snapshot")
    if snap:
        d.kv("快照编号", f"#{snap.get('id')}")
        d.kv("快照摘要", _sha_group(str(snap.get("content_hash") or snap.get("snapshot_hash") or "")))
        d.kv("快照时间", snap.get("created_at") or "—")
    else:
        d.para("此订单无合规快照。", color=(0.5, 0.48, 0.42))
    for label, key in (("效果许可", "effect_licenses"), ("数据集许可", "dataset_licenses")):
        rows = manifest.get(key) or []
        if rows:
            for it in rows:
                d.kv(f"{label} #{it.get('id')}",
                     f"{it.get('license_type') or it.get('scope') or '—'} · {it.get('status') or '—'} · {it.get('created_at') or ''}")
        else:
            d.kv(label, "无", gray=True)

    d.space(4)
    d.h2("七、公证 / 可信时间戳回执")
    if notary.get("notary_cert_no") or notary.get("cert_no"):
        d.kv("公证/存证机构", notary.get("provider") or notary.get("notary_provider") or "—")
        d.kv("回执编号", notary.get("cert_no") or notary.get("notary_cert_no"))
        d.kv("回执哈希", _sha_group(notary.get("receipt_hash") or notary.get("notary_hash") or ""))
        d.kv("回执时间", notary.get("notarized_at") or "—")
        if notary.get("receipt_file"):
            d.kv("回执附件", os.path.basename(notary["receipt_file"]))
    else:
        d.para("尚未回填公证/时间戳回执。本正本仅证明「包内数据未被改动」，"
               "不证明「生成时间被第三方见证」——需要第三方见证时，把回执登记进证据包后重新生成正本。",
               color=(0.45, 0.42, 0.30))

    d.space(8)
    d.h2("八、声明")
    d.para("本正本由 AI Workbench 依据该证据包内的 manifest.json 自动生成，内容与包内分项 JSON 同一来源；"
           "PDF 本身不是不可篡改载体，防篡改靠上面的 zip 摘要与 manifest 摘要，以及（如已回填）第三方回执。",
           size=8.5, color=(0.30, 0.33, 0.40))
    d.para(f"生成时刻（UTC）：{datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', '')}Z", size=8.5,
           color=(0.30, 0.33, 0.40))

    d.footer(f"证据包 PACK-{pack_id:06d} · 由 AI Workbench 生成 · 与包内 manifest 同源")

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    pages = d.save(out_path)
    data = open(out_path, "rb").read()
    return {"path": out_path, "sha256": hashlib.sha256(data).hexdigest(),
            "pages": pages, "bytes": len(data)}
