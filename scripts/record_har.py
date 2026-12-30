"""Record a HAR from a site with Playwright.

Usage:
    python record_har.py <url> <out.har> [seconds_to_wait]

Set CHROME_PATH to use a specific Chromium/Chrome binary; otherwise
Playwright's own bundled browser is used (run `playwright install chromium`).
"""
import os
import sys
from playwright.sync_api import sync_playwright

url = sys.argv[1]
har = sys.argv[2]
wait_s = int(sys.argv[3]) if len(sys.argv) > 3 else 6
chrome = os.environ.get("CHROME_PATH") or None

with sync_playwright() as p:
    kwargs = {"headless": True, "args": ["--no-sandbox", "--disable-dev-shm-usage"]}
    if chrome:
        kwargs["executable_path"] = chrome
    b = p.chromium.launch(**kwargs)
    ctx = b.new_context(record_har_path=har, record_har_content="embed",
                        viewport={"width": 1366, "height": 900},
                        locale="en-US")
    page = ctx.new_page()
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(wait_s * 1000)
    page.mouse.wheel(0, 1500)
    page.wait_for_timeout(3000)
    print("title:", page.title())
    ctx.close()
    b.close()
print("HAR written:", har)
