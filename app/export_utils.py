"""Утилиты формирования путей, выбора запусков и текста для выгрузки вакансий."""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from pathlib import Path
from typing import Any

_RUN_AT_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})")


def build_export_path(
    directory: Path,
    extension: str,
    *,
    prefix: str = "tg_vacancies",
    now: datetime | None = None,
) -> Path:
    """Подбирает свободное имя файла с датой и временем, чтобы не перезаписывать старые выгрузки."""
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H-%M-%S")
    ext = extension if extension.startswith(".") else f".{extension}"
    candidate = directory / f"{prefix}_{stamp}{ext}"
    counter = 2
    while candidate.exists():
        candidate = directory / f"{prefix}_{stamp}_{counter}{ext}"
        counter += 1
    return candidate


def build_ai_prompt_text(prompt_lines: list[str], posts: list[dict[str, Any]]) -> str:
    """Склеивает промпт и вакансии в единый текст для буфера обмена или .txt."""
    lines = list(prompt_lines)
    for i, post in enumerate(posts, 1):
        lines.append(
            f"\n### [{i}] Балл:{post.get('_score', 0)} | {post.get('source', '')} "
            f"({post.get('kind', '')}) | {post.get('date', '')} | {post.get('url', '')}\n"
            f"{post.get('text', '')}"
        )
    return "\n".join(lines)


def build_plain_txt(posts: list[dict[str, Any]], profile_name: str) -> str:
    """Формирует обычный .TXT без промпта в формате, совместимом с импортом."""
    lines = [
        f"Профиль: {profile_name} | Найдено: {len(posts)}",
        "=" * 72,
    ]
    for i, post in enumerate(posts, 1):
        lines.append(
            f"\n### [{i}] Балл:{post.get('_score', 0)} | {post.get('source', '')} | "
            f"{post.get('date', '')} | {post.get('url', '')}\n{post.get('text', '')}\n"
        )
    return "\n".join(lines)


def build_prompt_export_text(
    prompt_lines: list[str],
    posts: list[dict[str, Any]],
    profile_name: str,
) -> str:
    """Формирует .TXT с промптом и выбранными вакансиями."""
    header = [
        *prompt_lines,
        f"Профиль: {profile_name} | Найдено: {len(posts)}",
        "=" * 72,
    ]
    return build_ai_prompt_text(header, posts)


def build_csv_text(
    posts: list[dict[str, Any]],
    starred_keys: set[str] | None = None,
) -> str:
    """Формирует CSV с разделителем `;` для открытия в Excel."""
    stars = starred_keys or set()
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(
        ["Избранное", "Балл", "Дата", "Тип", "Источник", "Ключи", "Ссылка", "Текст"]
    )
    for post in posts:
        clean = re.sub(r"[\r\n]+", " ", str(post.get("text", "")))
        star = "Да" if post.get("_key") in stars else ""
        writer.writerow(
            [
                star,
                post.get("_score", 0),
                post.get("date", ""),
                post.get("kind", ""),
                post.get("source", ""),
                post.get("matched", ""),
                post.get("url", ""),
                clean,
            ]
        )
    return buffer.getvalue()


def post_run_number(post: dict[str, Any]) -> int:
    """Возвращает положительный номер запуска поста или 0, если метки нет."""
    raw = post.get("added_run")
    try:
        number = int(raw)
    except (TypeError, ValueError):
        return 0
    return max(0, number)


def format_run_time(run_at: Any) -> str:
    """Преобразует `YYYY-MM-DD HH:MM` в `DD.MM.YYYY HH:MM` (или пустую строку)."""
    match = _RUN_AT_RE.match(str(run_at or ""))
    if not match:
        return ""
    year, month, day, hour, minute = match.groups()
    return f"{day}.{month}.{year} {hour}:{minute}"


def format_run_option_label(run_number: int, run_at: Any) -> str:
    """Подпись запуска для списка экспорта: `#3 · 16.12.2026 14:30`."""
    formatted = format_run_time(run_at)
    return f"#{run_number} · {formatted}" if formatted else f"#{run_number}"


def collect_export_runs(
    posts: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """Собирает запуски, встречающиеся в выборке, и число постов без метки.

    Возвращает `(список_запусков, количество_без_метки)`, запуски отсортированы
    по номеру по убыванию. Каждый элемент: number, run_at, count, label.
    """
    runs: dict[int, dict[str, Any]] = {}
    unmarked = 0
    for post in posts:
        number = post_run_number(post)
        if number <= 0:
            unmarked += 1
            continue
        entry = runs.get(number)
        if entry is None:
            entry = {"number": number, "run_at": "", "count": 0}
            runs[number] = entry
        entry["count"] += 1
        if not entry["run_at"] and post.get("added_run_at"):
            entry["run_at"] = str(post["added_run_at"])
    ordered = sorted(runs.values(), key=lambda item: int(item["number"]), reverse=True)
    for entry in ordered:
        entry["label"] = format_run_option_label(int(entry["number"]), entry["run_at"])
    return ordered, unmarked


def select_posts_for_export(
    posts: list[dict[str, Any]],
    *,
    run_key: int | str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Отбирает посты по запуску (`all`, `unmarked` или номер) и ограничению количества."""
    if run_key in (None, "all"):
        selected = list(posts)
    elif run_key == "unmarked":
        selected = [post for post in posts if post_run_number(post) <= 0]
    else:
        try:
            target = int(run_key)
        except (TypeError, ValueError):
            return []
        selected = [post for post in posts if post_run_number(post) == target]
    if limit is not None:
        if limit <= 0:
            return []
        selected = selected[:limit]
    return selected
