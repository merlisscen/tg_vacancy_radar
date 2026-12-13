"""Утилиты формирования путей для выгрузки вакансий."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path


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
