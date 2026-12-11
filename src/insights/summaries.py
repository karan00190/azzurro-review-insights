"""Generate plain-language operational insights from measured topic counts."""


def negative_topic_sentence(topic: str, count: int, total: int, *, minimum: int) -> str:
    """Describe a topic's share of negative reviews, suppressing small percentages."""
    evidence = f"{count} of {total} negative reviews mentioned {topic.lower()}."
    if total < minimum:
        return evidence
    return f"{count / total:.0%} of negative reviews ({count} of {total}) mentioned {topic.lower()}."
