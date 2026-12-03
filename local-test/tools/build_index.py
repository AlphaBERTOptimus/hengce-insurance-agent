"""从定价预览页生成本地测试版首页：web/index.html。"""
import re, sys
from pathlib import Path
src = Path(sys.argv[1] if len(sys.argv) > 1 else "/workspace/hengce-market-preview/index.html").read_text(encoding="utf-8")
s = src.replace("Yvonne Huang", "Flora")

def rep(old, new, count=1):
    global s
    assert s.count(old) >= 1, old[:60]
    s = s.replace(old, new) if count == 0 else s.replace(old, new, count)

# 顶部导航：登录 / 注册
rep('<a class="btn btn-primary js-workbench" href="#">体验智能助理 <span class="arr">→</span></a>\n  </div>\n</header>',
    '<span class="authbox" id="authbox"><a class="btn btn-ghost" href="/login">登录</a><a class="btn btn-primary" href="/register">免费注册 <span class="arr">→</span></a></span>\n  </div>\n</header>')
rep('<a href="#contact">预约咨询</a>\n    </nav>', '<a href="#market-kb">定价</a>\n      <a href="#contact">预约咨询</a>\n    </nav>')
# 定价卡按钮
rep('<span style="display:block;text-align:center;border:1px solid var(--pine);color:var(--pine);border-radius:10px;padding:11px 18px;font-weight:600">注册后开始试用（即将开放）</span>',
    '<a href="/register" data-track="free_cta" style="display:block;text-align:center;border:1px solid var(--pine);color:var(--pine);border-radius:10px;padding:11px 18px;font-weight:600">免费注册，开始 7 天试用 →</a>')
rep('<span style="display:block;text-align:center;background:var(--pine);color:#fff;border-radius:10px;padding:11px 18px;font-weight:600">开通专业版（即将开放）</span>',
    '<button type="button" id="pro-btn" style="display:block;width:100%;text-align:center;background:var(--pine);color:#fff;border:0;border-radius:10px;padding:11px 18px;font-weight:600;cursor:pointer">开通专业版（即将开放）</button><p id="pro-msg" style="display:none;font-size:13px;color:var(--brass);margin:10px 0 0;text-align:center">在线支付即将开放，开放后会第一时间通知已注册用户。</p>')
rep('<li>✓ 支持支付宝付款（即将开放）</li>', '<li>✓ 在线支付（即将开放）</li>')
rep('预览稿：价格与次数为拟定方案，尚未接入注册、按次计数和支付。', '本地测试版：注册登录、7 天试用与每日次数已接入，支付暂未开放。问答与测算需登录后使用。')
rep('<li>✓ 30 款精选产品（目录、条款章节问答）</li>', '<li>✓ 30 款真实在售产品（条款与产品说明书原文问答）</li>')

rep('<p>智能助理使用虚构的演示产品库，可以随便问，不会留下你的个人信息。</p>',
    '<p>免费注册登录后即可使用：资料来自 30 款产品的保险公司公开条款与产品说明书，每条回答附原文出处段落。</p>')
s = re.sub(r'<div class="qs">.*?</div>', lambda m: """<div class="qs">
          <a class="q-item js-workbench" data-q="中英人寿爱守护C款重大疾病保险的保障计划是什么？" href="#"><span class="chip">保障计划</span>中英人寿爱守护C款重大疾病保险的保障计划是什么？<span class="go">→</span></a>
          <a class="q-item js-workbench" data-q="中意一生容安重大疾病保险的等待期是多久？" href="#"><span class="chip b">等待期</span>中意一生容安重大疾病保险的等待期是多久？<span class="go">→</span></a>
          <a class="q-item js-workbench" data-q="中信保诚「爱满分」两全保险哪些情况不赔？" href="#"><span class="chip c">责任免除</span>中信保诚「爱满分」两全保险哪些情况不赔？<span class="go">→</span></a>
          <a class="q-item js-workbench" data-q="帮我测算下一位客户的保险缺口：年收入50万，支出20万，60岁退休，寿险100，年金10，重疾30，医疗0，意外50" href="#"><span class="chip b">客户测算</span>一句话给客户出缺口测算（示例数据已填好）<span class="go">→</span></a>
          <a class="q-item js-workbench" data-q="同方全球「臻满e」2026互联网年金保险退保能拿回多少？" href="#"><span class="chip c">退保</span>同方全球「臻满e」2026互联网年金保险退保能拿回多少？<span class="go">→</span></a>
        </div>""", s, count=1, flags=re.S)
