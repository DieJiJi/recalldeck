"""Markdown human-review gate file writer and parser."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .models import Card, ReviewStatus

_CARD_HEADER_RE = re.compile(r"^##\s+卡片\s+(\d+)\s*$")
_CHECKBOX_RE = re.compile(r"^-\s+\[([ xX])\]\s+通过\s*$")
_REJECT_RE = re.compile(r"^-\s+\[([ xX])\]\s+拒绝\s*$")
_FRONT_RE = re.compile(r"^-\s+正面[：:]\s*(.*)$")
_BACK_RE = re.compile(r"^-\s+背面[：:]\s*(.*)$")


def _single_line(text: str) -> str:
    return " ".join(text.replace("\r\n", "\n").replace("\r", "\n").splitlines()).strip()


def write_review_file(cards: Sequence[Card], path: str | Path, contexts: dict[int, str] | None = None) -> Path:
    """Write draft cards into an editable Markdown review file."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = [
        "# 待审核卡片",
        "",
        "说明：将 `- [ ] 通过` 改为 `- [x] 通过` 表示批准；勾 `- [x] 拒绝` 表示废弃；都不勾保持 draft。可直接编辑正面与背面内容。对照原文全文核对问答是否忠实。",
        "",
    ]
    for card in cards:
        checked = "x" if card.status == ReviewStatus.APPROVED else " "
        card_type_val = card.card_type.value if hasattr(card.card_type, "value") else str(card.card_type)
        front = _single_line(card.front)
        back = _single_line(card.back)
        excerpt = _single_line(card.source_excerpt)
        tags_str = ", ".join(card.tags)

        lines.extend(
            [
                f"## 卡片 {card.id}",
                f"- [{checked}] 通过",
                "- [ ] 拒绝",
                f"- 题型：{card_type_val}",
                f"- 正面：{front}",
                f"- 背面：{back}",
                f"- 出处：{excerpt}",
                f"- 标签：{tags_str}",
            ]
        )
        context = (contexts or {}).get(card.id or -1, "")
        if context:
            lines.append("- 原文全文：")
            lines.extend(f"  > {ln}" for ln in context.splitlines() if ln.strip())
        lines.append("")

    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def parse_review_file(path: str | Path) -> list[dict[str, Any]]:
    """Parse an edited Markdown review file into approval decisions."""
    text = Path(path).read_text(encoding="utf-8")
    items: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for line in text.splitlines():
        header_match = _CARD_HEADER_RE.match(line.strip())
        if header_match:
            if current is not None:
                items.append(current)
            current = {
                "card_id": int(header_match.group(1)),
                "approved": False,
                "rejected": False,
                "front": "",
                "back": "",
            }
            continue

        if current is None:
            continue

        stripped = line.strip()
        checkbox_match = _CHECKBOX_RE.match(stripped)
        if checkbox_match:
            current["approved"] = checkbox_match.group(1).lower() == "x"
            continue

        reject_match = _REJECT_RE.match(stripped)
        if reject_match:
            current["rejected"] = reject_match.group(1).lower() == "x"
            continue

        front_match = _FRONT_RE.match(stripped)
        if front_match:
            current["front"] = front_match.group(1).strip()
            continue

        back_match = _BACK_RE.match(stripped)
        if back_match:
            current["back"] = back_match.group(1).strip()
            continue

    if current is not None:
        items.append(current)
    return items
