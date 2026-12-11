"""Navigate public review controls and yield rendered HTML for offline parsing."""

import random
import re
import time
from collections.abc import Iterator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from playwright.sync_api import Error, Locator, Page, TimeoutError, sync_playwright

from src.scraper.markup import REVIEW_CARD, REVIEW_LIST
from src.scraper.pipeline import CapturedPage, CollectionError

CARD_STATE = """({card, list}) => {
    const scope = [...document.querySelectorAll(list)].find(
        node => node.getClientRects().length && node.querySelector(card)
    ) || document;
    return [...scope.querySelectorAll(card)].map(node => [
        node.getAttribute("data-review-id"),
        [...node.querySelectorAll("[datetime]")].map(time => time.getAttribute("datetime")),
        node.textContent.trim(),
    ]);
}"""
MARKUP = {"card": REVIEW_CARD, "list": REVIEW_LIST}
WALL = re.compile(
    r"verify that you(?:['’]re| are) (?:not a robot|human)|"
    r"confirm you are human|enable javascript and then reload|"
    r"access denied|unusual traffic",
    re.IGNORECASE,
)
REVIEW_BUTTON = re.compile(
    r"^(?:(?:read|see|show|view) all .*reviews|guest reviews)$", re.IGNORECASE
)
NEXT = re.compile(r"^(?:next(?: page)?|go to next page)$", re.IGNORECASE)
NEWEST = re.compile(r"newest|most recent|most recent first", re.IGNORECASE)


def _check_access(page: Page) -> None:
    domain = urlsplit(page.url)
    if domain.scheme != "https" or domain.hostname not in {
        "www.booking.com",
        "booking.com",
    }:
        raise CollectionError("Navigation left the public Booking.com site")
    if (
        WALL.search(page.title())
        or (
            not page.locator(REVIEW_CARD).count()
            and (
                WALL.search(page.locator("body").inner_text(timeout=5_000)[:1500])
                or any(
                    WALL.search(text)
                    for text in page.locator("noscript").all_text_contents()
                )
            )
        )
        or page.locator("iframe[src*='captcha']:visible").count()
    ):
        raise CollectionError("Booking.com displayed an access or verification screen")


def _pause() -> None:
    time.sleep(random.uniform(3, 6))


def _navigate(page: Page, url: str) -> None:
    target = urlsplit(url)
    if target.scheme != "https" or target.netloc != "www.booking.com":
        raise CollectionError("Property URL must belong to public Booking.com")
    query = dict(parse_qsl(target.query))
    query["lang"] = "en-us"
    url = urlunsplit(target._replace(query=urlencode(query)))
    for attempt in range(4):
        _pause()
        if attempt:
            time.sleep(2 ** (attempt - 1))
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=25_000)
        except Error as exc:
            if attempt == 3 or "ERR_CERT" in str(exc):
                raise CollectionError("Booking.com navigation failed") from exc
            continue
        if response is None:
            raise CollectionError("No response from the property page")
        if response.status >= 500 and attempt < 3:
            continue
        if response.status >= 400:
            raise CollectionError(f"Booking.com returned HTTP {response.status}")
        _check_access(page)
        return


def _visible(*locators: Locator) -> Locator | None:
    for locator in locators:
        visible = locator.filter(visible=True).first
        if visible.count():
            return visible
    return None


def _await_card_change(page: Page, previous: list[list[object]]) -> None:
    page.wait_for_function(
        f"""({{markup, previous}}) => {{
            const cards = ({CARD_STATE})(markup);
            return cards.length > 0 && JSON.stringify(cards) !== JSON.stringify(previous);
        }}""",
        arg={"markup": MARKUP, "previous": previous},
        timeout=12_000,
    )
    _check_access(page)


def _open_reviews(page: Page) -> None:
    controls = (
        page.get_by_test_id("property-capla-show-all-reviews")
        .or_(page.get_by_role("button", name=REVIEW_BUTTON))
        .or_(page.get_by_role("link", name=REVIEW_BUTTON))
    )
    cards = page.locator(REVIEW_CARD)
    review_lists = page.locator(REVIEW_LIST).filter(has=cards)
    try:
        controls.or_(review_lists).filter(visible=True).first.wait_for(timeout=8_000)
    except TimeoutError:
        _check_access(page)
        return  # Keep any preview or structured data for the offline parser.
    control = _visible(controls) if _visible(review_lists) is None else None
    if control is not None and control.is_enabled():
        _pause()
        control.click(timeout=8_000)
        try:
            review_lists.filter(visible=True).first.wait_for(timeout=8_000)
        except TimeoutError:
            _check_access(page)  # The control can also navigate to a standalone page.
    try:
        cards.filter(visible=True).first.wait_for(timeout=12_000)
    except TimeoutError:
        _check_access(page)  # Leave ordinary selector drift to the parser canary.


def _select_newest(page: Page) -> bool:
    sort = _visible(
        page.get_by_role("combobox", name=re.compile("sort", re.IGNORECASE)),
        page.locator("select[data-testid*='sort'], select[name*='sort']"),
    )
    if sort is None or sort.evaluate("(el) => el.tagName") != "SELECT":
        return False
    option = sort.locator("option").filter(has_text=NEWEST).first
    if not option.count():
        return False
    value = option.get_attribute("value")
    if value is None:
        return False
    if sort.input_value() == value:
        return True
    previous = page.evaluate(CARD_STATE, MARKUP)
    _pause()
    sort.select_option(value=value)
    try:
        _await_card_change(page, previous)
    except TimeoutError:
        _check_access(page)
        return False
    return True


def _collect_pages(
    page: Page, url: str, page_limit: int | None
) -> Iterator[CapturedPage]:
    _navigate(page, url)
    _open_reviews(page)
    newest = _select_newest(page)
    fetched = 0
    while True:
        _check_access(page)
        yield CapturedPage(page.content(), newest)
        fetched += 1
        reviews = _visible(
            page.locator(REVIEW_LIST).filter(has=page.locator(REVIEW_CARD))
        )
        scope = reviews if reviews is not None else page
        next_page = _visible(
            scope.get_by_test_id("pagination-next"),
            scope.get_by_role("button", name=NEXT),
            scope.get_by_role("link", name=NEXT),
            scope.locator("a[rel=next]"),
        )
        if next_page is None:
            if reviews is None and fetched == 1:
                raise CollectionError(
                    "Only a review preview was found. Full coverage is unverified."
                )
            return
        if (
            next_page.is_disabled()
            or next_page.get_attribute("aria-disabled") == "true"
        ):
            return
        if page_limit is not None and fetched >= page_limit:
            raise CollectionError(f"Stopped at the requested {page_limit}-page limit")
        previous = page.evaluate(CARD_STATE, MARKUP)
        _pause()
        try:
            next_page.click(timeout=8_000)
            _await_card_change(page, previous)
        except TimeoutError as exc:
            _check_access(page)
            raise CollectionError(
                "The next page did not show a new set of reviews"
            ) from exc


def collect(
    url: str, *, channel: str | None = None, page_limit: int | None = None
) -> Iterator[CapturedPage]:
    """Use an ephemeral browser session to collect one public property."""
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=channel)
            try:
                page = browser.new_page(locale="en-US")
                yield from _collect_pages(page, url, page_limit)
            finally:
                browser.close()
    except Error as exc:
        detail = str(exc).splitlines()[0]
        raise CollectionError(f"Playwright: {detail}") from exc
