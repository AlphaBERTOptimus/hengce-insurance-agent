"""产品感知的本地检索（移植自 hengce/insurance_assistant/rag.py，PRODUCT_AWARE 默认开启）。

专业版：段落从自建知识库 catalog.db 读取（说明书、条款切段 + 责任免除 / 给付比例要点）；
按档位限制可检索的产品集合由调用方传入 allowed。
「责任免除」「给付比例」两类问题对标题含对应字样的段落加权；给付比例单独一组，不并入保险责任。
"""
from __future__ import annotations

import re
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

_HEADING = re.compile(r"^##\s+", re.MULTILINE)

_SECTION_HINTS = (
    (("等待期", "观察期"), ("等待期", "观察期")),
    (("犹豫期",), ("犹豫期",)),
    (("投保年龄", "多少岁", "几岁", "投保范围", "能不能买", "年龄"), ("投保范围", "投保年龄", "投保条件", "承保年龄")),
    (("保险期间", "保多久", "保障期", "保到"), ("保险期间", "保障期间")),
    (("交费", "缴费", "怎么交", "交多久"), ("交费", "缴费", "保险费的支付")),
    (("保障计划", "保险责任", "保什么", "赔什么"), ("保险责任", "保障计划", "保险金", "利益")),
    (("退保", "现金价值", "解除合同", "拿回"), ("犹豫期后", "解除合同", "退保", "现金价值")),
)

# 专项加权：标题含「责任免除」「给付比例」的段落。给付比例与保险责任分开，单独加权。
EXCLUSION_ASKS = ("不赔", "免责", "责任免除", "除外", "不承担", "哪些情况不")
RATIO_ASKS = ("给付比例", "赔付比例", "比例", "百分之", "%", "％", "赔多少", "按多少", "几成", "多少倍")
_FIELD_BONUS = {"责任免除": 8.0, "给付比例": 10.0}
_FIELD_FILE_BONUS = 3.0  # 来自整理好的要点文件，再加一点


def asked_fields(query: str) -> list[str]:
    out = []
    if any(a in query for a in EXCLUSION_ASKS):
        out.append("责任免除")
    if any(a in query for a in RATIO_ASKS):
        out.append("给付比例")
    return out


# 问题类型（只用于运营统计，不保存问题原文）
QUESTION_TYPES = (
    (("等待期", "观察期"), "等待期"),
    (("犹豫期",), "犹豫期"),
    (("投保年龄", "多少岁", "几岁", "投保范围", "能不能买", "年龄"), "投保范围 / 年龄"),
    (("保险期间", "保多久", "保障期", "保到"), "保险期间"),
    (("交费", "缴费", "怎么交", "交多久"), "交费方式"),
    (("给付比例", "赔付比例", "百分之", "赔多少", "几成"), "给付比例"),
    (("不赔", "免责", "责任免除", "除外"), "责任免除"),
    (("保障计划", "保险责任", "保什么", "赔什么", "保险金"), "保障计划 / 保险责任"),
    (("退保", "现金价值", "解除合同", "拿回"), "退保 / 现金价值"),
    (("理赔", "报案", "材料", "申请"), "理赔"),
)

_LEXICON = ("健康告知", "如实告知", "犹豫期", "可回溯", "双录", "适当性", "理赔", "投保", "退保",
            "信息披露", "承诺收益", "利益演示", "夸大", "误导", "核保", "承保", "现金价值", "等待期",
            "免责", "老年人", "销售行为", "报案", "材料", "双录", "怎么买")


@dataclass(frozen=True)
class Passage:
    doc: str
    title: str
    body: str
    product: str = ""
    doctype: str = ""
    section: str = ""
    product_id: str = ""
    field: str = ""      # 责任免除 / 给付比例 / ''
    is_field: bool = False  # 来自要点文件

    def excerpt(self, limit: int = 700) -> str:
        text = re.sub(r"[ \t]+", " ", self.body).strip()
        text = re.sub(r"\n{2,}", "\n", text)
        return text if len(text) <= limit else text[: limit - 1] + "…"


