"""Normalize individual reviews before they enter SQLite."""

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from src.scraper.parser import ReviewRaw

SYDNEY = ZoneInfo("Australia/Sydney")
EMPTY_COMMENT = {"there are no comments available for this review", "no comment"}


@dataclass(frozen=True)
class Review:
    source_review_id: str | None
    rating: float
    reviewed_on: str
    title: str
    liked_text: str
    disliked_text: str
    full_text: str
    reviewer_name: str | None
    reviewer_country: str | None
    traveller_type: str | None
    room_type: str | None
    nights: int | None
    owner_reply: str | None


def _clean(text: str | None) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").split())


def _published(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ].+", text):
        # Preserve the calendar date supplied by Booking for an ISO timestamp.
        return datetime.fromisoformat(text.removesuffix("Z")).date()
    text = re.sub(r"^(\w+)\s+(\d{1,2}),\s+", r"\2 \1 ", text)
    for pattern in ("%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    raise ValueError("unrecognized published date")


def validate(raw: ReviewRaw, *, today: date | None = None) -> Review:
    """Reject invalid ratings, dates or blank reviews and normalize optional fields."""
    try:
        rating = float(raw.rating.replace(",", "."))
    except ValueError as exc:
        raise ValueError("invalid rating") from exc
    if not 1 <= rating <= 10:
        raise ValueError("rating must be between 1 and 10")
    published = _published(_clean(raw.reviewed_on))
    if published > (today or datetime.now(SYDNEY).date()):
        raise ValueError("published date is in the future")
    title, liked, disliked, body = (
        "" if (text := _clean(value)).casefold().rstrip(".") in EMPTY_COMMENT else text
        for value in (raw.title, raw.liked_text, raw.disliked_text, raw.full_text)
    )
    if not any((title, liked, disliked, body)):
        raise ValueError("review contains no commentary")
    nights = re.fullmatch(
        r"([1-9]\d{0,3})(?:\s+nights?)?", _clean(raw.nights), re.IGNORECASE
    )
    return Review(
        _clean(raw.source_review_id) or None,
        rating,
        published.isoformat(),
        title,
        liked,
        disliked,
        body,
        _clean(raw.reviewer_name) or None,
        _clean(raw.reviewer_country) or None,
        _clean(raw.traveller_type) or None,
        _clean(raw.room_type) or None,
        int(nights.group(1)) if nights else None,
        _clean(raw.owner_reply) or None,
    )


def fingerprint(slug: str, review: Review) -> str:
    """Return the documented fallback key for a review without a source ID."""
    body = " ".join(
        part
        for part in (
            review.title,
            review.liked_text,
            review.disliked_text,
            review.full_text,
        )
        if part
    )
    fields = [
        slug,
        review.reviewed_on,
        (review.reviewer_name or "").casefold(),
        body.casefold()[:200],
    ]
    encoded = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()
