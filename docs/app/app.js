const DOMAIN_EXAMPLES = {
  auto: [
    { title: "家庭缺口", items: ["帮我做下家庭保险缺口计算，我38岁，年收入30万，家庭年收入50万，孩子10岁，房贷100万，我已经买了百万医疗险，还需要买什么？"] },
    { title: "跨领域", items: ["帮我找近一年收益超过8%的股票基金，再说说银行理财的风险等级怎么配", "年缴保费低于5000的重疾险，以及规模超过50亿的债券基金"] },
    { title: "保险", items: ["帮我找年缴保费低于5000的重疾险，再说说怎么买", "这个怎么样？"] },
    { title: "基金", items: ["最大回撤低于5%的债券基金", "公募基金是不是都有冷静期？"] },
    { title: "理财", items: ["风险等级R2及以下、期限不超过180天的理财", "资管新规之后理财还能不能保本？"] },
  ],
  insurance: [
    { title: "家庭缺口", items: ["帮我做下家庭保险缺口计算，我38岁，年收入30万，家庭年收入50万，孩子10岁，房贷100万，我已经买了百万医疗险，还需要买什么？"] },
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
function storeGet(name, fallback) {
  const next = "zhiquan-" + name;
  const prev = "hengce-" + name;
  try {
    const current = sessionStorage.getItem(next);
    if (current) return current;
    const older = sessionStorage.getItem(prev);
    if (older) {
      sessionStorage.setItem(next, older);
      sessionStorage.removeItem(prev);
      return older;
    }
  } catch (err) { /* 这台浏览器不让记会话时，按本次默认值 */ }
  return fallback;
}
function storeSet(name, value) {
  try {
    sessionStorage.setItem("zhiquan-" + name, value);
    sessionStorage.removeItem("hengce-" + name);
  } catch (err) { /* 记不住时不影响这一次操作 */ }
}
let sessionId = storeGet("session", "");
let domain = storeGet("domain", "auto");
let market = storeGet("market", "cn");
let currency = storeGet("currency", "HKD");
let busy = false;
let metaCache = null;

const CHROME = {
  cn: {
    brand: "保险 · 基金 · 理财",
    report: "评测报告",
    csv: "样本 CSV",
    sample: "示例家庭规划",
    claimsFlow: "示例理赔问答",
    claimsPitfall: "等待期示例",
    clause: "示例条款对比",
    underwrite: "示例核保初筛",
    reset: "新对话",
    kicker: "示例问题",
    note: "点一句就能看意图怎么落。多意图和含糊问题都在里面。",
    legends: ["产品洞见", "产品筛选", "业务流程", "先追问"],
    domains: { auto: "自动", insurance: "保险", fund: "基金", wealth: "理财" },
    send: "发送",
    fine: "虚构演示产品与演示知识库，不构成投保建议、收益承诺或法律意见。",
    empty: [
      "把客户的一句话交给意图路由。可以点名一款演示产品，按保费、年龄、豁免筛选，也可以问投保和合规。",
      "一句话里可以同时问两件事。说不清的问题，我会先追问，而不是直接推荐。",
    ],
    pending: "正在识别意图，并查询演示库…",
    sampleAsk: "用示例家庭做家庭保障规划",
    placeholders: {
      auto: "例如：年缴保费低于 5000 的重疾险，以及规模超过 50 亿的债券基金",
      insurance: "例如：帮我做下家庭保险缺口计算，我38岁，年收入30万，家庭年收入50万，孩子10岁，房贷100万，我已经买了百万医疗险，还需要买什么？",
      fund: "例如：最大回撤低于 5% 的债券基金",
      wealth: "例如：风险等级 R2 及以下、期限不超过 180 天的理财",
    },
  },
  hk: {
    brand: "保險 · 基金 · 理財",
    report: "評測報告",
    csv: "樣本 CSV",
    sample: "示例家庭規劃",
    claimsFlow: "示例理賠問答",
    claimsPitfall: "等候期示例",
    clause: "示例條款對比",
    underwrite: "示例核保初篩",
    reset: "新對話",
    kicker: "示例問題",
    note: "點「示例家庭規劃」即可跑通虛構跨境家庭。金額由規則引擎按 1 USD = 7.8 HKD 換算。",
    legends: ["產品洞見", "產品篩選", "業務流程", "先追問"],
    domains: { auto: "自動", insurance: "保險", fund: "基金", wealth: "理財" },
    send: "發送",
    fine: "虛構演示產品與演示知識庫，不構成要約、投資建議或收益承諾。",
    empty: [
      "這是給香港持牌保險經紀與獨立理財師的演示。點「示例家庭規劃」，即可看到虛構跨境家庭的保障缺口、產品卡和繁體草稿。",
      "港元與美元按示例匯率換算，不經大模型估算。多元貨幣儲蓄的現金價值只是假設演示。",
    ],
    pending: "正在按規則編排家庭保障規劃…",
    sampleAsk: "用示例家庭做家庭保障規劃",
    placeholders: {
      auto: "例如：為虛構跨境家庭做家庭保障規劃",
      insurance: "例如：為虛構跨境家庭做家庭保障規劃",
      fund: "例如：最大回撤低於 5% 的債券基金",
      wealth: "例如：風險等級 R2 及以下、期限不超過 180 天的理財",
    },
  },
};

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
  storeSet("domain", domain);
  for (const item of domainBar.querySelectorAll("button")) item.classList.toggle("active", item.dataset.domain === domain);
  renderExamples();
});