def _bigrams(text: str) -> set[str]:
    compact = re.sub(r"\s+", "", text)
    return {compact[i : i + 2] for i in range(len(compact) - 1)}


def _core_name(name: str) -> str:
    core = re.sub(r"（[^）]*）|「|」|\(|\)", "", name)
    for prefix in ("中英人寿", "中意", "中信保诚", "同方全球", "人寿保险有限公司"):
        core = core.replace(prefix, "")
    return core


_TYPE_SUFFIXES = ("款终身寿险", "终身寿险", "定期寿险", "终身重疾险", "重大疾病保险",
                  "终身年金保险", "年金保险", "两全保险", "医疗保险", "意外伤害保险",
                  "护理保险", "防癌保险", "保险")


def _short_name(name: str) -> str:
    """去险种后缀后的简称，如“瑞泰鸿利盛世A款终身寿险（分红型）”→“瑞泰鸿利盛世A”。
    题面常只写简称，全名匹配不到时用简称再试一次。"""
    short = _core_name(name)
    for suffix in _TYPE_SUFFIXES:
        if short.endswith(suffix):
            short = short[: -len(suffix)]
            break
    return short


def question_type(query: str) -> str:
    for asks, label in QUESTION_TYPES:
        if any(a in query for a in asks):
            return label
    return "其他"


_STOPWORDS = ("请问", "能不能", "可以", "有没有", "什么", "怎么", "如何", "一下", "多久", "多少",
              "的", "是", "吗", "呢", "了", "我", "你")


def _candidate_terms(query: str) -> list[str]:
    """全局检索的候选词：词表/章节提示/专项字段命中优先，再补问题里的实词片段。

    只用于 SQLite instr() 一遍扫描圈候选，最终排序仍用原来的 _score 精确打分。
    """
    terms: list[str] = []

    def add(term: str) -> None:
        if term and term not in terms and len(terms) < 10:
            terms.append(term)

    for phrase in _LEXICON:
        if phrase in query:
            add(phrase)
    for asks, heads in _SECTION_HINTS:
        if any(a in query for a in asks):
            for head in heads:
                add(head)
    for field in asked_fields(query):
        add(field)
    cleaned = query
    for word in _STOPWORDS:
        cleaned = cleaned.replace(word, " ")
    for run in re.findall(r"[0-9A-Za-z\u4e00-\u9fff]+", cleaned):
        if 2 <= len(run) <= 8:
            add(run)
        elif len(run) > 8:
            for i in range(0, len(run) - 2, 3):
                add(run[i:i + 3])
    if not terms:
        for gram in sorted(_bigrams(query)):
            add(gram)
    return terms


