"""Parse rendered review HTML or embedded schema.org reviews, entirely offline."""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from src.scraper.markup import REVIEW_CARD, REVIEW_LIST

PARSER_VERSION = "1.1"


class ParseError(ValueError):
    """No recognizable review rows could be recovered from the input."""


@dataclass(frozen=True)
class ReviewRaw:
    """Source fields before rating/date validation or property attribution."""

    rating: str
    reviewed_on: str
    title: str = ""
    liked_text: str = ""
    disliked_text: str = ""
    full_text: str = ""
    source_review_id: str | None = None
    reviewer_name: str | None = None
    reviewer_country: str | None = None
    traveller_type: str | None = None
    room_type: str | None = None
    nights: str | None = None
    owner_reply: str | None = None


@dataclass(frozen=True)
class PageResult:
    """Parsed rows, structural issues and optional property-level coverage data."""

    reviews: tuple[ReviewRaw, ...]
    issues: tuple[str, ...]
    displayed_total_reviews: int | None
    displayed_score: float | None


def _text(tag: Tag, selectors: str) -> str:
    for selector in selectors.split(","):
        node = tag.select_one(selector.strip())
        if node and (value := node.get_text(" ", strip=True)):
            return " ".join(value.split())
    return ""


def _attr(tag: Tag, name: str) -> str | None:
    value = tag.get(name)
    return value if isinstance(value, str) and value.strip() else None


def _card(card: Tag) -> ReviewRaw:
    time = card.select_one(
        "[data-testid=review-date][datetime], [data-testid=review-date] time[datetime], .review_item_date[datetime], .review_item_date time[datetime], time[itemprop=datePublished][datetime]"
    )
    published = _text(card, "[data-testid=review-date], .review_item_date")
    if time:
        published = _attr(time, "datetime") or published
    score = _text(
        card,
        "[data-testid=review-score], .review-score-badge, .review_item_review_score",
    )
    score_match = re.search(r"[-+]?\d+(?:[.,]\d+)?", score)
    if not score_match or not published:
        raise ValueError("missing published date or individual rating")
    rating = score_match.group().replace(",", ".")
    if not 1 <= float(rating) <= 10:
        raise ValueError("individual rating outside the Booking.com scale")
    return ReviewRaw(
        rating=rating,
        reviewed_on=re.sub(
            r"^(?:reviewed|review date)\s*:\s*", "", published, flags=re.IGNORECASE
        ),
        title=_text(card, "[data-testid=review-title], .review_item_header_content"),
        liked_text=_text(card, "[data-testid=review-positive-text], .review_pos"),
        disliked_text=_text(card, "[data-testid=review-negative-text], .review_neg"),
        full_text=_text(
            card, "[data-testid=review-text], .review_item_review_content .review-text"
        ),
        source_review_id=_attr(card, "data-review-id"),
        reviewer_name=_text(card, "[data-testid=reviewer-name], .reviewer_name")
        or None,
        reviewer_country=_text(
            card, "[data-testid=reviewer-country], .reviewer_country"
        )
        or None,
        traveller_type=_text(
            card, "[data-testid=review-traveler-type], .review_info_tag.traveler_type"
        )
        or None,
        room_type=_text(card, "[data-testid=review-room-name], .review_info_tag.room")
        or None,
        nights=_text(card, "[data-testid=review-num-nights], .review_info_tag.nights")
        or None,
        owner_reply=_text(card, "[data-testid=property-response], .hotel_response")
        or None,
    )


def _objects(value: object) -> Iterator[dict[str, object]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from _objects(child)


def _scalar(value: object) -> str:
    return str(value).strip() if type(value) in (str, int, float) else ""


def _json_review(node: dict[str, object]) -> ReviewRaw:
    rating = node.get("reviewRating")
    if not isinstance(rating, dict) or _scalar(rating.get("bestRating", 10)) not in {
        "10",
        "10.0",
    }:
        raise ValueError("missing rating or unsupported rating scale")
    score, date = _scalar(rating.get("ratingValue")), _scalar(node.get("datePublished"))
    if not score or not date:
        raise ValueError("missing published date or individual rating")
    author = node.get("author")
    return ReviewRaw(
        rating=score,
        reviewed_on=date,
        title=_scalar(node.get("name")),
        full_text=_scalar(node.get("reviewBody")),
        reviewer_name=_scalar(
            author.get("name") if isinstance(author, dict) else author
        )
        or None,
        source_review_id=_scalar(node.get("identifier")) or None,
    )


def parse_page(html: str) -> PageResult:
    """Prefer rendered cards. Recover JSON-LD rows if no usable cards remain."""
    soup = BeautifulSoup(html, "html.parser")
    issues: list[str] = []
    rows: list[ReviewRaw] = []
    cards = next(
        (
            found
            for scope in soup.select(REVIEW_LIST)
            if (found := scope.select(REVIEW_CARD))
        ),
        None,
    )
    if cards is None:
        cards = soup.select(REVIEW_CARD)
    for index, card in enumerate(cards, start=1):
        try:
            rows.append(_card(card))
        except ValueError as exc:
            issues.append(f"Review card {index}: {exc}")
    structured: list[ReviewRaw] = []
    total, score = None, None
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            tree = json.loads(script.get_text())
        except json.JSONDecodeError:
            issues.append("Malformed JSON-LD block")
            continue
        for node in _objects(tree):
            kind = node.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if "Review" in kinds and not rows:
                try:
                    structured.append(_json_review(node))
                except ValueError as exc:
                    issues.append(f"Structured review: {exc}")
            aggregate = node.get("aggregateRating")
            if any(
                k in ("Hotel", "Hostel", "LodgingBusiness", "Accommodation")
                for k in kinds
            ) and isinstance(aggregate, dict):
                count = _scalar(aggregate.get("reviewCount")).replace(",", "")
                if re.fullmatch(r"[0-9]+", count):
                    total = int(count)
                rating = _scalar(aggregate.get("ratingValue"))
                if (
                    _scalar(aggregate.get("bestRating", 10)) in {"10", "10.0"}
                    and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", rating)
                    and 1 <= float(rating) <= 10
                ):
                    score = float(rating)
    reviews = rows or structured
    if not reviews:
        reason = (
            "; ".join(issues[:3]) or "no recognized review cards or structured reviews"
        )
        raise ParseError(f"Review parser {PARSER_VERSION}: {reason}")
    return PageResult(tuple(reviews), tuple(issues), total, score)
