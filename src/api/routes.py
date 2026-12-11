"""Read-only endpoints and Sydney calendar rules for review reporting."""

import sqlite3
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from src.api.schemas import (
    Comparison,
    Health,
    Insight,
    Insights,
    Period,
    Polarity,
    PropertyBreakdown,
    PropertyComparison,
    PropertyHealth,
    RatingStats,
    ReviewFeed,
    ReviewItem,
    ReviewTopic,
    Sentiment,
    TopicCount,
    Topics,
    Trends,
    TrendWeek,
)
from src.insights.summaries import negative_topic_sentence
from src.storage.dashboard import health_rows, rating_rows, review_rows, topic_rows
from src.storage.db import (
    DEMO_APPLICATION_ID,
    ROOT,
    SAVED_SAMPLE_APPLICATION_ID,
    read_snapshot,
)

router = APIRouter(prefix="/api")
SYDNEY = ZoneInfo("Australia/Sydney")
DAY = timedelta(days=1)
WEEK = timedelta(days=7)


@dataclass(frozen=True)
class Policy:
    minimum_sample: int
    attention_rating_drop: float
    attention_negative_share: float
    stale_after_hours: int


@lru_cache(maxsize=1)
def _policy() -> Policy:
    policy = Policy(
        **yaml.safe_load((ROOT / "config/dashboard.yaml").read_text(encoding="utf-8"))
    )
    if (
        policy.minimum_sample < 1
        or not 0 < policy.attention_rating_drop <= 9
        or not 0 < policy.attention_negative_share <= 1
        or policy.stale_after_hours < 1
    ):
        raise ValueError("Invalid dashboard thresholds")
    return policy


def _db(request: Request) -> Iterator[sqlite3.Connection]:
    with read_snapshot(request.app.state.database) as db:
        yield db


def utc_now() -> datetime:
    """Return the current UTC instant for all calculations in a request."""
    return datetime.now(timezone.utc)


Database = Annotated[sqlite3.Connection, Depends(_db)]
Now = Annotated[datetime, Depends(utc_now)]
StartDate = Annotated[date | None, Query(alias="from")]
EndDate = Annotated[date | None, Query(alias="to")]


def _property(db: Database, property: str | None = None) -> str | None:
    if (
        property is not None
        and not db.execute(
            "SELECT 1 FROM properties WHERE slug=?", (property,)
        ).fetchone()
    ):
        raise HTTPException(404, "Unknown property")
    return property


Property = Annotated[str | None, Depends(_property)]


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _ordered(start: date | None, end: date | None) -> None:
    if start is not None and end is not None and start > end:
        raise HTTPException(422, "The start date must be on or before the end date")


def _explicit_period(start: date | None, end: date | None) -> Period | None:
    _ordered(start, end)
    if start is None and end is None:
        return None
    if start is None or end is None:
        raise HTTPException(
            422, "Supply both from and to for a custom reporting period"
        )
    return Period(start=start, end=end)


def _current(now: Now, start: StartDate = None, end: EndDate = None) -> Period:
    explicit = _explicit_period(start, end)
    if explicit:
        return explicit
    monday = _monday(now.astimezone(SYDNEY).date())
    return Period(start=monday, end=monday + WEEK - DAY)


Current = Annotated[Period, Depends(_current)]


def _previous(period: Period) -> Period:
    try:
        return Period(
            start=period.start - (period.end - period.start + DAY),
            end=period.start - DAY,
        )
    except OverflowError as exc:
        raise HTTPException(
            422, "The selected range has no valid preceding period"
        ) from exc


def _stats(row: sqlite3.Row | None) -> RatingStats:
    if row is None:
        return RatingStats(
            review_count=0, average_rating=None, positive=0, neutral=0, negative=0
        )
    return RatingStats(**dict(row))


def _delta(current: RatingStats, previous: RatingStats) -> float | None:
    if min(current.review_count, previous.review_count) < _policy().minimum_sample:
        return None
    if current.average_rating is None or previous.average_rating is None:
        return None
    return round(current.average_rating - previous.average_rating, 2)