function applyChrome() {
  const copy = CHROME[market] || CHROME.cn;
  document.documentElement.lang = market === "hk" ? "zh-HK" : "zh-CN";
  document.querySelector("#brand-sub").textContent = copy.brand;
  document.querySelector(".top-actions a[href$='/report']").textContent = copy.report;
  document.querySelector(".top-actions a[href$='/api/catalog.csv']").textContent = copy.csv;
  document.querySelector("#sample-family").textContent = copy.sample;
  document.querySelector("#claims-flow").textContent = copy.claimsFlow;
  document.querySelector("#claims-pitfall").textContent = copy.claimsPitfall;
  document.querySelector("#clause-demo").textContent = copy.clause;
  document.querySelector("#underwrite-demo").textContent = copy.underwrite;
  document.querySelector("#reset").textContent = copy.reset;
  document.querySelector(".rail-kicker").textContent = copy.kicker;
  document.querySelector(".rail-note").textContent = copy.note;
  document.querySelectorAll(".legend dd").forEach((node, index) => {
    node.textContent = copy.legends[index] || node.textContent;
  });
  document.querySelectorAll("#domains button").forEach((button) => {
    button.textContent = copy.domains[button.dataset.domain] || button.textContent;
  });
  document.querySelector("#send").textContent = copy.send;
  document.querySelector(".fine").textContent = copy.fine;
  document.querySelector("#market-cn").classList.toggle("on", market === "cn");
  document.querySelector("#market-hk").classList.toggle("on", market === "hk");
  const currencyBar = document.querySelector("#currency-switch");
  const fx = document.querySelector("#fx-note");
  currencyBar.hidden = market !== "hk";
  fx.hidden = market !== "hk";
  currencyBar.querySelectorAll("button").forEach((button) => {
    button.classList.toggle("on", button.dataset.currency === currency);
  });
  paintStatus();
}

function renderExamples() {
  const groups = market === "hk"
    ? [{ title: "香港示範", items: ["用示例家庭做家庭保障規劃", "並排比較危疾保險", "並排比較多元貨幣儲蓄"] }]
    : DOMAIN_EXAMPLES[domain] || DOMAIN_EXAMPLES.auto;
  const placeholders = (CHROME[market] || CHROME.cn).placeholders;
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
applyChrome();
renderExamples();

document.querySelector("#market-cn").addEventListener("click", () => setMarket("cn"));
document.querySelector("#market-hk").addEventListener("click", () => setMarket("hk"));
document.querySelector("#currency-switch").addEventListener("click", (event) => {
  const button = event.target.closest("[data-currency]");
  if (!button || market !== "hk") return;
  setCurrency(button.dataset.currency);
});

function setMarket(next) {
  if (next === market) return;
  market = next;
  if (market === "cn") currency = "HKD";
  storeSet("market", market);
  storeSet("currency", currency);
  thread.innerHTML = "";
  document.querySelector(".shell").classList.remove("showing-plan");
  applyChrome();
  renderExamples();
  renderEmpty();
  renderInspector(null);
}

async function setCurrency(next) {
  currency = next;
  storeSet("currency", currency);
  applyChrome();
  const board = document.querySelector(".plan-board");
  const planId = board?.querySelector(".confirm-plan")?.dataset.plan;
  if (!planId) return;
  try {
    const response = await fetch(`/api/plan/${planId}/display`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ currency }),
    });
    const payload = await readJsonBody(response);
    if (!response.ok || payload.ok === false) {
      appendRequestError(new Error(payload.error || ""), currencyFailureText());
      return;
    }
    if (!payload.family_plan) return;
    const fresh = document.createElement("section");
    fresh.className = "plan-board";
    fresh.innerHTML = renderPlanBoard(payload);
    board.replaceWith(fresh);
    bindPlanBoard(fresh, payload.family_plan);
  } catch (error) {
    appendRequestError(error, currencyFailureText());
  }
}

async function showCompare(id) {
  if (!document.getElementById(id)) {
    document.querySelector("#sample-family").click();
    for (let attempt = 0; attempt < 25 && !document.getElementById(id); attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 200));
    }
  }
  document.getElementById(id)?.scrollIntoView({ block: "start" });
}

document.body.addEventListener("click", async (event) => {
  if (event.target.id === "pref-clear") {
    await fetch("/api/preferences/clear", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_id: sessionId }) });
    renderInspector(null);
    return;
  }
  const button = event.target.closest("[data-ask]");
  if (!button) return;
  const text = button.dataset.ask;
  if (market === "hk" && (text.includes("示例家庭") || text.includes("家庭保障規劃"))) {
    document.querySelector("#sample-family").click();
    return;
  }
  if (market === "hk" && (text.includes("危疾") || text.includes("多元貨幣"))) {
    showCompare(text.includes("危疾") ? "compare-ci" : "compare-savings");
    return;
  }
  if (button.classList.contains("ask")) {
    submit(`展开讲讲${text}的保障、免责和保费口径`);
    return;
  }
  submit(text);
});

const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SR) {
  const mic = document.createElement("button");
  mic.type = "button"; mic.id = "mic";
  mic.textContent = "🎤"; mic.title = "语音输入（点一下开始，再点结束）";
  mic.style.cssText = "border:1px solid var(--brass);background:transparent;border-radius:8px;padding:4px 10px;cursor:pointer;";
  form.appendChild(mic);
  let listening = false;
  let recog = null;
  mic.addEventListener("click", () => {
    if (listening) { recog && recog.stop(); return; }
    recog = new SR();
    recog.lang = market === "hk" ? "zh-TW" : "zh-CN";
    recog.interimResults = false;
    recog.onresult = (e) => { input.value += e.results[0][0].transcript; input.focus(); };
    recog.onend = () => { listening = false; mic.textContent = "🎤"; };
    recog.onerror = recog.onend;
    listening = true; mic.textContent = "⏺";
    try { recog.start(); } catch (_) { listening = false; }
  });
}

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

