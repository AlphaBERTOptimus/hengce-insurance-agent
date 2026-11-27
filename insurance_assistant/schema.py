"""Shared routing decision."""

from __future__ import annotations

from dataclasses import dataclass, field


INTENT_ORDER = (
    "product_insight",
    "product_screen",
    "sales_process",
    "family_plan",
    "claims_qa",
    "clause_compare",
    "underwriting_screen",
)

INTENT_LABELS = {
    "product_insight": "产品洞见",
    "product_screen": "产品筛选",
    "sales_process": "产品业务流程",
    "family_plan": "家庭保障规划",
    "claims_qa": "理赔问答",
    "clause_compare": "条款对比",
    "underwriting_screen": "核保初筛",
}


DOMAIN_ORDER = ("insurance", "fund", "wealth")

DOMAIN_LABELS = {
    "insurance": "保险",
    "fund": "基金",
    "wealth": "理财",
}


@dataclass
class Decision:
    intents: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)
    routes: list[tuple[str, str]] = field(default_factory=list)
    needs_clarification: bool = False
    clarifying_question: str = ""
    confidence: float | None = None
    rationale: str = ""
    router: str = "rule"

    def ordered_intents(self) -> list[str]:
        present = set(self.intents)
        return [item for item in INTENT_ORDER if item in present]

    @property
    def effective_intents(self) -> list[str]:
        """Intents the assistant will actually run. Clarification suppresses them."""
        if self.needs_clarification:
            return []
        return self.ordered_intents()

    @property
    def effective_routes(self) -> list[tuple[str, str]]:
        if self.needs_clarification:
            return []
        if self.routes:
            return [(domain, intent) for domain, intent in self.routes if intent in INTENT_ORDER]
        return [("insurance", intent) for intent in self.effective_intents]

    def labels(self) -> list[dict[str, str]]:
        return [
            {"id": item, "name": INTENT_LABELS[item]}
            for item in self.effective_intents
        ]

    def domain_labels(self) -> list[dict[str, str]]:
        present = []
        for domain, _intent in self.effective_routes:
            if domain not in present:
                present.append(domain)
        if not present and not self.needs_clarification:
            present = [item for item in self.domains if item in DOMAIN_LABELS]
        return [{"id": item, "name": DOMAIN_LABELS[item]} for item in present]

    def route_labels(self) -> list[dict[str, str]]:
        return [
            {
                "domain": domain,
                "domain_name": DOMAIN_LABELS.get(domain, domain),
                "intent": intent,
                "intent_name": INTENT_LABELS[intent],
            }
            for domain, intent in self.effective_routes
        ]
