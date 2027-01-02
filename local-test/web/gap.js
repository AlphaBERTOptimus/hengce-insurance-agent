/* 家庭缺口工作台。页面只展示服务器返回的 gap_exact_yuan 与 gap_talk_yuan，不在浏览器里重算。 */
(function () {
  const KEY = "zhiquan.gap.workbench.v1";
  const STATUSES = [
    ["confirmed_absent", "确认没有"],
    ["unknown", "未知"],
    ["confirmed", "已确认"],
    ["stated_pending", "口述待确认"]
  ];
  const ROLES = [["self", "本人"], ["spouse", "配偶"], ["child", "子女"], ["other", "其他同住成年人"]];
  const TRI = [["unknown", "未知"], ["yes", "是"], ["no", "否"]];
  const MEDICAL = [
    ["inpatient", "住院医疗责任"],
    ["outside_social", "社保外费用"],
    ["deductible_checked", "免赔额是否已核对"],
    ["term_12m", "保障期限是否覆盖未来 12 个月"]
  ];
  const ACCIDENT = [
    ["death", "意外身故责任"],
    ["disability", "意外伤残责任"],
    ["medical", "意外医疗责任"],
    ["term_covers", "保障期限是否覆盖要核对的期间"]
  ];
  const DEMOS = [
    ["dual-income", "张先生一家"],
    ["single-income", "李先生一家"],
    ["unknown-fields", "陈先生一家"]
  ];

  let state = load() || blank();
  let creditsText = "登录后可查看报告额度。";
  let sessionPlan = "";
  let aiMarks = [];
  let brandPack = readBrand();
  let orgBrand = null;
  let view = null;
  let panel = "overview";
  let focusId = "";
  let priorityFilter = { importance: "", urgency: "" };
  let mobilePane = "summary";
  let sceneAnchor = "";
  let yearsFeedback = 0;
  let note = "";
  let know = { sheets: [], review: null, reviewToken: "", picker: false, link: "", qrToken: "", stencils: [] };
  let knowTimer = 0;
  let agent = null;

  const app = document.getElementById("app");
  app.addEventListener("input", onField);
  app.addEventListener("change", (event) => {
    const el = event.target;
    if (!el || el.dataset.priority == null) return;
    writePriority(el);
    dirty(el.dataset.part === "client_note" ? "客户说明" : "优先事项", true);
    render();
  });
  app.addEventListener("change", onField);
  app.addEventListener("click", onClick);
  app.addEventListener("input", (event) => {
    const el = event.target;
    if (!el || el.id !== "brand-firm") return;
    brandPack.firm = String(el.value || "").slice(0, 30);
    saveBrand();
  });
  app.addEventListener("change", (event) => {
    const el = event.target;
    if (!el) return;
    if (el.name === "fictional") {
      state.fictional = el.value === "true";
      dirty("案例类型", true);
      render();
    } else if (el.id === "brand-firm") {
      brandPack.firm = String(el.value || "").slice(0, 30);
      saveBrand();
    } else if (el.id === "brand-logo" && el.files && el.files[0]) {
      const file = el.files[0];
      const typeOk = /^image\/(png|jpeg)$/.test(file.type) || /\.png$/i.test(file.name) || /\.jpe?g$/i.test(file.name);
      if (file.size > 122880 || !typeOk) {
        note = "标志只接受 120KB 以内的 PNG 或 JPG。";
        render();
        return;
      }
      const reader = new FileReader();
      reader.onload = () => {
        const text = String(reader.result || "");
        if (!/^data:image\/(png|jpeg);base64,/.test(text)) {
          note = "标志没有读成图片。";
          render();
          return;
        }
        brandPack.logo = text;
        saveBrand();
        render();
      };
      reader.readAsDataURL(file);
    }
  });
  fetch("/api/me").then((r) => r.json()).then((me) => {
    sessionPlan = me.logged_in && me.plan === "pro" ? "pro" : "";
    orgBrand = me.org && me.org.template_locked ? me.org : null;
    creditsText = me.logged_in
      ? ("报告额度：" + (me.report_credits || 0) + " 份" + (me.plan === "pro" ? "。专业版报告不限份（公平使用 60 份/月）。" : (me.upgrade_hint ? "。" + me.upgrade_hint.message : "。")))
      : "未登录。真实客户案例和导出 PDF 需要登录。";
    if (sessionPlan === "pro") {
      loadSheets();
      if (!knowTimer) knowTimer = window.setInterval(() => refreshSheets(false), 15000);
    } else render();
  }).catch(() => {});

  render();

  function blank() {
    const created = {
      schema: "zhiquan.gap.case.v1",
      title: "未命名家庭案例",
      fictional: true,
      household: {
        living_expense: { status: "unknown" },
        living_includes_education: "unknown",
        living_includes_mortgage_payment: "unknown",
        mortgage_balance: { status: "unknown" },
        mortgage_payment_monthly: { status: "unknown" },
        other_debt: { status: "unknown" },
        liquid_assets: { status: "unknown" },
        liquid_earmarked: { status: "unknown" }
      },
      members: [],
      assumptions: defaults(),
      priorities: [],
      local_log: [],
      confirmation: null
    };
    created.members.push(newMember("self", defaultLabel("self", created.members), 35, created.members));
    created.members.push(newMember("child", defaultLabel("child", created.members), 8, created.members));
    return created;
  }

  function defaults() {
    return {
      living_years: 5,
      consumption_ratio: "0.30",
      education_end_age: 22,
      ci_income_years: 3,
      ci_treatment_reserve_yuan: "300000",
      final_expense_yuan: "0"
    };
  }

  function defaultLabel(role, existing) {
    const prior = (existing || []).filter((item) => item.role === role).length + 1;
    if (role === "self") return prior === 1 ? "本人" : "家庭成员 " + prior;
    if (role === "spouse") return prior === 1 ? "配偶" : "配偶 " + prior;
    if (role === "child") return prior === 1 ? "孩子" : "孩子 " + prior;
    return "家庭成员 " + ((existing || []).length + 1);
  }

  function newMember(role, label, age, existing) {
    return {
      id: freshId(existing || []),
      role: role,
      label: label,
      age: age,
      annual_income: { status: "unknown" },
      life: { status: "unknown" },
      critical: { status: "unknown" },
      education_annual: { status: role === "child" ? "unknown" : "confirmed_absent" },
      medical: { inpatient: "unknown", outside_social: "unknown", deductible_checked: "unknown", term_12m: "unknown" },
      accident: { death: "unknown", disability: "unknown", medical: "unknown", term_covers: "unknown" }
    };
  }

  function freshId(existing) {
    const alphabet = "abcdefghijklmnopqrstuvwxyz0123456789";
    let id = "m";
    do {
      id = "m";
      for (let i = 0; i < 6; i += 1) id += alphabet[Math.floor(Math.random() * alphabet.length)];
    } while (existing.some((item) => item.id === id));
    return id;
  }

  function readBrand() {
    try {
      let raw = localStorage.getItem("zhiquan.gap.brand.v1");
      if (raw == null) {
        raw = localStorage.getItem("hengce.gap.brand.v1");
        if (raw != null) {
          localStorage.setItem("zhiquan.gap.brand.v1", raw);
          localStorage.removeItem("hengce.gap.brand.v1");
        }
      }
      const data = raw ? JSON.parse(raw) : {};
      return { firm: String(data.firm || "").slice(0, 30), logo: typeof data.logo === "string" ? data.logo : "" };
    } catch (err) {
      return { firm: "", logo: "" };
    }
  }

  function saveBrand() {
    try {
      localStorage.setItem("zhiquan.gap.brand.v1", JSON.stringify(brandPack));
      localStorage.removeItem("hengce.gap.brand.v1");
    } catch (err) {
      note = "未能保存公司标志。";
    }
    if (sessionPlan === "pro") {
      fetch("/api/gap/brand", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ firm: brandPack.firm || "", logo: brandPack.logo || "" })
      }).catch(() => {});
    }
  }

  function load() {
    try {
      const raw = window.GapStore.read();
      if (!raw) return null;
      const data = JSON.parse(raw);
      if (!data || (data.schema !== "zhiquan.gap.case.v1" && data.schema !== "hengce.gap.case.v1") || typeof data.fictional !== "boolean" || !Array.isArray(data.members)) return null;
      data.schema = "zhiquan.gap.case.v1";
      data.assumptions = Object.assign(defaults(), data.assumptions || {});
      data.priorities = Array.isArray(data.priorities) ? data.priorities : [];
      data.local_log = Array.isArray(data.local_log) ? data.local_log.slice(-40) : [];
      return data;
    } catch (err) {
      return null;
    }
  }

  function persist() {
    const warning = window.GapStore.write(JSON.stringify(state));
    if (warning) note = warning;
  }

  function render() {
    app.innerHTML = [
      '<section class="panel">',
      '<p class="kicker">__BRAND_SIGNATURE__</p>',
      `<h1>${esc(state.title || "未命名家庭案例")}</h1>`,
      sampleBanner(),
      agentBox(),
      nlBox(),
      knowBox(),
      '<p class="muted">需求分析辅助。结论需经纪人审核。登录后可看产品库匹配参考，不构成投保建议，最终方案由持牌经纪人判断。</p>',
      '<nav class="side-nav">',
      navButton("overview", "家庭总览"),
      navButton("priorities", "优先事项"),
      navButton("analysis", "情景分析"),
      navButton("confirm", "报告确认"),
      "</nav>",
      '<div class="toolbar">',
      '<button type="button" class="primary" data-action="next">查看分析</button>',
      '<button type="button" class="secondary" data-action="export">保存或备份</button>',
      '<details class="more-menu"><summary>更多</summary><div class="menu">',
      DEMOS.map(([id, label]) => `<button type="button" class="secondary" data-action="demo" data-id="${id}">打开${label}</button>`).join(""),
      '<button type="button" class="secondary" data-action="import">导入案例文件</button>',
      '<button type="button" class="secondary" data-action="export">导出案例文件</button>',
      "</div></details>",
      '<input id="import-file" type="file" accept="application/json,.json" hidden>',
      "</div>",
      '<p class="muted save-hint">本机保存不会自动跨设备同步，请导出备份。</p>',
      note ? `<p class="note" id="status-note">${esc(note)}</p>` : "",
      panel === "overview" ? familyHtml() : "",
      panel === "priorities" ? prioritiesHtml() : "",
      panel === "analysis" ? analysisHtml() : "",
      panel === "confirm" ? confirmHtml() : "",
      "</section>"
    ].join("");
  }

  function navButton(name, label) {
    return `<button type="button" data-action="panel" data-panel="${name}" class="${panel === name ? "on" : ""}">${label}</button>`;
  }

  const TEMPLATES = [
    ["家庭生活连续性", "目标", ["death"]],
    ["房贷与教育责任", "目标", ["death"]],
    ["父母赡养", "顾虑", ["death"]],
    ["即将到期的保障", "即将发生的决定", ["critical"]],
    ["待核实的已有保单", "顾虑", ["medical", "accident"]]
  ];

  const SCENE_LABELS = { death: "身故（家庭责任）", critical: "重疾", medical: "医疗核对", accident: "意外核对" };

  function relatedPriorities(result, key) {
    const items = (result.priorities || []).filter((item) => !key || (item.linked_scenarios || []).includes(key));
    if (!items.length) return "<p class=\"muted\">关联事项：没有挂到这里的优先事项。</p>";
    return "<p>关联事项：" + items.map((item) => esc(item.title)).join("、") + "</p>";
  }

  function priorityReport(result) {
    const items = result.priorities || [];
    if (!items.length) return "<h2>这次先聊哪几件事</h2><p>这次还没有记录要先聊的事。</p>";
    const rows = items.map((item, index) => {
      const links = (item.linked_scenarios || []).map((key) => SCENE_LABELS[key] || key).join("、") || "未关联测算";
      return `<li>${index + 1}. ${esc(item.title)}｜重要性${esc(item.importance)}｜${esc(item.urgency)}｜${esc(item.status)}｜关联：${esc(links)}<br>客户说明（经办人记录）：${esc(item.client_note || "未记录")}</li>`;
    }).join("");
    return `<h2>这次先聊哪几件事</h2><ul class="pending">${rows}</ul>`;
  }

  function prioritiesHtml() {
    const items = state.priorities || [];
    const shown = items.filter((item) => {
      if (priorityFilter.importance && item.importance !== priorityFilter.importance) return false;
      if (priorityFilter.urgency && item.urgency !== priorityFilter.urgency) return false;
      return true;
    });
    if (!focusId && items[0]) focusId = items[0].id;
    const current = items.find((item) => item.id === focusId) || null;
    const cards = shown.map((item, index) => {
      const order = items.findIndex((row) => row.id === item.id) + 1;
      return `<article class="result-card ${item.id === focusId ? "on" : ""}">
        <button type="button" class="secondary" data-action="focus" data-id="${esc(item.id)}">${order}. ${esc(item.title)}</button>
        <p>${pill(item.importance)} ${pill(item.urgency)} ${pill(item.status)} ${esc(item.type)}</p>
        <p>
          <button type="button" class="secondary" data-action="move" data-id="${esc(item.id)}" data-dir="up">上移</button>
          <button type="button" class="secondary" data-action="move" data-id="${esc(item.id)}" data-dir="down">下移</button>
        </p>
      </article>`;
    }).join("");
    const filters = ["", "高", "中", "低", "未设定"].map((value) =>
      `<button type="button" class="secondary" data-action="filter" data-key="importance" data-value="${value}">${value || "全部重要性"}</button>`
    ).join("") + ["", "近期", "一年内", "较远", "未设定"].map((value) =>
      `<button type="button" class="secondary" data-action="filter" data-key="urgency" data-value="${value}">${value || "全部时间"}</button>`
    ).join("");
    return `<div class="mobile-panes">
      <button type="button" data-action="pane" data-pane="summary" class="${mobilePane === "summary" ? "on" : ""}">摘要</button>
      <button type="button" data-action="pane" data-pane="list" class="${mobilePane === "list" ? "on" : ""}">事项列表</button>
      <button type="button" data-action="pane" data-pane="detail" class="${mobilePane === "detail" ? "on" : ""}">事项详情</button>
    </div>
    <div class="cols">
      <aside class="pane summary ${mobilePane === "summary" ? "on" : ""}">
        <h2>家庭总览</h2>
        <p>${esc(state.title)}</p>
        <p>成员 ${state.members.length} 人，优先事项 ${items.length} 条。顺序由经办人手动排列，不按缺口金额排序。</p>
      </aside>
      <section class="pane list ${mobilePane === "list" ? "on" : ""}">
        <h2>本次优先讨论什么？</h2>
        <div class="toolbar">${filters}</div>
        ${cards || "<p>还没有优先事项。</p>"}
        <h3>添加事项</h3>
        <div class="toolbar">
          ${TEMPLATES.map((item, index) => `<button type="button" class="secondary" data-action="add-priority" data-template="${index}">${esc(item[0])}</button>`).join("")}
          <button type="button" class="primary" data-action="add-priority">＋添加事项</button>
        </div>
      </section>
      <aside class="pane detail ${mobilePane === "detail" ? "on" : ""}">
        ${current ? priorityDetail(current) : "<p>选择一条事项查看详情。</p>"}
      </aside>
    </div>`;
  }

  function priorityDetail(item) {
    const index = state.priorities.findIndex((row) => row.id === item.id);
    const memberBoxes = state.members.map((member) => {
      const checked = item.members.includes(member.id) ? " checked" : "";
      return `<label><input type="checkbox" data-priority="${index}" data-part="member" value="${esc(member.id)}"${checked}> ${esc(member.label)}</label>`;
    }).join("");
    const links = [["death", "身故（家庭责任）"], ["critical", "重疾"], ["medical", "医疗核对"], ["accident", "意外核对"]].map(([key, label]) => {
      const checked = item.linked_scenarios.includes(key) ? " checked" : "";
      return `<label><input type="checkbox" data-priority="${index}" data-part="link" value="${key}"${checked}> ${label}</label>`;
    }).join("");
    const visits = (item.visit_log || []).map((entry) =>
      `<li>${esc(entry.date)} ${esc(entry.conclusion)} ${esc(entry.change)}</li>`
    ).join("");
    return `<h2>${esc(item.title)}</h2>
      <label class="field"><span>标题</span><input data-priority="${index}" data-part="title" value="${esc(item.title)}"></label>
      <label class="field"><span>客户说明（经办人记录）</span><textarea data-priority="${index}" data-part="client_note">${esc(item.client_note || "")}</textarea></label>
      <label class="field"><span>类型</span><select data-priority="${index}" data-part="type">${options([["目标","目标"],["顾虑","顾虑"],["即将发生的决定","即将发生的决定"]], item.type)}</select></label>
      <p>相关成员</p>${memberBoxes}
      <label class="field"><span>客户认为的重要性</span><select data-priority="${index}" data-part="importance">${options([["高","高"],["中","中"],["低","低"],["未设定","未设定"]], item.importance)}</select></label>
      <label class="field"><span>时间</span><select data-priority="${index}" data-part="urgency">${options([["近期","近期"],["一年内","一年内"],["较远","较远"],["未设定","未设定"]], item.urgency)}</select></label>
      <label class="field"><span>进展</span><select data-priority="${index}" data-part="status">${options([["待讨论","待讨论"],["已讨论","已讨论"],["跟进中","跟进中"],["已完成","已完成"]], item.status)}</select></label>
      <p>关联测算</p>${links}
      <div class="toolbar">
        ${item.linked_scenarios.map((key) => `<button type="button" class="secondary" data-action="panel" data-panel="analysis" data-anchor="scene-${key}">${key === "death" ? "查看身故情景" : key === "critical" ? "查看重疾情景" : key === "medical" ? "查看医疗核对" : "查看意外核对"}</button>`).join("")}
      </div>
      <h3>仍待核实</h3>
      ${pendingFor(item)}
      <h3>复盘记录</h3>
      <ul class="log">${visits || "<li>还没有复盘记录。</li>"}</ul>
      <button type="button" class="secondary" data-action="visit" data-id="${esc(item.id)}">记一笔复盘</button>`;
  }

  function pendingFor(item) {
    const lines = [];
    const people = state.members.filter((member) => (item.members || []).includes(member.id));
    const watch = people.length ? people : state.members;
    const money = [["annual_income", "年收入"], ["education_annual", "每年教育支出"]];
    watch.forEach((member) => {
      money.forEach(([key, label]) => {
        const field = member[key];
        if (field && (field.status === "unknown" || field.status === "stated_pending")) {
          lines.push(`${member.label}的${label}：${fieldLabel(field.status)}`);
        }
      });
      if ((item.linked_scenarios || []).includes("death") && member.life && (member.life.status === "unknown" || member.life.status === "stated_pending")) {
        lines.push(`${member.label}的身故保障：${fieldLabel(member.life.status)}`);
      }
      if ((item.linked_scenarios || []).includes("critical") && member.critical && (member.critical.status === "unknown" || member.critical.status === "stated_pending")) {
        lines.push(`${member.label}的重疾保障：${fieldLabel(member.critical.status)}`);
      }
      [["medical", MEDICAL], ["accident", ACCIDENT]].forEach(([group, spec]) => {
        if (!(item.linked_scenarios || []).includes(group) || !member[group]) return;
        spec.forEach(([key, label]) => {
          const status = member[group][key];
          if (status === "unknown" || status === "stated_pending") lines.push(`${member.label}的${label}：${fieldLabel(status)}`);
        });
      });
    });
    if (!lines.length) return "<p class=\"muted\">这条事项没有挂到未知或口述待确认的资料。</p>";
    return "<ul class=\"pending\">" + lines.map((line) => `<li>${esc(line)}</li>`).join("") + "</ul>";
  }

  function fieldLabel(status) {
    const row = STATUSES.find((item) => item[0] === status);
    return row ? row[1] : status;
  }

  function pill(text) {
    return `<i class="pill">${esc(text)}</i>`;
  }

  function writePriority(el) {
    const item = (state.priorities || [])[Number(el.dataset.priority)];
    if (!item) return;
    const part = el.dataset.part;
    if (part === "member") {
      item.members = item.members.filter((id) => id !== el.value);
      if (el.checked) item.members.push(el.value);
    } else if (part === "link") {
      item.linked_scenarios = item.linked_scenarios.filter((key) => key !== el.value);
      if (el.checked) item.linked_scenarios.push(el.value);
    } else {
      item[part] = el.value;
    }
  }

  function addPriority(templateIndex) {
    const template = templateIndex === "" ? null : TEMPLATES[Number(templateIndex)];
    const item = {
      id: freshId(state.priorities || []),
      title: template ? template[0] : "新的优先事项",
      client_note: "",
      type: template ? template[1] : "目标",
      members: [],
      importance: "未设定",
      urgency: "未设定",
      status: "待讨论",
      linked_scenarios: template ? template[2].slice() : [],
      visit_log: []
    };
    state.priorities = state.priorities || [];
    state.priorities.push(item);
    focusId = item.id;
    mobilePane = "detail";
    dirty("优先事项", true);
    render();
  }

  function movePriority(id, dir) {
    const list = state.priorities || [];
    const index = list.findIndex((item) => item.id === id);
    const next = dir === "up" ? index - 1 : index + 1;
    if (index < 0 || next < 0 || next >= list.length) return;
    const swapped = list[index];
    list[index] = list[next];
    list[next] = swapped;
    dirty("优先事项顺序", true);
    render();
  }

  function fieldLabel(field) {
    const status = field && field.status;
    const known = STATUSES.find((item) => item[0] === status);
    return known ? known[1] : "未填";
  }

  function familyStrip() {
    const cards = state.members.map((member) => [
      '<article class="result-card">',
      `<h3>${esc(member.label || "成员")}</h3>`,
      `<p>收入贡献 ${esc(fieldLabel(member.annual_income))}</p>`,
      `<p>教育责任 ${esc(fieldLabel(member.education_annual))}</p>`,
      `<p>已有身故保障 ${esc(fieldLabel(member.life))}</p>`,
      "</article>"
    ].join(""));
    return `<div class="family-row">${cards.join("")}</div>`;
  }

  function talkOf(exact) {
    const n = Number(exact);
    if (!Number.isFinite(n)) return "";
    return Math.round(n / 10000) + "万元";
  }

  function scenarioTrio(result) {
    const item = (result.death.members || []).filter((row) => row.gap_exact_yuan)[0];
    if (!item) return "<p>当前没有可展示的身故情景。</p>";
    return [
      `<h2>${esc(item.label)}身故 · 当前情景</h2>`,
      '<div class="family-row">',
      `<article class="result-card"><h3>需求</h3><p class="amt">${esc(talkOf(item.need_exact_yuan))}</p></article>`,
      `<article class="result-card"><h3>已有支持</h3><p class="amt">${esc(talkOf(item.offset_exact_yuan))}</p></article>`,
      `<article class="result-card"><h3>缺口</h3><p class="amt">${esc(item.gap_talk_yuan)}</p></article>`,
      "</div>",
      "<p>各成员身故情景互斥，不能相加。</p>"
    ].join("");
  }

  function yearNote(result) {
    const blocks = result.compare || [];
    if (blocks.length < 2 || !blocks[0].rows[0]) return "";
    const left = blocks[0].rows[0];
    const right = blocks[1].rows[0];
    if (!left.gap_talk_yuan || !right.gap_talk_yuan) return "";
    if (left.gap_talk_yuan === right.gap_talk_yuan) {
      return `<p>${blocks[0].living_years} 年和 ${blocks[1].living_years} 年的${esc(left.label)}都是 ${esc(left.gap_talk_yuan)}。这一假设没有改变该情景的缺口。</p>`;
    }
    return `<p>${esc(left.label)}在 ${blocks[0].living_years} 年是 ${esc(left.gap_talk_yuan)}，在 ${blocks[1].living_years} 年是 ${esc(right.gap_talk_yuan)}。</p>`;
  }

  function familyHtml() {
    return [
      familyStrip(),
      '<article class="card">',
      "<h2>家庭资料</h2>",
      '<div class="grid">',
      textField("title", "案例标题", state.title, "虚构案例，不要填写真实姓名"),
      moneyField("household.living_expense", "家庭年日常支出", state.household.living_expense),
      moneyField("household.mortgage_balance", "房贷本金", state.household.mortgage_balance),
      moneyField("household.liquid_assets", "可用于身故情景的可变现资产", state.household.liquid_assets),
      "</div>",
      "<details class='fold'><summary>支出是否含教育或月供、月供和其他负债</summary><div class='grid'>",
      triField("household.living_includes_education", "日常支出是否已包含教育", state.household.living_includes_education),
      triField("household.living_includes_mortgage_payment", "日常支出是否已包含房贷月供", state.household.living_includes_mortgage_payment),
      moneyField("household.mortgage_payment_monthly", "房贷月供", state.household.mortgage_payment_monthly),
      moneyField("household.other_debt", "其他负债本金", state.household.other_debt),
      moneyField("household.liquid_earmarked", "其中已指定用于教育的金额", state.household.liquid_earmarked),
      "</div></details></article>",
      state.members.map((member, index) => memberHtml(member, index)).join(""),
      '<p><button type="button" class="primary" data-action="add">添加成员</button></p>'
    ].join("");
  }

  function memberHtml(member, index) {
    return [
      '<article class="member">',
      '<div class="row-title"><h2>' + esc(member.label || "成员") + "</h2>",
      state.members.length > 1 ? `<button type="button" data-action="remove" data-index="${index}">移除</button>` : "",
      "</div>",
      '<div class="grid">',
      `<label class="field"><span>角色</span><select data-bind="members.${index}.role" data-label="角色">${options(ROLES, member.role)}</select></label>`,
      textField(`members.${index}.label`, "称呼", member.label, "例如张先生，不要填写真实姓名"),
      `<label class="field"><span>年龄</span><input data-bind="members.${index}.age" data-label="年龄" inputmode="numeric" value="${esc(member.age)}"></label>`,
      moneyField(`members.${index}.annual_income`, "年收入", member.annual_income),
      "</div>",
      "<details class='fold'><summary>已有身故、重疾和教育支出</summary><div class='grid'>",
      coverField(index, "life", "身故保障", member.life),
      coverField(index, "critical", "重疾保障", member.critical),
      moneyField(`members.${index}.education_annual`, "每年教育支出", member.education_annual),
      "</div></details>",
      "<details class='fold'><summary>医疗与意外责任核对</summary>",
      "<h3>医疗责任核对</h3>",
      checkGrid(index, "medical", MEDICAL, member.medical),
      "<h3>意外责任核对</h3>",
      checkGrid(index, "accident", ACCIDENT, member.accident),
      "</details>",
      '<p class="muted">医疗和意外只做核对，不计算缺口。</p>',
      "</article>"
    ].join("");
  }

  function analysisHtml() {
    if (!view) {
      return assumptionCard() + '<article class="card"><p>还没有本次输入的计算结果。未知项不会被当成 0。空白案例从家庭资料开始填写。</p></article>';
    }
    return resultHtml(view);
  }

  function assumptionCard() {
    const assumptions = state.assumptions;
    return [
      '<article class="card" id="assumptions">',
      "<h2>情景参数</h2>",
      '<p><span class="tag">可以改</span> 下面是默认数字，按客户情况改。算出来的是参考缺口，不是必须买到的保额。</p>',
      '<div class="grid">',
      numberField("assumptions.living_years", "家庭支出保障年数", assumptions.living_years),
      textField("assumptions.consumption_ratio", "身故成员消费占比", assumptions.consumption_ratio, "0.30"),
      numberField("assumptions.education_end_age", "教育准备到的年龄", assumptions.education_end_age),
      numberField("assumptions.ci_income_years", "重疾收入补偿年数", assumptions.ci_income_years),
      textField("assumptions.ci_treatment_reserve_yuan", "重疾治疗储备（元）", assumptions.ci_treatment_reserve_yuan, "300000"),
      textField("assumptions.final_expense_yuan", "身故一次性费用（元）", assumptions.final_expense_yuan, "0"),
      "</div>",
      '<p class="cta-row"><button type="button" class="secondary" data-action="years" data-years="3" aria-pressed="' + (Number(assumptions.living_years) === 3) + '">改成 3 年并重算</button><button type="button" class="secondary" data-action="years" data-years="5" aria-pressed="' + (Number(assumptions.living_years) === 5) + '">改成 5 年并重算</button><button type="button" class="primary" data-action="calc">按当前资料重新计算</button></p>',
      "</article>"
    ].join("");
  }

  function resultHtml(result) {
    return [
      '<article class="card" id="result">',
      "<h2>当前情景</h2>",
      `<p>按家庭支出保障 ${esc(result.death.horizon_years)} 年。${esc(result.death.exclusive)}</p>`,
      familyStrip(),
      scenarioTrio(result),
      '<p class="cta-row">',
      '<button type="button" class="secondary" data-action="detail">查看构成</button>',
      '<button type="button" class="secondary" data-action="assumptions">调整假设</button>',
      '<button type="button" class="secondary" data-action="compare-jump">对照另一情景</button>',
      "</p>",
      yearNote(result),
      priorityReport(result),
      '<div class="cards" id="scene-death">',
      result.death.members.map((item) => talkCard(item, "家庭责任")).join(""),
      "</div>",
      '<div class="cards" id="scene-critical">',
      result.critical.members.map((item) => talkCard(item, "重疾")).join(""),
      "</div>",
      "<h2 id=\"scene-pending\">待核实事项</h2>",
      result.pending.length ? "<ul class='pending'>" + result.pending.map((item) => `<li>${esc(item.message)}</li>`).join("") + "</ul>" : "<p>没有待核实项。</p>",
      "<h2>责任、已有支持与缺口</h2>",
      composition(result),
      reportHtml(result),
      '<div id="scene-compare"><h3>比较情景</h3>',
      compareTalk(result.compare),
      "</div>",
      "</article>",
      assumptionCard(),
      '<article class="card">',
      '<details class="fold" id="calc-detail"><summary>查看明细</summary>',
      "<h3>精确值</h3>",
      scenarioTable("家庭责任", result.death.members),
      scenarioTable("重疾", result.critical.members),
      compareTable(result.compare),
      supportLines(result),
      assumptionList(result),
      `<h3 id="scene-medical">医疗核对</h3><p>${esc(result.medical.note)}</p>`,
      checklistTable(result.medical.members),
      `<h3 id="scene-accident">意外核对</h3><p>${esc(result.accident.note)}</p>`,
      checklistTable(result.accident.members),
      "<h3>计算附录</h3>",
      appendix(result),
      "</details>",
      "</article>"
    ].join("");
  }

  function talkCard(item, kind) {
    const body = !item.gap_talk_yuan
      ? `<article class="result-card"><h3>${esc(item.label)} · ${esc(kind)}</h3><p>${esc(item.display || statusText(item.status))}</p></article>`
      : `<article class="result-card"><h3>${esc(item.label)}${esc(kind)}缺口：${esc(item.gap_talk_yuan)}</h3><p>按当前假设计算 · <button type="button" class="secondary" data-action="detail">查看明细</button></p><p>${esc(statusText(item.status))}</p></article>`;
    return body + productRefs(item, kind);
  }

  function productRefs(item, kind) {
    const refs = (view && view.product_refs) || [];
    const key = kind === "重疾" ? "critical" : "death";
    const block = refs.find((row) => row.member_id === item.member_id && row.kind === key);
    if (!block || !block.products || !block.products.length) return "";
    const cards = block.products.map((card) => [
      '<article class="ref-card">',
      card.source === "library" ? '<p class="ref-mark">机构产品库</p>' : (card.source === "org" ? '<p class="ref-mark">机构自选</p>' : ""),
      `<h4>${esc(card.product_name)}</h4>`,
      `<p>${esc(card.insurer)} · ${esc(card.category)}</p>`,
      `<p>投保年龄 ${esc(card.issue_age || "未录入")}</p>`,
      `<p>保障期 ${esc(card.cover_term || "未录入")}</p>`,
      `<p>等待期 ${esc(card.waiting || "未录入")} · 最高保额 ${esc(card.sum_cap || "未录入")}</p>`,
      `<p>${esc(card.why)}</p>`,
      card.source_label ? `<p class="muted">${esc(card.source_label)}</p>` : "",
      "</article>"
    ].join(""));
    return `<div class="ref-block"><p class="ref-note">${esc(block.notice)}</p><div class="ref-grid">${cards.join("")}</div>${swapBox(item, key)}</div>`;
  }

  function swapBox(item, kind) {
    if (!view || !view.product_refs) return "";
    if (!view.can_swap_products) return view.swap_hint ? `<p class="ref-note">${esc(view.swap_hint)}</p>` : "";
    const options = ((view.catalog_choices || {})[kind] || []).map((row) =>
      `<option value="${esc(row.product_id)}">${esc(row.product_name)}</option>`).join("");
    return [
      `<div class="ref-swap" data-member="${esc(item.member_id)}" data-kind="${esc(kind)}">`,
      '<label class="field"><span>换成机构自己的参考</span>',
      `<select data-swap="1"><option value="">恢复自动匹配</option>${options}<option value="manual">手动填写</option></select></label>`,
      '<div data-manual hidden>',
      '<label class="field"><span>产品名</span><input data-pick="product_name" maxlength="80"></label>',
      '<label class="field"><span>保险公司</span><input data-pick="insurer" maxlength="80"></label>',
      '<label class="field"><span>险种</span><input data-pick="category" maxlength="80"></label>',
      '<label class="field"><span>一句说明</span><input data-pick="note" maxlength="80"></label>',
      "</div>",
      '<button type="button" class="secondary" data-action="save-pick">保存这一处</button>',
      "</div>"
    ].join("");
  }

  function talkLabel(exact) {
    const n = Number(exact);
    if (!Number.isFinite(n)) return "";
    return Math.round(n / 10000) + "万元";
  }

  function composition(result) {
    const blocks = result.death.members.filter((item) => item.gap_exact_yuan).map((item) => barBlock(item, "家庭责任"))
      .concat(result.critical.members.filter((item) => item.gap_exact_yuan).map((item) => barBlock(item, "重疾")));
    return blocks.join("") || "<p>这一次没有可画出的构成。</p>";
  }

  function barBlock(item, kind) {
    const need = Number(item.need_exact_yuan);
    const support = Number(item.offset_exact_yuan);
    const gap = Number(item.gap_exact_yuan);
    const scale = Math.max(need, support, 1);
    const width = (n) => Math.max(2, Math.round(n / scale / 0.01));
    const over = support > need
      ? `<p class="bar"><i class="over" style="width:${width(support - need)}%"></i><span>超出 ${esc(talkOf(String(support - need)))}</span></p>`
      : "";
    return `<div class="comp"><h3>${esc(item.label)} · ${esc(kind)}</h3>
      <p class="bar"><i class="need" style="width:${width(need)}%"></i><span>家庭责任 ${esc(talkOf(item.need_exact_yuan))}</span></p>
      <p class="bar"><i class="support" style="width:${width(support)}%"></i><span>已有支持 ${esc(talkOf(item.offset_exact_yuan))}</span></p>
      <p class="bar"><i class="gap" style="width:${width(gap)}%"></i><span>情景缺口 ${esc(item.gap_talk_yuan)}</span></p>
      ${over}
      <p class="muted">这一情景里，需求按同一尺度对照已有支持和缺口。不与其他成员的身故情景相加。</p>
    </div>`;
  }

  function reportHtml(result) {
    const report = result.report;
    if (!report) return "";
    const rows = (items, cls) => (items || []).map((row) => {
      const width = Math.max(2, parseInt(row.share, 10) || 0);
      return `<div class="rpt-row"><span>${esc(row.label)}</span><i class="${cls}" style="width:${width}%"></i><b>${esc(row.talk)}</b><small>${esc(row.share)} · ${esc(row.note)}</small></div>`;
    }).join("");
    const donut = (items) => {
      const colors = ["#17352c", "#c9a45c", "#b4552d", "#294564", "#7a8b6f"];
      let acc = 0;
      const parts = (items || []).filter((row) => parseInt(row.share, 10) > 0).map((row, i) => {
        const start = acc; acc += parseInt(row.share, 10);
        return `${colors[i % colors.length]} ${start}% ${Math.min(acc, 100)}%`;
      });
      if (!parts.length) return "";
      const legend = items.filter((row) => parseInt(row.share, 10) > 0)
        .map((row, i) => `<span><i style="background:${colors[i % colors.length]}"></i>${esc(row.label)} ${esc(row.share)}</span>`).join("");
      return `<div class="donut-wrap"><div class="donut" role="img" aria-label="需求构成占比" style="background:conic-gradient(${parts.join(",")})"></div><div class="donut-legend">${legend}</div></div>`;
    };
    const scene = (row, kind) => [
      `<article class="result-card rpt-scene"><h3>${esc(row.label)} · ${kind}情景</h3>`,
      `<p>${esc(row.conclusion)}</p>`,
      row.need_items.length ? `<h4>需求构成 ${esc(row.need_talk)}</h4>${donut(row.need_items)}${rows(row.need_items, "need")}` : "",
      row.support_items.length ? `<h4>可计支持 ${esc(row.support_talk)}（覆盖需求 ${esc(row.coverage_share)}）</h4>${rows(row.support_items, "support")}` : "",
      "</article>"
    ].join("");
    const cross = (report.crosscheck || []).length ? [
      "<h3>三种算法对照（身故）</h3>",
      '<div class="scroll"><table><thead><tr><th>成员</th><th>双十原则</th><th>生命价值法</th><th>遗属需求法（本报告）</th><th>中位数</th></tr></thead><tbody>',
      report.crosscheck.map((row) => `<tr><td>${esc(row.label)}</td><td>${esc(row.double_ten)}</td><td>${esc(row.human_life)}</td><td>${esc(row.survivor)}</td><td>${esc(row.median)}</td></tr>`).join(""),
      "</tbody></table></div>",
      `<p class="muted">${esc(report.crosscheck[0].note)}算法不同，差在假设，不是算错；选哪一档由经纪人和客户一起定。</p>`
    ].join("") : "";
    const sens = ((report.sensitivity || {}).rows || []).map((row) => `<li>${esc(row.detail)}</li>`).join("");
    const balance = report.balance_sheet || {};
    const cash = report.cashflow || {};
    const finance = balance.rows ? [
      "<h3>家庭资产负债与现金流</h3>",
      '<div class="cards">',
      '<article class="result-card"><h4>资产负债概览</h4>',
      balance.rows.map((row) => `<p><b>${esc(row.label)} ${esc(row.talk)}</b><br><small>${esc(row.note)}</small></p>`).join(""),
      `<p>${esc(balance.emergency_note)}</p><p>${esc(balance.debt_note)}</p></article>`,
      '<article class="result-card"><h4>现金流与保费预算</h4>',
      `<p>家庭年收入 <b>${esc(cash.income_talk)}</b>，年日常支出 <b>${esc(cash.living_talk)}</b>，房贷年供 <b>${esc(cash.mortgage_annual_talk)}</b>，年结余 <b>${esc(cash.surplus_talk)}</b>${cash.savings_rate ? "（储蓄率约 " + esc(cash.savings_rate) + "）" : ""}。</p>`,
      `<p>${esc(cash.surplus_note)}</p><p>${esc(cash.note)}</p></article>`,
      "</div>"
    ].join("") : "";
    const matrix = (report.coverage_matrix || []).length ? [
      "<h3>分险种缺口矩阵</h3>",
      '<div class="scroll"><table><thead><tr><th>成员</th><th>寿险缺口</th><th>重疾缺口</th><th>医疗核对</th><th>意外核对</th><th>失能</th></tr></thead><tbody>',
      report.coverage_matrix.map((row) => `<tr><td>${esc(row.label)}</td><td>${esc(row.life_gap)}</td><td>${esc(row.critical_gap)}</td><td>${esc(row.medical.text)}</td><td>${esc(row.accident.text)}</td><td>${esc(row.disability)}</td></tr>`).join(""),
      "</tbody></table></div>"
    ].join("") : "";
    const timeline = (report.timeline || []).length ? [
      "<h3>时间轴：缺口什么时候变</h3><ol class=\"timeline\">",
      report.timeline.map((row) => `<li><b>${esc(row.when)} · ${esc(row.title)}</b><br>${esc(row.detail)}</li>`).join(""),
      "</ol>"
    ].join("") : "";
    const actions = (report.action_plan || []).length ? [
      "<h3>优先级行动清单</h3><ol>",
      report.action_plan.map((row) => `<li><b>${esc(row.title)}（${esc(row.amount)}）</b>。${esc(row.detail)}</li>`).join(""),
      "</ol>"
    ].join("") : "";
    const agent = sessionPlan === "pro" ? [
      "<h3>智能体面谈助手（专业版）</h3>",
      "<h4>面谈提纲</h4><ol>",
      (report.meeting_guide || []).map((row) => `<li><b>${esc(row.step)}</b>：${esc(row.talk)}</li>`).join(""),
      "</ol><h4>常见异议应答</h4><ul>",
      (report.objections || []).map((row) => `<li>客户说「${esc(row.q)}」——${esc(row.a)}</li>`).join(""),
      "</ul><h4>年检与跟进</h4><ul>",
      (report.follow_up || []).map((line) => `<li>${esc(line)}</li>`).join(""),
      "</ul>"
    ].join("") : '<h3>智能体面谈助手</h3><p class="muted">面谈提纲、异议应答和年检跟进建议是专业版功能，升级后按这份报告自动生成。</p>';
    return [
      '<section class="rpt" id="report-detail"><h2>报告解读</h2>',
      finance,
      '<div class="cards">',
      report.death.map((row) => scene(row, "身故")).join(""),
      report.critical.map((row) => scene(row, "重疾")).join(""),
      "</div>",
      matrix,
      timeline,
      cross,
      actions,
      agent,
      "<h3>测算假设（都可以改）</h3><ul>",
      report.assumptions.map((line) => `<li>${esc(line)}</li>`).join(""),
      "</ul>",
      sens ? `<h3>假设变了，缺口怎么变</h3><ul>${sens}</ul>` : "",
      "<h3>这次没有计入的</h3><ul>",
      report.not_counted.map((line) => `<li>${esc(line)}</li>`).join(""),
      "</ul>",
      "<h3>结论与下一步</h3><ol>",
      report.next_steps.map((line) => `<li>${esc(line)}</li>`).join(""),
      "</ol></section>"
    ].join("");
  }

  function compareTalk(blocks) {
    const head = "<tr><th>成员</th>" + blocks.map((block) => `<th>${block.living_years} 年</th>`).join("") + "</tr>";
    const labels = blocks[0].rows.map((row) => row.label);
    const body = labels.map((label, index) => {
      const cells = blocks.map((block) => {
        const row = block.rows[index];
        const text = row.gap_talk_yuan || row.display;
        return `<td>${esc(text)}</td>`;
      }).join("");
      return `<tr><td>${esc(label)}</td>${cells}</tr>`;
    }).join("");
    return `<div class="scroll"><table><thead>${head}</thead><tbody>${body}</tbody></table></div><p class="muted">对照列使用沟通值。精确到分的数字在明细里。</p>`;
  }

  function assumptionList(result) {
    return "<ul>" + Object.values(result.assumptions).map((item) =>
      `<li>${esc(item.label)}：<span class="exact">${esc(item.value)}</span> <i class="pill">${esc(item.tag)}</i></li>`
    ).join("") + "</ul>";
  }

  function supportLines(result) {
    const lines = [];
    result.death.members.concat(result.critical.members).forEach((item) => {
      item.lines.forEach((line) => {
        lines.push(`<li>${esc(item.label)} · ${esc(line.label)} · 精确值 ${esc(line.exact_yuan)} 元</li>`);
      });
    });
    return lines.length ? `<ul>${lines.join("")}</ul>` : "<p>这一次没有可列出的分项。</p>";
  }

  function scenarioTable(title, members) {
    const rows = members.map((item) => {
      const exact = item.gap_exact_yuan ? `精确值 ${item.gap_exact_yuan} 元` : item.display;
      const talk = item.gap_talk_yuan ? `沟通值 ${item.gap_talk_yuan}` : "";
      return `<tr><td>${esc(item.label)}</td><td>${esc(title)}</td><td class="exact">${esc(exact)}</td><td class="exact">${esc(talk)}</td><td>${esc(statusText(item.status))}</td></tr>`;
    }).join("");
    const cards = members.map((item) => {
      const exact = item.gap_exact_yuan ? `精确值 ${item.gap_exact_yuan} 元` : item.display;
      const talk = item.gap_talk_yuan ? `沟通值 ${item.gap_talk_yuan}` : "没有沟通值";
      return `<article class="result-card"><h3>${esc(item.label)} · ${esc(title)}</h3><p class="exact">${esc(exact)}</p><p class="exact">${esc(talk)}</p><p>${esc(statusText(item.status))}</p></article>`;
    }).join("");
    return `<div class="only-wide scroll"><table><thead><tr><th>成员</th><th>情景</th><th>精确值</th><th>沟通值</th><th>结论</th></tr></thead><tbody>${rows}</tbody></table></div><div class="only-narrow cards">${cards}</div>`;
  }

  function compareTable(blocks) {
    const head = "<tr><th>成员</th>" + blocks.map((block) => `<th>${block.living_years} 年</th>`).join("") + "</tr>";
    const labels = blocks[0].rows.map((row) => row.label);
    const body = labels.map((label, index) => {
      const cells = blocks.map((block) => {
        const row = block.rows[index];
        if (!row.gap_exact_yuan) return `<td>${esc(row.display)}</td>`;
        return `<td class="exact">精确值 ${esc(row.gap_exact_yuan)} 元；沟通值 ${esc(row.gap_talk_yuan)}</td>`;
      }).join("");
      return `<tr><td>${esc(label)}</td>${cells}</tr>`;
    }).join("");
    const cards = labels.map((label, index) => {
      const lines = blocks.map((block) => {
        const row = block.rows[index];
        const text = row.gap_exact_yuan
          ? `精确值 ${row.gap_exact_yuan} 元；沟通值 ${row.gap_talk_yuan}`
          : row.display;
        return `<p><b>${block.living_years} 年</b> ${esc(text)}</p>`;
      }).join("");
      return `<article class="result-card"><h3>${esc(label)}</h3>${lines}</article>`;
    }).join("");
    return `<div class="only-wide scroll"><table><thead>${head}</thead><tbody>${body}</tbody></table></div><div class="only-narrow cards">${cards}</div><p class="muted">对照列不是另一份确认。确认只针对案例里保存的保障年数。</p>`;
  }

  function checklistTable(people) {
    return people.map((person) => {
      const items = person.items.map((item) => `${esc(item.label)}：${esc(item.status_label)}`).join("；");
      return `<p>${esc(person.label)}：${items}</p>`;
    }).join("");
  }

  function appendix(result) {
    const lines = [];
    result.death.members.concat(result.critical.members).forEach((item) => {
      lines.push(`${item.label}：${item.formula}`);
      item.lines.forEach((line) => lines.push(`${line.label} · 精确值 ${line.exact_yuan} 元 · ${line.note}`));
      if (item.gap_exact_yuan) lines.push(`最终缺口精确值 ${item.gap_exact_yuan} 元；沟通值 ${item.gap_talk_yuan}。`);
    });
    return `<pre class="appendix">${esc(lines.join("\n"))}</pre>`;
  }

  function confirmHtml() {
    const eligible = view && view.confirmation.eligible;
    const matched = view && state.confirmation && state.confirmation.input_hash === view.input_hash;
    let box = note.includes("失效")
      ? '<p class="bad">输入已改，确认已失效。请重新计算。</p>'
      : '<p class="warn">请先在「情景分析」里计算。修改输入后，旧的确认会失效。</p>';
    if (view && matched) box = `<p class="ok">确认仍然有效。经办人标记：${esc(state.confirmation.operator_label)}。记录留在这台浏览器里。</p>`;
    else if (view && !eligible) box = `<p class="bad">${esc(view.confirmation.reason)}</p>`;
    else if (view) box = "<p class=\"warn\">计算已完成。页面上的结果可以直接看。核对无误后，由经办人确认，才能导出 PDF。</p>";
    const logs = (state.local_log || []).slice().reverse().map((item) => `<li>${esc(formatLogTime(item.at))} ${esc(item.reason)}</li>`).join("");
    return [
      '<article class="card">',
      "<h2>确认与导出</h2>",
      box,
      '<fieldset class="field"><span>案例类型</span>',
      `<label><input type="radio" name="fictional" value="true"${state.fictional !== false ? " checked" : ""}> 虚构演示（免费）</label>`,
      `<label><input type="radio" name="fictional" value="false"${state.fictional === false ? " checked" : ""}> 真实客户（需登录）</label>`,
      "<p>真实客户请只用称呼，不填姓名、证件号、电话。</p></fieldset>",
      `<p id="credit-line">${esc(creditsText)}</p>`,
      orgBrand
        ? `<p>报告封面由机构统一设置，成员不能修改。当前机构是${esc(orgBrand.name)}。${orgBrand.role === "admin" || orgBrand.role === "supervisor" ? '<a href="/org">打开机构页</a>' : ""}</p>${orgBrand.contact ? `<p>封面联系方式：${esc(orgBrand.contact)}</p>` : ""}${orgBrand.compliance ? `<p>${esc(orgBrand.compliance)}</p>` : ""}`
        : [
          '<label class="field"><span>报告上的公司名称（最多 30 字，可不填）</span><input id="brand-firm" maxlength="30" value="' + esc(brandPack.firm || "") + '"></label>',
          '<label class="field"><span>报告标志（PNG 或 JPG，不超过 120KB）</span><input id="brand-logo" type="file" accept="image/png,image/jpeg"></label>',
          brandPack.logo ? '<p><button type="button" class="secondary" data-action="clear-brand">移除标志</button></p>' : "",
          brandPack.logo ? '<p><img alt="已选择的标志" src="' + esc(brandPack.logo) + '" style="height:40px;width:auto"></p>' : ""
        ].join(""),
      '<label class="field"><span>经办人标记（岗位或化名，不要填写客户姓名）</span><input id="operator" maxlength="20" placeholder="例如：王经理"></label>',
      '<p class="muted">报告首页为一页客户版，后面是供经纪人核对的测算明细。</p>',
      '<div class="toolbar">',
      '<button type="button" class="primary" data-action="confirm">确认本次结果</button>',
      '<button type="button" data-action="export-pdf">导出 PDF</button>',
      "</div>",
      "<h3>本机修改记录</h3>",
      "<p class=\"muted\">只方便你复盘，记录留在这台浏览器里，不会单独上传。</p>",
      `<ul class="log">${logs || "<li>还没有记录。</li>"}</ul>`,
      "</article>"
    ].join("");
  }

  // ZQ-07: 本机修改记录按北京时间显示（存储仍是 ISO UTC，旧记录也能正确显示）
  function formatLogTime(at) {
    const d = new Date(at);
    if (!at || Number.isNaN(d.getTime())) return at || "";
    const parts = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }).formatToParts(d);
    const get = (t) => (parts.find((x) => x.type === t) || {}).value || "";
    return get("year") + "-" + get("month") + "-" + get("day") + " " + get("hour") + ":" + get("minute") + ":" + get("second") + "（北京时间）";
  }

  // ---- 一问一答收集情况：缺什么问什么，一次一问，答不上标记待核实 ----
  function agentBox() {
    if (sessionPlan !== "pro") {
      return '<section class="agent-chat"><h2>一问一答收集情况</h2><p class="muted">不用填表：智能体一问一答问出家庭情况，问完自动生成报告。专业版功能。</p></section>';
    }
    if (!agent) {
      return '<section class="agent-chat"><h2>一问一答收集情况</h2>' +
        '<p class="muted">不用填表。智能体按缺口测算需要的信息一问一答：能点选就不打字，答不上来选「不清楚」，会标记待核实、不会猜。问完自动算出报告。只用称呼，不要写姓名、证件号、手机号。</p>' +
        '<button type="button" class="primary" data-action="agent-start">开始一问一答</button></section>';
    }
    const log = agent.log.map((row) => '<div class="' + row.who + '">' + esc(row.text) + "</div>").join("");
    let current = "";
    if (agent.current) {
      const q = agent.current;
      current = '<div class="q">' + esc(q.text) + "</div>" +
        '<div class="agent-opts">' + (q.options || []).map((opt, i) =>
          '<button type="button" class="secondary" data-action="agent-opt" data-i="' + i + '">' + esc(opt.label) + "</button>").join("") + "</div>" +
        (q.input ? '<p><input id="agent-input" inputmode="decimal" placeholder="' + esc(q.input) + '"> ' +
          '<button type="button" class="primary" data-action="agent-submit">就按这个</button></p>' : "") +
        '<p><button type="button" class="secondary" data-action="agent-skip">不清楚，先跳过</button> ' +
        '<button type="button" class="secondary" data-action="agent-restart">重新开始</button></p>' +
        '<p class="muted">还剩约 ' + agent.queue.length + ' 个问题</p>';
    } else if (agent.done) {
      current = '<p><b>问完了。</b>' + esc(agent.done) + '</p>' +
        '<p><button type="button" class="primary" data-action="agent-restart">再采一位客户</button></p>';
    }
    return '<section class="agent-chat"><h2>一问一答收集情况</h2><div class="agent-log">' + log + current + "</div></section>";
  }

  function agentMoney(field, wan) {
    field.status = "stated_pending";
    field.amount = String(wan);
    field.unit = "wan";
  }
  function agentUnknown(field) { field.status = "unknown"; delete field.amount; delete field.unit; }
  function agentAbsent(field) { field.status = "confirmed_absent"; delete field.amount; delete field.unit; }

  function moneyQuestion(text, field, chips) {
    return {
      text: text,
      options: chips.map((v) => ({ label: v + "万元", apply: () => agentMoney(field, v) }))
        .concat([{ label: "没有", apply: () => agentAbsent(field) }]),
      input: "或直接填万元数，如 23",
      applyInput: (v) => agentMoney(field, v),
      skip: () => agentUnknown(field)
    };
  }
  function coverQuestion(text, cover, chips) {
    const q = moneyQuestion(text, cover, chips);
    q.options = q.options.map((opt) => ({
      label: opt.label,
      apply: () => { opt.apply(); cover.term_end_age = { status: "unknown" }; }
    }));
    q.applyInput = (v) => { agentMoney(cover, v); cover.term_end_age = { status: "unknown" }; };
    return q;
  }
  function ageQuestion(member) {
    return {
      text: member.label + "今年多大？",
      options: [30, 35, 40, 45].map((v) => ({ label: v + "岁", apply: () => { member.age = v; } })),
      input: "或直接填年龄",
      applyInput: (v) => { member.age = Math.round(v); },
      skip: () => {}
    };
  }

  function agentBuildQueue() {
    const queue = [];
    const adults = state.members.filter((m) => m.role !== "child");
    const children = state.members.filter((m) => m.role === "child");
    adults.forEach((m) => {
      queue.push(ageQuestion(m));
      queue.push(moneyQuestion(m.label + "一年收入大概多少？（税前到手都可以，先按口述记，面谈时再核对）", m.annual_income, [10, 15, 20, 30, 50]));
    });
    children.forEach((m) => {
      queue.push(ageQuestion(m));
      queue.push(moneyQuestion(m.label + "一年教育支出大概多少？（学费加培训，不含日常吃穿）", m.education_annual, [1, 2, 3, 5]));
    });
    queue.push(moneyQuestion("这个家一年日常支出大概多少？（吃穿住行，不含房贷月供和教育）", state.household.living_expense, [8, 12, 16, 20, 30]));
    queue.push({
      text: "家里有房贷吗？",
      options: [
        { label: "有房贷", apply: () => {}, then: () => [
          moneyQuestion("房贷本金还剩多少？", state.household.mortgage_balance, [50, 90, 150, 250]),
          { text: "每月月供多少？",
            options: [3000, 5000, 7000, 10000].map((v) => ({ label: v + "元", apply: () => {
              state.household.mortgage_payment_monthly = { status: "stated_pending", amount: String(v), unit: "yuan" };
              state.household.living_includes_mortgage_payment = "no";
            } })),
            input: "或直接填月供元数",
            applyInput: (v) => {
              state.household.mortgage_payment_monthly = { status: "stated_pending", amount: String(Math.round(v)), unit: "yuan" };
              state.household.living_includes_mortgage_payment = "no";
            },
            skip: () => agentUnknown(state.household.mortgage_payment_monthly) }
        ] },
        { label: "没有房贷", apply: () => {
          agentAbsent(state.household.mortgage_balance);
          agentAbsent(state.household.mortgage_payment_monthly);
          state.household.living_includes_mortgage_payment = "no";
        } }
      ],
      skip: () => { agentUnknown(state.household.mortgage_balance); agentUnknown(state.household.mortgage_payment_monthly); }
    });
    queue.push(moneyQuestion("房贷之外还有其他借款吗？有的话本金多少？", state.household.other_debt, [5, 10, 20]));
    queue.push(moneyQuestion("家里能马上动用的存款大概多少？（不算房子）", state.household.liquid_assets, [5, 15, 30, 50, 100]));
    adults.forEach((m) => {
      queue.push(coverQuestion(m.label + "现在有寿险吗？身故保额多少？", m.life, [30, 50, 100, 200]));
      queue.push(coverQuestion(m.label + "现在有重疾险吗？保额多少？", m.critical, [10, 30, 50, 100]));
      queue.push({
        text: m.label + "有住院医疗险吗？（百万医疗这类）",
        options: [
          { label: "有", apply: () => { m.medical.inpatient = "confirmed"; } },
          { label: "没有", apply: () => { m.medical.inpatient = "confirmed_absent"; } }
        ],
        skip: () => { m.medical.inpatient = "unknown"; }
      });
      queue.push({
        text: m.label + "有意外险吗？",
        options: [
          { label: "有", apply: () => { m.accident.death = "confirmed"; m.accident.disability = "confirmed"; } },
          { label: "没有", apply: () => { m.accident.death = "confirmed_absent"; m.accident.disability = "confirmed_absent"; } }
        ],
        skip: () => { m.accident.death = "unknown"; m.accident.disability = "unknown"; }
      });
    });
    return queue;
  }

  function agentStart() {
    agent = { log: [], queue: [], current: null, done: "" };
    agent.current = {
      text: "先说说这个家的构成，我按构成往下问。",
      options: [
        ["夫妻有孩", ["self", "spouse", "child"]],
        ["夫妻无孩", ["self", "spouse"]],
        ["单身", ["self"]],
        ["单亲有孩", ["self", "child"]],
        ["三代同堂", ["self", "spouse", "child", "other"]]
      ].map(([label, roles]) => ({
        label: label,
        apply: () => {
          const members = [];
          roles.forEach((role) => members.push(newMember(role, defaultLabel(role, members), role === "child" ? 6 : 35, members)));
          state.members = members;
          state.title = "智能体采集案例";
          state.fictional = false;
          state.confirmation = null;
          state.household.living_includes_education = "no";
          agentAbsent(state.household.liquid_earmarked);
        },
        then: () => agentBuildQueue()
      })),
      skip: () => {}
    };
    render();
  }

  function agentAdvance(answerLabel) {
    if (agent.current) agent.log.push({ who: "q", text: agent.current.text });
    if (answerLabel) agent.log.push({ who: "a", text: answerLabel });
    agent.current = agent.queue.shift() || null;
    if (!agent.current) {
      const pending = [];
      const scan = (field, label) => { if (field && field.status === "unknown") pending.push(label); };
      scan(state.household.living_expense, "日常支出");
      scan(state.household.mortgage_balance, "房贷本金");
      scan(state.household.liquid_assets, "可变现资产");
      state.members.forEach((m) => {
        if (m.role !== "child") scan(m.annual_income, m.label + "年收入");
        scan(m.life, m.label + "身故保障");
        scan(m.critical, m.label + "重疾保障");
      });
      agent.done = pending.length
        ? "还有 " + pending.length + " 项不清楚（" + pending.join("、") + "），已标记待核实、没有猜。先按已问到的算，面谈时补齐再重算。"
        : "关键信息都问到了，正在生成报告。数字是口述待确认，面谈时逐项核对。";
      state.local_log.push({ at: new Date().toISOString(), reason: "一问一答收集情况完成" });
      persist();
      panel = "analysis";
      render();
      calculate();
      return;
    }
    render();
  }

  function nlBox() {
    const privacy = "专业版使用一句话生成时，输入文字会发送至第三方大模型服务（DeepSeek）用于识别字段；手动填表不会发送。请不要写姓名、身份证号、手机号，只用称呼。";
    if (sessionPlan !== "pro") {
      return '<p class="nl-box">一句话生成需专业版。</p>';
    }
    return [
      '<div class="nl-box">',
      '<label for="nl-text">一句话生成报告</label>',
      '<textarea id="nl-text" maxlength="500" placeholder="例如：我35岁年收30万，老婶33岁，孩子5岁，房贷90万"></textarea>',
      `<p class="muted">${privacy}</p>`,
      '<button type="button" class="secondary" data-action="nl-fill">识别并填入</button>',
      "</div>"
    ].join("");
  }

  function aiPill(path) {
    return aiMarks.indexOf(path) >= 0 ? '<i class="ai-pill">AI 识别，请核对</i>' : "";
  }

  function moneyField(path, label, field) {
    const hidden = field.status === "unknown" || field.status === "confirmed_absent";
    return `<div class="field${aiMarks.indexOf(path) >= 0 ? " ai-field" : ""}"><span>${esc(label)} ${statusPill(field.status)} ${aiPill(path)}</span>
      <select class="status ${statusClass(field.status)}" data-bind="${path}.status" data-label="${esc(label)}">${options(STATUSES, field.status)}</select>
      <div class="more"${hidden ? " hidden" : ""}>
        <input data-bind="${path}.amount" data-label="${esc(label)}" inputmode="decimal" value="${esc(field.amount || "")}">
        <select data-bind="${path}.unit" data-label="${esc(label)}">
          <option value="yuan"${field.unit === "wan" ? "" : " selected"}>元</option>
          <option value="wan"${field.unit === "wan" ? " selected" : ""}>万元</option>
        </select>
      </div>
    </div>`;
  }

  function coverField(index, key, label, field) {
    const hidden = field.status === "unknown" || field.status === "confirmed_absent";
    const mode = termMode(field.term_end_age);
    const endAge = field.term_end_age && field.term_end_age.value != null ? field.term_end_age.value : "";
    const termHidden = hidden || mode === "unknown" || mode === "lifelong";
    return `<div class="field wide"><span>${esc(label)} ${statusPill(field.status)}</span>
      <select class="status ${statusClass(field.status)}" data-bind="members.${index}.${key}.status" data-label="${esc(label)}">${options(STATUSES, field.status)}</select>
      <div class="more"${hidden ? " hidden" : ""}>
        <input data-bind="members.${index}.${key}.amount" data-label="${esc(label)}" inputmode="decimal" value="${esc(field.amount || "")}">
        <select data-bind="members.${index}.${key}.unit" data-label="${esc(label)}">
          <option value="yuan"${field.unit === "wan" ? "" : " selected"}>元</option>
          <option value="wan"${field.unit === "wan" ? " selected" : ""}>万元</option>
        </select>
        <select data-term="members.${index}.${key}" data-label="${esc(label)}期限">
          ${options([["unknown", "期限未知"], ["confirmed", "已确认止期年龄"], ["stated_pending", "口述待确认止期"], ["lifelong", "已确认不设止期"]], mode)}
        </select>
        <input data-term-age="members.${index}.${key}" data-label="${esc(label)}止期" inputmode="numeric" value="${esc(endAge)}" ${termHidden ? "hidden" : ""}>
      </div>
    </div>`;
  }

  function checkGrid(index, group, items, values) {
    return '<div class="grid">' + items.map(([key, label]) => {
      return `<label class="field"><span>${esc(label)} ${statusPill(values[key])}</span><select class="status ${statusClass(values[key])}" data-bind="members.${index}.${group}.${key}" data-label="${esc(label)}">${options(STATUSES, values[key])}</select></label>`;
    }).join("") + "</div>";
  }

  function textField(path, label, value, placeholder) {
    return `<label class="field"><span>${esc(label)}</span><input data-bind="${path}" data-label="${esc(label)}" value="${esc(value)}" placeholder="${esc(placeholder || "")}"></label>`;
  }

  function numberField(path, label, value) {
    return `<label class="field"><span>${esc(label)} <span class="tag">演示假设</span></span><input data-bind="${path}" data-label="${esc(label)}" inputmode="numeric" value="${esc(value)}"></label>`;
  }

  function triField(path, label, value) {
    return `<label class="field"><span>${esc(label)}</span><select data-bind="${path}" data-label="${esc(label)}">${options(TRI, value)}</select></label>`;
  }

  function options(pairs, current) {
    return pairs.map(([value, label]) => `<option value="${value}"${String(value) === String(current) ? " selected" : ""}>${esc(label)}</option>`).join("");
  }

  function termMode(term) {
    if (!term || term.status === "unknown") return "unknown";
    if (term.lifelong) return "lifelong";
    return term.status;
  }

  function onField(event) {
    const el = event.target;
    if (el.dataset.swap) {
      const box = el.closest(".ref-swap");
      const manual = box ? box.querySelector("[data-manual]") : null;
      if (manual) manual.hidden = el.value !== "manual";
      return;
    }
    if (el.dataset.priority != null) {
      writePriority(el);
      dirty(el.dataset.part === "client_note" ? "客户说明" : "优先事项", event.type === "change");
      return;
    }
    if (el.dataset.term) {
      writeTerm(el.dataset.term, el.value, termAgeValue(el.dataset.term));
      dirty(el.dataset.label || "保障期限", true);
      if (event.type === "change") render();
      return;
    }
    if (el.dataset.termAge) {
      writeTerm(el.dataset.termAge, termMode(getPath(state, el.dataset.termAge + ".term_end_age")), el.value);
      dirty(el.dataset.label || "止期年龄", event.type === "change");
      return;
    }
    if (!el.dataset.bind) return;
    aiMarks = aiMarks.filter((path) => path !== el.dataset.bind && path.indexOf(el.dataset.bind + ".") !== 0);
    setPath(state, el.dataset.bind, cast(el));
    if (el.dataset.bind.endsWith(".status")) ensureUnit(el.dataset.bind.replace(/\.status$/, ""));
    dirty(el.dataset.label || "一项输入", event.type === "change");
    if (event.type === "change" && (el.dataset.bind.endsWith(".status") || el.dataset.bind.endsWith(".role"))) render();
  }

  function termAgeValue(path) {
    const input = app.querySelector(`[data-term-age="${path}"]`);
    return input ? input.value : "";
  }

  function writeTerm(path, mode, age) {
    const cover = getPath(state, path);
    if (!cover || typeof cover !== "object") return;
    if (mode === "unknown") cover.term_end_age = { status: "unknown" };
    else if (mode === "lifelong") cover.term_end_age = { status: "confirmed", lifelong: true };
    else cover.term_end_age = { status: mode, value: age === "" ? "" : Number(age) };
  }

  function ensureUnit(path) {
    const field = getPath(state, path);
    if (!field || typeof field !== "object" || !("status" in field)) return;
    if ((field.status === "confirmed" || field.status === "stated_pending") && !field.unit) field.unit = "yuan";
  }

  function dirty(label, writeLog) {
    const had = !!state.confirmation;
    state.confirmation = null;
    view = null;
    state.local_log = state.local_log || [];
    if (writeLog) {
      state.local_log.push({ at: new Date().toISOString(), reason: "修改了" + label });
      state.local_log = state.local_log.slice(-40);
    }
    note = had ? "输入已改，确认已失效。请重新计算。" : "输入已改，请重新计算。";
    persist();
    const status = document.getElementById("status-note");
    if (status) status.textContent = note;
    const box = document.getElementById("result");
    if (box) {
      box.innerHTML = had
        ? '<article class="card"><p class="bad">输入已改，确认已失效。之前的数字已撤下，请重新计算。</p></article>'
        : '<article class="card"><p>输入已改，之前的数字已撤下。请重新计算。未知项不会被当成 0。</p></article>';
    }
  }

  function onClick(event) {
    const button = event.target.closest("button");
    if (!button) return;
    const action = button.dataset.action;
    if (action === "panel") {
      panel = button.dataset.panel;
      sceneAnchor = button.dataset.anchor || "";
      if (!note.includes("失效")) note = "";
      render();
      if (sceneAnchor) {
        const node = document.getElementById(sceneAnchor);
        if (node) node.scrollIntoView({ block: "start" });
      }
    } else if (action === "pane") {
      mobilePane = button.dataset.pane;
      render();
    } else if (action === "focus") {
      focusId = button.dataset.id;
      mobilePane = "detail";
      render();
    } else if (action === "add-priority") {
      addPriority(button.dataset.template || "");
    } else if (action === "move") {
      movePriority(button.dataset.id, button.dataset.dir);
    } else if (action === "filter") {
      priorityFilter[button.dataset.key] = button.dataset.value;
      render();
    } else if (action === "add") {
      state.members.push(newMember("spouse", defaultLabel("spouse", state.members), 36, state.members));
      dirty("成员名单", true);
      render();
    } else if (action === "remove") {
      state.members.splice(Number(button.dataset.index), 1);
      dirty("成员名单", true);
      render();
    } else if (action === "visit") {
      const item = (state.priorities || []).find((row) => row.id === button.dataset.id);
      if (!item) return;
      item.visit_log = item.visit_log || [];
      item.visit_log.push({ date: new Date().toISOString().slice(0, 10), conclusion: "已记录本次结论", change: "经办人补充复盘" });
      dirty("复盘记录", true);
      render();
    } else if (action === "next") {
      panel = "analysis";
      calculate();
    } else if (action === "detail") {
      const node = document.getElementById("calc-detail");
      if (node) {
        node.open = true;
        node.scrollIntoView({ block: "start" });
      }
    } else if (action === "compare-jump") {
      const node = document.getElementById("scene-compare");
      if (node) node.scrollIntoView({ block: "start" });
    } else if (action === "years") {
      state.assumptions.living_years = Number(button.dataset.years);
      yearsFeedback = state.assumptions.living_years;
      persist();
      calculate();
    } else if (action === "assumptions") {
      const node = document.getElementById("assumptions");
      if (node) node.scrollIntoView({ block: "start" });
    } else if (action === "demo") {
      loadDemo(button.dataset.id);
    } else if (action === "export") {
      exportCase();
    } else if (action === "import") {
      document.getElementById("import-file").click();
    } else if (action === "clear") {
      clearCase();
    } else if (action === "calc") {
      calculate();
    } else if (action === "confirm") {
      confirmCase();
    } else if (action === "export-pdf") {
      downloadPdf();
    } else if (action === "save-pick") {
      savePick(button);
    } else if (action === "nl-fill") {
      fillFromSentence();
    } else if (action === "agent-start" || action === "agent-restart") {
      agentStart();
    } else if (action === "agent-opt") {
      const opt = agent && agent.current && (agent.current.options || [])[Number(button.dataset.i)];
      if (opt) {
        opt.apply();
        if (opt.then) agent.queue = opt.then().concat(agent.queue);
        persist();
        agentAdvance(opt.label);
      }
    } else if (action === "agent-skip") {
      if (agent && agent.current) {
        if (agent.current.skip) agent.current.skip();
        persist();
        agentAdvance("不清楚，先跳过");
      }
    } else if (action === "agent-submit") {
      const box = document.getElementById("agent-input");
      const value = box ? Number(box.value) : NaN;
      if (agent && agent.current && agent.current.applyInput && isFinite(value) && value >= 0) {
        agent.current.applyInput(value);
        persist();
        agentAdvance(String(value));
      } else {
        note = "请填一个数字，或者选「不清楚，先跳过」。";
        render();
      }
    } else if (action === "clear-brand") {
      brandPack.logo = "";
      saveBrand();
      render();
    } else if (action === "sheet-new") {
      createSheet();
    } else if (action === "sheet-refresh") {
      refreshSheets(true);
    } else if (action === "sheet-qr") {
      showQr(button.dataset.token, button.dataset.path);
    } else if (action === "qr-save") {
      saveQr();
    } else if (action === "copy-link") {
      copyLink();
    } else if (action === "sheet-review") {
      openReview(button.dataset.token);
    } else if (action === "sheet-import") {
      importSheet();
    } else if (action === "stencil-open") {
      openStencils();
    } else if (action === "stencil-apply") {
      applyStencil(button.dataset.id);
    }
  }

  function sampleBanner() {
    if (!String(state.title || "").startsWith("示例假设")) return "";
    return '<p class="demo-note">这是示例假设，供修改后讨论。不是某位真实客户的资料。</p>';
  }

  function knowBox() {
    if (sessionPlan !== "pro") {
      return '<section class="know-box" id="know-client"><h2>了解客户</h2><p>了解客户需专业版。</p></section>';
    }
    const rows = sheetItems();
    return [
      '<section class="know-box" id="know-client">',
      "<h2>了解客户</h2>",
      '<p class="muted">客户问卷由你自己发给客户，本站不代发。答案暂时存在服务器，导入后立即删除，最长 7 天。工作台里的案例仍保存在这台浏览器。</p>',
      '<p class="know-actions"><button type="button" class="secondary" data-action="sheet-new">生成客户问卷链接</button>',
      '<button type="button" class="secondary" data-action="sheet-refresh">刷新问卷</button>',
      '<button type="button" class="secondary" data-action="stencil-open">同类客户模板</button></p>',
      qrPanel(),
      rows ? `<ul class="know-list">${rows}</ul>` : '<p class="muted">还没有问卷链接。</p>',
      know.review ? reviewHtml() : "",
      know.picker ? pickerHtml() : "",
      "</section>"
    ].join("");
  }

  function reviewHtml() {
    const lines = (know.review.review || []).map((line) =>
      `<li>${esc(line.who)} · ${esc(line.field)}：${esc(line.value)}</li>`).join("");
    const ages = (know.review.needs_age || []).map((item) =>
      `<label class="field"><span>${esc(item.label)}的年龄</span><input data-age="${esc(String(item.index))}" inputmode="decimal" maxlength="3" placeholder="请填写，不会预填 0"></label>`).join("");
    return [
      '<article class="ref-card" id="know-review">',
      "<h3>核对客户问卷</h3>",
      "<p>请核对后再写入工作台。不清楚的项不会被当成 0。写入后，服务器上的问卷会立即删除。</p>",
      ages,
      '<p><button type="button" class="primary" data-action="sheet-import">写入工作台</button></p>',
      `<ul class="know-list">${lines}</ul>`,
      "</article>"
    ].join("");
  }

  function pickerHtml() {
    const cards = (know.stencils || []).map((item) => [
      '<article class="ref-card">',
      `<h3>${esc(item.title)}</h3>`,
      `<p>${esc(item.blurb)}</p>`,
      `<button type="button" class="secondary" data-action="stencil-apply" data-id="${esc(item.id)}">打开这份示例</button>`,
      "</article>"
    ].join(""));
    return `<div class="ref-grid" id="stencil-picker">${cards.join("")}</div>`;
  }

  function sheetClock(value) {
    const match = String(value || "").replace("T", " ").match(/(\d{2}:\d{2})/);
    return match ? match[1] : "";
  }

  function sheetItems() {
    return (know.sheets || []).map((sheet, index) => {
      const stateText = sheet.status || (sheet.submitted ? "已提交，待导入" : "等待客户填写");
      const when = sheetClock(sheet.created_at);
      const line = `第 ${index + 1} 份问卷：${stateText}${when ? "（二维码生成于 " + when + "）" : ""}`;
      const button = sheet.submitted
        ? `<button type="button" class="secondary" data-action="sheet-review" data-token="${esc(sheet.token)}">核对并导入</button>`
        : `<button type="button" class="secondary" data-action="sheet-qr" data-token="${esc(sheet.token)}" data-path="${esc(sheet.path || "")}">二维码</button>`;
      return `<li><p class="sheet-line">${esc(line)}</p>${button}</li>`;
    }).join("");
  }

  function qrPanel() {
    if (!know.link || !know.qrToken) return "";
    const src = "/api/gap/discoveries/" + encodeURIComponent(know.qrToken) + "/qr";
    return [
      '<div class="know-qr" id="know-qr">',
      `<img alt="问卷二维码" src="${esc(src)}">`,
      "<p class=\"know-hint\">可把二维码图片或链接发到客户微信，客户在微信里填写提交。</p>",
      '<p class="know-actions">',
      '<button type="button" class="secondary" data-action="qr-save">保存二维码图片</button>',
      '<button type="button" class="secondary" data-action="copy-link">复制链接</button>',
      "</p>",
      `<p class="know-link">问卷链接<code>${esc(know.link)}</code></p>`,
      "</div>"
    ].join("");
  }

  function showQr(token, path) {
    if (!token || !path) return;
    know.qrToken = token;
    know.link = location.origin + path;
    know.picker = false;
    render();
    const node = document.getElementById("know-qr");
    if (node) node.scrollIntoView({ block: "nearest" });
  }

  async function loadSheets() {
    await refreshSheets(true);
  }

  async function refreshSheets(redraw) {
    let next = null;
    try {
      const response = await fetch("/api/gap/discoveries");
      const data = await response.json();
      if (response.ok && data.ok) next = data.sheets || [];
    } catch (err) {
      if (redraw) {
        know.sheets = [];
        render();
      }
      return;
    }
    if (next === null) {
      if (redraw) {
        know.sheets = [];
        render();
      }
      return;
    }
    const changed = JSON.stringify(next) !== JSON.stringify(know.sheets);
    if (!changed && !redraw) return;
    const focused = document.activeElement && document.activeElement.closest && document.activeElement.closest("input, textarea, select");
    if (!redraw && (know.review || focused)) return;
    know.sheets = next;
    const list = document.querySelector("#know-client .know-list");
    if (!redraw && list) {
      list.innerHTML = sheetItems();
      return;
    }
    render();
  }

  async function saveQr() {
    if (!know.qrToken) return;
    const response = await fetch("/api/gap/discoveries/" + encodeURIComponent(know.qrToken) + "/qr?download=1");
    if (!response.ok) {
      note = "二维码没有保存。";
      render();
      return;
    }
    const blob = await response.blob();
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "zhiquan-questionnaire-qr.png";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1500);
  }

  async function copyLink() {
    if (!know.link) return;
    try {
      await navigator.clipboard.writeText(know.link);
      note = "链接已复制。";
    } catch (err) {
      note = "请选中下面的链接复制。";
    }
    render();
  }

  async function createSheet() {
    const response = await fetch("/api/gap/discoveries", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}"
    });
    const data = await response.json();
    if (!response.ok || !data.ok) {
      note = data.message || "问卷链接没有生成。";
      render();
      return;
    }
    know.qrToken = (data.path || "").split("/").pop();
    know.link = data.path ? (location.origin + data.path) : "";
    know.picker = false;
    await loadSheets();
    note = "链接已生成。请自行发给客户，本站不代发。";
    render();
  }

  async function openReview(token) {
    const response = await fetch("/api/gap/discoveries/" + encodeURIComponent(token));
    const data = await response.json();
    if (!response.ok || !data.ok) {
      note = data.message || "没有可导入的问卷。";
      render();
      return;
    }
    know.review = data;
    know.reviewToken = token;
    know.picker = false;
    render();
    const node = document.getElementById("know-review");
    if (node) node.scrollIntoView({ block: "start" });
  }

  async function importSheet() {
    const ages = {};
    document.querySelectorAll("[data-age]").forEach((input) => {
      if (String(input.value || "").trim()) ages[input.dataset.age] = String(input.value).trim();
    });
    const response = await fetch("/api/gap/discoveries/" + encodeURIComponent(know.reviewToken) + "/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ages: ages })
    });
    const data = await response.json();
    if (!response.ok || !data.ok) {
      if (data.review) know.review = data;
      note = data.message || "还没有写入工作台。";
      render();
      return;
    }
    state = data.case;
    state.local_log = [{ at: new Date().toISOString(), reason: "导入客户问卷" }];
    state.confirmation = null;
    view = null;
    panel = "overview";
    aiMarks = [];
    know.review = null;
    know.reviewToken = "";
    persist();
    note = data.message || "已导入。请核对后再计算。";
    await loadSheets();
  }

  async function openStencils() {
    const response = await fetch("/api/gap/stencils");
    const data = await response.json();
    if (!response.ok || !data.ok) {
      note = data.message || "模板没有打开。";
      render();
      return;
    }
    know.stencils = data.stencils || [];
    know.picker = true;
    know.review = null;
    render();
    const node = document.getElementById("stencil-picker");
    if (node) node.scrollIntoView({ block: "start" });
  }

  async function applyStencil(id) {
    const response = await fetch("/api/gap/stencils/" + encodeURIComponent(id));
    const data = await response.json();
    if (!response.ok || !data.ok || !data.case) {
      note = data.message || "模板没有打开，当前案例未改动。";
      render();
      return;
    }
    state = data.case;
    state.local_log = [{ at: new Date().toISOString(), reason: "载入示例假设" }];
    state.confirmation = null;
    view = null;
    panel = "overview";
    aiMarks = [];
    know.picker = false;
    persist();
    note = data.note || "已打开示例假设。请修改后再计算。";
    render();
  }

  document.addEventListener("change", (event) => {
    if (!event.target || event.target.id !== "import-file") return;
    const picked = event.target.files && event.target.files[0];
    event.target.value = "";
    if (picked) importFile(picked);
  });

  async function loadDemo(id) {
    try {
      const response = await fetch("/api/gap/demos/" + id);
      const data = await response.json();
      if (!response.ok || !data.ok) {
        note = "虚构案例没有打开，当前案例未改动。";
        render();
        return;
      }
      state = data.case;
      state.local_log = [{ at: new Date().toISOString(), reason: "载入虚构案例" }];
      state.confirmation = null;
      view = null;
      panel = "analysis";
      persist();
      await calculate();
      return;
    } catch (err) {
      note = "虚构案例没有打开，当前案例未改动。";
      render();
    }
  }

  function exportCase() {
    const blob = new Blob([JSON.stringify(state, null, 2)], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "zhiquan-gap-case.json";
    link.click();
    URL.revokeObjectURL(link.href);
    note = "案例文件已导出。本机保存不会自动跨设备同步，请导出备份。";
    const status = document.getElementById("status-note");
    if (status) status.textContent = note;
  }

  async function importFile(file) {
    if (!file) return;
    let text = "";
    try {
      text = await file.text();
      JSON.parse(text);
    } catch (err) {
      note = "导入失败，原有案例未改动。";
      render();
      return;
    }
    let parsed;
    try {
      parsed = JSON.parse(text);
    } catch (err) {
      note = "导入失败，原有案例未改动。";
      render();
      return;
    }
    const payload = parsed.case && !parsed.schema ? parsed.case : parsed;
    try {
      const response = await fetch("/api/gap/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ case: payload })
      });
      const data = await response.json();
      if (!response.ok || !data.ok) {
        note = "导入失败，原有案例未改动。" + ((data.errors || []).join(""));
        render();
        return;
      }
    } catch (err) {
      note = "没有完成校验，原有案例未改动。";
      render();
      return;
    }
    state = payload;
    state.local_log = Array.isArray(state.local_log) ? state.local_log : [];
    state.local_log.push({ at: new Date().toISOString(), reason: "导入案例文件" });
    view = null;
    note = "已导入。请重新计算。如果导入内容和现在的输入对不上，需要重新确认后才能导出。";
    persist();
    render();
  }

  function clearCase() {
    if (!window.confirm("清除这台浏览器里的案例、确认和修改记录？本机保存不会自动跨设备同步，清除后只能靠已导出的文件找回。")) return;
    const warning = window.GapStore.remove();
    if (warning) note = warning;
    state = blank();
    view = null;
    note = "本机案例已清除。";
    render();
  }

  async function calculate() {
    note = "正在计算…";
    render();
    try {
      const response = await fetch("/api/gap/calculate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ case: state })
      });
      const data = await response.json();
      if (!response.ok || !data.ok) {
        note = (data.errors || [data.message || "这次没有完成。"]).join("");
        view = null;
        render();
        return;
      }
      view = data.result;
      if (state.confirmation && state.confirmation.input_hash !== view.input_hash) {
        state.confirmation = null;
        note = "确认已失效。数字已按当前输入更新。";
      } else if (state.confirmation) {
        note = "确认仍然有效。";
      } else {
        note = view.confirmation.eligible ? "计算完成。可以在下一步确认。" : view.confirmation.reason;
      }
      if (yearsFeedback) {
        const first = (view.death.members || []).filter((row) => row.gap_talk_yuan)[0];
        const other = (view.compare || []).filter((row) => row.living_years !== yearsFeedback)[0];
        const otherRow = other && first ? (other.rows || []).filter((row) => row.label === first.label)[0] : null;
        note = "已改成 " + yearsFeedback + " 年并重新计算。" + (first
          ? first.label + "家庭责任缺口 " + first.gap_talk_yuan + (otherRow && otherRow.gap_talk_yuan
            ? (otherRow.gap_talk_yuan === first.gap_talk_yuan
              ? "，和 " + other.living_years + " 年时一样（日常支出已被另一份收入覆盖，改年数不影响这一项）。"
              : "，" + other.living_years + " 年时是 " + otherRow.gap_talk_yuan + "。")
            : "。")
          : "");
        yearsFeedback = 0;
        sceneAnchor = "result";
      }
      persist();
      panel = "analysis";
      render();
      if (sceneAnchor) {
        const node = document.getElementById(sceneAnchor);
        if (node) node.scrollIntoView({ block: "start" });
      }
    } catch (err) {
      note = "这次没有完成。";
      render();
    }
  }

  function confirmCase() {
    if (!view) {
      note = "请先计算。";
      render();
      return;
    }
    const label = (document.getElementById("operator").value || "").trim();
    if (!label || label.length > 20) {
      note = "请填写 20 字以内的岗位或化名。";
      render();
      return;
    }
    if (!view.confirmation.eligible) {
      note = view.confirmation.reason;
      render();
      return;
    }
    state.confirmation = { input_hash: view.input_hash, operator_label: label };
    state.local_log.push({ at: new Date().toISOString(), reason: "经办人确认了当前输入" });
    note = "已在本机记下确认。可以导出 PDF。修改任何输入都会使确认失效。";
    persist();
    render();
  }

  async function fillFromSentence() {
    const box = document.getElementById("nl-text");
    const text = box ? box.value.trim() : "";
    if (!text) {
      note = "请写一句描述。";
      render();
      return;
    }
    try {
      const response = await fetch("/api/gap/nl", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: text, fictional: state.fictional !== false })
      });
      const data = await response.json();
      if (!response.ok || !data.ok) {
        note = data.message || "这次没有识别成表格。";
        render();
        return;
      }
      state = data.case;
      view = null;
      aiMarks = data.highlights || [];
      panel = "overview";
      note = "AI 识别，请核对。核对后再计算。" + ((data.followup_questions || []).length
        ? "还差 " + data.followup_questions.length + " 项没问到：" + data.followup_questions.join(" ") + "可以用上面的一问一答收集情况逐项补，或直接在表单里改。"
        : "关键信息都识别到了。");
      persist();
      render();
    } catch (err) {
      note = "这次没有识别成表格。";
      render();
    }
  }

  async function savePick(button) {
    const box = button.closest(".ref-swap");
    if (!box) return;
    const select = box.querySelector("[data-swap]");
    const chosen = select ? select.value : "";
    const body = { member_id: box.dataset.member, kind: box.dataset.kind, mode: chosen === "" ? "clear" : (chosen === "manual" ? "manual" : "catalog") };
    if (body.mode === "catalog") body.product_id = chosen;
    if (body.mode === "manual") {
      box.querySelectorAll("[data-pick]").forEach((input) => { body[input.dataset.pick] = input.value; });
    }
    try {
      const response = await fetch("/api/gap/product-pick", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
      const data = await response.json();
      if (!response.ok || !data.ok) {
        note = data.message || "没有保存。";
        render();
        return;
      }
      note = body.mode === "clear" ? "已恢复自动匹配。" : "已换成机构自选。";
      await calculate();
    } catch (err) {
      note = "没有保存。";
      render();
    }
  }

  async function downloadPdf() {
    if (!view) {
      note = "请先计算，再导出 PDF。";
      render();
      return;
    }
    if (!state.confirmation || state.confirmation.input_hash !== view.input_hash) {
      note = "请先由经办人确认，再导出 PDF。";
      render();
      return;
    }
    const body = { case: state, draft: false, confirmation: state.confirmation };
    if (brandPack.firm || brandPack.logo) body.brand = { firm: brandPack.firm || "", logo: brandPack.logo || "" };
    try {
      const response = await fetch("/api/gap/pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
      const type = response.headers.get("Content-Type") || "";
      if (!response.ok || type.indexOf("pdf") === -1) {
        const data = await response.json();
        note = data.message || "没有生成 PDF。";
        render();
        return;
      }
      const blob = await response.blob();
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = "zhiquan-gap-report.pdf";
      link.click();
      URL.revokeObjectURL(link.href);
    } catch (err) {
      note = "没有生成 PDF。";
      render();
    }
  }

  function statusClass(status) {
    return "st-" + (status || "unknown");
  }

  function statusPill(status) {
    const label = (STATUSES.find((item) => item[0] === status) || ["", status])[1];
    return `<i class="pill ${statusClass(status)}">${esc(label)}</i>`;
  }

  function statusText(status) {
    return { complete: "已算出", provisional: "暂定", blocked: "待核实", not_applicable: "不适用" }[status] || status;
  }

  function cast(el) {
    const bind = el.dataset.bind || "";
    if (el.tagName === "SELECT") return el.value;
    if (bind.endsWith(".age") || bind.endsWith(".living_years") || bind.endsWith(".education_end_age") || bind.endsWith(".ci_income_years") || bind.endsWith(".value")) {
      return el.value === "" ? "" : Number(el.value);
    }
    return el.value;
  }

  function setPath(obj, path, value) {
    const parts = path.split(".");
    let cur = obj;
    for (let i = 0; i < parts.length - 1; i += 1) cur = cur[keyOf(parts[i])];
    cur[keyOf(parts[parts.length - 1])] = value;
  }

  function getPath(obj, path) {
    return path.split(".").reduce((cur, part) => (cur ? cur[keyOf(part)] : undefined), obj);
  }

  function keyOf(part) {
    return /^\d+$/.test(part) ? Number(part) : part;
  }

  if (location.hash && /^#[A-Za-z0-9_-]+$/.test(location.hash)) sceneAnchor = location.hash.slice(1);
  const query = new URLSearchParams(location.search);
  const demoId = query.get("demo");
  const asked = query.get("panel");
  if (asked === "overview" || asked === "priorities" || asked === "analysis" || asked === "confirm") panel = asked;
  else if (query.get("step") === "2") panel = "analysis";
  else if (query.get("step") === "3") panel = "confirm";
  if (demoId === "dual-income" || demoId === "single-income" || demoId === "unknown-fields") {
    loadDemo(demoId);
  }

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;"
    }[ch]));
  }
})();
