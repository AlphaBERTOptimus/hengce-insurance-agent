"""支持的保险公司 TAB 的产品标签：只标能从库内字段实算的，算不出的明示待核实。

口径（2026-12-21 实测库内信号）：
- 护理险：险种=护理，或产品名含「护理保险」→ 可实算。
- 高端医疗：产品名含「高端医疗」→ 可实算。
- 个人养老金保险：产品名含「专属商业养老保险」（个人养老金保险产品形态）→ 可实算；
  其余年金/养老产品是否纳入个人养老金，条款里没有统一标识，不猜、不标。
- 税优健康险：只标产品名明示「税优」的款（带码证据）；当前库内无一款，
  前端按款数隐藏该筛选入口，核实到带码产品入库后自动出现；
  绝不把普通医疗/护理险冒充税优。
- 可对接保险金信托：公司级事实，来自 insurance_trust 对照表首批 7 家（标来源与查证日期）；
  具体产品能否对接、门槛以保司与信托公司当期口径为准，产品级资格待核实。
"""
from __future__ import annotations

from . import insurance_trust as trustmod

TAG_TAX = "税优健康险"
TAG_PENSION = "个人养老金保险"
TAG_TRUST = "可对接保险金信托"
TAG_CARE = "护理险"
TAG_HIGH_MED = "高端医疗"

# 筛选入口顺序与口径说明（前端与 CSV 共用同一份，避免两处口径漂移）
TAG_FILTERS = (
    {"key": "tax", "label": TAG_TAX, "verified": True,
     "note": "只标名称明示税优的产品；普通医疗/护理险不标税优。"},
    {"key": "pension", "label": TAG_PENSION, "verified": True,
     "note": "只标产品名为专属商业养老保险的款；其余养老年金是否纳入个人养老金待核实，不猜。"},
    {"key": "trust", "label": TAG_TRUST, "verified": True,
     "note": "公司级对照（首批 7 家，标来源与查证日期）；具体产品能否对接与门槛以保司、信托公司当期口径为准。"},
    {"key": "care", "label": TAG_CARE, "verified": True,
     "note": "按险种为护理、或产品名含护理保险实算。"},
    {"key": "highmed", "label": TAG_HIGH_MED, "verified": True,
     "note": "按产品名含高端医疗实算。"},
)

# 对照表公司名 → 库内公司名（库内多为全称）
_TRUST_ALIASES = {
    "中信保诚人寿": "中信保诚人寿保险有限公司",
    "平安人寿": "平安人寿保险股份有限公司",
    "招商信诺人寿": "招商信诺人寿保险有限公司",
    "泰康人寿": "泰康人寿保险有限责任公司",
    "友邦人寿": "友邦人寿保险有限公司",
    "中国人寿": "中国人寿保险股份有限公司",
    "太保寿险": "太保寿险",
}


def trust_info(insurer: str) -> dict | None:
    """该公司在保险金信托对照表中的条目；不在首批 7 家返回 None（不编造）。"""
    for row in trustmod.comparison_table():
        if _TRUST_ALIASES.get(row["insurer"], row["insurer"]) == insurer:
            return {
                "trust_partner": row["trust_partner"],
                "threshold_text": row["threshold_text"],
                "threshold_verified": row["threshold_verified"],
                "source_url": row["source_url"],
                "source_name": row["source_name"],
                "checked_date": row["checked_date"],
            }
    return None


def product_tags(insurer: str, name: str, category: str) -> list[str]:
    """单款产品标签（可实算才标）。税优只认名称明示，无证据不返回。"""
    name = name or ""
    tags = []
    if "税优" in name:
        tags.append(TAG_TAX)
    if "专属商业养老保险" in name:
        tags.append(TAG_PENSION)
    if trust_info(insurer) is not None:
        tags.append(TAG_TRUST)
    if (category or "") == "护理" or "护理保险" in name:
        tags.append(TAG_CARE)
    if "高端医疗" in name:
        tags.append(TAG_HIGH_MED)
    return tags
