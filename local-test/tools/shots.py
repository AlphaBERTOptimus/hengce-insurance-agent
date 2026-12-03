import asyncio, secrets, sys
from playwright.async_api import async_playwright
B = "http://127.0.0.1:8765"; OUT = sys.argv[1] if len(sys.argv) > 1 else "shots"
REVEAL = ".reveal{opacity:1!important;transform:none!important}"
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        ctx = await b.new_context(viewport={"width": 1366, "height": 900}, device_scale_factor=1, locale="zh-CN")
        pg = await ctx.new_page()
        await pg.goto(B + "/"); await pg.wait_for_timeout(1200); await pg.add_style_tag(content=REVEAL)
        await pg.screenshot(path=f"{OUT}/01-home-anon.png")
        el = pg.locator("#market-kb"); await el.scroll_into_view_if_needed(); await pg.wait_for_timeout(600)
        await el.screenshot(path=f"{OUT}/02-pricing-anon.png")
        await pg.goto(B + "/app"); await pg.wait_for_timeout(400)  # 未登录 → 跳登录页
        assert "/login" in pg.url, pg.url
        await pg.click("#t-reg")
        email = f"flora.demo{secrets.randbelow(9999)}@test.local"; pw = secrets.token_urlsafe(12)
        await pg.fill("#email", email); await pg.fill("#pw", pw); await pg.fill("#pw2", pw)
        await pg.screenshot(path=f"{OUT}/03-register.png")
        await pg.click("#go"); await pg.wait_for_url("**/app", timeout=10000); await pg.wait_for_timeout(800)
        await pg.fill("#qbox", "中英人寿爱守护C款重大疾病保险的保障计划是什么？"); await pg.click("#send")
        await pg.wait_for_selector(".src", timeout=90000); await pg.wait_for_timeout(500)
        await pg.screenshot(path=f"{OUT}/04-chat.png", full_page=True)
        await pg.click("#tab-gap"); await pg.click("#gsample"); await pg.click("#gcalc")
        await pg.wait_for_selector("#gres table", timeout=20000); await pg.wait_for_timeout(300)
        await pg.screenshot(path=f"{OUT}/05-gap.png", full_page=True)
        r = await pg.goto(B + "/admin"); print("普通用户 /admin 状态码", r.status)
        await pg.screenshot(path=f"{OUT}/06-admin-forbidden.png")
        ctx2 = await b.new_context(viewport={"width": 1366, "height": 900}, locale="zh-CN"); pa = await ctx2.new_page()
        await pa.goto(B + "/register?next=/admin"); apw = secrets.token_urlsafe(12)
        await pa.fill("#email", "shot-admin@test.local"); await pa.fill("#pw", apw); await pa.fill("#pw2", apw); await pa.click("#go")
        await pa.wait_for_url("**/admin", timeout=10000); await pa.wait_for_timeout(500)
        await pa.click("#range button[data-r='all']"); await pa.wait_for_timeout(800)
        await pa.screenshot(path=f"{OUT}/07-admin.png", full_page=True)
        await b.close()
asyncio.run(main())
