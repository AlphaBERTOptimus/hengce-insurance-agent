"""全市场产品目录 + 自建正文知识库（SQLite）。

- products：产品目录。字段沿用 catalog_free30.csv，另加 free_tier / kb_status / exclusion_status / ratio_status / is_test。
- documents：每款产品登记的文件（产品说明书 / 保险条款 / 条款要点），记录本地来源文件与官方链接。
- passages：正文切段。field 标记「责任免除」「给付比例」两类专项段落，is_field=1 表示来自整理好的要点文件。

档位：免费版与专业版都检索全部已入库产品（全市场 86 家/3,545 款，完整结果不阉割）；付费墙只在报告份数、贴牌与专业功能。free_tier 字段仅保留历史标记，不再作门控。
说明书和条款正文只用于站内检索、展示带出处的摘录，不提供原文下载。
"""
from __future__ import annotations

import collections
import csv
import gzip
import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

CST = timezone(timedelta(hours=8))

CATALOG_COLUMNS = ("product_id", "insurer", "product_name", "category", "sales_status", "filing_no",
                   "clause_url", "rate_url", "manual_url", "cash_value_url", "source", "updated_at")

# 状态取值
KB_IN, KB_NONE, KB_OCR = "已入库", "未入库", "需识别扫描件"
FIELD_IN, FIELD_NONE, FIELD_MISSING = "已入库", "未入库", "要点文件未提取到"

