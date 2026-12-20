"""产品在售状态监控（下架监控第一批）。

设计见 workspace/proactivity/知全-产品下架监控规格-2026-12-20.md：
- 扫描单位是每家保司的「在售清单源」，不是逐款产品；清单集合与库里集合做差分。
- 状态只认枚举 sales_state：on_sale / suspected_off / off_sale / unknown。
  原自由文本 sales_status 保留为备注，不删除、不改写。
- 防误杀：消失 1 次只标 suspected_off，连续 2 次才 off_sale；改名相似配对
  只提示人工确认；渠道不同不差分；抓取失败不改状态；停售不删库，
  条款仍可查，只从对比/在售列表排除（is_comparable）。

本模块纯标准库。ensure_status_schema 靠运行时幂等迁移加列建表，
不改 catalog.db.gz 分片文件本身；启动时可调用 ensure + backfill + seed。
"""
from __future__ import annotations

import difflib
import json
import re
import sqlite3
from collections import Counter
from datetime import date, datetime

ON_SALE = "on_sale"
SUSPECTED_OFF = "suspected_off"
OFF_SALE = "off_sale"
UNKNOWN = "unknown"
STATES = (ON_SALE, SUSPECTED_OFF, OFF_SALE, UNKNOWN)

FETCH_METHODS = ("static", "api", "browser", "manual")
DEFAULT_CHANNEL = "all"

# 基线补齐优先序（规格：569 款空状态全在头部保司，先补这五家）
BASELINE_PRIORITY = ("平安人寿", "中国人寿", "太保", "中信保诚", "中国人民人寿")

# 2026-12-20 已知的披露页（只填已知的，不编造 URL；只知域名+页面名的，
# list_url 填域名、页面名写进 note，具体清单路径待登记时补全）
KNOWN_SOURCES = {
    "前海人寿保险股份有限公司": ("https://foresealife.com/publicInfo.html", "公开信息披露页"),
    "华贵人寿保险股份有限公司": ("https://huaguilife.cn", "产品基本信息页（具体清单路径待补）"),
    "长生人寿保险有限公司": ("https://gwcslife.com", "在售页（具体清单路径待补）"),
    "陆家嘴国泰人寿保险有限责任公司": ("https://cathaylife.cn/zscpnew/index.html", "在售产品页"),
    "国富人寿保险股份有限公司": ("https://e-guofu.com/inSaleProInfo/index.html", "在售产品信息页"),
    "海保人寿保险股份有限公司": (
        "https://haibao-life.com/gkxxpl/cpjbxx/zscp/index.shtml", "公开信息披露·在售产品页"),
    "昆仑健康保险股份有限公司": ("https://kunlunhealth.com.cn", "在售目录（具体清单路径待补）"),
    "太平养老保险股份有限公司": ("https://tppension.cntaiping.com/info-grcp/", "个人产品信息页"),
    "国民养老保险股份有限公司": ("https://guominpension.com", "在售产品信息页（具体清单路径待补）"),
}

