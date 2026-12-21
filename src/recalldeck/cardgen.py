"""LLM-assisted flashcard generation with strict source grounding."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from typing import Any

from .models import Entry

PROMPT_VERSION = "v1"

_VALID_CARD_TYPES = {"qa", "cloze", "term"}
_DEFAULT_HELPER = os.environ.get("RECALLDECK_HELPER", "")


def _entry_field(entry: Entry | dict[str, Any], key: str, default: Any = "") -> Any:
    if isinstance(entry, dict):
        return entry.get(key, default)
    return getattr(entry, key, default)


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _normalize_for_match(text: str) -> str:
    """Loose normalization for excerpt matching.

    Weak models copying Chinese Markdown often drop **bold** markers or
    swap full/half-width punctuation; strip those decorations so a faithful
    excerpt is not rejected, while content words must still match verbatim.
    """
    text = text.replace("**", "").replace("`", "")
    for full, half in [("，", ","), ("：", ":"), ("；", ";"), ("（", "("), ("）", ")"), ("、", ",")]:
        text = text.replace(full, half)
    return _normalize_ws(text)


def build_prompt(entries: Sequence[Entry | dict[str, Any]]) -> str:
    """Build a Chinese card-generation prompt grounded strictly in ``entries``."""
    blocks: list[str] = []
    for idx, entry in enumerate(entries):
        chapter = _entry_field(entry, "chapter_path", "")
        title = _entry_field(entry, "title", "")
        raw = _entry_field(entry, "raw", "")
        blocks.append(
            f"[entry_index={idx}]\n"
            f"章节：{chapter}\n"
            f"标题：{title}\n"
            f"原文：\n{raw}"
        )
    entries_text = "\n\n---\n\n".join(blocks)
    return (
        "你是一位严谨的制卡助手。请根据下面提供的学习条目生成高质量的间隔重复卡片。\n\n"
        "硬性约束（必须严格遵守）：\n"
        "1. 只能使用给定条目的原文信息，严禁引入任何外部知识、猜测或扩展。\n"
        "2. 每条条目生成 1 到 3 张卡片。\n"
        "3. 每张卡片必须包含 source_excerpt 字段，其内容必须从对应条目的“原文”中逐字原样复制，不得改写或拼接。\n"
        "4. front 必须是一个清晰明确的问题（或挖空/术语提示），back 必须简洁并包含得分关键词。\n"
        "5. card_type 只能是 \"qa\"、\"cloze\" 或 \"term\"。\n"
        "6. 只输出一个合法的 JSON 数组，不要输出任何额外说明、标题或 Markdown 文字。\n\n"
        "JSON 元素格式：\n"
        "[\n"
        "  {\n"
        "    \"entry_index\": 0,\n"
        "    \"card_type\": \"qa\",\n"
        "    \"front\": \"问题文本\",\n"
        "    \"back\": \"简洁答案与得分关键词\",\n"
        "    \"source_excerpt\": \"逐字复制自对应条目原文的片段\",\n"
        "    \"tags\": [\"标签1\"]\n"
        "  }\n"
        "]\n\n"
        "以下是待制卡条目：\n\n"
        f"{entries_text}\n"
    )


def _strip_code_fences(text: str) -> str:
    stripped = text.strip()
    fence_match = re.search(r"```(?:json|JSON)?\s*([\s\S]*?)\s*```", stripped)
    if fence_match:
        return fence_match.group(1).strip()
    return stripped


def parse_cards_json(text: str) -> list[dict[str, Any]]:
    """Tolerantly parse a JSON array of card dicts from LLM output."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("LLM output is empty; expected a JSON array of cards")

    cleaned = _strip_code_fences(text)
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start == -1 or end == -1 or end < start:
        raise ValueError("Could not locate a JSON array ('[' ... ']') in LLM output")

    payload = cleaned[start : end + 1]
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Failed to parse JSON array from LLM output: {exc}") from exc

    if not isinstance(data, list):
        raise ValueError(f"Expected a JSON array of cards, got {type(data).__name__}")

    result: list[dict[str, Any]] = []
    for idx, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"Card item at index {idx} is not an object")
        for req_key in ("front", "back", "source_excerpt"):
            val = item.get(req_key)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(
                    f"Card item at index {idx} is missing non-empty string field '{req_key}'"
                )
        result.append(item)
    return result


