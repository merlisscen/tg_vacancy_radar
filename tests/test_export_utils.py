"""Тесты выгрузки: имена файлов, запуски, форматы и тексты."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from app.export_utils import (
    build_ai_prompt_text,
    build_csv_text,
    build_export_path,
    build_plain_txt,
    build_prompt_export_text,
    collect_export_runs,
    format_run_option_label,
    format_run_time,
    post_run_number,
    select_posts_for_export,
)
from app.parser_utils import parse_exported_txt_posts


def _post(url_id: int, *, run: int | None = None, run_at: str | None = None) -> dict:
    post = {
        "_key": f"key-{url_id}",
        "_score": 7,
        "source": "@python",
        "kind": "Канал",
        "date": "2026-12-16 10:00",
        "url": f"https://t.me/python/{url_id}",
        "text": f"Вакансия {url_id}",
        "matched": "python",
    }
    if run is not None:
        post["added_run"] = run
    if run_at is not None:
        post["added_run_at"] = run_at
    return post


class TestExportUtils(unittest.TestCase):
    def test_build_export_path_uses_date_and_time(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = build_export_path(directory, ".txt", now=datetime(2026, 12, 13, 14, 5, 32))
            self.assertEqual(path.parent, directory)
            self.assertEqual(path.name, "tg_vacancies_2026-12-13_14-05-32.txt")
            ai_path = build_export_path(
                directory,
                ".txt",
                prefix="tg_vacancies_ai",
                now=datetime(2026, 12, 13, 14, 5, 32),
            )
            self.assertEqual(ai_path.name, "tg_vacancies_ai_2026-12-13_14-05-32.txt")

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

    def test_plain_txt_is_compatible_with_import(self) -> None:
        posts = [_post(1), _post(2)]
        text = build_plain_txt(posts, "Junior Python")
        self.assertIn("Профиль: Junior Python | Найдено: 2", text)
        parsed = parse_exported_txt_posts(text)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["source"], "@python")
        self.assertEqual(parsed[0]["date"], "2026-12-16 10:00")
        self.assertEqual(parsed[0]["url"], "https://t.me/python/1")
        self.assertEqual(parsed[0]["text"], "Вакансия 1")

    def test_prompt_export_text_includes_prompt_profile_and_posts(self) -> None:
        posts = [_post(1), _post(2)]
        text = build_prompt_export_text(["Мой промпт"], posts, "Junior Python")
        self.assertTrue(
            text.startswith("Мой промпт\nПрофиль: Junior Python | Найдено: 2\n")
        )
        self.assertIn("https://t.me/python/1", text)
        self.assertIn("https://t.me/python/2", text)

    def test_build_csv_text_formats_rows_and_marks_favorites(self) -> None:
        first = _post(1)
        first["text"] = "Первая\nвакансия; с разделителем"
        second = _post(2)
        text = build_csv_text([first, second], {"key-1"})
        lines = text.splitlines()
        self.assertEqual(
            lines[0], "Избранное;Балл;Дата;Тип;Источник;Ключи;Ссылка;Текст"
        )
        self.assertIn('Да;7;2026-12-16 10:00;Канал;@python;python;', lines[1])
        self.assertIn('"Первая вакансия; с разделителем"', lines[1])
        self.assertTrue(lines[2].startswith(";7;"))

    def test_run_time_formatting(self) -> None:
        self.assertEqual(format_run_time("2026-12-16 14:30"), "16.12.2026 14:30")
        self.assertEqual(format_run_time("2026-12-16T14:30"), "16.12.2026 14:30")
        self.assertEqual(format_run_time(""), "")
        self.assertEqual(format_run_time(None), "")
        self.assertEqual(format_run_time("bad"), "")
        self.assertEqual(
            format_run_option_label(3, "2026-12-16 14:30"), "#3 · 16.12.2026 14:30"
        )
        self.assertEqual(format_run_option_label(3, ""), "#3")

    def test_post_run_number_handles_bad_values(self) -> None:
        self.assertEqual(post_run_number({"added_run": 5}), 5)
        self.assertEqual(post_run_number({"added_run": "5"}), 5)
        self.assertEqual(post_run_number({"added_run": 0}), 0)
        self.assertEqual(post_run_number({"added_run": -2}), 0)
        self.assertEqual(post_run_number({"added_run": None}), 0)
        self.assertEqual(post_run_number({"added_run": "abc"}), 0)
        self.assertEqual(post_run_number({}), 0)

    def test_collect_export_runs_groups_sorts_and_counts_unmarked(self) -> None:
        posts = [
            _post(1, run=2),
            _post(2, run=1, run_at="2026-12-15 09:00"),
            _post(3, run=2, run_at="2026-12-16 11:45"),
            _post(4, run=2, run_at="2026-12-16 12:00"),
            _post(5),
            _post(6, run=0),
        ]
        runs, unmarked = collect_export_runs(posts)
        self.assertEqual([run["number"] for run in runs], [2, 1])
        self.assertEqual([run["count"] for run in runs], [3, 1])
        self.assertEqual(runs[0]["run_at"], "2026-12-16 11:45")
        self.assertEqual(runs[0]["label"], "#2 · 16.12.2026 11:45")
        self.assertEqual(runs[1]["label"], "#1 · 15.12.2026 09:00")
        self.assertEqual(unmarked, 2)

    def test_select_posts_for_export_filters_and_limits(self) -> None:
        posts = [_post(1, run=2), _post(2, run=1), _post(3), _post(4, run=2)]
        self.assertEqual(
            [p["url"] for p in select_posts_for_export(posts)],
            [p["url"] for p in posts],
        )
        self.assertEqual(
            [p["url"] for p in select_posts_for_export(posts, run_key="all")],
            [p["url"] for p in posts],
        )
        self.assertEqual(
            [p["url"] for p in select_posts_for_export(posts, run_key=2)],
            ["https://t.me/python/1", "https://t.me/python/4"],
        )
        self.assertEqual(
            [p["url"] for p in select_posts_for_export(posts, run_key="unmarked")],
            ["https://t.me/python/3"],
        )
        self.assertEqual(
            [p["url"] for p in select_posts_for_export(posts, run_key=2, limit=1)],
            ["https://t.me/python/1"],
        )
        self.assertEqual(select_posts_for_export(posts, run_key="bad"), [])
        self.assertEqual(select_posts_for_export(posts, limit=0), [])
        self.assertEqual(select_posts_for_export(posts, limit=-3), [])


if __name__ == "__main__":
    unittest.main()
