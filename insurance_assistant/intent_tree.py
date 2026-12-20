"""Render the intent catalog as a client-facing tree. No accuracy figures."""

from __future__ import annotations

from html import escape

from .intent_catalog import Catalog, Example, IntentSpec, load_intent_catalog
from .intent_catalog import _target_label

_DOMAIN_BLURB = {
    "insurance": "产品研究、条款对比、家庭保障规划、业务流程、理赔、核保、销售支持、保险金信托与全局拒答（真实库 86 家、3,545 款）",
}


def render_markdown(catalog: Catalog | None = None) -> str:
    catalog = catalog or load_intent_catalog()
    lines = [
        "# 知全意图树",
        "",
        "单域（保险）9 意图：一句话先落到意图，然后才调用技能和工具。基金、理财路由已删，相关问句归全局拒答。目录原文在 `insurance_assistant/intents/catalog.yaml`。页面见 `/intents`。",
        "",
        "```mermaid",
        mermaid(catalog),
        "```",
        "",
        "## 怎么读",
        "",
        "保险共九个意图：产品研究、条款对比、家庭保障规划、业务流程、理赔问答、核保初筛、销售支持、保险金信托、全局拒答。正例是应该判入该意图的问法，反例是看着很近、但必须改判到别处的问法。",
        "",
        "| 领域 | 意图 | 说明 | 正例 | 反例 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for spec in catalog.intents:
        positives = "<br>".join(escape_cell(item.query) for item in spec.positives[:2])
        negatives = "<br>".join(
            escape_cell(f"{item.query} → {_target_label(item.target)}") for item in spec.negatives[:2]
        )
        lines.append(
            "| {domain} | {name} | {desc} | {pos} | {neg} |".format(
                domain=spec.domain_name,
                name=spec.name,
                desc=escape_cell(spec.description),
                pos=positives,
                neg=negatives,
            )
        )
    lines.extend(["", "## 全局拒答", "", catalog.global_description, ""])
    for example in catalog.global_examples[:4]:
        lines.append(f"- {example.query}")
    lines.append("")
    return "\n".join(lines)


def mermaid(catalog: Catalog | None = None) -> str:
    catalog = catalog or load_intent_catalog()
    lines = ["flowchart TD", '  root["知全"]']
    seen_domains: list[str] = []
    for spec in catalog.intents:
        if spec.domain not in seen_domains:
            seen_domains.append(spec.domain)
            lines.append(f'  root --> {spec.domain}["{spec.domain_name}"]')
        node = _node(spec.domain, spec.id)
        lines.append(f'  {spec.domain} --> {node}["{spec.name}"]')
        skill_names = "、".join(item.get("name") or item.get("id", "") for item in spec.skills) or "—"
        lines.append(f'  {node} --> {node}_s["技能：{skill_names}"]')
        lines.append(f'  {node} --> {node}_t["工具：{"、".join(spec.tools)}"]')
    return "\n".join(lines)


def render_intent_html(catalog: Catalog | None = None) -> str:
    catalog = catalog or load_intent_catalog()
    domains: list[tuple[str, str, list[IntentSpec]]] = []
    for spec in catalog.intents:
        if not domains or domains[-1][0] != spec.domain:
            domains.append((spec.domain, spec.domain_name, [spec]))
        else:
            domains[-1][2].append(spec)
    domain_html = "\n".join(_domain_column(domain_id, name, specs) for domain_id, name, specs in domains)
    cards = "\n".join(_intent_card(spec) for spec in catalog.intents)
    refusals = "\n".join(f"<li>{escape(item.query)}</li>" for item in catalog.global_examples)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>知全 · 意图树</title>
  <style>
    :root {{
      --paper: #efe8dc;
      --card: #fffdf8;
      --ink: #1b2823;
      --muted: #627069;
      --line: #e4dacb;
      --pine: #17352c;
      --pine-2: #2b6b59;
      --brass: #8d6a32;
      --clay: #8c4633;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      color: var(--ink);
      background:
        radial-gradient(1000px 420px at -10% -20%, rgba(43, 107, 89, 0.14), transparent 50%),
        radial-gradient(800px 360px at 110% 0%, rgba(141, 106, 50, 0.16), transparent 46%),
        var(--paper);
      font-family: "WenQuanYi Micro Hei", "PingFang SC", "Noto Sans SC", "Microsoft YaHei", sans-serif;
    }}
    a {{ color: var(--pine-2); }}
    .wrap {{ max-width: 1180px; margin: 0 auto; padding: 28px 20px 72px; }}
    header {{ display: flex; justify-content: space-between; gap: 16px; align-items: end; flex-wrap: wrap; }}
    .eyebrow {{ letter-spacing: .18em; font-size: 12px; color: var(--brass); margin: 0 0 6px; }}
    h1 {{ font-size: 40px; margin: 0; font-weight: 600; letter-spacing: 0.06em; }}
    .lead {{ max-width: 68ch; color: var(--muted); line-height: 1.7; }}
    .back {{
      border: 1px solid var(--line); background: var(--card); color: var(--pine);
      border-radius: 999px; padding: 8px 14px; text-decoration: none;
    }}
    .tree-board {{
      margin-top: 22px; background: var(--card); border: 1px solid var(--line);
      border-radius: 22px; padding: 22px 16px 18px;
    }}
    .org-root {{
      width: max-content; margin: 0 auto; background: var(--pine); color: #f6f1e6;
      border-radius: 999px; padding: 8px 18px; letter-spacing: 0.14em;
    }}
    .org-stem {{ width: 1px; height: 16px; margin: 0 auto; background: #c6a15a; }}
    .domains {{ display: grid; grid-template-columns: 1fr; gap: 14px; }}
    .domain {{ border: 1px solid var(--line); border-radius: 16px; padding: 12px; background: #fbf8f2; }}
    .domain h2 {{ margin: 0 0 4px; font-size: 18px; }}
    .domain .blurb {{ margin: 0 0 10px; color: var(--muted); font-size: 12px; line-height: 1.5; }}
    .intent-link {{
      display: block; text-decoration: none; color: inherit; border-radius: 12px;
      padding: 8px 10px; margin-top: 8px; background: white; border: 1px solid var(--line);
    }}
    .intent-link strong {{ display: block; font-size: 14px; }}
    .intent-link span {{ display: block; margin-top: 3px; color: var(--muted); font-size: 12px; line-height: 1.45; }}
    .section-title {{ margin: 28px 0 10px; font-size: 22px; }}
    .refuse, .card {{
      background: var(--card); border: 1px solid var(--line); border-radius: 18px; padding: 18px 18px 8px;
    }}
    .refuse p, .card p {{ line-height: 1.7; }}
    .card {{ margin: 0 0 14px; padding-bottom: 16px; }}
    .card h3 {{ margin: 0; font-size: 22px; }}
    .kicker {{ color: var(--brass); font-size: 12px; letter-spacing: 0.12em; margin: 0 0 4px; }}
    .meta {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin: 12px 0; }}
    .meta div {{ background: #f7f3ea; border-radius: 12px; padding: 10px 12px; font-size: 13px; line-height: 1.55; }}
    .meta b {{ display: block; color: var(--muted); font-weight: 600; font-size: 12px; margin-bottom: 4px; }}
    .cols {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
    .cols h4 {{ margin: 0 0 8px; font-size: 14px; }}
    .cols ul {{ margin: 0; padding-left: 18px; }}
    .cols li {{ margin: 0 0 8px; line-height: 1.55; }}
    .who {{
      display: inline-block; min-width: 36px; margin-right: 6px; color: var(--pine-2); font-size: 12px;
    }}
    .target {{ color: var(--clay); }}
    @media (max-width: 900px) {{
      h1 {{ font-size: 32px; }}
      .domains, .meta, .cols {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <p class="eyebrow">知全</p>
        <h1>意图树</h1>
      </div>
      <a class="back" href="/">返回对话</a>
    </header>
    <p class="lead">知全先判断这句话要办的事，再调用对应的技能和工具。下面是判断的地图：单域（保险）九个意图，产品口径为真实库 86 家保险公司、3,545 款产品。每条都写了它管什么、客户和顾问会怎么问，以及哪些近邻问题不该进来。</p>
    <section class="tree-board" aria-label="意图树">
      <div class="org-root">知全</div>
      <div class="org-stem"></div>
      <div class="domains">
        {domain_html}
      </div>
    </section>
    <h2 class="section-title">直接拒答</h2>
    <section class="refuse">
      <p>{escape(catalog.global_description)}</p>
      <ul>{refusals}</ul>
    </section>
    <h2 class="section-title">九个意图</h2>
    {cards}
  </div>
</body>
</html>
"""


def public_catalog(catalog: Catalog | None = None) -> dict:
    """Catalog JSON for the page. Omits the train/test split."""

    catalog = catalog or load_intent_catalog()
    return {
        "version": catalog.version,
        "global_out_of_scope": {
            "description": catalog.global_description,
            "examples": [_public_example(item) for item in catalog.global_examples],
        },
        "domains": _public_domains(catalog),
    }


def _public_domains(catalog: Catalog) -> list[dict]:
    domains: list[dict] = []
    for spec in catalog.intents:
        if not domains or domains[-1]["id"] != spec.domain:
            domains.append({"id": spec.domain, "name": spec.domain_name, "intents": []})
        domains[-1]["intents"].append(
            {
                "id": spec.id,
                "route": spec.route,
                "name": spec.name,
                "description": spec.description,
                "skills": spec.skills,
                "tools": spec.tools,
                "required_slots": spec.required_slots,
                "clarification_triggers": spec.clarification_triggers,
                "out_of_scope": spec.out_of_scope,
                "positive_examples": [_public_example(item) for item in spec.positives],
                "negative_examples": [_public_example(item) for item in spec.negatives],
            }
        )
    return domains


def _public_example(example: Example) -> dict:
    payload = {"id": example.id, "query": example.query}
    if example.voice:
        payload["voice"] = example.voice
    if example.target:
        payload["target"] = example.target
        payload["target_label"] = _target_label(example.target)
    if example.note:
        payload["note"] = example.note
    return payload


def _domain_column(domain_id: str, name: str, specs: list[IntentSpec]) -> str:
    links = "\n".join(_tree_link(spec) for spec in specs)
    return (
        f'<section class="domain"><h2>{escape(name)}</h2>'
        f'<p class="blurb">{escape(_DOMAIN_BLURB.get(domain_id, ""))}</p>{links}</section>'
    )


def _tree_link(spec: IntentSpec) -> str:
    skills = "、".join(item.get("name") or item.get("id", "") for item in spec.skills)
    tools = "、".join(spec.tools)
    return (
        f'<a class="intent-link" href="#{escape(spec.route)}">'
        f"<strong>{escape(spec.name)}</strong>"
        f"<span>技能 {escape(skills)} · 工具 {escape(tools)}</span></a>"
    )


def _intent_card(spec: IntentSpec) -> str:
    slots = "；".join(spec.required_slots) or "—"
    clarify = "；".join(spec.clarification_triggers) or "—"
    outside = "；".join(spec.out_of_scope) or "—"
    positives = "\n".join(_positive_li(item) for item in spec.positives)
    negatives = "\n".join(_negative_li(item) for item in spec.negatives)
    return f"""<article class="card" id="{escape(spec.route)}">
      <p class="kicker">{escape(spec.domain_name)} · {escape(spec.route)}</p>
      <h3>{escape(spec.name)}</h3>
      <p>{escape(spec.description)}</p>
      <div class="meta">
        <div><b>需要的信息</b>{escape(slots)}</div>
        <div><b>先追问</b>{escape(clarify)}</div>
        <div><b>不在范围内</b>{escape(outside)}</div>
      </div>
      <div class="cols">
        <div><h4>会这样问</h4><ul>{positives}</ul></div>
        <div><h4>不要判到这里</h4><ul>{negatives}</ul></div>
      </div>
    </article>"""


def _positive_li(example: Example) -> str:
    who = f'<span class="who">{escape(example.voice)}</span>' if example.voice else ""
    return f"<li>{who}{escape(example.query)}</li>"


def _negative_li(example: Example) -> str:
    return (
        f"<li>{escape(example.query)}"
        f'<div class="target">应去：{escape(_target_label(example.target))}</div></li>'
    )


def _node(domain: str, intent: str) -> str:
    return f"{domain}_{intent}"


def escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def main() -> None:
    from .paths import repo_root

    path = repo_root() / "docs" / "intent_tree.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_markdown(), encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
