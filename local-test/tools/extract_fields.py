#!/usr/bin/env python3
"""从已入库的条款全文中逐字摘录「责任免除 / 给付比例」要点，生成 fields md 并入库。

口径与免费版 30 款一致：要点全部来自已入库的条款原文，不生成、不改写；
每条附官方条款出处。用 --insurer 过滤公司，--catalog 指定库（先在副本上验证）。
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

HEAD_RE = re.compile(
    # 注意：不把「1.投保人对被保险人…」这类编号列举项当标题，否则责任免除段刚开头就被截断
    r"^(第[一二三四五六七八九十百]+条|[一二三四五六七八九十]+、|[（(][一二三四五六七八九十]+[）)])"
    r"|((保险责任|责任免除|除外责任|等待期|保险期间|保险金额|给付比例|赔付比例|现金价值|犹豫期|释义|名词解释|合同解除|退保|减额交清|保单贷款|效力中止|复效|如实告知| continuum).*)"
)

FIELD_HEAD = re.compile(r"(责任免除|除外责任|给付比例|赔付比例)")

# 泰康等保司的编号标题与正文同行：「2.1   责任免除   因下列情形之一…」，行长远超 60 字，
# 上面的短标题规则命不中。编号紧跟要点关键词即视为标题行，下一编号标题为止。
NUM_FIELD_HEAD = re.compile(r"^\d+\.\d+\s*(责任免除|除外责任|给付比例|赔付比例)")
NUM_HEAD = re.compile(r"^\d+\.\d+\s+\S")
# 条款目录行同形：「2.1 责任免除 5.1 犹豫期 8.1 …」关键词后紧跟下一个编号标题，
# 是目录不是正文，摘进去会把导读段误标成责任免除要点，必须跳过。
TOC_FIELD_LINE = re.compile(r"^\d+\.\d+\s*(责任免除|除外责任|给付比例|赔付比例)\s+\d+\.\d+\s")


def extract_sections(body: str) -> list[tuple[str, str]]:
    """扫描条款全文：凡标题行含 责任免除/除外责任/给付比例/赔付比例，
    摘录该标题起到下一个标题行为止的原文。"""
    lines = body.splitlines()
    hits: list[tuple[str, str]] = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line and not TOC_FIELD_LINE.match(line) and (
                (FIELD_HEAD.search(line) and HEAD_RE.match(line) and len(line) < 60)
                or NUM_FIELD_HEAD.match(line)):
            title = line
            buf = [line]
            j = i + 1
            while j < len(lines):
                nxt = lines[j].strip()
                if nxt and ((HEAD_RE.match(nxt) and len(nxt) < 60) or NUM_HEAD.match(nxt)):
                    break
                buf.append(lines[j])
                j += 1
            text = "\n".join(buf).strip()
            if 120 <= len(text) <= 9000:  # 太短是误命中，太长是没截住
                hits.append((title, text))
            i = j
        else:
            i += 1
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--insurer", required=True, help="公司名（like 匹配），多个用逗号分隔")
    ap.add_argument("--out", default=None, help="fields md 输出目录，默认 /tmp/hengce-fields")
    args = ap.parse_args()

    from hengce_core import catalog as cat

    outdir = Path(args.out or "/tmp/hengce-fields")
    outdir.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(args.catalog)
    conn.row_factory = sqlite3.Row
    insurers = [x.strip() for x in args.insurer.split(",")]
    done = skip = nohit = 0
    ph = " OR ".join("insurer LIKE ?" for _ in insurers)
    prods = conn.execute(
        f"SELECT product_id, product_name, insurer, clause_url FROM products WHERE {ph}",
        [f"%{x}%" for x in insurers]).fetchall()
    print(f"目标 {len(prods)} 款")
    for p in prods:
        rows = conn.execute(
            # is_field=0 必须带：要点段的 doctype 也是「保险条款」，不排除的话
            # 重跑会把上次摘录的要点再摘一遍，越跑重复越多。
            "SELECT body FROM passages WHERE product_id=? AND doctype='保险条款' AND is_field=0 ORDER BY id",
            (p["product_id"],)).fetchall()
        body = "\n".join(r["body"] for r in rows)
        if not body:
            skip += 1
            continue
        secs = extract_sections(body)
        if not secs:
            # 条款切段时章节已标 field：直接按章节逐字组要点（新华/友邦等第X条式条款，
            # 正文段落里标题已被切走，纯文本扫描命不中）
            rows_f = conn.execute(
                "SELECT section, body, field FROM passages WHERE product_id=? "
                "AND doctype='保险条款' AND is_field=0 AND field IN ('责任免除','给付比例') ORDER BY id",
                (p["product_id"],)).fetchall()
            grouped: dict[str, list[str]] = {}
            for sec_name, sec_body, sec_field in rows_f:
                grouped.setdefault(sec_field, []).append(f"{sec_name}\n{sec_body}")
            secs = [(f, "\n".join(v)) for f, v in grouped.items()
                    if 120 <= len("\n".join(v)) <= 20000]
        if not secs:
            nohit += 1
            continue
        md = outdir / f"{p['product_id']}-fields.md"
        parts = [f"# {p['product_name']}｜条款要点",
                 "",
                 f"> 保险公司：{p['insurer']}；从官方条款原文逐字摘录的责任免除与给付比例要点，以保险合同条款为准。",
                 ""]
        for title, text in secs:
            field = "给付比例" if ("给付比例" in title or "赔付比例" in title) else "责任免除"
            parts.append(f"## {p['product_name']}｜保险条款｜{field}")
            parts.append("")
            parts.append(text)
            parts.append("")
            src = f"出处：{p['insurer']}《{p['product_name']}》保险条款，{p['clause_url']}"
            parts.append(src)
            parts.append("")
        md.write_text("\n".join(parts), encoding="utf-8")
        cat.ingest_document(conn, p["product_id"], "条款要点", md, kind="field")
        done += 1
    conn.commit()
    st = conn.execute(
        "SELECT COUNT(DISTINCT product_id) FROM passages WHERE is_field=1").fetchone()[0]
    print(f"✓ 摘录入库 {done} 款 / 无条款跳过 {skip} / 未命中标题 {nohit}；库内已有要点产品共 {st} 款")
    return 0


if __name__ == "__main__":
    sys.exit(main())
