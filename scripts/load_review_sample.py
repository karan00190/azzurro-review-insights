"""Load the bundled saved-page Booking.com sample into a separate local database."""

import argparse
import csv
import sqlite3
from collections import Counter
from pathlib import Path

from src.scraper.parser import ReviewRaw
from src.scraper.pipeline import collection_settings
from src.scraper.validator import Review, validate
from src.storage.db import ROOT, SAVED_SAMPLE_APPLICATION_ID, connect, initialize
from src.storage.repository import upsert

SAMPLE = ROOT / "data/sample_reviews.csv"
SAMPLE_DB = ROOT / "data/review-sample.sqlite3"
REVIEW_FIELDS = (
    "rating",
    "reviewed_on",
    "title",
    "liked_text",
    "disliked_text",
    "full_text",
)


def _read(source: Path) -> list[tuple[str, Review]]:
    records = []
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"property_slug", *REVIEW_FIELDS}
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError("Sample CSV is missing review or property columns")
        for row in reader:
            if None in row or any(row[key] is None for key in required):
                raise ValueError(
                    f"Sample CSV line {reader.line_num} has an incorrect number of fields"
                )
            try:
                record = validate(ReviewRaw(**{key: row[key] for key in REVIEW_FIELDS}))
            except ValueError as exc:
                raise ValueError(f"Sample CSV line {reader.line_num}: {exc}") from exc
            records.append((row["property_slug"], record))
    if not records:
        raise ValueError("Sample CSV contains no reviews")
    return records


def load_sample(database: Path = SAMPLE_DB, source: Path = SAMPLE) -> dict[str, int]:
    """Import the sample atomically and return newly added rows by property."""
    records = _read(source)
    _, positive, neutral = collection_settings()
    if not database.exists():
        initialize(database)
    added: Counter[str] = Counter()
    with connect(database) as db:
        db.execute("BEGIN IMMEDIATE")
        app_id = db.execute("PRAGMA application_id").fetchone()[0]
        has_history = db.execute(
            "SELECT EXISTS(SELECT 1 FROM reviews UNION ALL SELECT 1 FROM scrape_runs)"
        ).fetchone()[0]
        if app_id != SAVED_SAMPLE_APPLICATION_ID and (app_id or has_history):
            raise ValueError("Choose a separate database for the saved sample")
        properties = dict(db.execute("SELECT slug,id FROM properties").fetchall())
        unknown = sorted({slug for slug, _ in records} - properties.keys())
        if unknown:
            raise ValueError("Unknown property in sample: " + ", ".join(unknown))
        for slug, review in records:
            _, is_new = upsert(
                db,
                properties[slug],
                slug,
                review,
                parser_version="saved-sample-csv",
                positive=positive,
                neutral=neutral,
            )
            added[slug] += int(is_new)
        db.execute(f"PRAGMA application_id = {SAVED_SAMPLE_APPLICATION_ID}")
    return dict(added)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=SAMPLE_DB)
    args = parser.parse_args()
    try:
        counts = load_sample(args.db)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))
    for slug, added in counts.items():
        print(f"{slug}: {added} new reviews")
    print(f"Sample database ready at {args.db}")