_PRODUCT_COLUMNS = {
    # sales_state 默认 '' = 尚未迁移（区别于迁移后判定出的 unknown），
    # 这样 backfill 幂等且不会覆盖监控差分已经判出的状态。
    "sales_state": "TEXT NOT NULL DEFAULT ''",
    "state_checked_at": "TEXT NOT NULL DEFAULT ''",
    "state_source": "INTEGER",
    "off_sale_at": "TEXT NOT NULL DEFAULT ''",
    "state_missing_streak": "INTEGER NOT NULL DEFAULT 0",
    "clause_hash": "TEXT NOT NULL DEFAULT ''",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS insurer_sources(
  id INTEGER PRIMARY KEY,
  insurer TEXT NOT NULL,
  list_url TEXT NOT NULL DEFAULT '',
  fetch_method TEXT NOT NULL DEFAULT 'manual'
    CHECK(fetch_method IN ('static','api','browser','manual')),
  channel TEXT NOT NULL DEFAULT 'all',
  last_success_at TEXT NOT NULL DEFAULT '',
  consecutive_failures INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '',
  UNIQUE(insurer, channel));
CREATE TABLE IF NOT EXISTS status_events(
  id INTEGER PRIMARY KEY,
  product_id TEXT,
  insurer TEXT NOT NULL DEFAULT '',
  event_type TEXT NOT NULL,
  old_state TEXT NOT NULL DEFAULT '',
  new_state TEXT NOT NULL DEFAULT '',
  source_id INTEGER,
  detail TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS status_events_product ON status_events(product_id);
CREATE TABLE IF NOT EXISTS review_queue(
  id INTEGER PRIMARY KEY,
  product_id TEXT,
  insurer TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','resolved')),
  created_at TEXT NOT NULL DEFAULT '',
  resolved_at TEXT NOT NULL DEFAULT '');
CREATE UNIQUE INDEX IF NOT EXISTS review_queue_open_uniq
  ON review_queue(IFNULL(product_id,''), insurer, reason, detail) WHERE status='open';
CREATE TABLE IF NOT EXISTS ingest_candidates(
  id INTEGER PRIMARY KEY,
  insurer TEXT NOT NULL,
  product_name TEXT NOT NULL,
  source_id INTEGER,
  channel TEXT NOT NULL DEFAULT 'all',
  first_seen_at TEXT NOT NULL DEFAULT '',
  last_seen_at TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','ingested','ignored')),
  detail TEXT NOT NULL DEFAULT '',
  UNIQUE(insurer, product_name, channel));
"""


# ---------------------------------------------------------------- 基础工具

def _today() -> str:
    return date.today().isoformat()


def _norm_date(value) -> str:
    """date/datetime/'YYYY-MM-DD[ HH:MM:SS]' → 'YYYY-MM-DD'；空 → 今天。"""
    if value is None or value == "":
        return _today()
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", text)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    raise ValueError(f"无法解析日期：{value!r}")


def _row_get(row, key, default=""):
    if row is None:
        return default
    if isinstance(row, str):
        return row if key == "sales_state" else default
    try:
        keys = row.keys()  # sqlite3.Row / dict
    except AttributeError:
        return getattr(row, key, default)
    return row[key] if key in keys else default


def _event(conn, *, product_id=None, insurer="", event_type, old_state="",
           new_state="", source_id=None, detail="", at=""):
    conn.execute(
        "INSERT INTO status_events(product_id,insurer,event_type,old_state,new_state,"
        "source_id,detail,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (product_id, insurer, event_type, old_state, new_state, source_id,
         detail, at or _today()))


def _enqueue_review(conn, *, product_id=None, insurer="", reason, detail="", at=""):
    conn.execute(
        "INSERT OR IGNORE INTO review_queue(product_id,insurer,reason,detail,created_at)"
        " VALUES(?,?,?,?,?)",
        (product_id, insurer, reason, detail, at or _today()))


def _resolve_review(conn, *, product_id=None, insurer=None, reason, at=""):
    sql = "UPDATE review_queue SET status='resolved',resolved_at=? WHERE status='open' AND reason=?"
    args = [at or _today(), reason]
    if product_id is not None:
        sql += " AND product_id=?"
        args.append(product_id)
    if insurer is not None:
        sql += " AND insurer=?"
        args.append(insurer)
    conn.execute(sql, args)


# ---------------------------------------------------------------- 建表迁移

def ensure_status_schema(conn: sqlite3.Connection) -> dict:
    """幂等迁移：products 加状态列 + 建源注册表/事件/复核队列/补库候选表。

    启动时可调用；不改 catalog.db 分片文件，靠运行时迁移补齐。
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(products)")}
    if not cols:
        raise ValueError("products 表不存在，无法迁移产品状态结构")
    added = []
    for name, decl in _PRODUCT_COLUMNS.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE products ADD COLUMN {name} {decl}")
            added.append(name)
    conn.executescript(_SCHEMA)
    conn.commit()
    return {"added_columns": added}


# ---------------------------------------------------------------- 存量迁移

_DATE_RE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})|(\d{4})年(\d{1,2})月(\d{1,2})日")


