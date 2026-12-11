"""Measure per-topic precision and recall against a labeled CSV."""

import argparse
import csv
from collections import Counter
from pathlib import Path

from src.insights.classifier import classify, load_rules
from src.storage.db import ROOT

DEFAULT_SAMPLE = ROOT / "tests/fixtures/synthetic_topic_labels.csv"
COLUMNS = {"liked_text", "disliked_text", "full_text", "expected"}


def evaluate(path: Path) -> tuple[int, list[tuple[str, int, int, int]]]:
    """Return review count and per-topic true positives, false positives and misses."""
    known = {rule.topic for rule in load_rules()}
    true: Counter[str] = Counter()
    extra: Counter[str] = Counter()
    missing: Counter[str] = Counter()
    count = 0
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not COLUMNS.issubset(reader.fieldnames or ()):
            raise ValueError(
                "CSV needs liked_text, disliked_text, full_text and expected columns"
            )
        for row in reader:
            if None in row or any(row[column] is None for column in COLUMNS):
                raise ValueError(
                    f"CSV row {reader.line_num} has an incorrect number of fields"
                )
            expected = set()
            for label in row["expected"].split("|"):
                if not label.strip():
                    continue
                name, _, direction = label.strip().rpartition(":")
                if name not in known or direction not in {"pos", "neg"}:
                    raise ValueError(
                        f"Invalid topic label at CSV row {reader.line_num}: {label}"
                    )
                expected.add((name, direction))
            predicted = {
                (item.topic, item.polarity)
                for item in classify(
                    row["liked_text"], row["disliked_text"], full_text=row["full_text"]
                )
            }
            true.update(name for name, _ in predicted & expected)
            extra.update(name for name, _ in predicted - expected)
            missing.update(name for name, _ in expected - predicted)
            count += 1
    if count == 0:
        raise ValueError("The labeled CSV is empty")
    return count, [
        (topic, true[topic], extra[topic], missing[topic]) for topic in sorted(known)
    ]


def _ratio(numerator: int, denominator: int) -> str:
    return f"{numerator / denominator:.0%}" if denominator else "n/a"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", nargs="?", type=Path, default=DEFAULT_SAMPLE)
    args = parser.parse_args()
    try:
        count, metrics = evaluate(args.sample)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"{count} labeled examples from {args.sample.name}")
    print("| Topic | Expected mentions | Precision | Recall |")
    print("| --- | ---: | ---: | ---: |")
    for topic, correct, extra, missed in metrics:
        print(
            f"| {topic} | {correct + missed} | {_ratio(correct, correct + extra)} | {_ratio(correct, correct + missed)} |"
        )
