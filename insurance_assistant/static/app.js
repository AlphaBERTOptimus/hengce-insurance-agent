const DOMAIN_EXAMPLES = {
  auto: [
    { title: "跨领域", items: ["帮我找近一年收益超过8%的股票基金，再说说银行理财的风险等级怎么配", "年缴保费低于5000的重疾险，以及规模超过50亿的债券基金"] },
    { title: "保险", items: ["帮我找年缴保费低于5000的重疾险，再说说怎么买", "这个怎么样？"] },
    { title: "基金", items: ["最大回撤低于5%的债券基金", "公募基金是不是都有冷静期？"] },
    { title: "理财", items: ["风险等级R2及以下、期限不超过180天的理财", "资管新规之后理财还能不能保本？"] },
  ],
  insurance: [
    { title: "产品洞见", items: ["澄安守护终身重疾险的等待期、免责和亮点是什么？", "样本库里的意外险，保额和保费大概是什么水平？"] },
    { title: "产品筛选", items: ["30岁能买、含豁免、保额不低于30万的终身重疾", "保费最低的三款意外险"] },
    { title: "业务流程", items: ["健康告知没填清楚会怎样？", "卖年金险时哪些话不能说？"] },
    { title: "多意图", items: ["帮我找年缴保费低于5000的重疾险，再说说怎么买"] },
    { title: "含糊，先追问", items: ["这个怎么样？"] },
  ],
  fund: [
    { title: "产品洞见", items: ["澄安沪深300指数（演示）的回撤和夏普是多少？", "样本库里的债券基金近一年收益大概什么水平？"] },
    { title: "产品筛选", items: ["近一年收益超过10%的股票基金", "最大回撤低于5%的债券基金", "夏普高于1的基金有哪些？"] },
    { title: "业务流程", items: ["买基金前的风险评估要看什么？", "能不能对客户说这只基金保本？"] },
    { title: "多意图", items: ["帮我找回撤低于3%的债基，再说说申购怎么确认"] },
    { title: "含糊，先追问", items: ["债券基金怎么样"] },
  ],
  wealth: [
    { title: "产品洞见", items: ["澜桥安享90天（演示）的业绩比较基准是多少？", "样本库里的R2理财业绩比较基准大概什么水平？"] },
    { title: "产品筛选", items: ["风险等级R2及以下、期限不超过180天的理财", "业绩比较基准高于3%的封闭式理财"] },
    { title: "业务流程", items: ["资管新规之后理财还能不能保本？", "卖理财什么时候要做双录？"] },
    { title: "多意图", items: ["帮我找R2、期限90天以内的理财，再说说要不要双录"] },
    { title: "含糊，先追问", items: ["这个理财怎么样"] },
  ],
};

const ARG_LABEL = {
  categories: "险种",
  insurer: "公司",
  min_annual_premium: "年缴下限（元）",
  max_annual_premium: "年缴上限（元）",
  include_single_pay: "包含趸交",
  min_coverage_wan: "保额下限（万）",
  max_coverage_wan: "保额上限（万）",
  age: "投保年龄",
  max_waiting_days: "等待期上限（天）",
  waiver: "豁免",
  coverage_period: "保障期限",
  exclude_coverage_periods: "排除期限",
  keyword: "关键词",
  sort_by: "排序字段",
  sort_order: "方向",
  limit: "条数",
  mode: "模式",
  product_names: "产品",
  category: "险种",
  aspect: "对比重点",
  query: "检索词",
  top_k: "段落数",
};

const thread = document.querySelector("#thread");
const form = document.querySelector("#composer");
const input = document.querySelector("#input");
const send = document.querySelector("#send");
const inspector = document.querySelector("#inspector");
const statusEl = document.querySelector("#status");
let sessionId = sessionStorage.getItem("hengce-session") || "";
let domain = sessionStorage.getItem("hengce-domain") || "auto";
let busy = false;

const domainBar = document.querySelector("#domains");
domainBar.innerHTML = [
  ["auto", "自动"],
  ["insurance", "保险"],
  ["fund", "基金"],
  ["wealth", "理财"],
]
  .map(([id, name]) => `<button type="button" data-domain="${id}" class="${id === domain ? "active" : ""}">${name}</button>`)
  .join("");
domainBar.addEventListener("click", (event) => {
  const button = event.target.closest("[data-domain]");
  if (!button) return;
  domain = button.dataset.domain;
  sessionStorage.setItem("hengce-domain", domain);
  for (const item of domainBar.querySelectorAll("button")) item.classList.toggle("active", item.dataset.domain === domain);
  renderExamples();
});

