"""Write validated reviews and collection results within SQLite transactions."""

import json
import sqlite3
from dataclasses import asdict, fields

from src.insights.classifier import TopicMatch, classify
from src.insights.sentiment import label_rating
from src.scraper.validator import Review, fingerprint

COLUMNS = tuple(field.name for field in fields(Review))


def _save_topics(
    db: sqlite3.Connection, review_id: int, topics: list[TopicMatch]
) -> None:
    db.execute("DELETE FROM review_topics WHERE review_id=?", (review_id,))
    db.executemany(
        "INSERT INTO review_topics VALUES (?,?,?,?)",
        [
            (review_id, match.topic, match.polarity, json.dumps(match.matched_terms))
            for match in topics
        ],
    )


def _existing(
    db: sqlite3.Connection, property_id: int, slug: str, review: Review, key: str
) -> sqlite3.Row | None:
    if review.source_review_id:
        match = db.execute(
            "SELECT * FROM reviews WHERE property_id=? AND source_review_id=?",
            (property_id, review.source_review_id),
        ).fetchone()
        if match is not None:
            return match
        return db.execute(
            "SELECT * FROM reviews WHERE property_id=? AND dedupe_key=? AND source_review_id IS NULL",
            (property_id, key),
        ).fetchone()
    candidates = db.execute(
        "SELECT * FROM reviews WHERE property_id=? AND reviewed_on=?",
        (property_id, review.reviewed_on),
    )
    matches = [
        row
        for row in candidates
        if fingerprint(slug, Review(**{column: row[column] for column in COLUMNS}))
        == key
    ]
    if len(matches) > 1:
        raise ValueError("source ID absent and the fallback matches multiple reviews")
    return matches[0] if matches else None


def upsert(
    db: sqlite3.Connection,
    property_id: int,
    slug: str,
    review: Review,
    *,
    parser_version: str,
    positive: float,
    neutral: float,
) -> tuple[int, bool]:
    """Upsert one review and refresh its topics. The caller owns the transaction."""
    key = fingerprint(slug, review)
    previous = _existing(db, property_id, slug, review, key)
    values = asdict(review)
    if previous is not None:
        for name in COLUMNS:
            if name not in ("rating", "reviewed_on") and not values[name]:
                values[name] = previous[name]
    key = (
        f"{slug}:source:{values['source_review_id']}"
        if values["source_review_id"]
        else key
    )
    values.update(
        property_id=property_id,
        dedupe_key=key,
        parser_version=parser_version,
        sentiment_label=label_rating(review.rating, positive=positive, neutral=neutral),
    )
    topics = classify(
        values["liked_text"], values["disliked_text"], full_text=values["full_text"]
    )
    columns = tuple(values)
    if previous is None:
        cursor = db.execute(
            f"INSERT INTO reviews ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
            tuple(values.values()),
        )
        assert cursor.lastrowid is not None
        review_id = cursor.lastrowid
    else:
        review_id = int(previous["id"])
        db.execute(
            f"UPDATE reviews SET {', '.join(f'{column}=?' for column in columns)}, scraped_at=CURRENT_TIMESTAMP WHERE id=?",
            (*values.values(), review_id),
        )
    _save_topics(db, review_id, topics)
    return review_id, previous is None


def reclassify(
    db: sqlite3.Connection, slug: str | None, *, positive: float, neutral: float
) -> int:
    """Rebuild derived labels in the caller's transaction without changing source data."""
    reviews = db.execute(
        """SELECT r.id,r.rating,r.liked_text,r.disliked_text,r.full_text FROM reviews r
           JOIN properties p ON p.id=r.property_id WHERE (? IS NULL OR p.slug=?)""",
        (slug, slug),
    )
    count = 0
    for row in reviews:
        topics = classify(
            row["liked_text"], row["disliked_text"], full_text=row["full_text"]
        )
        label = label_rating(row["rating"], positive=positive, neutral=neutral)
        db.execute(
            "UPDATE reviews SET sentiment_label=? WHERE id=?", (label, row["id"])
        )
        _save_topics(db, row["id"], topics)
        count += 1
    return count
