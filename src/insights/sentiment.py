"""Rating bands for overall review sentiment."""


def label_rating(rating: float, *, positive: float, neutral: float) -> str:
    """Apply the configured rating bands; topic directions remain independent."""
    if rating >= positive:
        return "positive"
    if rating < neutral:
        return "negative"
    # A middle score stays neutral even when the guest praises or criticizes a topic.
    return "neutral"
