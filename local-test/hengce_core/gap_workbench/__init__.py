"""家庭保险缺口工作台（演示验证版）。

数字只来自本包的确定性规则。不调用模型，不改既有单人测算。
"""

from .engine import calculate
from .model import (
    ASSUMPTION_VERSION,
    PAGE_BANNER,
    PAGE_PRIVACY,
    RULE_NOTES,
    RULE_VERSION,
    CaseError,
    apply_import,
    review_confirmation,
)

__all__ = [
    "ASSUMPTION_VERSION",
    "PAGE_BANNER",
    "PAGE_PRIVACY",
    "RULE_NOTES",
    "RULE_VERSION",
    "CaseError",
    "apply_import",
    "calculate",
    "review_confirmation",
]