const CLAIMS_ASK = {
  cn: {
    flow: "重疾、百万医疗、意外和定寿的理赔流程怎么走？住院理赔、重疾确诊、意外门急诊和身故理赔分别要准备哪些材料？",
    pitfall: "等待期内确诊或既往症怎么处理？免赔额和医保报销顺序怎么算？理赔时效和异议申诉流程是什么？",
  },
  hk: {
    flow: "香港高端醫療、自願醫保和危疾的理賠流程如何走？住院預批（Pre-authorization）與直付要注意什麼？理賠單據清單有哪些？",
    pitfall: "等候期及已有病症（Pre-existing condition）的常見界線是什麼？索償時限怎麼算？",
  },
};

document.querySelector("#claims-flow").addEventListener("click", () => {
  submit((CLAIMS_ASK[market] || CLAIMS_ASK.cn).flow);
});
document.querySelector("#claims-pitfall").addEventListener("click", () => {
  submit((CLAIMS_ASK[market] || CLAIMS_ASK.cn).pitfall);
});

const CLAUSE_ASK = {
  cn: "示例条款对比：请把澄安守护终身重疾险、锦川多次赔终身重疾险和望舒优选定期重疾险做条款横向对比。",
  hk: "示例條款對比：請把青洲危疾保（演示）、石澳危疾計劃（演示）和維港多重危疾（演示）做條款橫向對比。",
};
const UNDERWRITE_ASK = {
  cn: "示例核保初筛：甲状腺结节 TI-RADS 3级、乳腺结节、轻度脂肪肝。旧保单体检：已有重疾30万，没有定期寿险，也没有百万医疗。",
  hk: "示例核保初篩：甲狀腺結節 TI-RADS 3級、輕度脂肪肝、原發性高血壓1級。舊保單體檢：已有危疾，沒有定期人壽，也沒有高端醫療。",
};
document.querySelector("#clause-demo").addEventListener("click", () => {
  submit(CLAUSE_ASK[market] || CLAUSE_ASK.cn);
});
document.querySelector("#underwrite-demo").addEventListener("click", () => {
  submit(UNDERWRITE_ASK[market] || UNDERWRITE_ASK.cn);
});

document.querySelector("#sample-family").addEventListener("click", async () => {
  if (busy) return;
  busy = true;
  appendUser((CHROME[market] || CHROME.cn).sampleAsk);
  const pending = appendPending();
  try {
    const response = await fetch("/api/plan/example", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: sessionId || null,
        market,
        currency: market === "hk" ? currency : "CNY",
      }),
    });
    const payload = await readJsonBody(response);
    if (!response.ok || payload.ok === false) {
      throw new Error(payload.error || planFailureText());
    }
    sessionId = payload.session_id;
    storeSet("session", sessionId);
    clearPendingTimers(pending);
    pending.remove();
    appendAssistant(payload);
    renderInspector(payload);
  } catch (error) {
    clearPendingTimers(pending);
    pending.remove();
    appendRequestError(error, planFailureText());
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
  storeSet("session", sessionId);
  thread.innerHTML = "";
  document.querySelector(".shell").classList.remove("showing-plan");
  renderEmpty();
  renderInspector(null);
});

loadMeta();
renderEmpty();
renderInspector(null);

async function loadMeta() {
  try {
    metaCache = await (await fetch("/api/meta")).json();
    paintStatus();
  } catch (error) {
    statusEl.textContent = market === "hk" ? "演示庫暫時沒有讀到。" : "演示库暂时没有读到。";
  }
}

function paintStatus() {
  if (!metaCache) return;
  const names = (CHROME[market] || CHROME.cn).domains;
  const model = metaCache.llm
    ? `${market === "hk" ? "模型" : "模型"} ${metaCache.model}`
    : market === "hk"
      ? "未配置模型，目前是規則路由"
      : "未配置模型，当前是规则路由";
  const domains = metaCache.by_domain || {};
  const bits = ["insurance", "fund", "wealth"]
    .filter((key) => domains[key])
    .map((key) => `${names[key]} ${Math.round(domains[key].accuracy * 1000) / 10}%`);
  const baseline = market === "hk" ? "規則基線" : "规则基线";
  statusEl.textContent = `${model} · ${baseline} ${bits.join(" / ")}`;
}

function renderEmpty() {
  if (thread.childElementCount) return;
  const lines = (CHROME[market] || CHROME.cn).empty;
  thread.innerHTML = `
    <div class="bubble assistant" data-empty="1">
      <div class="body">
        ${lines.map((line) => `<p>${escapeHtml(line)}</p>`).join("")}
      </div>
    </div>`;
}

async function submit(raw) {
  const message = (raw || "").trim();
  if (!message || busy) return;
  busy = true;
  send.disabled = true;
  input.value = "";
  if (thread.querySelector("[data-empty]")) {
    thread.innerHTML = "";
  }
  appendUser(message);
  const pending = appendPending();
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
      message,
      session_id: sessionId || null,
      domain,
      market,
      currency: market === "hk" ? currency : "CNY",
    }),
    });
    const payload = await readJsonBody(response);
    if (!response.ok || payload.ok === false) {
      throw new Error(payload.error || chatFailureText());
    }
    sessionId = payload.session_id;
    storeSet("session", sessionId);
    clearPendingTimers(pending);
    pending.remove();
    appendAssistant(payload);
    renderInspector(payload);
  } catch (error) {
    clearPendingTimers(pending);
    pending.remove();
    appendRequestError(error, chatFailureText());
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
  node.className = "bubble assistant pending-bubble";
  node.innerHTML = `
    <div class="body">
      <div class="pending-stages">
        <span class="stage active">识别意图</span>
        <span class="stage">查询演示库</span>
        <span class="stage">组织回答</span>
      </div>
      <p class="pending"><span class="pending-dot"></span><span class="pending-text">${escapeHtml((CHROME[market] || CHROME.cn).pending)}</span> <span class="pending-timer"></span></p>
    </div>`;
  const stages = node.querySelectorAll(".stage");
  const textEl = node.querySelector(".pending-text");
  const timerEl = node.querySelector(".pending-timer");
  const stageTexts = [
    "正在识别意图…",
    "正在查询演示库…",
    "正在组织回答…",
  ];
  let stageIndex = 0;
  node._timer = setInterval(() => {
    stageIndex = Math.min(stageIndex + 1, stageTexts.length - 1);
    stages.forEach((el, i) => el.classList.toggle("active", i <= stageIndex));
    textEl.textContent = stageTexts[stageIndex];
  }, 6000);
  const started = Date.now();
  node._tick = setInterval(() => {
    const sec = Math.round((Date.now() - started) / 1000);
    timerEl.textContent = sec >= 1 ? `${sec}s` : "";
  }, 500);
  thread.appendChild(node);
  node.scrollIntoView({ block: "end" });
  return node;
}

