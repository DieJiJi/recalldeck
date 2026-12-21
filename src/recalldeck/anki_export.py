"""Anki .apkg exporter built on genanki."""

from __future__ import annotations

import hashlib
import html
from collections.abc import Sequence
from pathlib import Path

import genanki

from .models import Card, Deck

MODEL_ID = 1607392319


def _deck_id_for_name(name: str) -> int:
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 10**9 + 10**9


def _escape_field(text: str) -> str:
    return html.escape(text).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def _build_model() -> genanki.Model:
    return genanki.Model(
        MODEL_ID,
        "RecallDeck Basic",
        fields=[
            {"name": "Front"},
            {"name": "Back"},
            {"name": "Source"},
        ],
        templates=[
            {
                "name": "Card 1",
                "qfmt": "{{Front}}",
                "afmt": "{{FrontSide}}<hr>{{Back}}<br><small>{{Source}}</small>",
            }
        ],
    )


def export_apkg(deck: Deck, cards: Sequence[Card], out_path: str | Path) -> Path:
    """Export the given cards into an Anki ``.apkg`` package file."""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    model = _build_model()
    anki_deck = genanki.Deck(_deck_id_for_name(deck.name), deck.name)

    for card in cards:
        note = genanki.Note(
            model=model,
            fields=[
                _escape_field(card.front),
                _escape_field(card.back),
                _escape_field(card.source_excerpt),
            ],
            tags=[str(tag) for tag in card.tags],
        )
        anki_deck.add_note(note)

    genanki.Package(anki_deck).write_to_file(str(target))
    return target
