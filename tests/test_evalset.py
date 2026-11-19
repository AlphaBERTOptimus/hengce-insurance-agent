from insurance_assistant.evalkit import load_queries, score
from insurance_assistant.rule_router import classify_rule
from insurance_assistant.schema import INTENT_ORDER


def test_eval_set_covers_the_three_shapes():
    rows = load_queries()
    assert len(rows) >= 60
    splits = {row["split"] for row in rows}
    assert splits == {"single", "multi", "ambiguous"}
    assert any(row["needs_clarification"] for row in rows)
    assert any(len(row["intents"]) >= 2 for row in rows)
    hero = next(row for row in rows if "低于5000" in row["query"] and "怎么买" in row["query"])
    assert set(hero["intents"]) == {"product_screen", "sales_process"}
    ids = [row["id"] for row in rows]
    assert len(ids) == len(set(ids))
    for row in rows:
        assert set(row["intents"]) <= set(INTENT_ORDER)
        if row["needs_clarification"]:
            assert row["intents"] == []
            assert row["split"] == "ambiguous"


def test_perfect_score_is_one():
    rows = load_queries()
    perfect = [
        {
            "intents": row["intents"],
            "needs_clarification": row["needs_clarification"],
            "domain": row.get("domain"),
            "routes": row.get("routes"),
        }
        for row in rows
    ]
    metrics = score(rows, perfect)
    assert metrics["accuracy"] == 1
    assert metrics["macro_f1"] == 1


def test_rule_baseline_prints_failures():
    """Locks the offline router against silent regressions on the demo questions."""
    rows = load_queries()
    preds = []
    for row in rows:
        decision = classify_rule(row["query"])
        preds.append(
            {
                "intents": [] if decision.needs_clarification else decision.intents,
                "needs_clarification": decision.needs_clarification,
                "rationale": decision.rationale,
                "domains": [] if decision.needs_clarification else decision.domains,
                "routes": [f"{domain}:{intent}" for domain, intent in decision.effective_routes],
            }
        )
    metrics = score(rows, preds)
    # The scripted demo questions are inside the set and must be right.
    by_id = {row["id"]: (row, pred) for row, pred in zip(rows, preds)}
    for row, pred in by_id.values():
        if "低于5000的重疾险，再说说怎么买" in row["query"]:
            assert set(pred["intents"]) == set(row["intents"])
            assert pred["needs_clarification"] is False
    assert metrics["accuracy"] >= 0.85
