"""Browser regression for the historical multi-competition catalog."""

import os
import sys
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cricsheet_lakehouse.api import server

with (
    server(Path(os.environ.get("CATALOG_DB") or "data/analytics.sqlite"), 0,
           landing=Path(os.environ.get("EXPLORER_LANDING") or "data/landing")) as api,
    sync_playwright() as driver,
):
    worker = Thread(target=api.serve_forever, daemon=True)
    worker.start()
    browser = driver.chromium.launch(channel="msedge", headless=True)
    page = browser.new_page()
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def wait():
        page.locator("#content .panel").first.wait_for()
        assert not errors, errors
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    def change(key, value):
        page.select_option("#" + key, value)
        wait()

    def tab(name):
        page.get_by_role("button", name=name, exact=True).first.click()
        wait()

    try:
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 850})
            page.goto(f"http://127.0.0.1:{api.server_port}/")
            wait()
            assert "23,645" in page.locator("#summary").inner_text()
            page.fill("#search", "Kohli")
            page.press("#search", "Enter")
            wait()
            assert "15,327" in page.locator("#content").inner_text()
            page.get_by_role("button", name="V Kohli", exact=True).click()
            page.locator("#detail .bar").first.wait_for()
            assert page.locator("#detail .bar").count() == 19
            page.get_by_label("Recent matches").select_option("10")
            assert page.locator("#detail table").first.locator("tbody tr").count() == 10
            page.get_by_label("Filter by bowler").fill("Starc")
            assert "MA Starc" in page.locator("#detail tbody").nth(1).inner_text()
            assert "Death 41+" in page.locator("#detail").inner_text()
            page.locator("#detail summary").first.click()
            page.get_by_label("Filter by venue").fill("Wankhede")
            assert "Wankhede" in page.locator("#detail details").first.inner_text()
            assert page.locator(".delta").count() == 8
            curve = page.locator("#detail .tempo").first
            page.get_by_label("Innings length").select_option("31")
            assert (
                len(set(curve.locator("tbody tr td:nth-child(2)").all_inner_texts()))
                == 1
            )
            assert curve.locator("tbody tr").count() == 5
            before = page.locator(".tempo tbody").last.inner_text()
            page.get_by_label("Minimum teammate balls").select_option("12")
            assert page.locator(".tempo tbody").last.inner_text() != before
            assert "Milestone frequency" in page.locator("#detail").inner_text()
            page.get_by_text("Opponent records", exact=False).first.click()
            assert "Australia" in page.locator("#detail details").last.inner_text()
            page.get_by_label("Completed before").fill("2024-01-01")
            tab("Compare form")
            windows = page.locator("#detail section").filter(has_text="Historical form").locator("tbody tr")
            windows.first.wait_for()
            assert windows.count() == 10
            assert windows.first.locator("td").nth(1).inner_text() < "2024-01-01"
            assert int(windows.first.locator("td").nth(4).inner_text()) >= 10
            page.get_by_label("Form window").select_option("5")
            tab("Compare form")
            page.get_by_text("Small sample. A window", exact=False).wait_for()
            page.get_by_label("Form discipline").select_option("bowling")
            assert windows.count() == 0
            tab("Compare form")
            page.get_by_text("Runs / 6 balls", exact=True).first.or_(
                page.get_by_text("This selection needs at least", exact=False)
            ).first.wait_for()
            stage_button = page.get_by_role("button", name="Compare knockout and group stages")
            stage_button.click()
            stage_table = page.locator("table").filter(has_text="Knockout minus group")
            stage_table.wait_for()
            assert stage_table.locator("tbody tr").first.locator("td").all_inner_texts()[:3] == [
                "Matches", "20", "77"
            ]
            page.get_by_text("Close", exact=True).click()
            tab("Compare")
            page.fill("#search", "Sharma")
            page.press("#search", "Enter")
            wait()
            tab("Compare")
            assert page.locator("#content .panel").first.locator("th").count() == 3
            tab("Teams")
            page.get_by_label("Team", exact=True).select_option("India")
            wait()
            stage_button.click()
            stage_table.wait_for()
            assert stage_table.locator("tbody tr").first.locator("td").nth(1).inner_text() == "32"
            page.get_by_label("Opponent").select_option("Australia")
            wait()
            stage_button.click()
            stage_table.wait_for()
            assert stage_table.locator("tbody tr").first.locator("td").nth(1).inner_text() == "9"
            assert "Small sample" in stage_table.inner_text()
            assert "95% Wilson" in page.locator("#content").inner_text()
            assert page.locator("#content table").first.locator("tbody tr").count() == 2
            page.get_by_label("Search grounds").fill("Ahmedabad")
            assert "Ahmedabad" in page.locator("#content table").last.inner_text()
            tab("Reset filters")
            assert page.get_by_label("Team", exact=True).input_value() == ""
            assert page.get_by_label("Opponent", exact=True).count() == 0
            page.get_by_label("Team", exact=True).select_option("India")
            wait()
            tab("View matches")
            page.fill("#matchId", "1384439")
            page.click("text=Open scorecard")
            page.locator("#detail h3").first.wait_for()
            assert "India 240/10" in " ".join(
                page.locator("#detail").inner_text().split()
            )
            chart = page.locator("#detail canvas").first
            chart.click(position={"x": 36, "y": 60})
            assert page.get_by_label("Compare scores by over").input_value() == "1"
            assert chart.evaluate("e=>e.clientHeight>=180")
            page.get_by_label("Compare scores by over").press("End")
            assert "India 240/10" in page.locator("#detail output").first.inner_text()
            assert "Australia -" in page.locator("#detail output").first.inner_text()
            page.get_by_label("India scoring progression").press("Home")
            assert "Over 1 " in page.locator("#detail output").nth(1).inner_text()
            page.locator("#detail summary").last.click()
            assert "192" in page.locator("#detail details").last.inner_text()
            assert "TM Head" in page.locator("#detail").inner_text()
            page.get_by_role("button", name="View bowling spells").click()
            page.get_by_label("Batting innings", exact=True).wait_for()
            spells = page.locator("#detail table").filter(has_text="Overs bowled")
            assert spells.locator("tbody tr").count() == 24
            assert "MA Starc" in spells.inner_text()
            assert "fewer than 12 legal balls" in page.locator("#detail").inner_text()
            page.get_by_label("Spell selection").select_option("return")
            assert 0 < spells.locator("tbody tr").count() < 24
            page.get_by_label("Spell selection").select_option("all")
            page.get_by_label("Batting innings", exact=True).select_option("1")
            assert spells.locator("tbody tr").count() == 11
            assert "Required at entry" in spells.inner_text()
            assert "Peer economy" in page.locator("#detail").inner_text()
            tab("Records")
            assert "264" in page.locator("#content table").first.inner_text()
            page.locator("#content table").first.locator("button").first.click()
            page.locator("#detail h3").first.wait_for()
            tab("Competitions")
            change("level", "club")
            change("gender", "female")
            change("format", "T20|6")
            change("competition", "Women's Big Bash League")
            assert "562" in page.locator("#content").inner_text()
            change("year", "2024")
            tab("Reset filters")
            assert page.locator("#level").input_value() == "international"
            assert page.locator("#gender").input_value() == "male"
            assert page.locator("#format").input_value() == "ODI|6"
            assert (
                page.locator("#competition").input_value()
                == page.locator("#year").input_value()
                == ""
            )
            assert (
                page.get_by_role("button", name="Competitions").get_attribute(
                    "aria-pressed"
                )
                == "true"
            )
            tab("Insights")
            change("level", "club")
            change("format", "T20|6")
            change("competition", "Indian Premier League")
            page.get_by_label("Batting team", exact=True).select_option(
                "Chennai Super Kings"
            )
            wait()
            assert "473 of 574" in page.locator(".tempo").inner_text()
            page.get_by_label("Comparison minimum").select_option("5")
            wait()
            assert "432 of 574" in page.locator(".tempo").inner_text()
            page.locator("#content .panel").last.locator("table button").first.click()
            page.locator("#detail canvas").first.wait_for()
            page.get_by_label("Insight", exact=True).select_option("toss")
            wait()
            assert "1,185" in page.locator("#content .cards").inner_text()
            assert "95% Wilson" in page.locator("#content").inner_text()
            assert "%" in page.locator("#content tbody small").first.inner_text()
            page.get_by_label("Venue minimum").select_option("20")
            wait()
            page.get_by_label("Find a venue").fill("wankhede")
            venues = page.locator("#content tbody tr")
            assert venues.count() > 0
            for row in venues.all():
                assert "wankhede" in row.inner_text().lower()
                assert int(row.locator("td").nth(1).inner_text()) >= 20
            page.get_by_label("Insight", exact=True).select_option("pressure")
            wait()
            assert "1103 of 1242" in page.locator("#content summary").inner_text()
            assert "52 wins / 421 chases" in page.locator("#content").inner_text()
            page.get_by_label("Required rate", exact=True).select_option("4")
            assert "421 chases with 5 overs" in page.locator("#content").inner_text()
            page.get_by_label("Chasing team", exact=True).select_option(
                "Chennai Super Kings"
            )
            page.get_by_label("Wickets in hand", exact=True).select_option("mid")
            page.locator("#content .panel").last.locator("table button").first.click()
            page.locator("#detail canvas").first.wait_for()
            page.get_by_label("Overs left", exact=True).select_option("2")
            wait()
            assert "912 of 1242" in page.locator("#content summary").inner_text()
            page.get_by_label("Insight", exact=True).select_option("batter")
            wait()
            page.get_by_label("Required rate", exact=True).select_option("12")
            wait()
            page.get_by_label("Minimum balls", exact=True).select_option("120")
            wait()
            page.locator("#content table button").filter(has_text="Kohli").first.click(
                timeout=4000
            )
            page.locator("#content .bar").first.wait_for(timeout=4000)
            assert "147.77" in page.locator("#content table").first.inner_text()
            tab("Find a player")
            page.fill("#lookup", "Kohli")
            page.press("#lookup", "Enter")
            wait()
            page.locator("tr").filter(has_text="international").filter(
                has_text="ODI"
            ).filter(has_text="ba607b88").locator("button").click()
            page.locator("#detail .bar").first.wait_for()
            assert page.locator("#format").input_value() == "ODI|6"
            tab("Reset filters")
            assert page.locator("#search").input_value() == ""
            assert page.locator("#detail").inner_text() == ""
            page.get_by_label("Rank by").select_option("wickets")
            wait()
            tab("Reset filters")
            assert page.get_by_label("Rank by").input_value() == "runs"
            print("Desktop/mobile passed", width)
        assert not errors, errors
    finally:
        print(errors, page.locator("#status").inner_text())
        browser.close()
        api.shutdown()
        worker.join()
