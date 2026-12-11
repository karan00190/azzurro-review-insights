import sqlite3
from pathlib import Path

import pytest

from src.storage.db import connect, initialize


@pytest.fixture()
def database(tmp_path: Path) -> Path:
    path = tmp_path / "reviews.sqlite3"
    initialize(path)
    with connect(path) as db:
        db.execute("""INSERT INTO reviews
            (id, property_id, dedupe_key, rating, reviewed_on, title, sentiment_label, parser_version)
            VALUES (1,1,'fixture',8,'2025-01-12','Weekend','positive','1.0')""")
    return path


def test_reinitialize_keeps_rows(database: Path) -> None:
    initialize(database)
    with connect(database) as db:
        assert db.execute("SELECT count(*) FROM properties").fetchone()[0] == 4
        assert db.execute("SELECT count(*) FROM reviews").fetchone()[0] == 1
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1


@pytest.mark.parametrize(
    ("review_id", "topic", "polarity", "terms"),
    [
        (99, "Noise", "neg", '["loud"]'),
        (1, "", "neg", '["loud"]'),
        (1, "Noise", None, '["loud"]'),
        (1, "Noise", "negative", '["loud"]'),
        (1, "Noise", "neg", "invalid json"),
        (1, "Noise", "neg", "[]"),
        (1, "Noise", "neg", '{"word":"loud"}'),
    ],
)
def test_topic_constraints(
    database: Path, review_id: int, topic: str, polarity: str | None, terms: str
) -> None:
    with pytest.raises(sqlite3.IntegrityError), connect(database) as db:
        db.execute(
            "INSERT INTO review_topics VALUES (?,?,?,?)",
            (review_id, topic, polarity, terms),
        )


def test_topic_identity_and_cleanup(database: Path) -> None:
    with connect(database) as db:
        db.executemany(
            "INSERT INTO review_topics VALUES (1,'Noise',?,?)",
            [("pos", '["quiet"]'), ("neg", '["traffic noise"]')],
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                """INSERT INTO review_topics VALUES (1,'Noise','neg','["loud"]')"""
            )
        db.execute("DELETE FROM reviews WHERE id=1")
        assert db.execute("SELECT count(*) FROM review_topics").fetchone()[0] == 0


def test_failed_transaction_preserves_prior_data(database: Path) -> None:
    with pytest.raises(sqlite3.IntegrityError), connect(database) as db:
        db.execute("UPDATE reviews SET title='uncommitted'")
        db.execute("UPDATE reviews SET rating=15")
    with connect(database) as db:
        assert db.execute("SELECT title FROM reviews").fetchone()[0] == "Weekend"


def test_duplicate_review_key_rejected(database: Path) -> None:
    with pytest.raises(sqlite3.IntegrityError), connect(database) as db:
        db.execute("""INSERT INTO reviews
            (property_id, dedupe_key, rating, reviewed_on, title, sentiment_label, parser_version)
            VALUES (1, 'fixture', 9, '2025-01-12', 'New title', 'positive', '1.0')""")


def test_failed_initialization_rolls_back_catalogue(
    database: Path, tmp_path: Path
) -> None:
    bad_catalogue = tmp_path / "bad.yaml"
    bad_catalogue.write_text(
        "- {slug: olympic-paddington, name: Changed, url: 'https://www.booking.com/a'}\n"
        "- {slug: extra, name: Duplicate URL, url: 'https://www.booking.com/a'}\n"
    )
    with pytest.raises(sqlite3.IntegrityError):
        initialize(database, bad_catalogue)
    with connect(database) as db:
        assert (
            db.execute(
                "SELECT name FROM properties WHERE slug='olympic-paddington'"
            ).fetchone()[0]
            == "Olympic Hotel Paddington"
        )
