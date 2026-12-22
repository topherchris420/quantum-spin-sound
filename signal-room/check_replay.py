"""Offline browser check of "Watch a real recording.html".

Run: python check_replay.py /path/to/chromium [screenshot folder]
"""
from pathlib import Path
import sys

from playwright.sync_api import expect, sync_playwright


def main(executable, shots=None):
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=executable)
        for name, width in (("phone", 390), ("desktop", 1200)):
            page = browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce", offline=True)
            network, errors = [], []
            page.on("request", lambda r: network.append(r.url) if r.url.startswith("http") else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(Path(__file__).with_name("Watch a real recording.html").as_uri())
            expect(page.locator("#play")).to_have_text("Play")          # nothing starts by itself
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "page scrolls sideways"
            if shots:
                page.screenshot(path=f"{shots}/{name}.png", full_page=True)
            seek = page.locator("#seek")
            seek.focus()
            page.keyboard.press("Home")
            expect(page.locator("#truth")).to_have_text("Empty room")
            expect(page.locator("#verdict")).to_have_text("Right.")
            page.locator("#play").focus()
            page.keyboard.press("Enter")
            expect(page.locator("#play")).to_have_text("Pause")
            page.wait_for_timeout(400)
            page.keyboard.press("Enter")
            assert int(seek.input_value()) > 0, "replay did not advance"
            page.locator("#worst").click()
            expect(page.locator("#about")).to_contain_text("caught 0%")
            expect(page.locator("#verdict")).to_have_text("Missed it.")
            assert not network and not errors, (network, errors)
            page.close()
        browser.close()
    print("Replay check passed")


if __name__ == "__main__":
    main(*sys.argv[1:3])
