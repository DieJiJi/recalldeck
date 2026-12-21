from __future__ import annotations

from datetime import datetime, timedelta, timezone

from recalldeck.models import Card, CardType, Home, ReviewStatus
from recalldeck.storage import Store


def test_deck_create_dedupe(tmp_path) -> None:
    with Store(tmp_path / "test.db") as store:
        d1 = store.create_deck("vocabulary", description="desc", home=Home.SELF)
        d2 = store.create_deck("vocabulary", description="other", home=Home.ANKI)
        assert d1.id == d2.id
        assert d1.home == Home.SELF
        assert len(store.list_decks()) == 1
        assert store.get_deck("不存在") is None


def test_entry_dedupe(tmp_path) -> None:
    with Store(tmp_path / "test.db") as store:
        deck = store.create_deck("史纲")
        assert deck.id is not None
        source = store.add_source(deck.id, "notes.md", chapter="第一章")
        assert source.id is not None

        e1 = store.add_entry(source.id, "第一章", "标题", "正文", "1. **标题**\n正文")
        e2 = store.add_entry(source.id, "第一章", "标题", "正文", "1. **标题**\n正文")
        assert e1.id == e2.id
        assert e1.raw_hash == e2.raw_hash
        assert len(store.list_entries(deck.id)) == 1


def test_card_dedupe_and_draft_default(tmp_path) -> None:
    with Store(tmp_path / "test.db") as store:
        deck = store.create_deck("史纲")
        assert deck.id is not None
        card = Card(
            id=None,
            deck_id=deck.id,
            card_type=CardType.QA,
            front="鸦片战争哪一年爆发？",
            back="1840年",
            source_excerpt="1840 鸦片战争",
            source_hash="abc123",
            status=ReviewStatus.APPROVED,  # Store must force DRAFT on insert
        )
        c1, created1 = store.add_card(card)
        c2, created2 = store.add_card(
            Card(
                id=None,
                deck_id=deck.id,
                card_type=CardType.QA,
                front="  鸦片战争哪一年爆发？  ",
                back="1840年（另一种写法）",
                source_hash="abc123",
            )
        )
        assert created1 is True
        assert created2 is False
        assert c1.id == c2.id
        assert c1.status == ReviewStatus.DRAFT
        assert c1.fsrs_state is not None
        assert c1.due_at is None  # draft cards do not occupy the due queue


def test_due_cards_only_approved_and_record_review_updates_stats(tmp_path) -> None:
    with Store(tmp_path / "test.db") as store:
        deck = store.create_deck("史纲")
        assert deck.id is not None

        past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()

        c_draft, _ = store.add_card(
            Card(
                id=None,
                deck_id=deck.id,
                card_type=CardType.QA,
                front="草稿问题",
                back="草稿答案",
                source_hash="h1",
                due_at=past,
            )
        )
        c_approved, _ = store.add_card(
            Card(
                id=None,
                deck_id=deck.id,
                card_type=CardType.QA,
                front="已批准问题",
                back="已批准答案",
                source_hash="h2",
                due_at=past,
            )
        )
        assert c_draft.id is not None
        assert c_approved.id is not None
        store.set_card_status(c_approved.id, ReviewStatus.APPROVED)

        due = store.due_cards(deck.id, datetime.now(timezone.utc).isoformat())
        assert [c.id for c in due] == [c_approved.id]

        before_state = c_approved.fsrs_state
        after_state = {"due": future, "state": 2}
        rec = store.record_review(
            card_id=c_approved.id,
            rating=3,
            state_before=before_state,
            state_after=after_state,
        )
        assert rec.id is not None
        assert rec.rating == 3

        updated = store.get_card(c_approved.id)
        assert updated is not None
        assert updated.due_at == future

        due_after = store.due_cards(deck.id, datetime.now(timezone.utc).isoformat())
        assert due_after == []

        st = store.stats(deck_id=deck.id)
        assert st["decks"] == 1
        assert st["cards_total"] == 2
        assert st["cards_by_status"]["draft"] == 1
        assert st["cards_by_status"]["approved"] == 1
        assert st["reviews_total"] == 1
        assert st["reviews_by_rating"][3] == 1
        assert st["due_now"] == 0
