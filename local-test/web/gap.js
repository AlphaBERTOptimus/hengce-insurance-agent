/* 家庭缺口工作台。页面只展示服务器返回的 gap_exact_yuan 与 gap_talk_yuan，不在浏览器里重算。 */
(function () {
  const KEY = "hengce.gap.workbench.v1";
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
    ["dual-income", "虚构案例甲"],
    ["single-income", "虚构案例乙"],
    ["unknown-fields", "虚构案例丙"]
  ];

  let state = load() || blank();
  let view = null;
  let step = 1;
  let note = "";

  const app = document.getElementById("app");
  app.addEventListener("input", onField);
  app.addEventListener("change", onField);
  app.addEventListener("click", onClick);

  render();

  function blank() {
    const created = {
      schema: "hengce.gap.case.v1",
      title: "未命名虚构案例",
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
      local_log: [],
      confirmation: null
    };
    created.members.push(newMember("self", "成员甲", 35, created.members));
    created.members.push(newMember("child", "成员丙", 8, created.members));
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

  function load() {
    try {
      const raw = localStorage.getItem(KEY);
      if (!raw) return null;
      const data = JSON.parse(raw);
      if (!data || data.schema !== "hengce.gap.case.v1" || data.fictional !== true || !Array.isArray(data.members)) return null;
      data.assumptions = Object.assign(defaults(), data.assumptions || {});
      data.local_log = Array.isArray(data.local_log) ? data.local_log.slice(-40) : [];
      return data;
    } catch (err) {
      return null;
    }
  }

  function persist() {
    localStorage.setItem(KEY, JSON.stringify(state));
  }

  function render() {
    app.innerHTML = [
      '<section class="panel">',
      '<p class="kicker">衡策 · 保险经纪人助理</p>',
      `<h1>${esc(state.title || "未命名虚构案例")}</h1>`,
      '<p class="muted">需求分析辅助。结论需经纪人审核。不提供产品名单，也不给出购买指令。</p>',
      '<div class="steps">',
      stepButton(1, "1 家庭资料"),
      stepButton(2, "2 情景分析"),
      stepButton(3, "3 确认导出"),
      "</div>",
      '<div class="toolbar">',
      DEMOS.map(([id, label]) => `<button type="button" class="secondary" data-action="demo" data-id="${id}">载入${label}</button>`).join(""),
      '<button type="button" class="secondary" data-action="export">导出案例文件</button>',
      '<button type="button" class="secondary" data-action="import">导入案例文件</button>',
      '<button type="button" class="danger" data-action="clear">清除本机案例</button>',
      '<input id="import-file" type="file" accept="application/json,.json" hidden>',
      "</div>",
      '<p class="muted save-hint">本机保存不会自动跨设备同步，请导出备份。</p>',
      `<p class="note" id="status-note">${esc(note)}</p>`,
      step === 1 ? familyHtml() : "",
      step === 2 ? analysisHtml() : "",
      step === 3 ? confirmHtml() : "",
      "</section>"
    ].join("");
  }

  function stepButton(index, label) {
    return `<button type="button" data-action="step" data-step="${index}" class="${step === index ? "on" : ""}">${label}</button>`;
  }

  function familyHtml() {
    return [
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
      textField(`members.${index}.label`, "称呼", member.label, "成员甲，不要填写真实姓名"),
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
      '<p class="muted">医疗和意外只记录核对状态，本页不计算这两类的保额缺口。</p>',
      "</article>"
    ].join("");
  }

  function analysisHtml() {
    const assumptions = state.assumptions;
    return [
      '<div class="analysis">',
      '<article class="card" id="assumptions">',
      "<h2>情景假设</h2>",
      '<p><span class="tag">演示假设</span> 这些默认值不是监管标准。公式是常见家庭责任思路的示例，未折现。</p>',
      '<div class="grid">',
      numberField("assumptions.living_years", "家庭支出保障年数", assumptions.living_years),
      textField("assumptions.consumption_ratio", "身故成员消费占比", assumptions.consumption_ratio, "0.30"),
      numberField("assumptions.education_end_age", "教育准备到的年龄", assumptions.education_end_age),
      numberField("assumptions.ci_income_years", "重疾收入补偿年数", assumptions.ci_income_years),
      textField("assumptions.ci_treatment_reserve_yuan", "重疾治疗储备（元）", assumptions.ci_treatment_reserve_yuan, "300000"),
      textField("assumptions.final_expense_yuan", "身故一次性费用（元）", assumptions.final_expense_yuan, "0"),
      "</div>",
      '<p><button type="button" class="primary" data-action="calc">按当前资料重新计算</button></p>',
      "</article>",
      '<div id="result">',
      view ? resultHtml(view) : '<article class="card"><p>还没有本次输入的计算结果。未知项不会被当成 0。</p></article>',
      "</div></div>"
    ].join("");
  }

  function resultHtml(result) {
    return [
      '<article class="card">',
      "<h2>当前问题</h2>",
      `<p>按家庭支出保障 ${esc(result.death.horizon_years)} 年，查看身故责任和重疾。${esc(result.death.exclusive)}</p>`,
      "<h2>情景假设</h2>",
      assumptionList(result),
      "<h2>责任构成与已有支持</h2>",
      supportLines(result),
      "<h2>缺口与待核实</h2>",
      scenarioTable("身故", result.death.members),
      scenarioTable("重疾", result.critical.members),
      "<h3>保障年数对照</h3>",
      compareTable(result.compare),
      result.pending.length ? "<ul class='pending'>" + result.pending.map((item) => `<li>${esc(item.message)}</li>`).join("") + "</ul>" : "<p>没有待核实项。</p>",
      `<p>${esc(result.medical.note)}</p>`,
      checklistTable(result.medical.members),
      `<p>${esc(result.accident.note)}</p>`,
      checklistTable(result.accident.members),
      "<h2>依据</h2>",
      "<details class='fold'><summary>计算附录</summary>",
      appendix(result),
      "</details>",
      "<details class='fold'><summary>规则版本、假设版本和输入哈希</summary>",
      `<p>规则版本 ${esc(result.rule_version)}</p>`,
      `<p>假设版本 ${esc(result.assumption_version)}</p>`,
      `<p class="exact hash">输入哈希 ${esc(result.input_hash)}</p>`,
      "</details>",
      "</article>"
    ].join("");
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
    return `<div class="only-wide scroll"><table><thead><tr><th>成员</th><th>情景</th><th>精确值</th><th>沟通值</th><th>状态</th></tr></thead><tbody>${rows}</tbody></table></div><div class="only-narrow cards">${cards}</div>`;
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
    if (view && matched) box = `<p class="ok">确认仍然有效。经办人标记：${esc(state.confirmation.operator_label)}。这不是防篡改审计。</p>`;
    else if (view && !eligible) box = `<p class="bad">${esc(view.confirmation.reason)}</p>`;
    else if (view) box = "<p class=\"warn\">计算已完成。核对无误后，由经办人确认，才能下载确认版。</p>";
    const hash = view ? view.input_hash : "尚未计算";
    const logs = (state.local_log || []).slice().reverse().map((item) => `<li>${esc(item.at)} ${esc(item.reason)}</li>`).join("");
    return [
      '<article class="card">',
      "<h2>确认与导出</h2>",
      box,
      "<details class='fold'><summary>规则版本、假设版本和输入哈希</summary>",
      `<p>规则版本 ${esc(view ? view.rule_version : "gap-wb-1")}</p>`,
      `<p>假设版本 ${esc(view ? view.assumption_version : "demo-2026.12-a")}</p>`,
      `<p class="exact hash">输入哈希 ${esc(hash)}</p>`,
      "</details>",
      '<label class="field"><span>经办人标记（岗位或化名，不要填写客户姓名）</span><input id="operator" maxlength="20" placeholder="例如：岗位甲"></label>',
      '<div class="toolbar">',
      '<button type="button" class="primary" data-action="confirm">确认本次结果</button>',
      '<button type="button" data-action="draft">下载草稿 PDF</button>',
      '<button type="button" data-action="final">下载确认版 PDF</button>',
      "</div>",
      "<h3>本机修改记录</h3>",
      "<p class=\"muted\">只用于复盘，不是防篡改审计。记录留在这台浏览器里，不会单独上传。</p>",
      `<ul class="log">${logs || "<li>还没有记录。</li>"}</ul>`,
      "</article>"
    ].join("");
  }

  function moneyField(path, label, field) {
    const hidden = field.status === "unknown" || field.status === "confirmed_absent";
    return `<div class="field"><span>${esc(label)} ${statusPill(field.status)}</span>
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
    if (action === "step") {
      step = Number(button.dataset.step);
      if (!note.includes("失效")) note = "";
      render();
    } else if (action === "add") {
      state.members.push(newMember("spouse", "成员乙", 36, state.members));
      dirty("成员名单", true);
      render();
    } else if (action === "remove") {
      state.members.splice(Number(button.dataset.index), 1);
      dirty("成员名单", true);
      render();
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
    } else if (action === "draft") {
      downloadPdf(true);
    } else if (action === "final") {
      downloadPdf(false);
    }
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
        note = "虚构案例没有载入，当前案例未改动。";
        render();
        return;
      }
      state = data.case;
      state.local_log = [{ at: new Date().toISOString(), reason: "载入虚构案例" }];
      state.confirmation = null;
      view = null;
      note = "已载入虚构案例。请到情景分析里计算。";
      persist();
      render();
    } catch (err) {
      note = "虚构案例没有载入，当前案例未改动。";
      render();
    }
  }

  function exportCase() {
    const blob = new Blob([JSON.stringify(state, null, 2)], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "hengce-gap-case.json";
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
    note = "已导入。请重新计算。确认状态以导入文件里的记录为准，哈希不一致时会在计算后失效。";
    persist();
    render();
  }

  function clearCase() {
    if (!window.confirm("清除这台浏览器里的案例、确认和修改记录？本机保存不会自动跨设备同步，清除后只能靠已导出的文件找回。")) return;
    localStorage.removeItem(KEY);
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
      persist();
      step = 2;
      render();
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
    note = "已在本机记下确认。可以下载确认版。修改任何输入都会使确认失效。";
    persist();
    render();
  }

  async function downloadPdf(draft) {
    if (!view) {
      note = "请先计算，再导出 PDF。";
      render();
      return;
    }
    const body = { case: state, draft: draft };
    if (!draft) body.confirmation = state.confirmation;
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
      link.download = draft ? "hengce-gap-draft.pdf" : "hengce-gap-confirmed.pdf";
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

  const query = new URLSearchParams(location.search);
  const demoId = query.get("demo");
  if (demoId === "dual-income" || demoId === "single-income" || demoId === "unknown-fields") {
    const wanted = Number(query.get("step") || "1");
    loadDemo(demoId).then(() => {
      if (wanted >= 1 && wanted <= 3) step = wanted;
      render();
    });
  }

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;"
    }[ch]));
  }
})();
