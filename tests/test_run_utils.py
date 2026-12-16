"""Тесты учёта запусков и метаданных новых постов."""

from __future__ import annotations

import unittest

from app.run_utils import format_run_badge, merge_posts_with_run


class TestRunUtils(unittest.TestCase):
    def test_merge_marks_only_new_posts_with_run(self) -> None:
        existing = [
            {
                "date": "2026-12-13 10:00",
                "source": "@old",
                "kind": "Канал",
                "url": "https://t.me/old/1",
                "text": "Старая вакансия",
            }
        ]
        fetched = [
            {
                "date": "2026-12-14 10:00",
                "source": "@ch",
                "kind": "Канал",
                "url": "https://t.me/ch/1",
                "text": "Новая вакансия",
            }
        ]
        merged, added = merge_posts_with_run(
            existing, fetched, run_number=2, run_at="2026-12-14 12:00"
        )
        self.assertEqual(added, 1)
        by_url = {p["url"]: p for p in merged}
        self.assertEqual(by_url["https://t.me/ch/1"]["added_run"], 2)
        self.assertEqual(by_url["https://t.me/old/1"].get("added_run"), None)
        self.assertEqual(format_run_badge(by_url["https://t.me/ch/1"]), "#2 · 14.12")
        self.assertEqual(format_run_badge(by_url["https://t.me/old/1"]), "")

    def test_refetch_keeps_original_run_and_import_has_no_run(self) -> None:
        existing = [
            {
                "date": "2026-12-13 10:00",
                "source": "@ch",
                "kind": "Канал",
                "url": "https://t.me/ch/1",
                "text": "Вакансия",
                "added_run": 4,
                "added_run_at": "2026-12-13 09:30",
            }
        ]
        refetched = [
            {
                "date": "2026-12-13 10:00",
                "source": "@ch",
                "kind": "Канал",
                "url": "https://t.me/ch/1",
                "text": "Вакансия (обновлённый текст)",
            }
        ]
        merged, added = merge_posts_with_run(
            existing, refetched, run_number=5, run_at="2026-12-16 08:00"
        )
        self.assertEqual(added, 0)
        self.assertEqual(merged[0]["added_run"], 4)
        self.assertEqual(merged[0]["added_run_at"], "2026-12-13 09:30")

        imported, _ = merge_posts_with_run(
            [],
            [
                {
                    "date": "2026-12-15 10:00",
                    "source": "@import",
                    "kind": "Канал",
                    "url": "https://t.me/import/1",
                    "text": "Импорт",
                }
            ],
        )
        self.assertNotIn("added_run", imported[0])

    def test_run_badge_fallbacks(self) -> None:
        self.assertEqual(format_run_badge({"added_run": 3}), "#3")
        self.assertEqual(format_run_badge({"added_run": 3, "added_run_at": ""}), "#3")
        self.assertEqual(format_run_badge({"added_run": 0}), "")
        self.assertEqual(format_run_badge({}), "")

    def test_duplicate_new_posts_get_single_run_mark(self) -> None:
        post = {
            "date": "2026-12-15 10:00",
            "source": "@dup",
            "kind": "Канал",
            "url": "https://t.me/dup/1",
            "text": "Дубль в одной выборке",
        }
        merged, added = merge_posts_with_run(
            [], [post, dict(post)], run_number=7, run_at="2026-12-16 10:15"
        )
        self.assertEqual(added, 1)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["added_run"], 7)
        self.assertEqual(format_run_badge(merged[0]), "#7 · 16.12")


if __name__ == "__main__":
    unittest.main()
