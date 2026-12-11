"""Read-only aggregate and review-feed queries for the dashboard."""

import sqlite3
from datetime import date

STATS = """
    count(*) AS review_count, avg(r.rating) AS average_rating,
    count(CASE WHEN r.sentiment_label='positive' THEN 1 END) AS positive,
    count(CASE WHEN r.sentiment_label='neutral' THEN 1 END) AS neutral,
    count(CASE WHEN r.sentiment_label='negative' THEN 1 END) AS negative
"""
JOIN = "FROM reviews r JOIN properties p ON p.id=r.property_id"


def _filter(
    property_slug: str | None, start: date | None, end: date | None
) -> tuple[str, list[str]]:
    conditions = []
    params = []
    for clause, value in (
        ("p.slug=?", property_slug),
        ("r.reviewed_on>=?", start),
        ("r.reviewed_on<=?", end),
    ):
        if value is not None:
            conditions.append(clause)
            params.append(str(value))
    return " AND ".join(conditions) or "1", params


def rating_rows(
    db: sqlite3.Connection,
    property_slug: str | None,
    start: date,
    end: date,
    *,
    group_by: str = "all",
) -> list[sqlite3.Row]:
    """Summarize a period overall, by property or by its Sydney review week."""
    group = {
        "all": None,
        "property": "p.slug",
        "week": "date(r.reviewed_on,'-6 days','weekday 1')",
    }[group_by]
    select = f"{group} AS bucket, " if group else ""
    grouping = f"GROUP BY {group} ORDER BY {group}" if group else ""
    where, params = _filter(property_slug, start, end)
    return db.execute(
        f"SELECT {select}{STATS} {JOIN} WHERE {where} {grouping}", params
    ).fetchall()


def topic_rows(
    db: sqlite3.Connection,
    property_slug: str | None,
    start: date,
    end: date,
    *,
    negative_reviews_only: bool = False,
    by_property: bool = False,
) -> list[sqlite3.Row]:
    """Count distinct reviews per topic and direction within the requested group."""
    where, params = _filter(property_slug, start, end)
    if negative_reviews_only:
        where += " AND r.sentiment_label='negative' AND t.polarity='neg'"
    if by_property:
        where += " AND t.polarity='neg'"
    property_column = "p.slug AS slug, " if by_property else ""
    grouping = "p.slug, " if by_property else ""
    return db.execute(
        f"""SELECT {property_column}t.topic,t.polarity,count(*) AS review_count
            {JOIN} JOIN review_topics t ON t.review_id=r.id WHERE {where}
            GROUP BY {grouping}t.topic,t.polarity ORDER BY review_count DESC,t.topic,t.polarity""",
        params,
    ).fetchall()


def review_rows(
    db: sqlite3.Connection,
    property_slug: str | None,
    start: date | None,
    end: date | None,
    sentiment: str | None,
    topic: str | None,
    topic_polarity: str | None,
    q: str | None,
    page: int,
    page_size: int,
) -> tuple[int, list[sqlite3.Row], list[sqlite3.Row]]:
    """Fetch a stable review page and its topic chips without multiplying rows."""
    where, params = _filter(property_slug, start, end)
    if sentiment:
        where += " AND r.sentiment_label=?"
        params.append(sentiment)
    if topic:
        where += """ AND EXISTS (SELECT 1 FROM review_topics t
                     WHERE t.review_id=r.id AND t.topic=? AND (? IS NULL OR t.polarity=?))"""
        params.extend((topic, topic_polarity, topic_polarity))
    if q:
        where += " AND instr(lower(r.title||' '||r.liked_text||' '||r.disliked_text||' '||r.full_text),lower(?))>0"
        params.append(q)
    total = db.execute(f"SELECT count(*) {JOIN} WHERE {where}", params).fetchone()[0]
    reviews = db.execute(
        f"""SELECT r.id,p.slug AS property_slug,p.name AS property_name,
                   r.rating,r.reviewed_on,r.title,r.liked_text,r.disliked_text,r.full_text,
                   r.owner_reply,r.sentiment_label
            {JOIN} WHERE {where} ORDER BY r.reviewed_on DESC,r.id DESC LIMIT ? OFFSET ?""",
        [*params, page_size, (page - 1) * page_size],
    ).fetchall()
    ids = [row["id"] for row in reviews]
    if not ids:
        return total, reviews, []
    chips = db.execute(
        f"""SELECT review_id,topic,polarity FROM review_topics
            WHERE review_id IN ({",".join("?" for _ in ids)}) ORDER BY topic,polarity""",
        ids,
    ).fetchall()
    return total, reviews, chips


def health_rows(db: sqlite3.Connection) -> list[sqlite3.Row]:
    """Return coverage inputs, the latest run and the latest successful run."""
    return db.execute(
        """SELECT p.slug,p.name,p.displayed_total_reviews,
           (SELECT count(*) FROM reviews r WHERE r.property_id=p.id) AS collected_reviews,
           (SELECT max(finished_at) FROM scrape_runs s WHERE s.property_id=p.id AND status='ok') AS last_success_at,
           (SELECT coalesce(status,'running') FROM scrape_runs s WHERE s.property_id=p.id
                ORDER BY started_at DESC,id DESC LIMIT 1) AS latest_status
           FROM properties p ORDER BY p.id"""
    ).fetchall()
