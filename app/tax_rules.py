"""R247：财务规则引擎（国内 + 国外口径）。

为什么单独一个模块而不是散在开票接口里
--------------------------------------
钱这件事最容易出的不是算错，而是「按哪国规则算」讲不清：中国是**价内税**（报价通常含税，
要价税分离）、欧盟跨境 B2B 是**反向征收**（发票上写 zero-rated + Reverse charge，由买方申报）、
美国根本没有联邦增值税（sales tax 是州/县/市叠加，还要看 nexus 与平台代收义务）、
日本要適格請求書（登记番号 T+13 位）、沙特要 ZATCA 电子发票（UUID + QR）。
把这些写进一个引擎，开票、试算、对账、报表都调同一份规则，才不会出现
「发票税率 6%、报表按 13%、账上按含税」的三套口径。

三个口径必须分开存
------------------
1. **币种最小单位**：JPY/KRW 是 0 位小数，KWD/BHD 是 3 位；把日元按「分」存会多出两位假精度。
2. **税额取整位置**：按单据合计算税再四舍五入（中国、欧盟多数做法），不是逐行算完相加
   （逐行会产生「合计税额 ≠ 合计×税率」的差，申报时对不上）。
3. **价内 / 价外**：含税价先分离（net = gross / (1+rate)），不含税价再加税（gross = net × (1+rate)）。
   两种情况都要能把差额吸收到税额里，保证 net + tax == gross 恒等（对账靠这条）。
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN

# ---------------------------------------------------------------- 币种
# key = ISO 4217；value = (小数位, 中文名)
CURRENCIES = {
    "CNY": (2, "人民币"),
    "HKD": (2, "港币"),
    "USD": (2, "美元"),
    "EUR": (2, "欧元"),
    "GBP": (2, "英镑"),
    "AED": (2, "阿联酋迪拉姆"),
    "SAR": (2, "沙特里亚尔"),
    "SGD": (2, "新加坡元"),
    "AUD": (2, "澳元"),
    "CAD": (2, "加元"),
    "JPY": (0, "日元"),
    "KRW": (0, "韩元"),
    "KWD": (3, "科威特第纳尔"),
    "BHD": (3, "巴林第纳尔"),
}

BASE_CURRENCY = "CNY"


def currency_unit(code: str) -> int:
    return CURRENCIES.get((code or BASE_CURRENCY).upper(), (2, ""))[0]


# ---------------------------------------------------------------- 辖区规则
# rates: [(税率, 适用说明)]，第一项是默认税率
# price_inclusive: 该市场报价习惯是否含税（决定默认按价内还是价外算）
# invoice_fields: 发票上必须具备的字段（缺一个就算不合规单据）
JURISDICTIONS = {
    "CN": {
        "name": "中国大陆",
        "currency": "CNY",
        "tax_name": "增值税",
        "price_inclusive": True,
        "rates": [
            (0.13, "销售货物、加工修理修配、有形动产租赁、进口货物"),
            (0.09, "交通运输、建筑、不动产租赁与销售、基础电信、农产品"),
            (0.06, "现代服务（研发技术/信息技术/鉴证咨询等）、金融、生活服务"),
            (0.03, "小规模纳税人征收率（阶段性减按 1% 以最新公告为准）"),
            (0.0, "出口货物与跨境应税行为（零税率，按免抵退税办理）"),
        ],
        "invoice_types": ["电子专票", "电子普票", "纸质专票", "纸质普票"],
        "invoice_fields": ["seller_tax_id", "buyer_name", "goods_service_name", "rate", "net", "tax", "gross"],
        "einvoice": "数电票（全面数字化电子发票），票面需 20 位发票号码；红冲需红字确认单",
        "max_invoice_minor": 100_000_000,   # 单张 100 万元（分），版别限额可再调小
        "notes": [
            "专票必须填购买方纳税人识别号（统一社会信用代码），普票给个人可不填",
            "红冲必须先有《红字发票信息确认单》，且只能冲原票，不能凭空开负数",
            "发票与凭证留存 10 年（征管法实施细则）",
            "境外单位向境内提供服务：由境内购买方代扣代缴增值税（6%）",
        ],
    },
    "HK": {
        "name": "中国香港",
        "currency": "HKD",
        "tax_name": "无增值税（利得税）",
        "price_inclusive": True,
        "rates": [(0.0, "香港不设增值税/销售税，发票只列净额")],
        "invoice_types": ["商业发票"],
        "invoice_fields": ["seller_name", "buyer_name", "description", "net", "gross"],
        "einvoice": "无强制电子发票制度",
        "max_invoice_minor": None,
        "notes": ["利得税按利润计征，与开票金额无关；跨境服务通常不征", "保留业务记录 7 年"],
    },
    "SG": {
        "name": "新加坡",
        "currency": "SGD",
        "tax_name": "GST",
        "price_inclusive": True,
        "rates": [(0.09, "标准税率（2024-01-01 起 9%）")],
        "invoice_types": ["Tax Invoice", "Simplified Tax Invoice"],
        "invoice_fields": ["gst_reg_no", "invoice_no", "buyer_name", "net", "tax", "gross"],
        "einvoice": "InvoiceNow（Peppol 网络）逐步强制",
        "max_invoice_minor": None,
        "notes": [
            "应税营业额超过 S$1,000,000 必须注册 GST",
            "境外向新加坡消费者提供数字服务：海外供应商注册（OVR）后按 9% 征收",
            "发票需注明「Tax Invoice」字样与 GST 注册号",
        ],
    },
    "JP": {
        "name": "日本",
        "currency": "JPY",
        "tax_name": "消費税",
        "price_inclusive": True,
        "rates": [(0.10, "標準税率"), (0.08, "軽減税率（飲食料品・新聞）")],
        "invoice_types": ["適格請求書", "請求書"],
        "invoice_fields": ["issuer_reg_no", "invoice_no", "buyer_name", "rate", "net", "tax", "gross"],
        "einvoice": "インボイス制度（適格請求書等保存方式），需 T 开头 13 位登记番号",
        "max_invoice_minor": None,
        "notes": [
            "適格請求書必須写明登记番号与适用税率、按税率分组的净额与税额",
            "日元无小数位，税额按单据合计四舍五入到 1 日元",
            "電子帳簿保存法：电子交易需可检索保存",
        ],
    },
    "KR": {
        "name": "韩国",
        "currency": "KRW",
        "tax_name": "VAT",
        "price_inclusive": True,
        "rates": [(0.10, "标准税率")],
        "invoice_types": ["세금계산서 税务发票"],
        "invoice_fields": ["supplier_biz_no", "buyer_biz_no", "net", "tax", "gross"],
        "einvoice": "电子税务发票（e-Tax Invoice）强制，需事业者登录号",
        "max_invoice_minor": None,
        "notes": ["韩元无小数位", "电子税务发票需在交易月份次月 10 日前开具"],
    },
    "US": {
        "name": "美国",
        "currency": "USD",
        "tax_name": "Sales Tax（州/县/市叠加）",
        "price_inclusive": False,
        "rates": [(0.0, "联邦无增值税；实际税率由买家所在州/县/市决定，下单时按地址解析")],
        "invoice_types": ["Commercial Invoice", "Tax Invoice"],
        "invoice_fields": ["seller_name", "buyer_name", "ship_to_state", "net", "tax", "gross"],
        "einvoice": "无联邦强制；部分州要求 1099-K / 平台代收申报",
        "max_invoice_minor": None,
        "notes": [
            "是否有征收义务看 nexus（实体存在、经济关联门槛，多数州 $100k 或 200 笔）",
            "marketplace facilitator 规则：通过平台成交由平台代收代缴",
            "服务在各州征免不同（如德州对多数服务不征、夏威夷 GET 几乎全征）",
            "价格习惯为价外税，标价不含税",
        ],
    },
    "EU": {
        "name": "欧盟",
        "currency": "EUR",
        "tax_name": "VAT",
        "price_inclusive": True,
        "rates": [
            (0.19, "德国标准税率（各国标准税率 17%–27%，以买家所在国为准）"),
            (0.20, "法国/奥地利标准税率"),
            (0.21, "西班牙/荷兰标准税率"),
            (0.22, "意大利标准税率"),
        ],
        "invoice_types": ["VAT Invoice", "Simplified Invoice"],
        "invoice_fields": ["seller_vat_id", "buyer_vat_id", "invoice_no", "net", "rate", "tax", "gross",
                           "reverse_charge_note"],
        "einvoice": "各国陆续强制（意大利 SDI、法国 Factur-X/e-invoicing、德国 2025 起接收）",
        "max_invoice_minor": None,
        "notes": [
            "B2B 跨境供货：零税率 + 反向征收（reverse charge），发票必须写「Reverse charge」与买方 VAT ID",
            "B2C 跨境数字服务：按消费者所在国税率，欧盟整体年额 €10,000 以下可在本国申报，超过走 OSS",
            "发票必须连续编号、含双方 VAT ID、净额/税额/总额、币种（非欧元须注明换算汇率）",
            "B2B 反向征收需在 EC Sales List / VIES 申报",
        ],
    },
    "GB": {
        "name": "英国",
        "currency": "GBP",
        "tax_name": "VAT",
        "price_inclusive": True,
        "rates": [(0.20, "标准税率"), (0.05, "低税率（家用燃料等）"), (0.0, "零税率（食品、书籍、出口）")],
        "invoice_types": ["VAT Invoice"],
        "invoice_fields": ["seller_vat_no", "invoice_no", "net", "rate", "tax", "gross"],
        "einvoice": "Making Tax Digital（MTD）要求数字记录与电子申报",
        "max_invoice_minor": None,
        "notes": [
            "营业额超过 £90,000 必须注册 VAT",
            "出口货物零税率；对英 B2B 服务由买方反向征收",
            "发票金额超过 £250 必须单独开完整 VAT 发票",
        ],
    },
    "AE": {
        "name": "阿联酋",
        "currency": "AED",
        "tax_name": "VAT",
        "price_inclusive": True,
        "rates": [(0.05, "标准税率")],
        "invoice_types": ["Tax Invoice", "Simplified Tax Invoice"],
        "invoice_fields": ["seller_trn", "buyer_trn", "invoice_no", "net", "tax", "gross"],
        "einvoice": "e-Invoicing 分阶段强制（2026 起分批接入）",
        "max_invoice_minor": None,
        "notes": [
            "发票必须含双方 TRN（15 位税务登记号）",
            "自由贸易区内的货物转移可适用零税率，需保留凭证",
            "阿拉伯语/英语双语标签与发票更稳妥",
        ],
    },
    "SA": {
        "name": "沙特",
        "currency": "SAR",
        "tax_name": "VAT",
        "price_inclusive": True,
        "rates": [(0.15, "标准税率")],
        "invoice_types": ["Standard Tax Invoice", "Simplified Tax Invoice"],
        "invoice_fields": ["seller_vat_no", "buyer_vat_no", "uuid", "qr", "net", "tax", "gross"],
        "einvoice": "ZATCA Fatoora 电子发票（Phase 2 集成阶段）：需 UUID、QR、加密 stamp",
        "max_invoice_minor": None,
        "notes": [
            "B2B 必须开标准发票（含买方 VAT 号），B2C 可开简化发票",
            "电子发票须实时/批量上报 ZATCA 平台并保留 XML",
            "阿拉伯语为法定语言，发票要素需阿英双语",
        ],
    },
    "AU": {
        "name": "澳大利亚",
        "currency": "AUD",
        "tax_name": "GST",
        "price_inclusive": True,
        "rates": [(0.10, "标准税率")],
        "invoice_types": ["Tax Invoice"],
        "invoice_fields": ["seller_abn", "invoice_no", "net", "tax", "gross"],
        "einvoice": "Peppol e-Invoicing（逐步强制）",
        "max_invoice_minor": None,
        "notes": [
            "营业额超过 A$75,000 需注册 GST，发票需含 ABN",
            "低于 A$1,000 的低价值进口商品由平台/供应商代收 GST",
        ],
    },
}

ROUNDING = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN}
DEFAULT_ROUNDING = "half_up"


class TaxError(ValueError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def _dec(x) -> Decimal:
    return Decimal(str(x))


def quantize(amount: Decimal, unit: int, mode: str = DEFAULT_ROUNDING) -> Decimal:
    """把金额按币种小数位取整。unit=0 → 取整到 1 元/1 日元。"""
    q = Decimal(1).scaleb(-unit)          # 2 → 0.01，0 → 1，3 → 0.001
    return amount.quantize(q, rounding=ROUNDING.get(mode, ROUND_HALF_UP))


def to_minor(amount, currency: str = BASE_CURRENCY) -> int:
    """人类金额 → 最小单位整数（分/日元/费尔）。"""
    unit = currency_unit(currency)
    return int(quantize(_dec(amount), unit) * (10 ** unit))


def from_minor(minor: int, currency: str = BASE_CURRENCY) -> float:
    unit = currency_unit(currency)
    return float(_dec(int(minor)) / (10 ** unit))


def resolve(jurisdiction: str) -> dict:
    code = (jurisdiction or "CN").upper()
    if code not in JURISDICTIONS:
        raise TaxError("unknown_jurisdiction", f"未知辖区 {code}")
    rule = dict(JURISDICTIONS[code])
    rule["code"] = code
    rule["currency_unit"] = currency_unit(rule["currency"])
    rule["rounding"] = DEFAULT_ROUNDING
    rule["default_rate"] = rule["rates"][0][0]
    return rule


def all_rules() -> list[dict]:
    return [resolve(k) for k in JURISDICTIONS]


def _pick_rate(rule: dict, rate=None) -> float:
    if rate is None:
        return float(rule["default_rate"])
    rate = float(rate)
    known = {float(r) for r, _ in rule["rates"]}
    if known and round(rate, 4) not in {round(k, 4) for k in known}:
        # 允许自定义（美国州税率、欧盟各国税率都必须能填），但要在结果里标明来源
        return rate
    return rate


def split_tax(jurisdiction: str, amount_minor: int, *, currency: str | None = None,
              rate: float | None = None, inclusive: bool | None = None,
              cross_border: bool = False, buyer_is_business: bool = False,
              buyer_tax_id: str = "", seller_tax_id: str = "") -> dict:
    """一次开票/报价的税额拆分。amount_minor 是**给定侧**的金额（含税或不含税由 inclusive 决定）。

    返回：net / tax / gross（都是最小单位整数）+ 汇率口径说明 + 合规提示。
    恒等式 net + tax == gross 永远成立（差额吸收进 tax，不会出现 1 分钱对不上）。
    """
    rule = resolve(jurisdiction)
    currency = (currency or rule["currency"]).upper()
    unit = currency_unit(currency)
    inclusive = rule["price_inclusive"] if inclusive is None else bool(inclusive)
    rate = _pick_rate(rule, rate)
    amount_minor = int(amount_minor)
    if amount_minor < 0:
        raise TaxError("negative_amount", "金额不能为负，红冲请走红字发票")
    hints: list[str] = []
    flags: list[str] = []

    # —— 跨境 / 反向征收 / 零税率 判定 ——
    if cross_border and buyer_is_business and rule["code"] in ("EU", "AE", "GB", "SG"):
        if not buyer_tax_id:
            raise TaxError("buyer_tax_id_required", "跨境 B2B 反向征收必须填买方税号")
        rate = 0.0
        flags.append("reverse_charge")
        hints.append("反向征收：发票注明 Reverse charge，由买方在其所在国申报缴纳")
    elif cross_border and rule["code"] in ("CN",):
        rate = 0.0
        flags.append("export_zero_rated")
        hints.append("出口零税率：按免抵退税办理，需留存报关单与收汇凭证")
    elif cross_border and rule["code"] == "US":
        flags.append("us_marketplace_or_nexus")
        hints.append("美国无跨境零税率概念：按买家州税率与 nexus/平台代收规则判定")

    # —— 价税分离 ——
    # 注意：amount_minor 已经是最小单位整数，所以这里的取整是「到 1 个最小单位」，
    # 不能再按币种小数位 quantize 一次（那会把 9380.53 分算成 9380.53 元，净额与税额加不回合计）。
    if inclusive:
        gross = _dec(amount_minor)
        if rate == 0:
            net, tax = gross, _dec(0)
        else:
            net = quantize(gross / (1 + _dec(rate)), 0)
            tax = gross - net
        gross = net + tax
    else:
        net = _dec(amount_minor)
        if rate == 0:
            tax = _dec(0)
        else:
            tax = quantize(net * _dec(rate), 0)
        gross = net + tax
    net_i, tax_i, gross_i = int(net), int(tax), int(gross)
    assert net_i + tax_i == gross_i, "价税分离必须自洽"

    # —— 合规提示 ——
    if rule["code"] == "CN" and rule["code"]:
        if rule["invoice_types"] and "专票" in "".join(rule["invoice_types"]) and not buyer_tax_id:
            hints.append("开增值税专用发票需填购买方纳税人识别号；给个人只能开普票")
        if amount_minor > (rule["max_invoice_minor"] or 10 ** 18):
            raise TaxError("invoice_limit_exceeded", "超过单张最高开票限额，请拆票")
        hints.append("中国为价内税：对外报价含税，票面必须做价税分离")
    if rule["code"] == "JP":
        hints.append("適格請求書需按税率分组列净额与税额，并写明 T 开头登记番号")
    if rule["code"] == "SA":
        hints.append("ZATCA 标准发票需 UUID + QR，并上报 Fatoora 平台")
    if rule["code"] == "US":
        hints.append("sales tax 由买家所在地税率决定，价外计征，注意 nexus 与平台代收")
    if unit == 0:
        hints.append(f"{currency} 无小数位，税额按单据合计取整到 1")

    return {
        "jurisdiction": rule["code"],
        "jurisdiction_name": rule["name"],
        "currency": currency,
        "currency_unit": unit,
        "tax_name": rule["tax_name"],
        "rate": rate,
        "price_inclusive": inclusive,
        "net_minor": net_i,
        "tax_minor": tax_i,
        "gross_minor": gross_i,
        "net": from_minor(net_i, currency),
        "tax": from_minor(tax_i, currency),
        "gross": from_minor(gross_i, currency),
        "rounding": rule["rounding"],
        "einvoice": rule["einvoice"],
        "invoice_fields": list(rule["invoice_fields"]),
        "flags": flags,
        "hints": hints,
        "notes": list(rule["notes"]),
        "seller_tax_id_seen": bool(seller_tax_id),
    }


def invoice_no_rule(jurisdiction: str) -> dict:
    """发票号规则：中国是「发票代码 8 位 + 号码 8 位」，国际是连续序发票号。"""
    code = (jurisdiction or "CN").upper()
    if code == "CN":
        return {"scheme": "cn_tax_invoice", "code_digits": 8, "number_digits": 8,
                "label": "发票代码 + 发票号码",
                "note": "数电票为 20 位号码；纸质票沿用 12 位代码/8 位号码，本机按 8+8 生成"}
    return {"scheme": "sequential", "prefix": "INV", "label": "连续序发票号",
            "note": "欧盟/英国要求发票号连续且不跳号，作废票也要留档"}
