"""利益演示：只用 kb/benefit/*.json 里从官方说明书还原、并通过自检的现金价值表。

- 每个文件只对应说明书里的一组示例条件（年龄 / 性别 / 交费期），请求条件不一致就返回「尚未收录」，不外推。
- 内部收益率（IRR）：保费按每个保单年度初交，退保取第 n 年末现金价值，解 NPV=0（二分法）。
- 含金量：本工具口径 = 第 n 年末现金价值 ÷ 截至第 n 年累计已交保费（行业没有统一定义，页面写明口径）。
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from hengce_core import cash_table as cashmod
from hengce_core import jsonl_store as jsonlmod
from hengce_core import shard_store as shardmod

DIR = Path(__file__).resolve().parent.parent / "kb" / "benefit"


def _load_shard_index(location: str) -> tuple[dict, str]:
    """读分片索引，返回 (index, via)，via 为 'api' / 'raw' / 'local'。
    URL 是 GitHub raw 地址时先走 GitHub API contents（带 token），失败再试 raw 一次；
    仍失败时抛错，消息里含两路的 HTTP 状态（401=token 无效，404=仓/路径不对或无权访问，
    无 token 时私有仓 API 一律 404）。非 GitHub 的 URL 沿用旧路直接 GET；本地路径读文件。"""
    if location.startswith(("http://", "https://")):
        gh = shardmod.parse_github_raw_url(location)
        if gh is not None:
            owner, repo, branch, path = gh
            token = os.environ.get("ZHQUAN_BENEFIT_DATA_TOKEN", "")
            print(f"[benefit] token {'已配置' if token else '未配置'}（ZHQUAN_BENEFIT_DATA_TOKEN）",
                  file=sys.stderr)
            try:
                data = shardmod.github_api_get_file(owner, repo, branch, path, token)
                return json.loads(data.decode("utf-8")), "api"
            except Exception as api_exc:  # noqa: BLE001 - API 失败就试 raw
                try:
                    data = shardmod.fetch_url_bytes(location, token)
                    return json.loads(data.decode("utf-8")), "raw"
                except Exception as raw_exc:  # noqa: BLE001 - 两路都失败才抛
                    raise RuntimeError(
                        f"GitHub API 失败（{api_exc}）；raw 失败（{raw_exc}）") from api_exc
        req = urllib.request.Request(location)
        token = os.environ.get("ZHQUAN_BENEFIT_DATA_TOKEN", "")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8")), "raw"
    return shardmod.load_index(location), "local"


def _safe_log_location(location: str) -> str:
    """日志用地址：URL 只留 scheme://host/path（去 userinfo/query/fragment），
    本地路径原样。token 走请求头，不在地址里；即便如此也不把原始 URL 原样打日志。"""
    if location.startswith(("http://", "https://")):
        parts = urlsplit(location)
        host = parts.hostname or ""
        if parts.port:
            host = f"{host}:{parts.port}"
        return f"{parts.scheme}://{host}{parts.path}"
    return location


def _init_cash():
    """分片试点接线（2027-01-01）：import 时不再全量 load_all()。

    配了 ZHQUAN_SHARD_INDEX 就走 LazyCash（按款取分片 + 两层缓存）；
    没配索引，或索引读不到，就回退到旧的 load_all()（行为与原来一致，
    只是启动慢——部署时务必配索引，见 SHARDED-DEPLOY-WIRING-REPORT.md）。
    索引有两种格式：分片索引 {"products": [...]} 走 ShardStore；
    dict 形 JSONL 清单 {product_id: {file, insurer, product_name,
    product_type}} 走 JsonlStore（按 file 取 data/*.jsonl.gz 批次，
    渲染成 cash_value.txt 再读，可读性由 load_book 判定，见
    hengce_core/jsonl_store.py）。环境变量：ZHQUAN_SHARD_INDEX（索引文件
    路径或 URL）、ZHQUAN_SHARD_SOURCE（分片/批次根目录或 raw 根地址；缺省
    取索引所在目录）、ZHQUAN_SHARD_CACHE（磁盘缓存目录；缺省系统临时目录下）。
    索引与分片默认先走 GitHub API contents（带 token），失败再试 raw 一次；
    启动日志（stderr，[benefit] 前缀）：三条路各打一行，只含计数与脱敏地址，
    不含 token/密钥——线上仍 12 时靠这行定位是没配索引、索引读失败，
    还是索引里可读的款本来就少。API 失败时日志含 HTTP 状态（401=token 无效，
    404=仓/路径不对或无权访问）。"""
    location = os.environ.get("ZHQUAN_SHARD_INDEX", "")
    if not location:
        print("[benefit] 未配 ZHQUAN_SHARD_INDEX，lazy empty, no load_all", file=sys.stderr)
        return cashmod.load_all() if os.environ.get("ZHQUAN_BENEFIT_LOAD_ALL") == "1" else {}  # OOM fix: startup reads index manifest IDs only; per-product lazy load, never load_all by default
    try:
        index, via = _load_shard_index(location)
    except Exception as exc:  # noqa: BLE001 - 索引读不到就回退旧路，不让启动直接崩
        print(f"[benefit] 分片索引读不到 ({_safe_log_location(location)})：{exc}，lazy empty, no load_all",
              file=sys.stderr)
        return cashmod.load_all() if os.environ.get("ZHQUAN_BENEFIT_LOAD_ALL") == "1" else {}  # OOM fix: startup reads index manifest IDs only; per-product lazy load, never load_all by default
    products = index.get("products", []) if isinstance(index, dict) else []
    via_text = {"api": "API", "raw": "raw", "local": "本地"}[via]
    if jsonlmod.is_jsonl_manifest(index):
        # dict 形 JSONL 清单（116 款）：按 file 取批次渲染，不走分片路径。
        print(f"[benefit] {via_text} 清单已读 ({_safe_log_location(location)})："
              f"LazyCash(JSONL)，清单 {len(index)} 款", file=sys.stderr)
        source_env = os.environ.get("ZHQUAN_SHARD_SOURCE", "")
        if source_env:
            source = source_env if source_env.startswith(("http://", "https://")) \
                else Path(source_env)
        elif location.startswith(("http://", "https://")):
            source = location.rsplit("/index.json", 1)[0]
        else:
            source = Path(location).parent
        import tempfile
        cache_dir = Path(os.environ.get("ZHQUAN_SHARD_CACHE", "") or
                         Path(tempfile.gettempdir()) / "zhiquan-shard-cache")
        store = jsonlmod.JsonlStore(index, source, cache_dir,
                                    local_dir=cashmod.SOURCES)
        return shardmod.LazyCash(store)
    readable = sum(1 for e in products if isinstance(e, dict) and e.get("readable"))
    print(f"[benefit] {via_text} 索引已读 ({_safe_log_location(location)})：LazyCash，"
          f"索引 {len(products)} 款，可读 {readable} 款", file=sys.stderr)
    source_env = os.environ.get("ZHQUAN_SHARD_SOURCE", "")
    if source_env:
        source = source_env if source_env.startswith(("http://", "https://")) \
            else Path(source_env)
    elif location.startswith(("http://", "https://")):
        source = location.rsplit("/index.json", 1)[0]
    else:
        source = Path(location).parent
    import tempfile
    cache_dir = Path(os.environ.get("ZHQUAN_SHARD_CACHE", "") or
                     Path(tempfile.gettempdir()) / "zhiquan-shard-cache")
    store = shardmod.ShardStore(index, source, cache_dir,
                                local_dir=cashmod.SOURCES)
    return shardmod.LazyCash(store)


CASH = _init_cash()


def indexed_readable_pids() -> set:
    """server.py meta() 用：分片索引里 readable 的款，或 JSONL 清单里扫描后
    可读的款。JsonlStore readable_pids() 只回 manifest ID，不扫描/加载产品数据 (OOM fix)
    （之后读 sidecar）；ShardStore 没有该方法时走原来的索引 readable 标记。

    没配索引（CASH 是旧的全量 dict）时回退到原来的算法——全量 CASH 里
    rows 非空或 formula 的款。"""
    if isinstance(CASH, shardmod.LazyCash):
        readable = getattr(CASH.store, "readable_pids", None)
        if callable(readable):
            return set(readable())
        return set(CASH.store.index)  # OOM fix: manifest IDs only, no product data loaded
    return {pid for pid, book in CASH.items() if book.rows or book.kind == "formula"}
DISCLAIMER = ("利益演示数字摘自保险公司公开的产品说明书示例，内部收益率与含金量为本工具按说明书现金价值计算，"
              "仅供查询参考，不构成投保建议，以保险合同及保险公司出具的计划书为准。")
IRR_DEF = "内部收益率：保费按每个保单年度初交，在该年末按现金价值退保，使现金流净现值为 0 的年化利率。"
GOLD_DEF = "含金量（本工具口径）：该年末现金价值 ÷ 截至该年累计已交保费。"


def _valid(doc: dict) -> bool:
    c = doc.get("condition") or {}
    rows = doc.get("rows") or []
    if not rows or not c.get("premium") or not c.get("pay_years"):
        return False
    for r in rows:
        if r.get("cash_value") is None or r["cum_premium"] != c["premium"] * min(r["year"], c["pay_years"]):
            return False
        if r["age"] != c["age"] + r["year"]:
            return False
    return True


def load(directory: Path = DIR) -> dict:
    out = {}
    for p in sorted(Path(directory).glob("*.json")):
        try:
            doc = json.loads(p.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if _valid(doc):
            out[doc["product_id"]] = doc
    return out


def irr(premium: float, pay_years: int, year: int, cash_value: float) -> float | None:
    """年初交 min(year, pay_years) 期保费，第 year 年末取回 cash_value。"""
    k = min(year, pay_years)
    if cash_value <= 0 or k <= 0:
        return None

    def npv(r):
        return sum(-premium / (1 + r) ** t for t in range(k)) + cash_value / (1 + r) ** year

    lo, hi = -0.99, 1.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def table(doc: dict) -> list:
    c = doc["condition"]
    rows = []
    for r in doc["rows"]:
        rate = irr(c["premium"], c["pay_years"], r["year"], r["cash_value"])
        rows.append({**r, "irr": None if rate is None else round(rate * 100, 2),
                     "gold": round(r["cash_value"] / r["cum_premium"], 4) if r["cum_premium"] else None})
    return rows


def first_breakeven(rows: list):
    for r in rows:
        if r["cash_value"] >= r["cum_premium"]:
            return r["year"]
    return None


def condition_text(c: dict) -> str:
    return f"{c['age']} 周岁 · {c['gender']} · {c['pay_mode']} {c['pay_years']} 年 · 年交保费 {c['premium']:,} 元"


def _plain_digits(text: str) -> str:
    return re.sub(r"(?<=\d),(?=\d)", "", text or "")


def publishable(doc: dict, manual_text: str) -> bool:
    """对外展示的前提：每一格现金价值都能在已入库说明书正文里对上，保费也能对上，且现金价值不随年度下降。

    对不上的不展示，也不补数字。
    """
    if not _valid(doc) or not manual_text:
        return False
    norm = _plain_digits(manual_text)
    cvs = []
    for r in doc["rows"]:
        cv = int(r["cash_value"])
        cvs.append(cv)
        if not re.search(rf"(?<!\d){cv}(?!\d)", norm):
            return False
    prem = int(doc["condition"]["premium"])
    if not re.search(rf"(?<!\d){prem}(?!\d)", norm):
        return False
    return all(b >= a for a, b in zip(cvs, cvs[1:]))


def _miss(status: str, message: str) -> dict:
    return {"ok": False, "status": status, "message": message}


def _manual_hit(doc: dict, age, gender, pay_years, sum_assured) -> bool:
    c = doc["condition"]
    if (age, gender, pay_years) != (c["age"], c["gender"], c["pay_years"]):
        return False
    return sum_assured in (None, "", c.get("sum_assured"))


def _scale(unit: int, amount) -> tuple[int, str] | None:
    """金额没填就按表头单位原格展示。填了就必须是单位的整数倍，否则不对格。"""
    if amount in (None, ""):
        return 1, ""
    try:
        amount = int(amount)
    except (TypeError, ValueError):
        return None
    if amount <= 0 or amount % unit != 0:
        return None
    return amount // unit, ""


def _norm_period(period):
    """调用方给的保险期间 -> 系列 key 里的 period token：年数（int），或原文字符串
    （终身/保至70周岁等）；None/空 -> None。写法与建表时的 _period_token 同一套归一，
    「5」「5年」「5 年」都算 5。"""
    if period is None or period == "":
        return None
    if isinstance(period, bool):
        return None
    if isinstance(period, int):
        return period
    if isinstance(period, float) and period.is_integer():
        return int(period)
    return cashmod._period_token(str(period))


def _period_label(period) -> str:
    """保险期间展示：年数加「年」，原文期间原样。"""
    return f"{period}年" if isinstance(period, int) else str(period)


def _table_demo(book: cashmod.CashBook, pid: str, age, gender, pay_years, sum_assured, premium,
                period=None) -> dict:
    period = _norm_period(period)
    series = book.series(pay_years, gender, age, period)
    if not series:
        span = book.conditions()
        cond_text = (f"{age} 周岁 · {gender} · "
                     f"{'趸交' if pay_years == 0 else str(pay_years) + ' 年交'}")
        avail = book.periods_for(pay_years, gender, age)
        if avail:
            avail_text = "、".join(_period_label(p) for p in avail)
            if period is not None:
                return _miss("condition_mismatch",
                             f"数据补充中。现金价值表里没有这一格（{cond_text} · "
                             f"保险期间 {_period_label(period)}）。"
                             f"这一条件可选的保险期间：{avail_text}。不外推，也不插值。")
            return _miss("condition_mismatch",
                         f"数据补充中。现金价值表里这一格（{cond_text}）对应多档保险期间"
                         f"（{avail_text}），请指定保险期间，不猜是哪一档。"
                         f"表内年龄 {span['ages'][0]}–{span['ages'][1]} 周岁，交费期 {span['pay_years']}。"
                         "不外推，也不插值。")
        return _miss("condition_mismatch",
                     f"数据补充中。现金价值表里没有这一格（{cond_text}）。"
                     f"表内年龄 {span['ages'][0]}–{span['ages'][1]} 周岁，交费期 {span['pay_years']}。"
                     "不外推，也不插值。")
    if book.kind == "sum":
        scaled = _scale(book.unit, sum_assured)
        amount = book.unit if sum_assured in (None, "") else int(sum_assured)
        basis = f"每{book.unit}元基本保险金额"
    else:
        scaled = _scale(book.unit, premium)
        amount = book.unit if premium in (None, "") else int(premium)
        basis = f"每{book.unit}元年交保费"
    if not scaled:
        return _miss("condition_mismatch",
                     f"数据补充中。表头写的是{basis}。填写的金额不是这个单位的整数倍，不按比例另算。")
    factor, _ = scaled
    rows = []
    for i, cell in enumerate(series, 1):
        if not book.cell_in_source(cell):
            return _miss("not_collected", "数据补充中。这一格的数字在现金价值表原文里对不上，不展示。")
        shown = cell * factor
        row = {"year": i, "age": age + i, "cash_value": shown, "source_cell": cell,
               "premium": None, "cum_premium": None, "irr": None, "gold": None}
        if book.kind == "premium":
            paid = amount if pay_years == 0 else amount * min(i, pay_years)
            row["cum_premium"] = paid
            row["premium"] = amount if pay_years == 0 or i <= pay_years else 0
            rate = irr(amount, 1 if pay_years == 0 else pay_years, i, shown)
            row["irr"] = None if rate is None else round(rate * 100, 2)
            row["gold"] = round(shown / paid, 4) if paid else None
        rows.append(row)
    label = f"{age} 周岁 · {gender} · {'趸交' if pay_years == 0 else str(pay_years) + ' 年交'} · {basis}"
    if period is not None:
        label += f" · 保险期间 {_period_label(period)}"
    if factor != 1:
        label += f" · 按表头换算为 {amount} 元"
    note = "保证部分，不含红利。" if book.guaranteed_only else "现金价值表原格。"
    return {"ok": True, "product_id": pid, "mode": "table", "condition_text": label,
            **({"period": period} if period is not None else {}),
            "rows": rows, "breakeven_year": first_breakeven([r for r in rows if r["cum_premium"]]),
            "source": {"doc": "现金价值表", "url": "", "pages": [], "timing": note + "每个数字都能在原表里找到。"},
            "scope": basis, "irr_def": IRR_DEF, "gold_def": GOLD_DEF, "disclaimer": DISCLAIMER,
            "guaranteed_only": book.guaranteed_only}


def _formula_demo(book: cashmod.CashBook, pid: str, premium, elapsed_days, cover_days) -> dict:
    formula = book.formula
    for token in ("现金价值", "保险费", "32%", "已经过日数", "所保障的日数"):
        if token not in book.text:
            return _miss("not_collected", "数据补充中。公式里的参数在原文里对不上，不计算。")
    if premium in (None, "") or elapsed_days in (None, "") or cover_days in (None, ""):
        return _miss("condition_mismatch",
                     "数据补充中。这款只有合同公式，没有年度现金价值表。要计算需同时给出保险费、已经过日数和保障日数。"
                     f"公式原文：{formula}")
    try:
        premium_n = float(premium)
        elapsed_n = int(elapsed_days)
        cover_n = int(cover_days)
    except (TypeError, ValueError):
        return _miss("condition_mismatch", "数据补充中。保险费、已经过日数、保障日数都要是原文公式里的数，不能空。")
    if premium_n <= 0 or cover_n <= 0 or elapsed_n < 0 or elapsed_n > cover_n:
        return _miss("condition_mismatch", "数据补充中。已经过日数不能大于保障日数，保险费要大于 0。不另设假设。")
    value = premium_n * (1 - 0.32) * (1 - elapsed_n / cover_n)
    return {"ok": True, "product_id": pid, "mode": "formula", "formula": formula,
            "condition_text": f"保险费 {premium_n:g} 元 · 已经过 {elapsed_n} 日 · 保障 {cover_n} 日",
            "rows": [{"year": None, "age": None, "cash_value": round(value, 2), "source_cell": None,
                      "premium": premium_n, "cum_premium": None, "irr": None, "gold": None}],
            "breakeven_year": None,
            "source": {"doc": "现金价值表", "url": "", "pages": [], "timing": "按合同公式计算。"},
            "scope": "按合同公式计算", "calc_note": "按合同公式计算",
            "irr_def": IRR_DEF, "gold_def": GOLD_DEF, "disclaimer": DISCLAIMER}


def demo(docs: dict, pid: str, age, gender, pay_years, sum_assured=None, premium=None,
         elapsed_days=None, cover_days=None, period=None) -> dict:
    """返回 {"ok": True, ...} 或 {"ok": False, "status": "not_collected"|"condition_mismatch", "message": ...}
    period：保险期间（年数 int，或「终身」「保至70周岁」等原文；「5」「5年」都算 5）。
    多期间表指定期间时按四元组取系列；不指定时对应多档期间返回 condition_mismatch
    并列出可选期间，不猜。单期间表不传 period 时行为不变；manual/公式路径不受 period 影响。"""
    doc = docs.get(pid)
    if doc and _manual_hit(doc, age, gender, pay_years, sum_assured):
        c = doc["condition"]
        rows = table(doc)
        return {"ok": True, "product_id": pid, "product_name": doc["product_name"], "insurer": doc["insurer"],
                "mode": "manual", "condition": c, "condition_text": condition_text(c), "rows": rows,
                "breakeven_year": first_breakeven(rows), "source": doc["source"], "scope": doc["scope"],
                "irr_def": IRR_DEF, "gold_def": GOLD_DEF, "disclaimer": DISCLAIMER}
    book = CASH.get(pid)
    if book and book.kind == "formula":
        res = _formula_demo(book, pid, premium, elapsed_days, cover_days)
        if doc:
            res.setdefault("product_name", doc.get("product_name", ""))
        return res
    if book and book.rows:
        return _table_demo(book, pid, age, gender, pay_years, sum_assured, premium, period)
    if doc:
        c = doc["condition"]
        return _miss("condition_mismatch",
                     f"数据补充中。这款产品只收录了说明书示例条件（{condition_text(c)}）的现金价值。"
                     f"你填的条件（{age} 周岁 · {gender} · {pay_years} 年交）没有现金价值表，不做推算。"
                     "需要保险公司官方现金价值表或该条件的计划书。")
    # 分片接线：已加载的 book 自带原文（.text），先查它，不再直接读本地 SOURCES；
    # book 不存在（表读不懂、load_book 返回 None）时，若该款在分片索引里，
    # 用分片原文判分红（线上没有本地 SOURCES）；不在索引里的款仍按旧路读本地表。
    book_text = book.text if book is not None else None
    if book_text is None and isinstance(CASH, shardmod.LazyCash):
        book_text = CASH.store.raw_text(pid)
    if book_text is None:
        text_path = cashmod.SOURCES / pid / "cash_value.txt"
        if text_path.exists():
            book_text = text_path.read_text(encoding="utf-8", errors="replace")
    if book_text and "分红" in book_text[:1200]:
        return _miss("not_collected",
                     "数据补充中。这款是分红型，红利演示不展示。保证现金价值表里同一年龄和交费期对应多档保险期间，"
                     "对不上唯一一格，所以保证部分也不展示。")
    return _miss("not_collected",
                 "数据补充中。这款产品没有可展示的年度现金价值表：已入库的说明书利益演示列错位，"
                 "或其中的现金价值数字无法逐项对上正文，或表内同一条件有多列对不上唯一一格。不展示利益数字，也不做推算。")


def summary(docs: dict, pid: str) -> dict | None:
    """产品对比用：只取已经对上的一档条件，第 5 / 10 / 20 / 30 年（表里没有的年度不补）。"""
    doc = docs.get(pid)
    if doc:
        rows = {r["year"]: r for r in table(doc)}
        picks = [rows[y] for y in (5, 10, 20, 30) if y in rows]
        return {"condition": doc["condition"], "condition_text": condition_text(doc["condition"]), "points": picks,
                "breakeven_year": first_breakeven(list(rows.values())), "source": doc["source"]}
    book = CASH.get(pid)
    if not book or not book.rows:
        return None
    pay, gender, age = sorted(book.rows, key=cashmod._row_sort_key)[0][:3]
    shown = _table_demo(book, pid, age, gender, pay, None, None)
    if not shown.get("ok"):
        return None
    by_year = {r["year"]: r for r in shown["rows"]}
    picks = [by_year[y] for y in (5, 10, 20, 30) if y in by_year]
    return {"condition": {"age": age, "gender": gender, "pay_years": pay},
            "condition_text": shown["condition_text"], "points": picks,
            "breakeven_year": shown["breakeven_year"], "source": shown["source"]}
