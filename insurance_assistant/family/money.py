"""Deterministic currency conversion for the Hong Kong demo.

1 USD = 7.8 HKD is an example reference rate, not a market quote.
Mainland plans stay in CNY and are never passed through this function.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

USD_HKD = Decimal("7.8")
FX_NOTE = "示例參考匯率：1 USD = 7.8 HKD。只用於演示換算，不是市場報價，亦非銀行牌價。"


def convert_amount(amount: int, source: str, target: str) -> int:
    value = int(amount)
    source = source.upper()
    target = target.upper()
    if source == target:
        return value
    if source == "HKD" and target == "USD":
        return int((Decimal(value) / USD_HKD).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if source == "USD" and target == "HKD":
        return int((Decimal(value) * USD_HKD).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    raise ValueError(f"不換算 {source} 到 {target}")
