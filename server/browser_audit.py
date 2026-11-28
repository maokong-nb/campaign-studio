"""An actual Chromium run against the local draft. The live campaign is never opened."""
import asyncio
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Request

from .database import studio_row
from .schemas import Mutation

router = APIRouter()
_run_lock = asyncio.Lock()


def installed_chrome():
    custom = os.getenv("CAMPAIGN_CHROME")
    if custom:
        return custom
    if sys.platform == "darwin":
        candidates = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    elif sys.platform == "win32":
        candidates = [str(Path(os.environ.get(key, "")) / "Google/Chrome/Application/chrome.exe")
                      for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    else:
        candidates = ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"]
    return next((path for path in candidates if Path(path).is_file()), None)


def browser_origin():
    origin = os.getenv("CAMPAIGN_ORIGIN", "http://127.0.0.1:8000").rstrip("/")
    url = urlparse(origin)
    if url.scheme != "http" or url.hostname not in {"127.0.0.1", "localhost", "::1"} or url.path or url.query or url.fragment or url.username or url.password:
        raise ValueError("CAMPAIGN_ORIGIN 需要是不含路径的本机 HTTP 地址")
    return origin


async def exercise(origin, revision, report):
    from playwright.async_api import async_playwright, expect

    def note(title, detail):
        report["steps"].append({"title": title, "detail": detail})

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=installed_chrome(), headless=True)
        try:
            ctx = await browser.new_context(viewport={"width": 1360, "height": 900}, locale="zh-CN")
            await ctx.add_cookies([{"name": "studio_audit", "value": uuid.uuid4().hex, "url": origin}])
            page = await ctx.new_page()
            page.set_default_timeout(10000)
            readbacks = []

            def on_response(response):
                if response.request.method == "GET" and urlparse(response.url).path == "/api/preview/claim":
                    readbacks.append(response.status)

            await page.goto(origin, wait_until="domcontentloaded")
            state = await (await ctx.request.get(origin + "/api/state")).json()
            if state["revision"] != revision:
                raise ValueError("浏览器加载期间草稿版本发生变化，请重新验收")
            if "coupon" not in state["config"]["blocks"]:
                note("跳过领券场景", "当前草稿未启用优惠券组件。")
                return
            select = page.get_by_test_id("preview-identity")
            await select.select_option("member")
            await page.get_by_test_id("fault-toggle").check()
            button = page.get_by_test_id("claim")
            await expect(button).not_to_contain_text("加载中")
            if not await button.is_enabled():
                note("领取条件未满足", "会员按钮显示「" + (await button.inner_text()).strip() + "」。请检查活动开始时间和库存。")
                return
            note("打开预览并启用故障", f"版本 {revision}，独立会员会话，模拟丢弃本次成功响应。")
            page.on("response", on_response)
            async with page.expect_response(lambda r: r.request.method == "POST" and urlparse(r.url).path == "/api/preview/claim") as result:
                await button.click()
            response = await result.value
            receipt = await response.json()
            if response.status != 200 or not receipt.get("claimed"):
                note("领取未提交", f"POST /api/preview/claim → {response.status}")
                return
            note("领券已提交", f"服务端已登记领取，余量 {receipt['remaining']}。")
            status = page.get_by_test_id("preview-status")
            await expect(status).to_have_text(re.compile("响应超时|已核对服务端记录"))
            message = (await status.inner_text()).strip()
            payload = response.request.post_data_json
            confirmation = await ctx.request.get(origin + "/api/preview/claim", params=payload)
            confirmed = await confirmation.json()
            note("核对界面与领取记录", f"页面「{message}」；独立读取 claimed={confirmed.get('claimed')}；页面回查次数 {len(readbacks)}。")
            if not confirmed.get("claimed"):
                return
            recovered = bool(200 in readbacks and "已核对服务端记录，领取成功" in message)
            report.update(status="passed" if recovered else "failed",
                          finding="reconciled_commit" if recovered else "unreconciled_commit")
        finally:
            await browser.close()


@router.get("/api/agent/browser-run")
def latest(request: Request):
    with request.app.state.store.transaction() as db:
        return studio_row(db).browser_report or None


@router.post("/api/agent/browser-run")
async def run_browser(body: Mutation, request: Request):
    if _run_lock.locked():
        raise HTTPException(409, "已有浏览器验收正在运行")
    async with _run_lock:
        store = request.app.state.store
        with store.transaction() as db:
            if studio_row(db).revision != body.revision:
                raise HTTPException(409, "草稿已更新，请刷新")
        report = {"revision": body.revision, "status": "inconclusive", "finding": "not_exercised",
                  "observedAt": datetime.now(timezone.utc).isoformat(), "steps": []}
        try:
            await asyncio.wait_for(exercise(browser_origin(), body.revision, report), timeout=45)
        except ImportError:
            raise HTTPException(503, "浏览器验收需要 Playwright。请运行 python start.py --with-browser") from None
        except (ValueError, asyncio.TimeoutError) as exc:
            report["steps"].append({"title": "未完成验收", "detail": str(exc) or "等待浏览器超时"})
        except Exception as exc:
            # Playwright includes host-specific launch logs. Expose only the first line.
            message = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            report["steps"].append({"title": "浏览器运行失败", "detail": message[:320] + "。可运行 python start.py --with-browser 配置 Chromium。"})
        with store.transaction(write=True) as db:
            studio = studio_row(db, lock=True)
            if studio.revision != body.revision:
                raise HTTPException(409, "验收过程中版本发生变化，请针对新草稿重试")
            studio.browser_report = report
        return report