class KnowledgeIndex:
    """检索索引。from_catalog() 懒加载：启动只读产品名（几千条），段落正文留在 SQLite，
    检索时按产品或候选词按需查询——75 家/40 万段全量进内存会超 Render 免费档 512Mi 被杀。
    保留 folder/passages 内存方式兼容旧测试站的 kb/md 与小库。"""

    def __init__(self, folder: Path | None = None, passages: list[Passage] | None = None) -> None:
        self.folder = Path(folder) if folder else None
        self.passages = passages if passages is not None else self._load()
        self.products = sorted({p.product for p in self.passages if p.product})
        self._db_path: str | None = None
        self._local = threading.local()

    @classmethod
    def from_catalog(cls, conn) -> "KnowledgeIndex":
        path = ""
        for row in conn.execute("PRAGMA database_list"):
            if row[1] == "main":
                path = row[2] or ""
        if not path:  # :memory: 小库没有文件可懒查，回退内存加载
            rows = conn.execute(
                "SELECT p.product_id, r.product_name, p.doctype, p.section, p.body, p.field, p.is_field "
                "FROM passages p JOIN products r USING(product_id) WHERE r.kb_status='已入库' ORDER BY p.id")
            ps = [Passage(doc=r[0], title=f"{r[1]}｜{r[2]}｜{r[3]}", body=r[4], product=r[1], doctype=r[2],
                          section=r[3], product_id=r[0], field=r[5], is_field=bool(r[6])) for r in rows]
            return cls(passages=ps)
        self = cls(passages=[])
        self._db_path = path
        self.products = [r[0] for r in conn.execute(
            "SELECT product_name FROM products WHERE kb_status='已入库' ORDER BY product_name")]
        return self

    @property
    def lazy(self) -> bool:
        return self._db_path is not None

    def _conn(self) -> sqlite3.Connection:
        """每线程一条只读连接；页缓存封顶 8Mi，不用 mmap（映射页会计入 RSS）。"""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True, timeout=10)
            conn.execute("PRAGMA cache_size=-8000")
            conn.execute("PRAGMA mmap_size=0")
            conn.execute("PRAGMA temp_store=FILE")
            conn.execute("PRAGMA query_only=ON")
            self._local.conn = conn
        return conn

    @staticmethod
    def _row_passage(r) -> Passage:
        return Passage(doc=r[0], title=f"{r[1]}｜{r[2]}｜{r[3]}", body=r[4], product=r[1], doctype=r[2],
                       section=r[3], product_id=r[0], field=r[5], is_field=bool(r[6]))

    _COLS = ("p.product_id, r.product_name, p.doctype, p.section, p.body, p.field, p.is_field")

    def _product_passages(self, product: str) -> list[Passage]:
        rows = self._conn().execute(
            f"SELECT {self._COLS} FROM passages p JOIN products r USING(product_id) "
            "WHERE r.kb_status='已入库' AND r.product_name=? ORDER BY p.id", (product,))
        return [self._row_passage(r) for r in rows]

    def _candidates(self, query: str, allowed: set[str] | None) -> list[Passage]:
        """SQLite instr() 一遍 C 扫描圈候选并粗排，只把上限内的段落读进内存再精确打分。"""
        terms = _candidate_terms(query)
        if not terms:
            return []
        hit = " + ".join(
            "(CASE WHEN instr(p.section,?)>0 THEN 3 WHEN instr(p.body,?)>0 THEN 1 ELSE 0 END)"
            for _ in terms)
        where = " OR ".join("instr(p.section,?)>0 OR instr(p.body,?)>0" for _ in terms)
        params: list = [t for term in terms for t in (term, term)]
        sql = (f"SELECT {self._COLS}, ({hit}) AS rough FROM passages p "
               "JOIN products r USING(product_id) WHERE r.kb_status='已入库' AND (" + where + ")")
        params = params + params  # 粗分与 WHERE 各用一份词表参数
        if allowed is not None and len(allowed) < 500:  # 免费版 30 款：SQL 内先过滤，候选不被全库挤掉
            names = sorted(allowed)
            sql += f" AND r.product_name IN ({','.join('?' * len(names))})"
            params += names
            limit = 600
        else:
            limit = 2000
        sql += " ORDER BY rough DESC, p.id LIMIT ?"
        params.append(limit)
        rows = self._conn().execute(sql, params)
        return [self._row_passage(r) for r in rows]

    def _load(self) -> list[Passage]:
        out: list[Passage] = []
        for path in sorted(self.folder.glob("*.md")):
            parts = _HEADING.split(path.read_text(encoding="utf-8"))
            for part in parts[1:]:
                lines = part.strip().splitlines()
                if not lines:
                    continue
                title = lines[0].strip()
                body = "\n".join(lines[1:]).strip()
                bits = title.split("｜")
                if len(bits) >= 3:
                    out.append(Passage(path.name, title, body or title, bits[0], bits[1], "｜".join(bits[2:])))
        return out

    def match_product(self, query: str, allowed: set[str] | None = None) -> tuple[str, str]:
        """返回 (产品名, exact|fuzzy|'')。全名在题面里算 exact；题面只写简称时，
        去险种后缀后的简称（≥5 字）在题面里也算 exact，如“瑞泰鸿利盛世A”。
        重合度够但既非全名也非简称时只给 fuzzy，由调用方先确认，不当成已点名。"""
        names = [n for n in self.products if allowed is None or n in allowed]
        for name in sorted(names, key=len, reverse=True):
            if name and name in query:
                return name, "exact"
        shorts = sorted(((_short_name(n), n) for n in names),
                        key=lambda t: (len(t[0]), len(t[1])), reverse=True)
        for short, name in shorts:
            if len(short) >= 5 and short in query:
                return name, "exact"
            core = short
            for _w in ("养老年金保险", "养老年金", "年金保险", "终身寿险", "定期寿险", "重大疾病保险", "两全保险", "医疗保险", "意外伤害保险", "终身护理保险", "护理保险", "养老", "年金", "寿险", "重疾", "医疗", "意外", "护理", "互联网", "人寿保险股份有限公司", "人寿保险有限公司", "人寿保险", "人寿", "保险股份有限公司", "保险有限公司", "保险公司", "保险", "股份有限公司", "有限公司", "股份公司", "公司"):
                core = core.replace(_w, "")
            if len(core) >= 4 and core in query:
                return name, "exact"
        best, best_score = "", 0.0
        q = _bigrams(query)
        for name in names:
            grams = _bigrams(_core_name(name))
            if grams:
                hit = len(grams & q) / len(grams)
                if hit > best_score:
                    best, best_score = name, hit
        if best_score >= 0.6:
            return best, "fuzzy"
        return "", ""

    def _score(self, query: str, p: Passage) -> float:
        text = f"{p.title}\n{p.body}"
        score = 0.0
        for phrase in _LEXICON:
            if phrase in query:
                score += 4 if phrase in p.title else (1.6 if phrase in text else 0)
        qg, pg = _bigrams(query), _bigrams(text)
        if qg and pg:
            score += len(qg & pg) / len(qg) * 3
        return score

    @staticmethod
    def _section_bonus(query: str, p: Passage) -> float:
        bonus = 0.0
        for asks, heads in _SECTION_HINTS:
            if any(a in query for a in asks) and any(h in p.section for h in heads):
                bonus += 6
        for f in asked_fields(query):
            if f in p.section:
                bonus += _FIELD_BONUS[f] + (_FIELD_FILE_BONUS if p.is_field else 0)
        if p.doctype == "产品说明书":
            bonus += 0.5
        return bonus

    def search(self, query: str, top_k: int = 4, allowed: set[str] | None = None) -> dict:
        product, kind = self.match_product(query, allowed)
        if kind == "fuzzy":
            return {"product": "", "hits": [], "clarify": f"你问的是《{product}》吗",
                    "clarify_product": product}
        if product:
            pool = (self._product_passages(product) if self.lazy
                    else [p for p in self.passages if p.product == product])
            q = query.replace(product, "") or query
            scored = [(self._score(q, p) + self._section_bonus(query, p), p) for p in pool]
            scored = sorted([s for s in scored if s[0] > 0], key=lambda s: s[0], reverse=True)
            if scored:
                return {"product": product, "hits": scored[:top_k]}
        pool_all = (self._candidates(query, allowed) if self.lazy
                    else [p for p in self.passages if allowed is None or p.product in allowed])
        if self.lazy and allowed is not None:
            pool_all = [p for p in pool_all if p.product in allowed]
        scored = [(self._score(query, p), p) for p in pool_all]
        scored = sorted([s for s in scored if s[0] > 0], key=lambda s: s[0], reverse=True)
        return {"product": "", "hits": scored[:top_k]}
