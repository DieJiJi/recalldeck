from __future__ import annotations

from recalldeck.anki_export import export_apkg
from recalldeck.models import Card, CardType, Deck, Home, ReviewStatus


def test_anki_export_writes_zip_apkg(tmp_path) -> None:
    deck = Deck(id=1, name="English Vocabulary", description="测试牌组", home=Home.ANKI)
    cards = [
        Card(
            id=1,
            deck_id=1,
            card_type=CardType.QA,
            front="问题 <1>\n第二行",
            back="答案 & 关键点",
            tags=["history", "exam"],
            source_excerpt="原文 <出处>",
            status=ReviewStatus.APPROVED,
        )
    ]
    out_file = tmp_path / "out.apkg"
    result = export_apkg(deck, cards, out_file)

    assert result == out_file
    assert out_file.is_file()
    data = out_file.read_bytes()
    assert data.startswith(b"PK")
