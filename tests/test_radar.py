"""Unit-тесты ключевой логики TG Vacancy Radar."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from app.config import (
    merge_hh_queries,
    normalize_hh_custom_queries,
    read_env_dict,
)
from app.filtering import (
    FilterParams,
    calc_fit_score,
    filter_and_rank_posts,
    is_ad_or_non_vacancy,
    normalize_text,
)
from app.parser_utils import (
    clean_source_lines,
    extract_hidden_urls,
    fingerprint_text,
    parse_channel_entry,
)


class TestTgVacancyRadar(unittest.TestCase):
    def test_parse_channel_entry_formats(self) -> None:
        self.assertEqual(parse_channel_entry("@young_june"), ("young_june", None))
        self.assertEqual(
            parse_channel_entry("https://tgstat.ru/channel/@forpython/stat"),
            ("forpython", None),
        )
        self.assertEqual(
            parse_channel_entry("https://t.me/s/job_python/8190"),
            ("job_python", None),
        )
        self.assertEqual(
            parse_channel_entry("https://t.me/+AbCdEf_123"),
            ("", "AbCdEf_123"),
        )
        self.assertEqual(
            parse_channel_entry("https://t.me/c/123456789/42"),
            (-100123456789, None),
        )

    def test_clean_source_lines_deduplicates(self) -> None:
        raw = "@forpython\nhttps://tgstat.ru/channel/@ForPython\n@qa_jobs # коммент"
        self.assertEqual(clean_source_lines(raw), ["@forpython", "@qa_jobs"])

    def test_extract_hidden_urls_from_entities_and_buttons(self) -> None:
        fake_msg = SimpleNamespace(
            entities=[SimpleNamespace(url="https://forms.gle/test1")],
            reply_markup=SimpleNamespace(
                rows=[
                    SimpleNamespace(
                        buttons=[
                            SimpleNamespace(url="https://forms.gle/test1"),
                            SimpleNamespace(url="https://hh.ru/vacancy/999"),
                        ]
                    )
                ]
            ),
        )
        urls = extract_hidden_urls(fake_msg, "Текст вакансии без прямых ссылок")
        self.assertEqual(urls, ["https://forms.gle/test1", "https://hh.ru/vacancy/999"])

    def test_fingerprint_ignores_appended_links_block(self) -> None:
        p1 = "Вакансия Junior Python (удаленно)!\n\n[Вшитые ссылки]:\n- https://t.me/a"
        p2 = "Вакансия Junior Python, удаленно\n\n[Вшитые ссылки]:\n- https://t.me/b"
        self.assertEqual(fingerprint_text(p1), fingerprint_text(p2))

    def test_fit_score_prioritizes_junior_remote_ai(self) -> None:
        target = "вакансия стажёр вайбкодер python claude code без опыта удалённо 60 000"
        generic = "требуется специалист в компанию условия по договоренности"
        self.assertGreater(calc_fit_score(target, 3), calc_fit_score(generic, 1))

    def test_filter_cuts_ads_news_and_duplicates(self) -> None:
        sample_posts = [
            {
                "date": "2026-12-12 10:00",
                "source": "@ch1",
                "kind": "Канал",
                "url": "https://t.me/ch1/1",
                "text": "Новость: NVIDIA выпустила новый мобильный чип для LLM и Python.",
            },
            {
                "date": "2026-12-12 11:00",
                "source": "@ch1",
                "kind": "Канал",
                "url": "https://t.me/ch1/2",
                "text": "Вакансия! Мама в декрете с телефона в GPT, запускай бота erid=123",
            },
            {
                "date": "2026-12-12 12:00",
                "source": "@ch1",
                "kind": "Канал",
                "url": "https://t.me/ch1/3",
                "text": "Вакансия: Junior AI-разработчик (Python, Claude Code), без опыта, удалённо.",
            },
            {
                "date": "2026-12-12 12:05",
                "source": "@ch2",
                "kind": "Канал",
                "url": "https://t.me/ch2/99",
                "text": "Вакансия: Junior AI-разработчик (Python, Claude Code), без опыта, удалённо!",
            },
        ]
        params = FilterParams(
            use_keywords=True,
            smart_antispam=True,
            deduplicate=True,
            plus_raw="python, claude",
            minus_raw="senior, middle",
        )
        res = filter_and_rank_posts(sample_posts, params)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["url"], "https://t.me/ch2/99")

    def test_sort_modes_date_score_and_fresh(self) -> None:
        posts = [
            {
                "date": "2026-12-05 10:00",
                "source": "@old",
                "kind": "Канал",
                "url": "https://t.me/old/1",
                "text": "Вакансия Python разработчик, Claude Code",
            },
            {
                "date": "2026-12-14 09:00",
                "source": "@mid",
                "kind": "Канал",
                "url": "https://t.me/mid/1",
                "text": "Вакансия Python, удалённо",
            },
            {
                "date": "2026-12-15 09:00",
                "source": "@new",
                "kind": "Канал",
                "url": "https://t.me/new/1",
                "text": "Вакансия: специалист, условия по договоренности",
            },
        ]
        base = {
            "use_keywords": False,
            "smart_antispam": False,
            "deduplicate": False,
        }
        now = datetime(2026, 12, 15, 12, 0)

        by_date = filter_and_rank_posts(posts, FilterParams(sort_mode="date", **base))
        self.assertEqual(
            [p["url"] for p in by_date],
            ["https://t.me/new/1", "https://t.me/mid/1", "https://t.me/old/1"],
        )

        by_score = filter_and_rank_posts(posts, FilterParams(sort_mode="score", **base))
        self.assertEqual(
            [p["url"] for p in by_score],
            ["https://t.me/old/1", "https://t.me/mid/1", "https://t.me/new/1"],
        )

        by_fresh = filter_and_rank_posts(
            posts, FilterParams(sort_mode="fresh", **base), now=now
        )
        self.assertEqual(
            [p["url"] for p in by_fresh],
            ["https://t.me/mid/1", "https://t.me/new/1", "https://t.me/old/1"],
        )

    def test_fresh_sort_does_not_lift_empty_new_posts(self) -> None:
        posts = [
            {
                "date": "2026-12-11 10:00",
                "source": "@old",
                "kind": "Канал",
                "url": "https://t.me/old/2",
                "text": "Вакансия Python, автоматизация, удалённо",
            },
            {
                "date": "2026-12-15 09:00",
                "source": "@new",
                "kind": "Канал",
                "url": "https://t.me/new/2",
                "text": "Вакансия: специалист, условия по договоренности",
            },
        ]
        res = filter_and_rank_posts(
            posts,
            FilterParams(
                sort_mode="fresh",
                use_keywords=False,
                smart_antispam=False,
                deduplicate=False,
            ),
            now=datetime(2026, 12, 15, 12, 0),
        )
        self.assertEqual(
            [p["url"] for p in res],
            ["https://t.me/old/2", "https://t.me/new/2"],
        )

    def test_keyword_matching_normalizes_and_respects_word_boundaries(self) -> None:
        self.assertEqual(normalize_text("Ёлка —  Тест"), "елка - тест")
        posts = [
            {
                "date": "2026-12-15 10:00",
                "source": "@ch",
                "kind": "Канал",
                "url": "https://t.me/ch/1",
                "text": "Наш email: hr@example.com, работа в России",
            },
            {
                "date": "2026-12-15 11:00",
                "source": "@ch",
                "kind": "Канал",
                "url": "https://t.me/ch/2",
                "text": "Ищем AI-агента и ИИ-разработчика",
            },
        ]
        res = filter_and_rank_posts(
            posts,
            FilterParams(
                use_keywords=True,
                smart_antispam=False,
                deduplicate=False,
                plus_raw="ai, ии",
                minus_raw="",
            ),
        )
        self.assertEqual([p["url"] for p in res], ["https://t.me/ch/2"])
        self.assertEqual(res[0]["matched"], "ai, ии")

    def test_minus_keywords_ignore_negation_and_growth_context(self) -> None:
        posts = [
            {
                "date": "2026-12-15 10:00",
                "source": "@ch",
                "kind": "Канал",
                "url": "https://t.me/ch/1",
                "text": (
                    "Вакансия Junior Python: рост до middle, "
                    "ментор senior, без senior-нагрузки, удалённо"
                ),
            },
            {
                "date": "2026-12-15 11:00",
                "source": "@ch",
                "kind": "Канал",
                "url": "https://t.me/ch/2",
                "text": "Вакансия Senior Python-разработчик, удалённо",
            },
        ]
        res = filter_and_rank_posts(
            posts,
            FilterParams(
                use_keywords=True,
                smart_antispam=False,
                deduplicate=False,
                plus_raw="python",
                minus_raw="senior, middle",
            ),
        )
        self.assertEqual([p["url"] for p in res], ["https://t.me/ch/1"])

    def test_smart_antispam_accepts_short_vacancies_and_rejects_news(self) -> None:
        self.assertFalse(
            is_ad_or_non_vacancy("Junior Python-разработчик, удалённо, @hrteam")
        )
        self.assertFalse(
            is_ad_or_non_vacancy("Python-разработчик, удалённо, 80 000 ₽")
        )
        self.assertTrue(is_ad_or_non_vacancy("Python, @hrteam"))
        self.assertTrue(
            is_ad_or_non_vacancy(
                "Новость: NVIDIA выпустила новый мобильный чип для LLM и Python."
            )
        )

    def test_smart_antispam_checks_bot_start_links_context(self) -> None:
        promo = "Вакансия! Переходи в бота: https://t.me/job_bot?start=123"
        self.assertTrue(is_ad_or_non_vacancy(promo))

        detailed = (
            "Вакансия Python-разработчик, удалённо. Обязанности: парсить сайты. "
            "Требования: Python. Отклик через бот: https://t.me/job_bot?start=123"
        )
        self.assertFalse(is_ad_or_non_vacancy(detailed))

        promo_with_details = (
            "Вакансия! Бесплатный курс, обязанности и требования, "
            "бот: https://t.me/job_bot?start=1"
        )
        self.assertTrue(is_ad_or_non_vacancy(promo_with_details))

    def test_dedup_ignores_noise_and_prefers_starred_or_newer(self) -> None:
        noisy = (
            "Вакансия Junior Python, удалённо\n"
            "#вакансия #python\n"
            "Подписывайтесь на канал с вакансиями!"
        )
        clean = "Вакансия Junior Python, удаленно"
        self.assertEqual(fingerprint_text(noisy), fingerprint_text(clean))

        old = {
            "date": "2026-12-15 10:00",
            "source": "@ch",
            "kind": "Канал",
            "url": "https://t.me/ch/1",
            "text": "Вакансия Junior Python, удалённо",
        }
        new = {
            "date": "2026-12-16 10:00",
            "source": "@ch",
            "kind": "Канал",
            "url": "https://t.me/ch/2",
            "text": "Вакансия Junior Python, удалённо",
        }
        base = {
            "use_keywords": False,
            "smart_antispam": False,
            "deduplicate": True,
        }
        fresher = filter_and_rank_posts(
            [old, new], FilterParams(sort_mode="score", **base)
        )
        self.assertEqual([p["url"] for p in fresher], ["https://t.me/ch/2"])

        starred = filter_and_rank_posts(
            [old, new],
            FilterParams(
                sort_mode="score",
                starred_keys={"https://t.me/ch/1"},
                **base,
            ),
        )
        self.assertEqual([p["url"] for p in starred], ["https://t.me/ch/1"])

    def test_read_env_dict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_p = Path(tmp) / ".env"
            env_p.write_text("# comment\nTG_API_ID=12345\nLOG_LEVEL='DEBUG'\n", encoding="utf-8")
            parsed = read_env_dict(env_p)
            self.assertEqual(parsed["TG_API_ID"], "12345")
            self.assertEqual(parsed["LOG_LEVEL"], "DEBUG")

    def test_normalize_hh_custom_queries(self) -> None:
        raw = [
            {"title": "  Python  ", "query": " NAME:(Python) "},
            {"title": "", "query": "LLM"},
            {"title": "Дубль", "query": "NAME:(Python)"},
            {"title": "Пусто", "query": "   "},
            "не словарь",
        ]
        self.assertEqual(
            normalize_hh_custom_queries(raw),
            [
                {"title": "Python", "query": "NAME:(Python)"},
                {"title": "Мой запрос 2", "query": "LLM"},
            ],
        )
        self.assertEqual(normalize_hh_custom_queries(None), [])
        self.assertEqual(normalize_hh_custom_queries("строка"), [])

    def test_merge_hh_queries(self) -> None:
        defaults = [("Встроенный", "NAME:(Python)")]
        self.assertEqual(
            merge_hh_queries(defaults, [{"title": "Свой", "query": "LLM"}]),
            [{"title": "Свой", "query": "LLM"}],
        )
        self.assertEqual(
            merge_hh_queries(
                defaults,
                None,
                [{"title": "Старый", "query": "LLM"}],
            ),
            [
                {"title": "Встроенный", "query": "NAME:(Python)"},
                {"title": "Старый", "query": "LLM"},
            ],
        )
        self.assertEqual(
            merge_hh_queries(
                defaults,
                None,
                [{"title": "Дубль", "query": "NAME:(Python)"}],
            ),
            [{"title": "Встроенный", "query": "NAME:(Python)"}],
        )
        self.assertEqual(merge_hh_queries(defaults, [], []), [])


if __name__ == "__main__":
    unittest.main()
