"""按款取分片的现金价值表加载：索引 + 缓存 + 懒加载（试点用原型）。

背景：kb/sources 现 571 个目录，cash_value.txt 合计约 1.77GB；benefit.py 在 import
时就 cashmod.load_all() 全量读入，启动慢、内存大（全量 verify 曾跑 22 分钟无输出）。
试点方案：表按款分片进 GitHub 私有仓 zhiquan-benefit-data，仓里放 index.json；
运行只在用到某款时才取该款的分片，取回后缓存，之后命中缓存。

本模块只做新路径，不改 cash_table.py、不改 benefit.py、不改 server.py：
- 解析仍在 cash_table.load_book 里；这里只负责“把某款的 cash_value.txt 取回来、
  放进缓存目录、交给 load_book”。
- 分片规则：每款一个目录 shards/<pid>/，cash_value.txt 按 <=20MB 切成 part-00000、
  part-00001……（沿用 .gitignore 里 catalog.db.gz.part* 每片 <20MB 的既定做法；
  GitHub 单文件上限 100MB，20MB 留足余量）。<=20MB 的款只有一个 part。
- 索引 index.json（build 时生成）：每款记 product_id、shard 相对路径、parts（每片
  bytes + sha256）、整表 bytes + sha256、build 时实测的 readable/kind/rows。
  可读性在 build 时定（build 时调一次 load_book），运行不再为列 product_count
  而全量加载——server.py:1234 的 benefit_products（CASH.items()）试点时要改读索引。
- 缓存：两层。内存 dict（主缓存，进程内有效）；磁盘缓存目录（次缓存，实例内有效，
  Render 免费实例重启即失，纯性能层，不作正确性依赖）。缓存命中以 index 里的 sha256
  为准，对不上就重新取。
- 离线兜底：取分片失败（网络错、404）且本地 kb/sources 里有该款时，从本地读（记
  fallback 次数；兜底内容不写入分片缓存，避免把本地旧表冒充成分片）。
- source 可以是本地目录（试点验证用）或 GitHub raw 根地址（部署用）：
  https://raw.githubusercontent.com/<owner>/zhiquan-benefit-data/<commit>/…
  私有仓必须带 token（Authorization: Bearer <token>），未认证限流 60 次/小时，
  带 token 5000 次/小时；55 款首次加载最多 55 次索引 + 分片请求，够用。
  2027-01-01 改：GitHub 地址默认先走 GitHub API contents（带 token），失败再试
  raw 一次——raw 曾长期 404，API 报错更清楚（401=token 无效，404=仓/路径不对
  或无权访问）。API 细节见 github_api_get_file；raw 根地址的 host 与 API 地址
  可用环境变量覆盖（仅供本地测试，生产默认官方地址）。
"""
from __future__ import annotations

import base64
import gzip
import re
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

from hengce_core import cash_table as cashmod

# 单片上限：沿用 catalog.db.gz.part* 每片 <20MB 的既定做法。
PART_MAX_BYTES = 20 * 1024 * 1024
# 内存常驻书上限：55 款全进内存本地实测峰值 RSS 约 1.5GB，免费实例装不下；
# LRU 淘汰，淘汰后从磁盘缓存重读，不重新取分片。
DEFAULT_MAX_MEM_BOOKS = 20  # small LRU: at most ~20 products parsed in memory
INDEX_VERSION = 1
# GitHub API 与 raw 的官方地址；环境变量覆盖仅供本地测试（mock 服务），生产不动。
GITHUB_API_BASE = os.environ.get("ZHQUAN_GITHUB_API_BASE", "https://api.github.com")
GITHUB_RAW_HOST = os.environ.get("ZHQUAN_RAW_HOST", "raw.githubusercontent.com")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def split_bytes(data: bytes, limit: int = PART_MAX_BYTES) -> list[bytes]:
    """按 limit 切块；<=limit 时返回单块（即原文件本身）。"""
    if len(data) <= limit:
        return [data]
    return [data[i:i + limit] for i in range(0, len(data), limit)]


