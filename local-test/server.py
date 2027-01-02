"""条款查询与家庭缺口的本地开发版（只用 Python 标准库）。

与测试站的区别：产品目录和正文知识库改为自建 SQLite 库 kb/catalog.db（hengce_core/catalog.py），
免费版与专业版都检索全市场全部已入库产品（86 家/3,545 款，完整结果不阉割）；付费墙只在报告份数、贴牌与专业功能。


启动：python server.py      本机没有 PORT 时打开 http://127.0.0.1:8765
配置：config.local.ini（管理员邮箱、可选的模型密钥），或同名环境变量。
Render 注入 PORT 时监听 0.0.0.0 和该端口；本机开发不设 PORT，仍只监听 127.0.0.1。
"""
from __future__ import annotations

import base64
import configparser
import csv
import hashlib
import hmac
import html
import io
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from hengce_core import billing as billmod  # noqa: E402
from hengce_core import catalog as catmod  # noqa: E402
from hengce_core import gap as gapmod  # noqa: E402
from hengce_core import google_auth as googlemod  # noqa: E402
from hengce_core.gap_workbench.brand import apply_brand, brand  # noqa: E402
from hengce_core import orgs as orgmod  # noqa: E402
from hengce_core.gap_workbench.api import (  # noqa: E402
    calculate_payload as gap_calculate,
    compare_payload as gap_compare,
    pdf_payload as gap_pdf,
    rules_payload as gap_rules,
    validate_payload as gap_validate,
)
from hengce_core.gap_workbench.model import ASSUMPTION_VERSION, RULE_VERSION, CaseError as GapCaseError  # noqa: E402
from hengce_core.gap_workbench.pdf import PdfUnavailable  # noqa: E402
from hengce_core import benefit as benmod  # noqa: E402
from hengce_core import compare_summary as summod  # noqa: E402
from hengce_core import consumer_review as reviewmod  # noqa: E402
from hengce_core import product_report as reportmod  # noqa: E402
from hengce_core import product_status as statusmod  # noqa: E402
from hengce_core import sales_script as salesmod  # noqa: E402
from hengce_core import insurance_trust as trustmod  # noqa: E402
from hengce_core import product_tags as tagmod  # noqa: E402
from hengce_core import tax_benefit as taxmod  # noqa: E402
from hengce_core import policy_organize as policymod  # noqa: E402
from hengce_core import market_data as datamod  # noqa: E402
from hengce_core import workbench as wb  # noqa: E402
from hengce_core import captcha as capmod  # noqa: E402
from hengce_core import mailer as mailmod  # noqa: E402
from hengce_core import gap_contact as gapmsg  # noqa: E402
from hengce_core import store as storemod  # noqa: E402
from hengce_core.citations import review_citations  # noqa: E402
from hengce_core.rag import KnowledgeIndex, asked_fields, question_type  # noqa: E402

CST = timezone(timedelta(hours=8))  # 北京时间（固定偏移，Windows 无需 tzdata）
TRIAL_DAYS = 7  # 仅保留旧字段兼容，不再作为试用门控
FREE_DAILY = 5
PRO_DAILY = 100
PRO_REPORT_MONTHLY_LIMIT = 60
PLANS = {
    "free": {"label": "免费体验", "daily": FREE_DAILY},
    "basic": {"label": "基础版（已停售）", "daily": FREE_DAILY},
    "pro": {"label": "专业版", "daily": PRO_DAILY},
}
PLAN_OFFER = ("免费体验每天可问条款 5 次（全市场 86 家/3,545 款），注册送 1 份报告额度，可先看产品详情/对比报告完整示例；"
              "报告版 ¥39/份、10 份包 ¥299（12 个月有效），含家庭缺口、产品详情与产品对比报告；"
              "专业版月付 ¥249/月（主推，报告不限份，公平使用 60 份/月），年付优惠 ¥1,999/年（约 ¥167/月），另含话术库、保险金信托、税优双额度测算与保单整理/年检；"
              "机构版 3–9 人 ¥399/人/月、10–29 人 ¥349/人/月、30 人起 ¥299/人/月，年付预付。"
              "在线支付尚未开通，不会自动扣款，付款后由管理员手动开通。")
UPGRADE_HINT = "升级专业版月付 ¥249/月（年付优惠 ¥1,999/年，约 ¥167/月）可报告不限份、问答次数更多，并用话术库、保险金信托、税优测算和保单整理/年检；或先买 10 份报告包 ¥299。"
CONTACT_PATH = "/library#contact"
CONTACT_LABEL = "回复邮件或联系我们开通"
SESSION_DAYS = 14
QUESTION_MAX = 500
POLICY_VERSION = "2026-12-03"
LOGIN_WINDOW = 15 * 60
LOGIN_EMAIL_MAX = 5
LOGIN_IP_MAX = 30
SIGNUP_WINDOW = 24 * 3600
SIGNUP_MAX = 5
BOOK_WINDOW = 3600
BOOK_MAX = 10
GAP_ASK_WINDOW = 86400
CAPTCHA_WINDOW = 10 * 60
FORGOT_WINDOW = 15 * 60
REGISTER_ATTEMPT_WINDOW = 3600
_book_hits: dict[str, list[float]] = {}
_gap_ask_ip: dict[str, list[float]] = {}
_gap_ask_vid: dict[str, list[float]] = {}
_rate_hits: dict[str, list[float]] = {}
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'self'; form-action 'self'; "
       "frame-ancestors 'none'")
DISPOSABLE_DOMAINS = {
    "mailinator.com", "guerrillamail.com", "guerrillamail.info", "guerrillamailblock.com", "sharklasers.com",
    "grr.la", "10minutemail.com", "tempmail.com", "temp-mail.org", "yopmail.com", "trashmail.com", "trashmail.de",
    "dispostable.com", "fakeinbox.com", "getnada.com", "maildrop.cc", "throwaway.email", "mohmal.com",
    "emailondeck.com", "mintemail.com", "mailnesia.com", "tempail.com", "inboxkitten.com", "spam4.me",
}
BAD_TLDS = {"invalid", "localhost", "test", "example"}
REGISTER_MSG = "请直接登录。新邮箱会完成注册；如果这个邮箱以前用过，请登录或使用找回密码。页面不会说明这个邮箱是否已经注册。"
VERIFY_MSG = "如果这是新邮箱，验证邮件会发到该邮箱。验证完成前不能登录。页面不会说明这个邮箱是否已经注册，也不会在未配置发信时声称已经验证。"
FORGOT_MAIL_MSG = "如果这个邮箱已注册，重置链接会发到该邮箱，24 小时内有效、用过即失效。页面不会显示链接。如果没有收到邮件，可以通过条款页的预约方式联系管理员。"
FORGOT_NO_MAIL_MSG = "请留言告诉我们你的注册邮箱，管理员会给你发一条重置链接，24 小时内有效。"
_login_fails: dict[str, list[float]] = {}
_login_guard = threading.Lock()

# 待确认的产品反问：模糊匹配问“你问的是《X》吗”后，用户回“是”即按 X 精确算。
# 单进程内存态，10 分钟过期；用户问新问题或确认后清除。
_pending_clarify: dict[int, tuple[str, str, float]] = {}
_clarify_guard = threading.Lock()
_CLARIFY_TTL = 600.0
_CONFIRM_WORDS = {"是", "是的", "对", "对的", "没错", "就是", "就是这款", "就是这个",
                  "是这个", "确认", "好", "可以", "嗯", "是的，就是这款", "是的，就是这个"}

# ---------------------------------------------------------------- config

def resolve_model_name(env_get, ini_value: str, default: str = "glm-5.3-flash") -> str:
    """同时接受 LLM_MODEL 和 OPENAI_MODEL。前者优先，都没有时用配置文件。"""
    chosen = (env_get("LLM_MODEL") or env_get("OPENAI_MODEL") or ini_value or default)
    return str(chosen).strip() or default


def load_config() -> dict:
    cp = configparser.ConfigParser()
    cp.read(ROOT / "config.local.ini", encoding="utf-8")

    def get(section, key, env, default=""):
        return (storemod.environ_value(env) or cp.get(section, key, fallback=default) or default).strip()

    admins = get("admin", "emails", "HENGCE_ADMIN_EMAILS")
    pro_emails = get("admin", "pro_emails", "HENGCE_PRO_EMAILS")
    ini_db = cp.get("server", "db", fallback="").strip()
    llm_key = get("llm", "api_key", "ZHIPU_API_KEY") or os.environ.get("OPENAI_API_KEY", "").strip()
    base = get("llm", "base_url", "LLM_BASE_URL", "https://open.bigmodel.cn/api/paas/v4")
    if not os.environ.get("ZHIPU_API_KEY") and not cp.get("llm", "api_key", fallback="") and os.environ.get("OPENAI_API_KEY"):
        base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
    return {
        "admins": {e.strip().lower() for e in re.split(r"[,;\s]+", admins) if e.strip()},
        "pro_emails": {e.strip().lower() for e in re.split(r"[,;\s]+", pro_emails) if e.strip()},
        "llm_key": "" if get("llm", "enabled", "HENGCE_LLM", "on").lower() in ("off", "0", "false", "no") else llm_key,
        "llm_base": base.rstrip("/"),
        "llm_model": resolve_model_name(
            os.environ.get,
            cp.get("llm", "model", fallback=""),
        ),
        # Render 注入 PORT。有 PORT 时监听 0.0.0.0:$PORT；本机不设 PORT 时仍用 HENGCE_PORT，只听 127.0.0.1。
        "port": int((os.environ.get("PORT") or "").strip() or get("server", "port", "HENGCE_PORT", "8765")),
        "host": (storemod.environ_value("HENGCE_HOST") or ("0.0.0.0" if (os.environ.get("PORT") or "").strip() else "127.0.0.1")).strip(),
        "db": storemod.resolve_sqlite_path(str(ROOT / "data" / "zhiquan.db"), ini_db),
        "catalog": get("server", "catalog", "HENGCE_CATALOG", str(ROOT / "kb" / "catalog.db")),
    }


CFG = load_config()
CFG["secret"] = storemod.resolve_secret(CFG["db"])
capmod.configure(CFG["secret"])
WEB = ROOT / "web"


class Catalog:
    """目录库 + 检索索引。入库命令改动目录后（meta.version 变化），下一次请求自动重新加载。"""

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._ver = None
        self._conn = catmod.connect(path)  # 只在 self._lock 内使用
        try:  # 下架监控：状态枚举运行时迁移+基线回填+清单源登记（幂等，不改分片）
            statusmod.ensure_status_schema(self._conn)
            statusmod.backfill(self._conn)
            statusmod.seed_sources(self._conn)
            self._conn.commit()
        except Exception:
            pass
        self.reload()

    def reload(self):
        with self._lock:
            ver = catmod.version(self._conn)
            if ver == self._ver:
                return
            self.index = KnowledgeIndex.from_catalog(self._conn)
            self.rows = {r["product_id"]: dict(r) for r in self._conn.execute("SELECT * FROM products ORDER BY product_id")}
            self.by_name = {r["product_name"]: r for r in self.rows.values()}
            self.ids = {plan: catmod.allowed_ids(self._conn, plan) for plan in ("free", "pro")}
            self.stats = catmod.stats(self._conn)
            self._ver = ver

    def allowed_names(self, plan: str) -> set[str]:
        self.reload()
        key = "pro" if plan == "pro" else "free"  # 两档同查全市场全部已入库，付费墙只在报告份数/贴牌/专业功能
        return {self.rows[i]["product_name"] for i in self.ids[key]}

    def fields(self, pid: str) -> list:
        with self._lock:
            return [dict(r) for r in self._conn.execute(
                "SELECT doctype, section, body, field FROM passages WHERE product_id=? AND is_field=1 ORDER BY id", (pid,))]

    def supported_iter(self, insurer: str = ""):
        """支持的保险公司：已入库非测试产品按公司分组，逐家流式产出，数字随库自动生成，不写死。

        先查每家款数（几十行）定顺序，再逐家查产品，不把全部分组一次性攒进内存。
        """
        self.reload()
        with self._lock:
            counts = self._conn.execute(
                "SELECT insurer, COUNT(*) FROM products WHERE kb_status='已入库' AND is_test=0 "
                + ("AND insurer=? " if insurer else "")
                + "GROUP BY insurer ORDER BY COUNT(*) DESC, insurer",
                (insurer,) if insurer else ()).fetchall()
        for name, count in counts:
            with self._lock:  # 只在取数时持锁，流式写出时不挡其他请求
                items = [{
                    "name": r["product_name"], "category": r["category"] or "",
                    "sales_status": r["sales_status"] or "",
                    "clause_url": r["clause_url"] or "",
                    "manual_url": r["manual_url"] or "",
                    "updated_at": r["updated_at"] or "",
                    "tags": tagmod.product_tags(name, r["product_name"], r["category"] or ""),
                } for r in self._conn.execute(
                    "SELECT product_name, category, sales_status, clause_url, manual_url, updated_at "
                    "FROM products WHERE kb_status='已入库' AND is_test=0 AND insurer=? "
                    "ORDER BY category, product_name", (name,))]
            yield {"insurer": name, "product_count": count, "products": items,
                   "trust": tagmod.trust_info(name)}

    def supported(self) -> list[dict]:
        return list(self.supported_iter())

    def supported_counts(self) -> tuple[int, int]:
        """(已入库公司数, 已入库产品数)，与 supported_iter 同口径。"""
        self.reload()
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(DISTINCT insurer), COUNT(*) FROM products "
                "WHERE kb_status='已入库' AND is_test=0").fetchone()
        return row[0], row[1]


CAT = Catalog(CFG["catalog"])

MISSING_NOTE = "要点文件未提取到，以条款原文为准"
BENEFIT_SUPPLEMENT = "数据补充中。没有可展示的年度现金价值表（已入库说明书的利益演示列错位，或现金价值数字无法逐项对上正文），不显示利益数字。"
# 收益演算意图规格（2026-12-31）：产品无公开现金价值表时直说算不了，不编造、
# 不假设收益率、不用同类产品代替。
NO_CASH_VALUE_TABLE = "该产品无公开现金价值表，算不了。"


def _drop_contained(items):
    """同一位置只保留最长的产品名命中：短名是长名的子串时不算独立命中
    （如「重大疾病保险」藏在「中英人寿爱守护C款重大疾病保险」里）。
    items 为 (pos, -len(name), span, row)，已按出现位置排好序。"""
    kept = []
    for pos, neglen, span, m in items:
        if any(kpos <= pos and pos + span <= kpos + kspan
               for kpos, _n, kspan, _k in kept):
            continue
        kept.append((pos, neglen, span, m))
    return [m for _p, _n, _s, m in kept]


def _published_benefit() -> dict:
    """只保留现金价值每一格都能在已入库说明书正文里对上的产品。对不上的不进入演示。"""
    docs = benmod.load()
    kept = {}
    for pid, doc in docs.items():
        path = ROOT / "kb" / "md" / f"{pid}-manual.md"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if benmod.publishable(doc, text):
            kept[pid] = doc
    return kept


BENEFIT = _published_benefit()
PRO_ONLY_MSG = "这是专业版功能。" + "升级专业版月付 ¥249/月（年付优惠 ¥1,999/年）可报告不限份、问答次数更多、问卷二维码和一句话出报告。"


def field_groups(pid: str, m) -> dict:
    """某款产品已入库的「责任免除」「给付比例」要点，每条附出处和官方链接。"""
    groups = {"责任免除": [], "给付比例": []}
    for r in CAT.fields(pid):
        if r["field"] in groups:
            url = m["manual_url"] if r["doctype"] == "产品说明书" else m["clause_url"]
            groups[r["field"]].append({"doctype": r["doctype"], "section": r["section"], "text": r["body"],
                                       "source": f"{m['insurer']}《{m['product_name']}》{r['doctype']}", "url": url})
    return groups

# ---------------------------------------------------------------- db

_local = threading.local()
_write_lock = threading.Lock()


def db() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        Path(CFG["db"]).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(CFG["db"], timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        _local.conn = conn
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, pw_salt TEXT NOT NULL, pw_hash TEXT NOT NULL,
  method TEXT NOT NULL DEFAULT 'email', plan TEXT NOT NULL DEFAULT 'free', plan_until TEXT,
  created_at TEXT NOT NULL, trial_ends TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL, ts TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS usage_day ON usage(user_id, day);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, day TEXT NOT NULL, visitor TEXT, user_id INTEGER,
  kind TEXT NOT NULL, name TEXT NOT NULL, detail TEXT);
CREATE INDEX IF NOT EXISTS events_day ON events(day);
CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY, user_id INTEGER, amount_cny INTEGER NOT NULL, period TEXT, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pro_applications(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, period TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL, handled_at TEXT, handled_by INTEGER,
  plan TEXT NOT NULL DEFAULT 'pro');
CREATE TABLE IF NOT EXISTS password_resets(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, email TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
  token_hash TEXT, expires TEXT, created_at TEXT NOT NULL, used_at TEXT);
CREATE TABLE IF NOT EXISTS bookings(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, name TEXT NOT NULL, contact TEXT NOT NULL,
  topics TEXT NOT NULL, note TEXT NOT NULL, visitor TEXT);
CREATE TABLE IF NOT EXISTS gap_messages(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, name TEXT NOT NULL, email TEXT NOT NULL,
  phone TEXT NOT NULL, body TEXT NOT NULL, org_type TEXT NOT NULL, visitor TEXT, ip TEXT);
