"""Domain registry: three desks, one intent vocabulary."""

from __future__ import annotations

from ..paths import repo_root
from . import fund as fund_domain
from . import wealth as wealth_domain

DOMAINS = (
    {
        "id": "insurance",
        "name": "保险",
        "blurb": "重疾、医疗、寿险、意外、年金",
        "skills": ("product_insight", "product_screen", "sales_process"),
    },
    {
        "id": "fund",
        "name": "基金",
        "blurb": "收益、回撤、夏普、费率、申赎与适当性",
        "skills": ("product_insight", "product_screen", "sales_process"),
    },
    {
        "id": "wealth",
        "name": "理财",
        "blurb": "R1–R5、期限、业绩比较基准、资管新规",
        "skills": ("product_insight", "product_screen", "sales_process"),
    },
)


def get_domain(domain_id: str) -> dict:
    for item in DOMAINS:
        if item["id"] == domain_id:
            return item
    raise KeyError(domain_id)


def skill_dir(domain_id: str, intent: str) -> str:
    root = repo_root() / "skills"
    if domain_id == "insurance":
        return str(root / intent)
    return str(root / domain_id / intent)


def execute_domain(domain_id: str, intent: str, query: str) -> dict:
    if domain_id == "fund":
        trace = fund_domain.execute(intent, query)
    elif domain_id == "wealth":
        trace = wealth_domain.execute(intent, query)
    else:
        raise KeyError(domain_id)
    trace["ok"] = bool(trace["result"].get("ok", True))
    trace["domain"] = domain_id
    return trace
