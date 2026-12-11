"""Explainable, field-aware classification with editable English topic rules."""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml

Polarity = Literal["pos", "neg"]
DEFAULT_RULES = Path(__file__).resolve().parents[2] / "config/topics.yaml"
NEGATION = re.compile(
    r"\b(?:no|not|never|without|hardly|isn'?t|wasn'?t|weren'?t|aren'?t)\s+"
    r"(?:(?:very|much|any|at all|particularly|really|that)\s+){0,2}$"
)


@dataclass(frozen=True)
class TopicMatch:
    """One unique topic and direction, with the review excerpts that matched."""

    topic: str
    polarity: Polarity
    matched_terms: tuple[str, ...]


@dataclass(frozen=True)
class Rule:
    topic: str
    pattern: re.Pattern[str]
    directions: dict[str, str]


def _normalize(text: str) -> str:
    return " ".join(
        unicodedata.normalize("NFKC", text).lower().replace("’", "'").split()
    )


@lru_cache(maxsize=8)
def load_rules(path: Path = DEFAULT_RULES) -> tuple[Rule, ...]:
    """Validate the YAML lexicon and compile longest phrases first per topic."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data:
        raise ValueError("Topic configuration must be a non-empty mapping")
    rules = []
    for topic, groups in data.items():
        if (
            not isinstance(topic, str)
            or not topic.strip()
            or not isinstance(groups, dict)
            or set(groups) != {"pos", "neg", "context"}
        ):
            raise ValueError(f"Invalid topic configuration for {topic!r}")
        directions: dict[str, str] = {}
        for direction, terms in groups.items():
            if not isinstance(terms, list):
                raise TypeError(f"{topic}/{direction} must contain a list of terms")
            for raw in terms:
                if (
                    not isinstance(raw, str)
                    or not (term := _normalize(raw))
                    or term in directions
                ):
                    raise ValueError(f"Empty, non-text or repeated term in {topic}")
                directions[term] = direction
        if not directions:
            raise ValueError(f"No terms for {topic}")
        alternatives = "|".join(
            re.escape(t) for t in sorted(directions, key=len, reverse=True)
        )
        rules.append(
            Rule(topic, re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)"), directions)
        )
    return tuple(rules)


def classify(
    liked_text: str,
    disliked_text: str,
    *,
    full_text: str = "",
    rules_path: Path = DEFAULT_RULES,
) -> list[TopicMatch]:
    """Group unique mentions by topic and polarity without double-counting a field.

    Explicit praise or criticism keeps its direction even inside a mixed comment.
    Neutral terms inherit the split field. Negation can reverse explicit terms.
    """
    hits: dict[tuple[str, Polarity], set[str]] = defaultdict(set)
    fields: list[tuple[str, Polarity | None]] = [
        (liked_text, "pos"),
        (disliked_text, "neg"),
    ]
    if not (liked_text.strip() or disliked_text.strip()):
        fields.append((full_text, None))
    rules = load_rules(rules_path)
    for text, field_direction in fields:
        for segment in re.split(r"[.!?;,\n]+", text):
            sentence = _normalize(segment)
            for rule in rules:
                for match in rule.pattern.finditer(sentence):
                    term = match.group()
                    intrinsic = rule.directions[term]
                    direction = field_direction
                    if intrinsic in ("pos", "neg"):
                        direction = "pos" if intrinsic == "pos" else "neg"
                        negation = NEGATION.search(sentence[: match.start()])
                        if negation:
                            direction = "neg" if direction == "pos" else "pos"
                            term = negation.group() + term
                    if direction is not None:
                        hits[rule.topic, direction].add(term)
    return [
        TopicMatch(topic, polarity, tuple(sorted(terms)))
        for (topic, polarity), terms in sorted(hits.items())
    ]
