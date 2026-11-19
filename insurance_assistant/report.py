"""Self-contained Chinese evaluation report."""

from __future__ import annotations

from html import escape

from .evalkit import dataset_profile, load_queries, score
from .rule_router import classify_rule
from .schema import INTENT_LABELS, INTENT_ORDER

SPLIT_LABELS = {
    "single": "单意图",
    "multi": "多意图",
    "ambiguous": "待澄清",
}


def _prediction(decision) -> dict:
    return {
        "intents": [] if decision.needs_clarification else decision.intents,
        "needs_clarification": decision.needs_clarification,
        "rationale": decision.rationale,
        "domains": [] if decision.needs_clarification else decision.domains,
        "routes": [f"{domain}:{intent}" for domain, intent in decision.effective_routes],
    }


def baseline_metrics() -> dict:
    rows = load_queries()
    predictions = []
    for row in rows:
        decision = classify_rule(row["query"])
        predictions.append(_prediction(decision))
    metrics = score(rows, predictions)
    metrics["router"] = "规则路由"
    metrics["note"] = "这是不调用大模型的规则基线，用来对照模型路由器。它不是模型准确率。"
    metrics["by_domain"] = _by_domain(rows, predictions)
    return metrics


def _by_domain(rows: list[dict], predictions: list[dict]) -> dict:
    from .evalkit import _pairs

    grouped: dict[str, tuple[list, list]] = {}
    for row, pred in zip(rows, predictions):
        key = row.get("domain") or ""
        if not key:
            domains = {item.split(":", 1)[0] for item in _pairs(row)}
            if len(domains) > 1:
                key = "cross"
            elif len(domains) == 1:
                key = next(iter(domains))
            else:
                key = "general"
        grouped.setdefault(key, ([], []))
        grouped[key][0].append(row)
        grouped[key][1].append(pred)
    return {key: score(items, preds) for key, (items, preds) in grouped.items() if items}


