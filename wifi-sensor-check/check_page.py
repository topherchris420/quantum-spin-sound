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
            page.wait_for_timeout(300)
            page.keyboard.press("Enter")
            assert float(page.locator("#seek").input_value()) > 0
            page.locator(".strip").nth(1).focus()
            page.keyboard.press("Enter")
            expect(page.locator(".strip").nth(1)).to_have_attribute("aria-pressed", "true")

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
    print("Page check passed")


if __name__ == "__main__":
    main(sys.argv[1])
