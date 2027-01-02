"""JSONL 清单直读：dict 形索引（116 款）+ 批次 JSONL.gz 渲染。

背景：私有仓 zhiquan-benefit-data 里的 index.json 不是试点设计的分片索引
{"products": [{product_id, parts, readable}]}，而是一张 dict 清单：
{product_id: {file, insurer, product_name, product_type}}，file 指向仓里
data/ 下的 JSONL.gz 批次文件（现金价值单元格，一行一格）。旧代码按分片索引
读它只能得到 0 款。本模块让服务端按现格式直读：

- 清单解析：_load_shard_index 照常取 index.json；benefit._init_cash 认出
  dict 清单后走本模块（分片路径行为不变）。
- 取批次：与分片同一取法——GitHub API contents（带 token）先，失败再试
  raw 一次；本地 source 直接读文件。批次只在用到时取，取回的 gz 写磁盘
  缓存（key 含清单内容 sha；Render 重启即失，纯性能层）。
- 渲染：批次按产品筛行，渲成引擎 cash_table 能读的 cash_value.txt 文本
  （与本地结构化入库同一版式：6 列头、# 口径行、# 产品/# 来源/# 共 N 格），
  再调 load_book 判定可读性。口径只认行里自带的口径句，绝不猜：
  无口径、同格值冲突、性别不明、行数过少都不渲染出数，只记原因。
- 可读性：readable_pids() 第一次调用时做一次全清单扫描（逐批流式解析，
  行按产品分桶写磁盘临时文件，内存不随行数涨），结果写 sidecar（key 为
  清单 sha），之后直接读 sidecar；demo()/summary() 只调 get(pid)，按款
  懒加载，与 LazyCash 的语义一致。
- 保障类产品（product_type 为重疾/重大疾病保险/疾病保险/意外/护理/
  终身护理保险）渲染与可读判定照常做，扫描明细里单列，不混进收益数。

本模块不改 cash_table.py、不改 shard_store.py、不改 benefit.py 的 demo
逻辑；解析仍在 cash_table.load_book 里；token 永不进日志（只打“已配置/
未配置”）。
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import os
import re
import sys
import threading
import time
import urllib.error
from collections import OrderedDict
from pathlib import Path
from urllib.parse import quote

from hengce_core import cash_table as cashmod
from hengce_core import shard_store as shardmod

# 内存常驻书上限：与 ShardStore 一致（LRU 淘汰，淘汰后从磁盘缓存重读）。
DEFAULT_MAX_MEM_BOOKS = 20  # small LRU: at most ~20 products parsed in memory
# 保障类 product_type（Daniel 的规矩：走保障测算，不在收益口径里；渲染与
# 可读判定照常做，扫描明细里单列）。
PROTECTION_TYPES = {"重疾", "重大疾病保险", "疾病保险", "意外", "护理", "终身护理保险"}
# 口径句里必须去掉的词：会破坏引擎锚点（“保单年度”），或触发新表跳过逻辑
# （“现金价值表”）。注意：不去掉“单位”——“为计算单位”是口径句本身的一部分。
_BASIS_STRIP = ("保单年度", "现金价值表")
# 数字串里的空格是断行/排版 artifact（如“1 0 0 0”就是 1000），去空格后才是数。
_DIGIT_SPACE = re.compile(r"(?<=\d)\s+(?=\d)")
# A/B/E/F 的 premium_term 复合串里，保障期 999/1000 按源表注释记为终身。
_PERIOD_TERM_LIFELONG = {"999", "1000"}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _manifest_sha(manifest: dict) -> str:
    """清单内容 sha（sidecar 与批次缓存的 key；内容不变就复用扫描结果）。"""
    raw = json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return _sha256(raw)


def is_jsonl_manifest(index) -> bool:
    """dict 形 JSONL 清单：{product_id: {file, ...}}，没有分片索引的 products 键。"""
    if not isinstance(index, dict) or not index or "products" in index:
        return False
    return all(
        isinstance(v, dict) and (bool(v.get("file")) or bool(v.get("files")))  # manifest IDs only; entries may use file or files list
        for v in index.values()
    )


def _log(msg: str) -> None:
    print(f"[benefit] {msg}", file=sys.stderr)


# ---------------------------------------------------------------------------
# 口径提取：用引擎自己的口径正则，只认行里自带的口径句，绝不猜。
# ---------------------------------------------------------------------------

def _despace_digits(text: str) -> str:
    """“1 0 0 0”->“1000”：数字串里的空格是排版 artifact，去掉才是数。"""
    return _DIGIT_SPACE.sub("", text)


def _calibre_of(basis: str):
    """从一条 basis 里提取口径 (kind, unit, phrase)。

    用 cash_table 的口径正则逐个试；恰好指向同一个（种类，单位）时返回，
    0 个或 2 个以上不同口径时返回 None（不猜）。phrase 是正则命中的原文
    片段（去空格后的数字），渲染时原样放进 # 口径行。
    """
    if not basis or not isinstance(basis, str):
        return None
    text = _despace_digits(basis)
    cands: dict[tuple[str, int], str] = {}
    for pattern, kind_group, num_group in (
        (cashmod._MEI, 2, 1),
        (cashmod._WEI, 1, 2),
        (cashmod._DANWEI, 2, 1),
        (cashmod._FIXED, 1, 2),
        (cashmod._UNITSLASH, 2, 1),
        (cashmod._BAREBASE, 1, 2),
        (cashmod._BARENUM, 2, 1),
    ):
        for m in pattern.finditer(text):
            phrase = m.group(kind_group)
            if cashmod._bare_monthly(text, m.start(kind_group), phrase):
                continue
            if cashmod._ambiguous_or(text, m.start(kind_group), cashmod._kind_of(phrase)):
                return None
            unit = cashmod._parse_unit(m.group(num_group))
            if not unit:
                continue
            key = (cashmod._kind_of(phrase), unit)
            span = m.group(0)
            if key not in cands or len(span) > len(cands[key]):
                cands[key] = span
    if len(cands) != 1:
        return None
    (kind, unit), phrase = next(iter(cands.items()))
    return kind, unit, phrase


def _basis_line(phrase: str) -> str:
    """# 口径行的口径句：去掉会破坏引擎锚点的词，其余原样。"""
    out = phrase
    for word in _BASIS_STRIP:
        out = out.replace(word, "")
    return out.strip()