function renderExamples() {
  const groups = DOMAIN_EXAMPLES[domain] || DOMAIN_EXAMPLES.auto;
  const placeholders = {
    auto: "例如：年缴保费低于 5000 的重疾险，以及规模超过 50 亿的债券基金",
    insurance: "例如：帮我找年缴保费低于 5000 的重疾险，再说说怎么买",
    fund: "例如：最大回撤低于 5% 的债券基金",
    wealth: "例如：风险等级 R2 及以下、期限不超过 180 天的理财",
  };
  input.placeholder = placeholders[domain] || placeholders.auto;
  document.querySelector("#examples").innerHTML = groups
    .map(
      (group) => `
    <section class="group">
      <p>${group.title}</p>
      ${group.items.map((item) => `<button type="button" class="example" data-ask="${escapeHtml(item)}">${escapeHtml(item)}</button>`).join("")}
    </section>`,
    )
    .join("");
}
renderExamples();

document.body.addEventListener("click", (event) => {
  const button = event.target.closest("[data-ask]");
  if (!button) return;
  const text = button.dataset.ask;
  if (button.classList.contains("ask")) {
    submit(`展开讲讲${text}的保障、免责和保费口径`);
    return;
  }
  submit(text);
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  submit(input.value);
});

input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    submit(input.value);
  }
});

document.querySelector("#sample-family").addEventListener("click", async () => {
  if (busy) return;
  busy = true;
  appendUser("用示例家庭做家庭保障规划");
  const pending = appendPending();
  try {
    const response = await fetch("/api/plan/example", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId || null }),
    });
    const payload = await response.json();
    sessionId = payload.session_id;
    sessionStorage.setItem("hengce-session", sessionId);
    pending.remove();
    appendAssistant(payload);
    renderInspector(payload);
  } finally {
    busy = false;
  }
});

document.querySelector("#reset").addEventListener("click", async () => {
  const response = await fetch("/api/session/reset", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId }),
  });
  const payload = await response.json();
  sessionId = payload.session_id;
  sessionStorage.setItem("hengce-session", sessionId);
  thread.innerHTML = "";
  renderEmpty();
  renderInspector(null);
});

loadMeta();
renderEmpty();
renderInspector(null);

async function loadMeta() {
  try {
    const payload = await (await fetch("/api/meta")).json();
    const model = payload.llm ? `模型 ${payload.model}` : "未配置模型，当前是规则路由";
    const domains = payload.by_domain || {};
    const bits = ["insurance", "fund", "wealth"]
      .filter((key) => domains[key])
      .map((key) => `${{ insurance: "保险", fund: "基金", wealth: "理财" }[key]} ${Math.round(domains[key].accuracy * 1000) / 10}%`);
    statusEl.textContent = `${model} · 规则基线 ${bits.join(" / ")}`;
  } catch (error) {
    statusEl.textContent = "演示库暂时没有读到。";
  }
}

function renderEmpty() {
  if (thread.childElementCount) return;
  thread.innerHTML = `
    <div class="bubble assistant">
      <div class="body">
        <p>把客户的一句话交给意图路由。可以点名一款演示产品，按保费、年龄、豁免筛选，也可以问投保和合规。</p>
        <p>一句话里可以同时问两件事。说不清的问题，我会先追问，而不是直接推荐。</p>
      </div>
    </div>`;
}

async function submit(raw) {
  const message = (raw || "").trim();
  if (!message || busy) return;
  busy = true;
  send.disabled = true;
  input.value = "";
  if (thread.querySelector(".bubble.assistant .body p")?.textContent.startsWith("把客户的一句话")) {
    thread.innerHTML = "";
  }
  appendUser(message);
  const pending = appendPending();
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, session_id: sessionId || null, domain }),
    });
    if (!response.ok) throw new Error("服务没有返回结果");
    const payload = await response.json();
    sessionId = payload.session_id;
    sessionStorage.setItem("hengce-session", sessionId);
    pending.remove();
    appendAssistant(payload);
    renderInspector(payload);
  } catch (error) {
    pending.remove();
    appendAssistant({
      answer: "这次没有答上来。请再发一次，或看服务是否仍在运行。",
      intents: [],
      needs_clarification: false,
      products: [],
      passages: [],
      tool_calls: [],
      rationale: error.message,
      router: "rule",
      elapsed_ms: 0,
    });
  } finally {
    busy = false;
    send.disabled = false;
    input.focus();
  }
}

