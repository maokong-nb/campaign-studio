"""Use a local Chromium browser if available, or install Playwright Chromium."""
import subprocess
import sys
from pathlib import Path

from server.browser_audit import installed_chrome


def main():
    browser = installed_chrome()
    if browser:
        if not Path(browser).is_file():
            raise SystemExit(f"找不到 CAMPAIGN_CHROME 指向的浏览器：{browser}")
        print(f"验收浏览器  {browser}")
    else:
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)


if __name__ == "__main__":
    main()
