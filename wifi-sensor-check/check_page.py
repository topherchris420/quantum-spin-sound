"""Browser check of the sensor check page, offline, on phone and desktop widths.

Run: python check_page.py /path/to/chromium
"""
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright

PAGE = Path(__file__).with_name("index.html").as_uri()


def recording(truth, sensor, head="time,truth,sensor"):
    names = dict(e="empty", s="still", w="walking")
    return head + "\n" + "\n".join(f"{i},{names[c]},{v}" for i, (c, v) in enumerate(zip(truth, sensor))) + "\n"


def main(executable):
    with sync_playwright() as p, tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        browser = p.chromium.launch(executable_path=executable)
        for width in (360, 1280):
            page = browser.new_page(viewport={"width": width, "height": 900}, offline=True, reduced_motion="reduce")
            network, errors = [], []
            page.on("request", lambda r: network.append(r.url) if r.url.startswith("http") else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(PAGE)
            facts, cannot = page.locator("#facts"), page.locator("#cannot")

            def give(**files):
                paths = []
                for name, text in files.items():
                    path = tmp / (name.replace("_", " ") + ".csv")
                    path.write_bytes(text if isinstance(text, bytes) else text.encode())
                    paths.append(str(path))
                page.set_input_files("#files", paths)

            # the sample
            expect(page.locator("#what")).to_have_text("Our own detector, tested the same way")
            expect(facts).to_contain_text("walks noticed")
            sample_code = page.locator("#code").inner_text()
            assert len(sample_code) == 19, sample_code
            before = facts.inner_text()
            page.locator("#trigger").focus()
            for _ in range(4):
                page.keyboard.press("ArrowLeft")
            expect(cannot).to_contain_text("tuning")
            assert facts.inner_text() != before and page.locator("#code").inner_text() != sample_code
            page.locator("#reset").click()
            assert facts.inner_text() == before
            expect(page.locator("#code")).to_have_text(sample_code)

            # someone's own recordings
            good = recording("e" * 30 + "w" * 20 + "e" * 30, "0" * 35 + "1" * 20 + "0" * 25)
            give(kitchen=good, hall_2=good.replace("30,walking,0", "30,walking,1"))
            expect(page.locator("#what")).to_contain_text("2 recordings")
            expect(facts).to_contain_text("2 of 2")
            expect(page.locator("#tune")).to_be_hidden()
            expect(cannot).to_contain_text("at least five")
            one = page.locator("#code").inner_text()
            give(renamed=good, hall_2=good.replace("30,walking,0", "30,walking,1"))
            expect(page.locator("#code")).to_have_text(one)              # same content, same code

            # play, scrub and pick by keyboard
            page.locator("#play").focus()
            page.keyboard.press("Enter")
            page.wait_for_function("document.getElementById('seek').value > 0")
            page.keyboard.press("Enter")
            expect(page.locator("#play")).to_have_text("Play")
            page.locator(".strip").nth(1).focus()
            page.keyboard.press("Enter")
            expect(page.locator(".strip").nth(1)).to_have_attribute("aria-pressed", "true")

            # a missed walk can be watched on its own, and a finished recording says how it went
            page.locator("#back").click()
            expect(page.locator("#miss")).to_have_text("Watch a missed walk")
            expect(page.locator("#alarm")).to_be_hidden()
            page.locator("#miss").click()
            expect(page.locator("#miss")).to_have_text("Next missed walk")
            expect(page.locator("#call")).to_have_text("Missed", timeout=20000)
            expect(page.locator("#play")).to_have_text("Play", timeout=20000)      # stops after that walk
            page.locator(".strip").nth(0).click()
            page.locator("#seek").fill("995")
            page.locator("#play").click()
            expect(page.locator("#play")).to_have_text("Play again", timeout=20000)
            expect(page.locator("#call")).to_have_text("1 of 3")
            expect(page.locator("#sum")).to_have_text("walks noticed")
            expect(page.locator("#words")).to_be_hidden()
            page.locator(".strip").nth(10).click()
            expect(page.locator("#words")).to_be_visible()
            noisy = recording("e" * 40, "0" * 10 + "1" * 5 + "0" * 25)
            give(noisy=noisy)
            expect(page.locator("#alarm")).to_have_text("Watch a false alarm")
            expect(page.locator("#miss")).to_be_hidden()
            give(kitchen=good, hall_2=good.replace("30,walking,0", "30,walking,1"))
            expect(page.locator("#code")).to_have_text(one)

            # the report
            page.fill("#sensor", "<b>Node</b> & 1")
            with page.expect_download() as got:
                page.locator("#save").click()
            text = Path(got.value.path()).read_text()
            assert "&#60;b&#62;Node" in text and "<b>Node" not in text and one in text and "Self-check" in text
            assert "<script" not in text and "http" not in text.replace("http-equiv", "")
            report = browser.new_page(viewport={"width": width, "height": 900})
            path = tmp / "report.html"
            path.write_text(text)
            report.goto(path.as_uri())
            assert report.evaluate("document.documentElement.scrollWidth <= innerWidth"), "report scrolls sideways"
            assert report.locator("svg rect").count() > 6
            report.close()

            # readings need a trigger before any result shows
            give(readings=recording("e" * 20 + "w" * 20, [0.1] * 20 + [0.9] * 20))
            expect(page.locator("#ask")).to_be_visible()
            expect(page.locator("#what")).to_contain_text("2 recordings")
            page.fill("#first", "zero")
            page.keyboard.press("Enter")
            expect(page.locator("#askwhy")).to_contain_text("number above zero")
            page.fill("#first", "0,5")
            page.keyboard.press("Enter")
            expect(facts).to_contain_text("1 of 1")
            expect(page.locator("#tune")).to_be_visible()
            assert "tuning" not in cannot.inner_text()

            # files it can't read say why, and don't wipe what is there
            give(photo=b"\x89PNG\x00\x00", words=recording("e", "0") + "1,dancing,1\n", nothing="", columns="a,b\n1,2\n")
            problems = page.locator("#problems")
            for part in ("4 files", "isn’t a text file", "line 3", "dancing", "empty", "Name them time, truth and sensor"):
                expect(problems).to_contain_text(part)
            expect(facts).to_contain_text("1 of 1")
            give(photo=b"\x89PNG\x00\x00", fine=good)
            expect(problems).to_contain_text("The other 1 is below")
            page.locator("#back").click()
            expect(problems).to_be_hidden()
            expect(page.locator("#code")).to_have_text(sample_code)

            with page.expect_download() as got:                          # the example works in the tool
                page.locator("#example").click()
            page.set_input_files("#files", got.value.path())
            expect(page.locator("#what")).to_contain_text("1 recording")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "page scrolls sideways"
            assert not network and not errors, (network, errors)
            page.close()
        browser.close()

        # the 3D: it draws, it comes apart, the room follows the recording, and without WebGL the words stay
        for gl in (True, False):
            browser = p.chromium.launch(executable_path=executable, args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] if gl else ["--disable-gpu", "--disable-3d-apis"])
            page, errors = browser.new_page(viewport={"width": 1000, "height": 640}, offline=True), []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(PAGE)
            expect(page.locator("#facts")).to_contain_text("walks noticed")
            if gl:
                page.wait_for_timeout(1500)
                whole = page.screenshot(timeout=90000)
                page.evaluate("document.documentElement.style.scrollBehavior = 'auto'; scrollTo(0, (document.getElementById('apart').offsetHeight - innerHeight) * .55)")
                expect(page.locator(".cap.on h2")).to_have_text("The radio needs packets", timeout=30000)
                expect(page.locator(".tag.on")).to_have_text("Radio shield")
                assert page.screenshot(timeout=90000) != whole
                page.evaluate("document.getElementById('look').scrollIntoView()")
                expect(page.locator("#play")).to_have_text("Pause", timeout=60000)   # plays itself once
                page.locator("#play").click()
                expect(page.locator("#play")).to_have_text("Play")
                # verdict, room, chart and buttons share one screen
                page.evaluate("document.getElementById('look').scrollIntoView()")
                box = page.locator("#look").bounding_box()
                assert box["y"] >= 60 and box["y"] + box["height"] <= 641, box
                page.evaluate("document.getElementById('field').scrollIntoView({block: 'center'})")
                expect(page.locator("#ends .tag").first).to_have_css("opacity", "1", timeout=60000)
                assert not page.evaluate("document.documentElement.classList.contains('flat')")
            else:
                assert page.evaluate("document.documentElement.classList.contains('flat')")
                expect(page.locator(".cap h2").first).to_be_visible()
                expect(page.locator("#room")).to_be_hidden()
                expect(page.locator("#field")).to_be_hidden()
                expect(page.locator("#curve")).to_be_visible()
                page.locator("#play").click()
                expect(page.locator("#play")).to_have_text("Pause")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "page scrolls sideways"
            assert not errors, errors
            browser.close()
    print("Page check passed")


if __name__ == "__main__":
    main(sys.argv[1])