def validate_cards(
    cards: Sequence[dict[str, Any]],
    entries: Sequence[Entry | dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Validate generated cards against their referenced source entries."""
    ok: list[dict[str, Any]] = []
    errors: list[str] = []

    for idx, card in enumerate(cards):
        entry_index = card.get("entry_index")
        if (
            isinstance(entry_index, bool)
            or not isinstance(entry_index, int)
            or entry_index < 0
            or entry_index >= len(entries)
        ):
            errors.append(
                f"card[{idx}]: entry_index {entry_index!r} out of range (0..{len(entries) - 1})"
            )
            continue

        front = card.get("front")
        back = card.get("back")
        excerpt = card.get("source_excerpt")
        if not isinstance(front, str) or not front.strip():
            errors.append(f"card[{idx}]: front is empty")
            continue
        if not isinstance(back, str) or not back.strip():
            errors.append(f"card[{idx}]: back is empty")
            continue
        if not isinstance(excerpt, str) or not excerpt.strip():
            errors.append(f"card[{idx}]: source_excerpt is empty")
            continue

        if len(re.sub(r"[\s\W_]", "", excerpt)) < 8:
            errors.append(f"card[{idx}]: source_excerpt too short (<8 content chars)")
            continue

        entry = entries[entry_index]
        raw_text = str(_entry_field(entry, "raw", ""))
        if _normalize_for_match(excerpt) not in _normalize_for_match(raw_text):
            errors.append(
                f"card[{idx}]: source_excerpt is not a substring of entry[{entry_index}].raw"
            )
            continue

        card_type_raw = str(card.get("card_type", "qa")).strip().lower()
        card_type = card_type_raw if card_type_raw in _VALID_CARD_TYPES else "qa"
        tags_raw = card.get("tags", [])
        tags = [str(t).strip() for t in tags_raw if str(t).strip()] if isinstance(tags_raw, list) else []

        normalized = dict(card)
        normalized["card_type"] = card_type
        normalized["front"] = front.strip()
        normalized["back"] = back.strip()
        normalized["source_excerpt"] = excerpt.strip()
        normalized["tags"] = tags
        ok.append(normalized)

    return ok, errors


def generate_cards(
    entries: Sequence[Entry | dict[str, Any]],
    llm: Callable[[str], str | tuple[str, dict[str, Any] | None]],
) -> tuple[list[dict[str, Any]], list[str], dict[str, Any] | None]:
    """Generate and validate cards for ``entries`` using ``llm``."""
    prompt = build_prompt(entries)
    response = llm(prompt)

    usage: dict[str, Any] | None = None
    if isinstance(response, tuple):
        if len(response) != 2:
            raise ValueError("LLM callable tuple response must have length 2: (text, usage)")
        content, usage = response
    else:
        content = response

    parsed = parse_cards_json(content)
    ok_cards, errors = validate_cards(parsed, entries)

    enriched: list[dict[str, Any]] = []
    for card in ok_cards:
        entry = entries[card["entry_index"]]
        item = dict(card)
        item["source_id"] = _entry_field(entry, "source_id", None)
        item["source_hash"] = _entry_field(entry, "raw_hash", "")
        item["prompt_version"] = PROMPT_VERSION
        enriched.append(item)

    return enriched, errors, usage


class OpenAICompatibleClient:
    """Call any OpenAI-compatible chat API (stdlib only).

    Configure via env: RECALLDECK_API_BASE (e.g. https://api.deepseek.com/v1),
    RECALLDECK_API_KEY, RECALLDECK_MODEL. Works with DeepSeek, iFlytek Spark
    MaaS, OpenAI, or a local Ollama/LM Studio endpoint.
    """

    def __init__(self, base_url=None, api_key=None, model=None) -> None:
        self.base_url = (base_url or os.environ.get("RECALLDECK_API_BASE", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("RECALLDECK_API_KEY", "")
        self.model = model or os.environ.get("RECALLDECK_MODEL", "")
        if not (self.base_url and self.model):
            raise RuntimeError(
                "Set RECALLDECK_API_BASE and RECALLDECK_MODEL (and RECALLDECK_API_KEY), "
                "or set RECALLDECK_HELPER to a local helper script."
            )

    def __call__(self, prompt: str):
        import urllib.request

        body = json.dumps({
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 8192,
        }).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/chat/completions", data=body, method="POST",
            headers={"Content-Type": "application/json",
                     **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})},
        )
        with urllib.request.urlopen(req, timeout=300) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload["choices"][0]["message"]["content"], payload.get("usage")


def default_client():
    """Helper script if RECALLDECK_HELPER set, else OpenAI-compatible API."""
    if os.environ.get("RECALLDECK_HELPER"):
        return SparkClient()
    return OpenAICompatibleClient()


class SparkClient:
    """Invoke a local CLI helper script (stdin prompt, JSON {content, usage}).

    Optional alternative to the API client; path via RECALLDECK_HELPER.
    """

    def __init__(self, helper_path: str | None = None) -> None:
        raw_path = helper_path or _DEFAULT_HELPER
        self.helper_path = os.path.expanduser(raw_path)

    def __call__(self, prompt: str) -> tuple[str, dict[str, Any] | None]:
        if not os.path.isfile(self.helper_path):
            raise RuntimeError(f"Spark helper script not found: {self.helper_path}")

        cmd = [sys.executable, self.helper_path, "--max-tokens", "8192", "-"]
        proc = subprocess.run(
            cmd,
            input=prompt,
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(
                f"Spark helper exited with code {proc.returncode}: {detail}"
            )

        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Spark helper returned invalid JSON: {exc}") from exc

        if not isinstance(payload, dict) or "content" not in payload:
            raise RuntimeError("Spark helper JSON output missing 'content' field")

        content = str(payload["content"])
        usage = payload.get("usage")
        if usage is not None and not isinstance(usage, dict):
            usage = None
        return content, usage
