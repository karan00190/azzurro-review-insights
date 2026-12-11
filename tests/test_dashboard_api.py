import asyncio
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from scripts.load_review_sample import load_sample
from src.api.main import create_app
from src.api.routes import utc_now
from src.scraper.pipeline import CapturedPage, ingest
from src.storage.db import connect, initialize, read_snapshot

MONDAY_IN_SYDNEY = datetime(2025, 10, 5, 13, 1, tzinfo=timezone.utc)


def _html(reviews: list[tuple[str, int, str, str]]) -> str:
    return "".join(
        f"""<article data-testid="review-card" data-review-id="{index}">
        <span data-testid="review-date">{published}</span>
        <b data-testid="review-score">{rating}</b>
        <p data-testid="review-positive-text">{liked}</p>
        <p data-testid="review-negative-text">{disliked}</p></article>"""
        for index, (published, rating, liked, disliked) in enumerate(reviews)
    )


@pytest.fixture()
def database(tmp_path: Path) -> Path:
    path = tmp_path / "reviews.sqlite3"
    initialize(path)
    olympic = [
        ("2025-10-06", 3, "Spotless kitchen.", "Dirty towels and stained linen."),
        ("2025-10-06", 4, "", "Dirty shower."),
        ("2025-10-06", 4, "", "Stained carpet."),
        ("2025-10-06", 5, "", "Traffic noise."),
        ("2025-10-06", 8, "Great value.", ""),
        *[("2025-10-05", 8, "Friendly staff.", "")] * 5,
    ]
    potts = [
        ("2025-10-06", 4, "", "Thin walls."),
        ("2025-10-06", 8, "Great location.", ""),
    ]
    assert (
        ingest(path, "olympic-paddington", [CapturedPage(_html(olympic))]).reviews_new
        == 10
    )
    assert ingest(path, "potts-point", [CapturedPage(_html(potts))]).reviews_new == 2
    with connect(path) as db:
        db.execute(
            "UPDATE properties SET displayed_total_reviews=20 WHERE slug='olympic-paddington'"
        )
        db.execute("""UPDATE scrape_runs SET started_at='2025-10-05 10:00:00',
                   finished_at='2025-10-05 11:20:00' WHERE property_id=1""")
        db.execute("""UPDATE scrape_runs SET started_at='2025-10-01 10:00:00',
                   finished_at='2025-10-01 10:30:00' WHERE property_id=2""")
        db.execute("""INSERT INTO scrape_runs(property_id, started_at, finished_at, status)
                   VALUES (1,'2025-10-05 12:00:00','2025-10-05 12:10:00','failed')""")
    return path


@pytest.fixture()
def application(database: Path) -> FastAPI:
    app = create_app(database)
    app.dependency_overrides[utc_now] = lambda: MONDAY_IN_SYDNEY
    return app


def _request(
    app: FastAPI, path: str, *, method: str = "GET", **params: str | int
) -> httpx.Response:
    async def request() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            return await client.request(method, path, params=params)

    return asyncio.run(request())


def test_sydney_week_rollover_and_sample_threshold(application: FastAPI) -> None:
    result = _request(application, "/api/summary")
    assert result.status_code == 200
    body = result.json()
    assert body["timezone"] == "Australia/Sydney"
    assert body["period"] == {"start": "2025-10-06", "end": "2025-10-12"}
    assert body["previous_period"] == {"start": "2025-09-29", "end": "2025-10-05"}
    assert body["current"] == {
        "review_count": 7,
        "average_rating": 36 / 7,
        "positive": 2,
        "neutral": 0,
        "negative": 5,
    }
    assert body["previous"]["review_count"] == 5
    assert body["rating_delta"] == -2.86
    assert (
        _request(application, "/api/summary", property="potts-point").json()[
            "rating_delta"
        ]
        is None
    )
    application.dependency_overrides[utc_now] = lambda: datetime(
        2025, 10, 5, 12, 59, tzinfo=timezone.utc
    )
    assert (
        _request(application, "/api/summary").json()["period"]["start"] == "2025-09-29"
    )


def test_property_breakdown_keeps_all_four_and_flags_drop(application: FastAPI) -> None:
    rows = _request(application, "/api/properties").json()["items"]
    assert len(rows) == 4
    assert rows[0]["rating_delta"] == -3.2
    assert rows[0]["negative_share"] == 0.8
    assert rows[0]["top_complaint"] == "Cleanliness"
    assert rows[0]["needs_attention"] is True
    assert rows[0]["attention_reasons"] == ["rating_drop", "negative_share"]
    assert rows[1]["negative_share"] is None
    assert rows[1]["needs_attention"] is False
    assert rows[2]["current"]["average_rating"] is None


