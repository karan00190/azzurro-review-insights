"""Create a fresh, clearly marked synthetic dashboard database for local QA."""

import argparse
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

from src.scraper.pipeline import CapturedPage, ingest
from src.storage.db import DEMO_APPLICATION_ID, connect, initialize

REVIEWS = (
    (
        "Good value for a short trip",
        "Affordable and check-in was quick.",
        "The shower pressure was low.",
    ),
    (
        "Convenient base",
        "The location was close to the station.",
        "I could hear traffic noise.",
    ),
    ("Needs more care", "", "Dirty towels and stained linen."),
    ("Friendly welcome", "Helpful receptionist and a spotless kitchen.", ""),
    (
        "Trouble at arrival",
        "",
        "The check-in queue was long and the front desk took a while.",
    ),
    ("Comfortable weekend", "A comfortable bed and a quiet room.", ""),
)


def seed(path: Path) -> None:
    """Load synthetic reviews across eight Sydney weeks and all four properties."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=False)
    initialize(path)
    today = datetime.now(ZoneInfo("Australia/Sydney")).date()
    monday = today - timedelta(days=today.weekday())
    with connect(path) as db:
        db.execute(f"PRAGMA application_id = {DEMO_APPLICATION_ID}")
        slugs = [
            row["slug"] for row in db.execute("SELECT slug FROM properties ORDER BY id")
        ]
    for property_index, slug in enumerate(slugs):
        cards = []
        for week in range(8):
            for index in range(5 + (week + property_index) % 3):
                choice = (index + week + property_index) % len(REVIEWS)
                title, liked, disliked = REVIEWS[choice]
                score = (7, 8, 4, 10, 5, 9)[choice]
                if property_index == 2 and week == 0:
                    score = max(2, score - 2)
                day = min(
                    today, monday - timedelta(weeks=week) + timedelta(days=index % 7)
                )
                cards.append(
                    f'<article data-testid="review-card" data-review-id="demo-{week}-{index}">'
                    f'<time data-testid="review-date" datetime="{day}"></time>'
                    f'<span data-testid="review-score">{score}</span>'
                    f'<h3 data-testid="review-title">{escape(title)}</h3>'
                    f'<p data-testid="review-positive-text">{escape(liked)}</p>'
                    f'<p data-testid="review-negative-text">{escape(disliked)}</p></article>'
                )
        result = ingest(path, slug, [CapturedPage("".join(cards))], full=True)
        if result.status != "ok":
            raise RuntimeError(f"Demo import failed for {slug}: {result.error}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/dashboard-demo.sqlite3"))
    args = parser.parse_args()
    try:
        seed(args.db)
    except FileExistsError:
        parser.error(f"Choose a new demo database path; {args.db} already exists")
    print(f"Synthetic demo database created at {args.db}")
