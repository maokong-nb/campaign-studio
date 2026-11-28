"""Bootstrap the unpacked project and serve its bundled frontend on loopback."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(*args):
    subprocess.run([str(arg) for arg in args], cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description="启动场序活动工作室")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--with-browser", action="store_true", help="重新检查 Playwright 浏览器（默认包含验收）")
    modes.add_argument("--no-browser", action="store_true", help="轻量安装，跳过浏览器依赖")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not (3, 11) <= sys.version_info[:2] <= (3, 13):
        parser.error("请使用 Python 3.11、3.12 或 3.13")
    if not 1 <= args.port <= 65535:
        parser.error("端口应在 1 到 65535 之间")
    if not (ROOT / "web/dist/index.html").is_file():
        parser.error("缺少 web/dist，请先在 web 目录执行 npm ci 和 npm run build")
    if not PYTHON.is_file():
        venv.EnvBuilder(with_pip=True).create(ENV)
    requirements = [ROOT / "server/requirements.lock"]
    if not args.no_browser:
        requirements.append(ROOT / "server/requirements-browser.txt")
    fingerprint = hashlib.sha256(b"".join(path.read_bytes() for path in requirements)).hexdigest()
    marker = ENV / ".studio-dependencies"
    if not marker.is_file() or marker.read_text().strip() != fingerprint:
        command = [PYTHON, "-m", "pip", "install", "--disable-pip-version-check"]
        for path in requirements:
            command.extend(("-r", path))
        run(*command)
        marker.write_text(fingerprint)
    if not args.no_browser:
        # Playwright installs its managed Chromium only if the host has no Chrome.
        run(PYTHON, "-m", "scripts.setup_browser")
    origin = f"http://127.0.0.1:{args.port}"
    print(f"活动工作室  {origin}\n已发布页面  {origin}/live", flush=True)
    env = dict(os.environ, CAMPAIGN_ORIGIN=origin)
    return subprocess.call([str(PYTHON), "-m", "uvicorn", "server.main:app", "--host",
                            "127.0.0.1", "--port", str(args.port)], cwd=ROOT, env=env)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