function clearPendingTimers(node) {
  if (!node) return;
  if (node._timer) clearInterval(node._timer);
  if (node._tick) clearInterval(node._tick);
}

function chatFailureText() {
  return market === "hk"
    ? "這次沒有答上來。請再發一次，或看服務是否仍在運行。"
    : "这次没有答上来。请再发一次，或看服务是否仍在运行。";
}

function planFailureText() {
  return market === "hk"
    ? "這次沒有生成家庭規劃。請再試一次，或確認服務仍在運行。"
    : "这次没有生成家庭规划。请再试一次，或确认服务仍在运行。";
}

function currencyFailureText() {
  return market === "hk" ? "沒有換成這個幣種。" : "没有换成这个币种。";
}

async function readJsonBody(response) {
  const text = await response.text();
  if (!text) return {};
  try {
    return JSON.parse(text);
  } catch (error) {
    return {};
  }
}

function readableError(error, fallback) {
  const message = error && error.message ? String(error.message).trim() : "";
  if (!message || message === "Failed to fetch" || /NetworkError|Load failed/i.test(message)) {
    return fallback;
  }
  return message;
}

function appendRequestError(error, fallback) {
  const node = document.createElement("article");
  node.className = "bubble assistant";
  node.innerHTML = `<div class="body"><p class="request-error">${escapeHtml(readableError(error, fallback))}</p></div>`;
  thread.appendChild(node);
  node.scrollIntoView({ block: "end" });
}

const FOLLOWUPS = {
  cn: {
    product_insight: ["按保费帮我筛一下同类", "这款怎么买？", "和库里的热门款对比一下"],
    product_screen: ["第一款和第二款对比一下", "怎么买第一款？", "再便宜一点的还有吗"],
    sales_process: ["健康告知要注意什么？", "犹豫期内能退吗？", "理赔要准备什么材料？"],
    claims_qa: ["报案时限是多少？", "理赔材料要哪些？", "既往症怎么算？"],
    clause_compare: ["哪款等待期最短？", "帮我把保费从低到高排"],
    underwriting_screen: ["甲状腺结节会标体吗？", "帮我做一次旧保单体检"],
    family_plan: [],
    _clarify: ["我想看重疾险", "年缴预算 5000 左右", "买基金要注意什么？"],
  },
  hk: {
    product_insight: ["呢款的等候期同不保事項？", "幫我篩選下同類", "點買呢款？"],
    product_screen: ["第一款同第二款有咩分別？", "點買第一款？"],
    sales_process: ["如實告知要注意咩？", "冷靜期內退到嗎？"],
    claims_qa: ["索償時限係幾耐？", "要準備咩單據？"],
    clause_compare: ["邊款等候期最短？"],
    underwriting_screen: ["甲狀腺結節會否標準承保？"],
    family_plan: [],
    _clarify: ["我想睇危疾保險", "預算大概五千", "點買醫療保險？"],
  },
};

function followupChips(payload) {
  const table = FOLLOWUPS[market] || FOLLOWUPS.cn;
  let items = [];
  if (payload.needs_clarification) {
    items = table._clarify || [];
  } else {
    const ids = new Set(
      (payload.routes || []).map((item) => item.intent)
        .concat((payload.intents || []).map((item) => item.id))
    );
    for (const intent of ids) items = items.concat(table[intent] || []);
  }
  if (!items.length) return "";
  return `
    <div class="chips followups">
      ${items.slice(0, 3).map((text) => `<button type="button" class="chip followup" data-ask="${escapeHtml(text)}">${escapeHtml(text)}</button>`).join("")}
    </div>`;
}

