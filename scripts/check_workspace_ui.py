"""End-to-end checks for the persistent desktop workspace's browser-rendered UI.

Uses a temporary workspace, original synthetic raster/text fixtures, and the demo
adapter. No user data, credentials, inference model, or external service needed.
"""

import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from PIL import Image
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "test-results"


def start_server(workspace: Path, log):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "davinci.main",
            "--browser",
            "--port",
            str(port),
            "--workspace",
            str(workspace),
        ],
        cwd=ROOT,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                "Workspace UI startup failed. Inspect test-results/workspace-server.log"
            )
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return process, url
        except (urllib.error.URLError, TimeoutError):
            time.sleep(0.15)
    process.terminate()
    process.wait(timeout=10)
    raise TimeoutError("Workspace UI did not start")


def check() -> None:
    OUTPUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="davinci-ui-workspace-") as directory:
        workspace = Path(directory) / "workspace"
        with (OUTPUT / "workspace-server.log").open("w") as log:
            server, url = start_server(workspace, log)
            try:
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
                    page = browser.new_page(
                        viewport={"width": 1380, "height": 1000}, accept_downloads=True
                    )
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(url)
                    expect(page.get_by_text("Saved locally", exact=True)).to_be_visible()
                    page.get_by_role("button", name="Rename", exact=True).click()
                    dialog = page.get_by_role("dialog")
                    dialog.get_by_label("Name", exact=True).fill("Offline sketches")
                    dialog.get_by_role("button", name="Save", exact=True).click()
                    expect(page.locator(".history-button").first).to_have_text(
                        re.compile("Offline sketches")
                    )
                    page.locator("textarea").fill("A small blue glass sculpture")
                    page.get_by_role("button", name="Send message", exact=True).click()
                    expect(page.locator(".message.assistant")).to_have_count(1)
                    page.get_by_role("button", name="Retry last response", exact=True).click()
                    expect(page.locator(".message.assistant")).to_have_count(1)
                    expect(page.locator(".message.user")).to_have_count(1)
                    expect(page.locator("textarea")).to_be_enabled()
                    page.get_by_role("button", name="Runs", exact=True).click()
                    expect(page.locator(".run-card")).to_have_count(2)
                    expect(page.get_by_text("Attempt 2 · Demo adapter", exact=True)).to_be_visible()
                    page.get_by_role("button", name="Studio", exact=True).click()
                    server.terminate()
                    server.wait(timeout=10)
                    server, url = start_server(workspace, log)
                    page.goto(url)
                    expect(page.locator(".message.user")).to_have_count(1)
                    expect(page.locator(".history-button").first).to_have_text(
                        re.compile("Offline sketches")
                    )
                    page.get_by_role("button", name="Duplicate", exact=True).click()
                    expect(page.locator(".history-button")).to_have_count(2)
                    expect(page.locator(".section-heading .muted")).to_contain_text(
                        re.compile("copy", re.IGNORECASE)
                    )
                    page.locator(".conversation-actions").get_by_role(
                        "button", name="Archive", exact=True
                    ).click()
                    expect(page.locator(".history-button")).to_have_count(1)
                    page.locator(".sidebar").get_by_role(
                        "button", name="Archive", exact=True
                    ).click()
                    expect(page.locator(".archive-card")).to_have_count(1)
                    page.get_by_role("button", name="Restore exploration", exact=True).click()
                    expect(page.locator(".history-button")).to_have_count(2)
                    expect(page.locator(".section-heading .muted")).to_contain_text(
                        re.compile("copy", re.IGNORECASE)
                    )
                    page.locator(".conversation-actions").get_by_role(
                        "button", name="Archive", exact=True
                    ).click()
                    expect(page.locator(".history-button")).to_have_count(1)
                    page.locator(".sidebar").get_by_role(
                        "button", name="Archive", exact=True
                    ).click()
                    page.get_by_role("button", name="Delete exploration", exact=True).click()
                    page.get_by_role("dialog").get_by_role(
                        "button", name="Delete exploration", exact=True
                    ).click()
                    expect(page.locator(".archive-card")).to_have_count(0)

                    page.get_by_role("button", name="Gallery", exact=True).click()
                    image = io.BytesIO()
                    Image.new("RGB", (160, 100), "steelblue").save(image, format="PNG")
                    page.locator(".library-upload input[type=file]").set_input_files(
                        {
                            "name": "reference.png",
                            "mimeType": "image/png",
                            "buffer": image.getvalue(),
                        }
                    )
                    expect(page.locator(".imported-card")).to_have_count(1)
                    imported = page.locator(".imported-card")
                    imported.get_by_role("button", name="Open in studio", exact=True).click()
                    expect(page.locator(".art-title")).to_have_text("reference.png")
                    page.get_by_role("button", name="Zoom in", exact=True).click()
                    expect(page.locator(".zoom-label")).to_have_text("125%")
                    viewport = page.locator(".pan-viewport")
                    assert viewport.evaluate("el => el.scrollWidth > el.clientWidth")
                    bounds = viewport.bounding_box()
                    page.mouse.move(bounds["x"] + bounds["width"] * 0.7, bounds["y"] + 60)
                    page.mouse.down()
                    page.mouse.move(bounds["x"] + 20, bounds["y"] + 60, steps=5)
                    page.mouse.up()
                    assert viewport.evaluate("el => el.scrollLeft > 0"), (
                        "Image panning did not move"
                    )
                    page.get_by_role("button", name="Fit", exact=True).click()
                    expect(page.locator(".zoom-label")).to_have_text("100%")
                    page.get_by_role("button", name="Compare images", exact=True).click()
                    page.get_by_role("dialog").get_by_role(
                        "button", name="Compare side by side", exact=True
                    ).click()
                    expect(page.locator(".comparison-image")).to_have_count(2)
                    page.keyboard.press("Escape")
                    page.get_by_role("button", name="Gallery", exact=True).click()
                    page.locator(".imported-card").get_by_role(
                        "button", name=re.compile("Toggle favourite")
                    ).click()
                    page.get_by_text("Favourites only", exact=True).click()
                    expect(page.locator(".gallery-card")).to_have_count(1)
                    page.locator(".imported-card").get_by_role(
                        "button", name=re.compile("Edit reference")
                    ).click()
                    page.get_by_role("dialog").get_by_label("Reference name", exact=True).fill(
                        "reference-study.png"
                    )
                    page.get_by_role("dialog").get_by_label("Notes", exact=True).fill(
                        "Explicit offline test fixture."
                    )
                    page.get_by_role("dialog").get_by_role(
                        "button", name="Save details", exact=True
                    ).click()
                    expect(page.locator(".imported-card .gallery-title")).to_have_text(
                        "reference-study.png"
                    )
                    page.get_by_label("Search library", exact=True).fill("no-match")
                    expect(
                        page.get_by_text(
                            "No matching files. Import a reference or clear your filters.",
                            exact=True,
                        )
                    ).to_be_visible()
                    page.get_by_label("Search library", exact=True).fill("")
                    expect(page.locator(".q-dialog")).to_have_count(0)
                    expect(page.locator(".q-notification")).to_have_count(0, timeout=8000)
                    page.screenshot(path=str(OUTPUT / "workspace-library.png"), full_page=True)

                    page.get_by_role("button", name="Studio", exact=True).click()
                    page.get_by_role("button", name="Attach reference", exact=True).click()
                    page.get_by_role("dialog").locator("input[type=file]").set_input_files(
                        {
                            "name": "fixture.md",
                            "mimeType": "text/markdown",
                            "buffer": b"<script>window.__untrusted=true</script>\nReference notes.",
                        }
                    )
                    expect(page.locator(".attachment-chip")).to_have_count(1)
                    page.locator(".attachment-chip").get_by_role(
                        "button", name="fixture.md", exact=True
                    ).click()
                    expect(page.locator(".text-preview")).to_contain_text("<script>")
                    assert page.locator(".text-preview script").count() == 0
                    assert page.evaluate("window.__untrusted === undefined")
                    page.keyboard.press("Escape")
                    page.get_by_role("button", name="Briefs", exact=True).click()
                    page.get_by_label("Subject", exact=True).fill("a glass bird")
                    page.get_by_label("Lighting", exact=True).fill("soft studio light")
                    page.get_by_role("button", name="Use brief in studio", exact=True).click()
                    expect(page.locator("textarea")).to_have_value(re.compile("a glass bird"))
                    page.get_by_role("button", name="Briefs", exact=True).click()
                    page.get_by_role("button", name="New preset", exact=True).click()
                    dialog = page.get_by_role("dialog")
                    dialog.get_by_label("Preset title", exact=True).fill("Offline preset")
                    dialog.get_by_label("Prompt template", exact=True).fill(
                        "A {subject}, lit with {lighting}."
                    )
                    dialog.get_by_role("button", name="Save preset", exact=True).click()
                    preset = page.locator(".preset-card").filter(
                        has=page.get_by_text("Offline preset", exact=True)
                    )
                    expect(preset).to_be_visible()
                    preset.get_by_role("button", name="Fill preset", exact=True).click()
                    page.get_by_role("dialog").get_by_label("Subject", exact=True).fill("boat")
                    page.get_by_role("dialog").get_by_label("Lighting", exact=True).fill(
                        "soft light"
                    )
                    page.get_by_role("dialog").get_by_role(
                        "button", name="Use preset in studio", exact=True
                    ).click()
                    expect(page.locator("textarea")).to_have_value("A boat, lit with soft light.")
                    page.get_by_role("button", name="Settings", exact=True).click()
                    page.get_by_role("combobox", name="Theme", exact=True).click()
                    page.get_by_role("option", name="dark", exact=True).click()
                    expect(page.locator("body")).to_have_class(re.compile("body--dark"))
                    page.reload()
                    expect(page.locator("body")).to_have_class(re.compile("body--dark"))
                    expect(page.locator(".attachment-chip")).to_have_count(1)
                    page.screenshot(path=str(OUTPUT / "workspace-studio.png"), full_page=True)
                    with page.expect_download() as download:
                        page.get_by_role("button", name="Export conversation", exact=True).click()
                    export_file = OUTPUT / "conversation-export.json"
                    download.value.save_as(export_file)
                    assert isinstance(json.loads(export_file.read_text()), dict)
                    page.get_by_role("button", name="Settings", exact=True).click()
                    with page.expect_download() as download:
                        page.get_by_role("button", name="Export workspace", exact=True).click()
                    archive_path = OUTPUT / "workspace-export.zip"
                    download.value.save_as(archive_path)
                    assert zipfile.is_zipfile(archive_path)
                    archive_bytes = archive_path.read_bytes()
                    page.get_by_role("button", name="Import workspace", exact=True).click()
                    page.get_by_role("dialog").locator("input[type=file]").set_input_files(
                        {
                            "name": "workspace.zip",
                            "mimeType": "application/zip",
                            "buffer": archive_bytes,
                        }
                    )
                    expect(page.locator(".history-button")).to_have_count(2)
                    page.get_by_role("button", name="Briefs", exact=True).click()
                    expect(page.get_by_text("Offline preset", exact=True)).to_be_visible()
                    assert not errors, errors
                    browser.close()
                    print(
                        "PASS: persistent restart, rename/duplicate/archive/restore/delete, retry,"
                    )
                    print(
                        "library import/favourites/notes, image zoom/pan/compare, safe references,"
                    )
                    print(
                        "briefs/presets, persisted theme, conversation/workspace export and import."
                    )
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


if __name__ == "__main__":
    check()