@router.get("/summary", response_model=Comparison)
def summary(db: Database, property_slug: Property, period: Current) -> Comparison:
    """Compare portfolio or property ratings against the preceding period."""
    previous_period = _previous(period)
    current = _stats(rating_rows(db, property_slug, period.start, period.end)[0])
    previous = _stats(
        rating_rows(db, property_slug, previous_period.start, previous_period.end)[0]
    )
    return Comparison(
        period=period,
        previous_period=previous_period,
        current=current,
        previous=previous,
        rating_delta=_delta(current, previous),
        minimum_sample=_policy().minimum_sample,
    )


@router.get("/properties", response_model=PropertyBreakdown)
def properties(
    db: Database, property_slug: Property, period: Current
) -> PropertyBreakdown:
    """Return each property's ratings, top complaint and attention flag."""
    previous_period = _previous(period)
    policy = _policy()
    current = {
        row["bucket"]: _stats(row)
        for row in rating_rows(
            db, property_slug, period.start, period.end, group_by="property"
        )
    }
    previous = {
        row["bucket"]: _stats(row)
        for row in rating_rows(
            db,
            property_slug,
            previous_period.start,
            previous_period.end,
            group_by="property",
        )
    }
    complaints: dict[str, str] = {}
    for row in topic_rows(
        db, property_slug, period.start, period.end, by_property=True
    ):
        complaints.setdefault(row["slug"], row["topic"])
    items = []
    for row in db.execute(
        "SELECT slug,name FROM properties WHERE (? IS NULL OR slug=?) ORDER BY id",
        (property_slug, property_slug),
    ):
        slug = row["slug"]
        current_stats = current.get(slug) or _stats(None)
        previous_stats = previous.get(slug) or _stats(None)
        delta = _delta(current_stats, previous_stats)
        share = (
            current_stats.negative / current_stats.review_count
            if current_stats.review_count >= policy.minimum_sample
            else None
        )
        reasons: list[Literal["rating_drop", "negative_share"]] = []
        if delta is not None and delta <= -policy.attention_rating_drop:
            reasons.append("rating_drop")
        if share is not None and share >= policy.attention_negative_share:
            reasons.append("negative_share")
        items.append(
            PropertyComparison(
                slug=slug,
                name=row["name"],
                current=current_stats,
                previous=previous_stats,
                rating_delta=delta,
                negative_share=share,
                top_complaint=complaints.get(slug),
                needs_attention=bool(reasons),
                attention_reasons=reasons,
            )
        )
    return PropertyBreakdown(
        period=period,
        previous_period=previous_period,
        minimum_sample=policy.minimum_sample,
        items=items,
    )


@router.get("/topics", response_model=Topics)
def topics(db: Database, property_slug: Property, period: Current) -> Topics:
    """Count positive and negative topic mentions across the selected reviews."""
    rows = topic_rows(db, property_slug, period.start, period.end)
    return Topics(period=period, items=[TopicCount(**dict(row)) for row in rows])


@router.get("/insights", response_model=Insights)
def insights(db: Database, property_slug: Property, period: Current) -> Insights:
    """Explain recurring issues as shares of rating-defined negative reviews."""
    denominator = rating_rows(db, property_slug, period.start, period.end)[0][
        "negative"
    ]
    minimum = _policy().minimum_sample
    items = [
        Insight(
            topic=row["topic"],
            reviews_with_topic=row["review_count"],
            negative_reviews=denominator,
            share=row["review_count"] / denominator if denominator >= minimum else None,
            sentence=negative_topic_sentence(
                row["topic"], row["review_count"], denominator, minimum=minimum
            ),
        )
        for row in topic_rows(
            db, property_slug, period.start, period.end, negative_reviews_only=True
        )
    ]
    if not denominator:
        message = "No negative reviews in this period."
    elif denominator < minimum:
        message = "Too few negative reviews to show percentages."
    elif not items:
        message = "No recurring topics were identified in the negative reviews."
    else:
        message = None
    return Insights(
        period=period,
        negative_reviews=denominator,
        minimum_sample=minimum,
        message=message,
        items=items,
    )


