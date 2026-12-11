from pathlib import Path

import pytest

from src.scraper.parser import ParseError, parse_page

FIXTURE = Path(__file__).parent / "fixtures/cards.html"


def test_cards_preserve_fields_and_do_not_count_json_copy() -> None:
    page = parse_page(FIXTURE.read_text(encoding="utf-8"))
    (review,) = page.reviews
    assert (review.source_review_id, review.rating, review.reviewed_on) == (
        "fixture-one",
        "8.5",
        "12 January 2025",
    )
    assert (review.liked_text, review.disliked_text) == (
        "Friendly staff and a clean kitchen.",
        "Thin walls.",
    )
    assert (review.reviewer_country, review.nights, review.room_type) == (
        "Australia",
        "2 nights",
        "Single room",
    )
    assert len(page.issues) == 1
    assert (page.displayed_total_reviews, page.displayed_score) == (1234, 8.1)


def test_json_fallback_preserves_unsplit_text() -> None:
    html = FIXTURE.read_text(encoding="utf-8").split("<script", 1)[1]
    (review,) = parse_page("<script" + html).reviews
    assert review.full_text == "Same review in a second format."
    assert (review.liked_text, review.disliked_text) == ("", "")


def test_open_review_list_keeps_cards_scoped_and_property_total_available() -> None:
    fixture = (FIXTURE.parent / "paginated_reviews.html").read_text(encoding="utf-8")
    html = fixture.replace("<dialog>", "<dialog open>") + (
        '<script type="application/ld+json">'
        '{"@type":"Hotel","aggregateRating":{"reviewCount":30,"ratingValue":7.3}}'
        "</script>"
    )
    page = parse_page(html)
    assert [review.source_review_id for review in page.reviews] == ["page-one"]
    assert page.displayed_total_reviews == 30


def test_legacy_selectors() -> None:
    html = """<li class="review_item"><time class="review_item_date" datetime="2025-01-01"></time>
    <b class="review_item_review_score">7,5</b><p class="review_neg">Loud.</p></li>"""
    (review,) = parse_page(html).reviews
    assert (review.rating, review.reviewed_on, review.disliked_text) == (
        "7.5",
        "2025-01-01",
        "Loud.",
    )


@pytest.mark.parametrize(
    "html",
    [
        "<html>Verify that you are human</html>",
        '<script type="application/ld+json">broken</script>',
        '<div data-testid="review-card"><time datetime="2024-01-01">Stay</time><span data-testid="review-score">9</span></div>',
        '<div class="review_item"><b class="review_item_date">12 January 2025</b><i class="review_item_review_score">11 out of 10</i></div>',
        '<script type="application/ld+json">{"@type":"Review","reviewRating":{"ratingValue":4,"bestRating":5},"datePublished":"2025-01-08"}</script>',
    ],
)
def test_unusable_page_raises(html: str) -> None:
    with pytest.raises(ParseError):
        parse_page(html)