def _extract_checked_date(text: str) -> str:
    """从自由文本抽核对日期：优先紧跟「核对」的日期，否则取第一个日期。"""
    found = []
    for m in _DATE_RE.finditer(text or ""):
        y, mo, d = (m.group(1), m.group(2), m.group(3)) if m.group(1) \
            else (m.group(4), m.group(5), m.group(6))
        try:
            found.append((m.start(), m.end(), date(int(y), int(mo), int(d)).isoformat()))
        except ValueError:
            continue
    if not found:
        return ""
    for start, end, iso in found:
        if "核对" in text[end:end + 8] or "核对" in text[max(0, start - 8):start]:
            return iso
    return found[0][2]


def classify_sales_status(text: str) -> tuple[str, str]:
    """自由文本 → (枚举状态, 核对日期)。防误杀：含「复核」一律 unknown。"""
    s = (text or "").strip()
    if not s:
        return UNKNOWN, ""
    if "复核" in s:
        return UNKNOWN, ""
    if "停售" in s or "停止销售" in s:
        return OFF_SALE, _extract_checked_date(s)
    if s.startswith("在售"):
        return ON_SALE, _extract_checked_date(s)
    return UNKNOWN, ""


def backfill(conn: sqlite3.Connection) -> dict:
    """存量迁移：只处理尚未迁移（sales_state=''）的行，保留原自由文本。

    空 → unknown 并进基线队列；含复核 → unknown 并进复核队列；
    以「在售」开头且无复核 → on_sale 并抽核对日期；含停售 → off_sale。
    返回各状态计数（全表口径）及 baseline/review 明细计数。
    """
    ensure_status_schema(conn)
    rows = conn.execute(
        "SELECT product_id,insurer,sales_status FROM products "
        "WHERE sales_state IS NULL OR sales_state=''").fetchall()
    baseline = review = 0
    for product_id, insurer, sales_status in rows:
        state, checked = classify_sales_status(sales_status)
        conn.execute(
            "UPDATE products SET sales_state=?,state_checked_at=?,off_sale_at=? "
            "WHERE product_id=?",
            (state, checked, checked if state == OFF_SALE else "", product_id))
        if not (sales_status or "").strip():
            baseline += 1
            _enqueue_review(conn, product_id=product_id, insurer=insurer,
                            reason="baseline_unknown",
                            detail="sales_status 为空，基线待补齐")
        elif state == UNKNOWN:
            review += 1
            _enqueue_review(conn, product_id=product_id, insurer=insurer,
                            reason="status_review", detail=(sales_status or "")[:200])
    conn.commit()
    counts = status_distribution(conn)
    counts["migrated"] = len(rows)
    counts["baseline"] = baseline
    counts["review"] = review
    return counts


# ---------------------------------------------------------------- 源注册表

def seed_sources(conn: sqlite3.Connection) -> dict:
    """86 家逐家登记一行清单源：已知的填披露页+browser，未知标 manual 待登记。

    幂等；已人工登记过的源（list_url 非空）不覆盖。
    """
    ensure_status_schema(conn)
    insurers = [r[0] for r in conn.execute(
        "SELECT DISTINCT insurer FROM products ORDER BY insurer")]
    now = _today()
    for insurer in insurers:
        known = KNOWN_SOURCES.get(insurer)
        if known:
            url, note = known
            method = "browser"
            note = f"{note}；覆盖渠道待确认"
        else:
            url, method, note = "", "manual", "清单源待登记（URL 未知，不编造）；覆盖渠道待确认"
        conn.execute(
            "INSERT INTO insurer_sources(insurer,list_url,fetch_method,channel,note,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(insurer,channel) DO UPDATE SET "
            "list_url=excluded.list_url,fetch_method=excluded.fetch_method,"
            "note=excluded.note,updated_at=excluded.updated_at "
            "WHERE insurer_sources.list_url='' AND excluded.list_url!=''",
            (insurer, url, method, DEFAULT_CHANNEL, note, now, now))
    conn.commit()
    return source_coverage(conn)


