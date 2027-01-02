"""订单、试用额度和数据库磁盘检查。不参与缺口计算。"""
from __future__ import annotations

import secrets
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

REPORT_PRICE = 39
REPORT_PACK_PRICE = 299
PRO_PRICE = 249
PRO_YEAR_PRICE = 1999
TRIAL_DAILY = 5
PRO_DAILY = 100
REPORT_QTY_MAX = 10
REMIND_DAYS = (7, 3, 0)

TRIAL_ENDED = "你的试用已经结束。开通专业版或单买一份报告，就能继续使用。"
TRIAL_DAILY_DONE = "今天的 10 次提问已经用完，明天零点恢复。想继续用，可以开通专业版，每天 100 次。"
ORDER_RECEIVED = "已收到你的订单，我们核对到账后会为你开通。"
PAYMENT_MISSING = "付款方式还没设置好，请先给我们留言，我们会把付款方式发给你。"
DISK_REMINDER = (
    "账号和订单还没有放在持久磁盘上。请设置 ZHIQUAN_DB 或 HENGCE_DB，"
    "并把这个文件放在已经挂载的磁盘目录里。否则网站重新启动后，这些记录可能会被清空。"
)

_SKIP_FS = {"tmpfs", "devtmpfs", "proc", "sysfs", "cgroup2", "overlay", "squashfs", "devpts", "mqueue", "bpf"}


def add_months(moment: datetime, months: int = 1) -> datetime:
    """加整月，并落到目标月里存在的同一天。"""
    month_index = moment.month - 1 + months
    year = moment.year + month_index // 12
    month = month_index % 12 + 1
    if month == 12:
        following = datetime(year + 1, 1, 1)
    else:
        following = datetime(year, month + 1, 1)
    last_day = (following - timedelta(days=1)).day
    day = min(moment.day, last_day)
    return moment.replace(year=year, month=month, day=day)


def order_number(moment: datetime) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    tail = "".join(secrets.choice(alphabet) for _ in range(4))
    return "ZQ" + moment.strftime("%Y%m%d") + tail


def order_amount(kind: str, quantity: int) -> int | None:
    if kind == "report" and quantity == 10:
        return REPORT_PACK_PRICE
    if kind == "report" and 1 <= quantity < 10:
        return REPORT_PRICE * quantity
    if kind == "pro" and quantity == 1:
        return PRO_PRICE
    if kind == "pro" and quantity == 12:
        return PRO_YEAR_PRICE
    return None


def reminder_days(until: datetime, today) -> int | None:
    days = (until.date() - today).days
    if days in REMIND_DAYS:
        return days
    return None


def reminder_text(days: int, until_label: str) -> str:
    if days == 0:
        return f"专业版在今天到期（{until_label}）。想继续用，可以现在续费，核对到账后会再延一个月。"
    return (
        f"专业版还有 {days} 天到期（{until_label}）。"
        "想继续用，可以现在续费，核对到账后会从当前到期日再延一个月。"
    )


def path_on_persistent_disk(db_path: str) -> bool:
    """数据库文件是否位于根目录以外的已挂载磁盘上。"""
    try:
        text = Path("/proc/mounts").read_text(encoding="utf-8")
    except OSError:
        return False
    mounts: list[str] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        target, fstype = parts[1], parts[2]
        if target == "/" or fstype in _SKIP_FS:
            continue
        mounts.append(target.rstrip("/") or "/")
    resolved = str(Path(db_path).resolve())
    for target in sorted(mounts, key=len, reverse=True):
        if resolved == target or resolved.startswith(target + "/"):
            return True
    return False


def disk_reminder(db_path: str, env_set: bool) -> str:
    if env_set and path_on_persistent_disk(db_path):
        return ""
    return DISK_REMINDER


def backup_database(db_path: str, day: str, env_set: bool) -> bool:
    """有持久磁盘时按天留一份，只保留最近 7 份。没有磁盘时什么都不做。"""
    if disk_reminder(db_path, env_set):
        return False
    folder = Path(db_path).resolve().parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"zhiquan-{day}.db"
    if not dest.exists():
        source = sqlite3.connect(db_path)
        try:
            target = sqlite3.connect(dest)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()
    copies = sorted(folder.glob("zhiquan-*.db"))
    for old in copies[:-7]:
        old.unlink(missing_ok=True)
    return True
