"""Launch the live FastAPI + Three.js app, verify zero JS errors, and capture screenshots."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SHOT_DIR = ROOT / "screenshots"


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


PORT = find_free_port()
BASE_URL = f"http://127.0.0.1:{PORT}"


def wait_for_server(timeout_sec: float = 15.0) -> None:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            r = httpx.get(f"{BASE_URL}/api/topology", timeout=1.5)
            if r.status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError("Server failed to become ready within timeout")


def main() -> None:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    py_exe = sys.executable

    proc = subprocess.Popen(
        [
            py_exe,
            "-m",
            "uvicorn",
            "src.server.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(PORT),
            "--log-level",
            "warning",
        ],
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    errors: list[str] = []
    try:
        wait_for_server()

        with sync_playwright() as p:
            browser = None
            for channel in ("chrome", "msedge"):
                try:
                    browser = p.chromium.launch(
                        channel=channel,
                        headless=True,
                        args=[
                            "--enable-webgl",
                            "--ignore-gpu-blocklist",
                            "--use-gl=angle",
                            "--use-angle=swiftshader",
                        ],
                    )
                    print(f"Launched Playwright browser using channel={channel}")
                    break
                except Exception as exc:
                    print(f"Channel {channel} unavailable: {exc}")

            if browser is None:
                raise RuntimeError("Could not launch Chrome or Edge via Playwright")

            page = browser.new_page(viewport={"width": 1600, "height": 940})
            page.on("pageerror", lambda err: errors.append(f"PAGEERROR: {err}"))
            page.on(
                "console",
                lambda msg: errors.append(f"CONSOLE_ERROR: {msg.text}")
                if msg.type == "error"
                else None,
            )

            page.goto(BASE_URL, wait_until="domcontentloaded")
            page.wait_for_selector("canvas", timeout=15000)

            # 1. Explicit FIFO + Bulk Flood so single-lane FIFO queue & red drops appear
            page.click('button.sched-btn[data-sched="FIFO"]')
            page.click('button.preset-btn[data-preset="bulk_flood"]')
            page.click("#btn-reset")
            time.sleep(2.8)
            page.click("#btn-burst")
            time.sleep(0.7)
            page.screenshot(path=str(SHOT_DIR / "01_live_3d_fifo.png"), animations="disabled")
            print("Captured 01_live_3d_fifo.png", flush=True)

            # 2. Switch live to Priority scheduler
            page.click('button.sched-btn[data-sched="PRIORITY"]')
            time.sleep(2.4)
            page.click("#btn-burst")
            time.sleep(0.6)
            page.screenshot(path=str(SHOT_DIR / "02_live_3d_priority.png"), animations="disabled")
            print("Captured 02_live_3d_priority.png", flush=True)

            # 3. Switch live to WFQ + Core R3 close-up camera under VoIP Overload
            page.click('button.preset-btn[data-preset="voip_overload"]')
            page.click('button.sched-btn[data-sched="WFQ"]')
            page.click('button.cam-btn[data-cam="core"]')
            time.sleep(2.4)
            page.screenshot(path=str(SHOT_DIR / "03_live_3d_wfq_core.png"), animations="disabled")
            print("Captured 03_live_3d_wfq_core.png", flush=True)

            # 4. Run 3-Way Comparison Modal (showing Priority starvation vs WFQ fairness!)
            page.click("#btn-compare")
            page.wait_for_selector("#compare-table-body tr", timeout=25000)
            time.sleep(1.0)
            page.screenshot(path=str(SHOT_DIR / "04_compare_modal.png"), animations="disabled")
            print("Captured 04_compare_modal.png", flush=True)

            browser.close()

        if errors:
            print("Browser errors detected:")
            for e in errors:
                print("  ", e)
            raise SystemExit(1)
        print("All live UI checks passed with ZERO console/page errors!")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    main()