def source_coverage(conn: sqlite3.Connection) -> dict:
    ensure_status_schema(conn)
    total = conn.execute("SELECT COUNT(*) FROM insurer_sources").fetchone()[0]
    by_method = dict(conn.execute(
        "SELECT fetch_method,COUNT(*) FROM insurer_sources GROUP BY fetch_method"))
    with_url = conn.execute(
        "SELECT COUNT(*) FROM insurer_sources WHERE list_url!=''").fetchone()[0]
    return {"total": total, "by_method": by_method, "with_url": with_url,
            "manual_pending": by_method.get("manual", 0)}


# ---------------------------------------------------------------- 差分核心

_INSURER_SUFFIX_RE = re.compile(
    r"(保险股份有限公司|保险有限责任公司|人寿保险股份有限公司|人寿保险有限责任公司|"
    r"养老保险股份有限公司|健康保险股份有限公司|相互保险社|保险公司|人寿|养老|健康)+$")
_BRACKET_RE = re.compile(r"[（(][^）)]*[）)]")
_PUNCT_RE = re.compile(r"[\s·・\-—_，,。．.、/\\|]+")


def _normalize_name(name: str, insurer: str = "") -> str:
    """去保司前缀、括号版本、标点后比对（改名/换版识别）。"""
    s = _BRACKET_RE.sub("", name or "")
    s = _PUNCT_RE.sub("", s)
    prefixes = set()
    if insurer:
        prefixes.add(_PUNCT_RE.sub("", insurer))
        short = _INSURER_SUFFIX_RE.sub("", insurer)
        prefixes.add(short)
        prefixes.add(short + "人寿")
        prefixes.add(short + "保险")
    for p in sorted(prefixes, key=len, reverse=True):
        if p and s.startswith(p) and len(s) > len(p):
            s = s[len(p):]
            break
    return s


def name_similarity(old_name: str, new_name: str, insurer: str = "") -> float:
    a, b = _normalize_name(old_name, insurer), _normalize_name(new_name, insurer)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


RENAME_THRESHOLD = 0.82


