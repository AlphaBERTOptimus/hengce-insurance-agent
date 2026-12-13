"""本地开发用：把某个账号设为专业版 / 免费版（还没有接支付，开通专业版先用这个命令）。

python3 tools/set_plan.py --email a@b.c --plan pro [--months 1 | --years 1] [--db data/zhiquan.db]
"""
import argparse
import os
import sqlite3
from datetime import datetime, timedelta, timezone

from _common import ROOT

ap = argparse.ArgumentParser()
ap.add_argument("--email", required=True)
ap.add_argument("--plan", choices=("free", "pro"), required=True)
ap.add_argument("--months", type=int, default=0)
ap.add_argument("--years", type=int, default=0)
ap.add_argument("--db", default=os.environ.get("ZHIQUAN_DB") or os.environ.get("HENGCE_DB") or str(ROOT / "data" / "zhiquan.db"))
a = ap.parse_args()
until = None
if a.plan == "pro" and (a.months or a.years):
    until = (datetime.now(timezone(timedelta(hours=8))) + timedelta(days=30 * a.months + 365 * a.years)).isoformat(timespec="seconds")
c = sqlite3.connect(a.db)
n = c.execute("UPDATE users SET plan=?, plan_until=? WHERE email=?", (a.plan, until, a.email.strip().lower())).rowcount
c.commit()
print(f"{a.email}: plan={a.plan} until={until or '不限'}" if n else f"没有找到账号 {a.email}")
