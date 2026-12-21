"""Parse structured Markdown study notes into discrete entries."""

from __future__ import annotations

import re

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
_HR_RE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
_NUMBERED_BOLD_RE = re.compile(r"^\s*\d+[.)]\s+\*\*(.+?)\*\*(.*)$")
_BULLET_BOLD_RE = re.compile(r"^\s*[-*+]\s+\*\*(.+?)\*\*(?:\s+(.*))?$")
_BULLET_KV_RE = re.compile(r"^\s*[-*+]\s+([^：:]+)[：:]\s*(.*)$")


def _chapter_path(headings: list[tuple[int, str]]) -> str:
    return " > ".join(title for _, title in headings)


def _is_ignored(line: str) -> bool:
    stripped = line.lstrip()
    if stripped.startswith(">"):
        return True
    if _HR_RE.match(line):
        return True
    return False


def _flush_entry(
    entries: list[dict[str, str]],
    chapter: str,
    title: str,
    title_line: str,
    body_lines: list[str],
) -> None:
    cleaned_body = [ln.rstrip() for ln in body_lines]
    while cleaned_body and not cleaned_body[-1].strip():
        cleaned_body.pop()
    while cleaned_body and not cleaned_body[0].strip():
        cleaned_body.pop(0)

    raw_parts = [title_line.rstrip()]
    raw_parts.extend(cleaned_body)
    body = "\n".join(ln.strip() for ln in cleaned_body)
    raw = "\n".join(raw_parts)
    entries.append(
        {
            "chapter_path": chapter,
            "title": title.strip(),
            "body": body,
            "raw": raw,
        }
    )


def _fallback_paragraphs(text: str) -> list[dict[str, str]]:
    headings: list[tuple[int, str]] = []
    entries: list[dict[str, str]] = []
    para_lines: list[str] = []

    def flush_para() -> None:
        nonlocal para_lines
        if not para_lines:
            return
        raw = "\n".join(ln.rstrip() for ln in para_lines)
        title = headings[-1][1] if headings else para_lines[0].strip()
        entries.append(
            {
                "chapter_path": _chapter_path(headings),
                "title": title,
                "body": "\n".join(ln.strip() for ln in para_lines),
                "raw": raw,
            }
        )
        para_lines = []

    for line in text.splitlines():
        if _is_ignored(line):
            continue
        heading_match = _HEADING_RE.match(line)
        if heading_match:
            flush_para()
            level = len(heading_match.group(1))
            title = heading_match.group(2).strip()
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, title))
            continue
        if not line.strip():
            flush_para()
            continue
        para_lines.append(line)

    flush_para()
    return entries


def parse_markdown(text: str) -> list[dict[str, str]]:
    """Parse Markdown text into a list of entry dicts.

    Each returned dict has keys: ``chapter_path``, ``title``, ``body``, ``raw``.
    """
    headings: list[tuple[int, str]] = []
    entries: list[dict[str, str]] = []

    current: dict[str, object] | None = None

    def flush_current() -> None:
        nonlocal current
        if current is None:
            return
        _flush_entry(
            entries,
            chapter=str(current["chapter_path"]),
            title=str(current["title"]),
            title_line=str(current["title_line"]),
            body_lines=list(current["body_lines"]),  # type: ignore[arg-type]
        )
        current = None

    for line in text.splitlines():
        if _is_ignored(line):
            continue

        heading_match = _HEADING_RE.match(line)
        if heading_match:
            flush_current()
            level = len(heading_match.group(1))
            title = heading_match.group(2).strip()
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, title))
            continue

        num_match = _NUMBERED_BOLD_RE.match(line)
        if num_match:
            flush_current()
            title = num_match.group(1).strip()
            trailing = num_match.group(2).strip()
            body_lines = [trailing] if trailing else []
            current = {
                "chapter_path": _chapter_path(headings),
                "title": title,
                "title_line": line,
                "body_lines": body_lines,
            }
            continue

        bullet_bold_match = _BULLET_BOLD_RE.match(line)
        if bullet_bold_match:
            flush_current()
            title = bullet_bold_match.group(1).strip()
            trailing = (bullet_bold_match.group(2) or "").strip()
            body_lines = [trailing] if trailing else []
            current = {
                "chapter_path": _chapter_path(headings),
                "title": title,
                "title_line": line,
                "body_lines": body_lines,
            }
            continue

        bullet_kv_match = _BULLET_KV_RE.match(line)
        if bullet_kv_match and current is None:
            title = bullet_kv_match.group(1).strip()
            trailing = bullet_kv_match.group(2).strip()
            body_lines = [trailing] if trailing else []
            current = {
                "chapter_path": _chapter_path(headings),
                "title": title,
                "title_line": line,
                "body_lines": body_lines,
            }
            continue

        if current is not None:
            if line.strip():
                # A top-level bullet with key:value starts a new entry.
                if bullet_kv_match and not line[0].isspace():
                    flush_current()
                    title = bullet_kv_match.group(1).strip()
                    trailing = bullet_kv_match.group(2).strip()
                    body_lines = [trailing] if trailing else []
                    current = {
                        "chapter_path": _chapter_path(headings),
                        "title": title,
                        "title_line": line,
                        "body_lines": body_lines,
                    }
                else:
                    current["body_lines"].append(line)  # type: ignore[union-attr]
            else:
                # Keep blank line only if more body lines follow; flush trims edges.
                current["body_lines"].append(line)  # type: ignore[union-attr]

    flush_current()

    if not entries:
        return _fallback_paragraphs(text)
    return entries