def test_topics_and_insights_use_distinct_reviews(application: FastAPI) -> None:
    topics = _request(application, "/api/topics").json()["items"]
    cleanliness = {
        (row["polarity"], row["review_count"])
        for row in topics
        if row["topic"] == "Cleanliness"
    }
    assert cleanliness == {("neg", 3), ("pos", 1)}
    body = _request(application, "/api/insights").json()
    assert body["negative_reviews"] == 5
    first = body["items"][0]
    assert first["share"] == 0.6 and "3 of 5" in first["sentence"]
    small = _request(application, "/api/insights", property="potts-point").json()
    assert small["items"][0]["share"] is None
    assert "1 of 1" in small["items"][0]["sentence"]


def test_trends_and_custom_comparison(application: FastAPI) -> None:
    rows = _request(application, "/api/trends", weeks=3).json()["items"]
    assert [row["week_start"] for row in rows] == [
        "2025-09-22",
        "2025-09-29",
        "2025-10-06",
    ]
    assert [row["review_count"] for row in rows] == [0, 5, 7]
    assert rows[0]["average_rating"] is None
    custom = {"from": "2025-10-06", "to": "2025-10-06"}
    assert _request(application, "/api/summary", **custom).json()[
        "previous_period"
    ] == {"start": "2025-10-05", "end": "2025-10-05"}
    item = _request(application, "/api/trends", **custom).json()["items"][0]
    assert item["period"] == {"start": "2025-10-06", "end": "2025-10-06"}


def test_review_feed_filters_and_pages(application: FastAPI) -> None:
    filters = {
        "property": "olympic-paddington",
        "from": "2025-10-06",
        "to": "2025-10-06",
        "sentiment": "negative",
        "topic": "Cleanliness",
        "page_size": 1,
    }
    first = _request(application, "/api/reviews", **filters).json()
    second = _request(application, "/api/reviews", page=2, **filters).json()
    assert first["total"] == second["total"] == 3
    assert first["items"][0]["id"] > second["items"][0]["id"]
    query = _request(application, "/api/reviews", q="DIRTY TOWELS", **filters).json()
    assert query["total"] == 1
    assert {
        chip["polarity"]
        for chip in query["items"][0]["topics"]
        if chip["topic"] == "Cleanliness"
    } == {"pos", "neg"}
    assert _request(application, "/api/reviews", q="' OR 1=1 --").json()["total"] == 0


def test_topic_evidence_can_filter_direction(application: FastAPI) -> None:
    filters = {"topic": "Cleanliness", "property": "olympic-paddington"}
    assert (
        _request(application, "/api/reviews", **filters, topic_polarity="pos").json()[
            "total"
        ]
        == 1
    )
    assert (
        _request(application, "/api/reviews", **filters, topic_polarity="neg").json()[
            "total"
        ]
        == 3
    )
    assert (
        _request(application, "/api/reviews", topic_polarity="neg").status_code == 422
    )


def test_health_and_read_only_failures(
    application: FastAPI, database: Path, tmp_path: Path
) -> None:
    rows = _request(application, "/api/health").json()["items"]
    assert (
        rows[0]["freshness"],
        rows[0]["latest_status"],
        rows[0]["coverage_percent"],
    ) == ("fresh", "failed", 50)
    assert rows[1]["freshness"] == "stale"
    assert rows[2]["freshness"] == "never"
    assert _request(application, "/api/reviews", method="POST").status_code == 405
    assert _request(application, "/api/reviews", property="unknown").status_code == 404
    assert (
        _request(
            application, "/api/summary", **{"from": "2025-11-01", "to": "2025-10-03"}
        ).status_code
        == 422
    )
    assert _request(application, "/api/reviews", page_size=101).status_code == 422
    with (
        pytest.raises(sqlite3.OperationalError, match="readonly"),
        read_snapshot(database) as db,
    ):
        db.execute("UPDATE properties SET name='Unexpected write'")
    missing = tmp_path / "missing.sqlite3"
    assert _request(create_app(missing), "/api/health").status_code == 503
    assert not missing.exists()


def test_bundled_real_sample_loads_without_duplicates(tmp_path: Path) -> None:
    path = tmp_path / "sample.sqlite3"
    first = load_sample(path)
    assert len(first) == 4 and set(first.values()) == {10}
    assert load_sample(path) == dict.fromkeys(first, 0)
    app = create_app(path)
    health = _request(app, "/api/health").json()
    assert not health["sample_data"]
    span = health["saved_sample_period"]
    assert span == {"start": "2026-03-13", "end": "2026-12-10"}
    params = {"from": span["start"], "to": span["end"]}
    summary = _request(app, "/api/summary", **params).json()
    assert summary["current"]["review_count"] == 40
    assert _request(app, "/api/reviews", **params).json()["total"] == 40
    assert all(item["collected_reviews"] == 10 for item in health["items"])
    assert all(item["latest_status"] is None for item in health["items"])
    assert all(item["coverage_percent"] is None for item in health["items"])


def test_saved_sample_respects_existing_collection(database: Path) -> None:
    with pytest.raises(ValueError, match="separate database"):
        load_sample(database)
    with read_snapshot(database) as db:
        assert db.execute("SELECT count(*) FROM reviews").fetchone()[0] == 12
