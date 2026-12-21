"""Command-line interface for RecallDeck."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from . import anki_export, cardgen, markdown_import, review_file, scheduler
from .models import Card, CardType, Home, ReviewStatus
from .storage import Store


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="recalldeck",
        description="RecallDeck: local-first spaced repetition deck builder.",
    )
    parser.add_argument(
        "--db",
        default="recalldeck.db",
        help="Path to SQLite database file (default: recalldeck.db).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # import
    p_import = sub.add_parser("import", help="Import Markdown notes into a deck.")
    p_import.add_argument("file", help="Path to Markdown file.")
    p_import.add_argument("--deck", required=True, help="Target deck name.")
    p_import.add_argument(
        "--home",
        choices=[Home.SELF.value, Home.ANKI.value],
        default=Home.SELF.value,
        help="Deck review home (default: self).",
    )
    p_import.add_argument("--description", default="", help="Optional deck description.")

    # cards
    p_cards = sub.add_parser("cards", help="Generate or approve draft cards.")
    cards_sub = p_cards.add_subparsers(dest="cards_command", required=True)

    p_gen = cards_sub.add_parser("generate", help="Generate draft cards via LLM.")
    p_gen.add_argument("--deck", required=True, help="Source deck name.")
    p_gen.add_argument("--out", required=True, help="Output Markdown review file.")
    p_gen.add_argument("--limit", type=int, default=None, help="Maximum entries to process.")

    p_approve = cards_sub.add_parser("approve", help="Apply decisions from a review file.")
    p_approve.add_argument("review_file", help="Path to Markdown review file.")

    # review
    p_review = sub.add_parser("review", help="Review due approved cards interactively.")
    p_review.add_argument("--deck", required=True, help="Deck name.")
    p_review.add_argument("--limit", type=int, default=50, help="Maximum cards to review.")

    # export
    p_export = sub.add_parser("export", help="Export approved cards to Anki .apkg.")
    p_export.add_argument("--deck", required=True, help="Deck name.")
    p_export.add_argument("out", help="Output .apkg file path.")
    p_export.add_argument("--force", action="store_true", help="Export even if deck home is self.")

    # stats
    p_stats = sub.add_parser("stats", help="Show database or deck statistics.")
    p_stats.add_argument("--deck", default=None, help="Optional deck name filter.")

    return parser


def _cmd_import(store: Store, args: argparse.Namespace) -> int:
    md_path = Path(args.file)
    if not md_path.is_file():
        print(f"Error: file not found: {md_path}", file=sys.stderr)
        return 1

    text = md_path.read_text(encoding="utf-8")
    parsed_entries = markdown_import.parse_markdown(text)

    deck = store.create_deck(
        name=args.deck,
        description=args.description,
        home=Home(args.home),
    )
    assert deck.id is not None
    source = store.add_source(deck.id, filename=md_path.name, chapter="")
    assert source.id is not None

    added = 0
    skipped = 0
    seen_hashes: set[str] = {e.raw_hash for e in store.list_entries(deck.id)}
    for item in parsed_entries:
        entry = store.add_entry(
            source_id=source.id,
            chapter_path=item["chapter_path"],
            title=item["title"],
            body=item["body"],
            raw=item["raw"],
        )
        if entry.raw_hash in seen_hashes:
            skipped += 1
        else:
            seen_hashes.add(entry.raw_hash)
            added += 1

    print(
        f"Imported into deck '{deck.name}' (id={deck.id}): "
        f"{added} entries added, {skipped} duplicates skipped."
    )
    return 0


def _cmd_cards_generate(store: Store, args: argparse.Namespace) -> int:
    deck = store.get_deck(args.deck)
    if deck is None or deck.id is None:
        print(f"Error: deck not found: {args.deck}", file=sys.stderr)
        return 1

    entries = store.list_entries(deck.id)
    if args.limit is not None:
        entries = entries[: args.limit]
    if not entries:
        print(f"Error: no entries found in deck '{deck.name}'", file=sys.stderr)
        return 1

    client = cardgen.default_client()
    # Batch entries: one giant prompt risks JSON truncation and cross-entry
    # contamination with a weaker model; small batches fail independently.
    generated, errors, usage = [], [], None
    for start in range(0, len(entries), 5):
        batch = entries[start : start + 5]
        try:
            gen, err, use = cardgen.generate_cards(batch, client)
        except Exception as exc:  # keep other batches, report this one
            errors.append(f"batch@{start}: {exc}")
            continue
        generated.extend(gen)
        errors.extend(err)
        if use:
            usage = use if usage is None else {
                k: (usage.get(k, 0) + use.get(k, 0)) if isinstance(use.get(k), (int, float)) else use.get(k)
                for k in set(usage) | set(use)
            }

    draft_cards: list[Card] = []
    kept = 0
    for item in generated:
        card = Card(
            id=None,
            deck_id=deck.id,
            card_type=CardType(item["card_type"]),
            front=item["front"],
            back=item["back"],
            tags=item.get("tags", []),
            source_id=item.get("source_id"),
            source_excerpt=item["source_excerpt"],
            source_hash=item.get("source_hash", ""),
            model="llm",
            prompt_version=item.get("prompt_version", cardgen.PROMPT_VERSION),
            status=ReviewStatus.DRAFT,
        )
        saved, created = store.add_card(card)
        if created:
            kept += 1
        draft_cards.append(saved)

    contexts = {}
    by_hash = {e.raw_hash: e.raw for e in entries}
    for c in draft_cards:
        if c.id is not None and c.source_hash in by_hash:
            contexts[c.id] = by_hash[c.source_hash]
    review_path = review_file.write_review_file(draft_cards, args.out, contexts=contexts)
    print(
        f"Generated: {len(generated)}, kept (new): {kept}, "
        f"errors: {len(errors)}, review file: {review_path}"
    )
    for err in errors:
        print(f"  - validation error: {err}", file=sys.stderr)
    if usage:
        print(f"Usage: {json.dumps(usage, ensure_ascii=False)}")
    return 0


def _cmd_cards_approve(store: Store, args: argparse.Namespace) -> int:
    path = Path(args.review_file)
    if not path.is_file():
        print(f"Error: review file not found: {path}", file=sys.stderr)
        return 1

    decisions = review_file.parse_review_file(path)
    approved_count = 0
    rejected_count = 0
    still_draft_count = 0

    for item in decisions:
        card_id = item["card_id"]
        card = store.get_card(card_id)
        if card is None:
            print(f"Warning: card {card_id} not found, skipping.", file=sys.stderr)
            continue

        if item.get("rejected"):
            store.set_card_status(card_id, ReviewStatus.REJECTED)
            rejected_count += 1
        elif item["approved"]:
            front = item["front"] or card.front
            back = item["back"] or card.back
            store.update_card_text(card_id, front, back)
            store.set_card_status(card_id, ReviewStatus.APPROVED)
            approved_count += 1
        else:
            still_draft_count += 1

    print(f"Approved: {approved_count}, rejected: {rejected_count}, still draft: {still_draft_count}.")
    return 0


def _cmd_review(store: Store, args: argparse.Namespace) -> int:
    deck = store.get_deck(args.deck)
    if deck is None or deck.id is None:
        print(f"Error: deck not found: {args.deck}", file=sys.stderr)
        return 1

    if deck.home != Home.SELF and not getattr(args, "force", False):
        print(f"Error: deck '{deck.name}' home is {deck.home.value}; review it there, or pass --force (scheduling will diverge).", file=sys.stderr)
        return 1
    now = datetime.now(timezone.utc)
    cards = store.due_cards(deck.id, now.isoformat(), limit=args.limit)
    if not cards:
        print(f"No due approved cards in deck '{deck.name}'.")
        return 0

    reviewed = 0
    for idx, card in enumerate(cards, start=1):
        print(f"\n[{idx}/{len(cards)}] {card.front}")
        try:
            input("Press Enter to reveal answer...")
        except EOFError:
            break
        print(f"Answer: {card.back}")
        if card.source_excerpt:
            print(f"Source: {card.source_excerpt}")

        while True:
            try:
                choice = input("Rating [1=Again, 2=Hard, 3=Good, 4=Easy, s=Skip, q=Quit]: ").strip().lower()
            except EOFError:
                choice = "q"

            if choice == "q":
                print(f"Quit. Reviewed {reviewed} card(s).")
                return 0
            if choice == "s":
                print("Skipped.")
                break
            if choice in {"1", "2", "3", "4"}:
                rating = int(choice)
                review_dt = datetime.now(timezone.utc)
                new_state, _ = scheduler.review(card.fsrs_state, rating, when=review_dt)
                assert card.id is not None
                store.record_review(
                    card_id=card.id,
                    rating=rating,
                    state_before=card.fsrs_state,
                    state_after=new_state,
                    reviewed_at=review_dt.isoformat(),
                )
                reviewed += 1
                break
            print("Invalid input. Enter 1, 2, 3, 4, s, or q.")

    print(f"Done. Reviewed {reviewed} card(s).")
    return 0


def _cmd_export(store: Store, args: argparse.Namespace) -> int:
    deck = store.get_deck(args.deck)
    if deck is None or deck.id is None:
        print(f"Error: deck not found: {args.deck}", file=sys.stderr)
        return 1

    if deck.home != Home.ANKI and not getattr(args, "force", False):
        print(f"Error: deck '{deck.name}' home is {deck.home.value}; export is a snapshot only, pass --force to export anyway.", file=sys.stderr)
        return 1
    approved_cards = store.list_cards(deck.id, status=ReviewStatus.APPROVED)
    if not approved_cards:
        print(
            f"Error: no approved cards to export in deck '{deck.name}'.",
            file=sys.stderr,
        )
        return 1

    out_path = anki_export.export_apkg(deck, approved_cards, args.out)
    print(f"Exported {len(approved_cards)} approved card(s) to {out_path}.")
    return 0


def _cmd_stats(store: Store, args: argparse.Namespace) -> int:
    deck_id: int | None = None
    if args.deck is not None:
        deck = store.get_deck(args.deck)
        if deck is None or deck.id is None:
            print(f"Error: deck not found: {args.deck}", file=sys.stderr)
            return 1
        deck_id = deck.id

    data = store.stats(deck_id=deck_id)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    with Store(args.db) as store:
        if args.command == "import":
            return _cmd_import(store, args)
        if args.command == "cards":
            if args.cards_command == "generate":
                return _cmd_cards_generate(store, args)
            if args.cards_command == "approve":
                return _cmd_cards_approve(store, args)
        if args.command == "review":
            return _cmd_review(store, args)
        if args.command == "export":
            return _cmd_export(store, args)
        if args.command == "stats":
            return _cmd_stats(store, args)

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