def build_shards(pids: list[str], sources_dir: Path, shards_dir: Path,
                 repo: str = "", commit: str = "",
                 overrides: dict[str, Path] | None = None) -> dict:
    """给一批产品建分片 + 索引（只读 kb/sources，写 shards_dir + index.json）。

    每款建 shards/<pid>/part-00000……，并调一次 load_book 记录可读性（build 时定，
    运行不再为此全量加载）。返回索引 dict，同时写 shards_dir/index.json。
    overrides：{pid: cash_value.txt 的实际路径}，用于某款的表不在 kb/sources
    而在别处时（如国宝的 D 批渲染版在 staging 目录）；可读性按该文件实测。
    """
    sources_dir = Path(sources_dir)
    shards_dir = Path(shards_dir)
    shards_dir.mkdir(parents=True, exist_ok=True)
    overrides = overrides or {}
    entries = []
    for pid in pids:
        if pid in overrides:
            src = Path(overrides[pid])
            load_dir = src.parent.parent
        else:
            src = sources_dir / pid / "cash_value.txt"
            load_dir = sources_dir
        if not src.exists():
            entries.append({"product_id": pid, "status": "missing_source",
                            "readable": False})
            continue
        data = src.read_bytes()
        parts = split_bytes(data)
        part_dir = shards_dir / pid
        part_dir.mkdir(parents=True, exist_ok=True)
        part_list = []
        for i, chunk in enumerate(parts):
            name = f"part-{i:05d}"
            (part_dir / name).write_bytes(chunk)
            part_list.append({"path": f"{pid}/{name}", "bytes": len(chunk),
                              "sha256": _sha256(chunk)})
        book = cashmod.load_book(pid, load_dir)
        entries.append({
            "product_id": pid,
            "shard": f"{pid}/",
            "parts": part_list,
            "bytes": len(data),
            "sha256": _sha256(data),
            "readable": bool(book and (book.rows or book.kind == "formula")),
            "kind": book.kind if book else None,
            "rows": len(book.rows) if book else 0,
        })
    index = {"version": INDEX_VERSION, "repo": repo, "commit": commit,
             "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "part_max_bytes": PART_MAX_BYTES, "products": entries}
    (shards_dir / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    return index


def load_index(path: Path | str) -> dict:
    """从本地文件读索引。部署时索引也可从 raw URL 取（见 ShardStore.from_url）。"""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def parse_github_raw_url(url: str) -> tuple[str, str, str, str] | None:
    """解析 GitHub raw 地址 {scheme}://{GITHUB_RAW_HOST}/{owner}/{repo}/{branch}/{path...}
    返回 (owner, repo, branch, path)；不是 raw 地址或格式不对返回 None。
    注：branch 取第一段——分支名本身含 / 时解析会错，本项目分支是 main，不影响。"""
    for scheme in ("https", "http"):
        prefix = f"{scheme}://{GITHUB_RAW_HOST}/"
        if url.startswith(prefix):
            rest = url[len(prefix):].strip("/")
            parts = rest.split("/")
            if len(parts) >= 3 and all(parts[:3]):
                return (parts[0], parts[1], parts[2], "/".join(parts[3:]))
            return None
    return None


class _NoAutoRedirect(urllib.request.HTTPRedirectHandler):
    """禁止自动跟随重定向：由 _http_request 手动跟随，以便换 host 时去掉
    Authorization 头，避免 token 被带到重定向目标。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http_request(url: str, headers: dict | None = None, timeout: float = 30.0,
                  max_redirects: int = 5) -> bytes:
    """发一次 HTTP GET，手动跟随重定向（换 host 时去掉 Authorization 头）。
    成功返回 body；HTTP 错误原样抛 urllib.error.HTTPError（带 .code）；
    网络错误抛 URLError。token 永不进异常消息（URL 里也没有 token）。"""
    opener = urllib.request.build_opener(_NoAutoRedirect)
    current = url
    hdrs = dict(headers or {})
    for _ in range(max_redirects + 1):
        req = urllib.request.Request(current, headers=hdrs)
        try:
            with opener.open(req, timeout=timeout) as resp:
                if resp.status in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("Location")
                    if not loc:
                        raise urllib.error.HTTPError(
                            current, resp.status, "重定向无 Location", resp.headers, None)
                    nxt = urljoin(current, loc)
                    if urlsplit(nxt).netloc != urlsplit(current).netloc:
                        hdrs = {k: v for k, v in hdrs.items()
                                if k.lower() != "authorization"}
                    current = nxt
                    continue
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                loc = exc.headers.get("Location") if exc.headers else None
                if loc:
                    nxt = urljoin(current, loc)
                    if urlsplit(nxt).netloc != urlsplit(current).netloc:
                        hdrs = {k: v for k, v in hdrs.items()
                                if k.lower() != "authorization"}
                    current = nxt
                    continue
            raise
    raise RuntimeError(f"重定向过多（>{max_redirects}）：{url}")


def _api_error_text(exc: urllib.error.HTTPError, token: str) -> str:
    """把 API 的 HTTP 错误译成人话（只含状态，不含 token）。
    注意：未带 token 时私有仓的 API 一律返回 404，不是 401——401 只在 token
    无效/过期时出现。"""
    code = getattr(exc, "code", None)
    if code == 401:
        return "GitHub API 401（token 无效或已过期）"
    if code == 403:
        return "GitHub API 403（token 无权访问该仓，或触发限流）"
    if code == 404:
        if not token:
            return "GitHub API 404（未带 token：ZHQUAN_BENEFIT_DATA_TOKEN 未设；私有仓无 token 时一律 404）"
        return "GitHub API 404（仓/路径不对，或 token 无权访问该仓）"
    return f"GitHub API HTTP {code}（{exc.reason}）"


def decode_maybe_b64_gzip(data: bytes) -> bytes:
    """把“可能是 base64 编码的 gzip”还原成 gzip bytes。

    按内容识别，不看文件名：原始 gzip 以 1f 8b 开头，原样返回；base64 编码
    的 gzip 以 H4s 开头（1f 8b 08 转 base64 的前 3 字固定是 H4s），解码后
    校验确为 gzip 才返回解码结果。其他内容原样返回，调用方按原有逻辑报
    错——本函数从不把非 gzip 猜成 gzip。

    背景：2027-01-01 的部署失败就是缺这一步——b64 分块文件被直接喂给
    gunzip，gzip 见到 base64 头 b'H4' 就抛 BadGzipFile，/api/meta 每次
    探都崩，健康检查超时。文件名里有没有 “.b64” 不可靠（分块名可以不带），
    所以只认内容。
    """
    if data[:2] == b"\x1f\x8b":
        return data
    stripped = b"".join(data.split())
    if stripped[:3] == b"H4s":
        try:
            decoded = base64.b64decode(stripped, validate=True)
        except Exception:
            return data
        if decoded[:2] == b"\x1f\x8b":
            return decoded
    return data


def github_api_get_file(owner: str, repo: str, branch: str, path: str,
                        token: str = "", timeout: float = 30.0) -> bytes:
    """走 GitHub API contents 取一个文件（私有仓需 token）。返回文件 bytes。
    小文件走 content（base64 解码）；大文件（API 不返回 content，>1MB）走
    download_url（带 token 取，重定向换 host 时不带 token）。
    失败抛 RuntimeError，消息含 HTTP 状态：401=token 无效，404=仓/路径不对
    或无权访问（无 token 时私有仓一律 404）。"""
    api_url = (f"{GITHUB_API_BASE}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
               f"/contents/{quote(path, safe='/')}?ref={quote(branch, safe='')}")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        raw = _http_request(api_url, headers, timeout)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(_api_error_text(exc, token)) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"GitHub API 请求失败：{exc.reason}") from exc
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"GitHub API 返回非 JSON：{exc}") from exc
    if not isinstance(doc, dict):
        raise RuntimeError(f"GitHub API 返回非对象（{type(doc).__name__}），可能是目录")
    content = doc.get("content")
    if content:
        try:
            return base64.b64decode("".join(str(content).split()))
        except Exception as exc:  # noqa: BLE001 - 解码失败要说明
            raise RuntimeError(f"GitHub API content 解码失败：{exc}") from exc
    dl = doc.get("download_url")
    if not dl:
        raise RuntimeError("GitHub API 返回无 content 且无 download_url（可能是目录或空文件）")
    dl_headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        return _http_request(dl, dl_headers, timeout)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"GitHub API download_url HTTP {exc.code}（{exc.reason}）") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"GitHub API download_url 请求失败：{exc.reason}") from exc


def fetch_url_bytes(url: str, token: str = "", timeout: float = 30.0) -> bytes:
    """raw GET（带 Bearer token），供 benefit.py 的索引 raw 后备与测试用。
    失败抛 RuntimeError，消息含 HTTP 状态；token 永不进消息。"""
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        return _http_request(url, headers, timeout)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"raw HTTP {exc.code}（{exc.reason}）") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"raw 请求失败：{exc.reason}") from exc


def verify_shard_tree(index: dict, shards_dir: Path) -> list[str]:
    """核对分片树：每片存在、大小与 sha256 与索引一致。返回问题清单（空 = 通过）。"""
    problems = []
    for entry in index.get("products", []):
        if entry.get("status") == "missing_source":
            problems.append(f"{entry['product_id']}: 索引记 missing_source，无分片")
            continue
        for part in entry.get("parts", []):
            p = Path(shards_dir) / part["path"]
            if not p.exists():
                problems.append(f"{entry['product_id']}: 缺 {part['path']}")
                continue
            data = p.read_bytes()
            if len(data) != part["bytes"] or _sha256(data) != part["sha256"]:
                problems.append(f"{entry['product_id']}: {part['path']} 大小或 sha 对不上")
    return problems



def _normalize_index(index):
    """兼容两种 index：{products:[{product_id,parts,readable}]} 与
    顶层 product_id 字典 {pid:{file,insurer,product_name,product_type}}（表仓现行）。"""
    if isinstance(index, dict) and isinstance(index.get("products"), list):
        return {e["product_id"]: e for e in index["products"] if isinstance(e, dict) and e.get("product_id")}
    out = {}
    if isinstance(index, dict):
        for pid, e in index.items():
            if isinstance(e, dict) and (e.get("file") or e.get("files")):
                out[pid] = {**e, "product_id": pid, "readable": e.get("readable", True)}
    return out


def _pay_years(term):
    t = str(term or "")
    if "趸交" in t or "一次交清" in t:
        return 0
    m = re.search(r"(\d+)\s*年交", t)
    return int(m.group(1)) if m else None


def _basis_kind_unit(basis, extra):
    b = str(basis or "")
    unit = 1000 if ("千元" in b or "1000元" in b) else 10000 if "万元" in b else None
    if unit and ("保险费" in b or "保费" in b):
        return "premium", unit
    if unit and ("保险金额" in b or "保额" in b):
        return "sum", unit
    if "示例" in b or "实际金额" in b:
        text = str((extra or {}).get("范例原文", ""))
        m = re.search(r"年交保险费\s*([\d,]+(?:\.\d+)?)\s*(万)?元", text)
        if m:
            amt = float(m.group(1).replace(",", "")) * (10000 if m.group(2) else 1)
            if amt > 0 and float(amt).is_integer():
                return "premium", int(amt)
    return None


def _book_from_jsonl(pid, data: bytes, filename: str):
    """结构化行 jsonl(.gz) -> CashBook。只收 basis 可判单位的系列，不猜。
    data 可能是 base64 编码的 gzip（分块名不带 .b64 时也会走到这里），
    先按内容还原再解压。"""
    raw = gzip.decompress(decode_maybe_b64_gzip(data)) \
        if filename.endswith(".gz") else data
    groups = {}
    names = []
    for line in raw.decode("utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("product_id") != pid or r.get("cash_value") is None:
            continue
        pay = _pay_years(r.get("premium_term"))
        sex = {"男性": "男", "女性": "女"}.get(r.get("sex") or (r.get("extra") or {}).get("性别"), r.get("sex") or (r.get("extra") or {}).get("性别"))
        if pay is None or sex not in ("男", "女"):
            continue
        try:
            year = int(r["policy_year"]); age = int(r["age"]); val = float(r["cash_value"])
        except (KeyError, TypeError, ValueError):
            continue
        ku = _basis_kind_unit(r.get("basis"), r.get("extra"))
        if not ku:
            continue
        if r.get("product_name"):
            names.append(str(r["product_name"]))
        groups.setdefault((pay, sex, str(r.get("basis")), ku), []).append((year, age, val))
    rows, units, kinds, years_map = {}, {}, {}, {}
    for (pay, sex, basis, ku), items in groups.items():
        ages = {a for _, a, _ in items}
        diffs = {a - y for y, a, _ in items}
        if len(ages) == 1:
            entry = next(iter(ages))
        elif len(diffs) == 1:
            entry = next(iter(diffs)) + 1
        else:
            continue
        by_year = {}
        ok = True
        for y, a, v in items:
            if y in by_year and by_year[y] != v:
                ok = False; break
            by_year[y] = v
        if not ok or not by_year or min(by_year) != 1:
            continue
        key = (pay, sex, entry)
        if key in rows:
            continue
        rows[key] = [by_year[y] for y in sorted(by_year)]
        units[key] = ku[1]; kinds[key] = ku[0]; years_map[key] = sorted(by_year)
    if not rows:
        return None
    first = next(iter(rows))
    text = (names[0] if names else pid) + " 基本保险金额对应 " + " ".join(
        str(int(v)) if float(v).is_integer() else str(v) for s in rows.values() for v in s)
    book = cashmod.CashBook(pid, kinds[first], units[first], text, rows, "结构化表")
    book.series_units = units
    book.series_kinds = kinds
    book.series_years = years_map
    return book


class ShardStore:
    """按款取分片并缓存，返回 CashBook。解析仍调 cash_table.load_book。"""

    def __init__(self, index: dict, source, cache_dir: Path,
                 local_dir: Path | None = None, token: str | None = None,
                 timeout: float = 30.0, max_mem_books: int = DEFAULT_MAX_MEM_BOOKS):
        """source：本地分片树根目录（Path），或 GitHub raw 根地址（str）。
        cache_dir：磁盘缓存目录。local_dir：离线兜底的 kb/sources 目录（可空）。
        token：私有仓读取 token（None 时不带 Authorization 头；本地 source 不用）。
        max_mem_books：内存常驻书上限（LRU 淘汰）。"""
        self.index = _normalize_index(index)
        self.source = source
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.local_dir = Path(local_dir) if local_dir else None
        self.token = token or os.environ.get("ZHQUAN_BENEFIT_DATA_TOKEN", "")
        print(f"[benefit] token {'已配置' if self.token else '未配置'}（ZHQUAN_BENEFIT_DATA_TOKEN）",
              file=sys.stderr)
        self.timeout = timeout
        self.max_mem_books = max_mem_books
        # source 是 GitHub raw 根地址时记下仓坐标，分片先走 API contents 再试 raw；
        # 本地目录或非 GitHub 地址时为 None，只走原路。
        _gh_full = parse_github_raw_url(source) if isinstance(source, str) else None
        self._gh = _gh_full[:3] if _gh_full is not None else None
        self._api_dead = False  # 本实例里 API 已失败过一次，后面的分片直接走 raw
        self.fetch_count = 0      # 从 source 取分片的次数（按款计）
        self.api_fetch_count = 0  # 其中走 API contents 取回的片数
        self.raw_fallback_count = 0  # API 失败后走 raw 取回的片数
        self.hit_count = 0        # 磁盘缓存命中次数（按款计）
        self.mem_hit_count = 0    # 内存命中次数（按款计）
        self.fallback_count = 0   # 离线兜底次数
        self.evicted_count = 0    # 内存 LRU 淘汰次数
        self._mem: OrderedDict = OrderedDict()

    # -- 取分片 ---------------------------------------------------------
    def _http_get(self, url: str) -> bytes:
        req = urllib.request.Request(url)
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Accept", "application/octet-stream")
        last_exc: Exception | None = None
        for _ in range(2):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return resp.read()
            except (urllib.error.URLError, TimeoutError) as exc:
                last_exc = exc
        raise RuntimeError(f"取分片失败 {url}: {last_exc}")

    def _fetch_table_bytes(self, entry: dict) -> bytes:
        """从 source 取回某款的完整 cash_value.txt（拼片 + 验整表 sha）。
        GitHub 地址先走 API contents，某片 API 失败再试 raw 一次；API 在本实例
        里失败过一次后，后面的片直接走 raw（token/仓不对时失败模式相同，不重复试）。"""
        parts = entry.get("parts", [])
        chunks = []
        if isinstance(self.source, Path):
            root = self.source
            for part in parts:
                p = root / part["path"]
                if not p.exists():
                    raise RuntimeError(f"本地分片缺失 {p}")
                chunks.append(p.read_bytes())
        elif self._gh is not None:
            owner, repo, branch = self._gh
            base = str(self.source).rstrip("/")
            for part in parts:
                if not self._api_dead:
                    try:
                        chunks.append(github_api_get_file(
                            owner, repo, branch, part["path"], self.token, self.timeout))
                        self.api_fetch_count += 1
                        continue
                    except Exception:
                        self._api_dead = True
                chunks.append(self._http_get(f"{base}/{part['path']}"))
                self.raw_fallback_count += 1
        else:
            base = str(self.source).rstrip("/")
            for part in parts:
                chunks.append(self._http_get(f"{base}/{part['path']}"))
        data = b"".join(chunks)
        if len(data) != entry.get("bytes") or _sha256(data) != entry.get("sha256"):
            raise RuntimeError(f"{entry['product_id']}: 取回的表大小或 sha 与索引不符")
        return data

    def _fetch_file_bytes(self, path: str) -> bytes:
        if isinstance(self.source, Path):
            return (self.source / path).read_bytes()
        if self._gh is not None:
            owner, repo, branch = self._gh
            if not self._api_dead:
                try:
                    data = github_api_get_file(owner, repo, branch, path, self.token, self.timeout)
                    self.api_fetch_count += 1
                    return data
                except Exception:
                    self._api_dead = True
            return self._http_get(f"{str(self.source).rstrip('/')}/{quote(path)}")
        return self._http_get(f"{str(self.source).rstrip('/')}/{quote(path)}")

    def _cache_file(self, pid: str) -> Path:
        return self.cache_dir / pid / "cash_value.txt"

    def _remember(self, pid: str, book) -> None:
        """进内存缓存；超上限时按 LRU 淘汰最久未用的（淘汰后从磁盘缓存重读）。"""
        self._mem[pid] = book
        self._mem.move_to_end(pid)
        while len(self._mem) > self.max_mem_books:
            self._mem.popitem(last=False)
            self.evicted_count += 1

    def get(self, pid: str):
        """取某款的 CashBook（内存 -> 磁盘缓存 -> source -> 本地兜底）。"""
        if pid in self._mem:
            self.mem_hit_count += 1
            self._mem.move_to_end(pid)
            return self._mem[pid]
        entry = self.index.get(pid)
        if entry is None:
            return None
        if entry.get("status") == "missing_source":
            return None
        if entry.get("file") or entry.get("files"):
            files = entry.get("files") or [entry["file"]]
            data = b"".join(self._fetch_file_bytes(f) for f in files)
            if files[0].endswith(".b64"):
                data = base64.b64decode(b"".join(data.split()))
            self.fetch_count += 1
            fname = files[0][:-4] if files[0].endswith(".b64") else files[0]
            book = _book_from_jsonl(pid, data, fname)
            self._remember(pid, book)
            return book
        cache_file = self._cache_file(pid)
        if cache_file.exists():
            data = cache_file.read_bytes()
            if len(data) == entry.get("bytes") and _sha256(data) == entry.get("sha256"):
                self.hit_count += 1
                book = cashmod.load_book(pid, self.cache_dir)
                self._remember(pid, book)
                return book
        try:
            data = self._fetch_table_bytes(entry)
        except Exception:
            if self.local_dir is not None:
                book = cashmod.load_book(pid, self.local_dir)
                if book is not None:
                    self.fallback_count += 1
                    self._remember(pid, book)
                    return book
            raise
        self.fetch_count += 1
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_bytes(data)
        book = cashmod.load_book(pid, self.cache_dir)
        self._remember(pid, book)
        return book

    def raw_text(self, pid: str) -> str | None:
        """取某款的现金价值表原文（不解析），供 demo() 的分红兜底判断用。

        读不懂的表 load_book 返回 None，book.text 拿不到；此时仍需原文前 1200 字
        判断是否分红型。优先读磁盘缓存（get() 取回后已落盘），其次从 source 取
        （不写缓存、不计 fetch——调用方只在兜底时用一次）；都不行返回 None。
        本地兜底目录的表也读（与 get() 的兜底一致）。"""
        entry = self.index.get(pid)
        if entry is None or entry.get("status") == "missing_source":
            return None
        if entry.get("file") or entry.get("files"):
            return (entry.get("product_name") or pid)
        cache_file = self._cache_file(pid)
        if cache_file.exists():
            data = cache_file.read_bytes()
            if len(data) == entry.get("bytes") and _sha256(data) == entry.get("sha256"):
                return data.decode("utf-8", errors="replace")
        try:
            data = self._fetch_table_bytes(entry)
        except Exception:  # noqa: BLE001 - 取不到就回 None，调用方走通用文案
            data = None
        if data is not None:
            return data.decode("utf-8", errors="replace")
        if self.local_dir is not None:
            p = self.local_dir / pid / "cash_value.txt"
            if p.exists():
                return p.read_text(encoding="utf-8", errors="replace")
        return None

    def stats(self) -> dict:
        return {"indexed": len(self.index), "in_memory": len(self._mem),
                "max_mem_books": self.max_mem_books,
                "fetch_count": self.fetch_count, "disk_hit_count": self.hit_count,
                "mem_hit_count": self.mem_hit_count,
                "api_fetch_count": self.api_fetch_count,
                "raw_fallback_count": self.raw_fallback_count,
                "fallback_count": self.fallback_count,
                "evicted_count": self.evicted_count}


class LazyCash(Mapping):
    """dict-like 的懒加载 CASH：demo()/summary() 只调 .get(pid)，行为与原来一致。

    注意：.items()/.keys()/遍历会逐款加载（慢）；/api/meta 的 benefit_products
    不能调它，试点时要改读索引里的 readable 标记。"""

    def __init__(self, store: ShardStore, pids: list[str] | None = None):
        self.store = store
        self.pids = list(pids) if pids is not None else sorted(store.index)

    def __getitem__(self, pid: str):
        book = self.store.get(pid)
        if book is None:
            raise KeyError(pid)
        return book

    def __iter__(self):
        return iter(self.pids)

    def __len__(self) -> int:
        return len(self.pids)

    def get(self, pid: str, default=None):
        try:
            return self[pid]
        except KeyError:
            return default

    @property
    def loaded(self) -> set:
        return set(self.store._mem)

# index refresh trigger 2027-01-01
