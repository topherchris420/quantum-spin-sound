"""Optional smoke test using Playwright and an installed Chromium browser.

Run: python check_offline_browser.py /path/to/chromium
No server, network, model or capture device is needed.
"""
from pathlib import Path
import re
import sys
from time import monotonic

from playwright.sync_api import expect, sync_playwright


def wait_until(page, condition, description, timeout=5):
    """Poll through the test driver; page-side wait_for_function requires unsafe-eval."""
    deadline = monotonic() + timeout
    while not condition():
        if monotonic() >= deadline:
            raise AssertionError(f"Timed out: {description}")
        page.wait_for_timeout(50)


def main(executable):
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=executable)
        page = browser.new_page(viewport={"width": 390, "height": 844}, reduced_motion="reduce", offline=True)
        network, errors = [], []
        page.on("request", lambda request: network.append(request.url) if request.url.startswith(("http:", "https:", "ws:", "wss:")) else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script("""window.captureCalls = 0;
            for (const name of ['getUserMedia', 'getDisplayMedia']) {
                if (navigator.mediaDevices) navigator.mediaDevices[name] = () => {
                    window.captureCalls++; throw Error('Unexpected device access');
                };
            }
            const create = AudioContext.prototype.createGain;
            window.testGains = [];
            AudioContext.prototype.createGain = function () {
                const gain = create.call(this); testGains.push(gain); return gain;
            };""")
        page.goto(Path(__file__).with_name("Try Signal Room.html").as_uri())
        lag, sync = page.locator("#lag"), page.locator("#sync")
        audio = page.locator("#audio")
        expect(lag).to_have_text("+233 ms")
        expect(sync).to_have_text("1.00")
        expect(audio).to_have_attribute("aria-pressed", "false")
        assert page.evaluate("testGains.length") == 0
        before = page.locator("#plate").evaluate("(c)=>c.toDataURL()")
        page.get_by_role("button", name="Sound leads").press("Space")
        expect(lag).to_have_text("-267 ms")
        expect(page.locator("#receipts")).to_contain_text("B leads A")
        page.get_by_role("button", name="Break the rhythm").click()
        expect(lag).to_have_text("—")
        expect(page.locator("#readout")).to_contain_text("by chance")
        expect(page.locator("#tension")).to_have_text("1.00")
        wait_until(page, lambda: page.locator("#plate").evaluate("(c)=>c.toDataURL()") != before,
                   "the plate should change with the signal")
        audio.click()
        expect(audio).to_have_text("Sound on")
        wait_until(page, lambda: page.evaluate("testGains[0]?.gain.value > .01"),
                   "sound should fade in after opt-in")
        page.get_by_role("button", name="Pause").click()
        expect(page.locator("#status")).to_contain_text(re.compile("Paused"))
        wait_until(page, lambda: page.evaluate("testGains[0]?.gain.value < .001"),
                   "pausing should mute the output")
        audio.click()
        page.get_by_role("button", name="Resume").click()
        expect(audio).to_have_text("Sound off")
        # Across at least one analysis update, the mute envelope must stay quiet.
        peak = page.evaluate("""() => new Promise(resolve => {
            const end = performance.now() + 300;
            let max = 0;
            const frame = () => {
                max = Math.max(max, testGains[0].gain.value);
                if (performance.now() >= end) resolve(max);
                else requestAnimationFrame(frame);
            };
            requestAnimationFrame(frame);
        })""")
        assert peak < .001, peak
        assert page.evaluate("captureCalls") == 0
        assert not network, network
        assert not errors, errors
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        browser.close()
        print("Offline Chromium: lag both ways, chance withholding, changing canvas, keyboard, opt-in audio, mute, zero network/device calls.")


if __name__ == "__main__":
    main(sys.argv[1])