def diff_insurer(conn: sqlite3.Connection, insurer: str, current_names,
                 source_id: int, checked_at=None, channel: str | None = None) -> dict:
    """一家保司的清单差分。current_names = 本次清单抓到的在售产品名集合。

    - 两边都有 → on_sale，刷新核对日期、清零连续消失次数；
    - 消失 1 次 → suspected_off（进复核队列）；连续 2 次 → off_sale + 停售日期；
      原本 unknown 的消失不判（从未确认过在售），只进复核队列；
    - 新出现 → 补库候选队列；与消失产品高度相似 → 改名配对提示，
      不自动判一停一新（旧款状态不变、新名不进候选队列）；
    - channel 与源登记不一致 → 拒绝差分（渠道专属不等于停售）。
    """
    ensure_status_schema(conn)
    checked = _norm_date(checked_at)
    src = conn.execute(
        "SELECT id,insurer,channel FROM insurer_sources WHERE id=?",
        (source_id,)).fetchone()
    if src is None:
        raise ValueError(f"清单源不存在：source_id={source_id}")
    if src[1] != insurer:
        raise ValueError(f"清单源 {source_id} 属于「{src[1]}」，与差分保司「{insurer}」不一致，拒绝差分")
    src_channel = src[2] or DEFAULT_CHANNEL
    use_channel = channel if channel is not None else src_channel
    if use_channel != src_channel:
        raise ValueError(
            f"渠道不一致：本次清单渠道「{use_channel}」与源登记覆盖渠道「{src_channel}」不同，"
            "渠道专属不等于停售，拒绝差分")

    current = []
    seen = set()
    for n in current_names or []:
        n = (n or "").strip()
        if n and n not in seen:
            seen.add(n)
            current.append(n)
    current_set = set(current)

    cols = {r[1] for r in conn.execute("PRAGMA table_info(products)")}
    test_filter = " AND is_test=0" if "is_test" in cols else ""
    rows = conn.execute(
        "SELECT product_id,product_name,sales_state,state_missing_streak FROM products "
        f"WHERE insurer=?{test_filter}", (insurer,)).fetchall()
    by_name = {r[1]: r for r in rows}

    present = [by_name[n] for n in current if n in by_name]
    disappeared = [r for r in rows if r[1] not in current_set]
    new_names = [n for n in current if n not in by_name]

    # 改名配对先算：配上的旧款不判消失、新名不进候选
    rename_pairs, paired_old, paired_new = [], set(), set()
    scored = []
    for r in disappeared:
        if (r[2] or UNKNOWN) not in (ON_SALE, SUSPECTED_OFF):
            continue
        for n in new_names:
            sim = name_similarity(r[1], n, insurer)
            if sim >= RENAME_THRESHOLD:
                scored.append((sim, r, n))
    for sim, r, n in sorted(scored, key=lambda x: -x[0]):
        if r[0] in paired_old or n in paired_new:
            continue
        paired_old.add(r[0])
        paired_new.add(n)
        pair = {"old_product_id": r[0], "old_name": r[1], "new_name": n,
                "similarity": round(sim, 3)}
        rename_pairs.append(pair)
        _enqueue_review(conn, product_id=r[0], insurer=insurer,
                        reason="rename_candidate",
                        detail=json.dumps(pair, ensure_ascii=False), at=checked)
        _event(conn, product_id=r[0], insurer=insurer, event_type="rename_candidate",
               old_state=r[2] or UNKNOWN, new_state=r[2] or UNKNOWN,
               source_id=source_id, detail=json.dumps(pair, ensure_ascii=False),
               at=checked)

    result = {"insurer": insurer, "source_id": source_id, "channel": use_channel,
              "checked_at": checked, "present": [], "suspected_off": [],
              "off_sale": [], "unknown_missing": [], "new_candidates": [],
              "rename_pairs": rename_pairs}

    for product_id, name, state, _streak in present:
        old = state or UNKNOWN
        conn.execute(
            "UPDATE products SET sales_state=?,state_checked_at=?,state_source=?,"
            "off_sale_at='',state_missing_streak=0 WHERE product_id=?",
            (ON_SALE, checked, source_id, product_id))
        if old != ON_SALE:
            _event(conn, product_id=product_id, insurer=insurer,
                   event_type="state_change", old_state=old, new_state=ON_SALE,
                   source_id=source_id, detail="清单差分确认在售", at=checked)
        _resolve_review(conn, product_id=product_id, reason="suspected_off", at=checked)
        _resolve_review(conn, product_id=product_id, reason="baseline_unknown", at=checked)
        _resolve_review(conn, product_id=product_id, reason="status_review", at=checked)
        result["present"].append(name)

    for product_id, name, state, streak in disappeared:
        if product_id in paired_old:
            continue
        old = state or UNKNOWN
        if old == OFF_SALE:
            continue
        if old == UNKNOWN:
            _enqueue_review(conn, product_id=product_id, insurer=insurer,
                            reason="missing_unknown",
                            detail="状态未确认且未出现在在售清单，需人工核对", at=checked)
            result["unknown_missing"].append(name)
            continue
        streak = (streak or 0) + 1
        if streak >= 2:
            conn.execute(
                "UPDATE products SET sales_state=?,state_checked_at=?,state_source=?,"
                "off_sale_at=?,state_missing_streak=? WHERE product_id=?",
                (OFF_SALE, checked, source_id, checked, streak, product_id))
            _event(conn, product_id=product_id, insurer=insurer,
                   event_type="state_change", old_state=old, new_state=OFF_SALE,
                   source_id=source_id,
                   detail=f"连续 {streak} 次未出现在在售清单，判定停售", at=checked)
            _resolve_review(conn, product_id=product_id, reason="suspected_off", at=checked)
            result["off_sale"].append(name)
        else:
            conn.execute(
                "UPDATE products SET sales_state=?,state_checked_at=?,state_source=?,"
                "state_missing_streak=? WHERE product_id=?",
                (SUSPECTED_OFF, checked, source_id, streak, product_id))
            _event(conn, product_id=product_id, insurer=insurer,
                   event_type="state_change", old_state=old, new_state=SUSPECTED_OFF,
                   source_id=source_id, detail="第 1 次未出现在在售清单，疑似下架",
                   at=checked)
            _enqueue_review(conn, product_id=product_id, insurer=insurer,
                            reason="suspected_off",
                            detail=f"连续消失 {streak} 次，待复核是否停售", at=checked)
            result["suspected_off"].append(name)

    for n in new_names:
        if n in paired_new:
            continue
        conn.execute(
            "INSERT INTO ingest_candidates(insurer,product_name,source_id,channel,"
            "first_seen_at,last_seen_at,detail) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(insurer,product_name,channel) DO UPDATE SET "
            "last_seen_at=excluded.last_seen_at,source_id=excluded.source_id",
            (insurer, n, source_id, use_channel, checked, checked,
             "清单差分发现的新产品候选"))
        _event(conn, insurer=insurer, event_type="new_candidate",
               source_id=source_id, detail=n, at=checked)
        result["new_candidates"].append(n)

    conn.execute(
        "UPDATE insurer_sources SET last_success_at=?,consecutive_failures=0,"
        "updated_at=? WHERE id=?", (checked, checked, source_id))
    _resolve_review(conn, insurer=insurer, reason="fetch_failure", at=checked)
    conn.commit()
    result["counts"] = {k: len(result[k]) for k in
                        ("present", "suspected_off", "off_sale",
                         "unknown_missing", "new_candidates", "rename_pairs")}
    return result