function appendUser(text) {
  const node = document.createElement("article");
  node.className = "bubble user";
  node.innerHTML = `<div class="body"><p>${escapeHtml(text)}</p></div>`;
  thread.appendChild(node);
  node.scrollIntoView({ block: "end" });
}

function appendPending() {
  const node = document.createElement("article");
  node.className = "bubble assistant";
  node.innerHTML = `<div class="body"><p class="pending">正在识别意图，并查询演示库…</p></div>`;
  thread.appendChild(node);
  return node;
}

function appendAssistant(payload) {
  const node = document.createElement("article");
  node.className = "bubble assistant";
  const routeChips = payload.needs_clarification
    ? [`<span class="chip clarify">待澄清</span>`]
    : (payload.routes && payload.routes.length ? payload.routes : (payload.intents || []).map((item) => ({ domain_name: "", intent_name: item.name, intent: item.id })))
        .map((item) => `<span class="chip domain">${escapeHtml(item.domain_name || "")}</span><span class="chip ${chipClass(item.intent)}">${escapeHtml(item.intent_name)}</span>`);
  const chips = Array.isArray(routeChips) ? routeChips.join("") : routeChips;
  node.innerHTML = `
    <div class="chips">${chips}</div>
    <div class="body">
      ${renderFamily(payload.family_plan)}
      ${renderCards(payload.products || [])}
      ${renderCites(payload.passages || [])}
      ${renderMarkdown(payload.answer || "")}
    </div>`;
  thread.appendChild(node);
  node.scrollIntoView({ block: "end" });
}

function renderInspector(payload) {
  if (!payload) {
    inspector.innerHTML = `
      <h2>本轮路由</h2>
      <p class="empty">发送问题后，这里会显示意图、工具参数和知识库出处。筛选条件来自结构化参数，不是模型凭空列举。</p>`;
    return;
  }
  const router = {
    llm: "模型路由",
    rule: "规则路由",
    fallback: "模型不可用，已回退",
  }[payload.router] || payload.router;
  const confidence =
    payload.confidence == null ? "—" : `${Math.round(payload.confidence * 100)}%`;
  inspector.innerHTML = `
    <h2>本轮路由</h2>
    <section class="kv">
      <dt>方式</dt><dd>${escapeHtml(router)}</dd>
      <dt>置信度</dt><dd>${confidence}</dd>
      <dt>用时</dt><dd>${payload.elapsed_ms || 0} ms</dd>
    </section>
    <p class="rationale">${escapeHtml(payload.rationale || "")}</p>
    <section>
      <h2>工具调用</h2>
      ${renderTools(payload.tool_calls || [])}
    </section>`;
}

function renderTools(tools) {
  if (!tools.length) return `<p class="empty">这一轮没有调用工具。</p>`;
  return tools
    .map((tool) => {
      const args = Object.entries(tool.arguments || {})
        .map(([key, value]) => `${ARG_LABEL[key] || key}：${formatArg(key, value)}`)
        .join("\n");
      return `<p class="tool-name">${escapeHtml(tool.title)} ${tool.ok ? "" : "· 未成功"}</p><pre class="args">${escapeHtml(args || "无参数")}</pre>`;
    })
    .join("");
}

function renderFamily(plan) {
  if (!plan || !plan.complete) return "";
  const rows = (plan.kept || [])
    .map(
      (item) =>
        `<li>${escapeHtml(item.role)} · ${escapeHtml(item.name)} · 示例年缴 ${item.premium} 元</li>`,
    )
    .join("");
  return `<div class="cite"><b>规则引擎 · 草稿报告</b><br />年度保费预算 ${plan.premium_budget} 元，示例年缴合计 ${plan.spent} 元。<ul>${rows}</ul><a href="${plan.pdf_url}">下载 PDF</a><p class="basis">示例费率，非真实报价。草稿不得发给客户。</p></div>`;
}

function renderCards(products) {
  if (!products.length) return "";
  return `<div class="cards">${products
    .map((product) => {
      if (product.domain === "fund") return fundCard(product);
      if (product.domain === "wealth") return wealthCard(product);
      return insuranceCard(product);
    })
    .join("")}</div>`;
}

