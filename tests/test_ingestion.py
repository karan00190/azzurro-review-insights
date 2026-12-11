import json
import sqlite3
from pathlib import Path

from src.scraper.cli import main
from src.scraper.pipeline import CapturedPage, CollectionError, ingest
from src.storage.db import connect, initialize

SLUG = "olympic-paddington"


def _card(
    identifier: str = "1", *, date: str = "2025-01-12", liked: str = "Clean kitchen."
) -> str:
    source = f' data-review-id="{identifier}"' if identifier else ""
    return f"""<article data-testid="review-card"{source}>
        <time data-testid="review-date" datetime="{date}"></time>
        <span data-testid="review-score">8.5</span>
        <p data-testid="review-positive-text">{liked}</p>
        <p data-testid="review-negative-text">Thin walls.</p>
        <span data-testid="reviewer-name">Fixture guest</span>
    </article>"""


def test_cli_import_twice_adds_zero_duplicates(tmp_path: Path, capsys) -> None:
    database = tmp_path / "reviews.sqlite3"
    html = tmp_path / "fixture.html"
    html.write_text(_card() + _card("", liked="Great value."), encoding="utf-8")
    args = ["--db", str(database), "import-html", "--property", SLUG, str(html)]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["reviews_new"] == 2
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["reviews_new"] == 0
    with connect(database) as db:
        assert db.execute("SELECT count(*) FROM reviews").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM review_topics").fetchone()[0] == 5


def test_fallback_review_adopts_source_id(tmp_path: Path) -> None:
    database = tmp_path / "reviews.sqlite3"
    initialize(database)
    for identifier, count in [("", 1), ("new-id", 0), ("", 0)]:
        result = ingest(database, SLUG, [CapturedPage(_card(identifier))])
        assert (result.status, result.reviews_new) == ("ok", count)
    with connect(database) as db:
        assert [
            row[0] for row in db.execute("SELECT source_review_id FROM reviews")
        ] == ["new-id"]


def test_known_streak_only_stops_newest_first_runs(tmp_path: Path) -> None:
    database = tmp_path / "reviews.sqlite3"
    initialize(database)
    known = "".join(_card(str(i)) for i in range(10))
    assert ingest(database, SLUG, [CapturedPage(known)]).reviews_new == 10
    new = _card("older", date="2025-01-11")
    pages = [CapturedPage(known, True), CapturedPage(new, True)]
    assert ingest(database, SLUG, pages).pages_fetched == 1
    assert ingest(database, SLUG, pages, full=True).reviews_new == 1
    assert (
        ingest(database, SLUG, [CapturedPage(known), CapturedPage(new)]).pages_fetched
        == 2
    )


def test_canary_preserves_last_good_rows_and_logs_failure(tmp_path: Path) -> None:
    database = tmp_path / "reviews.sqlite3"
    initialize(database)
    assert ingest(database, SLUG, [CapturedPage(_card())]).status == "ok"
    result = ingest(database, SLUG, [CapturedPage("<h1>Unknown markup</h1>")])
    assert (result.status, result.reviews_new) == ("failed", 0)
    assert (tmp_path / "debug" / f"run-{result.run_id}-page-1.html").is_file()
    with connect(database) as db:
        assert db.execute("SELECT count(*) FROM reviews").fetchone()[0] == 1
        assert (
            db.execute(
                "SELECT status FROM scrape_runs WHERE id=?", (result.run_id,)
            ).fetchone()[0]
            == "failed"
        )


def test_invalid_row_skipped_and_pagination_error_is_partial(tmp_path: Path) -> None:
    database = tmp_path / "reviews.sqlite3"
    initialize(database)

    def pages():
        yield CapturedPage(_card() + _card("future", date="9999-01-01"))
        raise CollectionError("The next page did not show a new set of reviews")

    result = ingest(database, SLUG, pages())
    assert (
        result.status,
        result.pages_fetched,
        result.reviews_seen,
        result.reviews_new,
    ) == ("partial", 1, 2, 1)
    assert result.error and "next page" in result.error


def test_page_rolls_back_after_sql_failure(tmp_path: Path) -> None:
    database = tmp_path / "reviews.sqlite3"
    initialize(database)
    with connect(database) as db:
        db.execute("""CREATE TRIGGER reject_fixture BEFORE INSERT ON reviews
            WHEN NEW.source_review_id='second' BEGIN SELECT RAISE(ABORT, 'forced error'); END""")
    result = ingest(database, SLUG, [CapturedPage(_card() + _card("second"))])
    assert (result.status, result.reviews_new) == ("failed", 0)
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT count(*) FROM reviews").fetchone()[0] == 0


def test_reclassification_preserves_review_and_run_history(
    tmp_path: Path, capsys
) -> None:
    path = tmp_path / "reviews.sqlite3"
    initialize(path)
    ingest(path, SLUG, [CapturedPage(_card(liked="Clean room but noisy outside."))])
    with connect(path) as db:
        source = tuple(
            db.execute("SELECT id,liked_text,scraped_at FROM reviews").fetchone()
        )
        db.execute("DELETE FROM review_topics")
    assert main(["--db", str(path), "reclassify", "--property", SLUG]) == 0
    assert json.loads(capsys.readouterr().out)["reviews_reclassified"] == 1
    with connect(path) as db:
        assert (
            tuple(db.execute("SELECT id,liked_text,scraped_at FROM reviews").fetchone())
            == source
        )
        assert db.execute("SELECT count(*) FROM scrape_runs").fetchone()[0] == 1
        assert (
            db.execute(
                "SELECT count(*) FROM review_topics WHERE polarity='neg'"
            ).fetchone()[0]
            == 1
        )
