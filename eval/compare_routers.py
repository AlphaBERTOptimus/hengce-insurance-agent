#!/usr/bin/env python3
"""并排打印规则基线与豆包模型路由的评测结果。在仓库根目录运行:
python eval/compare_routers.py"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from insurance_assistant.eval_cli import _score_rule
from insurance_assistant.evalkit import load_queries
from insurance_assistant.paths import reports_dir


def main() -> None:
    rows = load_queries()
    rule = _score_rule(rows)
    path = reports_dir() / "latest.json"
    llm = None
    if path.is_file():
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("kind") == "llm":
            llm = payload

    def cell(metrics: dict) -> str:
        return f"{metrics['accuracy'] * 100:7.1f}% ({metrics['correct']}/{metrics['n']})"

    model_name = f"豆包 {llm['model']}" if llm else "豆包 (未运行)"
    print(f"{'':12}{ '规则基线':>16}{model_name:>26}")
    for key, label in (("single", "单意图"), ("multi", "多意图"), ("ambiguous", "应澄清")):
        r = rule["splits"][key]
        if llm:
            m = llm["metrics"]["splits"][key]
            print(f"{label:10} {cell(r):>18}{cell(m):>26}")
        else:
            print(f"{label:10} {cell(r):>18}{'—':>26}")
    if llm:
        print(f"{'合计':10} {cell(rule):>18}{cell(llm['metrics']):>26}")
        print(f"模型 Jaccard {llm['metrics']['jaccard'] * 100:.1f}%  宏 F1 {llm['metrics']['macro_f1'] * 100:.1f}%  耗时 {llm['elapsed_sec']}s")
        misses = llm["metrics"].get("failures") or []
        if misses:
            print("模型判错:")
            for item in misses:
                print(f"  {item['id']} {item['query']}")
                print(f"    标注 {item['expected']} 预测 {item['predicted']}")
    else:
        print(f"{'合计':10} {cell(rule):>18}{'—':>26}")
        print("还没有模型结果。填好 .env 里的 OPENAI_API_KEY 后运行 python eval/run_eval.py")


if __name__ == "__main__":
    main()