@router.get("/trends", response_model=Trends)
def trends(
    db: Database,
    property_slug: Property,
    now: Now,
    start: StartDate = None,
    end: EndDate = None,
    weeks: Annotated[int, Query(ge=1, le=52)] = 8,
) -> Trends:
    """Return weekly rating and sentiment totals, including weeks with no reviews."""
    period = _explicit_period(start, end)
    if period is None:
        monday = _monday(now.astimezone(SYDNEY).date())
        period = Period(start=monday - (weeks - 1) * WEEK, end=monday + WEEK - DAY)
    first_week, last_week = _monday(period.start), _monday(period.end)
    if (last_week - first_week) // WEEK >= 104:
        raise HTTPException(422, "Trend ranges can cover up to 104 weeks")
    stats = {
        row["bucket"]: _stats(row)
        for row in rating_rows(
            db, property_slug, period.start, period.end, group_by="week"
        )
    }
    items = []
    for offset in range((last_week - first_week) // WEEK + 1):
        week = first_week + offset * WEEK
        week_end = week + min(6, (period.end - week).days) * DAY
        items.append(
            TrendWeek(
                week_start=week,
                period=Period(start=max(week, period.start), end=week_end),
                **(stats.get(week.isoformat()) or _stats(None)).model_dump(),
            )
        )
    return Trends(items=items)


@router.get("/reviews", response_model=ReviewFeed)
def reviews(
    db: Database,
    property_slug: Property,
    start: StartDate = None,
    end: EndDate = None,
    sentiment: Sentiment | None = None,
    topic: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    topic_polarity: Polarity | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ReviewFeed:
    """Browse the review feed with inclusive dates and stable newest-first paging."""
    _ordered(start, end)
    if topic_polarity is not None and topic is None:
        raise HTTPException(422, "Choose a topic before filtering its direction")
    total, rows, chips = review_rows(
        db,
        property_slug,
        start,
        end,
        sentiment,
        topic,
        topic_polarity,
        q.strip() if q else None,
        page,
        page_size,
    )
    by_review: dict[int, list[ReviewTopic]] = defaultdict(list)
    for row in chips:
        by_review[row["review_id"]].append(
            ReviewTopic(topic=row["topic"], polarity=row["polarity"])
        )
    return ReviewFeed(
        page=page,
        page_size=page_size,
        total=total,
        items=[ReviewItem(**dict(row), topics=by_review[row["id"]]) for row in rows],
    )


@router.get("/health", response_model=Health)
def health(db: Database, now: Now) -> Health:
    """Report freshness, last run status and property coverage."""
    hours = _policy().stale_after_hours
    items = []
    for row in health_rows(db):
        values = dict(row)
        raw_success = values.pop("last_success_at")
        last_success = (
            datetime.fromisoformat(raw_success).replace(tzinfo=timezone.utc)
            if raw_success
            else None
        )
        total = row["displayed_total_reviews"]
        if last_success is None:
            freshness = "never"
        elif now - last_success >= timedelta(hours=hours):
            freshness = "stale"
        else:
            freshness = "fresh"
        items.append(
            PropertyHealth(
                **values,
                last_success_at=last_success,
                freshness=freshness,
                coverage_percent=round(row["collected_reviews"] * 100 / total, 2)
                if total
                else None,
            )
        )
    application_id = db.execute("PRAGMA application_id").fetchone()[0]
    saved_sample_period = None
    if application_id == SAVED_SAMPLE_APPLICATION_ID:
        start, end = db.execute(
            "SELECT min(reviewed_on),max(reviewed_on) FROM reviews"
        ).fetchone()
        if start is not None:
            saved_sample_period = Period(
                start=date.fromisoformat(start), end=date.fromisoformat(end)
            )
    return Health(
        stale_after_hours=hours,
        sample_data=application_id == DEMO_APPLICATION_ID,
        saved_sample_period=saved_sample_period,
        items=items,
    )
