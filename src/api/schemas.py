"""Response contracts for the operations dashboard."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

Sentiment = Literal["positive", "neutral", "negative"]
Polarity = Literal["pos", "neg"]


class Period(BaseModel):
    start: date
    end: date


class RatingStats(BaseModel):
    review_count: int
    average_rating: float | None
    positive: int
    neutral: int
    negative: int


class Comparison(BaseModel):
    period: Period
    previous_period: Period
    current: RatingStats
    previous: RatingStats
    rating_delta: float | None
    minimum_sample: int
    timezone: str = "Australia/Sydney"


class PropertyComparison(BaseModel):
    slug: str
    name: str
    current: RatingStats
    previous: RatingStats
    rating_delta: float | None
    negative_share: float | None
    top_complaint: str | None
    needs_attention: bool
    attention_reasons: list[Literal["rating_drop", "negative_share"]]


class PropertyBreakdown(BaseModel):
    period: Period
    previous_period: Period
    minimum_sample: int
    items: list[PropertyComparison]


class TopicCount(BaseModel):
    topic: str
    polarity: Polarity
    review_count: int


class Topics(BaseModel):
    period: Period
    items: list[TopicCount]


class Insight(BaseModel):
    topic: str
    reviews_with_topic: int
    negative_reviews: int
    share: float | None
    sentence: str


class Insights(BaseModel):
    period: Period
    negative_reviews: int
    minimum_sample: int
    message: str | None
    items: list[Insight]


class TrendWeek(RatingStats):
    week_start: date
    period: Period


class Trends(BaseModel):
    timezone: str = "Australia/Sydney"
    items: list[TrendWeek]


class ReviewTopic(BaseModel):
    topic: str
    polarity: Polarity


class ReviewItem(BaseModel):
    id: int
    property_slug: str
    property_name: str
    rating: float
    reviewed_on: date
    title: str
    liked_text: str
    disliked_text: str
    full_text: str
    owner_reply: str | None
    sentiment_label: Sentiment
    topics: list[ReviewTopic]


class ReviewFeed(BaseModel):
    page: int
    page_size: int
    total: int
    items: list[ReviewItem]


class PropertyHealth(BaseModel):
    slug: str
    name: str
    collected_reviews: int
    displayed_total_reviews: int | None
    coverage_percent: float | None
    last_success_at: datetime | None
    latest_status: Literal["ok", "partial", "failed", "running"] | None
    freshness: Literal["fresh", "stale", "never"]


class Health(BaseModel):
    stale_after_hours: int
    sample_data: bool = False
    saved_sample_period: Period | None = None
    items: list[PropertyHealth]
