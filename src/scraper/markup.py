"""Shared selectors for detecting the current public review list."""

REVIEW_CARD = "[data-testid=review-card], .review_item"
REVIEW_LIST = (
    "dialog[open], [role=dialog][aria-modal=true]:not([aria-hidden=true]), "
    "[data-testid=review-list]:not([hidden]):not([aria-hidden=true])"
)
