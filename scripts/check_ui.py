"""Exercise the real UI; no API calls, credentials, or paid model required."""

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "test-results"


def check() -> None:
    OUTPUT.mkdir(exist_ok=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    with (OUTPUT / "server.log").open("w") as log:
        server = subprocess.Popen(
            [sys.executable, "-m", "davinci.main", "--browser", "--port", str(port)],
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if server.poll() is not None:
                    raise RuntimeError("App failed to start; inspect test-results/server.log")
                try:
                    with urllib.request.urlopen(url, timeout=1) as response:
                        if response.status == 200:
                            break
                except (urllib.error.URLError, TimeoutError):
                    time.sleep(0.15)
            else:
                raise RuntimeError("App startup timed out")
            with (
                tempfile.TemporaryDirectory(
                    prefix="davinci-downloads-", dir=Path.home()
                ) as downloads,
                sync_playwright() as playwright,
            ):
                executable = os.getenv("DAVINCI_TEST_CHROMIUM") or shutil.which("chromium")
                browser = playwright.chromium.launch(
                    executable_path=executable, downloads_path=downloads
                )
                page = browser.new_page(viewport={"width": 1380, "height": 900})
                errors: list[str] = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url)
                expect(page.get_by_text("What do you have in mind?", exact=True)).to_be_visible()
                expect(page.get_by_text("Demo mode", exact=True)).to_be_visible()
                page.locator(".q-img__image--loaded").first.wait_for()
                page.wait_for_function(
                    "Number(getComputedStyle("
                    "document.querySelector('.art-frame img')).opacity) > .99"
                )
                page.screenshot(path=str(OUTPUT / "studio.png"), full_page=True)

                page.get_by_role("button", name="Imagine a surreal landscape", exact=True).click()
                expect(page.locator("textarea")).to_have_value("Imagine a surreal landscape")
                page.get_by_role("button", name="Send message", exact=True).click()
                expect(page.get_by_text("DaVinci demo", exact=True)).to_be_visible()
                expect(page.locator(".message-text").last).to_contain_text("not an AI result")
                expect(page.locator("textarea")).to_be_enabled()
                page.screenshot(path=str(OUTPUT / "conversation.png"), full_page=True)

                # Newlines must not submit; Enter without Shift must submit.
                page.locator("textarea").fill("A follow-up")
                page.locator("textarea").press("Shift+Enter")
                expect(page.locator("textarea")).to_have_value("A follow-up\n")
                page.locator("textarea").press("Enter")
                expect(page.locator(".message.assistant")).to_have_count(2)

                page.get_by_role("button", name="New exploration", exact=True).click()
                expect(page.get_by_text("What do you have in mind?", exact=True)).to_be_visible()
                page.locator("textarea").fill("Cancel this demo")
                page.get_by_role("button", name="Send message", exact=True).click()
                page.get_by_role("button", name="Stop response", exact=True).click()
                expect(page.locator("textarea")).to_be_enabled()
                expect(page.locator(".message.assistant")).to_have_count(0)

                # A second page/client must never inherit the first page's conversation.
                other = browser.new_page()
                other.goto(url)
                expect(other.get_by_text("What do you have in mind?", exact=True)).to_be_visible()
                other.close()
                page.get_by_role("button", name="Imagine a surreal landscape", exact=True).click()
                expect(page.locator(".message.assistant")).to_have_count(2)

                page.get_by_role("button", name="Preview Desert geometry", exact=True).click()
                expect(page.locator(".art-title")).to_have_text("Desert geometry")
                page.get_by_role("button", name="Expand artwork", exact=True).click()
                expect(page.get_by_role("dialog")).to_be_visible()
                page.keyboard.press("Escape")
                expect(page.get_by_role("dialog")).not_to_be_visible()
                with page.expect_download() as download:
                    page.get_by_role("button", name="Download sample artwork", exact=True).click()
                assert download.value.suggested_filename == "dune.svg"

                page.get_by_role("button", name="Gallery", exact=True).click()
                expect(page.locator(".gallery-card")).to_have_count(3)
                page.get_by_role("button", name="Open in studio", exact=True).nth(2).click()
                expect(page.locator(".art-title")).to_have_text("Chromatic bloom")
                page.get_by_role("button", name="Settings", exact=True).click()
                expect(page.get_by_text("Agent connection", exact=True)).to_be_visible()
                page.get_by_role("button", name="Studio", exact=True).click()
                page.set_viewport_size({"width": 390, "height": 844})
                expect(page.locator("textarea")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (
                    "Horizontal overflow at mobile width"
                )
                page.wait_for_function(
                    "Number(getComputedStyle("
                    "document.querySelector('.art-frame img')).opacity) > .99"
                )
                page.screenshot(path=str(OUTPUT / "mobile.png"), full_page=True)
                assert not errors, errors
                browser.close()
                print("PASS: chat, shortcuts, keyboard, cancellation, conversation isolation,")
                print("canvas, gallery, modal, download, settings, and mobile layout.")
                print(f"Screenshots: {OUTPUT}")
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    check()
