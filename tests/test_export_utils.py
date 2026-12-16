"""Тесты формирования имён файлов экспорта."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from app.export_utils import build_ai_prompt_text, build_export_path


class TestExportUtils(unittest.TestCase):
    def test_build_export_path_uses_date_and_time(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = build_export_path(directory, ".txt", now=datetime(2026, 12, 13, 14, 5, 32))
            self.assertEqual(path.parent, directory)
            self.assertEqual(path.name, "tg_vacancies_2026-12-13_14-05-32.txt")

    def test_build_export_path_avoids_overwriting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            now = datetime(2026, 12, 13, 14, 5, 32)
            first = build_export_path(directory, "csv", now=now)
            first.write_text("x", encoding="utf-8")
            second = build_export_path(directory, ".csv", now=now)
            self.assertEqual(second.name, "tg_vacancies_2026-12-13_14-05-32_2.csv")
            second.write_text("x", encoding="utf-8")
            third = build_export_path(directory, ".csv", now=now)
            self.assertEqual(third.name, "tg_vacancies_2026-12-13_14-05-32_3.csv")

    def test_build_ai_prompt_text_includes_prompt_and_all_posts(self) -> None:
        posts = [
            {
                "_score": 7,
                "source": "@python",
                "kind": "Канал",
                "date": "2026-12-16 10:00",
                "url": "https://t.me/python/1",
                "text": "Первая вакансия",
            },
            {
                "_score": 5,
                "source": "@chat",
                "kind": "Чат",
                "date": "2026-12-16 11:00",
                "url": "https://t.me/chat/2",
                "text": "Вторая вакансия",
            },
        ]
        text = build_ai_prompt_text(["Мой промпт", "=" * 10], posts)
        self.assertTrue(text.startswith("Мой промпт\n==========\n"))
        self.assertIn("### [1] Балл:7 | @python (Канал)", text)
        self.assertIn("### [2] Балл:5 | @chat (Чат)", text)
        self.assertIn("Первая вакансия", text)
        self.assertIn("Вторая вакансия", text)


if __name__ == "__main__":
    unittest.main()
