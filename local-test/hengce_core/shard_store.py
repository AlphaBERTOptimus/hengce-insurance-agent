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
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from collections.abc import Mapping
from pathlib import Path

from hengce_core import cash_table as cashmod

# 单片上限：沿用 catalog.db.gz.part* 每片 <20MB 的既定做法。
PART_MAX_BYTES = 20 * 1024 * 1024
# 内存常驻书上限：55 款全进内存本地实测峰值 RSS 约 1.5GB，免费实例装不下；
# LRU 淘汰，淘汰后从磁盘缓存重读，不重新取分片。
DEFAULT_MAX_MEM_BOOKS = 10
INDEX_VERSION = 1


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


class ShardStore:
    """按款取分片并缓存，返回 CashBook。解析仍调 cash_table.load_book。"""

    def __init__(self, index: dict, source, cache_dir: Path,
                 local_dir: Path | None = None, token: str | None = None,
                 timeout: float = 30.0, max_mem_books: int = DEFAULT_MAX_MEM_BOOKS):
        """source：本地分片树根目录（Path），或 GitHub raw 根地址（str）。
        cache_dir：磁盘缓存目录。local_dir：离线兜底的 kb/sources 目录（可空）。
        token：私有仓读取 token（None 时不带 Authorization 头；本地 source 不用）。
        max_mem_books：内存常驻书上限（LRU 淘汰）。"""
        self.index = {e["product_id"]: e for e in index.get("products", [])}
        self.source = source
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.local_dir = Path(local_dir) if local_dir else None
        self.token = token or os.environ.get("ZHQUAN_BENEFIT_DATA_TOKEN", "")
        self.timeout = timeout
        self.max_mem_books = max_mem_books
        self.fetch_count = 0      # 从 source 取分片的次数（按款计）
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
        """从 source 取回某款的完整 cash_value.txt（拼片 + 验整表 sha）。"""
        parts = entry.get("parts", [])
        chunks = []
        if isinstance(self.source, Path):
            root = self.source
            for part in parts:
                p = root / part["path"]
                if not p.exists():
                    raise RuntimeError(f"本地分片缺失 {p}")
                chunks.append(p.read_bytes())
        else:
            base = str(self.source).rstrip("/")
            for part in parts:
                chunks.append(self._http_get(f"{base}/{part['path']}"))
        data = b"".join(chunks)
        if len(data) != entry.get("bytes") or _sha256(data) != entry.get("sha256"):
            raise RuntimeError(f"{entry['product_id']}: 取回的表大小或 sha 与索引不符")
        return data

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
