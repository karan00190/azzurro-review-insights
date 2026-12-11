"""Ingest HTML from any source and record each property collection attempt."""

import logging
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml

from src.insights.classifier import load_rules
from src.scraper.parser import PARSER_VERSION, ParseError, ReviewRaw, parse_page
from src.scraper.validator import validate
from src.storage.db import ROOT, connect
from src.storage.repository import upsert

LOGGER = logging.getLogger(__name__)
Status = Literal["ok", "partial", "failed"]


@dataclass(frozen=True)
class CapturedPage:
    html: str
    newest_first: bool = False


class CollectionError(RuntimeError):
    """A page could not be collected through the regular review interface."""


@dataclass(frozen=True)
class RunResult:
    run_id: int
    status: Status
    pages_fetched: int
    reviews_seen: int
    reviews_new: int
    coverage: float | None
    error: str | None


def collection_settings() -> tuple[int, float, float]:
    """Read the known-review cutoff and rating bands used by collection."""
    settings = yaml.safe_load(
        (ROOT / "config/collection.yaml").read_text(encoding="utf-8")
    )
    limit = settings["known_review_limit"]
    positive, neutral = (
        settings["positive_rating_minimum"],
        settings["neutral_rating_minimum"],
    )
    if type(limit) is not int or limit < 1 or not 1 <= neutral < positive <= 10:
        raise ValueError("Invalid collection limits or rating bands")
    return limit, float(positive), float(neutral)


def ingest(
    path: Path, slug: str, pages: Iterable[CapturedPage], *, full: bool = False
) -> RunResult:
    """Validate, upsert and classify one property, keeping good data after failures."""
    known_limit, positive, neutral = collection_settings()
    load_rules()
    with connect(path) as db:
        property_row = db.execute(
            "SELECT id FROM properties WHERE slug=?", (slug,)
        ).fetchone()
        if property_row is None:
            raise ValueError(f"Unknown property: {slug}")
        property_id: int = property_row["id"]
        run_id = db.execute(
            "INSERT INTO scrape_runs(property_id) VALUES (?)", (property_id,)
        ).lastrowid
        assert run_id is not None

    fetched = seen = new = known_streak = successful_pages = 0
    previous_date = "9999-12-31"
    ordered = True
    seen_ids: set[int] = set()
    seen_pages: set[frozenset[ReviewRaw]] = set()
    problems = 0
    latest_error: str | None = None
    status: Status = "failed"

    def report(message: str) -> None:
        nonlocal problems, latest_error
        problems += 1
        latest_error = message
        LOGGER.warning(
            "run_id=%s property=%s page=%s %s", run_id, slug, fetched, message
        )

    try:
        for capture in pages:
            fetched += 1
            try:
                page = parse_page(capture.html)
                signature = frozenset(page.reviews)
                if signature in seen_pages:
                    raise ParseError("Pagination returned a previously seen page")
                seen_pages.add(signature)
                seen += len(page.reviews)
                for issue in page.issues:
                    report(issue)
                results: list[tuple[int, bool, str]] = []
                with connect(path) as db:
                    db.execute("BEGIN IMMEDIATE")
                    for index, raw in enumerate(page.reviews, start=1):
                        try:
                            review = validate(raw)
                            review_id, added = upsert(
                                db,
                                property_id,
                                slug,
                                review,
                                parser_version=PARSER_VERSION,
                                positive=positive,
                                neutral=neutral,
                            )
                        except ValueError as exc:
                            report(f"Row {index} rejected: {exc}")
                            continue
                        results.append((review_id, added, review.reviewed_on))
                    if not results:
                        raise ParseError(
                            "Parser canary: page contains no valid reviews"
                        )
                    db.execute(
                        """UPDATE properties SET displayed_total_reviews=coalesce(?,displayed_total_reviews),
                           displayed_score=coalesce(?,displayed_score) WHERE id=?""",
                        (
                            page.displayed_total_reviews,
                            page.displayed_score,
                            property_id,
                        ),
                    )
            except (ParseError, sqlite3.Error) as exc:
                debug_path = path.parent / "debug" / f"run-{run_id}-page-{fetched}.html"
                try:
                    debug_path.parent.mkdir(parents=True, exist_ok=True)
                    debug_path.write_text(capture.html, encoding="utf-8")
                except OSError as debug_error:
                    LOGGER.warning(
                        "run_id=%s debug capture failed: %s", run_id, debug_error
                    )
                report(str(exc))
                break
            successful_pages += 1
            ordered = ordered and capture.newest_first and not problems
            for review_id, added, published in results:
                ordered = ordered and published <= previous_date
                previous_date = published
                new += int(added)
                if review_id in seen_ids:
                    known_streak = 0
                    continue
                seen_ids.add(review_id)
                known_streak = 0 if added else known_streak + 1
            if not full and ordered and known_streak >= known_limit:
                break
        if not fetched:
            report("No review pages were supplied")
    except (CollectionError, OSError) as exc:
        report(str(exc))
    finally:
        if successful_pages:
            status = "partial" if problems else "ok"
        error = f"{problems} issue(s). Latest: {latest_error}" if problems else None
        with connect(path) as db:
            db.execute(
                """UPDATE scrape_runs SET finished_at=CURRENT_TIMESTAMP,status=?,pages_fetched=?,
                   reviews_seen=?,reviews_new=?,error_summary=? WHERE id=?""",
                (status, fetched, seen, new, error, run_id),
            )
            counts = db.execute(
                """SELECT p.displayed_total_reviews, count(r.id) FROM properties p
                   LEFT JOIN reviews r ON r.property_id=p.id WHERE p.id=? GROUP BY p.id""",
                (property_id,),
            ).fetchone()
            coverage = 100 * counts[1] / counts[0] if counts[0] else None
    return RunResult(run_id, status, fetched, seen, new, coverage, error)
