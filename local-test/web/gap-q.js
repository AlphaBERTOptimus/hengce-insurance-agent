(function () {
  const token = (location.pathname.split("/").pop() || "");
  const app = document.getElementById("q-app");
  // 国家统计局《2025年居民收入和消费支出情况》，2026-01-19。
  // https://www.stats.gov.cn/sj/zxfb/202601/t20260119_1962321.html
  // 城镇居民人均可支配收入 56502 元，换算 5.7 万元（保留一位小数）。
  const INCOME_WAN = "5.7";
  // 同页：城镇居民人均消费支出 35869 元，换算 3.6 万元。这是人均，不是一户合计。
  const LIVING_WAN = "3.6";
  // 同页表 2：城镇居民人均教育文化娱乐消费支出 4298 元，换算 0.4 万元（保留一位小数）。
  // 官方口径含文化娱乐，不是单独的学费。
  const EDUCATION_WAN = "0.4";
  const ROLES = [["self", "本人"], ["spouse", "配偶"], ["child", "子女"], ["other", "其他同住成年人"]];
  const CHECKS = [
    ["inpatient", "住院医疗"],
    ["outside_social", "社保外费用"],
    ["deductible_checked", "免赔额已核对"],
    ["term_12m", "未来 12 个月仍有效"]
  ];
  const ACCIDENTS = [
    ["death", "意外身故"],
    ["disability", "意外伤残"],
    ["medical", "意外医疗"],
    ["term_covers", "保障期限覆盖要核对的期间"]
  ];

  fetch("/api/gap/q/" + encodeURIComponent(token))
    .then((response) => response.json())
    .then((data) => {
      if (!data.open) {
        document.getElementById("q-status").textContent = data.message || "链接已失效。";
        return;
      }
      draw();
    })
    .catch(() => {
      document.getElementById("q-status").textContent = "问卷没有打开。";
    });

  function draw() {
    app.insertAdjacentHTML("beforeend", [
      '<form id="q-form" autocomplete="off">',
      '<label class="field"><span>家庭称呼</span><input name="title" maxlength="16" placeholder="例如：客户甲家"></label>',
      '<div id="q-members"></div>',
      '<p><button type="button" class="secondary" id="q-add">添加一位家人</button></p>',
      "<h2>家庭收支和负债</h2>",
      moneyBlock("living_expense", "一年日常开支", { value: LIVING_WAN }),
      moneyBlock("education_annual", "每年教育支出", { value: EDUCATION_WAN }),
      moneyBlock("mortgage_balance", "房贷还剩多少本金", { placeholder: "例如 80" }),
      moneyBlock("mortgage_payment_monthly", "每月房贷", { placeholder: "例如 0.5" }),
      moneyBlock("other_debt", "其他欠款", { placeholder: "例如 5" }),
      "<h2>想先弄清的事</h2>",
      '<label class="field"><span>目标或顾虑</span><input name="goal" maxlength="40" placeholder="例如：孩子上学"></label>',
      '<p class="muted">请只用称呼。不要填写真实姓名、身份证号或手机号。</p>',
      '<p class="muted">金额已按全国平均水平预填，请改成你家的实际情况；不确定的可以留空。</p>',
      '<button type="submit" class="primary">提交给经纪人</button>',
      "</form>"
    ].join(""));
    document.getElementById("q-status").textContent = "不需要登录。填完由经纪人导入工作台。";
    addMember("self");
    document.getElementById("q-add").addEventListener("click", () => addMember("child"));
    document.getElementById("q-form").addEventListener("submit", submit);
  }

  function addMember(role) {
    const box = document.getElementById("q-members");
    if (box.querySelectorAll(".q-member").length >= 8) return;
    const index = box.querySelectorAll(".q-member").length;
    const node = document.createElement("fieldset");
    node.className = "q-member";
    node.innerHTML = [
      `<legend>第 ${index + 1} 位</legend>`,
      `<label class="field"><span>称呼</span><input data-key="label" maxlength="16" placeholder="例如：客户甲"></label>`,
      `<label class="field"><span>是谁</span><select data-key="role">${ROLES.map(([value, label]) => `<option value="${value}"${value === role ? " selected" : ""}>${label}</option>`).join("")}</select></label>`,
      '<label class="field"><span>年龄</span><input data-key="age" inputmode="numeric" maxlength="3" value="45"></label>',
      moneyInner("annual_income", "一年收入", { value: INCOME_WAN }),
      moneyInner("life", "已有身故保障", { placeholder: "例如 50" }),
      moneyInner("critical", "已有重疾保障", { placeholder: "例如 30" }),
      "<p>医疗只选有或没有，不填金额。</p>",
      checks("medical", CHECKS),
      "<p>意外只选有或没有，不填金额。</p>",
      checks("accident", ACCIDENTS)
    ].join("");
    box.appendChild(node);
    node.querySelector("[data-key=role]").addEventListener("change", () => syncIncome(node));
    syncIncome(node);
  }

  function syncIncome(node) {
    const income = node.querySelector("[data-money-name=annual_income]");
    if (income) income.hidden = node.querySelector("[data-key=role]").value === "child";
  }

  function moneyBlock(name, label, opts) {
    return `<fieldset class="q-money" data-house="${name}">${moneyFields(label, opts)}</fieldset>`;
  }

  function moneyInner(name, label, opts) {
    return `<fieldset class="q-money" data-money-name="${name}">${moneyFields(label, opts)}</fieldset>`;
  }

  function moneyFields(label, opts) {
    const value = opts.value ? ` value="${opts.value}"` : "";
    const placeholder = opts.placeholder ? ` placeholder="${opts.placeholder}"` : "";
    return `<legend>${label}</legend><label class="field"><span>金额（万元）</span><input inputmode="decimal" maxlength="12"${value}${placeholder}></label>`;
  }

  function checks(group, items) {
    return items.map(([key, label]) => `<label class="field"><span>${label}</span><select data-check="${group}.${key}"><option value="unknown">请选择</option><option value="yes">有</option><option value="no">没有</option></select></label>`).join("");
  }

  async function submit(event) {
    event.preventDefault();
    const form = event.target;
    const members = Array.from(document.querySelectorAll(".q-member")).map((node) => {
      const ageText = node.querySelector("[data-key=age]").value.trim();
      const member = {
        role: node.querySelector("[data-key=role]").value,
        label: node.querySelector("[data-key=label]").value,
        age: ageText ? { status: "confirmed", value: ageText } : { status: "unknown" },
        medical: {},
        accident: {}
      };
      node.querySelectorAll("[data-money-name]").forEach((box) => {
        if (member.role === "child" && box.dataset.moneyName === "annual_income") return;
        member[box.dataset.moneyName] = readMoney(box);
      });
      node.querySelectorAll("[data-check]").forEach((select) => {
        const [group, key] = select.dataset.check.split(".");
        member[group][key] = select.value;
      });
      return member;
    });
    const household = {};
    document.querySelectorAll("[data-house]").forEach((box) => {
      household[box.dataset.house] = readMoney(box);
    });
    const payload = {
      title: form.elements.title.value.trim(),
      household: household,
      members: members,
      goals: form.elements.goal.value.trim() ? [form.elements.goal.value.trim()] : []
    };
    const button = form.querySelector("[type=submit]");
    button.disabled = true;
    try {
      const response = await fetch("/api/gap/q/" + encodeURIComponent(token), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await response.json();
      form.hidden = true;
      document.getElementById("q-status").textContent = data.message || "这次没有保存。";
    } catch (err) {
      document.getElementById("q-status").textContent = "这次没有保存。";
      button.disabled = false;
    }
  }

  function readMoney(box) {
    const amount = box.querySelector("input").value.trim();
    if (!amount) return { status: "unknown" };
    return { status: "confirmed", amount: amount, unit: "wan" };
  }
})();
