import csv
from pathlib import Path

import pytest

from scripts.evaluate_topics import evaluate
from src.insights.classifier import classify, load_rules


def test_both_polarities_and_unique_terms() -> None:
    matches = classify("Spotless! Spotless.", "Stained and dirty.")
    assert [(m.topic, m.polarity, m.matched_terms) for m in matches] == [
        ("Cleanliness", "neg", ("dirty", "stained")),
        ("Cleanliness", "pos", ("spotless",)),
    ]


@pytest.mark.parametrize(
    ("text", "topic", "direction"),
    [
        ("Not very clean", "Cleanliness", "neg"),
        ("No noise", "Noise", "pos"),
        ("Wasn’t quiet", "Noise", "neg"),
        ("Affordable", "Value for money", "pos"),
    ],
)
def test_unsplit_and_negation(text: str, topic: str, direction: str) -> None:
    (hit,) = classify("", "", full_text=text)
    assert (hit.topic, hit.polarity) == (topic, direction)


def test_neutral_terms_inherit_field_and_respect_boundaries() -> None:
    assert not classify("staffing uplift", "", full_text="dirty")
    assert not classify("", "", full_text="The front desk")
    assert {(m.topic, m.polarity) for m in classify("front desk", "lift")} == {
        ("Staff behaviour", "pos"),
        ("Facilities", "neg"),
    }


@pytest.mark.parametrize(
    ("liked", "disliked", "expected"),
    [
        (
            "Clean room, but noisy near the road",
            "",
            {("Cleanliness", "pos"), ("Noise", "neg")},
        ),
        (
            "",
            "Friendly staff, but the lift was broken",
            {("Staff behaviour", "pos"), ("Facilities", "neg")},
        ),
        ("The walls weren't that quiet", "", {("Noise", "neg")}),
        (
            "Well located",
            "Overpriced",
            {("Location", "pos"), ("Value for money", "neg")},
        ),
        (
            "Smooth arrival",
            "The room felt damp",
            {("Check-in experience", "pos"), ("Room condition", "neg")},
        ),
    ],
)
def test_mixed_review_directions(
    liked: str, disliked: str, expected: set[tuple[str, str]]
) -> None:
    assert {(hit.topic, hit.polarity) for hit in classify(liked, disliked)} == expected


def test_invalid_lexicon_fails_clearly(tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text("Noise: {pos: [], neg: [loud, loud], context: []}")
    with pytest.raises(ValueError, match="repeated term"):
        load_rules(path)


def test_evaluation_counts_opposite_polarities_as_false_positive_and_miss(
    tmp_path: Path,
) -> None:
    sample = tmp_path / "labels.csv"
    with sample.open("w", encoding="utf-8", newline="") as stream:
        csv.writer(stream).writerows(
            [
                ("liked_text", "disliked_text", "full_text", "expected"),
                ("Spotless", "", "", "Cleanliness:neg"),
                ("", "Dirty", "", "Cleanliness:neg"),
            ]
        )
    count, scores = evaluate(sample)
    assert count == 2
    assert ("Cleanliness", 1, 1, 1) in scores
