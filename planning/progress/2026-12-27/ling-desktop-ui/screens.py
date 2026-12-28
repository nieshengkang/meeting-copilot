"""Reproduce renderer examples with local Vite on port 5179. No desktop bridge."""
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path.cwd()
OUT = ROOT / "tmp" / "ling-shots"
OUT.mkdir(parents=True, exist_ok=True)


def show_template(page: Page) -> None:
    # Convert the demo's legacy Markdown into a synthetic seven-section fixture.
    # This API client lives only inside the DEV preview page.
    page.evaluate("""async()=>{
              const {useConnectionStore}=await import('/src/stores/connectionStore.ts')
              const api=useConnectionStore.getState().apiClient
              const original=api.getMeetingSummary.bind(api)
              api.getMeetingSummary=async id=> {
                const doc=await original(id)
                return {...doc,revision:1,template_id:'prd_review',content_md:[
                  '## 1. 会议信息','风控引擎 V2.3 需求评审 · 产品与架构组',
                  '## 2. 议题列表','灰度切流、超时降级与白名单容量',
                  doc.content_md.replace('## 一、核心结论与已拍板决策','## 3. 核心结论')
                    .replace('## 二、行动待办（Action Items）',['## 4. 需求变更点','大额转账拦截后增加人工复核提示。','## 5. 待确认问题','异步审计告警能否在 5 秒内到达？','## 6. Action Items'].join('\\n'))
                    .replace('## 三、会中标疑与知识库出处溯源','## 7. 风险与依赖')].join('\\n')}
              }
            }""")
    page.get_by_test_id("nav-item-history").click()
    page.locator(".ling-minutes").wait_for(timeout=6000)


def capture(page: Page, name: str, width: int, height: int) -> None:
    tab = name.split("-")[0]
    theme = "dark" if "dark" in name else "light"
    if tab == "splash":
        page.set_viewport_size({"width": 560, "height": 380})
        page.goto((ROOT / "frontend/public/splash.html").as_uri())
        page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
    else:
        route = "readiness" if tab == "minutes" else tab
        url = f"http://127.0.0.1:5179/?demo=figma&theme={theme}&tab={route}"
        if tab == "float":
            width_px, height_px = 400, 540
            url += "&window=floating"
        else:
            width_px, height_px = width, height
        page.set_viewport_size({"width": width_px, "height": height_px})
        page.goto(url, wait_until="load")
        if tab != "float":
            sidebar = page.get_by_test_id("app-sidebar")
            sidebar.wait_for()
            if (sidebar.get_attribute("data-collapsed") == "true") != ("fold" in name):
                page.get_by_test_id("sidebar-collapse-toggle").click()
        page.wait_for_timeout(610)
        if tab == "minutes":
            show_template(page)
        if "privacy" in name:
            page.get_by_test_id("meeting-start-btn").click(timeout=3000)
            page.get_by_test_id("privacy-consent-modal").wait_for()
        if "help" in name:
            page.keyboard.press("F1")
        if "cmd" in name:
            page.keyboard.press("Control+k")
        page.wait_for_timeout(340)
    page.evaluate("""async () => {
        await document.fonts.ready
        await Promise.all([...document.images].map(i => i.decode()))
    }""")
    page.screenshot(path=OUT / f"{name}-{width}.png")
    print(width, name, flush=True)


if __name__ == "__main__":
    w = int(sys.argv[1])
    h = {1440: 900, 1240: 820, 960: 640, 1280: 800}.get(w, 900)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        preview = browser.new_page(locale="zh-CN", reduced_motion="reduce")
        failures = []
        preview.on("pageerror", lambda err: failures.append(str(err)))
        for example in sys.argv[2:]:
            capture(preview, example, w, h)
        browser.close()
        if failures:
            raise RuntimeError(failures)