def render_report(llm: dict | None = None) -> str:
    profile = dataset_profile()
    base = baseline_metrics()
    hero = llm["metrics"] if llm else base
    hero_title = "模型意图准确率" if llm else "规则基线准确率"
    hero_note = (
        f"模型 {escape(llm['model'])} · {escape(llm['provider'])} · {escape(llm['created_at'])}"
        if llm
        else "当前没有模型实测结果。配置密钥后运行 python eval/run_eval.py，这里会改成模型准确率。"
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>衡策意图评测</title>
  <style>
    :root {{
      --paper: #f4efe6;
      --card: #fbf8f2;
      --ink: #1c2823;
      --muted: #5e6a63;
      --line: #e3d9c8;
      --pine: #1e3d34;
      --pine-2: #2f6f5e;
      --brass: #8d6b34;
      --clay: #8d4634;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      color: var(--ink);
      background:
        radial-gradient(900px 320px at 0 0, rgba(47,111,94,.08), transparent 55%),
        var(--paper);
      font-family: "WenQuanYi Micro Hei", "PingFang SC", "Noto Sans SC", "Microsoft YaHei", sans-serif;
    }}
    main {{ max-width: 1080px; margin: 0 auto; padding: 36px 20px 64px; }}
    header {{ display: flex; justify-content: space-between; gap: 16px; align-items: end; }}
    .eyebrow {{ letter-spacing: .18em; font-size: 12px; color: var(--brass); margin: 0 0 6px; }}
    h1 {{ font-size: 40px; margin: 0; font-weight: 600; }}
    a {{ color: var(--pine-2); }}
    .hero {{
      margin-top: 22px;
      display: grid;
      grid-template-columns: 1.1fr .9fr;
      gap: 16px;
    }}
    .panel {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 18px;
      padding: 22px;
    }}
    .score {{ font-size: 76px; line-height: .9; margin: 8px 0; color: var(--pine); font-variant-numeric: tabular-nums; }}
    .sub {{ color: var(--muted); line-height: 1.6; }}
    .grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-top: 14px; }}
    .metric b {{ display: block; font-size: 22px; margin-top: 4px; }}
    .metric span {{ color: var(--muted); font-size: 13px; }}
    h2 {{ font-size: 18px; margin: 28px 0 10px; }}
    table {{ width: 100%; border-collapse: collapse; background: var(--card); border-radius: 14px; overflow: hidden; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--line); vertical-align: top; font-size: 14px; }}
    th {{ color: var(--muted); font-weight: 600; font-size: 12px; }}
    .bar {{ height: 8px; background: #ebe4d8; border-radius: 99px; overflow: hidden; }}
    .bar i {{ display: block; height: 100%; background: var(--pine-2); }}
    .tag {{ display: inline-block; padding: 2px 8px; border-radius: 99px; background: #e7f0ec; color: var(--pine); margin-right: 4px; font-size: 12px; }}
    .tag.warn {{ background: #f8e8e2; color: var(--clay); }}
    .miss {{ color: var(--clay); }}
    @media (max-width: 800px) {{
      .hero, .grid {{ grid-template-columns: 1fr; }}
      h1 {{ font-size: 32px; }}
      .score {{ font-size: 60px; }}
    }}
  </style>
</head>
<body>
<main>
  <header>
    <div>
      <p class="eyebrow">HENGCE EVAL</p>
      <h1>意图评测</h1>
    </div>
    <a href="/">返回对话</a>
  </header>
  <section class="hero">
    <article class="panel">
      <div class="sub">{hero_title}</div>
      <div class="score">{_pct(hero["accuracy"])}</div>
      <div class="sub">{hero["correct"]} / {hero["n"]} 条完全判对。{_esc(hero.get("note") or "")}</div>
      <p class="sub">{hero_note}</p>
      <div class="grid">
        <div class="metric"><span>集合 Jaccard</span><b>{_pct(hero["jaccard"])}</b></div>
        <div class="metric"><span>意图宏平均 F1</span><b>{_pct(hero["macro_f1"])}</b></div>
        <div class="metric"><span>澄清 F1</span><b>{_pct(hero["clarification"]["f1"])}</b></div>
      </div>
    </article>
    <article class="panel">
      <div class="sub">评测集 {profile["size"]} 条</div>
      <p class="sub">{escape(profile["definition"])}</p>
      {_split_bars(profile["splits"], profile["size"])}
      <p class="sub">主指标看集合是否完全一致。Jaccard 和 F1 只解释错在多标还是漏标，演示时先报准确率。</p>
    </article>
  </section>
  {_domain_cards(base)}
  {_baseline_compare(base, llm)}
  <h2>分意图</h2>
  <table>
    <thead><tr><th>意图</th><th>精确率</th><th>召回率</th><th>F1</th><th></th></tr></thead>
    <tbody>
      {"".join(_intent_row(intent, hero["per_intent"][intent]) for intent in INTENT_ORDER)}
    </tbody>
  </table>
  <h2>切片</h2>
  <table>
    <thead><tr><th>切片</th><th>条数</th><th>判对</th><th>准确率</th></tr></thead>
    <tbody>
      {"".join(_split_row(name, hero["splits"].get(name)) for name in ("single", "multi", "ambiguous"))}
    </tbody>
  </table>
  <h2>判错样本</h2>
  {_failures(hero["failures"])}
</main>
</body>
</html>"""


def _domain_cards(base: dict) -> str:
    labels = {"insurance": "保险", "fund": "基金", "wealth": "理财", "cross": "跨领域", "general": "未分领域"}
    cards = []
    for key in ("insurance", "fund", "wealth", "cross"):
        metrics = (base.get("by_domain") or {}).get(key)
        if not metrics:
            continue
        cards.append(
            f"<article class='panel metric'><span>{labels[key]}</span>"
            f"<b>{_pct(metrics['accuracy'])}</b>"
            f"<span>{metrics['correct']}/{metrics['n']}</span></article>"
        )
    if not cards:
        return ""
    return "<h2>分领域准确率</h2><div class='grid'>" + "".join(cards) + "</div>"


def _baseline_compare(base: dict, llm: dict | None) -> str:
    if not llm:
        return ""
    return f"""
    <h2>和规则基线比</h2>
    <div class="grid">
      <div class="panel metric"><span>模型</span><b>{_pct(llm["metrics"]["accuracy"])}</b></div>
      <div class="panel metric"><span>规则基线</span><b>{_pct(base["accuracy"])}</b></div>
      <div class="panel metric"><span>差值</span><b>{_pct(llm["metrics"]["accuracy"] - base["accuracy"])}</b></div>
    </div>"""


def _intent_row(intent: str, stats: dict) -> str:
    return (
        "<tr>"
        f"<td>{escape(INTENT_LABELS[intent])}</td>"
        f"<td>{_pct(stats['precision'])}</td>"
        f"<td>{_pct(stats['recall'])}</td>"
        f"<td>{_pct(stats['f1'])}</td>"
        f"<td><div class='bar'><i style='width:{stats['f1']*100:.1f}%'></i></div></td>"
        "</tr>"
    )


def _split_row(name: str, bucket: dict | None) -> str:
    if not bucket:
        return f"<tr><td>{SPLIT_LABELS[name]}</td><td>0</td><td>0</td><td>—</td></tr>"
    return (
        "<tr>"
        f"<td>{SPLIT_LABELS[name]}</td>"
        f"<td>{bucket['n']}</td><td>{bucket['correct']}</td><td>{_pct(bucket['accuracy'])}</td>"
        "</tr>"
    )


def _split_bars(splits: dict, total: int) -> str:
    bits = []
    for name in ("single", "multi", "ambiguous"):
        count = splits.get(name, 0)
        width = 0 if not total else count / total * 100
        bits.append(
            f"<div class='metric'><span>{SPLIT_LABELS[name]} · {count}</span>"
            f"<div class='bar'><i style='width:{width:.1f}%'></i></div></div>"
        )
    return "".join(bits)


def _failures(items: list[dict]) -> str:
    if not items:
        return "<p class='sub'>这一轮没有判错样本。</p>"
    rows = []
    for item in items:
        rows.append(
            "<tr>"
            f"<td>{escape(item['id'])}<div class='sub'>{escape(SPLIT_LABELS.get(item['split'], item['split']))}</div></td>"
            f"<td>{escape(item['query'])}"
            + (f"<div class='sub'>{escape(item['boundary'])}</div>" if item.get("boundary") else "")
            + "</td>"
            f"<td>{_tags(item['expected'], item['expected_clarification'])}</td>"
            f"<td class='miss'>{_tags(item['predicted'], item['predicted_clarification'])}"
            f"<div class='sub'>{escape(item.get('rationale') or '')}</div></td>"
            "</tr>"
        )
    return (
        "<table><thead><tr><th>编号</th><th>问题</th><th>标注</th><th>预测</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _tags(intents: list[str], clarify: bool) -> str:
    if clarify and not intents:
        return "<span class='tag warn'>待澄清</span>"
    bits = [f"<span class='tag'>{escape(INTENT_LABELS[item])}</span>" for item in intents]
    if clarify:
        bits.append("<span class='tag warn'>待澄清</span>")
    return "".join(bits) or "—"


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _esc(value: str) -> str:
    return escape(value)
