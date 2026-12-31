"""知全 9 意图验收：跑示例集 315 条，报准确率与混淆矩阵。

示例集默认 ~/workspace/projects/hengce-intent-examples.md（可用参数覆盖，
可传多个文件；收益演算 32 条在 tools/benefit_calc_examples.md）。
解析口径：正例期望=本意图；反例期望=标注应归意图（双标注取首个）；
边界例期望=判定规则首个意图名。
门槛：总准确率 ≥95%、全局拒答召回 100%、单意图（每节 35 条）≥90%。
315+新增全集（旧 315 条 + 收益演算 32 条 = 347 条）按规格“全过才部署”，
即总准确率须 100% 才算通过。
"""

from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hengce_core.intent9 import INTENT_LABELS, INTENTS, classify  # noqa: E402

LABEL_TO_ID = {label: intent for intent, label in INTENT_LABELS.items()}
DEFAULT_EXAMPLES = Path.home() / "workspace" / "projects" / "hengce-intent-examples.md"

TOTAL_FLOOR = 0.95
SECTION_FLOOR = 0.90


def _first_intent(text: str) -> str:
    """取文本中第一个出现的意图名（双标注取首个）。"""
    best, best_pos = "", len(text) + 1
    for label, intent in LABEL_TO_ID.items():
        pos = text.find(label)
        if 0 <= pos < best_pos:
            best, best_pos = intent, pos
    return best


def _clean_positive(text: str) -> str:
    # 去掉行尾（注：...）说明，问句本体不含注释
    return re.sub(r"（注：[^）]*）\s*$", "", text).strip()


def parse_examples(path: Path) -> list[dict]:
    rows: list[dict] = []
    section = ""
    kind = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        head = re.match(r"^##\s*\d+\.\s*(.+?)\s*$", line)
        if head and head.group(1) in LABEL_TO_ID:
            section = LABEL_TO_ID[head.group(1)]
            kind = ""
            continue
        sub = re.match(r"^###\s*(正例|反例|边界例)", line)
        if sub:
            kind = {"正例": "positive", "反例": "negative", "边界例": "boundary"}[sub.group(1)]
            continue
        item = re.match(r"^\d+\.\s*(.+?)\s*$", line)
        if not item or not section or not kind:
            continue
        body = item.group(1)
        if kind == "positive":
            query = _clean_positive(body)
            expected = section
        else:
            if "→" not in body:
                continue
            left, right = body.split("→", 1)
            quoted = re.search(r"「([^」]+)」", left)
            if quoted:
                query = quoted.group(1).strip()
                suffix = left[quoted.end():].strip(" 。")
                if suffix:
                    query = f"{query} {suffix}"
            else:
                query = left.strip(" 。")
            expected = _first_intent(right)
        if not query or not expected:
            continue
        rows.append(
            {"section": section, "kind": kind, "query": query, "expected": expected}
        )
    return rows


def evaluate(rows: list[dict]) -> dict:
    for row in rows:
        row["predicted"] = classify(row["query"])["intent"]
        row["ok"] = row["predicted"] == row["expected"]
    total = len(rows)
    correct = sum(row["ok"] for row in rows)
    by_section: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    by_expected: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    confusion: Counter = Counter()
    for row in rows:
        by_section[row["section"]][1] += 1
        by_section[row["section"]][0] += int(row["ok"])
        by_expected[row["expected"]][1] += 1
        by_expected[row["expected"]][0] += int(row["ok"])
        if not row["ok"]:
            confusion[(row["expected"], row["predicted"])] += 1
    refusal_rows = [row for row in rows if row["expected"] == "global_refusal"]
    refusal_hit = sum(row["ok"] for row in refusal_rows)
    return {
        "total": total,
        "correct": correct,
        "accuracy": correct / total if total else 0.0,
        "by_section": dict(by_section),
        "by_expected": dict(by_expected),
        "confusion": confusion,
        "refusal_total": len(refusal_rows),
        "refusal_hit": refusal_hit,
        "refusal_recall": refusal_hit / len(refusal_rows) if refusal_rows else 1.0,
        "misses": [row for row in rows if not row["ok"]],
    }


def main(argv: list[str]) -> int:
    paths = [Path(a) for a in argv[1:]] or [DEFAULT_EXAMPLES]
    rows: list[dict] = []
    for path in paths:
        rows.extend(parse_examples(path))
    report = evaluate(rows)
    for path in paths:
        print(f"示例集 {path}")
    print(f"共 {report['total']} 条")
    print(
        f"总准确率 {report['correct']}/{report['total']} = {report['accuracy'] * 100:.1f}%"
        f"（门槛 ≥{TOTAL_FLOOR * 100:.0f}%；315+新增全集须 100% 全过）"
    )
    print(
        f"全局拒答召回 {report['refusal_hit']}/{report['refusal_total']}"
        f" = {report['refusal_recall'] * 100:.1f}%（门槛 100%）"
    )
    print("\n每意图（按示例集分节）：")
    section_ok = True
    for intent in INTENTS:
        hit, total = report["by_section"].get(intent, [0, 0])
        if not total:
            continue
        acc = hit / total if total else 0.0
        flag = "" if acc >= SECTION_FLOOR else "  <-- 低于 90%"
        if acc < SECTION_FLOOR:
            section_ok = False
        print(f"  {INTENT_LABELS[intent]:8} {hit}/{total} = {acc * 100:.1f}%{flag}")
    print("\n每意图（按期望意图）：")
    for intent in INTENTS:
        hit, total = report["by_expected"].get(intent, [0, 0])
        acc = hit / total if total else 0.0
        print(f"  {INTENT_LABELS[intent]:8} {hit}/{total} = {acc * 100:.1f}%")
    print("\n混淆矩阵（期望 → 预测，仅误判）：")
    if report["confusion"]:
        for (expected, predicted), count in report["confusion"].most_common():
            print(f"  {INTENT_LABELS[expected]} → {INTENT_LABELS[predicted]}：{count}")
    else:
        print("  无误判")
    if report["misses"]:
        print("\n误判明细：")
        for row in report["misses"]:
            print(
                f"  [{INTENT_LABELS[row['section']]}/{row['kind']}] {row['query']}"
                f"  期望={INTENT_LABELS[row['expected']]} 预测={INTENT_LABELS[row['predicted']]}"
            )
    full_set = report["total"] > 315
    benefit_hit, benefit_total = report["by_section"].get("benefit_calc", [0, 0])
    benefit_only = benefit_total == report["total"] and benefit_total > 0
    passed = (
        report["accuracy"] >= TOTAL_FLOOR
        and report["refusal_recall"] >= 1.0
        and section_ok
        and (
            report["total"] == 315
            or (full_set and report["accuracy"] == 1.0)
            or (benefit_only and benefit_hit == benefit_total)
        )
    )
    print("\n验收" + ("通过" if passed else "未通过"))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