SCHEMA = """
CREATE TABLE IF NOT EXISTS products(
  product_id TEXT PRIMARY KEY,
  insurer TEXT NOT NULL, product_name TEXT NOT NULL UNIQUE, category TEXT NOT NULL DEFAULT '',
  sales_status TEXT NOT NULL DEFAULT '', filing_no TEXT NOT NULL DEFAULT '',
  clause_url TEXT NOT NULL DEFAULT '', rate_url TEXT NOT NULL DEFAULT '', manual_url TEXT NOT NULL DEFAULT '',
  cash_value_url TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT '',
  free_tier INTEGER NOT NULL DEFAULT 0,
  kb_status TEXT NOT NULL DEFAULT '未入库',
  exclusion_status TEXT NOT NULL DEFAULT '未入库',
  ratio_status TEXT NOT NULL DEFAULT '未入库',
  is_test INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS products_insurer ON products(insurer);
CREATE TABLE IF NOT EXISTS documents(
  doc_id INTEGER PRIMARY KEY, product_id TEXT NOT NULL REFERENCES products(product_id),
  doctype TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'text',      -- text=正文；field=责任免除/给付比例要点
  source_file TEXT NOT NULL DEFAULT '', source_url TEXT NOT NULL DEFAULT '',
  chars INTEGER NOT NULL DEFAULT 0, ocr_needed INTEGER NOT NULL DEFAULT 0, passages INTEGER NOT NULL DEFAULT 0,
  added_at TEXT NOT NULL, UNIQUE(product_id, doctype, kind));
CREATE TABLE IF NOT EXISTS passages(
  id INTEGER PRIMARY KEY, product_id TEXT NOT NULL, doc_id INTEGER NOT NULL,
  doctype TEXT NOT NULL, section TEXT NOT NULL, body TEXT NOT NULL,
  field TEXT NOT NULL DEFAULT '', is_field INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS passages_product ON passages(product_id);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def now_s() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def _catalog_usable(path: Path) -> bool:
    """已有 db 是否是真库（防空库/残缺文件挡住 gz 解压）。"""
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            return conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] > 0
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def ensure_catalog_db(path: str | Path) -> Path:
    """仓库只存 catalog.db.gz 分片（单文件太大推不上 GitHub Blob API）；启动/连接时自动拼接解压。

    分片命名 catalog.db.gz.part01、part02…（每片 <20MB，tools/pack_catalog.py 生成）；
    兼容旧的单文件 catalog.db.gz。db 不存在、分片更新、或现有 db 是空库时解压覆盖；
    本地入库后 db 更新则保留本地库，入库完用 pack_catalog.py 重新打包分片再提交。
    目录不可写时解压到临时目录。
    """
    path = Path(path)
    if str(path) == ":memory:":
        return path
    parts = sorted(path.parent.glob(path.name + ".gz.part*")) if path.parent.exists() else []
    gz = Path(str(path) + ".gz")
    sources = parts or ([gz] if gz.exists() else [])
    if not sources:
        return path
    src_mtime = max(p.stat().st_mtime for p in sources)
    if path.exists() and src_mtime <= path.stat().st_mtime and _catalog_usable(path):
        return path

    def unpack(target: Path) -> Path:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.tmp-{os.getpid()}")
        # 分片按序拼接即完整 gz 流；用链式 reader 流式喂给 gzip，不整包进内存
        import io
        class _Chain(io.RawIOBase):
            def __init__(self, paths):
                self._files = [open(p, "rb") for p in paths]
                self._i = 0
            def readable(self): return True
            def readinto(self, b):
                while self._i < len(self._files):
                    n = self._files[self._i].readinto(b)
                    if n:
                        return n
                    self._i += 1
                return 0
            def close(self):
                for f in self._files:
                    f.close()
                super().close()
        raw = io.BufferedReader(_Chain(sources))
        with raw, gzip.GzipFile(fileobj=raw) as src, open(tmp, "wb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        for suffix in ("-wal", "-shm", "-journal"):  # 旧日志配新库会损坏，先清掉
            Path(str(target) + suffix).unlink(missing_ok=True)
        os.replace(tmp, target)
        return target

    try:
        return unpack(path)
    except OSError:
        digest = hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:12]
        return unpack(Path(tempfile.gettempdir()) / f"zhiquan-catalog-{digest}.db")


def connect(path: str | Path) -> sqlite3.Connection:
    path = ensure_catalog_db(path)
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # Render 免费档 512Mi：页缓存封顶 8Mi、不用 mmap（映射页会计入 RSS）、临时表落盘
    conn.execute("PRAGMA cache_size=-8000")
    conn.execute("PRAGMA mmap_size=0")
    conn.execute("PRAGMA temp_store=FILE")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def version(conn) -> str:
    row = conn.execute("SELECT value FROM meta WHERE key='version'").fetchone()
    return row[0] if row else "0"


def bump(conn) -> None:
    """目录或知识库有变动时调用；服务端据此重新加载检索索引。"""
    n = int(version(conn).split("#")[0] or 0) + 1
    conn.execute("INSERT INTO meta(key,value) VALUES('version',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (f"{n}#{now_s()}",))


def field_of(section: str) -> str:
    """段落标题 → 专项类别。给付比例单独成组，不并入保险责任。"""
    if "给付比例" in section:
        return "给付比例"
    if "责任免除" in section or "除外责任" in section:
        return "责任免除"
    return ""


# ---------------------------------------------------------------- 目录

def upsert_product(conn, row: dict, *, free_tier: int | None = None, is_test: int | None = None) -> str:
    rec = {c: str(row.get(c, "") or "").strip() for c in CATALOG_COLUMNS}
    if not rec["product_name"] or not rec["insurer"]:
        raise ValueError("insurer 和 product_name 必填")
    old = conn.execute("SELECT * FROM products WHERE product_id=? OR product_name=?",
                       (rec["product_id"], rec["product_name"])).fetchone()
    if not rec["product_id"]:
        rec["product_id"] = old["product_id"] if old else next_product_id(conn)
    rec["updated_at"] = rec["updated_at"] or datetime.now(CST).strftime("%Y-%m-%d")
    if old:
        sets = ", ".join(f"{c}=?" for c in CATALOG_COLUMNS[1:])
        conn.execute(f"UPDATE products SET {sets} WHERE product_id=?",
                     [rec[c] for c in CATALOG_COLUMNS[1:]] + [old["product_id"]])
        pid = old["product_id"]
    else:
        conn.execute(f"INSERT INTO products({','.join(CATALOG_COLUMNS)}) VALUES({','.join('?' * len(CATALOG_COLUMNS))})",
                     [rec[c] for c in CATALOG_COLUMNS])
        pid = rec["product_id"]
    if free_tier is not None:
        conn.execute("UPDATE products SET free_tier=? WHERE product_id=?", (int(free_tier), pid))
    elif not old:
        conn.execute("UPDATE products SET free_tier=0 WHERE product_id=?", (pid,))  # 新产品默认专业版可见，绝不降级已有产品
    if is_test is not None:
        conn.execute("UPDATE products SET is_test=? WHERE product_id=?", (int(is_test), pid))
    return pid


def next_product_id(conn) -> str:
    n = conn.execute("SELECT COUNT(*) FROM products WHERE product_id LIKE 'HC-P-%'").fetchone()[0]
    while True:
        n += 1
        pid = f"HC-P-{n:06d}"
        if not conn.execute("SELECT 1 FROM products WHERE product_id=?", (pid,)).fetchone():
            return pid


def refresh_status(conn, pid: str) -> None:
    docs = conn.execute("SELECT * FROM documents WHERE product_id=?", (pid,)).fetchall()
    text_docs = [d for d in docs if d["kind"] == "text"]
    if any(d["passages"] > 0 for d in text_docs):
        kb = KB_IN
    elif any(d["ocr_needed"] for d in text_docs):
        kb = KB_OCR
    else:
        kb = KB_NONE

    def fstat(field: str) -> str:
        n_field = conn.execute("SELECT COUNT(*) FROM passages WHERE product_id=? AND field=? AND is_field=1", (pid, field)).fetchone()[0]
        if n_field:
            return FIELD_IN
        if any(d["kind"] == "field" for d in docs):
            return FIELD_MISSING
        return FIELD_NONE

    conn.execute("UPDATE products SET kb_status=?, exclusion_status=?, ratio_status=? WHERE product_id=?",
                 (kb, fstat("责任免除"), fstat("给付比例"), pid))


def allowed_ids(conn, plan: str) -> list[str]:
    """档位 → 可检索产品。免费版与专业版同查全市场全部已入库产品，完整结果不阉割；
    付费墙只在报告份数、贴牌与专业功能（话术/信托/税优/保单整理年检）。"""
    if plan == "pro":
        sql = "SELECT product_id FROM products WHERE kb_status=? ORDER BY product_id"
    else:  # 免费版同查全市场真实产品；测试样例不进免费版
        sql = "SELECT product_id FROM products WHERE kb_status=? AND is_test=0 ORDER BY product_id"
    return [r[0] for r in conn.execute(sql, (KB_IN,))]


def stats(conn) -> dict:
    one = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
    return {
        "catalog_products": one("SELECT COUNT(*) FROM products WHERE is_test=0"),
        "kb_products": one("SELECT COUNT(*) FROM products WHERE kb_status=? AND is_test=0", KB_IN),
        "free_tier_products": one("SELECT COUNT(*) FROM products WHERE free_tier=1 AND kb_status=?", KB_IN),
        "insurers": one("SELECT COUNT(DISTINCT insurer) FROM products WHERE is_test=0"),
        "exclusion_in_kb": one("SELECT COUNT(*) FROM products WHERE exclusion_status=? AND is_test=0", FIELD_IN),
        "ratio_in_kb": one("SELECT COUNT(*) FROM products WHERE ratio_status=? AND is_test=0", FIELD_IN),
        "passages": one("SELECT COUNT(*) FROM passages p JOIN products r USING(product_id) WHERE r.is_test=0"),
        "test_products": one("SELECT COUNT(*) FROM products WHERE is_test=1"),
    }


# ---------------------------------------------------------------- 文件 → 段落

_KB_HEAD = re.compile(r"^##\s+(.+)$", re.MULTILINE)


def parse_kb_markdown(text: str) -> list[tuple[str, str, str]]:
    """解析已切好段的 markdown：每段标题为「## 产品名｜文件类型｜章节」或普通「## 章节」。
    返回 [(doctype或'', section, body)]，去掉末尾的「出处：」行（出处由目录里的官方链接统一给出）。"""
    out = []
    parts = _KB_HEAD.split(text)
    for i in range(1, len(parts), 2):
        title = parts[i].strip()
        body = parts[i + 1].strip() if i + 1 < len(parts) else ""
        body = re.sub(r"\n*出处：[^\n]*\s*$", "", body).strip()
        bits = title.split("｜")
        if len(bits) >= 3:
            doctype, section = bits[1], "｜".join(bits[2:])
        else:
            doctype, section = "", title
        if body:
            out.append((doctype, section, body))
    return out


# 纯文本切段（移植自 hengce-free30/scripts/chunk.py）
HEAD = re.compile(r'^(第[一二三四五六七八九十百]+[条章部分]|[一二三四五六七八九十]+、|[（(][一二三四五六七八九十]+[）)]|\d{1,2}(\.\d{1,2}){1,2}\s*\S|\d{1,2}[、.．]\s*\S|[【■◆●]|(保险责任|责任免除|犹豫期|等待期|保险期间|交费方式|投保范围|投保年龄|现金价值|利益演示|退保|产品基本特征|名词解释|释义|保险金额|基本保险金额|给付比例))')
L1 = re.compile(r'^(第[一二三四五六七八九十百]+[条章部分]|[一二三四五六七八九十]+、|\d{1,2}\.\d{1,2}(?!\.)\s*\S)')
L2 = re.compile(r'^([（(][一二三四五六七八九十]+[）)]|\d{1,2}\.\d{1,2}\.\d{1,2})')
L3 = re.compile(r'^\d{1,2}[、.．]\s*\S')


def _paras(text: str) -> list[str]:
    lines = [l.strip() for l in text.replace("\f", "\n").splitlines()]
    cnt = collections.Counter(l for l in lines if l)
    out = []
    for l in lines:
        if not l:
            out.append("")
            continue
        if cnt[l] >= 3 and len(l) < 60 and not HEAD.match(l):
            continue  # 页眉页脚
        if re.fullmatch(r"[-—\d\s/第页共]+", l):
            continue
        if re.search(r"(\.{4,}|…{2,}|·{4,}|．{4,})", l):
            continue  # 目录行
        out.append(l)
    paras, cur = [], ""
    for l in out:
        if not l:
            if cur:
                paras.append(cur)
                cur = ""
            continue
        if HEAD.match(l):
            if cur:
                paras.append(cur)
            cur = l
            if len(l) <= 30 and not re.search(r"[。；，,：:]$", l) and not re.search(r"[。；]", l):
                paras.append(cur)
                cur = ""
        else:
            cur += l
    if cur:
        paras.append(cur)
    return paras


def _short(p: str) -> str:
    m = re.match(r"^(.{2,30}?)([。；，,：:]|$)", p)
    return (m.group(1) if m else p[:30]).strip()


def chunk_text(text: str, limit: int = 380) -> list[tuple[str, str]]:
    secs, path, buf = [], ["", "", ""], []

    def flush():
        if buf:
            secs.append((" / ".join(x for x in path if x) or "开头", list(buf)))
        buf.clear()

    for p in _paras(text):
        lvl = None
        if L2.match(p):
            lvl = 1
        elif L1.match(p):
            lvl = 0
        elif L3.match(p) and len(_short(p)) <= 20:
            lvl = 2
        if lvl is not None:
            flush()
            path[lvl] = _short(p)
            for j in range(lvl + 1, 3):
                path[j] = ""
            if len(p) > len(_short(p)) + 1:
                buf.append(p)
        else:
            buf.append(p)
    flush()
    out = []
    for title, b in secs:
        body = "\n".join(b).strip()
        if not body:
            continue
        cur, k = "", 0
        for sent in re.split(r"(?<=[。；;])", body):
            if len(cur) + len(sent) > limit and cur:
                out.append((title + (f"（续{k}）" if k else ""), cur))
                cur, k = "", k + 1
            cur += sent
        if cur:
            out.append((title + (f"（续{k}）" if k else ""), cur))
    return out


def read_source(path: Path) -> tuple[str, bool]:
    """读本地文件：PDF 用 pdftotext 转文字；文字太少视为扫描件，需要 OCR 后再入库。返回 (文本, 是否需OCR)。"""
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        try:
            text = subprocess.run(["pdftotext", str(path), "-"],
                                  capture_output=True, text=True, timeout=120).stdout
        except FileNotFoundError as exc:
            raise RuntimeError("需要 pdftotext（poppler-utils）才能读取 PDF") from exc
        return text, len(re.sub(r"\s", "", text)) < 200
    text = path.read_text(encoding="utf-8")
    return text, len(re.sub(r"\s", "", text)) < 50


def ingest_document(conn, pid: str, doctype: str, path: Path, *, kind: str = "text", source_url: str = "") -> dict:
    """把一份本地文件登记到 documents，并切段写入 passages（同一产品同类文件重复入库会覆盖）。"""
    text, ocr = read_source(path)
    if path.suffix.lower() in (".md", ".markdown") and _KB_HEAD.search(text):
        segs = [(dt or doctype, sec, body) for dt, sec, body in parse_kb_markdown(text)]
    else:
        segs = [] if ocr else [(doctype, sec, body) for sec, body in chunk_text(text)]
    old = conn.execute("SELECT doc_id FROM documents WHERE product_id=? AND doctype=? AND kind=?", (pid, doctype, kind)).fetchone()
    if old:
        conn.execute("DELETE FROM passages WHERE doc_id=?", (old[0],))
        conn.execute("DELETE FROM documents WHERE doc_id=?", (old[0],))
    cur = conn.execute("INSERT INTO documents(product_id,doctype,kind,source_file,source_url,chars,ocr_needed,passages,added_at) "
                       "VALUES(?,?,?,?,?,?,?,?,?)", (pid, doctype, kind, str(path), source_url, len(text), int(ocr), len(segs), now_s()))
    doc_id = cur.lastrowid
    for dt, sec, body in segs:
        conn.execute("INSERT INTO passages(product_id,doc_id,doctype,section,body,field,is_field) VALUES(?,?,?,?,?,?,?)",
                     (pid, doc_id, dt, sec, body, field_of(sec), int(kind == "field")))
    refresh_status(conn, pid)
    return {"doc_id": doc_id, "passages": len(segs), "ocr_needed": ocr, "chars": len(text)}


def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))
