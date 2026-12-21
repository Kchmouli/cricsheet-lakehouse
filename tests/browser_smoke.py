import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

parser = argparse.ArgumentParser(description="Smoke-test the historical IPL dashboard.")
parser.add_argument("export", type=Path)
parser.add_argument("--channel", default="msedge")
args = parser.parse_args()

with sync_playwright() as driver:
    browser = driver.chromium.launch(channel=args.channel, headless=True)
    page = browser.new_page()
    page.set_default_timeout(7000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(args.export.resolve().as_uri())
    assert not errors, errors

    def stats():
        return page.locator(".stat b").all_text_contents()

    def tab(key):
        page.locator("[data-mode=" + key + "]").click()
        assert not errors, errors
        print(key, page.locator("#title").inner_text(), stats())

    for width in [1280, 390]:
        page.set_viewport_size({"width": width, "height": 850})
        for key in ["batting", "bowling", "fielding", "matchups", "league"]:
            tab(key)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), (
                key
            )
        page.select_option("#year", "2023")
        assert "Tournament winner" in page.locator(".stat").first.inner_text()
        assert stats()[0] == "Chennai Super Kings"
        assert "Gujarat Titans" in page.locator("tbody tr").first.inner_text()
        page.select_option("#year", "2024")
        assert "Kolkata Knight Riders" in stats()
        assert page.locator("tbody tr").count() == 10
        page.get_by_role("button", name="Reset filters").click()
        assert page.locator("#year").evaluate("e=>e.selectedIndex") == 0
        tab("matchups")
        assert stats()[:3] == ["159", "108", "5"]
        assert page.locator("tbody tr").count() == 3
        tab("batting")
        assert stats()[0] == "9,336"
        for group in ["3", "2", "1"]:
            page.select_option("#group", group)
            print(page.locator("tbody tr").all_inner_texts()[:3])
        page.select_option("#role", "chase")
        page.select_option("#opp", "Mumbai Indians")
        print("chasing MI", stats())
        assert stats()[0] == "497"
        page.select_option("#metric", "2")
        page.locator("th button").nth(2).click()
        with page.expect_download() as download:
            page.click("#csv")
        assert download.value.path().read_text().startswith('"Venue","Runs"')
        page.select_option("#year", "2008")
        page.select_option("#venue", index=2)
        page.click("#filters button")
        assert stats()[0] == "9,336"
    assert not errors, errors
    browser.close()