function appendAssistant(payload) {
  if (payload.clause_compare) {
    const board = document.createElement("section");
    board.className = "claims-board";
    board.innerHTML = renderClause(payload.clause_compare) + followupChips(payload);
    thread.appendChild(board);
    board.scrollIntoView({ block: "start" });
    return;
  }
  if (payload.underwriting) {
    const board = document.createElement("section");
    board.className = "claims-board";
    board.innerHTML = renderUnderwriting(payload.underwriting);
    thread.appendChild(board);
    board.scrollIntoView({ block: "start" });
    return;
  }
  if (payload.claims) {
    const board = document.createElement("section");
    board.className = "claims-board";
    board.innerHTML = renderClaims(payload) + followupChips(payload);
    thread.appendChild(board);
    board.scrollIntoView({ block: "start" });
    return;
  }
  if (payload.family_plan && payload.family_plan.complete) {
    const board = document.createElement("section");
    board.className = "plan-board";
    board.innerHTML = renderPlanBoard(payload);
    thread.appendChild(board);
    document.querySelector(".shell").classList.add("showing-plan");
    bindPlanBoard(board, payload.family_plan);
    board.scrollIntoView({ block: "start" });
    return;
  }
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
    </div>
    ${followupChips(payload)}`;
  thread.appendChild(node);
  node.scrollIntoView({ block: "end" });
}

function renderClause(guide) {
  const head = (guide.columns || [])
    .map((column) => `<th><b>${escapeHtml(column.name)}</b><small>${escapeHtml(column.company)} · ${escapeHtml(column.category)}</small></th>`)
    .join("");
  const body = (guide.rows || [])
    .map((row) => {
      const cells = row.cells.map((cell) => `<td class="${row.diff ? "diff" : ""}">${escapeHtml(cell)}</td>`).join("");
      return `<tr class="${row.diff ? "diff" : ""}"><th>${escapeHtml(row.label)}</th>${cells}</tr>`;
    })
    .join("");
  return `
    <p class="claims-lead">${escapeHtml(guide.lead || "")}</p>
    <div class="compare-scroll">
      <table class="compare-table">
        <thead><tr><th></th>${head}</tr></thead>
        <tbody>${body}</tbody>
      </table>
    </div>`;
}

function renderUnderwriting(guide) {
  const findings = (guide.findings || [])
    .map((item) => {
      const badges = (item.outcomes || [])
        .map((badge) => `<span class="uw-badge${badge.likely ? " on" : ""}">${escapeHtml(badge.label)}</span>`)
        .join("");
      const notes = (item.outcomes || [])
        .filter((badge) => badge.likely)
        .map((badge) => `<li>${escapeHtml(badge.label)}：${escapeHtml(badge.note)}</li>`)
        .join("");
      return `<article class="doc-card">
        <h3>${escapeHtml(item.label)}</h3>
        <p class="uw-focus">${(item.focus || []).map((part) => escapeHtml(part)).join(" · ")}</p>
        <div class="uw-badges">${badges}</div>
        <ul>${notes}</ul>
        <p>${escapeHtml((guide.market === "hk" ? "待補資料：" : "待补资料：") + (item.reports || []).join("、"))}</p>
        <p>${escapeHtml((item.directions || []).join("；"))}</p>
      </article>`;
    })
    .join("");
  const policy = guide.policy
    ? `<article class="pitfall-card"><h3>${escapeHtml(guide.policy.title)}</h3><ul>${guide.policy.gaps
        .map((gap) => `<li>${escapeHtml(gap)}</li>`)
        .join("")}</ul><p>${escapeHtml(guide.policy.replace)}</p></article>`
    : "";
  return `
    <p class="claims-lead">${escapeHtml(guide.lead || "")}</p>
    <div class="doc-grid">${findings}</div>
    ${policy}
    <p class="claims-compliance">${escapeHtml(guide.compliance || "")}</p>`;
}

function renderClaims(payload) {
  const guide = payload.claims;
  const steps = (guide.steps || [])
    .map(
      (step, index) =>
        `<li class="step"><b>${index + 1}</b><span>${escapeHtml(step.title)}</span><p>${escapeHtml(step.detail)}</p></li>`,
    )
    .join("");
  const documents = (guide.documents || [])
    .map(
      (group) =>
        `<article class="doc-card"><h3>${escapeHtml(group.scene)}</h3><ul>${(group.items || [])
          .map((item) => `<li>${escapeHtml(item)}</li>`)
          .join("")}</ul></article>`,
    )
    .join("");
  const pitfalls = (guide.pitfalls || [])
    .map(
      (item) =>
        `<article class="pitfall-card"><h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.text)}</p></article>`,
    )
    .join("");
  const docTitle = guide.market === "hk" ? "必備單據" : "必备材料";
  const pitTitle = guide.market === "hk" ? "界線與注意點" : "高频踩坑与注意点";
  return `
    <p class="claims-lead">${escapeHtml(guide.lead || payload.answer || "")}</p>
    <ol class="steps">${steps}</ol>
    ${documents ? `<h2 class="board-title">${docTitle}</h2><div class="doc-grid">${documents}</div>` : ""}
    <h2 class="board-title">${pitTitle}</h2>
    <div class="pitfall-list">${pitfalls}</div>
    <p class="claims-compliance">${escapeHtml(guide.compliance || "")}</p>`;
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
    ${renderPreferences(payload.preferences)}
    <section>
      <h2>工具调用</h2>
      ${renderTools(payload.tool_calls || [])}
    </section>`;
}

