"""Replay the Playwright review collector against a synthetic site in a browser."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bs4 import BeautifulSoup
from playwright.sync_api import Page, Route, sync_playwright

from src.scraper.client import _collect_pages
from src.scraper.pipeline import RunResult, ingest
from src.storage.db import ROOT, connect, initialize

URL = "https://www.booking.com/hotel/au/fixture.html"
PROPERTY = "olympic-paddington"


def _check_page(
    page: Page, database: Path, html: str, *, transient: bool = False
) -> tuple[RunResult, int]:
    attempts = 0

    def serve(route: Route) -> None:
        nonlocal attempts
        if route.request.resource_type != "document":
            route.abort()
            return
        attempts += 1
        if transient and attempts == 1:
            route.fulfill(status=503, body="Temporarily unavailable")
        else:
            route.fulfill(status=200, content_type="text/html", body=html)

    page.route("**/*", serve)
    try:
        return ingest(
            database, PROPERTY, _collect_pages(page, URL, None), full=True
        ), attempts
    finally:
        page.unroute("**/*", serve)


def check(channel: str | None) -> None:
    """Test retry, delayed controls, pagination, deduplication and access stops."""
    fixture = (ROOT / "tests/fixtures/paginated_reviews.html").read_text(
        encoding="utf-8"
    )
    with (
        TemporaryDirectory() as directory,
        patch("src.scraper.client._pause"),
        sync_playwright() as playwright,
    ):
        database = Path(directory) / "collector.sqlite3"
        initialize(database)
        browser = playwright.chromium.launch(channel=channel)
        try:
            page = browser.new_page()
            first, attempts = _check_page(page, database, fixture, transient=True)
            assert (first.status, first.pages_fetched, first.reviews_new, attempts) == (
                "ok",
                2,
                2,
                2,
            ), first
            second, _ = _check_page(page, database, fixture)
            assert (second.status, second.pages_fetched, second.reviews_new) == (
                "ok",
                2,
                0,
            ), second
            preview_html = str(
                BeautifulSoup(fixture, "html.parser").select_one(
                    "dialog [data-testid=review-card]"
                )
            )
            preview, _ = _check_page(page, database, preview_html)
            assert (preview.status, preview.pages_fetched, preview.reviews_new) == (
                "partial",
                1,
                0,
            ), preview
            blocked, attempts = _check_page(
                page, database, "<h1>Verify that you're not a robot</h1>"
            )
            assert (blocked.status, blocked.pages_fetched, attempts) == (
                "failed",
                0,
                1,
            ), blocked
            with connect(database) as db:
                assert db.execute("SELECT count(*) FROM reviews").fetchone()[0] == 2
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=("msedge", "chrome"))
    check(parser.parse_args().channel)
    print("Collector browser replay passed.")
