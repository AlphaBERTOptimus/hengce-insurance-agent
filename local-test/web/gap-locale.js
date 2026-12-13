/* 中英文。缺的英文键回退到中文。品牌名只从 brand.json 读。 */
(function () {
  const KEY = "zhiquan.gap.lang";
  const PREVIOUS = "hengce.gap.lang";
  function remembered() {
    try {
      const current = localStorage.getItem(KEY);
      if (current === "en" || current === "zh") return current;
      const older = localStorage.getItem(PREVIOUS);
      if (older === "en" || older === "zh") {
        localStorage.setItem(KEY, older);
        localStorage.removeItem(PREVIOUS);
        return older;
      }
    } catch (err) { /* 记不住时按中文 */ }
    return "zh";
  }
  function initial() {
    const asked = new URLSearchParams(location.search).get("lang");
    if (asked === "en" || asked === "zh") {
      try {
        localStorage.setItem(KEY, asked);
        localStorage.removeItem(PREVIOUS);
      } catch (err) { /* 记不住时仍按本次地址 */ }
      return asked;
    }
    return remembered();
  }
  let lang = initial();
  let zh = {};
  let pack = {};

  function t(key) {
    if (key.indexOf("brand.") === 0) {
      const field = key.slice(6);
      const current = window.GAP_BRAND || {};
      const base = window.GAP_BRAND_ZH || {};
      return current[field] || base[field] || key;
    }
    return pack[key] || zh[key] || key;
  }
  window.gapT = t;
  window.gapLang = function () { return lang; };

  function apply() {
    document.documentElement.lang = lang === "en" ? "en" : "zh-CN";
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.getAttribute("data-i18n"));
    });
    document.querySelectorAll("[data-i18n-alt]").forEach((el) => {
      el.setAttribute("alt", t(el.getAttribute("data-i18n-alt")));
    });
    document.querySelectorAll("[data-set-lang]").forEach((btn) => {
      btn.classList.toggle("on", btn.getAttribute("data-set-lang") === lang);
    });
    const video = document.getElementById("guide-video");
    if (video) {
      const url = window.GAP_VIDEO || "";
      video.hidden = !url;
      video.innerHTML = url ? '<video controls src="' + url.replace(/"/g, "") + '"></video>' : "";
    }
  }

  async function load() {
    const [z, e, b] = await Promise.all([
      fetch("/gap-i18n/zh.json").then((r) => r.json()),
      fetch("/gap-i18n/en.json").then((r) => r.json()),
      fetch("/brand.json").then((r) => r.json())
    ]);
    zh = z;
    pack = Object.assign({}, z, lang === "en" ? e : {});
    window.GAP_BRAND_ZH = b.zh || {};
    window.GAP_BRAND = lang === "en" ? Object.assign({}, b.zh || {}, b.en || {}) : (b.zh || {});
    window.GAP_VIDEO = (b.demo_video_url || "").trim();
    apply();
    document.dispatchEvent(new Event("gap:ready"));
  }

  document.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-set-lang]");
    if (!btn) return;
    lang = btn.getAttribute("data-set-lang") === "en" ? "en" : "zh";
    try { localStorage.setItem(KEY, lang); } catch (err) { /* 仍切换这一页 */ }
    load();
  });
  load();
})();