function insuranceCard(product) {
  return `
      <article class="card">
        <div class="card-top"><span class="cat">${escapeHtml(product.category)}</span><span class="sample">样本</span></div>
        <h3>${escapeHtml(product.name)}</h3>
        <p class="insurer">${escapeHtml(product.insurer)}</p>
        <dl class="facts">
          <div><dt>演示价格</dt><dd>${money(product.annual_premium)} 元${product.premium_mode === "single" ? " · 趸交" : ""}</dd></div>
          <div><dt>保额</dt><dd>${product.coverage_amount_wan == null ? "按演示领取" : `${product.coverage_amount_wan} 万`}</dd></div>
          <div><dt>保障</dt><dd>${escapeHtml(product.coverage_period)} · ${escapeHtml(product.pay_period)}</dd></div>
          <div><dt>等待期</dt><dd>${product.waiting_days} 天 · ${product.waiver ? "含豁免" : "不含豁免"}</dd></div>
          <div><dt>投保年龄</dt><dd>${product.min_issue_age}–${product.max_issue_age} 岁</dd></div>
        </dl>
        <p class="basis">${escapeHtml(product.premium_basis || "")}</p>
        <button class="ask" type="button" data-ask="${escapeHtml(product.name)}">看这款详情</button>
      </article>`;
}

function fundCard(product) {
  return `
      <article class="card">
        <div class="card-top"><span class="cat">${escapeHtml(product.fund_type)} · ${escapeHtml(product.risk_level)}</span><span class="sample">样本</span></div>
        <h3>${escapeHtml(product.name)}</h3>
        <p class="insurer">${escapeHtml(product.company || product.insurer)}</p>
        <dl class="facts">
          <div><dt>近一年</dt><dd>${product.return_1y}%</dd></div>
          <div><dt>近三年</dt><dd>${product.return_3y}%</dd></div>
          <div><dt>最大回撤</dt><dd>${product.max_drawdown}%</dd></div>
          <div><dt>夏普</dt><dd>${product.sharpe}</dd></div>
          <div><dt>管理费</dt><dd>${product.management_fee}%</dd></div>
          <div><dt>规模</dt><dd>${product.size_yi} 亿 · 任职 ${product.manager_tenure_years} 年</dd></div>
        </dl>
        <p class="basis">${escapeHtml(product.premium_basis || "")}</p>
      </article>`;
}

function wealthCard(product) {
  return `
      <article class="card">
        <div class="card-top"><span class="cat">${escapeHtml(product.risk_grade)} · ${escapeHtml(product.open_type)}</span><span class="sample">样本</span></div>
        <h3>${escapeHtml(product.name)}</h3>
        <p class="insurer">${escapeHtml(product.issuer || product.insurer)}</p>
        <dl class="facts">
          <div><dt>期限</dt><dd>${product.term_days} 天</dd></div>
          <div><dt>业绩比较基准</dt><dd>${product.benchmark_low}%–${product.benchmark_high}%</dd></div>
          <div><dt>起投</dt><dd>${money(product.min_amount)} 元</dd></div>
          <div><dt>类型</dt><dd>${escapeHtml(product.product_type || "")}</dd></div>
        </dl>
        <p class="basis">${escapeHtml(product.premium_basis || "业绩比较基准不是承诺收益")}</p>
      </article>`;
}

function renderCites(passages) {
  if (!passages.length) return "";
  return passages
    .slice(0, 3)
    .map(
      (item) =>
        `<div class="cite"><b>来源：${escapeHtml(item.doc)} · ${escapeHtml(item.title)}</b><br />${escapeHtml(item.excerpt || "")}</div>`,
    )
    .join("");
}

function renderMarkdown(text) {
  return escapeHtml(text)
    .split(/\n{2,}/)
    .map((block) => {
      const lines = block.split("\n").map((line) => line.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>"));
      if (lines.every((line) => line.startsWith("- "))) {
        return `<p>${lines.map((line) => line.slice(2)).join("<br />")}</p>`;
      }
      return `<p>${lines.join("<br />")}</p>`;
    })
    .join("");
}

function formatArg(key, value) {
  if (key === "waiver") return value ? "含豁免" : "不含豁免";
  if (key === "sort_order") return value === "desc" ? "从高到低" : "从低到高";
  if (key === "sort_by") return { annual_premium: "年缴保费", coverage_amount: "保额", waiting_days: "等待期" }[value] || value;
  if (Array.isArray(value)) return value.join("、");
  return String(value);
}

function chipClass(id) {
  if (id === "product_screen") return "screen";
  if (id === "sales_process") return "process";
  return "insight";
}

function money(value) {
  return Number(value || 0).toLocaleString("zh-CN");
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[char]));
}
