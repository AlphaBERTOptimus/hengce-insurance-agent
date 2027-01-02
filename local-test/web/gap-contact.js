/* 家庭缺口页的留言和自动回复。不采集案例，不调用外部模型。 */
(function () {
  const SEEN = "zhiquan.gap.message.seen.v1";
  const SEEN_OLD = "hengce.gap.message.seen.v1";
  try {
    if (localStorage.getItem(SEEN) == null && localStorage.getItem(SEEN_OLD) != null) {
      localStorage.setItem(SEEN, localStorage.getItem(SEEN_OLD));
      localStorage.removeItem(SEEN_OLD);
    }
  } catch (err) { /* 旧记录搬不过去时，新的留言仍可发送 */ }
  const QUICK = ["这个演示怎么用？", "案例数据存在哪里？", "怎么试用？", "等待期是什么意思？"];

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;"
    }[ch]));
  }

  const root = document.createElement("div");
  root.innerHTML = [
    '<div class="gap-pop" id="gap-pop" hidden>',
    '  <div class="gap-pop-card" role="dialog" aria-modal="true" aria-labelledby="gap-pop-title">',
    '    <h2 id="gap-pop-title" tabindex="-1"><img class="logo-mark" src="/brand/logo-mark-32.png?v=20261220c" width="32" height="32" alt=""> 给我留言</h2>',
    '    <p>留手机或微信最方便，邮箱也可以，至少填一个。联系方式只用于回复这条留言和沟通试用合作。如需删除，请用同一联系方式再留一条说明。不要填写客户的真实身份、证件或健康情况。<a href="/gap/data">查看数据处理说明</a></p>',
    '    <form id="gap-pop-form">',
    '      <label>称呼（可选）<input name="name" maxlength="20" autocomplete="name"></label>',
    '      <label>手机号<input name="phone" type="tel" maxlength="20" autocomplete="tel" placeholder="11 位手机号"></label>',
    '      <label>微信号<input name="wechat" maxlength="20" autocomplete="off" placeholder="字母开头的微信号"></label>',
    '      <label>邮箱（可选）<input name="email" type="email" maxlength="320" autocomplete="email"></label>',
    '      <label>优先用哪种联系我<select name="preferred"><option value="phone">手机</option><option value="wechat">微信</option><option value="email">邮箱</option></select></label>',
    '      <label>所在机构类型（可选）<select name="org_type"><option value="">未选择</option><option>保险经纪</option><option>保险代理</option><option>保险公司</option><option>银行</option><option>其他</option></select></label>',
    '      <label>留言内容<textarea name="body" maxlength="400" required></textarea></label>',
    '      <label class="gap-consent"><input type="checkbox" name="consent" required><span>联系方式仅用于回复留言与沟通试用</span></label>',
    '      <div class="gap-captcha"><span class="gap-captcha-label">人机校验</span><div class="gap-captcha-row"><span class="gap-captcha-status" id="gap-captcha-status">验证码加载中…</span><img id="gap-captcha-img" alt="" hidden width="120" height="44"><input name="captcha_answer" maxlength="8" autocomplete="off" autocapitalize="characters" placeholder="图中字符" required><button type="button" id="gap-captcha-reload">换一张</button></div></div>',
    '      <p id="gap-pop-note" class="gap-note"></p>',
    '      <div class="gap-pop-actions"><button type="submit" class="primary">发送留言</button><button type="button" id="gap-pop-close">关闭</button></div>',
    '    </form>',
    '  </div>',
    '</div>',
    '<button type="button" class="gap-launcher" id="gap-launcher" aria-label="联系知全客服，打开自动回复" title="联系知全客服"><span class="gap-launcher-avatar" aria-hidden="true"><svg viewBox="0 0 48 48" focusable="false"><path d="M12 25v-3a12 12 0 0 1 24 0v3" fill="none" stroke="currentColor" stroke-width="3.4" stroke-linecap="round"/><rect x="8" y="23" width="7" height="12" rx="3.5" fill="currentColor"/><rect x="33" y="23" width="7" height="12" rx="3.5" fill="currentColor"/><circle cx="24" cy="23" r="7" fill="currentColor"/><path d="M13 42c2.4-5 6.2-7.5 11-7.5S32.6 37 35 42" fill="none" stroke="currentColor" stroke-width="3.4" stroke-linecap="round"/><path d="M36.5 34.5c0 3.4-2.8 5.5-7 5.5" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"/><circle cx="28" cy="40" r="2.2" fill="currentColor"/></svg></span><span class="gap-launcher-label">问知全</span></button>',
    '<section class="gap-chat" id="gap-chat" hidden>',
    '  <header><img class="logo-mark" src="/brand/logo-mark-32.png?v=20261220c" width="32" height="32" alt=""><b>__BRAND_ASSISTANT__</b><span>自动回复</span><button type="button" id="gap-chat-close" aria-label="关闭自动回复">关闭</button></header>',
    '  <div class="gap-log" id="gap-log"></div>',
    '  <div class="gap-quick" id="gap-quick"></div>',
    '  <form id="gap-ask-form"><input name="question" maxlength="200" placeholder="问怎么用、数据处理或条款概念" required><button type="submit">发送</button></form>',
    '  <p><button type="button" id="gap-chat-leave">给我留言</button></p>',
    '  <p class="gap-disclaimer">自动回复，仅供参考，不构成投保建议。请勿输入客户身份或健康信息。</p>',
    '</section>'
  ].join("");
  document.body.appendChild(root);
  document.body.classList.add("has-gap-contact");
  // ZQ-09：繁體 /tw 与英文 /en 页面的右下角按钮用对应语言，简体页保持「问知全」
  (function localizeLauncher() {
    const lang = (document.documentElement.getAttribute("lang") || "").toLowerCase();
    const path = location.pathname || "/";
    const tw = lang.indexOf("zh-hant") === 0 || lang === "zh-tw" || path === "/tw" || path.indexOf("/tw/") === 0;
    const en = !tw && (lang === "en" || lang.indexOf("en-") === 0 || path === "/en" || path.indexOf("/en/") === 0);
    const btn = document.getElementById("gap-launcher");
    const label = btn && btn.querySelector(".gap-launcher-label");
    if (!btn || !label) return;
    if (tw) {
      label.textContent = "問知全";
      btn.setAttribute("aria-label", "聯絡知全客服，打開自動回覆");
      btn.setAttribute("title", "聯絡知全客服");
    } else if (en) {
      label.textContent = "Ask Zhiquan";
      btn.setAttribute("aria-label", "Contact Zhiquan support, open automatic replies");
      btn.setAttribute("title", "Contact Zhiquan support");
    }
  })();

  const pop = document.getElementById("gap-pop");
  const form = document.getElementById("gap-pop-form");
  const note = document.getElementById("gap-pop-note");
  const chat = document.getElementById("gap-chat");
  const log = document.getElementById("gap-log");
  let captcha = null;

  function ensureCaptcha() {
    if (captcha || !window.mountCaptcha) return;
    captcha = window.mountCaptcha({ img: "gap-captcha-img", status: "gap-captcha-status", button: "gap-captcha-reload" });
  }

  function openPop() {
    pop.hidden = false;
    ensureCaptcha();
    const card = pop.querySelector(".gap-pop-card");
    if (card) card.scrollTop = 0;
    const title = document.getElementById("gap-pop-title");
    if (title) title.focus({ preventScroll: true });
  }

  function closePop() {
    pop.hidden = true;
  }

  document.getElementById("gap-pop-close").addEventListener("click", closePop);
  pop.addEventListener("click", (event) => {
    if (event.target === pop) closePop();
  });
  document.getElementById("gap-chat-leave").addEventListener("click", () => {
    chat.hidden = true;
    openPop();
  });
  const leave = document.getElementById("gap-leave");
  if (leave) leave.addEventListener("click", openPop);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    note.textContent = "正在发送…";
    const data = new FormData(form);
    const payload = {
      name: String(data.get("name") || ""),
      email: String(data.get("email") || ""),
      phone: String(data.get("phone") || ""),
      wechat: String(data.get("wechat") || ""),
      preferred: String(data.get("preferred") || ""),
      org_type: String(data.get("org_type") || ""),
      body: String(data.get("body") || ""),
      consent: data.get("consent") === "on",
      captcha_id: captcha ? captcha.id() : "",
      captcha_answer: String(data.get("captcha_answer") || "")
    };
    try {
      const response = await fetch("/api/gap/message", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const body = await response.json();
      note.textContent = body.message || "这次没有发送成功。";
      if (response.ok && body.ok) form.reset();
    } catch (err) {
      note.textContent = "这次没有发送成功。";
    }
    if (captcha) captcha.reload();
  });

  function addBubble(text, kind) {
    const item = document.createElement("p");
    item.className = kind;
    item.textContent = text;
    log.appendChild(item);
    log.scrollTop = log.scrollHeight;
  }

  async function ask(question) {
    addBubble(question, "mine");
    try {
      const response = await fetch("/api/gap/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ question: question })
      });
      const body = await response.json();
      addBubble(body.answer || body.message || "这次没有答上。", "theirs");
      (body.passages || []).forEach((passage) => {
        addBubble("《" + passage.product + "》" + passage.section + "\n" + passage.excerpt, "src");
      });
    } catch (err) {
      addBubble("这次没有答上。可以点「给我留言」。", "theirs");
    }
  }

  document.getElementById("gap-launcher").addEventListener("click", () => {
    chat.hidden = false;
    document.getElementById("gap-chat-close").focus();
  });
  document.getElementById("gap-chat-close").addEventListener("click", () => {
    chat.hidden = true;
  });
  document.getElementById("gap-quick").innerHTML = QUICK.map((item) => '<button type="button">' + esc(item) + "</button>").join("");
  document.getElementById("gap-quick").addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (button) ask(button.textContent);
  });
  document.getElementById("gap-ask-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const input = event.target.elements.question;
    const question = input.value.trim();
    if (!question) return;
    input.value = "";
    ask(question);
  });

})();