# ---------------------------------------------------------------- 失败与哈希

def record_fetch_failure(conn: sqlite3.Connection, source_id: int,
                         failed_at=None, error: str = "") -> dict:
    """抓取失败：产品状态一律不变，只记失败计数；连败 >=3 进人工队列。"""
    ensure_status_schema(conn)
    at = _norm_date(failed_at)
    src = conn.execute(
        "SELECT insurer,consecutive_failures FROM insurer_sources WHERE id=?",
        (source_id,)).fetchone()
    if src is None:
        raise ValueError(f"清单源不存在：source_id={source_id}")
    insurer, failures = src[0], (src[1] or 0) + 1
    conn.execute(
        "UPDATE insurer_sources SET consecutive_failures=?,updated_at=? WHERE id=?",
        (failures, at, source_id))
    _event(conn, insurer=insurer, event_type="fetch_failure", source_id=source_id,
           detail=error or f"连续失败 {failures} 次", at=at)
    manual = failures >= 3
    if manual:
        _enqueue_review(conn, insurer=insurer, reason="fetch_failure",
                        detail=f"清单源连续抓取失败 {failures} 次，需人工复核", at=at)
    conn.commit()
    return {"source_id": source_id, "insurer": insurer,
            "consecutive_failures": failures, "manual_queue": manual}


def record_clause_hash(conn: sqlite3.Connection, product_id: str, new_hash: str,
                       checked_at=None) -> dict:
    """条款哈希变化只记版本更新事件（触发条款段落更新），在售状态不变。

    条款 PDF 还能打开 ≠ 在售，所以这里绝不碰 sales_state/state_checked_at。
    """
    ensure_status_schema(conn)
    at = _norm_date(checked_at)
    row = conn.execute(
        "SELECT insurer,sales_state,clause_hash FROM products WHERE product_id=?",
        (product_id,)).fetchone()
    if row is None:
        raise ValueError(f"产品不存在：{product_id}")
    insurer, state, old_hash = row[0], row[1] or UNKNOWN, row[2] or ""
    new_hash = (new_hash or "").strip()
    if old_hash == new_hash:
        return {"product_id": product_id, "changed": False, "state": state,
                "old_hash": old_hash, "new_hash": new_hash}
    conn.execute("UPDATE products SET clause_hash=? WHERE product_id=?",
                 (new_hash, product_id))
    _event(conn, product_id=product_id, insurer=insurer,
           event_type="clause_hash_baseline" if not old_hash else "clause_version_changed",
           old_state=state, new_state=state,
           detail=f"条款哈希 {old_hash or '(无)'} → {new_hash}", at=at)
    conn.commit()
    return {"product_id": product_id, "changed": bool(old_hash), "state": state,
            "old_hash": old_hash, "new_hash": new_hash}


