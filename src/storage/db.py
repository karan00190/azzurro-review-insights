"""SQLite connection and idempotent initialization for the four-property catalogue."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / "data" / "reviews.sqlite3"
DEMO_APPLICATION_ID = 0x415A5A55
SAVED_SAMPLE_APPLICATION_ID = 0x415A5A52


@contextmanager
def read_snapshot(path: Path = DEFAULT_DB) -> Iterator[sqlite3.Connection]:
    """Open an existing database read-only and share one snapshot across queries."""
    connection = sqlite3.connect(
        f"{path.resolve().as_uri()}?mode=ro",
        uri=True,
        timeout=10,
        check_same_thread=False,
    )
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        yield connection
    finally:
        connection.close()


@contextmanager
def connect(path: Path = DEFAULT_DB) -> Iterator[sqlite3.Connection]:
    """Commit a successful unit of work, roll back an error, and close the handle."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            yield connection
    finally:
        connection.close()


def initialize(
    path: Path = DEFAULT_DB, catalogue: Path = ROOT / "config/properties.yaml"
) -> None:
    """Apply the fresh schema and synchronize property metadata in one transaction."""
    items = yaml.safe_load(catalogue.read_text(encoding="utf-8"))
    if not isinstance(items, list) or not items:
        raise ValueError("Property catalogue must contain a non-empty list")
    rows: list[tuple[str, str, str]] = []
    for item in items:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(k), str) and item[k].strip()
            for k in ("slug", "name", "url")
        ):
            raise ValueError("Each property needs a slug, name and URL")
        url = urlsplit(item["url"])
        if (url.scheme, url.netloc) != ("https", "www.booking.com"):
            raise ValueError(f"Invalid Booking.com property URL for {item['slug']}")
        rows.append((item["slug"], item["name"], item["url"]))
    if len({row[0] for row in rows}) != len(rows):
        raise ValueError("Duplicate property slug")
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with connect(path) as db:
        db.executescript("BEGIN IMMEDIATE;\n" + schema)
        db.executemany(
            """INSERT INTO properties(slug, name, url) VALUES (?, ?, ?)
               ON CONFLICT(slug) DO UPDATE SET name=excluded.name, url=excluded.url""",
            rows,
        )


if __name__ == "__main__":
    initialize()
