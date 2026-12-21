"""FSRS v6 scheduling wrapper for RecallDeck."""

from __future__ import annotations

import inspect
from datetime import datetime, timezone
from typing import Any

from fsrs import Card as FsrsCard, Rating, Scheduler

_VALID_RATINGS = {1, 2, 3, 4}


def new_state() -> dict[str, Any]:
    """Create a fresh FSRS card state dictionary."""
    return FsrsCard().to_dict()


def review(
    state: dict[str, Any] | None,
    rating: int,
    when: datetime | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply a review rating (1..4) and return ``(new_state, log_dict)``."""
    if isinstance(rating, bool) or not isinstance(rating, int) or rating not in _VALID_RATINGS:
        raise ValueError(f"rating must be an integer in 1..4, got {rating!r}")

    sched = Scheduler(enable_fuzzing=False)
    card = FsrsCard.from_dict(state) if state else FsrsCard()
    review_rating = Rating(rating)

    review_dt = when
    if review_dt is not None and review_dt.tzinfo is None:
        review_dt = review_dt.replace(tzinfo=timezone.utc)

    sig = inspect.signature(sched.review_card)
    if review_dt is not None and "review_datetime" in sig.parameters:
        new_card, review_log = sched.review_card(
            card,
            review_rating,
            review_datetime=review_dt,
        )
    else:
        new_card, review_log = sched.review_card(card, review_rating)

    new_state_dict = new_card.to_dict()
    if hasattr(review_log, "to_dict"):
        log_dict = review_log.to_dict()
    else:
        log_dict = dict(vars(review_log))
    return new_state_dict, log_dict


def due_of(state: dict[str, Any] | None) -> str | None:
    """Extract the ISO-8601 due timestamp from a state dictionary."""
    if not state:
        return None
    due = state.get("due")
    if due is None:
        return None
    if isinstance(due, datetime):
        if due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        return due.isoformat()
    return str(due)
