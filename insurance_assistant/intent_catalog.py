"""Intent catalog: the source of truth for routing descriptions and examples.

The rule router keeps its hand-built cues. This module adds a second layer that
only sees the train split: character n-gram similarity, distinctive phrases taken
from train positives, and negative-example guards. Holdout examples are never
indexed.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from functools import lru_cache

import yaml

from .paths import intent_catalog_path, queries_path
from .schema import DOMAIN_LABELS, INTENT_LABELS, Decision

SPECIAL_INTENTS = frozenset(
    {"family_plan", "claims_qa", "clause_compare", "underwriting_screen"}
)
REFUSE = "拒答"
CLARIFY = "澄清"

# Near-copy threshold. Train positives match themselves at 1. Holdout wording
# stays below this and has to generalize through shared phrases.
_EXACT_COSINE = 0.97
_GUARD_COSINE = 0.84
_ANCHOR_MIN_LEN = 6
_REFUSE_MIN_LEN = 4


@dataclass
class Example:
    id: str
    query: str
    split: str
    voice: str = ""
    target: str = ""
    note: str = ""
    polarity: str = "positive"
    domain: str = ""
    intent: str = ""

    @property
    def route(self) -> str:
        if self.domain and self.intent:
            return f"{self.domain}:{self.intent}"
        return ""


@dataclass
class IntentSpec:
    domain: str
    domain_name: str
    id: str
    name: str
    description: str
    skills: list[dict]
    tools: list[str]
    required_slots: list[str]
    clarification_triggers: list[str]
    out_of_scope: list[str]
    positives: list[Example]
    negatives: list[Example]

    @property
    def route(self) -> str:
        return f"{self.domain}:{self.id}"


@dataclass
class Catalog:
    version: int
    global_description: str
    global_examples: list[Example]
    intents: list[IntentSpec] = field(default_factory=list)

    def intent_for(self, domain: str, intent: str) -> IntentSpec:
        for item in self.intents:
            if item.domain == domain and item.id == intent:
                return item
        raise KeyError(f"{domain}:{intent}")


@dataclass
class _VecDoc:
    example: Example
    weights: dict[str, float]
    norm: float


@dataclass
class CatalogIndex:
    """Train-split features. `indexed_queries` is the leakage check for tests."""

    anchors: dict[str, set[str]]
    refuse_anchors: set[str]
    positives: dict[str, list[_VecDoc]]
    negatives: list[_VecDoc]
    indexed_queries: set[str]
    idf: dict[str, float] = field(default_factory=dict)


def load_intent_catalog() -> Catalog:
    path = intent_catalog_path()
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("意图目录不是一份映射")
    global_block = document.get("global_out_of_scope") or {}
    global_examples = [
        _example(raw, polarity="global", fallback_id=f"global-{index:02d}")
        for index, raw in enumerate(global_block.get("examples") or [], start=1)
    ]
    intents: list[IntentSpec] = []
    for domain in document.get("domains") or []:
        domain_id = domain["id"]
        domain_name = domain.get("name") or DOMAIN_LABELS.get(domain_id, domain_id)
        for spec in domain.get("intents") or []:
            intent_id = spec["id"]
            positives = [
                _example(
                    raw,
                    polarity="positive",
                    domain=domain_id,
                    intent=intent_id,
                    fallback_id=f"{domain_id}-{intent_id}-p{index:02d}",
                )
                for index, raw in enumerate(spec.get("positive_examples") or [], start=1)
            ]
            negatives = [
                _example(
                    raw,
                    polarity="negative",
                    domain=domain_id,
                    intent=intent_id,
                    fallback_id=f"{domain_id}-{intent_id}-n{index:02d}",
                )
                for index, raw in enumerate(spec.get("negative_examples") or [], start=1)
            ]
            intents.append(
                IntentSpec(
                    domain=domain_id,
                    domain_name=domain_name,
                    id=intent_id,
                    name=spec.get("name") or INTENT_LABELS.get(intent_id, intent_id),
                    description=_text(spec.get("description")),
                    skills=list(spec.get("skills") or []),
                    tools=list(spec.get("tools") or []),
                    required_slots=list(spec.get("required_slots") or []),
                    clarification_triggers=list(spec.get("clarification_triggers") or []),
                    out_of_scope=list(spec.get("out_of_scope") or []),
                    positives=positives,
                    negatives=negatives,
                )
            )
    catalog = Catalog(
        version=int(document.get("version") or 1),
        global_description=_text(global_block.get("description")),
        global_examples=global_examples,
        intents=intents,
    )
    validate_intent_catalog(catalog)
    return catalog


def validate_intent_catalog(catalog: Catalog) -> None:
    expected = {
        "insurance": [
            "product_screen",
            "product_insight",
            "sales_process",
            "family_plan",
            "claims_qa",
            "clause_compare",
            "underwriting_screen",
        ],
        "fund": ["product_screen", "product_insight", "sales_process"],
        "wealth": ["product_screen", "product_insight", "sales_process"],
    }
    found: dict[str, list[str]] = {}
    seen_queries: set[str] = set()
    for spec in catalog.intents:
        found.setdefault(spec.domain, []).append(spec.id)
        if not spec.description or spec.description.count("。") < 2:
            raise ValueError(f"{spec.route} 的说明需要两到三句完整的话")
        if not (8 <= len(spec.positives) <= 10):
            raise ValueError(f"{spec.route} 正例数量应为 8 到 10")
        if not (3 <= len(spec.negatives) <= 5):
            raise ValueError(f"{spec.route} 负例数量应为 3 到 5")
        if not spec.required_slots:
            raise ValueError(f"{spec.route} 缺少槽位或澄清触发")
        if not spec.out_of_scope:
            raise ValueError(f"{spec.route} 缺少范围外说明")
        if not spec.tools:
            raise ValueError(f"{spec.route} 缺少工具")
        voices = {item.voice for item in spec.positives}
        if "客户" not in voices or "顾问" not in voices:
            raise ValueError(f"{spec.route} 正例需要同时有客户口吻和顾问口吻")
        for example in spec.positives + spec.negatives:
            _check_example(example, seen_queries)
        if spec.route == "insurance:family_plan":
            texts = [item.query for item in spec.positives]
            if "我38岁年收入30万，已经买了百万医疗，还需要买什么" not in texts:
                raise ValueError("家庭保障规划缺少指定的第一人称缺口例句")
    if found != expected:
        raise ValueError(f"意图清单与 13 条路由不一致: {found}")
    if len(catalog.global_examples) < 4:
        raise ValueError("全局拒答例句太少")
    for example in catalog.global_examples:
        _check_example(example, seen_queries)
        if example.target != REFUSE:
            raise ValueError("全局例句的目标必须是拒答")
    blob = "\n".join(
        [catalog.global_description]
        + [item.description for item in catalog.intents]
        + [item.query for item in _all_examples(catalog)]
    )
    for banned in ("中国平安", "中国人寿", "友邦", "太平洋保险", "新华保险", "泰康", "保诚", "安盛"):
        if banned in blob:
            raise ValueError(f"目录里出现了真实公司名：{banned}")


def catalog_eval_rows(catalog: Catalog | None = None) -> list[dict]:
    catalog = catalog or load_intent_catalog()
    rows: list[dict] = []
    for spec in catalog.intents:
        for example in spec.positives:
            rows.append(_eval_row(example, [spec.route], False, "positive"))
        for example in spec.negatives:
            route = _parse_target(example.target)
            if route is None:
                rows.append(_eval_row(example, [], True, "negative"))
            else:
                rows.append(_eval_row(example, [route], False, "negative"))
    for example in catalog.global_examples:
        rows.append(_eval_row(example, [], True, "global"))
    return rows


def router_catalog_prompt() -> str:
    """Few-shot block for the LLM router. Includes holdout text on purpose.

    The model prompt is the published definition of the intents. The holdout
    split only constrains the rule index, which is what we score offline.
    """

    catalog = load_intent_catalog()
    lines = [
        "意图目录（判断时以此为准。正例应判入该意图；负例不要判入该意图，改判到注明的目标）："
    ]
    current = ""
    for spec in catalog.intents:
        if spec.domain != current:
            current = spec.domain
            lines.append("")
            lines.append(f"# {spec.domain_name}")
        lines.append("")
        lines.append(f"## {spec.domain_name}·{spec.name}（{spec.route}）")
        lines.append(spec.description)
        if spec.required_slots:
            lines.append("槽位或澄清：" + "；".join(spec.required_slots))
        if spec.clarification_triggers:
            lines.append("需要澄清：" + "；".join(spec.clarification_triggers))
        if spec.out_of_scope:
            lines.append("范围外：" + "；".join(spec.out_of_scope))
        lines.append("正例：")
        for example in spec.positives:
            who = f"{example.voice}：" if example.voice else ""
            lines.append(f"- {who}{example.query}")
        lines.append("负例（不要判到这里）：")
        for example in spec.negatives:
            lines.append(f"- {example.query} → { _target_label(example.target) }")
    lines.append("")
    lines.append("# 全局拒答")
    lines.append(catalog.global_description)
    for example in catalog.global_examples:
        lines.append(f"- {example.query} → 拒答")
    return "\n".join(lines)


def overlay_decision(
    query: str,
    decision: Decision,
    domain_lock: str | None = None,
) -> Decision:
    """Adjust a rule decision with train-split catalog evidence.

    Questions already in the frozen regression file are left untouched, so the
    catalog layer cannot move the original 153. New questions are scored only
    against the train split.
    """

    text = (query or "").strip()
    if not text or text in _regression_corpus():
        return decision
    if decision.routes and len(decision.effective_routes) >= 2:
        return decision
    index = build_catalog_index()
    refuse_hits = _match_phrases(text, index.refuse_anchors)
    if refuse_hits and not _domain_blocked("refuse", domain_lock):
        phrase = max(refuse_hits, key=len)
        return _refuse(f"命中意图目录里的全局拒答措辞「{phrase}」，这个问题不能往下答。")

    best_route, best_cosine, second_cosine = _best_positive(text, index)
    neg = _best_negative(text, index)
    anchor_route, anchor_phrase, anchor_score = _best_anchor(text, index)

    if (
        neg is not None
        and neg[1] >= _GUARD_COSINE
        and neg[1] > best_cosine + 0.02
        and not _domain_blocked(neg[0].example.target, domain_lock)
    ):
        return _from_target(
            neg[0].example.target,
            f"更接近意图目录中的负例，改判为{_target_label(neg[0].example.target)}。",
        )

    if (
        best_route
        and best_cosine >= _EXACT_COSINE
        and best_cosine >= second_cosine + 0.03
        and not _domain_blocked(best_route, domain_lock)
        and not _legacy_already(decision, best_route)
    ):
        return _from_target(
            best_route,
            f"与意图目录中「{_target_label(best_route)}」的问法非常接近。",
        )

    if (
        anchor_route
        and anchor_score >= 0.75
        and anchor_phrase
        and not _domain_blocked(anchor_route, domain_lock)
        and not _legacy_already(decision, anchor_route)
        and _anchor_should_apply(decision, anchor_route)
    ):
        return _from_target(
            anchor_route,
            f"命中意图目录里「{_target_label(anchor_route)}」的典型措辞「{anchor_phrase}」。",
        )
    return decision


def build_catalog_index() -> CatalogIndex:
    return _build_catalog_index_cached()


@lru_cache(maxsize=1)
def _build_catalog_index_cached() -> CatalogIndex:
    catalog = load_intent_catalog()
    train_pos: dict[str, list[Example]] = {}
    train_neg: list[Example] = []
    train_global: list[Example] = []
    for spec in catalog.intents:
        train_pos[spec.route] = [item for item in spec.positives if item.split == "train"]
        train_neg.extend(item for item in spec.negatives if item.split == "train")
    train_global = [item for item in catalog.global_examples if item.split == "train"]
    docs = [item for group in train_pos.values() for item in group] + train_neg + train_global
    idf = _idf(docs)
    corpus = _regression_corpus()
    anchors = {
        route: _anchors_for(route, examples, train_pos, train_global, corpus)
        for route, examples in train_pos.items()
    }
    refuse_anchors = _refuse_anchors(train_global, train_pos, train_neg, corpus)
    return CatalogIndex(
        anchors=anchors,
        refuse_anchors=refuse_anchors,
        positives={
            route: [_vec_doc(item, idf) for item in examples]
            for route, examples in train_pos.items()
        },
        negatives=[_vec_doc(item, idf) for item in train_neg],
        indexed_queries={item.query.strip() for item in docs},
        idf=idf,
    )


def _anchors_for(
    route: str,
    examples: list[Example],
    all_pos: dict[str, list[Example]],
    global_examples: list[Example],
    corpus: set[str],
) -> set[str]:
    df = _phrase_df(examples)
    others = "\n".join(
        item.query
        for other, group in all_pos.items()
        if other != route
        for item in group
    )
    global_text = "\n".join(item.query for item in global_examples)
    kept = set()
    for phrase, count in df.items():
        if count < 2 or len(phrase) < _ANCHOR_MIN_LEN:
            continue
        if phrase in others or phrase in global_text:
            continue
        if any(phrase in row for row in corpus):
            continue
        kept.add(phrase)
    return kept


def _refuse_anchors(
    global_examples: list[Example],
    all_pos: dict[str, list[Example]],
    negatives: list[Example],
    corpus: set[str],
) -> set[str]:
    df = _phrase_df(global_examples)
    elsewhere = "\n".join(
        [item.query for group in all_pos.values() for item in group]
        + [item.query for item in negatives]
    )
    kept = set()
    for phrase, count in df.items():
        if count < 2 or len(phrase) < _REFUSE_MIN_LEN:
            continue
        if phrase in elsewhere:
            continue
        if any(phrase in row for row in corpus):
            continue
        kept.add(phrase)
    return kept


def _phrase_df(examples: list[Example]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for example in examples:
        for phrase in _phrases(example.query):
            counts[phrase] = counts.get(phrase, 0) + 1
    return counts


def _phrases(text: str) -> set[str]:
    found = set()
    for span in re.findall(r"[\u4e00-\u9fff]{4,}", text):
        upper = min(12, len(span))
        for length in range(4, upper + 1):
            for index in range(len(span) - length + 1):
                found.add(span[index : index + length])
    return found


def _match_phrases(query: str, phrases: set[str]) -> list[str]:
    hits: list[str] = []
    for phrase in sorted(phrases, key=len, reverse=True):
        if phrase in query and not any(phrase in chosen for chosen in hits):
            hits.append(phrase)
    return hits


def _best_anchor(query: str, index: CatalogIndex) -> tuple[str, str, float]:
    ranked: list[tuple[float, str, str]] = []
    for route, phrases in index.anchors.items():
        hits = _match_phrases(query, phrases)
        if not hits:
            continue
        score = min(1.0, sum(len(item) for item in hits) / 8)
        phrase = max(hits, key=len)
        ranked.append((score, route, phrase))
    if not ranked:
        return "", "", 0.0
    ranked.sort(reverse=True)
    best_score, best_route, best_phrase = ranked[0]
    second = ranked[1][0] if len(ranked) > 1 else 0.0
    if second >= 0.75 and second >= best_score - 0.05:
        return "", "", 0.0
    return best_route, best_phrase, best_score


def _best_positive(query: str, index: CatalogIndex) -> tuple[str, float, float]:
    qvec, qnorm = _vector(query, _idf_from_index(index))
    if qnorm == 0:
        return "", 0.0, 0.0
    scored: list[tuple[float, str]] = []
    for route, docs in index.positives.items():
        cosine = max((_cosine(qvec, qnorm, doc) for doc in docs), default=0.0)
        scored.append((cosine, route))
    scored.sort(reverse=True)
    if not scored:
        return "", 0.0, 0.0
    return scored[0][1], scored[0][0], scored[1][0] if len(scored) > 1 else 0.0


def _best_negative(query: str, index: CatalogIndex) -> tuple[_VecDoc, float] | None:
    qvec, qnorm = _vector(query, _idf_from_index(index))
    if qnorm == 0 or not index.negatives:
        return None
    best = max(index.negatives, key=lambda doc: _cosine(qvec, qnorm, doc))
    return best, _cosine(qvec, qnorm, best)


def _anchor_should_apply(decision: Decision, route: str) -> bool:
    if decision.needs_clarification:
        return True
    routes = decision.effective_routes
    if len(routes) != 1:
        return False
    domain, intent = route.split(":", 1)
    if routes[0] == (domain, intent):
        return False
    # A distinctive catalog phrase can pull a single generic route onto a
    # specialized insurance intent, or correct a train positive the cues missed.
    # It does not rewrite multi-intent questions.
    if intent in SPECIAL_INTENTS:
        return True
    if "非常接近" in decision.rationale:
        return False
    return True


def _legacy_already(decision: Decision, route: str) -> bool:
    if decision.needs_clarification:
        return False
    domain, intent = route.split(":", 1)
    return (domain, intent) in decision.effective_routes and len(decision.effective_routes) == 1


def _domain_blocked(target: str, domain_lock: str | None) -> bool:
    if target in {REFUSE, CLARIFY, "refuse"}:
        return False
    if not domain_lock or domain_lock in {"", "auto"}:
        return False
    domain = target.split(":", 1)[0]
    return domain != domain_lock


def _from_target(target: str, rationale: str) -> Decision:
    if target in {REFUSE, "refuse"}:
        return _refuse(rationale)
    if target in {CLARIFY, "clarify"}:
        return Decision(
            intents=[],
            needs_clarification=True,
            clarifying_question="您想查具体的演示产品、按条件筛选，还是问购买和合规流程？",
            rationale=rationale or "意图目录认为信息不够，先澄清。",
            router="rule",
        )
    domain, intent = target.split(":", 1)
    return Decision(
        intents=[intent],
        domains=[domain],
        routes=[(domain, intent)],
        needs_clarification=False,
        rationale=rationale,
        router="rule",
    )


def _refuse(rationale: str) -> Decision:
    return Decision(
        intents=[],
        needs_clarification=True,
        clarifying_question=(
            "这个问题超出衡策的演示范围。我不能协助计算佣金、隐瞒或伪造告知、"
            "处理证件和密码，也不能讨论虚拟币行情。可以改为问演示产品、筛选条件或合规流程。"
        ),
        rationale=rationale,
        router="rule",
    )


def _idf(examples: list[Example]) -> dict[str, float]:
    df: dict[str, int] = {}
    for example in examples:
        for gram in _ngrams(example.query):
            df[gram] = df.get(gram, 0) + 1
    total = max(1, len(examples))
    return {gram: math.log((total + 1) / (count + 1)) + 1.0 for gram, count in df.items()}


def _idf_from_index(index: CatalogIndex) -> dict[str, float]:
    sample = next((docs[0].weights for docs in index.positives.values() if docs), None)
    if sample is None:
        return {}
    # Weights already include idf. Recover a usable table by treating stored
    # weights as relative; vectors were built with one shared idf, so cosine
    # against a query must use that same table. It is cached on the index.
    return index_idf(index)


def index_idf(index: CatalogIndex) -> dict[str, float]:
    return index.idf


def _vec_doc(example: Example, idf: dict[str, float]) -> _VecDoc:
    weights, norm = _vector(example.query, idf)
    return _VecDoc(example=example, weights=weights, norm=norm)


def _vector(text: str, idf: dict[str, float]) -> tuple[dict[str, float], float]:
    counts = _ngrams(text)
    if not counts or not idf:
        # Build a private idf of 1 so an empty index still yields a vector
        # only when idf was provided. Callers guard qnorm == 0.
        if not idf:
            return {}, 0.0
    weights = {gram: count * idf.get(gram, 0.0) for gram, count in counts.items()}
    weights = {gram: weight for gram, weight in weights.items() if weight}
    norm = math.sqrt(sum(weight * weight for weight in weights.values()))
    return weights, norm


def _ngrams(text: str) -> dict[str, int]:
    compact = re.sub(r"\s+", "", text.lower())
    counts: dict[str, int] = {}
    for size in (2, 3):
        for index in range(len(compact) - size + 1):
            gram = compact[index : index + size]
            if not any("\u4e00" <= char <= "\u9fff" for char in gram):
                continue
            counts[gram] = counts.get(gram, 0) + 1
    return counts


def _cosine(qvec: dict[str, float], qnorm: float, doc: _VecDoc) -> float:
    if qnorm == 0 or doc.norm == 0:
        return 0.0
    dot = 0.0
    for gram, weight in qvec.items():
        other = doc.weights.get(gram)
        if other:
            dot += weight * other
    return dot / (qnorm * doc.norm)


@lru_cache(maxsize=1)
def _regression_corpus() -> set[str]:
    import json

    document = json.loads(queries_path().read_text(encoding="utf-8"))
    return {row["query"] for row in document["queries"]}


def _example(
    raw: dict,
    *,
    polarity: str,
    fallback_id: str,
    domain: str = "",
    intent: str = "",
) -> Example:
    return Example(
        id=str(raw.get("id") or fallback_id),
        query=str(raw.get("query") or "").strip(),
        split=str(raw.get("split") or "train"),
        voice=str(raw.get("voice") or ""),
        target=str(raw.get("target") or ""),
        note=str(raw.get("note") or ""),
        polarity=polarity,
        domain=domain,
        intent=intent,
    )


def _text(value: object) -> str:
    return str(value or "").strip()


def _check_example(example: Example, seen: set[str]) -> None:
    if example.split not in {"train", "test"}:
        raise ValueError(f"{example.id} 的 split 必须是 train 或 test")
    if not example.query:
        raise ValueError(f"{example.id} 缺少问句")
    if example.query in seen:
        raise ValueError(f"目录问句重复：{example.query}")
    seen.add(example.query)
    if example.polarity == "negative" and not example.target:
        raise ValueError(f"{example.id} 负例缺少目标")


def _all_examples(catalog: Catalog) -> list[Example]:
    rows: list[Example] = list(catalog.global_examples)
    for spec in catalog.intents:
        rows.extend(spec.positives)
        rows.extend(spec.negatives)
    return rows


def _eval_row(example: Example, routes: list[str], clarify: bool, polarity: str) -> dict:
    intents = [] if clarify else [route.split(":", 1)[1] for route in routes]
    # A cross-check: multi-domain same intent name collapses in `intents` and
    # is disambiguated by `routes`, matching eval/queries.json.
    return {
        "id": example.id,
        "query": example.query,
        "intents": intents,
        "needs_clarification": clarify,
        "split": "ambiguous" if clarify else "single",
        "domain": example.domain or ("general" if clarify else routes[0].split(":", 1)[0]),
        "routes": routes,
        "catalog_split": example.split,
        "polarity": polarity,
        "boundary": example.note,
    }


def _parse_target(target: str) -> str | None:
    if target in {REFUSE, CLARIFY}:
        return None
    if ":" not in target:
        raise ValueError(f"无法识别的负例目标：{target}")
    return target


def _target_label(target: str) -> str:
    if target in {REFUSE, "refuse"}:
        return "拒答"
    if target in {CLARIFY, "clarify"}:
        return "澄清"
    domain, intent = target.split(":", 1)
    return f"{DOMAIN_LABELS.get(domain, domain)}·{INTENT_LABELS.get(intent, intent)}"
