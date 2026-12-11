"""Run a public collection or ingest locally saved review pages."""

import argparse
import json
import logging
import sqlite3
import sys
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path

from src.scraper.pipeline import CapturedPage, collection_settings, ingest
from src.storage.db import DEFAULT_DB, connect, initialize
from src.storage.repository import reclassify


def _saved(paths: list[Path]) -> Iterator[CapturedPage]:
    for path in paths:
        yield CapturedPage(path.read_text(encoding="utf-8"))


def _positive(value: str) -> int:
    count = int(value)
    if count < 1:
        raise argparse.ArgumentTypeError("page limit must be positive")
    return count


def main(argv: list[str] | None = None) -> int:
    """Print one structured run result per property and return a shell status."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    commands = parser.add_subparsers(dest="command", required=True)
    scrape = commands.add_parser("scrape")
    scrape.add_argument("--property", dest="slug")
    scrape.add_argument("--full", action="store_true")
    scrape.add_argument("--channel", choices=("msedge", "chrome"))
    scrape.add_argument("--page-limit", type=_positive)
    saved = commands.add_parser("import-html")
    saved.add_argument("--property", dest="slug", required=True)
    saved.add_argument("html", type=Path, nargs="+")
    rebuild = commands.add_parser(
        "reclassify", help="Refresh stored topic and sentiment labels"
    )
    rebuild.add_argument("--property", dest="slug")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        initialize(args.db)
        with connect(args.db) as db:
            properties = db.execute(
                "SELECT slug,url FROM properties WHERE (? IS NULL OR slug=?) ORDER BY id",
                (args.slug, args.slug),
            ).fetchall()
        if not properties:
            parser.error(f"unknown property: {args.slug}")
        if args.command == "reclassify":
            _, positive, neutral = collection_settings()
            with connect(args.db) as db:
                db.execute("BEGIN IMMEDIATE")
                count = reclassify(db, args.slug, positive=positive, neutral=neutral)
            print(json.dumps({"property": args.slug, "reviews_reclassified": count}))
            return 0
        exit_code = 0
        for row in properties:
            slug = row["slug"]
            if args.command == "scrape":
                from src.scraper.client import collect

                pages = collect(
                    row["url"], channel=args.channel, page_limit=args.page_limit
                )
            else:
                pages = _saved(args.html)
            try:
                result = ingest(args.db, slug, pages, full=getattr(args, "full", True))
            finally:
                pages.close()
            print(json.dumps({"property": slug, **asdict(result)}))
            if result.status != "ok":
                exit_code = 1
        return exit_code
    except (ImportError, OSError, sqlite3.Error, TypeError, ValueError) as exc:
        print(f"Collection could not start or finish: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
