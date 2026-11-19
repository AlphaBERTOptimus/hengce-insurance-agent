"""Shared routing decision."""

from __future__ import annotations

from dataclasses import dataclass, field


INTENT_ORDER = ("product_insight", "product_screen", "sales_process")

INTENT_LABELS = {
    "product_insight": "产品洞见",
    "product_screen": "产品筛选",
    "sales_process": "产品业务流程",
}


@dataclass
class Decision:
    intents: list[str] = field(default_factory=list)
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

    def labels(self) -> list[dict[str, str]]:
        return [
            {"id": item, "name": INTENT_LABELS[item]}
            for item in self.effective_intents
        ]
