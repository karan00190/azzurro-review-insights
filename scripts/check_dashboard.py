"""Exercise the dashboard in a real browser using the local ASGI application."""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from playwright.sync_api import Route, expect, sync_playwright

from scripts.load_review_sample import load_sample
from scripts.seed_dashboard_demo import seed
from src.api.main import create_app


def check(
    channel: str | None, screenshots: Path | None = None, *, saved_sample: bool = False
) -> None:
    """Verify the dashboard against the synthetic demo or the saved real sample."""
    with TemporaryDirectory() as directory:
        database = Path(directory) / "dashboard.sqlite3"
        if saved_sample:
            load_sample(database)
        else:
            seed(database)
        app = create_app(database)

        async def request(url: str) -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport) as client:
                return await client.get(url)

        with (
            ThreadPoolExecutor(max_workers=1) as requests,
            sync_playwright() as playwright,
        ):
            browser = playwright.chromium.launch(channel=channel)
            page = browser.new_page(
                viewport={"width": 1280, "height": 900}, accept_downloads=True
            )
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))

            def serve(route: Route) -> None:
                response = requests.submit(
                    asyncio.run, request(route.request.url)
                ).result(timeout=10)
                route.fulfill(
                    status=response.status_code,
                    content_type=response.headers["content-type"],
                    body=response.content,
                )

            page.route("http://dashboard.test/**", serve)
            page.goto("http://dashboard.test/")
            if saved_sample:
                expect(page.locator("#freshness")).to_have_text(
                    "Saved Booking.com sample"
                )
                expect(page.locator("#period")).to_have_value("saved-sample")
                expect(page.locator("#property-rows tr")).to_have_count(4)
                expect(page.locator("#feed-count")).to_have_text("40 matching reviews")
                page.get_by_role("button", name="Potts Point", exact=True).click()
                expect(page.locator("#feed-count")).to_have_text("10 matching reviews")
                page.locator("#show-data").click()
                expect(page.get_by_role("dialog")).to_contain_text(
                    "Full property coverage is unknown"
                )
                assert not errors, errors
                browser.close()
                return
            expect(page.locator("#freshness")).to_have_text("Synthetic sample data")
            expect(page.locator("#property-rows tr")).to_have_count(4)
            expect(page.locator("#trends")).to_be_visible()
            assert page.evaluate("Chart.getChart('trends').data.labels.length") == 8
            assert page.locator("#average").inner_text() != "—"
            expect(page.locator("#feed li").first).to_be_visible()
            if screenshots:
                screenshots.mkdir(parents=True, exist_ok=True)
                page.screenshot(
                    path=screenshots / "dashboard-desktop.png", full_page=True
                )

            page.route(
                "**/api/summary?*",
                lambda route: route.fulfill(
                    status=503,
                    json={"detail": "Review data is temporarily unavailable"},
                ),
                times=1,
            )
            page.locator("#period").select_option("previous")
            expect(page.get_by_role("alert")).to_contain_text("last loaded selection")
            expect(page.locator("#average")).to_be_visible()
            page.get_by_role("button", name="Try again").click()
            expect(page.get_by_role("alert")).to_be_hidden()
            expect(page.locator("#loading")).to_be_hidden()
            page.locator("#period").select_option("current")
            expect(page.locator("#loading")).to_be_hidden()

            page.locator("#show-data").click()
            expect(page.get_by_role("dialog")).to_be_visible()
            expect(page.locator("#data-properties li")).to_have_count(4)
            page.get_by_role("button", name="Close").click()
            page.locator("#topics").get_by_role(
                "button", name="reviews mentioning Noise negatively"
            ).click()
            expect(page.locator("#topic-filter")).to_have_text("Noise · negative ×")
            expect(page.locator("#feed li").first).to_be_visible()
            counts = page.locator("#feed-count").inner_text()
            assert counts != "0 matching reviews"
            page.get_by_role("button", name="Clear Noise topic filter").click()

            page.get_by_role("button", name="Central Sydney", exact=True).click()
            expect(page.locator("#property-rows tr")).to_have_count(1)
            expect(page.locator("#property-rows")).to_contain_text("Central Sydney")
            page.locator("#period").select_option("previous")
            expect(page.locator("#loading")).to_be_hidden()
            expect(page.locator("#feed li").first).to_be_visible()
            page.locator("#query").fill("traffic noise")
            page.get_by_role("button", name="Search").click()
            expect(page.locator("#feed li").first).to_contain_text("traffic noise")
            page.locator("#feed").get_by_role("button", name="Noise −").first.click()
            expect(page.locator("#topic-filter")).to_be_visible()
            page.locator("#query").fill("unsubmitted search")

            with page.expect_download() as download:
                page.get_by_role("button", name="Export CSV").click()
            assert download.value.suggested_filename == "azzurro-reviews.csv"
            assert "traffic noise" in download.value.path().read_text(encoding="utf-8")
            page.locator("#query").fill("")

            page.locator("#period").select_option("custom")
            page.locator("#start").fill("2000-01-01")
            page.locator("#end").fill("2000-01-07")
            page.get_by_role("button", name="Apply").click()
            expect(page.locator("#average")).to_have_text("—")
            expect(page.locator("#feed-status")).to_have_text(
                "No reviews match these filters."
            )
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate(
                "document.documentElement.scrollWidth === window.innerWidth"
            )
            if screenshots:
                page.locator("#property").select_option("")
                page.locator("#period").select_option("current")
                expect(page.locator("#property-rows tr")).to_have_count(4)
                page.evaluate("scrollTo(0, 0)")
                page.screenshot(path=screenshots / "dashboard-mobile.png")
            assert not errors, errors
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=("msedge", "chrome"))
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--saved-sample", action="store_true")
    args = parser.parse_args()
    check(args.channel, args.screenshots, saved_sample=args.saved_sample)
    print("Dashboard browser checks passed.")
