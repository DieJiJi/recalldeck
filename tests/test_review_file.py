from __future__ import annotations

from recalldeck.models import Card, CardType, ReviewStatus
from recalldeck.review_file import parse_review_file, write_review_file


def test_review_file_roundtrip_approve_and_edit(tmp_path) -> None:
    cards = [
        Card(
            id=1,
            deck_id=10,
            card_type=CardType.QA,
            front="第一题\n换行",
            back="第一答",
            tags=["历史"],
            source_excerpt="原文一",
            status=ReviewStatus.DRAFT,
        ),
        Card(
            id=2,
            deck_id=10,
            card_type=CardType.TERM,
            front="第二题",
            back="第二答",
            tags=[],
            source_excerpt="原文二",
            status=ReviewStatus.DRAFT,
        ),
    ]
    md_path = tmp_path / "review.md"
    write_review_file(cards, md_path)

    text = md_path.read_text(encoding="utf-8")
    assert "第一题 换行" in text
    edited = text.replace(
        "## 卡片 1\n- [ ] 通过\n- [ ] 拒绝\n- 题型：qa\n- 正面：第一题 换行\n- 背面：第一答",
        "## 卡片 1\n- [x] 通过\n- [ ] 拒绝\n- 题型：qa\n- 正面：第一题（修订）\n- 背面：第一答（修订）",
    )
    md_path.write_text(edited, encoding="utf-8")

    decisions = parse_review_file(md_path)
    assert len(decisions) == 2
    assert decisions[0] == {
        "card_id": 1,
        "approved": True,
        "rejected": False,
        "front": "第一题（修订）",
        "back": "第一答（修订）",
    }
    assert decisions[1] == {
        "card_id": 2,
        "approved": False,
        "rejected": False,
        "front": "第二题",
        "back": "第二答",
    }
