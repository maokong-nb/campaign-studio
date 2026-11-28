"""End-to-end walkthrough using the packaged UI, a real server and a disposable database."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

from server.browser_audit import installed_chrome

ROOT = Path(__file__).resolve().parents[1]


def verify(origin, screenshots):
    with sync_playwright() as client:
        browser = client.chromium.launch(executable_path=installed_chrome(), headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="zh-CN")
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            page.goto(origin)
            ui = page.get_by_test_id
            expect(page.get_by_role("heading", name="创建电商活动")).to_be_visible()
            expect(ui("claim")).to_be_enabled()
            if screenshots:
                page.screenshot(path=str(screenshots / "editor.png"))
            for value, label in [("regular", "仅限会员领取"), ("guest", "请先登录")]:
                ui("preview-identity").select_option(value)
                expect(ui("claim")).to_contain_text(label)
                expect(ui("claim")).to_be_disabled()
            ui("preview-identity").select_option("member")
            ui("prompt").fill("把优惠券改成满 300 减 50，库存 600 张")
            ui("generate").click()
            expect(page.locator(".ticket")).to_contain_text("300")
            ui("block-hero").click()
            page.get_by_label("活动标题", exact=True).fill("城市会员日")
            ui("save-edit").click()
            expect(page.locator(".poster-head h2")).to_have_text("城市会员日")
            ui("select-scope").select_option("claimedLabel")
            ui("prompt").fill("把文案改成去逛会场")
            ui("generate").click()
            expect(ui("prompt")).to_have_value("")
            expect(page.locator(".poster-head h2")).to_have_text("城市会员日")

            def acceptance(expected):
                with page.expect_response(lambda r: r.url.endswith("/api/agent/browser-run") and r.request.method == "POST", timeout=65000) as ticket:
                    ui("browser-run").click()
                report = ticket.value.json()
                assert report["status"] == expected, json.dumps(report, ensure_ascii=False)
                return report

            ui("tab-replay").click()
            baseline = acceptance("failed")
            assert baseline["finding"] == "unreconciled_commit"
            with page.expect_response(lambda r: r.url.endswith("/api/agent/evolve")) as run:
                ui("evolve").click()
            result = run.value.json()
            assert result["config"]["recoverTimeout"] and result["report"]["browserEvidence"]
            repaired = acceptance("passed")
            assert repaired["finding"] == "reconciled_commit"
            ui("publish").click()
            expect(ui("live-link")).to_be_visible()
            ui("tab-history").click()
            with page.expect_response(lambda r: r.url.endswith("/api/restore")):
                page.get_by_role("button", name="恢复此版本").last.click()
            expect(page.locator(".poster-head h2")).to_have_text("会员生活节")
            page.goto(origin + "/live")
            expect(page.locator(".poster-head h2")).to_have_text("城市会员日")
            ui("claim").click()
            expect(ui("preview-status")).to_have_text("领取成功")
            page.reload()
            expect(ui("claim")).to_contain_text("去逛会场")
            ui("claim").click()
            expect(page.locator("#catalog")).to_be_focused()
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.locator("body").evaluate("(node) => node.scrollWidth <= window.innerWidth")
            if screenshots:
                page.screenshot(path=str(screenshots / "consumer-mobile.png"))
            page.goto(origin)
            expect(ui("generate")).to_be_visible()
            assert page.locator("body").evaluate("(node) => node.scrollWidth <= window.innerWidth")
            if screenshots:
                page.screenshot(path=str(screenshots / "editor-mobile.png"))
            assert not errors, errors
            return {"browserBaseline": baseline["finding"], "browserAfter": repaired["finding"],
                    "offline": result["report"]["comparison"], "pageErrors": errors}
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path, help="optional directory for rendered PNGs")
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="campaign-e2e-") as tmp:
        env = dict(os.environ, DATABASE_URL="sqlite:///" + str(Path(tmp) / "test.db"),
                   CAMPAIGN_AGENT_BACKEND="rules", CAMPAIGN_ORIGIN=origin)
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "server.main:app", "--host",
                                 "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                                cwd=ROOT, env=env)
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("临时 Web 服务启动失败")
                try:
                    with urlopen(origin + "/api/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(.1)
            else:
                raise RuntimeError("临时 Web 服务未就绪")
            print(json.dumps(verify(origin, args.screenshots), ensure_ascii=False, indent=2))
        finally:
            proc.terminate()
            proc.wait(timeout=15)


if __name__ == "__main__":
    main()