# 页脚说明
s = re.sub(r'<p>本页为智能助理「衡策」的技术演示页面.*?</p>',
    '<p>「衡策」收录保险公司公开披露的条款与产品说明书，回答附原文出处；内容仅供查询参考，不构成投保建议、收益承诺或法律意见，具体以保险合同条款为准，不提供保险销售服务。<br/>'
    '注册邮箱仅用于登录与试用计数；网站会记录页面浏览与功能使用次数用于改进服务，不保存测算时填写的收入、负债等原文。</p>', s, count=1, flags=re.S)
# 智能助理入口 → /app（未登录服务端会转到登录页）
s = s.replace("const WB = location.hostname.endsWith('github.io') ? 'https://alphabertoptimus.github.io/hengce-insurance-agent/app/' : '/';", "const WB = '/app';")
NEW_JS = """const BOOK_USER = 'xiangyinghuang393', BOOK_DOMAIN = 'gmail.com';
  const BOOK_EMAIL = BOOK_USER + '@' + BOOK_DOMAIN;
  document.querySelectorAll('.js-workbench').forEach(el => {
    el.addEventListener('click', e => {
      e.preventDefault();
      let q = el.dataset.q || '';
      if (!q && el.classList.contains('q-item')) q = el.textContent.replace(/^[^\\u4e00-\\u9fa5A-Za-z]*/, '').replace(/→\\s*$/, '').trim();
      location.href = '/app' + (q ? '?q=' + encodeURIComponent(q) : '');
    });
  });
  const track = name => fetch('/api/track', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({name})}).catch(()=>{});
  document.querySelectorAll('[data-track]').forEach(a => a.addEventListener('click', () => track(a.dataset.track)));
  const proBtn = document.getElementById('pro-btn');
  proBtn && proBtn.addEventListener('click', () => { track('pro_click'); document.getElementById('pro-msg').style.display = 'block'; });
  const mk = document.getElementById('market-kb'); let seen = false;
  if (mk) new IntersectionObserver(es => { if (!seen && es.some(x => x.isIntersecting)) { seen = true; track('pricing_view'); } }, {threshold: .25}).observe(mk);
  if (location.hash === '#market-kb' && !seen) { seen = true; track('pricing_view'); }
  fetch('/api/me').then(r => r.json()).then(me => {
    if (!me.logged_in) return;
    const box = document.getElementById('authbox');
    box.innerHTML = '<a class="btn btn-ghost" href="/app" title="' + me.email.replace(/[<>"&]/g, '') + '">' + (me.is_admin ? '<span style="font-size:13px">管理员</span>' : '已登录') + '</a><a class="btn btn-primary" href="/app">进入工作台 <span class="arr">→</span></a>';
  }).catch(()=>{});
"""
s = re.sub(r"const ASSISTANT_URL = .*?\n  document\.querySelectorAll\('\.js-workbench'\)\.forEach\(el => \{.*?\n  \}\);\n  \}\);\n", lambda m: NEW_JS, s, count=1, flags=re.S)
s = s.replace("</style>", ".authbox{display:flex;gap:10px}\n</style>", 1)
for bad in ("工小财", "工商银行", "ICBC", "Yvonne", "github.io", "虚构"):
    assert bad not in s, bad
Path(__file__).resolve().parent.parent.joinpath("web", "index.html").write_text(s, encoding="utf-8")
print("ok", len(s))
