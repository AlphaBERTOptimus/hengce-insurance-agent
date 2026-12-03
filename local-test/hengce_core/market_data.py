"""「数据」六项。没有可靠来源的一律不给数字：只返回入口、状态「尚未收录」和缺什么资料。

收录规则：每一项必须有可追溯的公开来源文件（附链接和取数日期）入库后，才在这里返回数字；本模块不生成、不估算任何数字。
"""
from __future__ import annotations

ITEMS = [
    {"key": "ranking", "name": "产品排行",
     "missing": "需要先定排行口径（如同条件 IRR、同保额保费），并有足够产品的现金价值表 / 费率表入库。目前只有少数产品有可用的现金价值表，不足以排行。"},
    {"key": "insurer_rating", "name": "保险公司评分",
     "missing": "需要监管公开的风险综合评级（偿付能力报告摘要中披露）或其他可公开引用的评级来源，按季度入库并附出处。目前未入库。"},
    {"key": "dividend_ratio", "name": "分红实现率",
     "missing": "需要各保险公司官网「公开信息披露」中逐年披露的分红险红利实现率文件，按产品、年度入库。目前未入库。"},
    {"key": "universal_rate", "name": "万能险结算利率",
     "missing": "需要各保险公司官网按月公布的万能账户结算利率公告，按账户、月份入库。目前未入库。"},
    {"key": "solvency", "name": "偿付能力",
     "missing": "需要各保险公司按季度披露的偿付能力报告摘要（核心 / 综合偿付能力充足率、风险综合评级），按季度入库。目前未入库。"},
    {"key": "regional_premium", "name": "地区保费",
     "missing": "需要分地区费率表（多见于医疗险）入库并能按地区、年龄、性别查表。目前已登记部分产品的官方费率表链接，但费率表内容未入库。"},
]
DISCLAIMER = "数据栏目只展示已入库、附出处的公开披露数据；尚未收录的项目不显示任何数字。仅供查询参考，不构成投保建议。"


def overview(rate_links: int, total: int) -> dict:
    items = []
    for it in ITEMS:
        d = {"key": it["key"], "name": it["name"], "status": "尚未收录", "records": [], "missing": it["missing"]}
        if it["key"] == "regional_premium":
            d["note"] = f"已登记官方费率表链接 {rate_links} / {total} 款（仅链接，内容未入库）。"
        items.append(d)
    return {"items": items, "disclaimer": DISCLAIMER}
