"""Score the rule router on the frozen set and on the intent catalog."""

from __future__ import annotations

from collections import defaultdict

from .evalkit import load_queries, score
from .intent_catalog import catalog_eval_rows
from .rule_router import classify_rule


def predict(query: str) -> dict:
    decision = classify_rule(query)
    return {
        "intents": [] if decision.needs_clarification else list(decision.intents),
        "needs_clarification": decision.needs_clarification,
        "domains": [] if decision.needs_clarification else list(decision.domains),
        "routes": [f"{domain}:{intent}" for domain, intent in decision.effective_routes],
        "rationale": decision.rationale,
    }


def routing_report() -> dict:
    original = [row for row in load_queries() if not str(row["id"]).startswith("fp")]
    catalog_rows = catalog_eval_rows()
    original_metrics = _score(original)
    train = [row for row in catalog_rows if row["catalog_split"] == "train"]
    holdout = [row for row in catalog_rows if row["catalog_split"] == "test"]
    negatives = [row for row in catalog_rows if row["polarity"] == "negative"]
    refusals = [row for row in catalog_rows if row["polarity"] == "global"]
    expanded_rows = original + catalog_rows
    expanded = _score(expanded_rows)
    return {
        "original": _brief(original_metrics),
        "expanded": _brief(expanded),
        "train": _brief(_score(train)),
        "holdout": _brief(_score(holdout)),
        "negatives": _brief(_score(negatives)),
        "refusals": _brief(_score(refusals)),
        "per_route": _per_route(expanded_rows),
        "per_intent": {
            intent: {
                "precision": round(stats["precision"], 4),
                "recall": round(stats["recall"], 4),
                "f1": round(stats["f1"], 4),
                "support": stats["tp"] + stats["fn"],
            }
            for intent, stats in expanded["per_intent"].items()
        },
        "original_misses": [item["id"] for item in original_metrics["failures"]],
    }


def _score(rows: list[dict]) -> dict:
    return score(rows, [predict(row["query"]) for row in rows])


def _brief(metrics: dict) -> dict:
    return {
        "correct": metrics["correct"],
        "n": metrics["n"],
        "accuracy": metrics["accuracy"],
    }


def _per_route(rows: list[dict]) -> dict[str, dict]:
    stats: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    clarify = [0, 0]
    predictions = [predict(row["query"]) for row in rows]
    for row, pred in zip(rows, predictions):
        gold = tuple(sorted(row.get("routes") or []))
        got = tuple(sorted(pred["routes"]))
        hit = got == gold and pred["needs_clarification"] == row["needs_clarification"]
        if row["needs_clarification"]:
            clarify[1] += 1
            clarify[0] += int(hit)
            continue
        if len(gold) == 1:
            stats[gold[0]][1] += 1
            stats[gold[0]][0] += int(hit)
    report = {
        route: {"correct": correct, "n": total, "accuracy": correct / total if total else 0.0}
        for route, (correct, total) in sorted(stats.items())
    }
    report["clarify_or_refuse"] = {
        "correct": clarify[0],
        "n": clarify[1],
        "accuracy": clarify[0] / clarify[1] if clarify[1] else 0.0,
    }
    return report


def main() -> None:
    report = routing_report()
    for name in ("original", "expanded", "train", "holdout", "negatives", "refusals"):
        item = report[name]
        print(f"{name:10} {item['correct']}/{item['n']}  {item['accuracy'] * 100:.1f}%")
    print("original misses", " ".join(report["original_misses"]))
    print("per route")
    for route, item in report["per_route"].items():
        print(f"  {route:28} {item['correct']}/{item['n']}")


if __name__ == "__main__":
    main()
