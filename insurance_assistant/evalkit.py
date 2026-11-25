"""Score intent predictions against the labeled set.

Primary metric: exact match of the intent set and the clarification flag.
Jaccard is a partial score and is not the number to quote in a demo.
"""

from __future__ import annotations

import json
from collections import defaultdict

from .paths import queries_path
from .schema import INTENT_LABELS, INTENT_ORDER


def load_queries() -> list[dict]:
    document = json.loads(queries_path().read_text(encoding="utf-8"))
    return document["queries"]


def dataset_profile() -> dict:
    rows = load_queries()
    splits: dict[str, int] = defaultdict(int)
    for row in rows:
        splits[row["split"]] += 1
    return {
        "name": "衡策意图评测集",
        "size": len(rows),
        "splits": dict(splits),
        "definition": (
            "一条判对，当且仅当意图集合完全一致（不计顺序），且「是否需要澄清」也一致。"
            "澄清样本的正确意图集合为空。多意图少一个或多一个都算错。"
        ),
    }


def score(rows: list[dict], predictions: list[dict]) -> dict:
    if len(rows) != len(predictions):
        raise ValueError("预测条数和标注条数不一致")
    stats = {intent: {"tp": 0, "fp": 0, "fn": 0} for intent in INTENT_ORDER}
    clarification = {"tp": 0, "fp": 0, "fn": 0}
    exact = 0
    jaccards: list[float] = []
    splits: dict[str, dict[str, int]] = defaultdict(lambda: {"n": 0, "correct": 0})
    failures: list[dict] = []
    successes: list[dict] = []

    for row, pred in zip(rows, predictions):
        gold = set(row["intents"])
        guessed = set(pred.get("intents") or [])
        gold_flag = bool(row["needs_clarification"])
        pred_flag = bool(pred.get("needs_clarification"))
        hit = gold == guessed and gold_flag == pred_flag and _pairs(row) == _pairs(pred)
        exact += int(hit)
        if not gold and not guessed:
            jaccards.append(1.0)
        else:
            jaccards.append(len(gold & guessed) / len(gold | guessed))
        for intent in INTENT_ORDER:
            in_gold = intent in gold
            in_pred = intent in guessed
            if in_gold and in_pred:
                stats[intent]["tp"] += 1
            elif in_pred:
                stats[intent]["fp"] += 1
            elif in_gold:
                stats[intent]["fn"] += 1
        if gold_flag and pred_flag:
            clarification["tp"] += 1
        elif pred_flag and not gold_flag:
            clarification["fp"] += 1
        elif gold_flag and not pred_flag:
            clarification["fn"] += 1
        bucket = splits[row["split"]]
        bucket["n"] += 1
        bucket["correct"] += int(hit)
        item = {
            "id": row["id"],
            "query": row["query"],
            "split": row["split"],
            "expected": [intent for intent in INTENT_ORDER if intent in gold],
            "predicted": [intent for intent in INTENT_ORDER if intent in guessed],
            "expected_clarification": gold_flag,
            "predicted_clarification": pred_flag,
            "rationale": pred.get("rationale") or "",
            "boundary": row.get("boundary") or "",
            "expected_routes": sorted(_pairs(row)),
            "predicted_routes": sorted(_pairs(pred)),
        }
        if hit and len(successes) < 8:
            successes.append(item)
        if not hit:
            failures.append(item)

    per_intent = {intent: _prf(stats[intent]) for intent in INTENT_ORDER}
    f1_values = [
        item["f1"]
        for item in per_intent.values()
        if item["tp"] + item["fp"] + item["fn"] > 0
    ]
    return {
        "n": len(rows),
        "correct": exact,
        "accuracy": exact / len(rows) if rows else 0.0,
        "jaccard": sum(jaccards) / len(jaccards) if jaccards else 0.0,
        "macro_f1": sum(f1_values) / len(f1_values) if f1_values else 0.0,
        "per_intent": per_intent,
        "clarification": _prf(clarification),
        "splits": {
            name: {**bucket, "accuracy": bucket["correct"] / bucket["n"] if bucket["n"] else 0.0}
            for name, bucket in splits.items()
        },
        "failures": failures,
        "successes": successes,
        "labels": INTENT_LABELS,
    }


def _pairs(item: dict) -> set[str]:
    if item.get("needs_clarification"):
        return set()
    routes = item.get("routes") or []
    if routes:
        return {route if isinstance(route, str) else f"{route[0]}:{route[1]}" for route in routes}
    intents = item.get("intents") or []
    domains = item.get("domains")
    if not domains:
        single = item.get("domain")
        domains = [single] if single else (["insurance"] if intents else [])
    return {f"{domain}:{intent}" for domain in domains for intent in intents}


def _prf(counts: dict) -> dict:
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {**counts, "precision": precision, "recall": recall, "f1": f1}
