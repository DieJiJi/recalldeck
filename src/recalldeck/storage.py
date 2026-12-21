"""SQLite persistence layer for RecallDeck."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import scheduler
from .models import Card, CardType, Deck, Entry, Home, ReviewRecord, ReviewStatus, Source


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _json_dumps(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def _json_loads(raw: str | None, default: Any = None) -> Any:
    if raw is None or raw == "":
        return default
    return json.loads(raw)


class Store:
    """SQLite-backed store for decks, sources, entries, cards, and review logs."""

    def __init__(self, db_path: str | Path = "recalldeck.db") -> None:
        self.db_path = str(db_path)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS decks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                description TEXT NOT NULL DEFAULT '',
                home TEXT NOT NULL DEFAULT 'self',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                deck_id INTEGER NOT NULL,
                filename TEXT NOT NULL,
                chapter TEXT NOT NULL DEFAULT '',
                imported_at TEXT NOT NULL,
                FOREIGN KEY (deck_id) REFERENCES decks(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL,
                chapter_path TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL,
                body TEXT NOT NULL DEFAULT '',
                raw TEXT NOT NULL,
                raw_hash TEXT NOT NULL,
                UNIQUE (source_id, raw_hash),
                FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS cards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                deck_id INTEGER NOT NULL,
                card_type TEXT NOT NULL,
                front TEXT NOT NULL,
                back TEXT NOT NULL,
                tags TEXT NOT NULL DEFAULT '[]',
                source_id INTEGER,
                source_excerpt TEXT NOT NULL DEFAULT '',
                source_hash TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                prompt_version TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft',
                fsrs_state TEXT,
                due_at TEXT,
                UNIQUE (deck_id, front, source_hash),
                FOREIGN KEY (deck_id) REFERENCES decks(id) ON DELETE CASCADE,
                FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS review_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                card_id INTEGER NOT NULL,
                rating INTEGER NOT NULL,
                reviewed_at TEXT NOT NULL,
                state_before TEXT,
                state_after TEXT,
                FOREIGN KEY (card_id) REFERENCES cards(id) ON DELETE CASCADE
            );
            """
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # -- Row mappers -----------------------------------------------------

    @staticmethod
    def _row_to_deck(row: sqlite3.Row) -> Deck:
        return Deck(
            id=int(row["id"]),
            name=row["name"],
            description=row["description"],
            home=Home(row["home"]),
            created_at=row["created_at"],
        )

    @staticmethod
    def _row_to_source(row: sqlite3.Row) -> Source:
        return Source(
            id=int(row["id"]),
            deck_id=int(row["deck_id"]),
            filename=row["filename"],
            chapter=row["chapter"],
            imported_at=row["imported_at"],
        )

    @staticmethod
    def _row_to_entry(row: sqlite3.Row) -> Entry:
        return Entry(
            id=int(row["id"]),
            source_id=int(row["source_id"]),
            chapter_path=row["chapter_path"],
            title=row["title"],
            body=row["body"],
            raw=row["raw"],
            raw_hash=row["raw_hash"],
        )

    @staticmethod
    def _row_to_card(row: sqlite3.Row) -> Card:
        return Card(
            id=int(row["id"]),
            deck_id=int(row["deck_id"]),
            card_type=CardType(row["card_type"]),
            front=row["front"],
            back=row["back"],
            tags=_json_loads(row["tags"], default=[]),
            source_id=int(row["source_id"]) if row["source_id"] is not None else None,
            source_excerpt=row["source_excerpt"],
            source_hash=row["source_hash"],
            model=row["model"],
            prompt_version=row["prompt_version"],
            created_at=row["created_at"],
            status=ReviewStatus(row["status"]),
            fsrs_state=_json_loads(row["fsrs_state"], default=None),
            due_at=row["due_at"],
        )

    # -- Decks -----------------------------------------------------------

    def create_deck(
        self,
        name: str,
        description: str = "",
        home: Home = Home.SELF,
    ) -> Deck:
        existing = self.get_deck(name)
        if existing is not None:
            return existing
        home_enum = home if isinstance(home, Home) else Home(home)
        now = utc_now_iso()
        cur = self.conn.execute(
            """
            INSERT INTO decks (name, description, home, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (name, description, home_enum.value, now),
        )
        self.conn.commit()
        return Deck(
            id=int(cur.lastrowid),
            name=name,
            description=description,
            home=home_enum,
            created_at=now,
        )

    def get_deck(self, name: str) -> Deck | None:
        row = self.conn.execute(
            "SELECT * FROM decks WHERE name = ?",
            (name,),
        ).fetchone()
        return self._row_to_deck(row) if row is not None else None

    def list_decks(self) -> list[Deck]:
        rows = self.conn.execute("SELECT * FROM decks ORDER BY id ASC").fetchall()
        return [self._row_to_deck(r) for r in rows]

    # -- Sources & Entries -----------------------------------------------

    def add_source(self, deck_id: int, filename: str, chapter: str = "") -> Source:
        now = utc_now_iso()
        cur = self.conn.execute(
            """
            INSERT INTO sources (deck_id, filename, chapter, imported_at)
            VALUES (?, ?, ?, ?)
            """,
            (deck_id, filename, chapter, now),
        )
        self.conn.commit()
        return Source(
            id=int(cur.lastrowid),
            deck_id=deck_id,
            filename=filename,
            chapter=chapter,
            imported_at=now,
        )

    def add_entry(
        self,
        source_id: int,
        chapter_path: str,
        title: str,
        body: str,
        raw: str,
    ) -> Entry:
        raw_hash = _sha256_hex(raw)
        # Dedupe across the whole deck, not just this source: re-importing
        # the same file creates a new source row and must not duplicate
        # entries (and therefore cards) already in the deck.
        existing = self.conn.execute(
            """
            SELECT e.* FROM entries e
            JOIN sources s ON s.id = e.source_id
            WHERE e.raw_hash = ?
              AND s.deck_id = (SELECT deck_id FROM sources WHERE id = ?)
            """,
            (raw_hash, source_id),
        ).fetchone()
        if existing is not None:
            return self._row_to_entry(existing)
        cur = self.conn.execute(
            """
            INSERT INTO entries (source_id, chapter_path, title, body, raw, raw_hash)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (source_id, chapter_path, title, body, raw, raw_hash),
        )
        self.conn.commit()
        return Entry(
            id=int(cur.lastrowid),
            source_id=source_id,
            chapter_path=chapter_path,
            title=title,
            body=body,
            raw=raw,
            raw_hash=raw_hash,
        )

    def list_entries(self, deck_id: int) -> list[Entry]:
        rows = self.conn.execute(
            """
            SELECT e.*
            FROM entries e
            INNER JOIN sources s ON s.id = e.source_id
            WHERE s.deck_id = ?
            ORDER BY e.id ASC
            """,
            (deck_id,),
        ).fetchall()
        return [self._row_to_entry(r) for r in rows]

    # -- Cards -----------------------------------------------------------

    def add_card(self, card: Card) -> tuple[Card, bool]:
        front_key = card.front.strip()
        source_hash = card.source_hash or ""
        existing = self.conn.execute(
            """
            SELECT * FROM cards
            WHERE deck_id = ? AND TRIM(front) = ? AND source_hash = ?
            """,
            (card.deck_id, front_key, source_hash),
        ).fetchone()
        if existing is not None:
            return self._row_to_card(existing), False

        card_type = card.card_type if isinstance(card.card_type, CardType) else CardType(card.card_type)
        status = ReviewStatus.DRAFT
        fsrs_state = card.fsrs_state if card.fsrs_state is not None else scheduler.new_state()
        # Draft cards must not occupy the due queue; due_at activates on approval.
        due_at = card.due_at
        created_at = card.created_at or utc_now_iso()

        cur = self.conn.execute(
            """
            INSERT INTO cards (
                deck_id, card_type, front, back, tags,
                source_id, source_excerpt, source_hash, model, prompt_version,
                created_at, status, fsrs_state, due_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                card.deck_id,
                card_type.value,
                front_key,
                card.back,
                _json_dumps(list(card.tags)),
                card.source_id,
                card.source_excerpt,
                source_hash,
                card.model,
                card.prompt_version,
                created_at,
                status.value,
                _json_dumps(fsrs_state),
                due_at,
            ),
        )
        self.conn.commit()
        created = Card(
            id=int(cur.lastrowid),
            deck_id=card.deck_id,
            card_type=card_type,
            front=front_key,
            back=card.back,
            tags=list(card.tags),
            source_id=card.source_id,
            source_excerpt=card.source_excerpt,
            source_hash=source_hash,
            model=card.model,
            prompt_version=card.prompt_version,
            created_at=created_at,
            status=status,
            fsrs_state=fsrs_state,
            due_at=due_at,
        )
        return created, True

    def get_card(self, card_id: int) -> Card | None:
        row = self.conn.execute(
            "SELECT * FROM cards WHERE id = ?",
            (card_id,),
        ).fetchone()
        return self._row_to_card(row) if row is not None else None

    def list_cards(
        self,
        deck_id: int,
        status: ReviewStatus | str | None = None,
    ) -> list[Card]:
        if status is None:
            rows = self.conn.execute(
                "SELECT * FROM cards WHERE deck_id = ? ORDER BY id ASC",
                (deck_id,),
            ).fetchall()
        else:
            status_val = status.value if isinstance(status, ReviewStatus) else ReviewStatus(status).value
            rows = self.conn.execute(
                "SELECT * FROM cards WHERE deck_id = ? AND status = ? ORDER BY id ASC",
                (deck_id, status_val),
            ).fetchall()
        return [self._row_to_card(r) for r in rows]

    def set_card_status(self, card_id: int, status: ReviewStatus | str) -> None:
        status_val = status.value if isinstance(status, ReviewStatus) else ReviewStatus(status).value
        if status_val == ReviewStatus.APPROVED.value:
            # Activate scheduling on approval: a card that sat in draft for
            # days becomes due now, not in the past (no queue jumping).
            self.conn.execute(
                "UPDATE cards SET status = ?, due_at = COALESCE(due_at, ?) WHERE id = ?",
                (status_val, utc_now_iso(), card_id),
            )
        else:
            self.conn.execute(
                "UPDATE cards SET status = ? WHERE id = ?",
                (status_val, card_id),
            )
        self.conn.commit()

    def update_card_text(self, card_id: int, front: str, back: str) -> None:
        self.conn.execute(
            "UPDATE cards SET front = ?, back = ? WHERE id = ?",
            (front.strip(), back, card_id),
        )
        self.conn.commit()

    def due_cards(
        self,
        deck_id: int,
        now_iso: str,
        limit: int = 50,
    ) -> list[Card]:
        rows = self.conn.execute(
            """
            SELECT * FROM cards
            WHERE deck_id = ?
              AND status = ?
              AND (due_at IS NULL OR due_at <= ?)
            ORDER BY CASE WHEN due_at IS NULL THEN 0 ELSE 1 END ASC, due_at ASC, id ASC
            LIMIT ?
            """,
            (deck_id, ReviewStatus.APPROVED.value, now_iso, limit),
        ).fetchall()
        return [self._row_to_card(r) for r in rows]

    # -- Reviews & Stats -------------------------------------------------

    def record_review(
        self,
        card_id: int,
        rating: int,
        state_before: dict[str, Any] | None,
        state_after: dict[str, Any] | None,
        reviewed_at: str | None = None,
    ) -> ReviewRecord:
        when = reviewed_at or utc_now_iso()
        due_at = scheduler.due_of(state_after) if state_after is not None else None
        self.conn.execute(
            """
            UPDATE cards SET fsrs_state = ?, due_at = ? WHERE id = ?
            """,
            (_json_dumps(state_after), due_at, card_id),
        )
        cur = self.conn.execute(
            """
            INSERT INTO review_logs (card_id, rating, reviewed_at, state_before, state_after)
            VALUES (?, ?, ?, ?, ?)
            """,
            (card_id, int(rating), when, _json_dumps(state_before), _json_dumps(state_after)),
        )
        self.conn.commit()
        return ReviewRecord(
            id=int(cur.lastrowid),
            card_id=card_id,
            rating=int(rating),
            reviewed_at=when,
            state_before=state_before,
            state_after=state_after,
        )

    def stats(self, deck_id: int | None = None) -> dict[str, Any]:
        now = utc_now_iso()
        if deck_id is None:
            decks_count = self.conn.execute("SELECT COUNT(*) FROM decks").fetchone()[0]
            cards_total = self.conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
            status_rows = self.conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM cards GROUP BY status"
            ).fetchall()
            reviews_total = self.conn.execute("SELECT COUNT(*) FROM review_logs").fetchone()[0]
            rating_rows = self.conn.execute(
                "SELECT rating, COUNT(*) AS cnt FROM review_logs GROUP BY rating"
            ).fetchall()
            due_now = self.conn.execute(
                """
                SELECT COUNT(*) FROM cards
                WHERE status = ? AND (due_at IS NULL OR due_at <= ?)
                """,
                (ReviewStatus.APPROVED.value, now),
            ).fetchone()[0]
        else:
            decks_count = self.conn.execute(
                "SELECT COUNT(*) FROM decks WHERE id = ?",
                (deck_id,),
            ).fetchone()[0]
            cards_total = self.conn.execute(
                "SELECT COUNT(*) FROM cards WHERE deck_id = ?",
                (deck_id,),
            ).fetchone()[0]
            status_rows = self.conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM cards WHERE deck_id = ? GROUP BY status",
                (deck_id,),
            ).fetchall()
            reviews_total = self.conn.execute(
                """
                SELECT COUNT(*) FROM review_logs r
                INNER JOIN cards c ON c.id = r.card_id
                WHERE c.deck_id = ?
                """,
                (deck_id,),
            ).fetchone()[0]
            rating_rows = self.conn.execute(
                """
                SELECT r.rating, COUNT(*) AS cnt
                FROM review_logs r
                INNER JOIN cards c ON c.id = r.card_id
                WHERE c.deck_id = ?
                GROUP BY r.rating
                """,
                (deck_id,),
            ).fetchall()
            due_now = self.conn.execute(
                """
                SELECT COUNT(*) FROM cards
                WHERE deck_id = ? AND status = ? AND (due_at IS NULL OR due_at <= ?)
                """,
                (deck_id, ReviewStatus.APPROVED.value, now),
            ).fetchone()[0]

        cards_by_status = {row["status"]: int(row["cnt"]) for row in status_rows}
        reviews_by_rating = {int(row["rating"]): int(row["cnt"]) for row in rating_rows}

        return {
            "decks": int(decks_count),
            "cards_total": int(cards_total),
            "cards_by_status": cards_by_status,
            "reviews_total": int(reviews_total),
            "reviews_by_rating": reviews_by_rating,
            "due_now": int(due_now),
        }