# ---------------------------------------------------------------- 查询辅助

def status_distribution(conn: sqlite3.Connection) -> dict:
    ensure_status_schema(conn)
    counts = Counter()
    for state, n in conn.execute(
            "SELECT sales_state,COUNT(*) FROM products GROUP BY sales_state"):
        counts[state if state in STATES else UNKNOWN] += n
    out = {s: counts.get(s, 0) for s in STATES}
    out["total"] = sum(out.values())
    return out


def state_label(product, today=None, stale_after_days: int = 14) -> str:
    """报告展示文案。product 可为 dict / sqlite3.Row / 状态字符串。"""
    state = _row_get(product, "sales_state", "") or UNKNOWN
    if state == OFF_SALE:
        off_at = _row_get(product, "off_sale_at", "")
        return f"已停售（{off_at}）" if off_at else "已停售"
    if state == SUSPECTED_OFF:
        return "疑似下架"
    if state != ON_SALE:
        return "在售状态待复核"
    checked = _row_get(product, "state_checked_at", "")
    if not checked:
        return "在售（核对日期缺失）"
    try:
        checked_date = date.fromisoformat(_norm_date(checked))
        today_date = date.fromisoformat(_norm_date(today)) if today else date.today()
    except ValueError:
        return "在售"
    age = (today_date - checked_date).days
    if age > stale_after_days:
        return f"状态核对已过期{age}天"
    return "在售"


def latest_checked_at(conn: sqlite3.Connection) -> str | None:
    """最近一次状态核对日期（state_checked_at 最大值），供报告页脚，不写死。"""
    ensure_status_schema(conn)
    row = conn.execute(
        "SELECT MAX(state_checked_at) FROM products "
        "WHERE state_checked_at IS NOT NULL AND state_checked_at!=''").fetchone()
    return row[0] if row and row[0] else None


def footer_label(conn: sqlite3.Connection) -> str:
    latest = latest_checked_at(conn)
    if not latest:
        return "产品状态核对日期待补齐"
    d = date.fromisoformat(_norm_date(latest))
    return f"产品状态核对至{d.month}月{d.day}日"


def baseline_queue(conn: sqlite3.Connection) -> list[dict]:
    """基线队列：sales_status 为空的 unknown 按保司分组计数，头部五家优先。"""
    ensure_status_schema(conn)
    rows = conn.execute(
        "SELECT insurer,COUNT(*) FROM products "
        "WHERE (sales_status IS NULL OR TRIM(sales_status)='') "
        "AND (sales_state IS NULL OR sales_state IN ('','unknown')) "
        "GROUP BY insurer").fetchall()

    def rank(insurer: str) -> tuple[int, str]:
        for i, kw in enumerate(BASELINE_PRIORITY):
            if kw in insurer:
                return (i, insurer)
        return (len(BASELINE_PRIORITY), insurer)

    out = [{"insurer": insurer, "count": n,
            "priority": rank(insurer)[0] + 1 if rank(insurer)[0] < len(BASELINE_PRIORITY) else None}
           for insurer, n in rows]
    out.sort(key=lambda x: (rank(x["insurer"])[0], -x["count"], x["insurer"]))
    return out


def is_comparable(state) -> bool:
    """停售不进对比/在售列表；疑似下架与待复核仍可比，但须带标注。"""
    value = _row_get(state, "sales_state", "") if not isinstance(state, str) else state
    return value != OFF_SALE


def is_clause_queryable(state) -> bool:
    """条款问答任何状态都可查（含已停售，存量保单年检/理赔要用）。"""
    return True
