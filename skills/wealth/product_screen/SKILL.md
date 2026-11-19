---
name: wealth-product-screen
description: 按风险等级 R1–R5、期限、业绩比较基准、起投金额和开放或封闭筛选演示理财。
---

# 理财筛选

1. 只调用 `wealth_screen`。
2. 「R2 及以下」传 R1 和 R2。「期限不超过 180 天」把 `max_term_days` 设为 180。
3. 「业绩比较基准高于 3%」按基准下限，`min_benchmark` 设为 3。
4. 起投金额用元。1 万是 10000。
5. 开放式或封闭式写入 `open_type`。不要把基准说成保证收益。