function renderPreferences(prefs) {
  if (!prefs || !Object.keys(prefs).length) return "";
  const chips = Object.entries(prefs)
    .map(([k, v]) => `<span class="chip pref">${escapeHtml(k)}：${escapeHtml(v)}</span>`)
    .join("");
  return `<section class="prefs-box"><h2>已记住的偏好</h2><div class="chips">${chips}</div>
    <button class="pref-clear" type="button" id="pref-clear">清除记忆</button></section>`;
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

let activePlan = null;

function labelsFor(plan) {
  if (plan.market === "hk") {
    return {
      age: "歲",
      members: "家庭成員",
      income: "家庭年收入",
      debt: "負債 / 流動資產",
      budget: "保費預算 / 示例年繳",
      used: "已用",
      kinds: { term_life: "定期人壽", critical: "危疾保險", medical: "高端醫療", accident: "意外保障" },
      recommend: "建議保額",
      median: "三種口徑取中位數，再取整到 10 萬",
      bits: ["定期人壽", "危疾", "高端醫療", "意外"],
      products: "推薦產品",
      allMembers: "全部成員",
      allKinds: "全部險種",
      empty: "這個篩選下沒有納入預算的產品。",
      cover: "建議保額",
      premiumNote: "示例年繳 · 示例費率，非真實報價",
      more: "查看責任與備選",
      less: "收起",
      alt: "同險種備選（示例年繳較高）",
      noAlt: "沒有更貴的備選。",
      band: "費率檔",
      draft: "草稿報告",
      finalTitle: "正式底稿",
      pdf: "預覽 / 下載草稿 PDF",
      advisor: "持牌顧問姓名（演示）",
      confirm: "持牌顧問確認並生成正式版",
      needName: "請先填寫顧問姓名。演示不採集真實客戶。",
      confirmed: (name) => `${name} 已確認。正式版已去掉水印，金額沒有改。`,
      confirmedTitle: "正式底稿 · 水印已去除",
      compareCi: "危疾保險並排比較",
      compareSave: "多元貨幣儲蓄並排比較",
      compareNote: "並排數字由規則引擎生成。假設現金價值並非保證回報，亦非官方保單利益說明書。",
      addCompare: "加入比較",
    };
  }
  return {
    age: "岁",
    members: "家庭成员",
    income: "家庭年收入",
    debt: "负债 / 可变现",
    budget: "预算 / 示例年缴",
    used: "已用",
    kinds: { term_life: "定期寿险", critical: "重疾险", medical: "医疗险", accident: "意外险" },
    recommend: "建议保额",
    median: "三种口径取中位数，再取整到 10 万",
    bits: ["寿险", "重疾", "医疗", "意外"],
    products: "推荐产品",
    allMembers: "全部成员",
    allKinds: "全部险种",
    empty: "这个筛选下没有纳入预算的产品。",
    cover: "推荐保额",
    premiumNote: "示例年缴 · 示例费率，非真实报价",
    more: "查看责任与备选",
    less: "收起",
    alt: "同险种备选（示例年缴更高）",
    noAlt: "没有更贵的备选档。",
    band: "费率档",
    draft: "草稿报告 · 12 页",
    finalTitle: "正式底稿",
    pdf: "预览 / 下载草稿 PDF",
    advisor: "顾问姓名（演示）",
    confirm: "顾问确认并生成正式版",
    needName: "请先填写顾问姓名。演示不采集真实客户。",
    confirmed: (name) => `${name} 已确认。正式版已去掉水印，金额没有改。`,
    confirmedTitle: "正式底稿 · 水印已去除",
    compareCi: "",
    compareSave: "",
    compareNote: "",
    addCompare: "",
  };
}

function renderPlanBoard(payload) {
  const plan = payload.family_plan;
  activePlan = plan;
  const copy = labelsFor(plan);
  const ratio = plan.premium_budget ? Math.min(100, Math.round((plan.spent / plan.premium_budget) * 100)) : 0;
  const people = (plan.members || [])
    .map((member) => `<span>${escapeHtml(member.role)} ${member.age}${copy.age}</span>`)
    .join("");
  const debt = Number(plan.mortgage || 0) + Number(plan.other_debt || 0);
  const recommended = { term_life: 0, critical: 0, medical: 0, accident: 0 };
  for (const item of plan.recommended || []) {
    for (const key of Object.keys(recommended)) recommended[key] += Number(item[key] || 0);
  }
  const maxByKind = {};
  for (const kind of Object.keys(recommended)) {
    maxByKind[kind] = Math.max(...(plan.methods || []).map((method) => method[kind] || 0), recommended[kind], 1);
  }
  return `
    <p class="plan-lead">${escapeHtml(payload.answer || "")}</p>
    <div class="kpi-row">
      <article class="kpi"><span>${copy.members}</span><strong class="people">${people}</strong></article>
      <article class="kpi"><span>${copy.income}</span><strong>${wan(plan.household_income)}</strong></article>
      <article class="kpi"><span>${copy.debt}</span><strong>${wan(debt)} / ${wan(plan.liquid_assets)}</strong></article>
      <article class="kpi"><span>${copy.budget}</span><strong>${plan.market === "hk" ? `${premiumText(plan.premium_budget)} / ${premiumText(plan.spent)}` : `${money(plan.premium_budget)} / ${money(plan.spent)} 元`}</strong>
        <div class="meter" aria-label="${copy.used} ${ratio}%"><i style="width:${ratio}%"></i></div>
        <span>${copy.used} ${ratio}%</span>
      </article>
    </div>
    <div class="method-row">
      ${(plan.methods || []).map((method) => methodCard(method, maxByKind, false)).join("")}
      ${methodCard({ name: copy.recommend, ...recommended }, maxByKind, true)}
    </div>
    <div class="recommend-strip">
      ${(plan.recommended || []).map((item) => `<p><b>${escapeHtml(item.role)}</b> ${copy.bits[0]} ${wan(item.term_life)} · ${copy.bits[1]} ${wan(item.critical)} · ${copy.bits[2]} ${wan(item.medical)} · ${copy.bits[3]} ${wan(item.accident)}</p>`).join("")}
    </div>
    ${compareSection(plan, copy)}
    <h2 class="board-title">${copy.products}</h2>
    <div class="filters" data-filter-group="role">
      ${filterButton("role", "all", copy.allMembers, true)}
      ${(plan.members || []).map((member) => filterButton("role", member.role, member.role, false)).join("")}
    </div>
    <div class="filters" data-filter-group="category">
      ${filterButton("category", "all", copy.allKinds, true)}
      ${(plan.categories || ["定期寿险", "重疾险", "医疗险", "意外险"]).map((name) => filterButton("category", name, name, false)).join("")}
    </div>
    <p class="grid-empty" hidden>${copy.empty}</p>
    <div class="product-grid">
      ${[...(plan.kept || []), ...(plan.savings || [])].map((item) => productTile(item)).join("")}
    </div>
    <article class="action-card">
      <div>
        <h3>${plan.draft ? copy.draft : copy.finalTitle}</h3>
        <div class="notices">
          ${(plan.notices || ["草稿不得发给客户", "若需替换已有保单，请勿先退保"]).map((line, index) => `<p class="notice${index === 2 ? " wide" : ""}">${escapeHtml(line)}</p>`).join("")}
        </div>
      </div>
      <div class="action-buttons">
        <a class="pdf-link" href="${plan.pdf_url}" target="_blank" rel="noopener">${copy.pdf}</a>
        <label class="sr" for="advisor-${plan.id}">${copy.advisor}</label>
        <input id="advisor-${plan.id}" class="advisor-name" placeholder="${copy.advisor}" />
        <button type="button" class="confirm-plan" data-plan="${plan.id}">${copy.confirm}</button>
        <p class="confirm-status"></p>
      </div>
    </article>`;
}

function compareSection(plan, copy) {
  if (plan.market !== "hk") return "";
  const critical = (plan.comparisons && plan.comparisons.critical) || [];
  const savings = (plan.comparisons && plan.comparisons.savings) || [];
  return `
    <section class="compare-block" id="compare-ci">
      <h2 class="board-title">${copy.compareCi}</h2>
      <div class="compare-row" data-compare-row="critical">${critical.map((item) => compareCard(item, false)).join("")}</div>
    </section>
    <section class="compare-block" id="compare-savings">
      <h2 class="board-title">${copy.compareSave}</h2>
      <p class="compare-note">${copy.compareNote}</p>
      <div class="compare-row" data-compare-row="savings">${savings.map((item) => compareCard(item, true)).join("")}</div>
    </section>`;
}

function compareCard(item, savings) {
  const table = savings
    ? `<table><thead><tr><th>年期</th><th>已繳</th><th>0%</th><th>2% 假設</th></tr></thead><tbody>${(item.illustration || [])
        .map(
          (row) =>
            `<tr><td>第 ${row.year} 年</td><td>${premiumText(row.premiums_paid)}</td><td>${premiumText(row.zero_rate_cash_value)}</td><td>${premiumText(row.illustrated_cash_value)}</td></tr>`,
        )
        .join("")}</tbody></table>`
    : "";
  const currencies = (item.policy_currencies || []).join(" / ");
  return `<article class="compare-card">
    <div class="badge ${badgeClass(item.category)}">${escapeHtml(item.category)}</div>
    <h3>${escapeHtml(item.name)}</h3>
    <p>${escapeHtml(item.company || "")}</p>
    <p class="premium">${premiumText(item.premium)}<small>${activePlan && activePlan.market === "hk" ? "示例年繳" : "示例年缴"}</small></p>
    ${currencies ? `<p>保單貨幣 ${escapeHtml(currencies)}</p>` : `<p>${escapeHtml(item.pay_period || "")} · ${item.payouts ? `${item.payouts} 次賠付示範` : ""}</p>`}
    ${table}
  </article>`;
}

function methodCard(method, maxByKind, featured) {
  const copy = labelsFor(activePlan || { market: "cn" });
  const rows = Object.entries(copy.kinds).map(([key, label]) => {
    const width = Math.round(((method[key] || 0) / maxByKind[key]) * 100);
    return `<div class="bar-row"><span>${label}</span><span class="track"><i style="width:${width}%"></i></span><b>${wan(method[key])}</b></div>`;
  }).join("");
  const note = featured ? `<p class="method-note">${copy.median}</p>` : "";
  return `<article class="method-card${featured ? " featured" : ""}"><h3>${escapeHtml(method.name)}</h3>${note}${rows}</article>`;
}

function filterButton(group, value, label, on) {
  return `<button type="button" class="${on ? "on" : ""}" data-filter-group="${group}" data-filter="${escapeHtml(value)}">${escapeHtml(label)}</button>`;
}

function productTile(item) {
  const copy = labelsFor(activePlan || { market: "cn" });
  const tags = (item.highlights || []).map((tag) => `<span>${escapeHtml(tag)}</span>`).join("");
  const alts = (item.alternatives || []).map((alt) => `<li>${escapeHtml(alt.company)} · ${escapeHtml(alt.name)} · ${premiumText(alt.premium)}</li>`).join("");
  const comparable = item.category === "危疾保險" || item.category === "多元貨幣儲蓄";
  const compareButton = comparable ? `<button type="button" class="tile-more" data-compare="${escapeHtml(item.id || "")}">${copy.addCompare}</button>` : "";
  return `<article class="product-tile" data-id="${escapeHtml(item.id || "")}" data-role="${escapeHtml(item.role || "")}" data-category="${escapeHtml(item.category)}">
    <div class="badge ${badgeClass(item.category)}">${escapeHtml(item.category)} · ${escapeHtml(item.role || "")}</div>
    <h3>${escapeHtml(item.name)}</h3>
    <p class="co">${escapeHtml(item.company || "")}</p>
    <p class="cover">${item.category === "多元貨幣儲蓄" ? `供款 <b>${escapeHtml(item.pay_period || "")}</b>` : `${copy.cover} <b>${wan(item.coverage)}</b>`}</p>
    <p class="premium">${premiumText(item.premium)}<small>${copy.premiumNote}</small></p>
    <div class="tags">${tags}</div>
    <p class="reason">${escapeHtml(item.reason || "")}</p>
    <button type="button" class="tile-more">${copy.more}</button>
    ${compareButton}
    <div class="tile-detail">
      <p>${escapeHtml(item.coverage_period || "")} · ${escapeHtml(item.pay_period || "")} · ${copy.band} ${item.age_band || "—"} ${copy.age}</p>
      <p>${escapeHtml(item.rate_note || "")}</p>
      ${alts ? `<p>${copy.alt}</p><ul>${alts}</ul>` : `<p>${copy.noAlt}</p>`}
    </div>
  </article>`;
}

function bindPlanBoard(board, plan) {
  const state = { role: "all", category: "all" };
  board.addEventListener("click", async (event) => {
    const filter = event.target.closest("[data-filter]");
    if (filter && board.contains(filter)) {
      state[filter.dataset.filterGroup] = filter.dataset.filter;
      board.querySelectorAll(`[data-filter-group="${filter.dataset.filterGroup}"]`).forEach((button) => {
        button.classList.toggle("on", button.dataset.filter === filter.dataset.filter);
      });
      board.querySelectorAll(".product-tile").forEach((tile) => {
        const roleOk = state.role === "all" || tile.dataset.role === state.role;
        const categoryOk = state.category === "all" || tile.dataset.category === state.category;
        tile.hidden = !(roleOk && categoryOk);
      });
      const empty = board.querySelector(".grid-empty");
      const visible = [...board.querySelectorAll(".product-tile")].some((tile) => !tile.hidden);
      if (empty) empty.hidden = visible;
      return;
    }
    const compare = event.target.closest("[data-compare]");
    if (compare) {
      addToCompare(board, plan, compare.dataset.compare, compare.closest(".product-tile").dataset.category);
      return;
    }
    const more = event.target.closest(".tile-more");
    if (more) {
      const copy = labelsFor(plan);
      const tile = more.closest(".product-tile");
      tile.classList.toggle("open");
      more.textContent = tile.classList.contains("open") ? copy.less : copy.more;
      if (tile.classList.contains("open")) tile.scrollIntoView({ block: "nearest" });
      return;
    }
    const confirm = event.target.closest(".confirm-plan");
    if (!confirm) return;
    const name = board.querySelector(".advisor-name").value.trim();
    const status = board.querySelector(".confirm-status");
    const copy = labelsFor(plan);
    if (!name) {
      status.textContent = copy.needName;
      return;
    }
    confirm.disabled = true;
    const confirmFailed = market === "hk" ? "確認沒有完成。" : "确认没有完成。";
    try {
      const response = await fetch(`/api/plan/${plan.id}/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ advisor_name: name }),
      });
      const body = await readJsonBody(response);
      if (!response.ok || body.ok === false) {
        status.textContent = body.error || confirmFailed;
        return;
      }
      status.textContent = copy.confirmed(name);
      board.querySelector(".action-card h3").textContent = copy.confirmedTitle;
    } catch (error) {
      status.textContent = readableError(error, confirmFailed);
    } finally {
      confirm.disabled = false;
    }
  });
}

function addToCompare(board, plan, id, category) {
  const group = category === "多元貨幣儲蓄" ? "savings" : "critical";
  const pool = [...(plan.kept || []), ...(plan.savings || []), ...((plan.comparisons && plan.comparisons.critical) || []), ...((plan.comparisons && plan.comparisons.savings) || [])];
  const item = pool.find((entry) => entry.id === id);
  if (!item) return;
  const row = board.querySelector(`[data-compare-row="${group}"]`);
  if (!row) return;
  const current = [...row.querySelectorAll(".compare-card")];
  if (current.length >= 3) current[current.length - 1].remove();
  row.insertAdjacentHTML("afterbegin", compareCard(item, group === "savings"));
  while (row.children.length > 3) row.lastElementChild.remove();
}

function badgeClass(category) {
  return {
    定期寿险: "life",
    重疾险: "ci",
    医疗险: "med",
    意外险: "acc",
    定期人壽: "life",
    危疾保險: "ci",
    高端醫療: "med",
    意外保障: "acc",
    多元貨幣儲蓄: "save",
  }[category] || "life";
}

function wan(amount) {
  const value = Number(amount || 0);
  const unit = activePlan && activePlan.market === "hk" ? "萬" : "万";
  const body = value % 10000 === 0 ? `${value / 10000} ${unit}` : `${(value / 10000).toFixed(2)} ${unit}`;
  if (!activePlan || activePlan.market !== "hk") return body;
  return `${activePlan.currency === "USD" ? "US$" : "HK$"}${body}`;
}

function premiumText(amount) {
  if (!activePlan || activePlan.market !== "hk") return `${money(amount)} 元`;
  const prefix = activePlan.currency === "USD" ? "US$" : "HK$";
  return `${prefix}${money(amount)}`;
}

function renderFamily(plan) {
  return "";
}

const COMPARE_ROWS = {
  insurance: [
    ["演示价格", (p) => p.annual_premium == null ? "—" : `${money(p.annual_premium)} 元`],
    ["保额", (p) => p.coverage_amount_wan == null ? "按演示领取" : `${p.coverage_amount_wan} 万`],
    ["等待期", (p) => p.waiting_days == null ? "—" : `${p.waiting_days} 天`],
    ["豁免", (p) => p.waiver ? "含豁免" : "不含"],
    ["投保年龄", (p) => `${p.min_issue_age}–${p.max_issue_age} 岁`],
  ],
  fund: [
    ["近一年", (p) => p.return_1y == null ? "—" : `${p.return_1y}%`],
    ["最大回撤", (p) => p.max_drawdown == null ? "—" : `${p.max_drawdown}%`],
    ["风险等级", (p) => p.risk_level || "—"],
  ],
};

function renderCompare(products) {
  if (!products || products.length < 2) return "";
  const domain = products[0].domain;
  const rows = COMPARE_ROWS[domain];
  if (!rows) return "";
  const head = products.map((p) => `<th>${escapeHtml(p.name)}</th>`).join("");
  const body = rows.map(([label, get]) => {
    const values = products.map(get);
    const diff = new Set(values).size > 1;
    return `<tr${diff ? ' class="diff"' : ""}><th>${label}</th>${values.map((v) => `<td>${escapeHtml(String(v))}</td>`).join("")}</tr>`;
  }).join("");
  return `<div class="compare-scroll quick-compare"><table class="compare-table">
    <caption>快速对比 <small>（灰底行为差异项）</small></caption>
    <thead><tr><th></th>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

function renderCards(products) {
  if (!products.length) return "";
  return `${renderCompare(products)}<div class="cards">${products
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

window.addEventListener('DOMContentLoaded', () => {
  const q = new URLSearchParams(location.search).get('q');
  if (!q) return;
  const input = document.querySelector('#input, textarea');
  const send = document.querySelector('#send, button[type=submit]');
  if (input) input.value = q.slice(0, 200);
  setTimeout(() => { if (send) send.click(); else if (input) input.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter'})); }, 500);
});