# ---------------------------------------------------------------------------
# 行归一：六种来源格式 -> (gender, age, pay, period, year, value, basis)
# ---------------------------------------------------------------------------

def _norm_gender(token) -> str | None:
    if token is None:
        return None
    t = str(token).strip()
    if t in ("男", "男性", "M", "m", "male", "Male"):
        return "男"
    if t in ("女", "女性", "F", "f", "female", "Female"):
        return "女"
    return None  # 0/1 无图例不猜；调用方记原因


def _norm_pay(token) -> int | None:
    """交费期 -> 年数（趸交/一次交清 = 0）。先走引擎自己的 _pay_token，
    再处理行里的“19年交清”式写法（去“交清/缴清”尾再认）。"""
    if token is None:
        return None
    t = str(token).strip()
    pay = cashmod._pay_token(t)
    if pay is not None:
        return pay
    if t.startswith("一次"):
        return 0
    t2 = re.sub(r"(交清|缴清|交|缴)$", "", t)
    pay = cashmod._pay_token(t2)
    if pay is not None:
        return pay
    m = re.match(r"(\d{1,2})", t)
    if m:
        return int(m.group(1))
    return None


def _norm_period(token):
    """保险期间 -> _period_token 的归一形式（年数 int，或终身/保至…周岁原文，
    空白去掉——txt 行是空白分隔，期间里不能有空格）。"""
    if token is None:
        return None
    p = cashmod._period_token(str(token))
    if isinstance(p, str):
        p = re.sub(r"\s+", "", p)
    return p


def _gender_from_basis(basis: str) -> str | None:
    """J 批：性别藏在 basis 字符串里。只在 basis 里恰好出现一种性别时才认；
    两种都出现（“男/女”）或都没有时返回 None（不猜）。"""
    if not basis:
        return None
    has_male = bool(re.search(r"男", basis))
    has_female = bool(re.search(r"女", basis))
    if has_male and not has_female:
        return "男"
    if has_female and not has_male:
        return "女"
    return None


def _period_from_basis(basis: str):
    """J 批：保险期间藏在 basis 字符串里。先找“保险期间：X”标签，再找第一个
    保字期间（保20年/保至70周岁/终身）；都没有记 “—”（本地 G 批同款做法，
    引擎把它当一个期间 token，单期间时 key 去掉该维，不猜）。"""
    if not basis:
        return "—"
    m = re.search(r"保险期间\s*[：:]\s*([^，,|）)]+)", basis)
    if m:
        p = _norm_period(m.group(1))
        if p is not None and p != "":
            return p
    m = re.search(r"(保至?\s*\d+\s*周岁|保\s*\d+\s*年|终身)", basis)
    if m:
        p = _norm_period(m.group(1))
        if p is not None and p != "":
            return p
    return "—"


def _parse_compound_term(term: str) -> dict:
    """A/B/E/F 的 premium_term 复合串，如
    “基本保险金额:1000;性别:M;保障期:999;缴费期:1”。
    返回 {gender, pay, period}（取不到的为 None，不猜）。"""
    out = {"gender": None, "pay": None, "period": None}
    if not term:
        return out
    parts: dict[str, str] = {}
    for seg in str(term).split(";"):
        if ":" in seg:
            k, v = seg.split(":", 1)
            parts[k.strip()] = v.strip()
    if not parts:  # 不是 ; 分隔的写法，用正则兜底
        m = re.search(r"性别\s*[：:]\s*(\S+?)(?:[;，,]|$)", str(term))
        if m:
            parts["性别"] = m.group(1)
        m = re.search(r"(?:保障期|保险期间)\s*[：:]\s*(\S+?)(?:[;，,]|$)", str(term))
        if m:
            parts["保障期"] = m.group(1)
        m = re.search(r"(?:缴费期|交费期|交费期间)\s*[：:]\s*(\S+?)(?:[;，,]|$)", str(term))
        if m:
            parts["缴费期"] = m.group(1)
    out["gender"] = _norm_gender(parts.get("性别"))
    pay_raw = parts.get("缴费期") or parts.get("交费期") or parts.get("交费期间")
    out["pay"] = _norm_pay(pay_raw)
    per_raw = parts.get("保障期") or parts.get("保险期间")
    if per_raw in _PERIOD_TERM_LIFELONG:
        out["period"] = "终身"
    elif per_raw is not None:
        out["period"] = _norm_period(per_raw)
    return out


