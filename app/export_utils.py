"""Утилиты формирования путей и текста для выгрузки вакансий."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any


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
