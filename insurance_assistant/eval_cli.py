"""Run the intent evaluation and write a report."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone

from .config import load_settings
from .evalkit import load_queries, score
from .paths import reports_dir
from .report import baseline_metrics, render_report
from .rule_router import classify_rule


def main() -> int:
    parser = argparse.ArgumentParser(description="知全意图评测")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条，0 表示全部")
    parser.add_argument("--require-model", action="store_true", help="没有密钥时返回退出码 2")
    args = parser.parse_args()
    settings = load_settings()
    rows = load_queries()
    if args.limit:
        rows = rows[: args.limit]

    if not settings.llm_enabled:
        metrics = baseline_metrics() if not args.limit else _score_rule(rows)
        _print_metrics("规则基线", metrics)
        path = reports_dir() / "baseline.html"
        path.write_text(render_report(None), encoding="utf-8")
        print(f"未配置模型密钥，不能计算模型准确率。规则基线报告已写入 {path}")
        print("在 .env 中设置 OPENAI_API_KEY 或 DASHSCOPE_API_KEY 或 DEEPSEEK_API_KEY 后再运行。")
        return 2 if args.require_model else 0

    metrics, elapsed = asyncio.run(_score_model(settings, rows))
    created = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
    payload = {
        "kind": "llm",
        "model": settings.model,
        "provider": settings.provider,
        "created_at": created,
        "elapsed_sec": round(elapsed, 1),
        "metrics": metrics,
    }
    out = reports_dir()
    (out / "latest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "latest.html").write_text(render_report(payload), encoding="utf-8")
    _print_metrics(f"模型 {settings.model}", metrics)
    print(f"报告: {out / 'latest.html'}")
    return 0


def _score_rule(rows: list[dict]) -> dict:
    predictions = []
    for row in rows:
        decision = classify_rule(row["query"])
        predictions.append(
            {
                "intents": [] if decision.needs_clarification else decision.intents,
                "needs_clarification": decision.needs_clarification,
                "rationale": decision.rationale,
                "domains": [] if decision.needs_clarification else decision.domains,
                "routes": [f"{domain}:{intent}" for domain, intent in decision.effective_routes],
            }
        )
    return score(rows, predictions)


async def _score_model(settings, rows: list[dict]) -> tuple[dict, float]:
    import time

    from .llm_router import classify_llm

    started = time.perf_counter()
    semaphore = asyncio.Semaphore(4)

    async def one(index: int, row: dict) -> dict:
        async with semaphore:
            decision = await classify_llm(settings, row["query"])
            print(f"[{index + 1}/{len(rows)}] {row['id']} {decision.effective_intents or '澄清'}", flush=True)
            return {
                "intents": [] if decision.needs_clarification else decision.intents,
                "needs_clarification": decision.needs_clarification,
                "rationale": decision.rationale,
                "domains": [] if decision.needs_clarification else decision.domains,
                "routes": [f"{domain}:{intent}" for domain, intent in decision.effective_routes],
            }

    predictions = await asyncio.gather(*(one(index, row) for index, row in enumerate(rows)))
    return score(rows, list(predictions)), time.perf_counter() - started


def _print_metrics(title: str, metrics: dict) -> None:
    print(f"\n{title}")
    print(f"准确率 {metrics['accuracy'] * 100:.1f}%  ({metrics['correct']}/{metrics['n']})")
    print(f"Jaccard {metrics['jaccard'] * 100:.1f}%   宏 F1 {metrics['macro_f1'] * 100:.1f}%")
    for name, bucket in metrics["splits"].items():
        print(f"  {name:10} {bucket['accuracy'] * 100:5.1f}%  {bucket['correct']}/{bucket['n']}")
    if metrics["failures"]:
        print("判错:")
        for item in metrics["failures"]:
            print(f"  {item['id']} {item['query']}")
            print(f"    标注 {item['expected']} 澄清={item['expected_clarification']}")
            print(f"    预测 {item['predicted']} 澄清={item['predicted_clarification']}")


if __name__ == "__main__":
    raise SystemExit(main())