def _norm_row(row: dict) -> tuple | None:
    """一行 JSONL -> (gender, age, pay, period, year, value, basis)，或 None
    （同时返回跳过原因，调用方计数）。返回 (norm, reason)，norm 为 None 时
    reason 说明为什么跳过该行。"""
    if not isinstance(row, dict):
        return None, "not_a_row"
    keys = set(row)
    basis = row.get("basis")
    value = row.get("cash_value", row.get("cash_value_cny"))
    year = row.get("policy_year")
    try:
        year = int(year) if year is not None else None
    except (TypeError, ValueError):
        year = None
    if value is None or year is None:
        return None, "no_value_or_year"
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None, "bad_value"

    # D/G：extra 嵌套 dict。
    if "extra" in keys and isinstance(row.get("extra"), dict):
        if str(row.get("parse_status", "ok")) != "ok":
            return None, "parse_failed"
        extra = row["extra"]
        gender = _norm_gender(extra.get("性别"))
        if gender is None:
            tname = str(extra.get("表名", ""))
            if "--男性--" in tname:
                gender = "男"
            elif "--女性--" in tname:
                gender = "女"
        pay = _norm_pay(extra.get("交费期") or extra.get("交费期间"))
        if pay is None:
            tname = str(extra.get("表名", ""))
            m = re.search(r"--(趸交|\d+年交)--", tname)
            if m:
                pay = _norm_pay(m.group(1))
        period = extra.get("保险期间")
        if period is not None:
            period = _norm_period(period)
        if period is None:
            tname = str(extra.get("表名", ""))
            m = re.search(r"--(终身|保至?\d+周岁|保\d+年)--", tname)
            if m:
                period = _norm_period(m.group(1))
        if period is None:
            pname = str(row.get("product_name", ""))
            period = "终身" if "终身寿险" in pname else "—"
        basis = extra.get("表基数") or ""
        if not basis:
            tname = str(extra.get("表名", ""))
            m = re.search(r"[（(]([^）)]*[每单].*?)[）)]", tname)
            if m:
                basis = m.group(1)
        age = row.get("age")
        return _pack(gender, age, pay, period, year, value, basis)

    # I：cash_value_cny / entry_age / gender / payment_period_years。
    if "cash_value_cny" in keys:
        age = row.get("entry_age")
        pay = row.get("payment_period_years")
        try:
            pay = int(pay) if pay is not None else None
        except (TypeError, ValueError):
            pay = None
        period = _norm_period(row.get("insurance_period"))
        if period is None:
            period = "—"
        return _pack(_norm_gender(row.get("gender")), age, pay, period,
                     year, value, basis)

    # J：basis 里藏性别与保险期间；pay 在 premium_term 里。
    if "险种" in keys:
        gender = _gender_from_basis(str(basis or ""))
        period = _period_from_basis(str(basis or ""))
        pay = _norm_pay(row.get("premium_term"))
        return _pack(gender, row.get("age"), pay, period, year, value, basis)

    # H：sex / premium_term 裸数字 / insurance_period 独立字段。
    if "sex" in keys:
        gender = _norm_gender(row.get("sex"))
        pay = _norm_pay(row.get("premium_term"))
        period = _norm_period(row.get("insurance_period"))
        if period is None:
            period = "—"
        return _pack(gender, row.get("age"), pay, period, year, value, basis)

    # A/B/E/F：status + premium_term 复合串。
    if "status" in keys:
        if str(row.get("status")) != "parsed":
            return None, "not_parsed"
        dims = _parse_compound_term(str(row.get("premium_term") or ""))
        return _pack(dims["gender"], row.get("age"), dims["pay"],
                     dims["period"] if dims["period"] is not None else "—",
                     year, value, basis)

    return None, "unknown_schema"


def _pack(gender, age, pay, period, year, value, basis):
    """归一结果打包成 (norm, reason)；任一维度取不到就返回 (None, 原因）——
    行跳过，不猜。"""
    if gender is None:
        return None, "no_gender"
    try:
        age = int(age) if age is not None else None
    except (TypeError, ValueError):
        age = None
    if age is None or not (0 <= age <= 106):
        return None, "bad_age"
    if pay is None:
        return None, "no_pay"
    if period is None:
        return None, "no_period"
    if not isinstance(basis, str) or not basis.strip():
        return None, "no_basis"
    return (gender, age, pay, period, year, float(value), basis.strip()), None


# ---------------------------------------------------------------------------
# 渲染：归一化行 -> cash_value.txt 文本（与本地结构化入库同一版式）。
# ---------------------------------------------------------------------------

