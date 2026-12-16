"""Учёт запусков сбора: метаданные новых постов и подпись запуска в таблице."""

from __future__ import annotations

import re
from typing import Any

from app.parser_utils import post_uid

_RUN_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")


def merge_posts_with_run(
    existing: list[dict[str, Any]],
    new_posts: list[dict[str, Any]],
    *,
    run_number: int | None = None,
    run_at: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Мержит посты в кэш, помечая новые номером и датой запуска.

    Для уже существующих постов сохраняются их исходные метки первого появления.
    При импорте (run_number=None) метки не проставляются.
    """
    by_key: dict[str, dict[str, Any]] = {post_uid(p): dict(p) for p in existing}
    before = len(by_key)

    for raw in new_posts:
        post = dict(raw)
        key = post_uid(post)
        previous = by_key.get(key)
        if previous is not None:
            if "added_run" in previous and "added_run" not in post:
                post["added_run"] = previous["added_run"]
            if "added_run_at" in previous and "added_run_at" not in post:
                post["added_run_at"] = previous["added_run_at"]
        elif run_number is not None:
            post["added_run"] = int(run_number)
            if run_at:
                post["added_run_at"] = run_at
        by_key[key] = post

    merged = list(by_key.values())
    merged.sort(key=lambda x: str(x.get("date", "")), reverse=True)
    return merged, len(by_key) - before


def format_run_badge(post: dict[str, Any]) -> str:
    """Возвращает компактную подпись запуска: «#4 · 13.12» или пустую строку."""
    raw_number = post.get("added_run")
    try:
        number = int(raw_number)
    except (TypeError, ValueError):
        return ""
    if number <= 0:
        return ""
    match = _RUN_DATE_RE.match(str(post.get("added_run_at") or ""))
    if match:
        return f"#{number} · {match.group(3)}.{match.group(2)}"
    return f"#{number}"
