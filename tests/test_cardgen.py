from __future__ import annotations

import json

import pytest

from recalldeck import cardgen
from recalldeck.models import Entry


def _make_entry() -> Entry:
    raw = "1. **1840 鸦片战争 → 1842《南京条约》**\n   核心：中国开始沦为半殖民地半封建社会。"
    return Entry(
        id=1,
        source_id=7,
        chapter_path="English Vocabulary > 骨架核心",
        title="1840 鸦片战争 → 1842《南京条约》",
        body="核心：中国开始沦为半殖民地半封建社会。",
        raw=raw,
        raw_hash="hash_opium",
    )


def test_parse_cards_json_tolerant_fences() -> None:
    raw = (
        "好的，下面是结果：\n"
        "```json\n"
        + json.dumps(
            [
                {
                    "entry_index": 0,
                    "card_type": "qa",
                    "front": "鸦片战争的影响？",
                    "back": "中国开始沦为半殖民地半封建社会。",
                    "source_excerpt": "核心：中国开始沦为半殖民地半封建社会。",
                    "tags": ["vocabulary"],
                }
            ],
            ensure_ascii=False,
        )
        + "\n```\n说明结束。"
    )
    cards = cardgen.parse_cards_json(raw)
    assert len(cards) == 1
    assert cards[0]["front"] == "鸦片战争的影响？"


def test_parse_cards_json_invalid_raises() -> None:
    with pytest.raises(ValueError):
        cardgen.parse_cards_json("not json at all")


def test_validate_rejects_excerpt_not_in_raw() -> None:
    entry = _make_entry()
    bad_card = {
        "entry_index": 0,
        "card_type": "qa",
        "front": "问题",
        "back": "答案",
        "source_excerpt": "这段文字并不在原文中",
        "tags": [],
    }
    ok, errors = cardgen.validate_cards([bad_card], [entry])
    assert ok == []
    assert len(errors) == 1
    assert "source_excerpt" in errors[0]


def test_generate_with_fake_llm_attaches_source() -> None:
    entry = _make_entry()

    def fake_llm(prompt: str):
        assert "1840 鸦片战争" in prompt
        payload = [
            {
                "entry_index": 0,
                "card_type": "qa",
                "front": "1840年鸦片战争后签订了什么条约？",
                "back": "《南京条约》（中国开始沦为半殖民地半封建社会）。",
                "source_excerpt": "1840 鸦片战争 → 1842《南京条约》",
                "tags": ["vocabulary", "条约"],
            }
        ]
        return json.dumps(payload, ensure_ascii=False), {"total_tokens": 123}

    cards, errors, usage = cardgen.generate_cards([entry], fake_llm)
    assert errors == []
    assert usage == {"total_tokens": 123}
    assert len(cards) == 1
    assert cards[0]["source_id"] == 7
    assert cards[0]["source_hash"] == "hash_opium"
    assert cards[0]["prompt_version"] == cardgen.PROMPT_VERSION