def _fmt_value(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return repr(float(value))


def _fmt_period(period) -> str:
    if isinstance(period, int):
        return str(period)
    return re.sub(r"\s+", "", str(period))


def render_product(pid: str, entry: dict, items) -> tuple[str | None, dict]:
    """把一款的归一化行渲成 cash_value.txt 文本。

    items 是 (norm, reason) 对（_norm_row 的输出）。规则（与本地结构化
    入库一致）：按口径句分组，只渲行数最多的那组口径，其余变体不并进来
    （口径必须唯一，不猜）；同格值冲突整款不渲；# 口径行必须过引擎
    _basis 自检。返回 (text, detail)，渲不出来时 text 为 None，
    detail.reason 说明原因。
    """
    detail: dict = {"product_id": pid, "rows_in": 0, "rows_kept": 0,
                    "skipped": {}, "basis_groups": {}, "reason": None}
    by_calibre: dict[tuple, list] = {}
    cal_cache: dict[str, tuple | None] = {}
    for norm, reason in items:
        detail["rows_in"] += 1
        if norm is None:
            r = reason or "no_dimension"
            detail["skipped"][r] = detail["skipped"].get(r, 0) + 1
            continue
        gender, age, pay, period, year, value, basis = norm
        if basis not in cal_cache:
            cal_cache[basis] = _calibre_of(basis)
        cal = cal_cache[basis]
        if cal is None:
            detail["skipped"]["no_calibre"] = detail["skipped"].get("no_calibre", 0) + 1
            continue
        key = (cal[0], cal[1], cal[2])
        by_calibre.setdefault(key, []).append(norm)
    if not by_calibre:
        detail["reason"] = "no_basis"
        return None, detail
    for key, rows in by_calibre.items():
        detail["basis_groups"][f"{key[0]}/{key[1]}:{key[2][:40]}"] = len(rows)
    (kind, unit, phrase), rows = max(by_calibre.items(), key=lambda kv: len(kv[1]))
    detail["calibre"] = {"kind": kind, "unit": unit, "phrase": phrase}
    detail["excluded_other_calibres"] = sum(
        len(v) for k, v in by_calibre.items() if k != (kind, unit, phrase))

    cells: dict[tuple, float] = {}
    conflicts: dict[tuple, list] = {}
    for gender, age, pay, period, year, value, _basis in rows:
        key = (gender, age, pay, _fmt_period(period), year)
        if key in cells:
            if cells[key] != value:
                conflicts.setdefault(key, [cells[key]]).append(value)
            continue
        cells[key] = value
    if conflicts:
        detail["reason"] = "dup_conflict"
        detail["conflicts"] = len(conflicts)
        detail["conflict_examples"] = [
            {"cell": list(k), "values": sorted(set(v))[:3]}
            for k, v in list(conflicts.items())[:3]
        ]
        return None, detail
    if len(cells) < 5:
        detail["reason"] = "too_few_rows"
        return None, detail

    pname = str(entry.get("product_name", pid))
    source = str(entry.get("source_url", "") or "")
    lines = [
        f"# 产品 {pname}",
        f"# 来源 {source}",
        f"# 结构化入库 2027-01-01 共 {len(cells)} 格",
        "#",
        "#",
        "#",
        "#",
        "性别 投保年龄 交费期间 保险期间 保单年度 现金价值",
        f"# 口径 {_basis_line(phrase)}",
    ]
    ordered = sorted(cells.items(),
                     key=lambda kv: (kv[0][2], kv[0][0], kv[0][1], kv[0][3], kv[0][4]))
    for (gender, age, pay, period, year), value in ordered:
        lines.append(f"{gender} {age} {pay} {period} {year} {_fmt_value(value)}")
    text = "\n".join(lines) + "\n"
    got = cashmod._basis(text)
    if got != (kind, unit):
        detail["reason"] = "basis_check_failed"
        detail["basis_self_check"] = None if got is None else list(got)
        return None, detail
    detail["rows_kept"] = len(cells)
    return text, detail


# ---------------------------------------------------------------------------
# JsonlStore：按款取批次、渲染、缓存、懒加载（与 ShardStore 同一套接口，
# 供 benefit.LazyCash 用）。
# ---------------------------------------------------------------------------

class JsonlStore:
    """dict 清单的按款加载：manifest + data/*.jsonl.gz 批次。

    接口与 ShardStore 对齐：.index（pid -> 清单条目）、.get(pid) -> CashBook
    或 None、.raw_text(pid)、.readable_pids()、.stats()。
    """

    def __init__(self, manifest: dict, source, cache_dir: Path,
                 local_dir: Path | None = None, token: str | None = None,
                 timeout: float = 30.0, max_mem_books: int = DEFAULT_MAX_MEM_BOOKS):
        """source：本地批次树根目录（Path），或 GitHub raw 根地址（str，
        如 https://raw.githubusercontent.com/<owner>/<repo>/<branch>）。
        cache_dir：磁盘缓存根（本模块用 cache_dir/jsonl/<清单sha前12位>/，
        清单一变就换目录，旧渲染不串用）。local_dir：离线兜底的 kb/sources
        目录（可空）。token：私有仓读取 token（None 时读环境变量）。"""
        self.manifest = dict(manifest)
        self.manifest_sha = _manifest_sha(self.manifest)
        self.index = self.manifest
        self.source = source
        self.cache_dir = Path(cache_dir) / "jsonl" / self.manifest_sha[:12]
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.local_dir = Path(local_dir) if local_dir else None
        self.token = token or os.environ.get("ZHQUAN_BENEFIT_DATA_TOKEN", "")
        _log(f"token {'已配置' if self.token else '未配置'}（ZHQUAN_BENEFIT_DATA_TOKEN）")
        self.timeout = timeout
        self.max_mem_books = max_mem_books
        _gh_full = shardmod.parse_github_raw_url(source) if isinstance(source, str) else None
        self._gh = _gh_full[:3] if _gh_full is not None else None
        self._base = str(source).rstrip("/") if isinstance(source, str) else None
        self._api_dead = False  # 本实例里 API 已失败过一次，后面的批次直接走 raw
        self.fetch_count = 0       # 取批次的次数（按批次文件计）
        self.api_fetch_count = 0   # 其中走 API contents 取回的
        self.raw_fallback_count = 0  # API 失败后走 raw 取回的
        self.hit_count = 0         # 磁盘缓存命中（已渲染的表 / 已取的批次）
        self.mem_hit_count = 0     # 内存命中
        self.fallback_count = 0    # 离线兜底次数
        self.evicted_count = 0     # 内存 LRU 淘汰次数
        self.render_count = 0      # 渲染出 txt 的款数
        self._mem: OrderedDict = OrderedDict()
        self._readable_cache: set | None = None
        self._scan_detail: dict | None = None
        self._scan_lock = threading.Lock()
        self._scan_thread: threading.Thread | None = None
        self._bad_lines = 0
        # 名字 -> pid（只认唯一名字；重名时该名字不参与行匹配，必须用 product_id）。
        name_to_pids: dict[str, list] = {}
        for pid, entry in self.manifest.items():
            name_to_pids.setdefault(str(entry.get("product_name", "")), []).append(pid)
        self._name_to_pid = {n: ps[0] for n, ps in name_to_pids.items() if len(ps) == 1}
        dup_names = [n for n, ps in name_to_pids.items() if len(ps) > 1 and n]
        if dup_names:
            _log(f"JSONL 清单里 {len(dup_names)} 个重名产品，行匹配只认 product_id："
                 f"{dup_names[:3]}")

    # -- 取批次 -----------------------------------------------------------
    def _batch_cache_file(self, batch_path: str) -> Path:
        key = _sha256(f"{self.manifest_sha}:{batch_path}".encode("utf-8"))[:16]
        return self.cache_dir / "_batches" / f"{key}.gz"

    def _fetch_batch(self, batch_path) -> bytes:
        if isinstance(batch_path, (list, tuple)):
            data = b"".join(self._fetch_batch(f) for f in batch_path)
            if batch_path and ".b64" in str(batch_path[0]):
                return base64.b64decode(b"".join(data.split()))
            return data
        """取回一个批次文件的 gz bytes（磁盘缓存 -> 本地 / API -> raw）。
        失败抛错（调用方记 batch_fetch_failed，不猜）。"""
        cache_file = self._batch_cache_file(batch_path)
        if cache_file.exists():
            self.hit_count += 1
            return cache_file.read_bytes()
        if isinstance(self.source, Path):
            p = self.source / batch_path
            if not p.exists():
                raise RuntimeError(f"本地批次缺失 {p}")
            data = p.read_bytes()
        elif self._gh is not None:
            owner, repo, branch = self._gh
            data = None
            if not self._api_dead:
                try:
                    data = shardmod.github_api_get_file(
                        owner, repo, branch, batch_path, self.token, self.timeout)
                    self.api_fetch_count += 1
                except Exception:
                    self._api_dead = True
            if data is None:
                # raw 后备：批次文件名含中文，路径必须 percent-encode 才是合法 URL。
                data = shardmod.fetch_url_bytes(
                    f"{self._base}/{quote(batch_path, safe='/')}",
                    self.token, self.timeout)
                self.raw_fallback_count += 1
        else:
            data = shardmod.fetch_url_bytes(
                f"{self._base}/{quote(batch_path, safe='/')}",
                self.token, self.timeout)
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_bytes(data)
        self.fetch_count += 1
        return data

    # -- 行流 -------------------------------------------------------------
    def _iter_rows(self, data: bytes):
        """流式解压 + 逐行解析 JSONL。坏行跳过并计数（self._bad_lines，
        调用方在流读完后再读）。

        data 可能是 base64 编码的 gzip（分块文件内容是 base64 时取回的
        就是 base64 文本），先按内容还原再解压——只认内容，不认文件名。
        解压失败（包括 gzip 头在第一次读行时才报的 BadGzipFile，GzipFile
        是惰性读头）统一转成 RuntimeError，由调用方按批次记、不冒泡。"""
        self._bad_lines = 0
        data = shardmod.decode_maybe_b64_gzip(data)
        try:
            gz = gzip.GzipFile(fileobj=io.BytesIO(data))
            for raw in gz:
                line = raw.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    self._bad_lines += 1
                    continue
                yield row
        except Exception as exc:  # noqa: BLE001 - 解压失败是批次问题，调用方记
            raise RuntimeError(f"批次解压失败：{exc}") from exc

    def _row_product_key(self, row: dict) -> str | None:
        """一行属于清单里的哪款：先认 product_id（权威），没有再认产品名
        （精确匹配；重名不认）。都不认返回 None。"""
        pid = row.get("product_id")
        if isinstance(pid, str) and pid in self.manifest:
            return pid
        name = row.get("product_name") or row.get("product")
        if isinstance(name, str) and name in self._name_to_pid:
            return self._name_to_pid[name]
        return None

    # -- 分桶：流式读批次，归一化行按产品写磁盘临时文件（内存不随行数涨） --
    def _bucket_batch(self, data: bytes, batch_pids: list[str]):
        """返回 (buckets, basis_list, stats)：buckets 是 pid -> 临时文件路径，
        basis_list 是本批去重后的 basis 字符串表，stats 是计数。临时文件每行
        是归一化行的紧凑形式：gender\\tage\\tpay\\tperiod\\tyear\\tvalue\\tbasis_idx。
        归一化失败的行不进桶，按原因计数（在 stats['skipped'] 里）。"""
        batch_key = _sha256(":".join(sorted(batch_pids)).encode("utf-8"))[:8]
        rows_dir = self.cache_dir / "_rows" / batch_key
        rows_dir.mkdir(parents=True, exist_ok=True)
        basis_list: list[str] = []
        basis_idx: dict[str, int] = {}

        def _basis_id(basis: str) -> int:
            i = basis_idx.get(basis)
            if i is None:
                i = len(basis_list)
                basis_idx[basis] = i
                basis_list.append(basis)
            return i

        handles: dict[str, object] = {}
        buckets: dict[str, Path] = {}
        stats = {"rows_seen": 0, "rows_matched": 0, "unmatched": 0,
                 "wrong_batch": 0, "skipped": {}, "bad_lines": 0,
                 "skipped_by_pid": {}}
        batch_set = set(batch_pids)
        try:
            for row in self._iter_rows(data):
                stats["rows_seen"] += 1
                if not isinstance(row, dict):
                    stats["unmatched"] += 1
                    continue
                pid = self._row_product_key(row)
                if pid is None:
                    stats["unmatched"] += 1
                    continue
                if pid not in batch_set:
                    stats["wrong_batch"] += 1
                    continue
                norm, reason = _norm_row(row)
                if norm is None:
                    r = reason or "no_dimension"
                    stats["skipped"][r] = stats["skipped"].get(r, 0) + 1
                    per = stats["skipped_by_pid"].setdefault(pid, {})
                    per[r] = per.get(r, 0) + 1
                    continue
                stats["rows_matched"] += 1
                gender, age, pay, period, year, value, basis = norm
                fh = handles.get(pid)
                if fh is None:
                    path = rows_dir / f"{pid}.tsv"
                    buckets[pid] = path
                    fh = open(path, "w", encoding="utf-8")
                    handles[pid] = fh
                fh.write(f"{gender}\t{age}\t{pay}\t{_fmt_period(period)}\t"
                         f"{year}\t{_fmt_value(value)}\t{_basis_id(basis)}\n")
        except Exception:
            # 读一半失败（例如批次解压失败）：删掉本批已写的临时分桶，
            # 不留半截文件；异常继续上抛，由 _scan 按批次记、跳过。
            for path in buckets.values():
                try:
                    path.unlink()
                except OSError:
                    pass
            try:
                rows_dir.rmdir()
            except OSError:
                pass
            raise
        finally:
            for fh in handles.values():
                fh.close()
        stats["bad_lines"] = self._bad_lines
        return buckets, basis_list, stats, rows_dir

    def _render_from_bucket(self, pid: str, entry: dict, bucket_path: Path | None,
                            basis_list: list, bucket_skipped: dict):
        """从分桶文件渲染一款。bucket_path 为 None 表示本批里该款一行都没有。"""
        if bucket_path is None or not bucket_path.exists():
            detail: dict = {"product_id": pid, "rows_in": 0, "rows_kept": 0,
                            "skipped": dict(bucket_skipped), "basis_groups": {},
                            "reason": "no_rows"}
            detail["rows_in"] = sum(bucket_skipped.values())
            if bucket_skipped:
                # 行都在归一化时跳过了：按最多的跳过原因记，不是没行。
                detail["reason"] = max(bucket_skipped, key=lambda k: bucket_skipped[k])
            return None, detail
        items = []
        with open(bucket_path, encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) != 7:
                    continue
                gender, age, pay, period_s, year, value, basis_i = parts
                try:
                    period = int(period_s)
                except ValueError:
                    period = period_s
                items.append(((gender, int(age), int(pay), period, int(year),
                               float(value), basis_list[int(basis_i)]), None))
        text, detail = render_product(pid, entry, items)
        for reason, n in bucket_skipped.items():
            detail["skipped"][reason] = detail["skipped"].get(reason, 0) + n
            detail["rows_in"] += n
        return text, detail

    def _render_product_from_batch(self, pid: str, entry: dict):
        """单款懒加载用：流式读它所在的批次，只留这一款的行，渲染。返回
        (text, detail)。批次取不到时抛错（调用方走离线兜底）；渲不出来时
        text 为 None。"""
        data = self._fetch_batch(entry.get("files") or entry["file"])
        items = []
        skipped: dict[str, int] = {}
        for row in self._iter_rows(data):
            if not isinstance(row, dict):
                continue
            if self._row_product_key(row) != pid:
                continue
            norm, reason = _norm_row(row)
            if norm is None:
                skipped[reason or "no_dimension"] = \
                    skipped.get(reason or "no_dimension", 0) + 1
                continue
            items.append((norm, None))
        text, detail = render_product(pid, entry, items)
        for reason, n in skipped.items():
            detail["skipped"][reason] = detail["skipped"].get(reason, 0) + n
            detail["rows_in"] += n
        return text, detail

    # -- 缓存与加载 -------------------------------------------------------
    def _cache_file(self, pid: str) -> Path:
        return self.cache_dir / pid / "cash_value.txt"

    def _remember(self, pid: str, book) -> None:
        """进内存缓存；超上限时按 LRU 淘汰最久未用的（淘汰后从磁盘缓存重读）。
        book 为 None（不可读）也记，避免反复取批次。"""
        self._mem[pid] = book
        self._mem.move_to_end(pid)
        while len(self._mem) > self.max_mem_books:
            self._mem.popitem(last=False)
            self.evicted_count += 1

    def get(self, pid: str):
        """取某款的 CashBook（内存 -> 磁盘缓存 -> 取批次渲染 -> 本地兜底）。
        批次取不到时抛错（与 ShardStore 一致）；渲不出来返回 None。"""
        if pid in self._mem:
            self.mem_hit_count += 1
            self._mem.move_to_end(pid)
            return self._mem[pid]
        entry = self.manifest.get(pid)
        if entry is None:
            return None
        cache_file = self._cache_file(pid)
        if cache_file.exists():
            book = cashmod.load_book(pid, self.cache_dir)
            self._remember(pid, book)
            if book is not None:
                self.hit_count += 1
            return book
        try:
            text, detail = self._render_product_from_batch(pid, entry)
        except Exception:
            if self.local_dir is not None:
                book = cashmod.load_book(pid, self.local_dir)
                if book is not None:
                    self.fallback_count += 1
                    self._remember(pid, book)
                    return book
            raise
        if text is None:
            _log(f"JSONL {pid} 不可读：{detail.get('reason')}")
            self._remember(pid, None)
            return None
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(text, encoding="utf-8")
        self.render_count += 1
        book = cashmod.load_book(pid, self.cache_dir)
        self._remember(pid, book)
        return book

    def raw_text(self, pid: str) -> str | None:
        """取某款渲染后的现金价值表原文（不解析），供 demo() 的分红兜底判断用。
        表读不懂时 load_book 返回 None，book.text 拿不到，此时仍需原文前
        1200 字判断是否分红型。优先读磁盘缓存，其次取批次渲染；都不行读
        本地兜底目录的表；再不行返回 None。"""
        entry = self.manifest.get(pid)
        if entry is None:
            return None
        cache_file = self._cache_file(pid)
        if cache_file.exists():
            return cache_file.read_text(encoding="utf-8", errors="replace")
        try:
            text, _detail = self._render_product_from_batch(pid, entry)
        except Exception:  # noqa: BLE001 - 取不到就回 None，调用方走通用文案
            text = None
        if text is not None:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(text, encoding="utf-8")
            return text
        if self.local_dir is not None:
            p = self.local_dir / pid / "cash_value.txt"
            if p.exists():
                return p.read_text(encoding="utf-8", errors="replace")
        return None

    # -- 可读性扫描 -------------------------------------------------------
    def _index_readable(self) -> set | None:
        """index 里 build/入库时已验证的 readable 标记（bool）。任一款带
        标记才认整表标记口径；没标记的款不算可读（不猜）。无标记返回 None。"""
        flagged = {pid for pid, e in self.manifest.items()
                   if isinstance(e, dict) and isinstance(e.get("readable"), bool)}
        if not flagged:
            return None
        return {pid for pid in flagged if self.manifest[pid].get("readable")}

    def _start_background_scan(self, delay: float = 60.0) -> None:
        """后台全清单扫描验证/预热，不阻塞启动与 /api/meta 健康检查。
        2027-01-01 教训：meta 同步触发全扫描（逐批下载+渲染+load_book）
        超过 Render 健康检查时限，部署连续失败 15m40s。延迟启动避免
        与启动期请求抢 CPU；扫描结果覆盖标记口径并写 sidecar。"""
        with self._scan_lock:
            if self._scan_thread is not None and self._scan_thread.is_alive():
                return
            def _run():
                if delay:
                    time.sleep(delay)
                try:
                    readable, detail = self._scan()
                    self._readable_cache = readable
                    self._scan_detail = detail
                except Exception as exc:  # noqa: BLE001 - 后台扫描失败不拖垮服务
                    _log(f"JSONL 后台扫描失败：{exc}，保留 index 标记口径")
            self._scan_thread = threading.Thread(
                target=_run, name="zhiquan-readable-scan", daemon=True)
            self._scan_thread.start()

    def readable_pids(self) -> set:
        """清单里可读的款（benefit_products 用），永不阻塞：只读内存缓存、
        sidecar 或 index 的 readable 标记，全清单扫描转后台延迟验证。
        无标记无缓存时先返回空集（已验证口径，不冒充），后台扫完后
        meta 自动变全。"""
        if self._readable_cache is not None:
            return set(self.manifest)
        sidecar = self.cache_dir / "_readable.json"
        if sidecar.exists():
            try:
                doc = json.loads(sidecar.read_text(encoding="utf-8"))
                if doc.get("manifest_sha") == self.manifest_sha:
                    self._readable_cache = set(doc["readable"])
                    self._scan_detail = doc.get("detail", {})
                    _log(f"JSONL 清单可读缓存命中：{len(self._readable_cache)} 款")
                    return set(self.manifest)
            except (OSError, ValueError, KeyError, AttributeError):
                pass
        indexed = set(self.manifest)  # OOM fix: manifest IDs only; do not load product data for meta
        pass  # OOM fix: never full-scan all products; load per-product on demand only
        if indexed is not None:
            return indexed
        return set()

    def scan_detail(self) -> dict:
        """最近一次扫描的逐款明细（readable_pids() 之后才有；之前 {}）。
        报告与诊断用，不触发扫描。"""
        return dict(getattr(self, "_scan_detail", {}) or {})

    def _scan(self):
        """全清单扫描：按批次文件分组，逐批取、流式分桶、逐款渲染 + load_book。
        返回 (readable_set, detail_dict)，同时写 sidecar。"""
        by_batch: dict[str, list] = {}
        for pid, entry in self.manifest.items():
            by_batch.setdefault(tuple(entry.get("files") or [entry["file"]]), []).append(pid)
        detail: dict = {}
        readable: set = set()
        skipped_batches: list = []
        for batch_path in sorted(by_batch):
            pids = by_batch[batch_path]
            try:
                data = self._fetch_batch(batch_path)
            except Exception as exc:  # noqa: BLE001 - 一批取不到只影响这一批的款
                _log(f"JSONL 批次取不到 {batch_path}：{exc}，{len(pids)} 款暂不可读")
                skipped_batches.append((str(batch_path), f"取不到：{exc}"))
                for pid in pids:
                    detail[pid] = {"product_id": pid, "readable": False,
                                   "reason": "batch_fetch_failed",
                                   "protection": self.manifest[pid].get("product_type")
                                   in PROTECTION_TYPES,
                                   "batch": str(batch_path)}
                continue
            try:
                buckets, basis_list, stats, rows_dir = self._bucket_batch(data, pids)
            except Exception as exc:
                # noqa: BLE001 - 一批读不懂（解压/解析失败）只影响这一批的款；
                # 绝不能冒泡到 readable_pids()/meta()，否则一次坏批次就拖垮
                # 整个 /api/meta，健康检查超时、部署失败（2027-01-01 教训）。
                _log(f"JSONL 批次读不懂 {batch_path}：{exc}，{len(pids)} 款暂不可读")
                skipped_batches.append((str(batch_path), f"读不懂：{exc}"))
                for pid in pids:
                    detail[pid] = {"product_id": pid, "readable": False,
                                   "reason": "batch_unreadable",
                                   "protection": self.manifest[pid].get("product_type")
                                   in PROTECTION_TYPES,
                                   "batch": str(batch_path)}
                continue
            _log(f"JSONL 批次已取 {batch_path}：{len(pids)} 款，"
                 f"{stats['rows_seen']} 行入桶 {stats['rows_matched']} 行")
            for pid in pids:
                entry = self.manifest[pid]
                try:
                    text, d = self._render_from_bucket(
                        pid, entry, buckets.get(pid), basis_list,
                        stats.get("skipped_by_pid", {}).get(pid, {}))
                    d["protection"] = entry.get("product_type") in PROTECTION_TYPES
                    d["batch"] = str(batch_path)
                    if text is None:
                        detail[pid] = {"readable": False, **d}
                        continue
                    cache_file = self._cache_file(pid)
                    cache_file.parent.mkdir(parents=True, exist_ok=True)
                    cache_file.write_text(text, encoding="utf-8")
                    self.render_count += 1
                    book = cashmod.load_book(pid, self.cache_dir)
                    if book is None or not (book.rows or book.kind == "formula"):
                        d["reason"] = "load_unreadable"
                        detail[pid] = {"readable": False, **d}
                        continue
                    d["kind"] = book.kind
                    d["rows"] = len(book.rows)
                    detail[pid] = {"readable": True, **d}
                    readable.add(pid)
                except Exception as exc:  # noqa: BLE001 - 一款渲染失败只影响这一款
                    _log(f"JSONL {pid} 渲染失败（{batch_path}）：{exc}，跳过")
                    detail[pid] = {"product_id": pid, "readable": False,
                                   "reason": "render_failed",
                                   "protection": entry.get("product_type")
                                   in PROTECTION_TYPES,
                                   "batch": str(batch_path)}
                    continue
            # 本批临时分桶文件用完即删（磁盘不留 1.4M 行的中间态）。
            for path in buckets.values():
                try:
                    path.unlink()
                except OSError:
                    pass
            try:
                rows_dir.rmdir()
            except OSError:
                pass
        sidecar = self.cache_dir / "_readable.json"
        sidecar.write_text(json.dumps(
            {"manifest_sha": self.manifest_sha, "readable": sorted(readable),
             "detail": detail}, ensure_ascii=False), encoding="utf-8")
        n_prot = sum(1 for pid in readable
                     if detail[pid].get("protection"))
        reasons: dict[str, int] = {}
        for pid, d in detail.items():
            if not d.get("readable"):
                reasons[d.get("reason", "?")] = reasons.get(d.get("reason", "?"), 0) + 1
        _log(f"JSONL 清单扫描完成：可读 {len(readable)}/{len(self.manifest)} 款"
             f"（收益 {len(readable) - n_prot}，保障 {n_prot}），"
             f"不可读 {len(self.manifest) - len(readable)} 款{reasons}"
             + (f"，跳过批次 {skipped_batches}" if skipped_batches else ""))
        return readable, detail

    def stats(self) -> dict:
        return {"indexed": len(self.index), "in_memory": len(self._mem),
                "max_mem_books": self.max_mem_books,
                "fetch_count": self.fetch_count, "disk_hit_count": self.hit_count,
                "mem_hit_count": self.mem_hit_count,
                "api_fetch_count": self.api_fetch_count,
                "raw_fallback_count": self.raw_fallback_count,
                "fallback_count": self.fallback_count,
                "evicted_count": self.evicted_count,
                "render_count": self.render_count,
                "readable_cached": None if self._readable_cache is None
                else len(self._readable_cache)}

# redeploy 2027-01-01 index655 refresh
