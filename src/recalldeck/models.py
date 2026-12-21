"""Core data models and enums for RecallDeck."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Home(str, Enum):
    """Where a deck is primarily reviewed."""

    SELF = "self"
    ANKI = "anki"


class CardType(str, Enum):
    """Supported flashcard types."""

    QA = "qa"
    CLOZE = "cloze"
    TERM = "term"


class ReviewStatus(str, Enum):
    """Human review gate status for a card."""

    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"


@dataclass
class Deck:
    id: int | None
    name: str
    description: str = ""
    home: Home = Home.SELF
    created_at: str = ""


@dataclass
class Source:
    id: int | None
    deck_id: int
    filename: str
    chapter: str = ""
    imported_at: str = ""


@dataclass
class Entry:
    id: int | None
    source_id: int
    chapter_path: str
    title: str
    body: str
    raw: str
    raw_hash: str


@dataclass
class Card:
    id: int | None
    deck_id: int
    card_type: CardType
    front: str
    back: str
    tags: list[str] = field(default_factory=list)
    source_id: int | None = None
    source_excerpt: str = ""
    source_hash: str = ""
    model: str = ""
    prompt_version: str = ""
    created_at: str = ""
    status: ReviewStatus = ReviewStatus.DRAFT
    fsrs_state: dict[str, Any] | None = None
    due_at: str | None = None


@dataclass
class ReviewRecord:
    id: int | None
    card_id: int
    rating: int
    reviewed_at: str
    state_before: dict[str, Any] | None = None
    state_after: dict[str, Any] | None = None
