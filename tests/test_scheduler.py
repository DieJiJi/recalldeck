from __future__ import annotations

from datetime import datetime, timezone

import pytest

from recalldeck import scheduler


def test_rating_validation() -> None:
    state = scheduler.new_state()
    for bad in (0, 5, -1, "3", True):
        with pytest.raises(ValueError):
            scheduler.review(state, bad)  # type: ignore[arg-type]


def test_good_review_moves_due_forward() -> None:
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    state = scheduler.new_state()
    new_state, log = scheduler.review(state, 3, when=now)

    assert isinstance(new_state, dict)
    assert isinstance(log, dict)
    assert new_state != state

    due_str = scheduler.due_of(new_state)
    assert due_str is not None
    due_dt = datetime.fromisoformat(due_str.replace("Z", "+00:00"))
    assert due_dt > now
