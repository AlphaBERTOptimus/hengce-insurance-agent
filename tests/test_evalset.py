from insurance_assistant.evalkit import _pairs, load_queries, score
from insurance_assistant.report import baseline_metrics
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
    for qid in LOCKED_PASSING:
        row, pred = by_id[qid]
        assert set(pred["intents"]) == set(row["intents"]), qid
        assert pred["needs_clarification"] is row["needs_clarification"], qid
        assert _pairs(row) == _pairs(pred), qid
    domains = baseline_metrics()["by_domain"]
    assert "general" not in domains
    for key, (correct, total) in DOMAIN_FLOORS.items():
        assert domains[key]["n"] == total
        assert domains[key]["correct"] >= correct
    assert sum(domains[key]["n"] for key in DOMAIN_FLOORS) == metrics["n"]
    assert sum(item[0] for item in DOMAIN_FLOORS.values()) <= metrics["correct"]


DOMAIN_FLOORS = {
    "insurance": (114, 120),
    "fund": (59, 65),
    "wealth": (54, 60),
    "cross": (11, 14),
}

LOCKED_PASSING = (
    "q01",
    "q02",
    "q03",
    "q04",
    "q05",
    "q06",
    "q07",
    "q08",
    "q09",
    "q10",
    "q11",
    "q12",
    "q13",
    "q14",
    "q15",
    "q16",
    "q17",
    "q18",
    "q19",
    "q20",
    "q21",
    "q22",
    "q23",
    "q24",
    "q25",
    "q26",
    "q27",
    "q28",
    "q29",
    "q30",
    "q31",
    "q32",
    "q33",
    "q34",
    "q35",
    "q36",
    "q37",
    "q38",
    "q39",
    "q40",
    "q41",
    "q42",
    "q43",
    "q44",
    "q45",
    "q46",
    "q47",
    "q48",
    "q49",
    "q50",
    "q51",
    "q52",
    "q53",
    "q54",
    "q55",
    "q56",
    "q57",
    "q59",
    "q60",
    "q61",
    "q62",
    "q63",
    "q64",
    "q65",
    "q66",
    "f01",
    "f02",
    "f03",
    "f04",
    "f05",
    "f06",
    "f07",
    "f08",
    "f09",
    "f10",
    "f11",
    "f12",
    "f13",
    "f14",
    "f15",
    "f16",
    "f17",
    "f18",
    "f19",
    "f20",
    "f21",
    "f22",
    "f23",
    "f24",
    "f25",
    "f26",
    "f27",
    "f28",
    "f29",
    "f30",
    "f31",
    "f32",
    "f33",
    "f34",
    "f35",
    "f36",
    "f38",
    "f39",
    "f40",
    "f41",
    "w01",
    "w02",
    "w03",
    "w04",
    "w05",
    "w06",
    "w07",
    "w08",
    "w09",
    "w10",
    "w11",
    "w12",
    "w13",
    "w14",
    "w15",
    "w16",
    "w17",
    "w18",
    "w19",
    "w20",
    "w21",
    "w22",
    "w23",
    "w24",
    "w25",
    "w26",
    "w27",
    "w28",
    "w29",
    "w30",
    "w31",
    "w32",
    "w33",
    "w34",
    "w35",
    "w36",
    "w37",
    "w38",
    "w39",
    "w40",
    "x01",
    "x02",
    "x03",
    "x04",
    "x05",
    "x06",
    "fp01",
    "fp02",
    "q67",
    "q68",
    "q69",
    "q70",
    "q71",
    "q72",
    "q73",
    "q74",
    "q75",
    "q76",
    "q77",
    "q78",
    "q79",
    "q80",
    "q81",
    "q83",
    "q84",
    "q86",
    "q87",
    "q88",
    "q89",
    "q90",
    "q91",
    "q92",
    "q94",
    "q95",
    "q96",
    "q97",
    "q98",
    "q99",
    "q101",
    "q102",
    "q103",
    "q104",
    "q105",
    "q106",
    "q107",
    "q108",
    "q109",
    "q110",
    "q111",
    "q112",
    "q113",
    "q115",
    "q116",
    "q117",
    "q118",
    "f42",
    "f43",
    "f44",
    "f45",
    "f46",
    "f49",
    "f50",
    "f51",
    "f53",
    "f55",
    "f56",
    "f58",
    "f59",
    "f60",
    "f61",
    "f62",
    "f63",
    "f64",
    "f65",
    "w41",
    "w42",
    "w43",
    "w44",
    "w46",
    "w47",
    "w51",
    "w52",
    "w53",
    "w55",
    "w57",
    "w58",
    "w59",
    "w60",
    "x08",
    "x10",
    "x11",
    "x12",
    "x13",
)
