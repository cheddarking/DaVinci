"""Drive the actual Qt desktop webview through a temporary loopback debug port.

Linux graphical-session smoke check. Remote debugging is enabled only for this
check, never for a normal DaVinci launch. Requires the dev extra, not Chromium.
"""

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main() -> None:
    if sys.platform != "linux":
        raise SystemExit(
            "This native driver targets Linux/Qt; test other native backends separately."
        )
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--executable", type=Path, help="Test a packaged executable instead of source"
    )
    args = parser.parse_args()
    command = (
        [str(args.executable.resolve()), "--software-rendering", "--ephemeral"]
        if args.executable
        else [sys.executable, "-m", "davinci.main", "--software-rendering", "--ephemeral"]
    )
    output = ROOT / "test-results"
    output.mkdir(exist_ok=True)
    debug_port = free_port()
    env = {**os.environ, "QTWEBENGINE_REMOTE_DEBUGGING": f"127.0.0.1:{debug_port}"}
    with (output / "native.log").open("w") as log:
        process = subprocess.Popen(
            command,
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            endpoint = f"http://127.0.0.1:{debug_port}"
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("Native launch failed; inspect test-results/native.log")
                try:
                    with urllib.request.urlopen(f"{endpoint}/json/version", timeout=1) as response:
                        json.load(response)
                        break
                except (urllib.error.URLError, TimeoutError):
                    time.sleep(0.2)
            else:
                raise RuntimeError("Native debug endpoint did not start")
            with sync_playwright() as playwright:
                browser = playwright.chromium.connect_over_cdp(endpoint, no_defaults=True)
                page = browser.contexts[0].pages[0]
                expect(page.get_by_text("What do you have in mind?", exact=True)).to_be_visible(
                    timeout=20000
                )
                assert page.title() == "DaVinci"
                page.locator("textarea").fill("A native desktop test")
                page.get_by_role("button", name="Send message", exact=True).click()
                expect(page.get_by_text("DaVinci demo", exact=True)).to_be_visible()
                page.wait_for_function(
                    "Number(getComputedStyle("
                    "document.querySelector('.art-frame img')).opacity) > .99"
                )
                page.screenshot(path=str(output / "native.png"))
                page.get_by_role("button", name="Gallery", exact=True).click()
                expect(page.locator(".gallery-card")).to_have_count(3)
                print("PASS: actual native Qt window renders and handles chat and gallery.")
                browser.close()
        finally:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()


if __name__ == "__main__":
    main()
