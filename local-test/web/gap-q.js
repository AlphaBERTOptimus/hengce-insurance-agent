(function () {
  const token = (location.pathname.split("/").pop() || "");
  const app = document.getElementById("q-app");
  const STATUSES = [
    ["unknown", "不清楚"],
    ["confirmed", "已填写"],
    ["confirmed_absent", "没有"],
    ["stated_pending", "口述，还没核对"]
  ];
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
      moneyBlock("living_expense", "一年日常开支"),
      moneyBlock("education_annual", "每年教育支出"),
      moneyBlock("mortgage_balance", "房贷还剩多少本金"),
      moneyBlock("mortgage_payment_monthly", "每月房贷", "yuan"),
      moneyBlock("other_debt", "其他欠款"),
      "<h2>想先弄清的事</h2>",
      '<label class="field"><span>目标或顾虑</span><input name="goal" maxlength="40" placeholder="例如：孩子上学"></label>',
      '<p class="muted">请只用称呼。不要填写真实姓名、身份证号或手机号。不清楚就选不清楚，不会被当成 0。</p>',
      '<button type="submit" class="primary">提交给经纪人</button>',
      "</form>"
    ].join(""));
    document.getElementById("q-status").textContent = "不需要登录。填完由经纪人导入工作台。";
    addMember("self");
    document.getElementById("q-add").addEventListener("click", () => addMember("child"));
    document.getElementById("q-form").addEventListener("submit", submit);
    document.getElementById("q-form").addEventListener("change", (event) => {
      const select = event.target;
      if (!select || select.dataset.money == null) return;
      const amount = select.parentElement.querySelector("[data-amount]");
      if (amount) amount.hidden = select.value !== "confirmed" && select.value !== "stated_pending";
    });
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
      '<label class="field"><span>年龄</span><select data-key="age-status"><option value="unknown">不清楚</option><option value="confirmed">已填写</option></select></label>',
      '<label class="field" data-age-box hidden><span>岁数</span><input data-key="age" inputmode="decimal" maxlength="3"></label>',
      moneyInner("annual_income", "一年收入"),
      moneyInner("life", "已有身故保障"),
      moneyInner("critical", "已有重疾保障"),
      "<p>医疗只选有或没有，不填金额。</p>",
      checks("medical", CHECKS),
      "<p>意外只选有或没有，不填金额。</p>",
      checks("accident", ACCIDENTS)
    ].join("");
    box.appendChild(node);
    node.querySelector("[data-key=age-status]").addEventListener("change", (event) => {
      node.querySelector("[data-age-box]").hidden = event.target.value !== "confirmed";
    });
    const roleSelect = node.querySelector("[data-key=role]");
    roleSelect.addEventListener("change", () => syncIncome(node));
    syncIncome(node);
  }

  function syncIncome(node) {
    const income = node.querySelector("[data-money-name=annual_income]");
    if (income) income.hidden = node.querySelector("[data-key=role]").value === "child";
  }

  function moneyBlock(name, label, unit) {
    return `<fieldset class="q-money" data-house="${name}" data-unit="${unit || "wan"}"><legend>${label}</legend>${statusSelect()}${amountInput()}</fieldset>`;
  }

  function moneyInner(name, label) {
    return `<fieldset class="q-money" data-money-name="${name}"><legend>${label}</legend>${statusSelect()}${amountInput()}</fieldset>`;
  }

  function statusSelect() {
    return `<label class="field"><span>状态</span><select data-money="1">${STATUSES.map(([value, label]) => `<option value="${value}">${label}</option>`).join("")}</select></label>`;
  }

  function amountInput() {
    return '<label class="field" data-amount hidden><span>金额</span><input inputmode="decimal" maxlength="12" placeholder="数字"></label>';
  }

  function checks(group, items) {
    return items.map(([key, label]) => `<label class="field"><span>${label}</span><select data-check="${group}.${key}"><option value="unknown">不清楚</option><option value="yes">有</option><option value="no">没有</option><option value="pending">口述，还没核对</option></select></label>`).join("");
  }

  async function submit(event) {
    event.preventDefault();
    const form = event.target;
    const members = Array.from(document.querySelectorAll(".q-member")).map((node) => {
      const ageStatus = node.querySelector("[data-key=age-status]").value;
      const member = {
        role: node.querySelector("[data-key=role]").value,
        label: node.querySelector("[data-key=label]").value,
        age: ageStatus === "confirmed" ? { status: "confirmed", value: node.querySelector("[data-key=age]").value } : { status: "unknown" },
        medical: {},
        accident: {}
      };
      node.querySelectorAll("[data-money-name]").forEach((box) => {
        if (member.role === "child" && box.dataset.moneyName === "annual_income") return;
        member[box.dataset.moneyName] = readMoney(box, "wan");
      });
      node.querySelectorAll("[data-check]").forEach((select) => {
        const [group, key] = select.dataset.check.split(".");
        member[group][key] = select.value;
      });
      return member;
    });
    const household = {};
    document.querySelectorAll("[data-house]").forEach((box) => {
      household[box.dataset.house] = readMoney(box, box.dataset.unit || "wan");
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

  function readMoney(box, unit) {
    const status = box.querySelector("[data-money]").value;
    if (status !== "confirmed" && status !== "stated_pending") return { status: status };
    const amount = box.querySelector("[data-amount] input").value.trim();
    if (!amount) return { status: "unknown" };
    return { status: status, amount: amount, unit: unit };
  }
})();