CREATE TABLE IF NOT EXISTS signup_log(
  id INTEGER PRIMARY KEY, ip TEXT NOT NULL, visitor TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS email_verifications(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, token_hash TEXT, expires TEXT,
  created_at TEXT NOT NULL, used_at TEXT);
CREATE TABLE IF NOT EXISTS trial_notices(
  user_id INTEGER NOT NULL, notice_key TEXT NOT NULL, channel TEXT NOT NULL, created_at TEXT NOT NULL,
  PRIMARY KEY (user_id, notice_key, channel));
CREATE TABLE IF NOT EXISTS report_credits(
  user_id INTEGER PRIMARY KEY, credits INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS report_credit_batches(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, credits INTEGER NOT NULL DEFAULT 0,
  expires_at TEXT, source TEXT NOT NULL DEFAULT 'admin', created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS report_credit_batches_user ON report_credit_batches(user_id, expires_at);
CREATE TABLE IF NOT EXISTS report_log(
  user_id INTEGER NOT NULL, input_hash TEXT NOT NULL, ts TEXT NOT NULL,
  PRIMARY KEY (user_id, input_hash));
CREATE TABLE IF NOT EXISTS nl_usage(
  user_id INTEGER NOT NULL, day TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, day));
CREATE TABLE IF NOT EXISTS product_picks(
  user_id INTEGER NOT NULL, member_id TEXT NOT NULL, kind TEXT NOT NULL,
  mode TEXT NOT NULL, product_id TEXT NOT NULL DEFAULT '',
  product_name TEXT NOT NULL DEFAULT '', insurer TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (user_id, member_id, kind));
CREATE TABLE IF NOT EXISTS client_sheets(
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
  submitted_at TEXT, answers TEXT);
CREATE INDEX IF NOT EXISTS client_sheets_user ON client_sheets(user_id);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, order_no TEXT UNIQUE NOT NULL,
  kind TEXT NOT NULL, quantity INTEGER NOT NULL, amount_cny INTEGER NOT NULL,
  pay_status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL,
  paid_at TEXT, paid_by INTEGER, pay_method TEXT, paid_amount INTEGER);
CREATE TABLE IF NOT EXISTS payment_settings(
  id INTEGER PRIMARY KEY CHECK (id = 1), instructions TEXT NOT NULL DEFAULT '',
  image_ext TEXT NOT NULL DEFAULT '', updated_at TEXT);
CREATE TABLE IF NOT EXISTS expiry_notices(
  user_id INTEGER NOT NULL, notice_key TEXT NOT NULL, channel TEXT NOT NULL, created_at TEXT NOT NULL,
  PRIMARY KEY (user_id, notice_key, channel));
""" + wb.SCHEMA


def _accepted_brand(raw) -> dict | None:
    """有权限时才采用。坏标志忽略，不让导出失败，也不把标志存进数据库。"""
    if not isinstance(raw, dict):
        return None
    firm = raw.get("firm") if isinstance(raw.get("firm"), str) else ""
    firm = firm.strip()[:30]
    logo = None
    text = raw.get("logo")
    if isinstance(text, str) and ";base64," in text:
        header, encoded = text.split(";base64,", 1)
        if header in ("data:image/png", "data:image/jpeg"):
            try:
                blob = base64.b64decode(encoded, validate=True)
            except Exception:
                blob = b""
            if blob and len(blob) <= 120 * 1024 and (blob.startswith(b"\x89PNG\r\n\x1a\n") or blob.startswith(b"\xff\xd8")):
                logo = blob
    if not firm and logo is None:
        return None
    return {"firm": firm, "logo": logo}


def _name_only_brand(pack: dict | None) -> dict | None:
    """旧口径保留函数：贴牌仅专业版（公司名称+logo）/机构版（统一品牌）。"""
    if not pack:
        return pack
    return {**pack, "logo": None}


def now() -> datetime:
    return datetime.now(CST)


def today() -> str:
    return now().strftime("%Y-%m-%d")


def hash_pw(password: str, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 240_000)
    return salt.hex(), digest.hex()


def credit_balance(conn, user_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(credits),0) FROM report_credit_batches WHERE user_id=? AND credits>0 "
        "AND (expires_at IS NULL OR expires_at>=?)",
        (user_id, now().isoformat(timespec="seconds"))).fetchone()
    return int(row[0] or 0)


def _sync_credit_cache(conn, user_id: int) -> int:
    bal = credit_balance(conn, user_id)
    conn.execute("INSERT INTO report_credits(user_id, credits) VALUES(?,?) "
                 "ON CONFLICT(user_id) DO UPDATE SET credits=excluded.credits", (user_id, bal))
    return bal


def add_report_credits(conn, user_id: int, delta: int, expires_at: str | None = None,
                       source: str = "admin") -> int:
    """报告额度按批次记账：正数新增批次（可带有效期），负数按最早到期先扣。"""
    if delta > 0:
        conn.execute(
            "INSERT INTO report_credit_batches(user_id,credits,expires_at,source,created_at) VALUES(?,?,?,?,?)",
            (user_id, delta, expires_at, source, now().isoformat(timespec="seconds")))
    elif delta < 0:
        left = -delta
        rows = conn.execute(
            "SELECT id, credits FROM report_credit_batches WHERE user_id=? AND credits>0 "
            "AND (expires_at IS NULL OR expires_at>=?) "
            "ORDER BY (expires_at IS NULL), expires_at, id",
            (user_id, now().isoformat(timespec="seconds"))).fetchall()
        for r in rows:
            if left <= 0:
                break
            take = min(left, int(r["credits"]))
            conn.execute("UPDATE report_credit_batches SET credits=credits-? WHERE id=?", (take, r["id"]))
            left -= take
    return _sync_credit_cache(conn, user_id)


def next_credit_source(conn, user_id: int) -> str | None:
    row = conn.execute(
        "SELECT source FROM report_credit_batches WHERE user_id=? AND credits>0 "
        "AND (expires_at IS NULL OR expires_at>=?) "
        "ORDER BY (expires_at IS NULL), expires_at, id LIMIT 1",
        (user_id, now().isoformat(timespec="seconds"))).fetchone()
    return row["source"] if row else None


def event(visitor, user_id, kind, name, detail=""):
    db().execute("INSERT INTO events(ts,day,visitor,user_id,kind,name,detail) VALUES(?,?,?,?,?,?,?)",
                 (now().isoformat(timespec="seconds"), today(), visitor, user_id, kind, name, detail[:120]))


def app_login_next(path: str) -> str:
    """未登录访问 /app 时，把示例问题 q / 一句话 ask 放进登录后的回跳地址。"""
    query = parse_qs(urlparse(path).query)
    for key in ("ask", "q"):
        raw = (query.get(key) or [""])[0]
        raw = raw.replace("\r", " ").replace("\n", " ").strip()
        if raw and len(raw) <= 500:
            return f"/app?{key}=" + quote(raw, safe="")
    return "/app"


def password_error(pw: str) -> str | None:
    if len(pw) < 8:
        return "密码至少 8 位。"
    if len(pw) > 128:
        return "密码不能超过 128 位。"
    return None


def email_problem(email: str) -> str | None:
    if not re.fullmatch(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.-]{1,255}", email):
        return "请输入有效的邮箱地址。"
    if ".." in email or email.startswith(".") or ".@" in email or email.endswith("."):
        return "请输入有效的邮箱地址。"
    domain = email.split("@", 1)[1].lower()
    labels = domain.split(".")
    if len(labels) < 2 or any(not lab or len(lab) < 2 or len(lab) > 63 or lab.startswith("-") or lab.endswith("-") for lab in labels):
        return "请输入有效的邮箱地址。"
    tld = labels[-1]
    if not re.fullmatch(r"[A-Za-z]{2,24}", tld) or tld in BAD_TLDS:
        return "请输入有效的邮箱地址。"
    if domain in DISPOSABLE_DOMAINS or any(domain.endswith("." + item) for item in DISPOSABLE_DOMAINS):
        return "请使用常用邮箱，不要使用一次性邮箱。"
    return None


def _recent(key: str, nowt: float, window: float) -> list[float]:
    arr = [t for t in _login_fails.get(key, []) if nowt - t < window]
    _login_fails[key] = arr
    return arr


def login_locked(email: str, ip: str) -> bool:
    nowt = time.monotonic()
    with _login_guard:
        return (len(_recent("e:" + email, nowt, LOGIN_WINDOW)) >= LOGIN_EMAIL_MAX
                or len(_recent("ip:" + ip, nowt, LOGIN_WINDOW)) >= LOGIN_IP_MAX)


def login_fail(email: str, ip: str) -> None:
    nowt = time.monotonic()
    with _login_guard:
        _login_fails.setdefault("e:" + email, []).append(nowt)
        _login_fails.setdefault("ip:" + ip, []).append(nowt)


def login_clear(email: str) -> None:
    with _login_guard:
        _login_fails.pop("e:" + email, None)


def _positive_int(env: str, default: int) -> int:
    raw = storemod.environ_value(env)
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return default


def rate_limited(key: str, limit: int, window: float) -> bool:
    """单进程滑动窗口。超限返回 True，并且这次不记入窗口，避免把锁定时间越推越后。"""
    nowt = time.monotonic()
    with _login_guard:
        arr = [t for t in _rate_hits.get(key, []) if nowt - t < window]
        if len(arr) >= limit:
            _rate_hits[key] = arr
            return True
        arr.append(nowt)
        _rate_hits[key] = arr
        return False


def _is_confirmation(text: str) -> bool:
    """短确认回复，如“是”“就是这款”。"""
    return len(text.strip()) <= 8 and text.strip() in _CONFIRM_WORDS


def sign_session(user_id: int, epoch: int, exp: int) -> str:
    """登录 cookie。签名覆盖用户、口令代数和到期时间，不把口令放进 cookie。"""
    body = f"{int(user_id)}.{int(epoch)}.{int(exp)}"
    sig = hmac.new(CFG["secret"].encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def read_session(token: str) -> tuple[int, int, int] | None:
    parts = (token or "").split(".")
    if len(parts) != 4:
        return None
    uid, epoch, exp, sig = parts
    if not uid.isdigit() or not epoch.isdigit() or not exp.isdigit():
        return None
    if not re.fullmatch(r"[0-9a-f]{64}", sig):
        return None
    body = f"{uid}.{epoch}.{exp}"
    expect = hmac.new(CFG["secret"].encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expect, sig):
        return None
    exp_i = int(exp)
    now_i = int(time.time())
    if exp_i < now_i or exp_i > now_i + SESSION_DAYS * 86400 + 120:
        return None
    return int(uid), int(epoch), exp_i


def looks_offtopic(question: str, hits) -> bool:
    """没有检索到条款段落时，区分寒暄/无关问题和问了保险但没有段落。两种都不计次。"""
    if hits:
        return False
    q = question.strip()
    if re.fullmatch(r"(你好|您好|嗨|哈喽|hi|hello|在吗|谢谢|早上好|晚上好|早安|晚安)[!！。.~～\s]*", q, re.I):
        return True
    terms = ("保险", "条款", "等待期", "免责", "责任免除", "理赔", "保额", "保费", "重疾", "医疗", "寿险",
             "年金", "意外", "退保", "犹豫", "豁免", "现金价值", "给付", "投保", "告知", "免赔", "保单", "险种", "保障")
    if any(term in q for term in terms):
        return False
    return not any(name and name in q for name in CAT.by_name)


def ensure_schema() -> None:
    db().executescript(SCHEMA)
    db().executescript(orgmod.SCHEMA)
    orgmod.migrate(db())
    cols = {row[1] for row in db().execute("PRAGMA table_info(users)")}
    if "consent_at" not in cols:
        db().execute("ALTER TABLE users ADD COLUMN consent_at TEXT")
    if "consent_version" not in cols:
        db().execute("ALTER TABLE users ADD COLUMN consent_version TEXT")
    if "session_epoch" not in cols:
        db().execute("ALTER TABLE users ADD COLUMN session_epoch INTEGER NOT NULL DEFAULT 0")
        if "email_verified" not in cols:
            db().execute("ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 1")
    acols = {row[1] for row in db().execute("PRAGMA table_info(pro_applications)")}
    if acols and "plan" not in acols:
        db().execute("ALTER TABLE pro_applications ADD COLUMN plan TEXT NOT NULL DEFAULT 'pro'")
    # 旧版 report_credits 单表额度迁成无有效期批次，只迁一次
    for r in db().execute("SELECT user_id, credits FROM report_credits WHERE credits>0").fetchall():
        has = db().execute("SELECT 1 FROM report_credit_batches WHERE user_id=?", (r["user_id"],)).fetchone()
        if not has:
            db().execute(
                "INSERT INTO report_credit_batches(user_id,credits,expires_at,source,created_at) VALUES(?,?,NULL,'legacy',?)",
                (r["user_id"], int(r["credits"]), now().isoformat(timespec="seconds")))
    bcols = {row[1] for row in db().execute("PRAGMA table_info(bookings)")}
    if "ip" not in bcols:
        db().execute("ALTER TABLE bookings ADD COLUMN ip TEXT")
    # 留资联系方式三渠道（手机/微信/邮箱）与偏好渠道，旧数据列保留兼容
    for table, cols in (("gap_messages", ("wechat", "preferred")),
                        ("bookings", ("phone", "wechat", "email", "preferred")),
                        ("pro_applications", ("phone", "wechat", "preferred")),
                        ("users", ("contact_phone", "contact_wechat"))):
        have = {row[1] for row in db().execute(f"PRAGMA table_info({table})")}
        for col in cols:
            if have and col not in have:
                db().execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")


def signup_blocked(ip: str, visitor: str) -> bool:
    since = (now() - timedelta(seconds=SIGNUP_WINDOW)).isoformat(timespec="seconds")
    c = db()
    by_ip = c.execute("SELECT COUNT(*) FROM signup_log WHERE ip=? AND ts>=?", (ip, since)).fetchone()[0]
    by_vid = 0
    if visitor:
        by_vid = c.execute("SELECT COUNT(*) FROM signup_log WHERE visitor=? AND ts>=?", (visitor, since)).fetchone()[0]
    return by_ip >= SIGNUP_MAX or by_vid >= SIGNUP_MAX


def book_limited(ip: str) -> bool:
    nowt = time.monotonic()
    with _login_guard:
        arr = [t for t in _book_hits.get(ip, []) if nowt - t < BOOK_WINDOW]
        _book_hits[ip] = arr
        return len(arr) >= BOOK_MAX


def book_mark(ip: str) -> None:
    with _login_guard:
        _book_hits.setdefault(ip, []).append(time.monotonic())


def gap_ask_block(ip: str, visitor: str) -> str | None:
    """匿名问答的日限额和会话限额。不写入登录用户的 usage 表。"""
    nowt = time.monotonic()
    with _login_guard:
        ips = [t for t in _gap_ask_ip.get(ip, []) if nowt - t < GAP_ASK_WINDOW]
        vids = [t for t in _gap_ask_vid.get(visitor, []) if nowt - t < GAP_ASK_WINDOW]
        _gap_ask_ip[ip] = ips
        _gap_ask_vid[visitor] = vids
        if len(ips) >= gapmsg.ASK_DAY_MAX:
            return "day"
        if len(vids) >= gapmsg.ASK_SESSION_MAX:
            return "session"
    return None


def gap_ask_mark(ip: str, visitor: str) -> None:
    with _login_guard:
        nowt = time.monotonic()
        _gap_ask_ip.setdefault(ip, []).append(nowt)
        _gap_ask_vid.setdefault(visitor, []).append(nowt)


def booking_fingerprint(name: str, contact: str, topics: list[str], note: str) -> str:
    """同一联系方式、称呼、问题选项和备注，去掉空白并忽略大小写后一致，视为同一条预约。"""
    def squash(text: str) -> str:
        return re.sub(r"[\s\u3000]+", "", text).lower()

    contact_key = re.sub(r"[\s\u3000\-+()（）]", "", contact).lower()
    topic_key = "、".join(sorted(squash(item) for item in topics if item))
    return "|".join((contact_key, squash(name), topic_key, squash(note)))

# ---------------------------------------------------------------- llm

def llm_answer(question: str, hits) -> str | None:
    if not CFG["llm_key"]:
        return None
    ctx = "\n\n".join(f"[{i}] 《{p.product}》{p.doctype}｜{p.section}\n{p.excerpt(1500)}" for i, (_, p) in enumerate(hits, 1))
    system = ("你是「" + brand()["name"] + "」保险条款查询助手。只能依据下面编号的条款/说明书段落回答，每个事实后用 [1][2] 标注出处编号；"
              "段落里没有的信息就直接说“资料原文未载明”，不要猜测。用简体中文，条理清楚，300 字以内。"
              "不做投保推荐，不承诺收益，不提任何银行或第三方机构名称。")
    body = {"model": CFG["llm_model"], "temperature": 0.2,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": f"问题：{question}\n\n资料段落：\n{ctx}"}]}
    req = urllib.request.Request(CFG["llm_base"] + "/chat/completions", data=json.dumps(body).encode("utf-8"),
                                 headers={"Authorization": "Bearer " + CFG["llm_key"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.load(resp)
        return (data["choices"][0]["message"]["content"] or "").strip() or None
    except Exception as exc:  # 不打印密钥，只记录错误类型
        print(f"[llm] 调用失败：{type(exc).__name__}，改为直接展示原文段落", file=sys.stderr)
        return None

# ---------------------------------------------------------------- handler

_backed_day = {"day": ""}


def _db_env_set() -> bool:
    return bool(storemod.environ_value("HENGCE_DB"))


def maybe_backup() -> None:
    day = today()
    if _backed_day["day"] == day:
        return
    _backed_day["day"] = day
    try:
        billmod.backup_database(CFG["db"], day, _db_env_set())
    except Exception:
        print("[backup] 今天的备份没有完成", file=sys.stderr)


def _payment_file(ext: str) -> Path:
    safe = "png" if ext == "png" else "jpg"
    return Path(CFG["db"]).resolve().parent / f"payment-qr.{safe}"


def _payment_image(value) -> tuple[bytes, str] | None:
    if not isinstance(value, str) or ";base64," not in value:
        return None
    header, encoded = value.split(";base64,", 1)
    if header not in ("data:image/png", "data:image/jpeg"):
        return None
    try:
        blob = base64.b64decode(encoded, validate=True)
    except Exception:
        return None
    if not blob or len(blob) > 200 * 1024:
        return None
    if header == "data:image/png" and blob.startswith(b"\x89PNG\r\n\x1a\n"):
        return blob, "png"
    if header == "data:image/jpeg" and blob.startswith(b"\xff\xd8"):
        return blob, "jpg"
    return None


def _safe_next(raw: str) -> str:
    if raw in ("/account", "/app", "/order", "/order?plan=report", "/order?plan=pro"):
        return raw
    return "/account"


def _read_oauth_cookie(raw: str) -> dict | None:
    payload, sep, sig = raw.rpartition(".")
    if not sep or not payload:
        return None
    expect = hmac.new(CFG["secret"].encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if len(expect) != len(sig) or not hmac.compare_digest(expect, sig):
        return None
    parts = payload.split("|", 3)
    if len(parts) != 4:
        return None
    state, nonce, exp, nxt = parts
    try:
        if int(exp) < int(time.time()):
            return None
    except ValueError:
        return None
    if not state or not nonce:
        return None
    return {"state": state, "nonce": nonce, "next": _safe_next(nxt)}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):
        text = fmt % args
        text = re.sub(r"/gap/q/[A-Za-z0-9_-]+", "/gap/q/[token]", text)
        text = re.sub(r"/api/gap/(?:q|discoveries)/[A-Za-z0-9_-]+", "/api/gap/questionnaire", text)
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), text))

    def send_response(self, code, message=None):
        self.log_request(code)
        self.send_response_only(code, message)
        self.send_header("Date", self.date_time_string())

    def client_ip(self) -> str:
        parts = [p.strip() for p in (self.headers.get("X-Forwarded-For") or "").split(",") if p.strip()]
        if parts:
            return parts[-1][:80]
        return (self.client_address[0] if self.client_address else "")[:80]

    def https(self) -> bool:
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        return proto == "https"

    def origin(self) -> str:
        proto = "https" if self.https() else "http"
        host = (self.headers.get("Host") or "localhost").split(",")[0].strip()
        return f"{proto}://{host}"

    def cookie(self, name: str, value: str, max_age: int) -> str:
        secure = "; Secure" if name == "hc_sess" and self.https() else ""
        return f"{name}={value}; Path=/; Max-Age={max_age}; SameSite=Lax; HttpOnly{secure}"

    # ---- helpers
    def cookies(self) -> cookies.SimpleCookie:
        c = cookies.SimpleCookie()
        try:
            c.load(self.headers.get("Cookie", ""))
        except cookies.CookieError:
            pass
        return c

    def visitor(self) -> str:
        c = self.cookies()
        if "hc_vid" in c and re.fullmatch(r"[0-9a-f]{24}", c["hc_vid"].value):
            return c["hc_vid"].value
        if not hasattr(self, "_new_vid"):
            self._new_vid = secrets.token_hex(12)
        return self._new_vid

    def user(self):
        if hasattr(self, "_user"):
            return self._user
        self._user = None
        c = self.cookies()
        if "hc_sess" in c:
            parsed = read_session(c["hc_sess"].value)
            if parsed:
                uid, epoch, _exp = parsed
                row = db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
                if row and int(row["session_epoch"] or 0) == epoch:
                    self._user = row
        return self._user

    def is_admin(self, u) -> bool:
        return bool(u) and u["email"].lower() in CFG["admins"]

    def send(self, status: int, body: bytes, ctype: str, extra: list[tuple[str, str]] | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        self.send_header("Content-Security-Policy", CSP)
        if hasattr(self, "_new_vid"):
            self.send_header("Set-Cookie", self.cookie("hc_vid", self._new_vid, 31536000))
        for k, v in extra or []:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, status: int, obj: dict, extra=None):
        self.send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", extra)

    def send_stream(self, status: int, chunks, ctype: str, extra: list[tuple[str, str]] | None = None):
        """流式写出（HTTP/1.0 无 Content-Length，关连接即结束），大响应不整包攒内存。"""
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        self.send_header("Content-Security-Policy", CSP)
        if hasattr(self, "_new_vid"):
            self.send_header("Set-Cookie", self.cookie("hc_vid", self._new_vid, 31536000))
        for k, v in extra or []:
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        for chunk in chunks:
            if chunk:
                self.wfile.write(chunk if isinstance(chunk, bytes) else chunk.encode("utf-8"))

    def _grant_listed_pro(self, email: str, user_id: int) -> None:
        if email.lower() not in CFG["pro_emails"]:
            return
        db().execute("UPDATE users SET plan='pro', plan_until=NULL WHERE id=?", (user_id,))

    def page(self, name: str, status: int = 200, extra: dict | None = None):
        text = (WEB / name).read_text(encoding="utf-8")
        origin = self.origin()
        path = urlparse(self.path).path or "/"
        canon = origin + path
        text = text.replace("__CANONICAL__", canon).replace("__ORIGIN__", origin)
        mailer = mailmod.configured_mailer()
        if mailer:
            forgot_lead = ("填写注册邮箱并通过人机校验。如果这个邮箱已注册，重置链接会发到该邮箱，24 小时内有效、用过即失效。"
                           "页面不会显示链接，也不会说明邮箱是否已注册。如果没有收到邮件，可以通过条款页的预约方式联系管理员。")
            verify_note = "<p class=\"demo-note\">已配置发信。新注册要先打开邮件里的验证链接才能登录。</p>"
        else:
            forgot_lead = FORGOT_NO_MAIL_MSG + ' <a href="/library#contact">去留言</a>'
            verify_note = ""
        text = text.replace("__FORGOT_LEAD__", forgot_lead).replace("__VERIFY_NOTE__", verify_note)
        text = text.replace("__GOOGLE_BUTTON__", googlemod.button_html())
        if "__PRICING_CARDS__" in text:
            text = text.replace("__PRICING_CARDS__", (WEB / "pricing-cards.html").read_text(encoding="utf-8"))
        for key, value in (extra or {}).items():
            text = text.replace(key, value)
        asked = (parse_qs(urlparse(self.path).query).get("lang") or ["zh"])[0]
        text = apply_brand(text, asked if asked in ("zh", "en") else "zh")
        self.send(status, text.encode("utf-8"), "text/html; charset=utf-8")

    def insurers_csv(self):
        """产品列表下载：CSV 带 UTF-8 BOM，Excel 直接打开不乱码；?insurer= 只下该公司。逐行流式生成。"""
        wanted = (parse_qs(urlparse(self.path).query).get("insurer") or [""])[0]

        def chunks():
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["保险公司", "产品名称", "险种", "在售状态", "产品标签", "保险金信托门槛", "条款出处链接", "产品说明书链接", "更新日期"])
            yield "\ufeff" + buf.getvalue()
            for g in CAT.supported_iter(wanted):
                buf.seek(0)
                buf.truncate()
                for item in g["products"]:
                    trust = g.get("trust") or {}
                    w.writerow([g["insurer"], item["name"], item["category"], item["sales_status"],
                                "、".join(item.get("tags") or []),
                                trust.get("threshold_text", ""),
                                item["clause_url"], item["manual_url"], item["updated_at"]])
                yield buf.getvalue()

        fname = "zhiquan-insurers-products.csv"
        return self.send_stream(200, chunks(), "text/csv; charset=utf-8",
                                [("Content-Disposition", f'attachment; filename="{fname}"')])

    def redirect(self, to: str):
        self.send(302, b"", "text/plain", [("Location", to)])

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 20000:
            return None, "too_big"
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return None, "bad_json"
        if not isinstance(data, dict):
            return None, "not_object"
        return data, None

    def error_page(self, status: int, title: str, detail: str):
        safe_title = html.escape(title)
        safe_detail = html.escape(detail)
        body = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<meta name="robots" content="noindex"/>
<title>{safe_title} · __BRAND_NAME__</title>
<link rel="icon" href="/favicon.ico" sizes="32x32"/>
<link rel="apple-touch-icon" href="/apple-touch-icon.png"/>
<style>
body{{margin:0;background:#f4f1ea;color:#18221e;font-family:"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;line-height:1.7}}
header,main{{max-width:720px;margin:0 auto;padding:28px 22px}}
a{{color:#2b6b59;text-decoration:none}}
.brand{{display:flex;align-items:center;gap:12px;color:#18221e}}
.seal{{display:inline-grid;place-items:center;width:38px;height:38px;border-radius:3px;background:#17352c;color:#c9a45c;font-family:"Songti SC","SimSun",serif;font-weight:700;box-shadow:inset 0 0 0 2px #17352c,inset 0 0 0 3px #c9a45c}}
nav{{margin-top:18px}} nav a{{margin-right:16px}}
.card{{margin-top:28px;background:#fffefb;border:1px solid #e5dfd3;border-radius:16px;padding:28px 26px}}
h1{{font-family:"Songti SC","SimSun",serif;color:#17352c;font-size:32px;margin:0 0 10px}}
.home{{display:inline-block;margin-top:18px;background:#17352c;color:#f1ecdf;border-radius:999px;padding:10px 18px;font-weight:600}}
</style></head><body>
<header><a class="brand" href="/"><img src="__BRAND_LOGO__" width="166" height="102" alt="__BRAND_NAME__" style="height:40px;width:auto"></a>
<nav><a href="/">首页</a><a href="/login">登录</a><a href="/privacy">隐私政策</a><a href="/terms">服务与免责说明</a></nav></header>
<main><div class="card"><h1>{safe_title}</h1><p>{safe_detail}</p><a class="home" href="/">返回首页</a></div></main></body></html>"""
        self.send(status, apply_brand(body).encode("utf-8"), "text/html; charset=utf-8")

    # ---- routing
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        maybe_backup()
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path == "/api/meta":
            return self.meta()
        if path == "/api/captcha":
            limit = _positive_int("HENGCE_CAPTCHA_PER_10MIN", 40)
            if rate_limited("cap:" + self.client_ip(), limit, CAPTCHA_WINDOW):
                return self.json(429, {"ok": False, "message": "人机校验刷新太频繁，请 10 分钟后再试。"})
            cid, image = capmod.issue()
            return self.json(200, {"ok": True, "id": cid, "image": image})
        if path.startswith("/api/captcha/") and path.endswith(".png"):
            png = capmod.png_of(path[len("/api/captcha/"):-4])
            if not png:
                return self.error_page(404, "校验题已失效", "这张校验图已经用过或过期。请回到登录页换一张。")
            return self.send(200, png, "image/png")
        if path == "/api/chat":
            return self.json(405, {"ok": False, "message": "问答请使用 POST。"}, [("Allow", "POST")])
        if path == "/robots.txt":
            host = self.headers.get("Host") or "localhost"
            proto = "https" if self.https() else "http"
            body = f"User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api/\nSitemap: {proto}://{host}/sitemap.xml\n"
            return self.send(200, body.encode("utf-8"), "text/plain; charset=utf-8")
        if path == "/sitemap.xml":
            host = self.headers.get("Host") or "localhost"
            proto = "https" if self.https() else "http"
            base = f"{proto}://{host}"
            # 只列匿名访客打开就是 200 的页面。/apply、/app、/admin 会跳到登录，不放进来。
            urls = ["/", "/pricing", "/privacy", "/terms", "/refund", "/gap", "/gap/workbench", "/gap/guide", "/gap/data", "/institutions", "/library", "/insurers", "/examples", "/examples/product-detail", "/examples/product-compare"]
            xml = "<?xml version=\"1.0\" encoding=\"UTF-8\"?><urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">" + "".join(
                f"<url><loc>{base}{u}</loc></url>" for u in urls) + "</urlset>"
            return self.send(200, xml.encode("utf-8"), "application/xml; charset=utf-8")
        static_files = {
            "/favicon.svg": ("favicon.svg", "image/svg+xml"),
            "/favicon.ico": ("favicon.ico", "image/x-icon"),
            "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
            "/og.png": ("og.png", "image/png"),
            "/captcha.js": ("captcha.js", "text/javascript; charset=utf-8"),
            "/insurer-logos.js": ("insurer-logos.js", "text/javascript; charset=utf-8"),
            "/gap-locale.js": ("gap-locale.js", "text/javascript; charset=utf-8"),
            "/brand.json": ("brand.json", "application/json; charset=utf-8"),
            "/zhiquan.css": ("zhiquan.css", "text/css; charset=utf-8"),
            "/account-nav.js": ("account-nav.js", "text/javascript; charset=utf-8"),
        }
        if path.startswith("/insurers/"):
            name = path[len("/insurers/"):]
            file = WEB / "insurers" / name
            if re.fullmatch(r"[A-Za-z0-9._-]+", name) and file.is_file():
                kind = {
                    ".svg": "image/svg+xml",
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".webp": "image/webp",
                }.get(file.suffix.lower())
                if kind:
                    return self.send(200, file.read_bytes(), kind)
            return self.error_page(404, "页面不存在", "没有这张图片。")
        if path.startswith("/media/"):
            name = path[len("/media/"):]
            file = WEB / "media" / name
            if re.fullmatch(r"[A-Za-z0-9._-]+", name) and file.is_file():
                kind = {
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".webp": "image/webp",
                    ".png": "image/png",
                    ".mp4": "video/mp4",
                }.get(file.suffix.lower())
                if kind:
                    return self.send(200, file.read_bytes(), kind)
            return self.error_page(404, "页面不存在", "没有这个文件。")
        if path.startswith("/brand/"):
            name = path[len("/brand/"):]
            file = WEB / "brand" / name
            if re.fullmatch(r"[A-Za-z0-9._-]+", name) and file.is_file():
                kind = {
                    ".svg": "image/svg+xml",
                    ".png": "image/png",
                    ".ico": "image/x-icon",
                    ".json": "application/json; charset=utf-8",
                    ".webmanifest": "application/manifest+json",
                    ".txt": "text/plain; charset=utf-8",
                    ".md": "text/plain; charset=utf-8",
                }.get(file.suffix.lower(), "application/octet-stream")
                raw = file.read_bytes()
                if file.suffix.lower() in {".svg", ".json", ".webmanifest", ".txt", ".md"}:
                    raw = apply_brand(raw.decode("utf-8")).encode("utf-8")
                return self.send(200, raw, kind)
            return self.error_page(404, "页面不存在", "没有这个标志文件。")
        if path in static_files:
            filename, ctype = static_files[path]
            raw = (WEB / filename).read_bytes()
            if ctype.startswith("text/") or ctype.startswith("image/svg") or "json" in ctype or "javascript" in ctype:
                raw = apply_brand(raw.decode("utf-8")).encode("utf-8")
            return self.send(200, raw, ctype)
        if path in ("/privacy", "/terms", "/disclaimer", "/refund"):
            # /disclaimer 是 /terms 的别名（同一份《用户服务与免责说明》），老链接不 404
            page_name = {"privacy": "privacy.html", "refund": "refund.html"}.get(path.strip("/"), "terms.html")
            return self.page(page_name)
        if path in ("/gap", "/gap/workbench", "/gap/guide", "/gap/data", "/gap/questions", "/gap.js", "/gap-store.js", "/gap-q.js", "/gap.css", "/gap-contact.js", "/gap-insurers.json") or path.startswith("/gap/q/") or path.startswith("/gap-i18n/") or path.startswith("/gap-media/") or path.startswith("/api/gap/"):
            return self.gap_get(path)
        u = self.user()
        vid = self.visitor()
        uid = u["id"] if u else None
        if path == "/":
            event(vid, uid, "page", "首页介绍")
            return self.page("index.html")
        if path in ("/login", "/register"):
            event(vid, uid, "page", "注册页" if path == "/register" else "登录页")
            return self.page("login.html")
        if path == "/forgot":
            return self.page("forgot.html")
        if path == "/verify":
            return self.verify_email_page()
        if path == "/reset":
            return self.page("reset.html")
        if path == "/pricing":
            event(vid, uid, "page", "定价页")
            return self.page("pricing.html")
        if path == "/examples":
            event(vid, uid, "page", "示例报告选择")
            return self.page("examples.html")
        _i18n_pages = {
            "/en": "en-home.html", "/en/examples": "en-examples.html",
            "/en/pricing": "en-pricing.html", "/en/library": "en-library.html",
            "/en/insurers": "en-insurers.html",
            "/tw": "tw-home.html", "/tw/examples": "tw-examples.html",
            "/tw/pricing": "tw-pricing.html", "/tw/library": "tw-library.html",
            "/tw/insurers": "tw-insurers.html", "/tw/guide": "tw-guide.html",
        }
        if path in _i18n_pages:
            event(vid, uid, "page", "三语页面 " + path)
            return self.page(_i18n_pages[path])
        if path in ("/examples/product-detail", "/examples/product-compare"):
            event(vid, uid, "page", "产品报告示例")
            return self.sample_report("detail" if path.endswith("detail") else "compare")
        if path == "/institutions":
            return self.page("institutions.html")
        if path == "/library":
            return self.page("library.html")
        if path == "/insurers":
            event(vid, uid, "page", "支持的保险公司")
            return self.page("insurers.html")
        if path == "/api/insurers":
            insurer_count, product_count = CAT.supported_counts()
            # 逐家流式拼 JSON，不把全部分组和整包字符串同时攒进内存
            def chunks():
                yield ('{"ok": true, "insurer_count": %d, "product_count": %d, "tag_filters": '
                       % (insurer_count, product_count)) + json.dumps(
                           list(tagmod.TAG_FILTERS), ensure_ascii=False) + ', "insurers": ['
                first = True
                for g in CAT.supported_iter():
                    yield ("" if first else ",") + json.dumps(g, ensure_ascii=False)
                    first = False
                yield "]}"
            return self.send_stream(200, chunks(), "application/json; charset=utf-8")
        if path == "/api/insurers.csv":
            return self.insurers_csv()
        if path == "/apply":
            plan = (parse_qs(urlparse(self.path).query).get("plan") or [""])[0]
            dest = "/order?plan=pro" if plan in ("basic", "pro") else "/order"
            if not u:
                return self.redirect("/login?next=" + quote(dest, safe=""))
            return self.redirect(dest)
        if path == "/order":
            if not u:
                plan = (parse_qs(urlparse(self.path).query).get("plan") or [""])[0]
                dest = "/order?plan=" + plan if plan in ("report", "pro") else "/order"
                return self.redirect("/login?next=" + quote(dest, safe=""))
            return self.page("order.html")
        if path == "/account":
            if not u:
                return self.redirect("/login?next=/account")
            return self.page("account.html")
        if path == "/auth/google/start":
            return self.google_start()
        if path == "/auth/google/callback":
            return self.google_callback()
        if path == "/payment-qr":
            return self.payment_qr(u)
        if path == "/app":
            if not u:
                return self.redirect("/login?next=" + quote(app_login_next(self.path), safe=""))
            event(vid, uid, "page", "工作台")
            return self.page("app.html")
        if path == "/admin":
            if not u:
                return self.redirect("/login?next=/admin")
            if not self.is_admin(u):
                return self.page("forbidden.html", 403)
            return self.page("admin.html")
        if path == "/org":
            if not u:
                return self.redirect("/login?next=/org")
            asked = (parse_qs(urlparse(self.path).query).get("org_id") or [None])[0]
            if orgmod.reject_reader(db(), u["id"], asked):
                return self.page("forbidden.html", 403)
            return self.page("org.html")
        if path == "/api/org":
            return self.org_get()
        if path == "/api/org/usage":
            return self.org_usage()
        if path == "/api/org/usage-pdf":
            return self.org_usage_pdf()
        if path == "/api/org/trail":
            return self.org_trail()
        if path == "/api/admin/orgs":
            adm = self.require_admin()
            if not adm:
                return
            return self.json(200, {"ok": True, "orgs": orgmod.list_orgs(db())})
        if path == "/api/me":
            return self.json(200, self.me(u))
        if path == "/api/products":
            if not u:
                return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
            allowed = self.allowed(u)
            items = [{"name": m["product_name"], "insurer": m["insurer"], "category": m["category"], "id": m["product_id"],
                      "exclusion": m["exclusion_status"], "ratio": m["ratio_status"]}
                     for m in CAT.rows.values() if m["product_name"] in allowed]
            return self.json(200, {"ok": True, "products": items})
        if path == "/api/pro/fields":
            return self.pro_fields(u)
        if path == "/api/pro/compare":
            return self.pro_compare(u)
        if path == "/api/report/detail":
            return self.report_detail_get(u)
        if path == "/api/report/compare":
            return self.report_compare_get(u)
        if path.startswith("/s/"):
            return self.share_page(path[3:])
        if path in PRO_GET:
            pu = self.pro_user()
            if not pu:
                return
            return getattr(self, PRO_GET[path])(pu)
        if path == "/api/admin/stats":
            if not u:
                return self.json(401, {"ok": False, "error": "login_required"})
            if not self.is_admin(u):
                return self.json(403, {"ok": False, "error": "forbidden", "message": "仅管理员可查看。"})
            q = parse_qs(urlparse(self.path).query)
            return self.json(200, admin_stats((q.get("range") or ["7d"])[0]))
        if path == "/api/admin/inbox":
            adm = self.require_admin()
            if not adm:
                return
            return self.json(200, admin_inbox())
        if path == "/api/orders":
            return self.my_orders(u)
        if path == "/api/admin/orders":
            return self.admin_orders()
        if path == "/api/admin/gap-messages":
            adm = self.require_admin()
            if not adm:
                return
            return self.json(200, {"ok": True, "messages": gap_message_rows()})
        self.error_page(404, "页面不存在", "这个地址没有对应的页面。可以回到首页，或登录后使用工作台。")

    def method_not_allowed(self):
        self.json(405, {"ok": False, "message": "这个地址不支持该请求方法。"}, [("Allow", "GET, HEAD, POST")])

    def do_PUT(self):
        self.method_not_allowed()

    def do_DELETE(self):
        self.method_not_allowed()

    def do_OPTIONS(self):
        self.method_not_allowed()

    def do_PATCH(self):
        self.method_not_allowed()

    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/")
        if path.startswith("/api/gap/"):
            return self.gap_post(path)
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self.json(415, {"ok": False, "message": "只接受 JSON 请求"})
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            return self.json(403, {"ok": False, "message": "来源不允许"})
        data, err = self.read_json()
        if err == "not_object":
            return self.json(400, {"ok": False, "message": "请提交 JSON 对象，不要提交数组或字符串。"})
        if err == "too_big":
            return self.json(400, {"ok": False, "message": "提交内容过长。"})
        if err:
            return self.json(400, {"ok": False, "message": "请求格式不正确，请重新提交。"})
        routes = {"/api/register": self.register, "/api/login": self.login, "/api/logout": self.logout,
                  "/api/track": self.track, "/api/chat": self.chat, "/api/advisor-gap": self.advisor_gap,
                  "/api/book": self.book, "/api/pro-apply": self.pro_apply, "/api/forgot": self.forgot,
                  "/api/reset": self.reset_password, "/api/admin/pro-apply": self.admin_pro_apply,
                  "/api/admin/reset-link": self.admin_reset_link, "/api/admin/gap-message-delete": self.admin_gap_delete,
                  "/api/admin/report-credit": self.admin_report_credit,
                  "/api/admin/org-create": self.admin_org_create,
                  "/api/admin/org-update": self.admin_org_update,
                  "/api/org/profile": self.org_profile_save,
                  "/api/org/invite": self.org_invite,
                  "/api/org/member": self.org_member,
                  "/api/org/product": self.org_product_save,
                  "/api/org/product-delete": self.org_product_delete,
                  "/api/org/group": self.org_group_save,
                  "/api/org/assign": self.org_assign,
                  "/api/trial-notice": self.dismiss_trial_notice,
                  "/api/orders": self.create_order,
                  "/api/admin/order": self.admin_order_action,
                  "/api/admin/payment": self.admin_payment_save,
                  "/api/report/ask": self.report_ask}
        if path in PRO_POST:
            pu = self.pro_user()
            if not pu:
                return
            return getattr(self, PRO_POST[path])(pu, data)
        fn = routes.get(path)
        if not fn:
            return self.json(404, {"ok": False, "message": "接口不存在"})
        if path == "/api/login":
            # 登录超时诊断：Render 免费实例冷启动时，请求可能在到达处理函数前就挂起。
            # 开始/结束两行日志用于区分“请求没到处理函数”和“处理函数本身慢”。
            started = time.monotonic()
            sys.stderr.write("[auth-timing] /api/login handler start\n")
            sys.stderr.flush()
            try:
                return fn(data)
            finally:
                sys.stderr.write("[auth-timing] /api/login handler done %.0fms\n" % ((time.monotonic() - started) * 1000))
                sys.stderr.flush()
        return fn(data)

    def meta(self):
        """健康检查。标明这是自助站、真实在售产品，不是旧演示里的 27 款虚构产品。"""
        st = CAT.stats
        n = st["kb_products"]
        return self.json(200, {
            "ok": True,
            "name": brand()["name"],
            "signature": brand()["signature"],
            "site": "self-service",
            "edition": "clause-library",
            "catalog": "real",
            "fictional": False,
            "product_count": n,
            "catalog_products": st["catalog_products"],
            "kb_products": st["kb_products"],
            # 分片接线：benefit_products 改读索引里的 readable 标记，不调 CASH.items()
            #（LazyCash 的 .items() 会逐款加载全量表，调一次就把懒加载的意义丢了）。
            # 没配索引时 indexed_readable_pids() 回退到旧算法（全量 CASH 里可读的款）。
            "benefit_products": sorted(set(BENEFIT) | benmod.indexed_readable_pids()),
            "note": f"{brand()['name']}。条款收录的是真实在售产品（全市场 {n} 款，免费版同查完整结果）。家庭缺口的虚构案例可免费体验；真实客户案例只用称呼，导出 PDF 按份开通。",
        })

    # ---- account
    def me(self, u) -> dict:
        if not u:
            return {"logged_in": False}
        st = self.status(u)
        notice = self.trial_notice(u, st)
        self.maybe_trial_email(u, notice)
        credits = credit_balance(db(), u["id"])
        org_row = orgmod.membership(db(), u["id"])
        org = None
        if org_row:
            org = {"name": org_row["name"], "role": org_row["role"], "status": org_row["member_status"],
                   "org_status": org_row["org_status"], "has_logo": bool(org_row["logo"]),
                   "contact": org_row["contact"] or "", "compliance": org_row["compliance"] or "",
                   "expires_at": org_row["expires_at"], "is_pilot": bool(org_row["is_pilot"]),
                   "template_locked": org_row["member_status"] == "active" and org_row["org_status"] == "active"
                   and orgmod.grants_pro(db(), u["id"])}
        hint = None
        if st["plan"] != "pro" and credits <= 2:
            hint = {"message": f"报告额度还剩 {credits} 份。{UPGRADE_HINT}", "href": "/order"}
        expiry = self.expiry_notice(u, st)
        self.maybe_expiry_email(u, expiry)
        return {"logged_in": True, "email": u["email"], "is_admin": self.is_admin(u), **st,
                "plan_until": (u["plan_until"] or "")[:16].replace("T", " "),
                "report_credits": credits, "trial_notice": notice, "renewal": self.renewal(u, st),
                "expiry_notice": expiry, "usage_notice": self.usage_notice(u, st),
                "org": org, "upgrade_hint": hint}

    def _notice_key(self, u, st) -> str | None:
        """免费试用：剩 2 天、剩 1 天、到期当天各对应一个提醒。专业版不提醒。"""
        if not u or u["plan"] != "free" or st["plan"] == "pro":
            return None
        if st["trial_expired"]:
            ends = datetime.fromisoformat(u["trial_ends"])
            return "d0" if ends.date() == now().date() else None
        if st["trial_days_left"] == 2:
            return "d2"
        if st["trial_days_left"] == 1:
            return "d1"
        return None

    def _notice_body(self, u, st, key: str) -> dict:
        ends = st["trial_ends"]
        if key == "d2":
            lead = f"免费试用还剩 2 天，到 {ends}（北京时间）结束。"
        elif key == "d1":
            lead = f"免费试用还剩 1 天，到 {ends}（北京时间）结束。"
        else:
            lead = f"免费试用在今天到期（{ends}，北京时间）。"
        return {
            "key": key,
            "message": lead + PLAN_OFFER,
            "offer": PLAN_OFFER,
            "cta": CONTACT_LABEL,
            "href": CONTACT_PATH,
        }

    def trial_notice(self, u, st) -> dict | None:
        """试用提醒已关闭。"""
        return None

    def dismiss_trial_notice(self, d):
        u = self.user()
        if not u:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        key = str(d.get("key", "")).strip()
        if key not in ("d2", "d1", "d0"):
            return self.json(400, {"ok": False, "message": "没有这条提醒。"})
        with _write_lock:
            db().execute(
                "INSERT OR IGNORE INTO trial_notices(user_id,notice_key,channel,created_at) VALUES(?,?,?,?)",
                (u["id"], key, "banner", now().isoformat(timespec="seconds")))
        return self.json(200, {"ok": True})

    def maybe_trial_email(self, u, notice: dict | None) -> None:
        """发信未配置时直接跳过，不报错。配置了也只尝试一次。"""
        if not notice:
            return
        mailer = mailmod.configured_mailer()
        if mailer is None:
            return
        key = notice["key"]
        with _write_lock:
            cur = db().execute(
                "INSERT OR IGNORE INTO trial_notices(user_id,notice_key,channel,created_at) VALUES(?,?,?,?)",
                (u["id"], key, "email", now().isoformat(timespec="seconds")))
            if cur.rowcount == 0:
                return
        link = mailmod.public_base() + CONTACT_PATH
        name = brand()["name"]
        body = "\n".join((
            "你好，",
            "",
            notice["message"],
            "",
            "续用请回复这封邮件，或打开下面的页面联系我们开通：",
            link,
            "",
            brand()["signature"],
        ))
        subject = {"d2": f"{name}免费试用还剩 2 天", "d1": f"{name}免费试用还剩 1 天"}.get(key, f"{name}免费试用今天到期")
        try:
            mailer.send(u["email"], subject, body)
        except Exception as exc:
            print(f"[mail] 试用提醒未发出：{type(exc).__name__}", file=sys.stderr)

    def renewal(self, u, st) -> dict | None:
        """试用或专业版到期后一直放着的说明，不是报错。"""
        if not u:
            return None
        if u["plan"] == "pro" and st["plan"] != "pro":
            return {
                "title": "专业版期限已到",
                "message": "你仍然可以登录并查看工作台，免费体验每天可问条款 5 次（全市场 86 家/3,545 款）。续费之后可以继续使用专业版。",
                "offer": "",
                "cta": "去续费",
                "href": "/order?plan=pro",
                "note": "目前没有在线支付。下单后由管理员核对到账再开通。",
            }
        return None

    def status(self, u) -> dict:
        plan = u["plan"] if u["plan"] in PLANS else "free"
        if plan in ("pro", "basic") and u["plan_until"] and u["plan_until"] < now().isoformat():
            plan = "free"
        if orgmod.grants_pro(db(), u["id"]):
            plan = "pro"
        trial_ends = datetime.fromisoformat(u["trial_ends"])
        used = db().execute("SELECT COUNT(*) FROM usage WHERE user_id=? AND day=?", (u["id"], today())).fetchone()[0]
        return {"plan": plan, "plan_label": PLANS[plan]["label"], "trial_ends": trial_ends.strftime("%Y-%m-%d %H:%M"),
                "trial_days_left": 0, "trial_expired": False,
                "used_today": used, "daily_limit": PLANS[plan]["daily"],
                "product_count": len(self.allowed(u)), "pro_fields": plan == "pro", "pro_tools": plan == "pro"}

    def plan_of(self, u) -> str:
        """专业版且未过期，或所在机构仍在启用。检索范围两档相同（全市场），此函数只决定专业功能与报告份数。"""
        if u and orgmod.grants_pro(db(), u["id"]):
            return "pro"
        if not u or u["plan"] != "pro":
            return "free"
        if u["plan_until"] and u["plan_until"] < now().isoformat():
            return "free"
        return "pro"

    def allowed(self, u) -> set[str]:
        return CAT.allowed_names(self.plan_of(u))

    def start_session(self, user_id: int) -> list[tuple[str, str]]:
        row = db().execute("SELECT session_epoch FROM users WHERE id=?", (user_id,)).fetchone()
        epoch = int(row["session_epoch"] or 0) if row else 0
        exp = int(time.time()) + SESSION_DAYS * 86400
        token = sign_session(user_id, epoch, exp)
        return [("Set-Cookie", self.cookie("hc_sess", token, SESSION_DAYS * 86400))]

    def require_captcha(self, d) -> bool:
        if capmod.verify(str(d.get("captcha_id", "")), str(d.get("captcha_answer", ""))):
            return True
        self.json(400, {"ok": False, "error": "captcha", "message": "人机校验未通过，请换一张再试。"})
        return False

    def register(self, d):
        if not self.require_captcha(d):
            return
        if d.get("consent") is not True:
            return self.json(400, {"ok": False, "message": "请先阅读并同意《隐私政策》和《用户服务与免责说明》。"})
        email = str(d.get("email", "")).strip().lower()
        pw = str(d.get("password", ""))
        contacts, cproblem = gapmsg.validate_contacts(
            {"phone": d.get("phone", ""), "wechat": d.get("wechat", "")}, email_problem, require=False)
        if cproblem:
            return self.json(400, {"ok": False, "message": cproblem})
        problem = email_problem(email)
        if problem:
            return self.json(400, {"ok": False, "message": problem})
        if err := password_error(pw):
            return self.json(400, {"ok": False, "message": err})
        ip = self.client_ip()
        vid = self.visitor()
        if signup_blocked(ip, vid):
            return self.json(429, {"ok": False, "message": "当前网络今天的注册次数已用完，请 24 小时后再试。"})
        attempt_limit = _positive_int("HENGCE_REGISTER_PER_HOUR", 20)
        if rate_limited("reg:" + ip, attempt_limit, REGISTER_ATTEMPT_WINDOW):
            return self.json(429, {"ok": False, "message": "注册尝试太频繁，请 1 小时后再试。"})
        salt, h = hash_pw(pw)
        created = now()
        mailer = mailmod.configured_mailer()
        verified = 0 if mailer else 1
        message = VERIFY_MSG if mailer else REGISTER_MSG
        resend_id = None
        user_id = None
        with _write_lock:
            try:
                cur = db().execute(
                    "INSERT INTO users(email,pw_salt,pw_hash,created_at,trial_ends,consent_at,consent_version,email_verified,contact_phone,contact_wechat) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (email, salt, h, created.isoformat(timespec="seconds"),
                     (created + timedelta(days=TRIAL_DAYS)).isoformat(timespec="seconds"),
                     created.isoformat(timespec="seconds"), POLICY_VERSION, verified,
                     contacts["phone"], contacts["wechat"]))
                db().execute("INSERT INTO signup_log(ip,visitor,ts) VALUES(?,?,?)",
                             (ip, vid, created.isoformat(timespec="seconds")))
                user_id = cur.lastrowid
                add_report_credits(db(), user_id, 1, source="signup")  # 注册送 1 份报告额度
            except sqlite3.IntegrityError:
                if mailer:
                    row = db().execute("SELECT id, email_verified FROM users WHERE email=?", (email,)).fetchone()
                    if row and int(row["email_verified"] or 0) == 0:
                        resend_id = row["id"]
        if user_id is None:
            if resend_id:
                self._issue_verify(resend_id, email, mailer)
            return self.json(200, {"ok": True, "message": message})
        event(self.visitor(), user_id, "funnel", "完成注册")
        orgmod.attach_user(db(), email, user_id)
        self._grant_listed_pro(email, user_id)
        if mailer:
            self._issue_verify(user_id, email, mailer)
            return self.json(200, {"ok": True, "message": message, "verification_required": True})
        return self.json(200, {"ok": True, "message": message}, self.start_session(user_id))

    def login(self, d):
        if not self.require_captcha(d):
            return
        email = str(d.get("email", "")).strip().lower()
        ip = self.client_ip()
        if login_locked(email, ip):
            return self.json(429, {"ok": False, "message": "登录失败次数过多，请 15 分钟后再试。"})
        row = db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if row:
            _, h = hash_pw(str(d.get("password", "")), bytes.fromhex(row["pw_salt"]))
            if hmac.compare_digest(h, row["pw_hash"]):
                if int(row["email_verified"] if "email_verified" in row.keys() else 1) == 0:
                    return self.json(403, {"ok": False, "message": "请先打开邮件里的验证链接，再登录。"})
                login_clear(email)
                orgmod.attach_user(db(), email, row["id"])
                self._grant_listed_pro(email, row["id"])
                event(self.visitor(), row["id"], "funnel", "登录")
                return self.json(200, {"ok": True}, self.start_session(row["id"]))
        else:
            hash_pw("x" * 8)
        login_fail(email, ip)
        return self.json(401, {"ok": False, "message": "邮箱或密码不正确。"})

    def logout(self, d):
        u = self.user()
        if u:
            with _write_lock:
                db().execute("UPDATE users SET session_epoch=COALESCE(session_epoch,0)+1 WHERE id=?", (u["id"],))
        return self.json(200, {"ok": True}, [("Set-Cookie", self.cookie("hc_sess", "", 0))])

    def require_admin(self):
        u = self.user()
        if not u:
            self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
            return None
        if not self.is_admin(u):
            self.json(403, {"ok": False, "error": "forbidden", "message": "仅管理员可操作。"})
            return None
        return u

    def book(self, d):
        if not self.require_captcha(d):
            return
        name = str(d.get("name", "")).strip()
        note = str(d.get("note", "")).strip()
        topics = d.get("topics") if isinstance(d.get("topics"), list) else []
        topics = [str(t).strip() for t in topics if str(t).strip()][:8]
        contacts, cproblem = gapmsg.validate_contacts(d, email_problem)
        if not name or len(name) > 40 or len(note) > 500:
            return self.json(400, {"ok": False, "message": "请填写称呼。"})
        if cproblem:
            return self.json(400, {"ok": False, "message": cproblem})
        contact = contacts["contact_summary"]
        if any(len(t) > 40 for t in topics):
            return self.json(400, {"ok": False, "message": "请重新选择想解决的问题。"})
        ip = self.client_ip()
        if book_limited(ip):
            return self.json(429, {"ok": False, "message": "这个网络一小时内的预约次数已用完，请稍后再试。"})
        book_mark(ip)
        key = booking_fingerprint(name, contact, topics, note)
        since = (now() - timedelta(hours=24)).isoformat(timespec="seconds")
        recent = db().execute("SELECT name, contact, topics, note FROM bookings WHERE created_at>=?", (since,)).fetchall()
        for old in recent:
            old_topics = [part for part in (old["topics"] or "").split("、") if part]
            if booking_fingerprint(old["name"], old["contact"], old_topics, old["note"]) == key:
                return self.json(200, {"ok": True, "duplicate": True, "message": "已经收到你的预约，我们会尽快联系你。"})
        with _write_lock:
            db().execute("INSERT INTO bookings(created_at,name,contact,topics,note,visitor,ip,phone,wechat,email,preferred) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (now().isoformat(timespec="seconds"), name, contact, "、".join(topics), note, self.visitor(), ip,
                          contacts["phone"], contacts["wechat"], contacts["email"], contacts["preferred"]))
        event(self.visitor(), None, "funnel", "提交预约")
        return self.json(200, {"ok": True, "message": "预约已提交。我们会尽快联系你。"})

    def gap_message(self, d):
        if not self.require_captcha(d):
            return
        fields, problem = gapmsg.validate_message(d, email_problem)
        if problem:
            return self.json(400, {"ok": False, "message": problem})
        ip = self.client_ip()
        if book_limited(ip):
            return self.json(429, {"ok": False, "message": "这个网络一小时内的提交次数已用完，请稍后再试。"})
        book_mark(ip)
        key = gapmsg.message_fingerprint(fields["email"], fields["phone"], fields["body"], fields["wechat"])
        since = (now() - timedelta(hours=24)).isoformat(timespec="seconds")
        recent = db().execute("SELECT email, phone, body, wechat FROM gap_messages WHERE created_at>=?", (since,)).fetchall()
        for old in recent:
            if gapmsg.message_fingerprint(old["email"], old["phone"], old["body"], old["wechat"] or "") == key:
                return self.json(200, {"ok": True, "duplicate": True, "message": "已经收到这条留言。"})
        with _write_lock:
            db().execute(
                "INSERT INTO gap_messages(created_at,name,email,phone,body,org_type,visitor,ip,wechat,preferred) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (now().isoformat(timespec="seconds"), fields["name"], fields["email"], fields["phone"],
                 fields["body"], fields["org_type"], self.visitor(), ip, fields["wechat"], fields["preferred"]))
        event(self.visitor(), None, "funnel", "家庭缺口留言")
        self._notify_gap_message(fields)
        return self.json(200, {"ok": True, "message": "留言已收到。联系方式只用于回复这条留言和沟通试用合作。"})

    def _notify_gap_message(self, fields: dict) -> None:
        mailer = mailmod.configured_mailer()
        if mailer is None or not CFG["admins"]:
            return
        text = "\n".join((
            brand()["name"] + "收到一条家庭缺口页留言。",
            "称呼：" + (fields["name"] or "未填"),
            "联系方式：" + fields["contact_summary"],
            "机构类型：" + (fields["org_type"] or "未填"),
            "留言：",
            fields["body"],
            "免费实例重新部署后，服务器上的记录可能丢失。",
        ))
        for addr in sorted(CFG["admins"]):
            mailer.send(addr, brand()["name"] + "收到一条留言", text)

    def gap_ask(self, d):
        raw = d.get("question", "")
        if not isinstance(raw, str):
            raw = "" if raw is None else str(raw)
        question = raw.strip()
        if len(question) < 2:
            return self.json(400, {"ok": False, "message": "请输入问题。"})
        if len(question) > gapmsg.ASK_MAX:
            return self.json(400, {"ok": False, "message": "问题请缩短后再发送。"})
        ip = self.client_ip()
        visitor = self.visitor()
        if gap_ask_block(ip, visitor):
            return self.json(429, {"ok": False, "error": "limit", "leave_message": True, "mode": "limit",
                                    "message": gapmsg.LIMIT_TEXT,
                                    "disclaimer": "自动回复，仅供参考，不构成投保建议。请勿输入客户身份或健康信息。"})
        gap_ask_mark(ip, visitor)
        routed = gapmsg.prepare_ask(question)
        passages = []
        answer = routed["answer"]
        mode = routed["mode"]
        if routed["search"]:
            allowed = self.allowed(None)
            found = CAT.index.search(question, top_k=2, allowed=allowed)
            hits = found.get("hits") or []
            if found.get("clarify"):
                hits = []
            for index, (score, passage) in enumerate(hits, 1):
                meta = CAT.by_name.get(passage.product, {})
                url = meta.get("manual_url") if passage.doctype == "产品说明书" else meta.get("clause_url")
                passages.append({"n": index, "product": passage.product, "doctype": passage.doctype,
                                 "section": passage.section, "excerpt": passage.excerpt(280), "url": url or ""})
            if passages:
                prefix = answer + "\n\n" if answer else ""
                answer = prefix + "以下是检索到的原文段落（未调用模型）："
                mode = "excerpt"
            elif mode == "search":
                answer = gapmsg.NONE_TEXT
                mode = "none"
        event(visitor, None, "feature", "缺口页自动回复", mode)
        return self.json(200, {"ok": True, "mode": mode, "answer": answer, "passages": passages,
                               "leave_message": True,
                               "disclaimer": "自动回复，仅供参考，不构成投保建议。请勿输入客户身份或健康信息。"})

    def admin_gap_delete(self, d):
        adm = self.require_admin()
        if not adm:
            return
        try:
            mid = int(d.get("id"))
        except (TypeError, ValueError):
            return self.json(400, {"ok": False, "message": "没有这条留言。"})
        with _write_lock:
            cur = db().execute("DELETE FROM gap_messages WHERE id=?", (mid,))
        if cur.rowcount != 1:
            return self.json(404, {"ok": False, "message": "没有这条留言。"})
        return self.json(200, {"ok": True, "message": "已删除。"})

    def pro_apply(self, d):
        u = self.user()
        if not u:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录后再申请内测。"})
        # 已是专业版也允许申请续费，批准后叠加延期
        period = str(d.get("period", "month")).strip() or "month"
        plan = str(d.get("plan", "pro")).strip()
        if plan == "basic":
            plan = "pro"
        if plan != "pro":
            return self.json(400, {"ok": False, "message": "目前只接受专业版申请。"})
        if period not in ("month", "year"):
            return self.json(400, {"ok": False, "message": "请选择月付（¥249/月）或年付（¥1,999/年）。"})
        note = str(d.get("note", "")).strip()[:300]
        contacts, cproblem = gapmsg.validate_contacts(
            {"phone": d.get("phone", ""), "wechat": d.get("wechat", ""),
             "preferred": d.get("preferred", "")}, email_problem, require=False)
        if cproblem:
            return self.json(400, {"ok": False, "message": cproblem})
        with _write_lock:
            pending = db().execute("SELECT id FROM pro_applications WHERE user_id=? AND status='pending'", (u["id"],)).fetchone()
            if pending:
                return self.json(200, {"ok": True, "message": "你已有一条待处理的开通申请，管理员确认后会开通，不会自动扣款。", "pending": True})
            db().execute("INSERT INTO pro_applications(user_id,period,note,created_at,plan,phone,wechat,preferred) VALUES(?,?,?,?,?,?,?,?)",
                         (u["id"], period, note, now().isoformat(timespec="seconds"), plan,
                          contacts["phone"], contacts["wechat"], contacts["preferred"]))
        event(self.visitor(), u["id"], "funnel", "申请开通专业版", period)
        return self.json(200, {"ok": True, "message": "申请已提交。在线支付尚未开通，不会扣款。管理员确认后为你开通专业版。"})

    def admin_report_credit(self, d):
        adm = self.require_admin()
        if not adm:
            return
        email = str(d.get("email", "")).strip().lower()
        try:
            delta = int(d.get("credits"))
        except (TypeError, ValueError):
            return self.json(400, {"ok": False, "message": "请填写要增减的份数。"})
        if delta == 0 or abs(delta) > 100:
            return self.json(400, {"ok": False, "message": "每次调整 1 到 100 份。"})
        user = db().execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if not user:
            return self.json(404, {"ok": False, "message": "没有这个账号。"})
        paid = d.get("paid_yuan")
        amount = None
        if paid not in (None, ""):
            try:
                amount = int(paid)
            except (TypeError, ValueError):
                return self.json(400, {"ok": False, "message": "付款金额请填整数元。"})
            if amount < 0 or amount > 100000:
                return self.json(400, {"ok": False, "message": "付款金额超出范围。"})
        valid_days = d.get("valid_days")
        expires_at = None
        if delta > 0:
            if valid_days in (None, ""):
                valid_days = 365 if delta == 10 else None  # 10 份包默认 12 个月有效
            if valid_days is not None:
                try:
                    valid_days = int(valid_days)
                except (TypeError, ValueError):
                    return self.json(400, {"ok": False, "message": "有效天数请填整数。"})
                if valid_days < 1 or valid_days > 3650:
                    return self.json(400, {"ok": False, "message": "有效天数请填 1 到 3650。"})
                expires_at = (now() + timedelta(days=valid_days)).isoformat(timespec="seconds")
        with _write_lock:
            left = add_report_credits(db(), user["id"], delta, expires_at=expires_at, source="admin")
            if amount is not None:
                db().execute(
                    "INSERT INTO payments(user_id, amount_cny, period, ts) VALUES(?,?,?,?)",
                    (user["id"], amount, "report", now().isoformat(timespec="seconds")))
        note = f"，本批有效期至 {expires_at[:10]}" if expires_at else ""
        return self.json(200, {"ok": True, "credits": left, "expires_at": expires_at,
                               "message": f"报告额度现为 {left} 份{note}。"})

    def forgot(self, d):
        """不向请求者返回重置链接，也不说明邮箱是否已注册。没配发信时不说邮件会发出。"""
        if not self.require_captcha(d):
            return
        email = str(d.get("email", "")).strip().lower()
        ip = self.client_ip()
        forgot_limit = _positive_int("HENGCE_FORGOT_PER_15MIN", 5)
        if (rate_limited("forgot-ip:" + ip, forgot_limit, FORGOT_WINDOW)
                or rate_limited("forgot-email:" + email, forgot_limit, FORGOT_WINDOW)):
            return self.json(429, {"ok": False, "message": "找回申请太频繁，请 15 分钟后再试。"})
        mailer = mailmod.configured_mailer()
        message = FORGOT_MAIL_MSG if mailer else FORGOT_NO_MAIL_MSG
        if email_problem(email) is None:
            row = db().execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
            if row:
                self._remember_reset(row["id"], email, mailer)
        else:
            hash_pw("x" * 8)
        return self.json(200, {"ok": bool(mailer), "mail": bool(mailer), "message": message})

    def _issue_verify(self, user_id: int, email: str, mailer) -> None:
        raw = secrets.token_urlsafe(32)
        expires = (now() + timedelta(hours=24)).isoformat(timespec="seconds")
        token_hash = hashlib.sha256(raw.encode()).hexdigest()
        with _write_lock:
            db().execute(
                "INSERT INTO email_verifications(user_id,token_hash,expires,created_at) VALUES(?,?,?,?)",
                (user_id, token_hash, expires, now().isoformat(timespec="seconds")))
        link = mailmod.public_base() + "/verify?token=" + raw
        body = (
            "你好，\n\n"
            f"有人用这个邮箱在{brand()['name']}注册。如果是你本人，请在 24 小时内打开下面的链接完成验证，之后才能登录。\n\n"
            f"{link}\n\n"
            "如果不是你本人，忽略这封邮件即可。\n\n"
            f"{brand()['name']}\n"
        )
        mailer.send(email, brand()["name"] + "邮箱验证", body)

    def verify_email_page(self):
        token = (parse_qs(urlparse(self.path).query).get("token") or [""])[0].strip()
        limit = _positive_int("HENGCE_VERIFY_PER_HOUR", 20)
        if rate_limited("verify:" + self.client_ip(), limit, 3600):
            return self.error_page(429, "请稍后再试", "验证链接打开太频繁，请 1 小时后再试。")
        ok = False
        if re.fullmatch(r"[A-Za-z0-9_-]{20,80}", token):
            th = hashlib.sha256(token.encode()).hexdigest()
            row = db().execute(
                "SELECT * FROM email_verifications WHERE token_hash=? AND used_at IS NULL", (th,)).fetchone()
            if row and row["expires"] and row["expires"] >= now().isoformat(timespec="seconds"):
                with _write_lock:
                    db().execute("UPDATE users SET email_verified=1 WHERE id=?", (row["user_id"],))
                    db().execute("UPDATE email_verifications SET used_at=? WHERE id=?",
                                 (now().isoformat(timespec="seconds"), row["id"]))
                ok = True
        if ok:
            return self.error_page(200, "邮箱已验证", "可以回到登录页，用这个邮箱和密码登录。")
        return self.error_page(400, "验证链接无效", "链接无效、已使用或已过期。请回到注册页再试一次。")

    def _remember_reset(self, user_id: int, email: str, mailer) -> None:
        if mailer is None:
            with _write_lock:
                pending = db().execute(
                    "SELECT id FROM password_resets WHERE user_id=? AND status='pending'", (user_id,)).fetchone()
                if not pending:
                    db().execute("INSERT INTO password_resets(user_id,email,created_at) VALUES(?,?,?)",
                                 (user_id, email, now().isoformat(timespec="seconds")))
            return
        raw = secrets.token_urlsafe(32)
        expires = (now() + timedelta(hours=24)).isoformat(timespec="seconds")
        token_hash = hashlib.sha256(raw.encode()).hexdigest()
        with _write_lock:
            open_row = db().execute(
                "SELECT id FROM password_resets WHERE user_id=? AND status IN ('pending','issued') AND used_at IS NULL ORDER BY id DESC LIMIT 1",
                (user_id,)).fetchone()
            if open_row:
                db().execute("UPDATE password_resets SET status='issued', token_hash=?, expires=? WHERE id=?",
                             (token_hash, expires, open_row["id"]))
                reset_id = open_row["id"]
            else:
                cur = db().execute(
                    "INSERT INTO password_resets(user_id,email,status,token_hash,expires,created_at) VALUES(?,?,?,?,?,?)",
                    (user_id, email, "issued", token_hash, expires, now().isoformat(timespec="seconds")))
                reset_id = cur.lastrowid
        link = mailmod.public_base() + "/reset?token=" + raw
        body = (
            "你好，\n\n"
            f"有人在{brand()['name']}提交了找回密码。如果是你本人，请在 24 小时内打开下面的链接设置新密码。这个链接只能使用一次。\n\n"
            f"{link}\n\n"
            "如果不是你本人，忽略这封邮件即可。\n\n"
            f"{brand()['signature']}\n"
        )
        if mailer.send(email, brand()["name"] + "找回密码", body):
            return
        with _write_lock:
            db().execute("UPDATE password_resets SET status='pending', token_hash=NULL, expires=NULL WHERE id=?", (reset_id,))

    def reset_password(self, d):
        token = str(d.get("token", "")).strip()
        pw = str(d.get("password", ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,80}", token):
            return self.json(400, {"ok": False, "message": "重置链接无效或已使用。请重新提交找回申请。"})
        if len(pw) < 8 or len(pw) > 128:
            return self.json(400, {"ok": False, "message": password_error(pw)})
        th = hashlib.sha256(token.encode()).hexdigest()
        row = db().execute("SELECT * FROM password_resets WHERE token_hash=? AND status='issued'", (th,)).fetchone()
        if not row or not row["expires"] or row["expires"] < now().isoformat():
            return self.json(400, {"ok": False, "message": "重置链接无效或已使用。请重新提交找回申请。"})
        salt, h = hash_pw(pw)
        with _write_lock:
            db().execute(
                "UPDATE users SET pw_salt=?, pw_hash=?, session_epoch=COALESCE(session_epoch,0)+1 WHERE id=?",
                (salt, h, row["user_id"]))
            db().execute("UPDATE password_resets SET status='used', used_at=?, token_hash=NULL WHERE id=?",
                         (now().isoformat(timespec="seconds"), row["id"]))
            db().execute("DELETE FROM sessions WHERE user_id=?", (row["user_id"],))
        return self.json(200, {"ok": True, "message": "密码已更新。请用新密码登录。"})

    def admin_pro_apply(self, d):
        adm = self.require_admin()
        if not adm:
            return
        try:
            aid = int(d.get("id"))
        except (TypeError, ValueError):
            return self.json(400, {"ok": False, "message": "没有这条申请。"})
        action = str(d.get("action", "")).strip()
        row = db().execute("SELECT * FROM pro_applications WHERE id=?", (aid,)).fetchone()
        if not row or row["status"] != "pending":
            return self.json(404, {"ok": False, "message": "没有待处理的申请。"})
        if action == "reject":
            with _write_lock:
                db().execute("UPDATE pro_applications SET status='rejected', handled_at=?, handled_by=? WHERE id=?",
                             (now().isoformat(timespec="seconds"), adm["id"], aid))
            return self.json(200, {"ok": True, "message": "已拒绝，未开通，也没有记一笔付款。"})
        if action != "approve":
            return self.json(400, {"ok": False, "message": "请选择开通或拒绝。"})
        days = 365 if row["period"] == "year" else 30
        chosen = row["plan"] if "plan" in row.keys() and row["plan"] in ("basic", "pro") else "pro"
        label = PLANS[chosen]["label"]
        with _write_lock:
            cur = db().execute("SELECT plan, plan_until FROM users WHERE id=?", (row["user_id"],)).fetchone()
            base = now()
            if cur and cur["plan"] == chosen and cur["plan_until"]:
                try:
                    existing = datetime.fromisoformat(cur["plan_until"])
                    if existing > base:
                        base = existing  # 未到期续费从到期日叠加，不吃剩余天数
                except ValueError:
                    pass
            until = (base + timedelta(days=days)).isoformat(timespec="seconds")
            db().execute("UPDATE users SET plan=?, plan_until=? WHERE id=?", (chosen, until, row["user_id"]))
            db().execute("UPDATE pro_applications SET status='approved', handled_at=?, handled_by=? WHERE id=?",
                         (now().isoformat(timespec="seconds"), adm["id"], aid))
        return self.json(200, {"ok": True, "message": f"已手动开通{label} {days} 天，未记付款。", "plan_until": until})

    def admin_reset_link(self, d):
        """一次性重置链接只出现在管理员这次的返回里，不返回给提交找回申请的人。"""
        adm = self.require_admin()
        if not adm:
            return
        try:
            rid = int(d.get("id"))
        except (TypeError, ValueError):
            return self.json(400, {"ok": False, "message": "没有这条申请。"})
        row = db().execute("SELECT * FROM password_resets WHERE id=? AND status='pending'", (rid,)).fetchone()
        if not row:
            return self.json(404, {"ok": False, "message": "没有待处理的找回申请。"})
        raw = secrets.token_urlsafe(32)
        expires = (now() + timedelta(hours=24)).isoformat(timespec="seconds")
        with _write_lock:
            db().execute("UPDATE password_resets SET status='issued', token_hash=?, expires=? WHERE id=?",
                         (hashlib.sha256(raw.encode()).hexdigest(), expires, rid))
        return self.json(200, {"ok": True, "reset_path": "/reset?token=" + raw, "expires": expires,
                               "message": "链接只显示这一次。请由管理员交给该用户，24 小时内有效，用过即失效。"})

    def usage_notice(self, u, st) -> dict | None:
        if not u:
            return None
        if st["plan"] != "pro" and st["daily_limit"] and st["used_today"] >= st["daily_limit"]:
            return {"message": f"免费体验今天的 {st['daily_limit']} 次已用完，明天零点恢复。想继续用，可以开通专业版或购买报告。", "href": "/order", "cta": "去开通"}
        if st["plan"] == "pro" and st["used_today"] >= st["daily_limit"]:
            return {"message": "今天的 100 次提问已经用完，明天零点恢复。", "href": "/account", "cta": "查看账户"}
        return None

    def expiry_notice(self, u, st) -> dict | None:
        if not u or st["plan"] != "pro" or not u["plan_until"]:
            return None
        try:
            until = datetime.fromisoformat(u["plan_until"])
        except ValueError:
            return None
        days = billmod.reminder_days(until, now().date())
        if days is None:
            return None
        label = until.strftime("%Y-%m-%d")
        return {"days": days, "message": billmod.reminder_text(days, label), "href": "/order?plan=pro", "cta": "去续费"}

    def maybe_expiry_email(self, u, notice: dict | None) -> None:
        if not notice or not u or not u["plan_until"]:
            return
        mailer = mailmod.configured_mailer()
        if mailer is None:
            return
        key = f"pro-{(u['plan_until'] or '')[:10]}-d{notice['days']}"
        with _write_lock:
            cur = db().execute(
                "INSERT OR IGNORE INTO expiry_notices(user_id,notice_key,channel,created_at) VALUES(?,?,?,?)",
                (u["id"], key, "email", now().isoformat(timespec="seconds")))
            if cur.rowcount == 0:
                return
        link = mailmod.public_base() + "/order?plan=pro"
        body = "\n".join(("你好，", "", notice["message"], "", "续费请打开：", link, "", brand()["signature"]))
        try:
            mailer.send(u["email"], brand()["name"] + "专业版即将到期", body)
        except Exception as exc:
            print(f"[mail] 到期提醒未发出：{type(exc).__name__}", file=sys.stderr)

    def _payment_public(self) -> dict:
        row = db().execute("SELECT instructions, image_ext FROM payment_settings WHERE id=1").fetchone()
        instructions = (row["instructions"] if row else "") or ""
        has_qr = bool(row and row["image_ext"] and _payment_file(row["image_ext"]).is_file())
        return {"configured": bool(instructions.strip() or has_qr), "instructions": instructions, "has_qr": has_qr}

    def _order_row(self, row) -> dict:
        labels = {"pending": "待核对", "paid": "已核对到账", "cancelled": "已取消"}
        methods = {"qr": "收款码", "transfer": "银行转账", "other": "其他"}
        return {
            "id": row["id"],
            "order_no": row["order_no"],
            "kind": "报告版" if row["kind"] == "report" else ("专业版年付" if row["quantity"] == 12 else "专业版月付"),
            "kind_code": row["kind"],
            "quantity": row["quantity"],
            "amount_cny": row["amount_cny"],
            "pay_status": labels.get(row["pay_status"], "待核对"),
            "paid": row["pay_status"] == "paid",
            "created_at": (row["created_at"] or "")[:16].replace("T", " "),
            "paid_at": ((row["paid_at"] or "")[:16].replace("T", " ")),
            "pay_method": methods.get(row["pay_method"] or "", ""),
        }

    def create_order(self, d):
        u = self.user()
        if not u:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录后再下单。"})
        kind = str(d.get("kind", "")).strip()
        try:
            quantity = int(d.get("quantity", 1))
        except (TypeError, ValueError):
            quantity = 0
        amount = billmod.order_amount(kind, quantity)
        if amount is None:
            return self.json(400, {"ok": False, "message": "请选择报告份数，或专业版的月付、年付。"})
        created = now()
        order_no = billmod.order_number(created)
        with _write_lock:
            db().execute(
                "INSERT INTO orders(user_id,order_no,kind,quantity,amount_cny,created_at) VALUES(?,?,?,?,?,?)",
                (u["id"], order_no, kind, quantity, amount, created.isoformat(timespec="seconds")))
        pay = self._payment_public()
        return self.json(200, {"ok": True, "message": billmod.ORDER_RECEIVED, "order_no": order_no,
                                "amount_cny": amount, "payment": pay})

    def my_orders(self, u):
        if not u:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        rows = db().execute(
            "SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 50", (u["id"],)).fetchall()
        return self.json(200, {"ok": True, "orders": [self._order_row(row) for row in rows], "payment": self._payment_public()})

    def admin_orders(self):
        adm = self.require_admin()
        if not adm:
            return
        pending = db().execute(
            """SELECT o.*, u.email FROM orders o JOIN users u ON u.id=o.user_id
               WHERE o.pay_status='pending' ORDER BY o.id DESC LIMIT 100""").fetchall()
        horizon = (now() + timedelta(days=7)).isoformat(timespec="seconds")
        current = now().isoformat(timespec="seconds")
        expiring = db().execute(
            """SELECT email, plan_until FROM users
               WHERE plan='pro' AND plan_until IS NOT NULL AND plan_until>=? AND plan_until<=?
               ORDER BY plan_until LIMIT 100""",
            (current, horizon)).fetchall()
        recent = db().execute(
            """SELECT o.*, u.email FROM orders o JOIN users u ON u.id=o.user_id
               ORDER BY o.id DESC LIMIT 80""").fetchall()
        def pack(row):
            item = self._order_row(row)
            item["email"] = row["email"]
            return item
        return self.json(200, {
            "ok": True,
            "pending": [pack(row) for row in pending],
            "expiring": [{"email": row["email"], "plan_until": (row["plan_until"] or "")[:16].replace("T", " ")} for row in expiring],
            "orders": [pack(row) for row in recent],
            "payment": self._payment_public(),
            "disk_reminder": billmod.disk_reminder(CFG["db"], _db_env_set()),
        })

    def admin_order_action(self, d):
        adm = self.require_admin()
        if not adm:
            return
        try:
            oid = int(d.get("id"))
        except (TypeError, ValueError):
            return self.json(400, {"ok": False, "message": "没有这笔订单。"})
        action = str(d.get("action", "")).strip()
        row = db().execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not row or row["pay_status"] != "pending":
            return self.json(404, {"ok": False, "message": "没有待核对的订单。"})
        if action == "cancel":
            with _write_lock:
                db().execute("UPDATE orders SET pay_status='cancelled' WHERE id=? AND pay_status='pending'", (oid,))
            return self.json(200, {"ok": True, "message": "订单已取消，没有开通。"})
        if action != "confirm":
            return self.json(400, {"ok": False, "message": "请确认收款或取消订单。"})
        method = str(d.get("method", "")).strip()
        if method not in ("qr", "transfer", "other"):
            return self.json(400, {"ok": False, "message": "请选择收款码、银行转账或其他。"})
        try:
            amount = int(d.get("amount"))
        except (TypeError, ValueError):
            return self.json(400, {"ok": False, "message": "请填写实收金额。"})
        if amount < 0 or amount > 100000:
            return self.json(400, {"ok": False, "message": "实收金额超出范围。"})
        paid_at = str(d.get("paid_at") or "").strip()
        if paid_at:
            try:
                moment = datetime.fromisoformat(paid_at)
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=CST)
            except ValueError:
                return self.json(400, {"ok": False, "message": "到账时间无法识别。"})
        else:
            moment = now()
        stamp = moment.isoformat(timespec="seconds")
        with _write_lock:
            fresh = db().execute("SELECT * FROM orders WHERE id=? AND pay_status='pending'", (oid,)).fetchone()
            if not fresh:
                return self.json(404, {"ok": False, "message": "没有待核对的订单。"})
            user = db().execute("SELECT * FROM users WHERE id=?", (fresh["user_id"],)).fetchone()
            if fresh["kind"] == "pro":
                base = moment
                if user and user["plan"] == "pro" and user["plan_until"]:
                    try:
                        current_until = datetime.fromisoformat(user["plan_until"])
                        if current_until.tzinfo is None:
                            current_until = current_until.replace(tzinfo=CST)
                        if current_until > moment:
                            base = current_until
                    except ValueError:
                        base = moment
                months = 12 if fresh["quantity"] == 12 else 1
                until = billmod.add_months(base, months).isoformat(timespec="seconds")
                db().execute("UPDATE users SET plan='pro', plan_until=? WHERE id=?", (until, fresh["user_id"]))
            else:
                expires = None
                if fresh["quantity"] == 10:
                    expires = billmod.add_months(moment, 12).isoformat(timespec="seconds")
                add_report_credits(db(), fresh["user_id"], fresh["quantity"], expires_at=expires, source="order")
                until = ""
            db().execute(
                """UPDATE orders SET pay_status='paid', paid_at=?, paid_by=?, pay_method=?, paid_amount=?
                   WHERE id=?""",
                (stamp, adm["id"], method, amount, oid))
            db().execute(
                "INSERT INTO payments(user_id, amount_cny, period, ts) VALUES(?,?,?,?)",
                (fresh["user_id"], amount, fresh["kind"], stamp))
        return self.json(200, {"ok": True, "message": "已核对到账并开通。", "plan_until": until[:16].replace("T", " ")})

    def admin_payment_save(self, d):
        adm = self.require_admin()
        if not adm:
            return
        instructions = str(d.get("instructions", "")).strip()[:800]
        image = d.get("qr")
        ext = None
        blob = None
        if image:
            parsed = _payment_image(image)
            if parsed is None:
                return self.json(400, {"ok": False, "message": "收款码请上传 PNG 或 JPEG，不超过 200KB。"})
            blob, ext = parsed
        with _write_lock:
            current = db().execute("SELECT image_ext FROM payment_settings WHERE id=1").fetchone()
            keep = current["image_ext"] if current else ""
            if blob is not None:
                path = _payment_file(ext)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(blob)
                if keep and keep != ext:
                    old = _payment_file(keep)
                    if old != path and old.is_file():
                        old.unlink()
                keep = ext
            elif d.get("clear_qr") is True and keep:
                old = _payment_file(keep)
                if old.is_file():
                    old.unlink()
                keep = ""
            db().execute(
                """INSERT INTO payment_settings(id, instructions, image_ext, updated_at) VALUES(1,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET instructions=excluded.instructions, image_ext=excluded.image_ext,
                   updated_at=excluded.updated_at""",
                (instructions, keep, now().isoformat(timespec="seconds")))
        return self.json(200, {"ok": True, "message": "付款方式已保存。", "payment": self._payment_public()})

    def payment_qr(self, u):
        if not u:
            return self.json(401, {"ok": False, "message": "请先登录。"})
        row = db().execute("SELECT image_ext FROM payment_settings WHERE id=1").fetchone()
        if not row or not row["image_ext"]:
            return self.error_page(404, "还没有收款码", "管理员还没有放上收款码。")
        path = _payment_file(row["image_ext"])
        if not path.is_file():
            return self.error_page(404, "还没有收款码", "管理员还没有放上收款码。")
        kind = "image/png" if row["image_ext"] == "png" else "image/jpeg"
        return self.send(200, path.read_bytes(), kind)

    def google_start(self):
        creds = googlemod.credentials()
        if not creds:
            return self.redirect("/login")
        client_id, _secret = creds
        state = secrets.token_urlsafe(24)
        nonce = secrets.token_urlsafe(24)
        nxt = _safe_next((parse_qs(urlparse(self.path).query).get("next") or ["/account"])[0])
        exp = int(time.time()) + 600
        payload = f"{state}|{nonce}|{exp}|{nxt}"
        signed = payload + "." + hmac.new(CFG["secret"].encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        redirect_uri = self.origin() + "/auth/google/callback"
        url = googlemod.authorize_url(redirect_uri, state, nonce, client_id)
        return self.redirect_cookie(url, self.cookie("gq_oauth", signed, 600))

    def google_callback(self):
        creds = googlemod.credentials()
        if not creds:
            return self.redirect("/login")
        query = parse_qs(urlparse(self.path).query)
        code = (query.get("code") or [""])[0]
        state = (query.get("state") or [""])[0]
        jar = self.cookies()
        raw = jar["gq_oauth"].value if "gq_oauth" in jar else ""
        parsed = _read_oauth_cookie(raw)
        clear = self.cookie("gq_oauth", "", 0)
        if not parsed or not code or not state or not hmac.compare_digest(parsed["state"], state):
            return self.redirect_cookie("/login?google=state", clear)
        client_id, client_secret = creds
        try:
            identity = googlemod.exchange_code(code, self.origin() + "/auth/google/callback", parsed["nonce"], client_id, client_secret)
        except googlemod.GoogleAuthError as exc:
            code_name = exc.code if exc.code in ("unverified", "state") else "failed"
            print(f"[google] 登录没有完成：{code_name}", file=sys.stderr)
            return self.redirect_cookie("/login?google=" + code_name, clear)
        email = identity["email"]
        row = db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if row:
            if int(row["email_verified"] if "email_verified" in row.keys() else 1) == 0:
                with _write_lock:
                    db().execute("UPDATE users SET email_verified=1 WHERE id=?", (row["id"],))
            user_id = row["id"]
        else:
            salt, hashed = hash_pw(secrets.token_urlsafe(32))
            created = now()
            with _write_lock:
                cur = db().execute(
                    """INSERT INTO users(email,pw_salt,pw_hash,created_at,trial_ends,consent_at,consent_version,email_verified,method)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (email, salt, hashed, created.isoformat(timespec="seconds"),
                     (created + timedelta(days=TRIAL_DAYS)).isoformat(timespec="seconds"),
                     created.isoformat(timespec="seconds"), POLICY_VERSION, 1, "google"))
                user_id = cur.lastrowid
                add_report_credits(db(), user_id, 1, source="signup")
            event(self.visitor(), user_id, "funnel", "完成注册")
        orgmod.attach_user(db(), email, user_id)
        self._grant_listed_pro(email, user_id)
        return self.redirect_cookie(parsed["next"], clear, self.start_session(user_id))

    def redirect_cookie(self, to: str, *cookie_headers: str | list):
        extra = []
        for item in cookie_headers:
            if isinstance(item, list):
                extra.extend(item)
            elif item:
                extra.append(("Set-Cookie", item))
        self.send(302, b"", "text/plain", [("Location", to), *extra])

    def track(self, d):
        names = {"pricing_view": "定价区", "pro_click": "付费页（点击开通专业版）", "free_cta": "点击免费注册"}
        name = names.get(str(d.get("name")))
        if name:
            u = self.user()
            event(self.visitor(), u["id"] if u else None, "page", name)
        return self.json(200, {"ok": True})

    # ---- gate: login + daily quota (server side). 免费档每天 5 次（全市场），专业版 100 次合计。
    def gate(self, kind: str):
        u = self.user()
        if not u:
            self.json(401, {"ok": False, "error": "login_required", "message": "请先登录或注册后再使用问答和测算。注册送 1 份报告额度。"})
            return None
        with _write_lock:
            st = self.status(u)
            if kind == "benefit" and st["plan"] != "pro":
                self.json(403, {"ok": False, "error": "pro_only",
                                "message": "利益演示是专业版功能。" + UPGRADE_HINT,
                                "offer": PLAN_OFFER, "contact_path": "/order",
                                "contact_label": "去开通"})
                return None
            if st["used_today"] >= st["daily_limit"]:
                if st["plan"] == "pro":
                    message = f"今天的 {st['daily_limit']} 次已用完（问答和测算合计），明天 00:00（北京时间）恢复。"
                else:
                    message = (f"免费体验今天的 {st['daily_limit']} 次已用完（全市场 86 家/3,545 款），明天 00:00（北京时间）恢复。"
                               + UPGRADE_HINT)
                self.json(429, {"ok": False, "error": "daily_limit", "message": message,
                                "used_today": st["used_today"], "daily_limit": st["daily_limit"],
                                "upgrade_hint": None if st["plan"] == "pro" else UPGRADE_HINT,
                                "href": "/order", "contact_path": "/order", "contact_label": "去开通"})
                return None
            db().execute("INSERT INTO usage(user_id,day,kind,ts) VALUES(?,?,?,?)", (u["id"], today(), kind, now().isoformat()))
            if kind == "chat":
                orgmod.bump(db(), u["id"], "clause", today())
        return u

    def chat(self, d):
        raw = d.get("question", "")
        if not isinstance(raw, str):
            raw = "" if raw is None else str(raw)
        if len(raw.strip()) > QUESTION_MAX:
            return self.json(400, {"ok": False, "message": f"问题不能超过 {QUESTION_MAX} 字，请缩短后再发送。"})
        q = raw.strip()
        u = self.user()
        if not u:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录或注册后再使用问答和测算。"})
        if len(q) < 2:
            return self.json(400, {"ok": False, "message": "请输入问题。"})
        uid = u["id"]
        with _clarify_guard:
            pending = _pending_clarify.get(uid)
            if pending and time.monotonic() - pending[2] > _CLARIFY_TTL:
                pending = None
                _pending_clarify.pop(uid, None)
        if pending and _is_confirmation(q):
            q = pending[1] + " " + pending[0]
            with _clarify_guard:
                _pending_clarify.pop(uid, None)
        elif pending:
            with _clarify_guard:
                _pending_clarify.pop(uid, None)
        allowed = self.allowed(u)
        res = CAT.index.search(q, top_k=4, allowed=allowed)
        if res.get("clarify"):
            if res.get("clarify_product"):
                with _clarify_guard:
                    _pending_clarify[uid] = (res["clarify_product"], q, time.monotonic())
            st = self.status(u)
            return self.json(200, {"ok": True, "counted": False, "mode": "clarify", "product": None, "passages": [],
                                   "answer": res["clarify"],
                                   "notes": ["名称接近但不是精确匹配，先确认产品，不把回答限定在这一款。回“是”就按这款算。"],
                                   "used_today": st["used_today"], "daily_limit": st["daily_limit"],
                                   "disclaimer": "内容仅供查询参考，不构成投保建议。"})
        hits = res["hits"]
        if not hits:
            st = self.status(u)
            if looks_offtopic(q, hits):
                answer = "这像是寒暄，或和保险条款无关。这次不计入今天的次数。可以问某款产品的保障计划、等待期、责任免除或退保。"
            else:
                answer = "在可查询的产品资料里没有找到相关段落。这次不计入今天的次数。请换个说法，或在问题里写上完整的产品名称。"
            return self.json(200, {"ok": True, "counted": False, "mode": "none", "product": None, "passages": [],
                                   "answer": answer, "notes": [], "used_today": st["used_today"], "daily_limit": st["daily_limit"],
                                   "disclaimer": "内容仅供查询参考，不构成投保建议。"})
        u = self.gate("chat")
        if not u:
            return
        passages = []
        for i, (score, p) in enumerate(hits, 1):
            m = CAT.by_name.get(p.product, {})
            url = m.get("manual_url") if p.doctype == "产品说明书" else m.get("clause_url")
            passages.append({"n": i, "product": p.product, "insurer": m.get("insurer", ""), "doctype": p.doctype,
                             "section": p.section, "field": p.field, "from_fields": p.is_field,
                             "excerpt": p.excerpt(700), "url": url or "", "score": round(score, 2)})
        notes = []
        if not res["product"]:
            notes.append(f"没有识别到具体产品名称。{PLANS[self.plan_of(u)]['label']}可查询 {len(allowed)} 款产品，可在左侧列表点选产品名后再问。")
        if self.plan_of(u) == "free" and asked_fields(q):
            notes.append("专业版工作台另有「责任免除 / 给付比例」要点入口（已整理要点覆盖部分产品），按产品整理并附出处。")
        if self.plan_of(u) == "free":
            outside = [name for name in CAT.by_name if name and name in q and name not in allowed]
            if outside:
                notes.append(f"「{outside[0]}」还没有入库，暂时查不到条款原文。")
        answer = llm_answer(q, hits)
        mode = "llm" if answer else "excerpt"
        if answer:
            reviewed = review_citations(answer, [p.body for _score, p in hits])
            answer = reviewed["answer"]
            if reviewed["action"] == "downgrade":
                mode = "excerpt"
            elif reviewed["action"] == "annotate":
                mode = "annotated"
        if not answer:
            answer = "以下是检索到的条款 / 说明书原文段落（未调用模型，直接展示原文）："
        event(self.visitor(), u["id"], "feature", "条款 / 说明书问答", f"{res['product'] or '未识别产品'} · {question_type(q)}")
        st = self.status(u)
        return self.json(200, {"ok": True, "counted": True, "answer": answer, "mode": mode, "product": res["product"],
                               "passages": passages, "notes": notes, "used_today": st["used_today"],
                               "daily_limit": st["daily_limit"],
                               "disclaimer": "内容摘自保险公司公开披露的条款与产品说明书，仅供查询参考，不构成投保建议，以保险合同条款为准。"})

    def pro_fields(self, u):
        """专业版专用：按产品返回整理好的「责任免除」「给付比例」要点和出处。免费版不提供这个入口。
        只是查看已整理的要点，不计入每日问答 / 测算次数。"""
        if not u:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        if self.plan_of(u) != "pro":
            return self.json(403, {"ok": False, "error": "pro_only", "message": "「责任免除 / 给付比例」要点是专业版功能。"})
        q = parse_qs(urlparse(self.path).query)
        pid = (q.get("product_id") or [""])[0]
        allowed = self.allowed(u)
        if not pid:
            items = [{"id": m["product_id"], "name": m["product_name"], "insurer": m["insurer"], "category": m["category"],
                      "exclusion": m["exclusion_status"], "ratio": m["ratio_status"]}
                     for m in CAT.rows.values() if m["product_name"] in allowed]
            return self.json(200, {"ok": True, "products": items})
        m = CAT.rows.get(pid)
        if not m or m["product_name"] not in allowed:
            return self.json(404, {"ok": False, "message": "没有这款产品，或它还没有入库。"})
        groups = field_groups(pid, m)
        event(self.visitor(), u["id"], "feature", "专业版要点", m["product_name"][:40])
        return self.json(200, {"ok": True, "product": {"id": pid, "name": m["product_name"], "insurer": m["insurer"],
                                                         "category": m["category"], "filing_no": m["filing_no"],
                                                         "exclusion_status": m["exclusion_status"], "ratio_status": m["ratio_status"]},
                               "exclusion": groups["责任免除"], "ratio": groups["给付比例"],
                               "disclaimer": "要点摘自保险公司公开披露的产品说明书 / 保险条款，仅供查询参考，以保险合同条款为准。"})

    def pro_compare(self, u):
        """专业版专用：选 2~3 款已入库产品，并排返回各自的「责任免除」「给付比例」要点、保险公司和官方出处。
        要点全部来自已入库的要点文件，不生成、不改写；没有的项如实标注。
        和 /api/pro/fields 一致，只是查看，不计入每日问答 / 测算次数。"""
        if not u:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        if self.plan_of(u) != "pro":
            return self.json(403, {"ok": False, "error": "pro_only", "message": "「产品对比」是专业版功能。"})
        q = parse_qs(urlparse(self.path).query)
        ids = []
        for part in ",".join(q.get("ids") or []).split(","):
            part = part.strip()
            if part and part not in ids:
                ids.append(part)
        if not 2 <= len(ids) <= 3:
            return self.json(400, {"ok": False, "error": "bad_count", "message": "请选择 2 到 3 款不同的产品进行对比。"})
        allowed = self.allowed(u)
        cols = []
        for pid in ids:
            m = CAT.rows.get(pid)
            if not m or m["product_name"] not in allowed:
                return self.json(404, {"ok": False, "message": "有产品不存在，或还没有入库。"})
            g = field_groups(pid, m)
            cols.append({"product": {"id": pid, "name": m["product_name"], "insurer": m["insurer"], "category": m["category"],
                                     "filing_no": m["filing_no"], "clause_url": m["clause_url"], "manual_url": m["manual_url"],
                                     "exclusion_status": m["exclusion_status"], "ratio_status": m["ratio_status"]},
                         "exclusion": g["责任免除"], "ratio": g["给付比例"],
                         "exclusion_note": "" if g["责任免除"] else MISSING_NOTE,
                         "ratio_note": "" if g["给付比例"] else MISSING_NOTE,
                         "benefit": benmod.summary(BENEFIT, pid),
                         "benefit_note": "" if pid in BENEFIT else BENEFIT_SUPPLEMENT,
                         "clause": summod.load_clause(ROOT, pid)})
        event(self.visitor(), u["id"], "feature", "专业版产品对比", " | ".join(c["product"]["name"][:20] for c in cols))
        conds = {(c["benefit"]["condition"]["age"], c["benefit"]["condition"]["gender"], c["benefit"]["condition"]["pay_years"])
                 for c in cols if c["benefit"]}
        with_b = sum(1 for c in cols if c["benefit"])
        bnote = ("所选产品都没有可展示的现金价值表，利益指标数据补充中。" if not with_b else
                 "利益指标为各产品说明书示例条件下的数据；" + ("示例年龄、性别、交费期相同，内部收益率可并排参考（保额、保费不同不影响收益率）。"
                                         if len(conds) == 1 and with_b > 1 else "只有部分产品有数据，或示例条件不同，不能直接横比。"))
        payload = {"ok": True, "columns": cols,
                   "benefit_same_condition": len(conds) == 1 and with_b == len(cols),
                   "benefit_note": bnote, "benefit_defs": [benmod.IRR_DEF, benmod.GOLD_DEF],
                   "disclaimer": "要点摘自保险公司公开披露的产品说明书 / 保险条款，仅供查询参考，不构成投保建议，以保险合同条款为准。"
                                 "利益指标为本工具按说明书现金价值计算，仅供查询参考。"}
        if summod.ENABLED:
            payload["summary"] = summod.summarize(cols)
        return self.json(200, payload)

    # ---- 第一批报告：一句话直出（详情 / 对比 / 筛选 / 话术 / 信托骨架）
    def _classify_intent(self, question: str) -> dict:
        """优先用 hengce_core.intent9.classify（并行任务模块，接口见任务约定）；
        文件尚不存在或调用失败时用本地关键词兜底，接口形状一致。"""
        try:
            from hengce_core import intent9 as intent9mod
            result = intent9mod.classify(question)
            if isinstance(result, dict) and result.get("intent"):
                return result
        except Exception:
            pass
        q = question
        base = {"label": "", "branch": "", "needs_clarification": False,
                "clarifying_question": "", "rationale": "本地关键词兜底（intent9 未就绪）",
                "refusal_redirect": ""}
        if re.search(r"推荐.{0,6}买|买哪个好|哪款最好|(?<!非)保证收益|稳赚|必赔|收益最高", q):
            return {**base, "intent": "global_refusal", "label": "全局拒答",
                    "refusal_redirect": "这类问题我不能直接回答。可以改问：「某款产品的责任免除和给付比例要点是什么？」或「把这几款产品并排对比事实差异」。"}
        if "信托" in q:
            return {**base, "intent": "insurance_trust", "label": "保险金信托"}
        if re.search(r"话术|怎么跟客户说|异议|销售支持", q):
            return {**base, "intent": "sales_support", "label": "销售支持"}
        if re.search(r"对比|比较|区别|差异", q):
            return {**base, "intent": "clause_compare", "label": "条款对比"}
        if re.search(r"有哪些|筛选|列表|找.{0,4}险", q):
            return {**base, "intent": "product_research", "label": "产品研究", "branch": "screen"}
        if re.search(r"详情|报告|介绍|怎么样|分析|要点", q):
            return {**base, "intent": "product_research", "label": "产品研究", "branch": "detail"}
        return {**base, "intent": "other", "label": "其他", "needs_clarification": True,
                "clarifying_question": "你想查哪款产品的详情、对比哪几款，还是先按险种筛选产品列表？"}

    def _match_products(self, question: str, allowed: set) -> tuple[list, list]:
        """从问题里匹配库内产品名（全名包含匹配 + 去公司前缀、去括号及险种后缀的简称匹配）。
        返回 (库内命中行, 未入库命中行)，按出现位置排序。
        同一位置只保留最长的命中：短名是长名的子串时不算独立命中
        （如「重大疾病保险」藏在「中英人寿爱守护C款重大疾病保险」里）。"""
        matched, outside = [], []
        for m in CAT.rows.values():
            name = m["product_name"]
            if not name:
                continue
            pos = question.find(name)
            span = len(name)
            if pos < 0 and m["product_id"] in question:
                pos = question.find(m["product_id"])
                span = len(m["product_id"])
            if pos < 0:
                core = name
                for prefix in (m["insurer"], m["insurer"].removesuffix("有限公司"),
                               m["insurer"].removesuffix("股份有限公司"), m["insurer"][:4]):
                    if prefix and core.startswith(prefix):
                        core = core[len(prefix):]
                        break
                core = re.sub(r"（[^）]*）", "", core)
                core = re.sub(r"(款终身寿险|终身寿险|定期寿险|终身重疾险|重大疾病保险|医疗保险|养老年金保险|终身年金保险|年金保险|终身护理保险|护理保险|意外伤害保险|两全保险|人寿保险|保险)$", "", core)
                if len(core) >= 4:
                    pos = question.find(core)
                    span = len(core)
            if pos < 0:
                continue
            (matched if name in allowed else outside).append((pos, -len(name), span, m))
        matched.sort(key=lambda t: (t[0], t[1]))
        outside.sort(key=lambda t: (t[0], t[1]))
        return _drop_contained(matched), _drop_contained(outside)

    def _report_download(self, user, kind: str, ids: list):
        """详情 / 对比报告下载：与 gap_pdf 同口径门控——¥39 报告额度（同输入
        hash 不重复扣）、专业版公平使用 60 份/月（沿用 usage kind='pdf' 计数）。"""
        input_hash = hashlib.sha256(
            (kind + ":" + ",".join(sorted(ids))).encode("utf-8")).hexdigest()
        is_pro, already, credits = self._report_state(user["id"], input_hash)
        if not is_pro and not already and credits < 1:
            return self.json(402, {"ok": False, "error": "report_required",
                                   "message": "报告额度已用完。" + UPGRADE_HINT,
                                   "offer": PLAN_OFFER, "upgrade_hint": UPGRADE_HINT,
                                   "contact_path": "/pricing"})
        if is_pro and not already:
            month = now().strftime("%Y-%m")
            used_month = db().execute(
                "SELECT COALESCE(SUM(count),0) FROM usage_counts WHERE user_id=? AND kind='pdf' AND substr(day,1,7)=?",
                (user["id"], month)).fetchone()[0]
            if int(used_month or 0) >= PRO_REPORT_MONTHLY_LIMIT:
                return self.json(429, {"ok": False, "error": "fair_use_limit",
                                       "message": f"专业版报告不限份，公平使用上限 {PRO_REPORT_MONTHLY_LIMIT} 份/月，本月已达上限。如需更高额度请联系我们。"})
        if kind == "compare":
            stopped = [CAT.rows[pid]["product_name"] for pid in ids
                       if not statusmod.is_comparable(CAT.rows[pid].get("sales_state") or "")]
            if stopped:
                return self.json(409, {"ok": False, "error": "off_sale_excluded",
                                       "message": "已停售产品不进入对比结果（条款问答仍可查）："
                                                  + "、".join(stopped)})
        groups = {pid: field_groups(pid, CAT.rows[pid]) for pid in ids}
        summaries = {pid: benmod.summary(BENEFIT, pid) for pid in ids}
        with CAT._lock:  # 只在生成报告查目录库时持锁；field_groups 已在锁外取好
            if kind == "detail":
                report = reportmod.detail_report(
                    CAT._conn, ids[0], groups[ids[0]], benefit_summary=summaries[ids[0]])
            else:
                report = reportmod.compare_report(
                    CAT._conn, ids, field_groups_by_pid=groups, benefit_summaries=summaries)
        if not report.review["ok"]:
            return self.json(500, {"ok": False, "error": "consumer_review_failed",
                                   "message": "报告未通过合规检查，未发布、未扣额度。"})
        with _write_lock:
            is_pro, already, _credits = self._report_state(user["id"], input_hash)
            if not self._charge_report(user["id"], input_hash, is_pro, already):
                return self.json(402, {"ok": False, "error": "report_required",
                                       "message": "报告额度已用完。" + UPGRADE_HINT,
                                       "offer": PLAN_OFFER})
            orgmod.bump(db(), user["id"], "pdf", today())
        event(self.visitor(), user["id"], "feature",
              "产品详情报告" if kind == "detail" else "产品对比报告",
              " | ".join(CAT.rows[pid]["product_name"][:20] for pid in ids))
        filename = f"zhiquan-{kind}-" + "-".join(ids) + ".html"
        return self.send(200, report.encode("utf-8"), "text/html; charset=utf-8",
                         [("Content-Disposition", f'attachment; filename="{filename}"'),
                          ("X-Consumer-Review-Findings",
                           str(len(report.review["findings"])))])

    def sample_report(self, kind: str):
        """免登录完整示例：真实库产品动态生成（数字可复算），标示例，底部一键生成自己的。
        示例不扣额度；生成自己的报告才走 ¥39 额度 / 专业版不限份门控。"""
        ids = ["HC-F30-01"] if kind == "detail" else ["HC-F30-01", "HC-F30-02"]
        groups = {pid: field_groups(pid, CAT.rows[pid]) for pid in ids}
        summaries = {pid: benmod.summary(BENEFIT, pid) for pid in ids}
        with CAT._lock:
            if kind == "detail":
                report = reportmod.detail_report(
                    CAT._conn, ids[0], groups[ids[0]], benefit_summary=summaries[ids[0]])
            else:
                report = reportmod.compare_report(
                    CAT._conn, ids, field_groups_by_pid=groups, benefit_summaries=summaries)
        if not report.review["ok"]:
            return self.error_page(500, "示例报告暂不可用", "示例未通过合规检查，未发布。")
        names = "、".join(CAT.rows[pid]["product_name"] for pid in ids)
        ask = (f"生成{CAT.rows[ids[0]]['product_name']}的产品详情报告" if kind == "detail"
               else f"对比{CAT.rows[ids[0]]['product_name']}和{CAT.rows[ids[1]]['product_name']}，生成产品对比报告")
        crumb_label = "产品详情报告" if kind == "detail" else "产品对比报告"
        breadcrumb = (
            '<nav aria-label="面包屑" style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;'
            'margin:0 0 14px;font-size:14px;color:#57635c">'
            '<a href="/" style="color:#17352c;font-weight:600;text-decoration:none">首页</a><span>›</span>'
            '<a href="/examples" style="color:#17352c;font-weight:600;text-decoration:none">示例报告</a><span>›</span>'
            f'<span aria-current="page">{crumb_label}</span></nav>'
            '<p style="margin:0 0 16px"><a href="/examples" style="display:inline-block;padding:10px 20px;'
            'border:1px solid #17352c;border-radius:999px;color:#17352c;font-weight:700;text-decoration:none;'
            'background:#fff">← 返回示例报告选择</a></p>')
        back_bottom = (
            '<p style="margin:22px 0 6px"><a href="/examples" style="display:inline-block;padding:10px 20px;'
            'border:1px solid #17352c;border-radius:999px;color:#17352c;font-weight:700;text-decoration:none;'
            'background:#fff">← 返回示例报告选择，看其他报告</a></p>')
        banner = (
            '<div style="background:#17352c;color:#f1ecdf;padding:14px 18px;border-radius:10px;margin:0 0 18px">'
            '<b>完整示例 · 免登录</b>　这是用真实库产品生成的示例报告：'
            f'{names}。数字来自已入库条款原文与整理要点，可按出处复算；不是虚构数字。'
            '生成你自己的报告时才用报告额度（¥39/份，注册送 1 份；专业版不限份，公平使用 60 份/月）。</div>')
        cta = (
            '<section style="background:#17352c;color:#f1ecdf;padding:22px;border-radius:12px;margin:28px 0 8px;text-align:center">'
            '<h2 style="color:#f1ecdf;margin:0 0 8px">一键生成你自己的报告</h2>'
            '<p style="margin:0 0 14px">登录后一句话说清产品名即可；未登录会先引导注册/登录，登录后直达输入框。'
            '全市场 86 家 / 3,545 款都可用注册赠送额度生成；报告份数、贴牌与专业功能为付费墙。</p>'
            f'<a href="/app?ask={quote(ask, safe="")}" style="display:inline-block;background:#c9a45c;color:#241a05;'
            'font-weight:700;padding:12px 26px;border-radius:999px;text-decoration:none">生成我的报告</a>'
            '　<a href="/pricing" style="color:#f1ecdf">看定价</a></section>')
        preview_src = ("/media/report-detail-preview.png?v=20261221d" if kind == "detail"
                       else "/media/report-compare-preview.png?v=20261221d")
        preview_alt = ("产品详情报告预览：KPI 卡、同类均值与免责标红" if kind == "detail"
                       else "产品对比报告预览：两款 KPI、全维度事实表与差异高亮")
        preview = (
            '<figure style="margin:0 0 18px"><img src="' + preview_src + '" width="1280" height="860" '
            'alt="' + preview_alt + '" style="width:100%;height:auto;display:block;border:1px solid #e5dfd3;border-radius:10px"/>'
            '<figcaption style="font-size:13px;color:#57635c;margin-top:6px">报告预览（首屏样子）· 下方就是这份示例报告的完整版，和下面完整版数字一致。</figcaption></figure>')
        html_text = str(report)
        html_text = html_text.replace("<main>", "<main>" + breadcrumb + banner + preview, 1) if "<main>" in html_text else breadcrumb + banner + preview + html_text
        if "</main>" in html_text:
            html_text = html_text.replace("</main>", cta + back_bottom + "</main>", 1)
        else:
            html_text = html_text.replace("</body>", cta + back_bottom + "</body>", 1)
        title = "产品详情报告示例" if kind == "detail" else "产品对比报告示例"
        html_text = html_text.replace("<title>", f"<title>{title} · ", 1)
        return self.send(200, html_text.encode("utf-8"), "text/html; charset=utf-8")

    def report_detail_get(self, u):
        if not u:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        pid = (parse_qs(urlparse(self.path).query).get("product_id") or [""])[0]
        m = CAT.rows.get(pid)
        if not m or m["product_name"] not in self.allowed(u):
            return self.json(404, {"ok": False, "message": "没有这款产品，或它不在你的可用库内。"})
        return self._report_download(u, "detail", [pid])

    def report_compare_get(self, u):
        if not u:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        q = parse_qs(urlparse(self.path).query)
        ids = []
        for part in ",".join(q.get("ids") or []).split(","):
            part = part.strip()
            if part and part not in ids:
                ids.append(part)
        if not 2 <= len(ids) <= 3:
            return self.json(400, {"ok": False, "error": "bad_count",
                                   "message": "请选择 2 到 3 款不同的产品进行对比。"})
        allowed = self.allowed(u)
        if any(pid not in CAT.rows or CAT.rows[pid]["product_name"] not in allowed for pid in ids):
            return self.json(404, {"ok": False, "message": "有产品不存在，或不在你的可用库内。"})
        return self._report_download(u, "compare", ids)

    def report_ask(self, data: dict):
        """一句话直出：POST /api/report/ask {question}，登录后。
        详情 / 对比返回可下载 HTML；筛选 / 话术 / 信托 / 拒答 / 其他返回 JSON。"""
        user = self.user()
        if not user:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        question = str(data.get("question") or "").strip()
        if not question:
            return self.json(400, {"ok": False, "message": "请先写一句话问题。"})
        if len(question) > 1000:
            return self.json(400, {"ok": False, "message": "问题太长，请缩短到 1000 字以内。"})
        cls = self._classify_intent(question)
        intent = str(cls.get("intent") or "")
        label = str(cls.get("label") or "")
        branch = str(cls.get("branch") or "")
        key = f"{intent} {label} {branch}".lower()
        meta = {"ok": True, "intent": intent, "label": label, "branch": branch,
                "ai_label": reviewmod.AI_LABEL, "disclaimer": reviewmod.DISCLAIMER}

        if "refus" in key or "拒答" in key:
            return self.json(200, {**meta, "refused": True,
                                   "message": cls.get("refusal_redirect") or
                                   "这类问题我不能直接回答。可以改问某款产品的责任免除、给付比例要点，或把几款产品并排对比事实差异。"})
        if intent == "benefit_calc":
            mode = "benefit"
        elif re.search(r"保单整理|整理.{0,6}保单|保障年检|保单年检|年检报告", question):
            mode = "policy"
        elif re.search(r"税优|双额度|个人养老金.{0,12}(省|税|额度)|个养.{0,12}(省|税)", question) \
                and not re.search(r"(找|筛|列|哪些|有没有).{0,14}(税优|识别码)", question):
            mode = "tax"
        elif "compare" in key or "对比" in key:
            mode = "compare"
        elif branch == "screen" or "screen" in key or "筛选" in key:
            mode = "screen"
        elif "trust" in key or "信托" in key:
            mode = "trust"
        elif "sales" in key or "销售" in key:
            mode = "sales"
        elif branch == "detail" or "detail" in key or "product" in key or "产品研究" in key:
            mode = "detail"
        else:
            mode = "other"

        if mode in ("sales", "trust", "tax", "policy", "benefit") and self.plan_of(user) != "pro":
            names = {"sales": "话术库", "trust": "保险金信托", "tax": "税优双额度测算",
                     "policy": "保单整理 / 家庭保障年检", "benefit": "收益演算"}
            return self.json(403, {**meta, "ok": False, "error": "pro_only",
                                   "message": f"「{names[mode]}」是专业版功能。" + UPGRADE_HINT,
                                   "offer": PLAN_OFFER, "contact_path": "/pricing",
                                   "contact_label": "查看专业版"})
        if mode in ("detail", "compare"):
            allowed = self.allowed(user)
            matched, outside = self._match_products(question, allowed)
            if not matched and outside:
                return self.json(200, {**meta, "ok": False, "error": "not_in_library",
                                       "message": f"「{outside[0]['product_name']}」还没有入库，暂时生成不了报告。可以换一款已入库产品（全市场 86 家/3,545 款都可生成）。"})
            need = 1 if mode == "detail" else 2
            if len(matched) < need:
                ask = str(cls.get("clarifying_question") or "").strip()
                if not ask or (mode == "compare" and matched):
                    ask = ("请补上要对比的另一款产品全名，我再生成对比报告。" if matched else
                           "请告诉我产品全名（保险公司 + 产品名），我再生成报告。")
                return self.json(200, {**meta, "needs_clarification": True,
                                       "clarifying_question": ask})
            ids = [m["product_id"] for m in matched[:1 if mode == "detail" else 3]]
            return self._report_download(user, mode, ids)

        if mode == "benefit":
            return self._benefit_ask(user, question, cls, meta)

        if mode == "screen":
            allowed = self.allowed(user)
            category = ""
            for keyword, cat in (("重疾", "重疾"), ("百万医疗", "医疗"), ("医疗", "医疗"),
                                 ("养老金", "年金"), ("年金", "年金"), ("寿险", "寿险"),
                                 ("意外", "意外"), ("护理", "护理"), ("两全", "两全")):
                if keyword in question:
                    category = cat
                    break
            rows = [m for m in CAT.rows.values() if m["product_name"] in allowed
                    and statusmod.is_comparable(m.get("sales_state") or "")
                    and (not category or m["category"] == category)]
            insurer_hit = next((m["insurer"] for m in rows
                                if m["insurer"] and m["insurer"][:4] in question), "")
            if insurer_hit:
                rows = [m for m in rows if m["insurer"] == insurer_hit]
            rows.sort(key=lambda m: (m["insurer"], m["product_name"]))
            items = [{"id": m["product_id"], "name": m["product_name"],
                      "insurer": m["insurer"], "category": m["category"],
                      "sales_status": statusmod.state_label(m)}
                     for m in rows[:20]]
            return self.json(200, {**meta, "category": category, "total": len(rows),
                                   "products": items,
                                   "note": "免费列表，只列事实；点名一款可生成详情报告（报告版 ¥39/份，专业版不限份）。"
                                           if category else
                                           "未识别到险种关键词，先列可用库前 20 款；补上险种（如重疾、医疗、年金）可缩小范围。"})
        if mode == "sales":
            result = salesmod.generate(question)
            return self.json(200, {**meta, **result,
                                   "review_findings": len(result.get("review_findings") or [])})
        if mode == "trust":
            result = trustmod.answer(question)
            return self.json(200, {**meta, **result,
                                   "review_findings": len(result.get("review_findings") or [])})
        if mode == "tax":
            result = taxmod.parse_question(question)
            return self.json(200, {**meta, **result})
        if mode == "policy":
            kind = "annual" if re.search(r"年检", question) else "organize"
            # 不存敏感数据版：当场生成、不落库，previous 不保存跨次数据。
            result = policymod.generate(question, kind)
            return self.json(200, {**meta, **result,
                                   "review_findings": len(result.get("review_findings") or [])})
        entry = "/app"
        for keyword, path in (("家庭", "/gap"), ("缺口", "/gap"), ("保障规划", "/gap"),
                              ("条款", "/library"), ("理赔", "/library"), ("核保", "/library"),
                              ("保险公司", "/insurers")):
            if keyword in key or keyword in question:
                entry = path
                break
        return self.json(200, {**meta, "entry": entry,
                               "message": f"已识别意图「{label or intent or '其他'}」，对应入口：{entry}。",
                               "needs_clarification": bool(cls.get("needs_clarification")),
                               "clarifying_question": cls.get("clarifying_question") or ""})

    def _benefit_ask(self, user, question, cls, meta):
        """收益演算意图（2026-12-31 规格）：参数齐按现金价值表算；缺参数反问，
        不猜不默认；无公开现金价值表直说算不了；保证/非保证分开列示；
        两款逐款算、不推荐；收益排名类问题只说明逐款按表算。"""
        from hengce_core import intent9 as intent9mod
        kind = str(cls.get("benefit_kind") or "single")
        params = intent9mod.benefit_params(question)
        if kind == "screen_neutral":
            return self.json(200, {**meta, "benefit_kind": kind, "no_recommendation": True,
                                   "message": "收益率不能这样直接比，也不推荐具体产品：没有一张全市场收益榜。每款产品的收益都要按它自己的现金价值表逐款算。告诉我产品全名和年龄、性别、年交保费、交费期，我按表帮你算这款的。",
                                   "disclaimer": benmod.DISCLAIMER})
        # 单位换算：换算倍数只看表头单位和保额，不用等其他参数。
        unit_note = ""
        if kind == "unit_convert" and params.get("stated_unit") and params.get("sum_assured"):
            unit, amount = params["stated_unit"], params["sum_assured"]
            if amount % unit == 0:
                unit_note = f"表头每{unit}元保额，你的保额{amount}元是表上数字的 {amount // unit} 倍。"
            else:
                unit_note = f"表头每{unit}元保额，保额{amount}元不是表头单位的整数倍，不能按比例换算。"
        allowed = self.allowed(user)
        matched, outside = self._match_products(question, allowed)
        if len(matched) >= 2 and re.search(r"对比|比较|区别|差异|哪款|哪个更", question):
            kind = "compare_frame"
        if not matched and outside:
            return self.json(200, {**meta, "ok": False, "error": "outside_free_library",
                                   "message": f"「{outside[0]['product_name']}」不在免费库 30 款内，专业版可查全库。" + UPGRADE_HINT})
        if kind == "compare_frame":
            if len(matched) < 2:
                return self.json(200, {**meta, "benefit_kind": kind, "no_recommendation": True,
                                       "needs_clarification": True,
                                       "clarifying_question": "请告诉我这两款产品的全名，我逐款按现金价值表算，不推荐。"})
            pids = [m["product_id"] for m in matched[:2]]
        else:
            if not matched:
                return self.json(200, {**meta, "benefit_kind": kind,
                                       "needs_clarification": True,
                                       "clarifying_question": str(cls.get("clarifying_question") or
                                                                 "请告诉我产品全名（保险公司 + 产品名），我再按表算。"),
                                       **({"unit_note": unit_note} if unit_note else {})})
            pids = [matched[0]["product_id"]]
        # 缺参数：产品已匹配的不再问；其余缺哪个问哪个。
        missing = [m for m in (cls.get("missing_params") or [])
                   if m not in ("产品", "两款产品名")]
        if missing:
            names = "、".join(intent9mod._BENEFIT_PARAM_LABELS.get(m, m) for m in missing)
            return self.json(200, {**meta, "benefit_kind": kind,
                                   "needs_clarification": True,
                                   "clarifying_question": f"要按现金价值表算这个，我还需要：{names}。请补上，我直接按表算，不猜数字。",
                                   **({"unit_note": unit_note} if unit_note else {})})
        args, err = self._benefit_args({"age": params.get("age"),
                                        "pay_years": params.get("pay_years"),
                                        "gender": params.get("gender")})
        if not args:
            return self.json(200, {**meta, "benefit_kind": kind,
                                   "needs_clarification": True, "clarifying_question": err,
                                   **({"unit_note": unit_note} if unit_note else {})})
        age, gender, pay = args
        extra = {}
        if params.get("sum_assured") is not None:
            extra["sum_assured"] = params["sum_assured"]
        if params.get("premium") is not None:
            extra["premium"] = params["premium"]
        if params.get("period") is not None:
            extra["period"] = params["period"]
        results = []
        for pid in pids:
            m = CAT.rows[pid]
            res = benmod.demo(BENEFIT, pid, age, gender, pay, **extra)
            if res.get("source") and not res["source"].get("url"):
                res["source"]["url"] = m.get("cash_value_url") or ""
            res.setdefault("product_name", m["product_name"])
            res.setdefault("insurer", m["insurer"])
            if not res["ok"] and res.get("status") == "not_collected":
                # 规格口径：无公开现金价值表直说算不了；原因为什么对不上放 detail 备查。
                res = {**res, "message": NO_CASH_VALUE_TABLE, "detail": res["message"]}
            results.append(res)
        _direct_years = [int(y) for y in re.findall(r"第\s*(\d{1,3})\s*年", question)]
        if re.search(r"退保|回本|IRR|内部收益率|非保证|保证收益|现金价值", question, re.I) or _direct_years:
            for _res in results:
                _rows = _res.get("rows") or []
                if not _rows:
                    continue
                _parts = []
                _be = next((r for r in _rows if (r.get("cum_premium") or 0) > 0 and (r.get("cash_value") or 0) >= (r.get("cum_premium") or 0)), None)
                for _y in (_direct_years or [10]):
                    _row = next((r for r in _rows if r.get("year") == _y), None)
                    if _row:
                        _loss = (_row.get("cum_premium") or 0) - (_row.get("cash_value") or 0)
                        _parts.append(f"{_res.get('product_name') or ''}第{_y}年：累计保费{_row.get('cum_premium'):,}元，现金价值{_row.get('cash_value'):,}元，退保损失{_loss:,}元，IRR {_row.get('irr')}%")
                if "回本" in question:
                    _parts.append(f"回本年：第{_be['year']}年（现金价值{_be.get('cash_value'):,}元，累计保费{_be.get('cum_premium'):,}元）" if _be else "回本年：演示期内现金价值未超过累计保费")
                if re.search(r"非保证|保证", question):
                    _parts.append("非保证说明：现金价值为保证利益；分红、万能结算等非保证利益不保证、不承诺，实际以保险公司公布为准，未计入上述现金价值与IRR")
                if _parts:
                    _res["message"] = "；".join(_parts) + "。"
        payout_note = ""
        if "payout_age" in params or ("年金" in question and "领" in question):
            # 领取金额尚未结构化：只给现金价值表算出的数，不编领取金额。
            payout_note = "每年领多少要按这款的领取表算，领取金额暂未结构化；这里只给现金价值表算出的数，不编领取金额。"
        if kind == "compare_frame":
            return self.json(200, {**meta, "benefit_kind": kind, "no_recommendation": True,
                                   "results": results,
                                   "message": ("；".join(r.get("message") or "" for r in results).strip("；") or "两款的数字都是按各自现金价值表算的，只列事实，不推荐。"),
                                   **({"payout_note": payout_note} if payout_note else {}),
                                   "disclaimer": benmod.DISCLAIMER})
        res = results[0]
        out = {**meta, "benefit_kind": kind, **res}
        if unit_note:
            out["unit_note"] = unit_note
        if payout_note:
            out["payout_note"] = payout_note
        return self.json(200, out)

    # ---- 专业版：利益演示 / 数据 / 获客（全部 pro 专用，免费版 403）
    def pro_user(self):
        u = self.user()
        if not u:
            self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
            return None
        if self.plan_of(u) != "pro":
            self.json(403, {"ok": False, "error": "pro_only", "message": PRO_ONLY_MSG})
            return None
        return u

    def benefit_products(self, u):
        allowed = self.allowed(u)
        # 只读索引判定已收录，绝不逐款CASH.get懒加载分片
        indexed = benmod.indexed_readable_pids()
        items = []
        for m in CAT.rows.values():
            if m["product_name"] not in allowed:
                continue
            doc = BENEFIT.get(m["product_id"])
            if doc:
                status, cond, text = "已收录（说明书示例）", doc["condition"], benmod.condition_text(doc["condition"])
            elif m["product_id"] in indexed:
                status, cond, text = "已收录（现金价值表）", {"indexed": True}, "现金价值表已收录，填年龄/性别/年交保费/交费年期查看"
            else:
                status, cond, text = "数据补充中", None, ""
            items.append({"id": m["product_id"], "name": m["product_name"], "insurer": m["insurer"], "category": m["category"],
                          "status": status, "condition": cond, "condition_text": text})
        return self.json(200, {"ok": True, "products": items, "collected": sum(1 for i in items if i["condition"]),
                               "missing_note": BENEFIT_SUPPLEMENT, "disclaimer": benmod.DISCLAIMER})

    def _benefit_args(self, d):
        try:
            age, pay = int(d.get("age")), int(d.get("pay_years"))
        except (TypeError, ValueError):
            return None, "请填写年龄和缴费期（整数）。"
        gender = d.get("gender")
        if gender not in ("男", "女"):
            return None, "请选择性别。"
        if not (0 <= age <= 106) or not (0 <= pay <= 30):
            return None, "年龄 0–106 岁，缴费期 0–30 年（0 表示趸交）。"
        return (age, gender, pay), ""

    def benefit_demo(self, u, d):
        pid = str(d.get("product_id", ""))
        m = CAT.rows.get(pid)
        if not m or m["product_name"] not in self.allowed(u):
            return self.json(404, {"ok": False, "message": "没有这款产品，或它还没有入库。"})
        args, err = self._benefit_args(d)
        if not args:
            return self.json(400, {"ok": False, "message": err})
        extra = {k: d.get(k) for k in ("sum_assured", "premium", "elapsed_days", "cover_days", "period") if d.get(k) not in (None, "")}
        res = benmod.demo(BENEFIT, pid, *args, **extra)
        if res.get("source") and not res["source"].get("url"):
            res["source"]["url"] = m.get("cash_value_url") or ""
        res.setdefault("product_name", m["product_name"])
        res.setdefault("insurer", m["insurer"])
        if not res["ok"]:
            return self.json(200, {**res, "product_name": m["product_name"], "disclaimer": benmod.DISCLAIMER})
        if not self.gate("benefit"):
            return
        event(self.visitor(), u["id"], "feature", "利益演示", m["product_name"][:40])
        return self.json(200, res)

    def plan_save(self, u, d):
        pid = str(d.get("product_id", ""))
        args, err = self._benefit_args(d)
        if not args:
            return self.json(400, {"ok": False, "message": err})
        m = CAT.rows.get(pid)
        if not m or m["product_name"] not in self.allowed(u):
            return self.json(404, {"ok": False, "message": "没有这款产品，或它还没有入库。"})
        res = benmod.demo(BENEFIT, pid, *args)
        if not res["ok"]:
            return self.json(400, {"ok": False, "message": "只能把已收录现金价值表的演示存成计划书。" + res["message"]})
        with _write_lock:
            plan_id = wb.save_plan(db(), u["id"], res, str(d.get("title", "")), d.get("client_id"), now().isoformat(timespec="seconds"))
        return self.json(200, {"ok": True, "id": plan_id})

    def plan_list(self, u):
        return self.json(200, {"ok": True, "plans": wb.list_plans(db(), u["id"])})

    def _id(self, d, key="id"):
        try:
            return int(d.get(key))
        except (TypeError, ValueError):
            return None

    def plan_delete(self, u, d):
        ok = wb.delete_plan(db(), u["id"], self._id(d))
        return self.json(200 if ok else 404, {"ok": ok})

    def share_create(self, u, d):
        with _write_lock:
            tok = wb.share_plan(db(), u["id"], self._id(d, "plan_id"), now().isoformat(timespec="seconds"))
        if not tok:
            return self.json(404, {"ok": False, "message": "没有这份计划书。"})
        return self.json(200, {"ok": True, "token": tok, "path": "/s/" + tok,
                               "note": "链接由你自己复制发给客户，本工具不代发任何消息。"})

    def share_revoke(self, u, d):
        ok = wb.revoke_share(db(), u["id"], self._id(d, "plan_id"))
        return self.json(200 if ok else 404, {"ok": ok})

    def share_page(self, token):
        if not re.fullmatch(r"[A-Za-z0-9_-]{10,40}", token or ""):
            return self.error_page(404, "链接不存在或已失效", "这份分享链接不存在、已停用，或专业版已到期。")
        with _write_lock:
            sh = wb.open_share(db(), token)
        owner = db().execute("SELECT * FROM users WHERE id=?", (sh["user_id"],)).fetchone() if sh else None
        if not sh or self.plan_of(owner) != "pro":
            return self.error_page(404, "链接不存在或已失效", "这份分享链接不存在、已停用，或专业版已到期。")
        return self.send(200, render_share(sh).encode("utf-8"), "text/html; charset=utf-8",
                         [("Referrer-Policy", "no-referrer"), ("X-Robots-Tag", "noindex")])

    def data_overview(self, u):
        # 数据栏目六项尚无可靠来源，入口已下线，不再展示「尚未收录」空壳
        return self.json(200, {"ok": True, "items": [], "disclaimer": "数据栏目暂未开放。"})

    def client_list(self, u):
        return self.json(200, {"ok": True, "clients": wb.list_clients(db(), u["id"]), "statuses": list(wb.CLIENT_STATUS)})

    def client_save(self, u, d):
        with _write_lock:
            cid, err = wb.upsert_client(db(), u["id"], d, now().isoformat(timespec="seconds"))
        return self.json(200 if cid else 400, {"ok": bool(cid), "id": cid, "message": err})

    def client_delete(self, u, d):
        ok = wb.delete_client(db(), u["id"], self._id(d))
        return self.json(200 if ok else 404, {"ok": ok})

    def need_list(self, u):
        return self.json(200, {"ok": True, "needs": wb.list_needs(db(), u["id"]), "statuses": list(wb.NEED_STATUS),
                               "categories": list(wb.CATEGORIES)})

    def need_save(self, u, d):
        with _write_lock:
            nid, err = wb.upsert_need(db(), u["id"], d, now().isoformat(timespec="seconds"))
        return self.json(200 if nid else 400, {"ok": bool(nid), "id": nid, "message": err})

    def need_delete(self, u, d):
        ok = wb.delete_need(db(), u["id"], self._id(d))
        return self.json(200 if ok else 404, {"ok": ok})

    def dashboard(self, u):
        return self.json(200, {"ok": True, **wb.dashboard(db(), u["id"])})

    def gap_get(self, path: str):
        """演示页不登录、不记案例，也不写访问事件。"""
        if path == "/gap":
            return self.page("gap.html")
        if path == "/gap/workbench":
            return self.page("gap-workbench.html")
        if path == "/gap/guide":
            return self.page("gap-guide.html")
        if path == "/gap/data":
            return self.page("gap-data.html")
        if path == "/gap/questions":
            return self.error_page(404, "页面不存在", "没有这个页面。")
        if path == "/gap.js":
            return self.send(200, apply_brand((WEB / "gap.js").read_text(encoding="utf-8")).encode("utf-8"), "text/javascript; charset=utf-8")
        if path == "/gap-store.js":
            return self.send(200, (WEB / "gap-store.js").read_bytes(), "text/javascript; charset=utf-8")
        if path == "/gap-contact.js":
            return self.send(200, apply_brand((WEB / "gap-contact.js").read_text(encoding="utf-8")).encode("utf-8"), "text/javascript; charset=utf-8")
        if path == "/gap-insurers.json":
            return self.send(200, (WEB / "gap-insurers.json").read_bytes(), "application/json; charset=utf-8")
        if path.startswith("/gap-i18n/"):
            name = path.rsplit("/", 1)[-1]
            if name in ("zh.json", "en.json"):
                return self.send(200, (WEB / "i18n" / name).read_bytes(), "application/json; charset=utf-8")
            return self.error_page(404, "页面不存在", "没有这份文案。")
        if path == "/gap.css":
            return self.send(200, (WEB / "gap.css").read_bytes(), "text/css; charset=utf-8")
        if path.startswith("/gap-media/"):
            name = path.rsplit("/", 1)[-1]
            file = WEB / "gap-media" / name
            if re.fullmatch(r"[a-z0-9-]+\.png", name) and file.is_file():
                return self.send(200, file.read_bytes(), "image/png")
            return self.error_page(404, "页面不存在", "没有这张图片。")
        if path == "/api/gap/rules":
            return self.json(200, gap_rules())
        if path == "/api/gap/demos":
            demos = []
            folder = ROOT / "gap_demos"
            for file in sorted(folder.glob("*.json")):
                try:
                    item = json.loads(file.read_text(encoding="utf-8"))
                    demos.append({"id": file.stem, "title": item.get("title") or file.stem})
                except (OSError, json.JSONDecodeError):
                    continue
            return self.json(200, {"ok": True, "demos": demos})
        if path.startswith("/api/gap/demos/"):
            demo_id = path.rsplit("/", 1)[-1]
            if not re.fullmatch(r"[a-z0-9-]{1,40}", demo_id):
                return self.json(404, {"ok": False, "message": "没有这个虚构案例。"})
            file = ROOT / "gap_demos" / f"{demo_id}.json"
            if not file.is_file():
                return self.json(404, {"ok": False, "message": "没有这个虚构案例。"})
            try:
                case = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return self.json(404, {"ok": False, "message": "没有这个虚构案例。"})
            return self.json(200, {"ok": True, "case": case})
        if path == "/gap-q.js":
            return self.send(200, (WEB / "gap-q.js").read_bytes(), "text/javascript; charset=utf-8")
        if path.startswith("/gap/q/"):
            return self.gap_sheet_page(path)
        if path == "/api/gap/stencils" or path.startswith("/api/gap/stencils/"):
            return self.gap_stencils(path)
        if path == "/api/gap/discoveries" or path.startswith("/api/gap/discoveries/"):
            return self.gap_discovery_get(path)
        if path.startswith("/api/gap/q/"):
            return self.gap_sheet_status(path)
        return self.json(405, {"ok": False, "message": "这个地址不支持该请求方法。"}, [("Allow", "POST")])

    def _gap_case(self, data: dict) -> dict:
        case = data.get("case")
        return case if isinstance(case, dict) else data

    def _real_case_needs_login(self, data: dict) -> bool:
        if self._gap_case(data).get("fictional") is not False:
            return False
        if self.user():
            return False
        self.json(401, {"ok": False, "error": "login_required",
                        "message": "真实客户案例需要登录。请只用称呼，不填姓名、证件号、电话。"})
        return True

    def _pro_active(self, user) -> bool:
        if orgmod.grants_pro(db(), user["id"]):
            return True
        row = db().execute("SELECT plan, plan_until FROM users WHERE id=?", (user["id"],)).fetchone()
        return bool(row and row["plan"] == "pro" and (not row["plan_until"] or row["plan_until"] >= now().isoformat()))

    def _load_pick_cards(self, user_id: int) -> list[dict]:
        from hengce_core.gap_workbench.products import card_for_pick
        rows = db().execute(
            "SELECT member_id, kind, mode, product_id, product_name, insurer, category, note FROM product_picks WHERE user_id=?",
            (user_id,),
        ).fetchall()
        found = []
        for row in rows:
            card = card_for_pick(row["kind"], row["mode"], dict(row), {"label": "该成员"})
            if card:
                found.append({"member_id": row["member_id"], "kind": row["kind"], "card": card})
        return found

    def gap_product_pick(self, data: dict):
        user = self.user()
        if not user:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        if not self._pro_active(user):
            return self.json(403, {"ok": False, "error": "pro_required", "message": "替换为本机构推荐产品需专业版。"})
        member_id = str(data.get("member_id") or "").strip()
        kind = data.get("kind")
        mode = data.get("mode")
        if kind not in ("death", "critical") or not member_id or len(member_id) > 12:
            return self.json(400, {"ok": False, "message": "请指定要替换的缺口。"})
        if any(ord(ch) < 32 for ch in member_id):
            return self.json(400, {"ok": False, "message": "请指定要替换的缺口。"})
        if mode == "clear":
            db().execute("DELETE FROM product_picks WHERE user_id=? AND member_id=? AND kind=?", (user["id"], member_id, kind))
            return self.json(200, {"ok": True, "cleared": True})
        from hengce_core.gap_workbench.products import card_for_pick
        fields = {
            "product_id": str(data.get("product_id") or ""),
            "product_name": data.get("product_name") if isinstance(data.get("product_name"), str) else "",
            "insurer": data.get("insurer") if isinstance(data.get("insurer"), str) else "",
            "category": data.get("category") if isinstance(data.get("category"), str) else "",
            "note": data.get("note") if isinstance(data.get("note"), str) else "",
        }
        card = card_for_pick(kind, mode, fields)
        if not card:
            return self.json(400, {"ok": False, "message": "请从产品库选择，或填写产品名、保险公司、险种和一句说明。"})
        db().execute(
            """INSERT INTO product_picks(user_id, member_id, kind, mode, product_id, product_name, insurer, category, note)
               VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT(user_id, member_id, kind) DO UPDATE SET
                 mode=excluded.mode, product_id=excluded.product_id, product_name=excluded.product_name,
                 insurer=excluded.insurer, category=excluded.category, note=excluded.note""",
            (user["id"], member_id, kind, mode, fields["product_id"] if mode == "catalog" else "",
             card["product_name"], card["insurer"], card["category"], card["why"]),
        )
        return self.json(200, {"ok": True, "source": "org"})

    def gap_nl(self, data: dict):
        user = self.user()
        if not user:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        if not self._pro_active(user):
            return self.json(403, {"ok": False, "error": "pro_required", "message": "一句话生成需专业版。"})
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            return self.json(400, {"ok": False, "message": "请写一句描述。"})
        text = text.strip()
        if len(text) > 500:
            return self.json(400, {"ok": False, "message": "请把描述写在 500 字以内。"})
        fictional = data.get("fictional") is True
        from hengce_core.gap_workbench.nl_extract import ExtractError, NotConfigured, fill_from_text, followup_questions
        try:
            case, highlights = fill_from_text(text, fictional=fictional)
        except NotConfigured:
            return self.json(200, {"ok": False, "error": "not_configured", "message": "一句话生成未配置。"})
        except ExtractError:
            return self.json(400, {"ok": False, "message": "这次没有识别成表格。"})
        if not self._count_nl(user["id"]):
            return self.json(429, {"ok": False, "message": "今天的一句话生成次数已用完。"})
        orgmod.bump(db(), user["id"], "nl", today())
        return self.json(200, {"ok": True, "case": case, "highlights": highlights,
                               "followup_questions": followup_questions(case)})

    def _count_nl(self, user_id: int) -> bool:
        try:
            limit = int(os.environ.get("ZHIQUAN_NL_DAILY", "100") or "100")
        except ValueError:
            limit = 100
        if limit < 1:
            limit = 1
        day = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        row = db().execute("SELECT count FROM nl_usage WHERE user_id=? AND day=?", (user_id, day)).fetchone()
        if row and int(row["count"]) >= limit:
            return False
        if row:
            db().execute("UPDATE nl_usage SET count = count + 1 WHERE user_id=? AND day=?", (user_id, day))
        else:
            db().execute("INSERT INTO nl_usage(user_id, day, count) VALUES(?,?,1)", (user_id, day))
        return True

    def _report_state(self, user_id: int, input_hash: str) -> tuple[bool, bool, int]:
        row = db().execute("SELECT plan, plan_until FROM users WHERE id=?", (user_id,)).fetchone()
        active = orgmod.grants_pro(db(), user_id) or bool(
            row and row["plan"] == "pro" and (not row["plan_until"] or row["plan_until"] >= now().isoformat()))
        paid = db().execute(
            "SELECT 1 FROM report_log WHERE user_id=? AND input_hash=?", (user_id, input_hash)).fetchone()
        return active, bool(paid), credit_balance(db(), user_id)

    def _charge_report(self, user_id: int, input_hash: str, is_pro: bool, already: bool) -> bool:
        if is_pro or already:
            return True
        if credit_balance(db(), user_id) < 1:
            return False
        add_report_credits(db(), user_id, -1, source="consume")
        db().execute(
            "INSERT OR IGNORE INTO report_log(user_id, input_hash, ts) VALUES(?,?,?)",
            (user_id, input_hash, now().isoformat(timespec="seconds")))
        return True

    def gap_pdf_response(self, data: dict):
        if data.get("draft") is True:
            return self.json(410, {
                "ok": False,
                "error": "draft_removed",
                "message": "不再提供草稿 PDF。请登录，由经办人确认后导出。",
            })
        user = self.user()
        if not user:
            return self.json(401, {"ok": False, "error": "login_required", "message": "导出 PDF 需要先登录。"})
        from hengce_core.gap_workbench.model import load_case
        input_hash = load_case(self._gap_case(data))["input_hash"]
        is_pro, already, credits = self._report_state(user["id"], input_hash)
        if not is_pro and not already and credits < 1:
            return self.json(402, {"ok": False, "error": "report_required",
                                   "message": "报告额度已用完。" + UPGRADE_HINT,
                                   "offer": PLAN_OFFER, "upgrade_hint": UPGRADE_HINT,
                                   "href": "/order", "contact_path": "/order"})
        if is_pro and not already:
            month = now().strftime("%Y-%m")
            used_month = db().execute(
                "SELECT COALESCE(SUM(count),0) FROM usage_counts WHERE user_id=? AND kind='pdf' AND substr(day,1,7)=?",
                (user["id"], month)).fetchone()[0]
            if int(used_month or 0) >= PRO_REPORT_MONTHLY_LIMIT:
                return self.json(429, {"ok": False, "error": "fair_use_limit",
                                       "message": f"专业版报告不限份，公平使用上限 {PRO_REPORT_MONTHLY_LIMIT} 份/月，本月已达上限。如需更高额度请联系我们。"})
        brand_pack = _accepted_brand(data.get("brand"))
        payload = dict(data)
        payload["draft"] = False
        payload.pop("product_picks", None)
        payload.pop("org_products", None)
        library = orgmod.library_for_user(db(), user["id"])
        if library:
            payload["org_products"] = library
        if is_pro:
            payload["product_picks"] = self._load_pick_cards(user["id"])
        forced = orgmod.brand_pack(db(), user["id"]) if orgmod.grants_pro(db(), user["id"]) else None
        if forced:
            payload["branding"] = forced  # 机构统一品牌，成员不能改
        elif not is_pro:
            payload["branding"] = {"firm": brand()["name"], "logo": None}  # 免费/¥39报告版强制知全标识，不能用自己标识
        elif brand_pack:
            orgmod.save_user_brand(db(), user["id"], str((data.get("brand") or {}).get("firm") or ""),
                                   str((data.get("brand") or {}).get("logo") or ""))
            payload["branding"] = brand_pack  # 专业版：你的公司名称 + logo 贴牌
        else:
            saved = orgmod.brand_pack(db(), user["id"])
            if saved:
                payload["branding"] = saved
        body, filename, err = gap_pdf(payload)
        if err:
            return self.json(409, err)
        with _write_lock:
            is_pro, already, _credits = self._report_state(user["id"], input_hash)
            if not self._charge_report(user["id"], input_hash, is_pro, already):
                return self.json(402, {"ok": False, "error": "report_required",
                                       "message": "报告额度已用完。" + UPGRADE_HINT, "offer": PLAN_OFFER})
            orgmod.bump(db(), user["id"], "pdf", today())
            confirmation = data.get("confirmation") if isinstance(data.get("confirmation"), dict) else {}
            operator = confirmation.get("operator_label") if isinstance(confirmation.get("operator_label"), str) else ""
            case = self._gap_case(data)
            appellation = case.get("title") if isinstance(case, dict) and isinstance(case.get("title"), str) else ""
            orgmod.record_trail(
                db(), user["id"], operator, appellation, now().isoformat(timespec="seconds"),
                ASSUMPTION_VERSION, RULE_VERSION, input_hash,
            )
        headers = [("Content-Disposition", f'attachment; filename="{filename}"')]
        if not is_pro:
            left = credit_balance(db(), user["id"])
            exported = db().execute("SELECT COUNT(*) FROM report_log WHERE user_id=?", (user["id"],)).fetchone()[0]
            if left <= 2 or exported >= 2:
                headers.append(("X-Upgrade-Hint", "report-credits-low"))
        return self.send(200, body, "application/pdf", headers)

    def _purge_sheets(self) -> None:
        db().execute("DELETE FROM client_sheets WHERE expires_at < ?", (now().isoformat(timespec="seconds"),))

    def _org_gate(self, asked):
        user = self.user()
        if not user:
            self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
            return None
        reason = orgmod.reject_foreign(db(), user["id"], asked)
        if reason:
            self.json(403, {"ok": False, "message": reason})
            return None
        return user

    def _org_reader(self, asked):
        user = self.user()
        if not user:
            self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
            return None
        reason = orgmod.reject_reader(db(), user["id"], asked)
        if reason:
            self.json(403, {"ok": False, "message": reason})
            return None
        return user

    def org_get(self):
        asked = (parse_qs(urlparse(self.path).query).get("org_id") or [None])[0]
        user = self._org_reader(asked)
        if not user:
            return
        profile = orgmod.org_home(db(), user["id"])
        if not profile:
            return self.json(403, {"ok": False, "message": "只有机构管理员或主管可以打开这一页。"})
        return self.json(200, {"ok": True, "org": profile})

    def org_usage(self):
        query = parse_qs(urlparse(self.path).query)
        asked = (query.get("org_id") or [None])[0]
        user = self._org_reader(asked)
        if not user:
            return
        span = (query.get("range") or ["week"])[0]
        report = orgmod.usage_report(db(), user["id"], span, now())
        if report is None:
            return self.json(400, {"ok": False, "message": "请选择本周、本月或全部。"})
        return self.json(200, report)

    def org_usage_pdf(self):
        query = parse_qs(urlparse(self.path).query)
        asked = (query.get("org_id") or [None])[0]
        user = self._org_reader(asked)
        if not user:
            return
        month = (query.get("month") or [today()[:7]])[0]
        if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month):
            return self.json(400, {"ok": False, "message": "请选择要导出的月份。"})
        packed = orgmod.monthly_counts(db(), user["id"], month)
        if packed is None:
            return self.json(403, {"ok": False, "message": "只有机构管理员或主管可以导出团队用量。"})
        org_name, rows = packed
        year, mon = month.split("-")
        from hengce_core.gap_workbench.pdf import build_team_usage_pdf
        body = build_team_usage_pdf(org_name, f"{year}年{int(mon)}月", rows)
        return self.send(200, body, "application/pdf", [("Content-Disposition", 'attachment; filename="team-usage.pdf"')])

    def org_trail(self):
        asked = (parse_qs(urlparse(self.path).query).get("org_id") or [None])[0]
        user = self._org_reader(asked)
        if not user:
            return
        rows = orgmod.trail_list(db(), user["id"])
        if rows is None:
            return self.json(403, {"ok": False, "message": "只有机构管理员或主管可以查看留痕。"})
        return self.json(200, {"ok": True, "rows": rows})

    def org_profile_save(self, data):
        user = self._org_gate(data.get("org_id"))
        if not user:
            return
        name = data.get("name") if "name" in data else None
        if name is not None and not isinstance(name, str):
            return self.json(400, {"ok": False, "message": "请填写机构名称。"})
        logo = data.get("logo") if isinstance(data.get("logo"), str) else None
        contact = data.get("contact") if isinstance(data.get("contact"), str) else None
        compliance = data.get("compliance") if isinstance(data.get("compliance"), str) else None
        ok, message = orgmod.save_org_profile(
            db(), user["id"], name, logo, data.get("clear_logo") is True, contact, compliance)
        return self.json(200 if ok else 400, {"ok": ok, "message": message})

    def org_invite(self, data):
        user = self._org_gate(data.get("org_id"))
        if not user:
            return
        email = str(data.get("email") or "").strip().lower()
        problem = email_problem(email)
        if problem:
            return self.json(400, {"ok": False, "message": problem})
        ok, message = orgmod.invite(db(), user["id"], email, now().isoformat(timespec="seconds"))
        return self.json(200 if ok else 400, {"ok": ok, "message": message})

    def org_member(self, data):
        user = self._org_gate(data.get("org_id"))
        if not user:
            return
        email = str(data.get("email") or "").strip().lower()
        action = str(data.get("action") or "").strip()
        ok, message = orgmod.member_action(db(), user["id"], email, action)
        return self.json(200 if ok else 400, {"ok": ok, "message": message})

    def org_product_save(self, data):
        user = self._org_gate(data.get("org_id"))
        if not user:
            return
        ok, message = orgmod.add_product(
            db(), user["id"],
            data.get("insurer") if isinstance(data.get("insurer"), str) else "",
            data.get("product_name") if isinstance(data.get("product_name"), str) else "",
            data.get("category") if isinstance(data.get("category"), str) else "",
            data.get("sum_range") if isinstance(data.get("sum_range"), str) else "",
            data.get("note") if isinstance(data.get("note"), str) else "",
        )
        return self.json(200 if ok else 400, {"ok": ok, "message": message})

    def org_product_delete(self, data):
        user = self._org_gate(data.get("org_id"))
        if not user:
            return
        try:
            product_id = int(data.get("id"))
        except (TypeError, ValueError):
            return self.json(400, {"ok": False, "message": "产品库里没有这一条。"})
        ok, message = orgmod.remove_product(db(), user["id"], product_id)
        return self.json(200 if ok else 400, {"ok": ok, "message": message})

    def org_group_save(self, data):
        user = self._org_gate(data.get("org_id"))
        if not user:
            return
        name = data.get("name") if isinstance(data.get("name"), str) else ""
        ok, message = orgmod.create_group(db(), user["id"], name, now().isoformat(timespec="seconds"))
        return self.json(200 if ok else 400, {"ok": ok, "message": message})

    def org_assign(self, data):
        user = self._org_gate(data.get("org_id"))
        if not user:
            return
        email = str(data.get("email") or "").strip().lower()
        role = data.get("role") if isinstance(data.get("role"), str) else ""
        group_id = data.get("group_id")
        parsed = None
        if group_id not in (None, "", 0):
            try:
                parsed = int(group_id)
            except (TypeError, ValueError):
                return self.json(400, {"ok": False, "message": "没有这个小组。"})
        ok, message = orgmod.assign_member(db(), user["id"], email, parsed, role)
        return self.json(200 if ok else 400, {"ok": ok, "message": message})

    def admin_org_create(self, data):
        adm = self.require_admin()
        if not adm:
            return
        try:
            seats = int(data.get("seat_limit"))
        except (TypeError, ValueError):
            return self.json(400, {"ok": False, "message": "名额请填 1 到 500。"})
        email = str(data.get("email") or "").strip().lower()
        problem = email_problem(email)
        if problem:
            return self.json(400, {"ok": False, "message": problem})
        try:
            days = int(data["days"]) if data.get("days") not in (None, "") else None
        except (TypeError, ValueError):
            return self.json(400, {"ok": False, "message": "开通天数请填整数。"})
        if days is not None and not (1 <= days <= 3650):
            return self.json(400, {"ok": False, "message": "开通天数请填 1 到 3650。"})
        created, message = orgmod.create_org(db(), str(data.get("name") or ""), seats, email,
                                             now().isoformat(timespec="seconds"),
                                             days=days, pilot=data.get("pilot") is True)
        if not created:
            return self.json(400, {"ok": False, "message": message})
        return self.json(200, {"ok": True, "message": "已新建机构。首位管理员用这个邮箱注册或登录后即可进入机构页。", "org": created})

    def admin_org_update(self, data):
        adm = self.require_admin()
        if not adm:
            return
        try:
            org_id = int(data.get("id"))
        except (TypeError, ValueError):
            return self.json(400, {"ok": False, "message": "没有这个机构。"})
        status = data.get("status") if "status" in data else None
        seats = None
        if "seat_limit" in data and data.get("seat_limit") not in (None, ""):
            try:
                seats = int(data.get("seat_limit"))
            except (TypeError, ValueError):
                return self.json(400, {"ok": False, "message": "名额请填 1 到 500。"})
        try:
            extend_days = int(data["extend_days"]) if data.get("extend_days") not in (None, "") else None
        except (TypeError, ValueError):
            return self.json(400, {"ok": False, "message": "延期天数请填整数。"})
        if extend_days is not None and not (1 <= extend_days <= 3650):
            return self.json(400, {"ok": False, "message": "延期天数请填 1 到 3650。"})
        ok, message = orgmod.update_org_admin(db(), org_id, status if isinstance(status, str) else None, seats,
                                              extend_days=extend_days,
                                              pilot=data.get("pilot") if isinstance(data.get("pilot"), bool) else None,
                                              now_iso=now().isoformat(timespec="seconds"))
        return self.json(200 if ok else 400, {"ok": ok, "message": message})

    def gap_brand(self, data):
        user = self.user()
        if not user:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        if not self._pro_active(user):
            return self.json(403, {"ok": False, "error": "pro_required", "message": "问卷贴牌需专业版。"})
        if orgmod.grants_pro(db(), user["id"]):
            return self.json(403, {"ok": False, "message": "报告封面由机构管理员统一设置，成员不能修改。"})
        firm = data.get("firm") if isinstance(data.get("firm"), str) else ""
        logo = data.get("logo") if isinstance(data.get("logo"), str) else ""
        ok, message = orgmod.save_user_brand(db(), user["id"], firm, logo)
        return self.json(200 if ok else 400, {"ok": ok, "message": message})

    def gap_sheet_page(self, path: str):
        from hengce_core.gap_workbench.discovery import accept_token
        token = path[len("/gap/q/"):]
        if not accept_token(token):
            return self.error_page(404, "链接已失效", "这份问卷链接不存在或已失效。")
        self._purge_sheets()
        row = db().execute("SELECT user_id FROM client_sheets WHERE token=?", (token,)).fetchone()
        if not row:
            return self.error_page(404, "链接已失效", "这份问卷链接不存在或已失效。")
        mark = orgmod.questionnaire_mark(db(), row["user_id"])
        kicker = "" if mark else '<p class="kicker">__BRAND_NAME__</p>'
        return self.page("gap-q.html", extra={"__Q_BRAND__": mark, "__Q_KICKER__": kicker})

    def gap_sheet_status(self, path: str):
        from hengce_core.gap_workbench.discovery import PRIVACY, accept_token
        token = path[len("/api/gap/q/"):]
        if not accept_token(token):
            return self.json(404, {"ok": False, "message": "链接已失效。"})
        self._purge_sheets()
        row = db().execute("SELECT submitted_at FROM client_sheets WHERE token=?", (token,)).fetchone()
        if not row:
            return self.json(404, {"ok": False, "message": "链接已失效。"})
        if row["submitted_at"]:
            return self.json(200, {"ok": False, "submitted": True, "message": "这份问卷已经提交。", "privacy": PRIVACY})
        return self.json(200, {"ok": True, "open": True, "privacy": PRIVACY})

    def gap_stencils(self, path: str):
        from hengce_core.gap_workbench.discovery import PRO_HINT, stencil_case, stencil_catalog
        user = self.user()
        if not user:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        if not self._pro_active(user):
            return self.json(403, {"ok": False, "error": "pro_required", "message": PRO_HINT})
        if path == "/api/gap/stencils":
            return self.json(200, {"ok": True, "stencils": stencil_catalog()})
        stencil_id = path[len("/api/gap/stencils/"):]
        if not re.fullmatch(r"[a-z-]{1,40}", stencil_id):
            return self.json(404, {"ok": False, "message": "没有这份模板。"})
        case = stencil_case(stencil_id)
        if not case:
            return self.json(404, {"ok": False, "message": "没有这份模板。"})
        return self.json(200, {"ok": True, "case": case, "note": "这是示例假设，供修改后讨论。不是某位真实客户的资料。"})

    def gap_discovery_get(self, path: str):
        from hengce_core.gap_workbench.discovery import (
            PRIVACY, PRO_HINT, STATUS_SUBMITTED, STATUS_WAITING, accept_token, case_from_answers,
        )
        user = self.user()
        if not user:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        if not self._pro_active(user):
            return self.json(403, {"ok": False, "error": "pro_required", "message": PRO_HINT})
        self._purge_sheets()
        if path.endswith("/qr"):
            return self.gap_sheet_qr(path)
        if path == "/api/gap/discoveries":
            rows = db().execute(
                "SELECT token, created_at, expires_at, submitted_at, answers FROM client_sheets WHERE user_id=? ORDER BY created_at DESC",
                (user["id"],),
            ).fetchall()
            sheets = []
            for row in rows:
                label = ""
                if row["answers"]:
                    try:
                        label = json.loads(row["answers"]).get("title") or ""
                    except json.JSONDecodeError:
                        label = ""
                sheets.append({
                    "token": row["token"],
                    "path": "/gap/q/" + row["token"],
                    "created_at": row["created_at"],
                    "expires_at": row["expires_at"],
                    "submitted": bool(row["submitted_at"]),
                    "status": STATUS_SUBMITTED if row["submitted_at"] else STATUS_WAITING,
                    "label": label if isinstance(label, str) else "",
                })
            return self.json(200, {"ok": True, "sheets": sheets, "privacy": PRIVACY})
        token = path[len("/api/gap/discoveries/"):]
        if not accept_token(token):
            return self.json(404, {"ok": False, "message": "链接不存在或已失效。"})
        row = db().execute(
            "SELECT answers, submitted_at FROM client_sheets WHERE token=? AND user_id=?",
            (token, user["id"]),
        ).fetchone()
        if not row or not row["answers"]:
            return self.json(404, {"ok": False, "message": "还没有可导入的问卷。"})
        try:
            clean = json.loads(row["answers"])
        except json.JSONDecodeError:
            return self.json(400, {"ok": False, "message": "这次没有读出问卷。"})
        built = case_from_answers(clean, {})
        return self.json(200, {
            "ok": True,
            "review": built["review"],
            "needs_age": built["needs_age"],
            "ready": built["ok"],
            "privacy": PRIVACY,
        })

    def gap_know_post(self, path: str, data: dict):
        if path.startswith("/api/gap/q/"):
            return self.gap_sheet_submit(path, data)
        return self.gap_discovery_post(path, data)

    def gap_discovery_post(self, path: str, data: dict):
        from hengce_core.gap_workbench.discovery import PRO_HINT, accept_token, case_from_answers
        user = self.user()
        if not user:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        if not self._pro_active(user):
            return self.json(403, {"ok": False, "error": "pro_required", "message": PRO_HINT})
        self._purge_sheets()
        if path == "/api/gap/discoveries":
            if rate_limited("qcreate:" + str(user["id"]), 20, 3600):
                return self.json(429, {"ok": False, "message": "问卷链接创建太频繁，请稍后再试。"})
            open_count = db().execute("SELECT COUNT(*) FROM client_sheets WHERE user_id=?", (user["id"],)).fetchone()[0]
            if int(open_count) >= 20:
                return self.json(400, {"ok": False, "message": "未导入的问卷太多，请先处理或等它们过期。"})
            from hengce_core.gap_workbench.discovery import expiry, new_token
            token = new_token()
            created = now()
            with _write_lock:
                db().execute(
                    "INSERT INTO client_sheets(token, user_id, created_at, expires_at) VALUES(?,?,?,?)",
                    (token, user["id"], created.isoformat(timespec="seconds"), expiry(created).isoformat(timespec="seconds")),
                )
            orgmod.bump(db(), user["id"], "sheet_out", today())
            return self.json(200, {"ok": True, "path": "/gap/q/" + token, "expires_at": expiry(created).isoformat(timespec="seconds")})
        suffix = path[len("/api/gap/discoveries/"):]
        token, _, action = suffix.partition("/")
        if action != "import" or not accept_token(token):
            return self.json(404, {"ok": False, "message": "链接不存在或已失效。"})
        row = db().execute(
            "SELECT answers FROM client_sheets WHERE token=? AND user_id=?",
            (token, user["id"]),
        ).fetchone()
        if not row or not row["answers"]:
            return self.json(404, {"ok": False, "message": "还没有可导入的问卷。"})
        try:
            clean = json.loads(row["answers"])
        except json.JSONDecodeError:
            return self.json(400, {"ok": False, "message": "这次没有读出问卷。"})
        built = case_from_answers(clean, data.get("ages") if isinstance(data.get("ages"), dict) else {})
        if not built["ok"]:
            return self.json(409, {
                "ok": False,
                "message": "还有成员的年龄不清楚。请填写后再导入，系统不会把它当成 0。",
                "needs_age": built["needs_age"],
                "review": built["review"],
            })
        with _write_lock:
            db().execute("DELETE FROM client_sheets WHERE token=? AND user_id=?", (token, user["id"]))
        orgmod.bump(db(), user["id"], "sheet_in", today())
        return self.json(200, {"ok": True, "case": built["case"], "message": "已导入。服务器上的问卷已删除。请核对后再计算。"})

    def gap_sheet_qr(self, path: str):
        from hengce_core.gap_workbench.discovery import PRO_HINT, accept_token
        from hengce_core.gap_workbench.qr_card import FILENAME, questionnaire_qr_png
        user = self.user()
        if not user:
            return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
        if not self._pro_active(user):
            return self.json(403, {"ok": False, "error": "pro_required", "message": PRO_HINT})
        token = path[len("/api/gap/discoveries/"):-len("/qr")].strip("/")
        if not accept_token(token):
            return self.json(404, {"ok": False, "message": "链接不存在或已失效。"})
        row = db().execute(
            "SELECT 1 FROM client_sheets WHERE token=? AND user_id=?",
            (token, user["id"]),
        ).fetchone()
        if not row:
            return self.json(404, {"ok": False, "message": "链接不存在或已失效。"})
        png = questionnaire_qr_png(self.origin() + "/gap/q/" + token)
        download = (parse_qs(urlparse(self.path).query).get("download") or [""])[0] == "1"
        disposition = "attachment" if download else "inline"
        return self.send(200, png, "image/png", [("Content-Disposition", f'{disposition}; filename="{FILENAME}"')])

    def gap_sheet_submit(self, path: str, data: dict):
        from hengce_core.gap_workbench.discovery import PRIVACY, accept_token, answers_from_client
        token = path[len("/api/gap/q/"):]
        if not accept_token(token):
            return self.json(404, {"ok": False, "message": "链接已失效。"})
        if rate_limited("qsubmit:" + self.client_ip(), 8, 3600):
            return self.json(429, {"ok": False, "message": "提交太频繁，请稍后再试。"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > 32768:
            return self.json(400, {"ok": False, "message": "问卷过长。"})
        self._purge_sheets()
        row = db().execute("SELECT submitted_at FROM client_sheets WHERE token=?", (token,)).fetchone()
        if not row:
            return self.json(404, {"ok": False, "message": "链接已失效。"})
        if row["submitted_at"]:
            return self.json(409, {"ok": False, "message": "这份问卷已经提交。"})
        clean, err = answers_from_client(data)
        if err:
            return self.json(400, {"ok": False, "message": err})
        with _write_lock:
            current = db().execute("SELECT submitted_at FROM client_sheets WHERE token=?", (token,)).fetchone()
            if not current or current["submitted_at"]:
                return self.json(409, {"ok": False, "message": "这份问卷已经提交。"})
            db().execute(
                "UPDATE client_sheets SET submitted_at=?, answers=? WHERE token=?",
                (now().isoformat(timespec="seconds"), json.dumps(clean, ensure_ascii=False), token),
            )
        return self.json(200, {"ok": True, "message": "已提交。经纪人导入后会从服务器删除。", "privacy": PRIVACY})

    def gap_post(self, path: str):
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self.json(415, {"ok": False, "message": "只接受 JSON 请求"})
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            return self.json(403, {"ok": False, "message": "来源不允许"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > 262144:
            return self.json(400, {"ok": False, "message": "提交内容过长。"})
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self.json(400, {"ok": False, "message": "请求格式不正确。"})
        if not isinstance(data, dict):
            return self.json(400, {"ok": False, "message": "请提交 JSON 对象。"})
        try:
            if path.startswith("/api/gap/q/") or path == "/api/gap/discoveries" or path.startswith("/api/gap/discoveries/"):
                return self.gap_know_post(path, data)
            if self._real_case_needs_login(data):
                return
            if path == "/api/gap/validate":
                return self.json(200, gap_validate(data))
            if path == "/api/gap/calculate":
                payload = gap_calculate(data)
                user = self.user()
                if user and isinstance(payload.get("result"), dict):
                    from hengce_core.gap_workbench.products import attach_products
                    pro = self._pro_active(user)
                    picks = self._load_pick_cards(user["id"]) if pro else []
                    attach_products(payload["result"], picks, pro=pro, org_rows=orgmod.library_for_user(db(), user["id"]))
                if user and isinstance(payload.get("result"), dict):
                    orgmod.bump(db(), user["id"], "report", today())
                return self.json(200, payload)
            if path == "/api/gap/product-pick":
                return self.gap_product_pick(data)
            if path == "/api/gap/nl":
                return self.gap_nl(data)
            if path == "/api/gap/compare":
                return self.json(200, gap_compare(data))
            if path == "/api/gap/pdf":
                return self.gap_pdf_response(data)
            if path == "/api/gap/brand":
                return self.gap_brand(data)
            if path == "/api/gap/message":
                return self.gap_message(data)
            if path == "/api/gap/ask":
                return self.gap_ask(data)
            return self.json(404, {"ok": False, "message": "接口不存在"})
        except GapCaseError as exc:
            return self.json(400, {"ok": False, "message": "案例没有通过校验。", "errors": exc.errors})
        except PdfUnavailable:
            return self.json(400, {"ok": False, "message": "服务器暂时不能生成 PDF。"})
        except Exception:
            sys.stderr.write("gap workbench failed\n")
            return self.json(400, {"ok": False, "message": "这次没有完成。"})

    def advisor_gap(self, d):
        try:
            return self._advisor_gap(d)
        except Exception:
            return self.json(400, {"ok": False, "counted": False, "message": "测算数据格式不正确。请按页面上的年龄和项目填写，不要提交数组或纯文本。"})

    def _advisor_gap(self, d):
        if not self.user():
            return self.gate("gap")
        slots = {}
        for k in gapmod.SLOTS:
            v = d.get("slots", {}).get(k) if isinstance(d.get("slots"), dict) else None
            if v not in (None, ""):
                try:
                    slots[k] = Decimal(str(v))
                except Exception:
                    return self.json(400, {"ok": False, "counted": False, "stage": "validate", "errors": [f"{k} 不是数字"]})
        text = str(d.get("text", ""))[:500]
        if text:
            for k, v in gapmod.extract_slots(text).items():
                slots.setdefault(k, v)
        try:
            age = int(d.get("age") or 0)
        except (TypeError, ValueError):
            age = 0
        if not (18 <= age <= 69):
            return self.json(400, {"ok": False, "counted": False, "stage": "age", "message": "请填写客户当前年龄（18–69 岁）。"})
        missing = gapmod.missing_required(slots)
        if missing:
            return self.json(400, {"ok": False, "counted": False, "stage": "slots", "missing": missing, "message": gapmod.ASK_TEXT})
        warnings = gapmod.validate(slots, age=age)
        blocking = [w for w in warnings if any(t in w for t in ("大于 0", "50–70", "大于当前年龄", "负数"))]
        if blocking:
            return self.json(400, {"ok": False, "stage": "validate", "errors": blocking, "counted": False})
        try:
            result = gapmod.calculate(slots, age=age)
        except Exception:
            return self.json(400, {"ok": False, "counted": False, "message": "测算没有完成。这次不计入今天的次数。"})
        u = self.gate("gap")
        if not u:
            return
        name = str(d.get("name", "")).strip()[:20] or "客户"
        allowed = self.allowed(u)
        cat = {"life": "寿险", "annuity": "年金", "ci": "重疾", "medical": "医疗", "accident": "意外"}
        prods = {}
        for key, c in cat.items():
            names = [m["product_name"] for m in CAT.rows.values() if m["category"] == c and m["product_name"] in allowed][:3]
            if names:
                prods[key] = "仅供查阅条款：" + "、".join(names)
        result["_slots"] = slots
        text_out = gapmod.render_text(name, result, products=prods)
        result.pop("_slots")
        event(self.visitor(), u["id"], "feature", "保障缺口测算",
              "缺口：" + ("/".join(v["label"] for v in result["items"].values() if v["gap"] > 0) or "无"))
        st = self.status(u)
        return self.json(200, {"ok": True, "result": result, "text": text_out, "warnings": warnings,
                               "used_today": st["used_today"], "daily_limit": st["daily_limit"]})

PRO_GET = {"/api/pro/benefit/products": "benefit_products", "/api/pro/plans": "plan_list", "/api/pro/data": "data_overview",
           "/api/pro/clients": "client_list", "/api/pro/needs": "need_list", "/api/pro/dashboard": "dashboard"}
PRO_POST = {"/api/pro/benefit": "benefit_demo", "/api/pro/plans": "plan_save", "/api/pro/plans/delete": "plan_delete",
            "/api/pro/share": "share_create", "/api/pro/share/revoke": "share_revoke",
            "/api/pro/clients": "client_save", "/api/pro/clients/delete": "client_delete",
            "/api/pro/needs": "need_save", "/api/pro/needs/delete": "need_delete"}


def render_share(sh: dict) -> str:
    """分享出去的计划书只读页：只含保存时的演示快照、出处和免责声明，不含分享人的账号信息。"""
    from html import escape as e
    s = sh["snapshot"]
    money = lambda v: f"{v:,}" if isinstance(v, (int, float)) else "—"
    rows = "".join(f"<tr><td>{r['year']}</td><td>{r['age']}</td><td>{money(r['cum_premium'])}</td><td>{money(r['cash_value'])}</td>"
                   f"<td>{'—' if r['irr'] is None else str(r['irr']) + '%'}</td><td>{'—' if r['gold'] is None else r['gold']}</td></tr>"
                   for r in s["rows"])
    src = s["source"]
    return apply_brand(f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>{e(sh['title'])} · __BRAND_NAME__</title>
<style>body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;max-width:860px;margin:24px auto;padding:0 16px;color:#1d2b24}}
table{{width:100%;border-collapse:collapse;font-size:14px}}th,td{{border-bottom:1px solid #ddd;padding:6px;text-align:right}}th:first-child,td:first-child{{text-align:left}}
.note{{font-size:13px;color:#5c6b63}}</style></head><body>
<h2>{e(sh['title'])}</h2>
<p><b>{e(s['product_name'])}</b> · {e(s['insurer'])}</p>
<p>演示条件：{e(s['condition_text'])}（{e(s['scope'])}）</p>
<table><thead><tr><th>保单年度</th><th>年末年龄</th><th>累计保费</th><th>现金价值</th><th>内部收益率</th><th>含金量</th></tr></thead><tbody>{rows}</tbody></table>
<p class="note">{e(s['irr_def'])}<br>{e(s['gold_def'])}</p>
<p class="note">出处：{e(s['insurer'])}《{e(s['product_name'])}》{e(src['doc'])}，第 {e('–'.join(str(x) for x in sorted(set(src['pages']))))} 页，
<a href="{e(src['url'])}" rel="noopener noreferrer" target="_blank">保险公司官方原文</a>。</p>
<p class="note">{e(s['disclaimer'])}</p>
<p class="note">__BRAND_SIGNATURE__</p></body></html>""")

# ---------------------------------------------------------------- admin

def mask(email: str) -> str:
    local, _, dom = email.partition("@")
    return (local[:2] + "***@" + dom) if local else email


def gap_message_rows() -> list[dict]:
    rows = db().execute(
        "SELECT id, created_at, name, email, phone, wechat, preferred, body, org_type FROM gap_messages ORDER BY id DESC LIMIT 100"
    ).fetchall()
    return [{"id": row["id"], "created": row["created_at"], "name": row["name"], "email": row["email"],
             "phone": row["phone"], "wechat": row["wechat"] or "", "preferred": row["preferred"] or "",
             "body": row["body"], "org_type": row["org_type"]} for row in rows]


def admin_inbox() -> dict:
    c = db()
    apps = [dict(id=r["id"], email=r["email"], period=r["period"], note=r["note"], created=r["created_at"],
                 phone=r["phone"] or r["contact_phone"] or "", wechat=r["wechat"] or r["contact_wechat"] or "",
                 preferred=r["preferred"] or "")
            for r in c.execute("""SELECT a.id, u.email, a.period, a.note, a.created_at, a.phone, a.wechat, a.preferred,
                                  u.contact_phone, u.contact_wechat FROM pro_applications a
                                  JOIN users u ON u.id=a.user_id WHERE a.status='pending' ORDER BY a.id""")]
    resets = [dict(id=r["id"], email=r["email"], status=r["status"], created=r["created_at"])
              for r in c.execute("""SELECT id, email, status, created_at FROM password_resets
                                    WHERE status IN ('pending','issued') ORDER BY id""")]
    books = [dict(id=r["id"], name=r["name"], contact=r["contact"], topics=r["topics"], note=r["note"], created=r["created_at"],
                  phone=r["phone"] or "", wechat=r["wechat"] or "", email=r["email"] or "", preferred=r["preferred"] or "")
             for r in c.execute("SELECT id, name, contact, topics, note, created_at, phone, wechat, email, preferred FROM bookings ORDER BY id DESC LIMIT 100")]
    return {"ok": True, "applications": apps, "resets": resets, "bookings": books,
            "disk_note": "这些记录和账号都在本机 SQLite。Render 免费档没有持久硬盘，服务重启后可能清空。"}


def admin_stats(rng: str) -> dict:
    c = db()
    t = now()
    days = {"today": 1, "7d": 7, "30d": 30}.get(rng)
    since = (t - timedelta(days=days - 1)).strftime("%Y-%m-%d") if days else "0000-00-00"
    nowiso = t.isoformat()
    users = c.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
    admins = CFG["admins"]
    regs_in = sum(1 for u in users if u["created_at"][:10] >= since)
    paid = [u for u in users if u["plan"] == "pro"]
    trial_active = sum(1 for u in users if u["plan"] != "pro" and u["trial_ends"] > nowiso)
    trial_exp = sum(1 for u in users if u["plan"] != "pro" and u["trial_ends"] <= nowiso)
    revenue = c.execute("SELECT COALESCE(SUM(amount_cny),0) FROM payments").fetchone()[0]
    today_s = t.strftime("%Y-%m-%d")
    visitors_today = c.execute("SELECT COUNT(DISTINCT visitor) FROM events WHERE day=? AND kind='page'", (today_s,)).fetchone()[0]

    def distinct(where, *args):
        return c.execute(f"SELECT COUNT(DISTINCT COALESCE(user_id, visitor)) FROM events WHERE day>=? AND {where}", (since, *args)).fetchone()[0]

    funnel = [
        ("访问网站", c.execute("SELECT COUNT(DISTINCT visitor) FROM events WHERE day>=? AND kind='page'", (since,)).fetchone()[0]),
        ("看过定价", distinct("name='定价区'")),
        ("完成注册", regs_in),
        ("用过问答", distinct("name='条款 / 说明书问答'")),
        ("用过测算", distinct("name='保障缺口测算'")),
        ("付费", c.execute("SELECT COUNT(DISTINCT user_id) FROM payments WHERE substr(ts,1,10)>=?", (since,)).fetchone()[0]),
    ]
    pages = [dict(name=r[0], n=r[1]) for r in c.execute(
        "SELECT name, COUNT(*) n FROM events WHERE day>=? AND kind IN ('page','feature') GROUP BY name ORDER BY n DESC", (since,))]
    hot = [dict(name=f"{r[0]} · {r[1] or ''}".strip(" ·"), n=r[2]) for r in c.execute(
        "SELECT name, detail, COUNT(*) n FROM events WHERE day>=? AND kind='feature' GROUP BY name, detail ORDER BY n DESC LIMIT 10", (since,))]
    trend = []
    for i in range(13, -1, -1):
        d = (t - timedelta(days=i)).strftime("%Y-%m-%d")
        trend.append({"day": d[5:].replace("-", "/"),
                      "reg": sum(1 for u in users if u["created_at"][:10] == d),
                      "paid": c.execute("SELECT COUNT(*) FROM payments WHERE substr(ts,1,10)=?", (d,)).fetchone()[0]})
    rows = []
    for u in users[:200]:
        used = c.execute("SELECT COUNT(*) FROM usage WHERE user_id=? AND day=?", (u["id"], today_s)).fetchone()[0]
        last = c.execute("SELECT name FROM events WHERE user_id=? ORDER BY id DESC LIMIT 1", (u["id"],)).fetchone()
        expired = u["plan"] != "pro" and u["trial_ends"] <= nowiso
        total_paid = c.execute("SELECT COALESCE(SUM(amount_cny),0) FROM payments WHERE user_id=?", (u["id"],)).fetchone()[0]
        rows.append({"email": mask(u["email"]), "created": u["created_at"][5:16].replace("-", "/").replace("T", " "),
                     "method": "邮箱" if u["method"] == "email" else u["method"],
                     "plan": "pro" if u["plan"] == "pro" else ("expired" if expired else "free"),
                     "trial_ends": u["trial_ends"][5:10].replace("-", "/"), "used": used,
                     "limit": PLANS.get(u["plan"], PLANS["free"])["daily"],
                     "last": last[0] if last else "—", "paid": total_paid,
                     "admin": u["email"].lower() in admins})
    return {"ok": True, "range": rng, "generated": t.strftime("%Y-%m-%d %H:%M"),
            "kpi": {"users": len(users), "regs_in_range": regs_in, "visitors_today": visitors_today, "trial_active": trial_active,
                    "trial_expired": trial_exp, "paid": len(paid), "revenue": revenue},
            "funnel": [dict(name=a, n=b) for a, b in funnel], "pages": pages, "hot": hot, "trend": trend, "users": rows}

# ---------------------------------------------------------------- main

def main():
    ensure_schema()
    maybe_backup()
    port = CFG["port"]
    host = CFG["host"]
    srv = ThreadingHTTPServer((host, port), Handler)
    print("=" * 56, flush=True)
    st = CAT.stats
    shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    print(f" {brand()['name']} 已启动： http://{shown}:{port}")
    print(f" 目录 {st['catalog_products']} 款 / 已入库正文 {st['kb_products']} 款（免费版同查全市场）/ 段落 {st['passages']} 个"
          + (f"（另有测试样例 {st['test_products']} 款）" if st["test_products"] else ""))
    print(f" 责任免除要点 {st['exclusion_in_kb']} 款，给付比例要点 {st['ratio_in_kb']} 款")
    print(f" 回答模式：{'模型生成 + 原文出处' if CFG['llm_key'] else '直接展示检索到的原文段落（未配置模型密钥）'}")
    print(f" 管理员邮箱：{'已配置 ' + str(len(CFG['admins'])) + ' 个' if CFG['admins'] else '未配置（/admin 无人可进）'}")
    print(" 关闭本窗口即可停止。" + ("只在本机可访问。" if host == "127.0.0.1" else f"监听 {host}:{port}，供线上部署。"))
    print("=" * 56, flush=True)
    if storemod.environ_value("HENGCE_OPEN_BROWSER"):
        import webbrowser
        threading.Timer(1.2, lambda: webbrowser.open(f"http://127.0.0.1:{port}/")).start()
    threading.Thread(target=_warm_benefit_cache, name="zhiquan-benefit-warmup", daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def _warm_benefit_cache():
    """启动后预热收益演示的批次缓存（后台线程，失败只记日志）。

    每次部署都会清空磁盘缓存；首个演示请求要现取批次（GitHub API
    失败再试 raw，两路 30 秒超时，最慢 60 秒以上），常常超过浏览器 /
    代理的等待时间——客户端先断开，服务端写响应时 BrokenPipeError，
    用户看到的就是 502（2027-01-01 23:56 /api/report/ask 的教训：
    日志里只有这一处 Traceback，且无崩溃、无 OOM、无 500/502）。
    先把验收热款的批次取回来，再触发全清单后台扫描；CASH 不是
    LazyCash（未配索引、全量已加载）时 .get 只是字典查找，无事可做。"""
    try:
        import time as _time
        _time.sleep(5)
        hot = ["HC-RT-006", "BN-003", "HC-P-001071",
               "CC-001", "CC-010", "CC-013", "CC-024", "CC-028"]
        for pid in hot:
            try:
                benmod.CASH.get(pid)
            except Exception:
                pass
        try:
            benmod.indexed_readable_pids()
        except Exception:
            pass
    except Exception:
        pass


if __name__ == "__main__":
    main()
