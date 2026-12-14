"""Логика фильтрации, антиспама, дедупликации и расчёта релевантности вакансий."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.config import AD_AND_RESUME_JUNK, VACANCY_SIGNALS
from app.parser_utils import fingerprint_text, post_uid


@dataclass
class FilterParams:
    use_keywords: bool = True
    smart_antispam: bool = True
    deduplicate: bool = True
    hide_seen: bool = False
    only_starred: bool = False
    source_mode: str = "Все"  # "Все" | "Только Каналы" | "Только Чаты"
    sort_by_score: bool = True
    sort_mode: str = ""  # "score" | "date" | "fresh"; пусто — берётся из sort_by_score
    plus_raw: str = ""
    minus_raw: str = ""
    search_query: str = ""
    seen_keys: set[str] = field(default_factory=set)
    starred_keys: set[str] = field(default_factory=set)
    hidden_keys: set[str] = field(default_factory=set)


def calc_fit_score(low_text: str, matched_count: int) -> int:
    """Начисляет баллы релевантности под профиль Junior + Remote + AI/Python."""
    score = min(4, matched_count)
    if any(
        w in low_text
        for w in ("без опыта", "стажер", "стажёр", "junior", "джун", "intern", "начинающ")
    ):
        score += 4
    if any(w in low_text for w in ("удален", "удалён", "remote", "из дома")):
        score += 3
    if any(
        w in low_text
        for w in ("вайбкод", "vibe", "claude code", "cursor", "opencode", "ии-агент", "ai-агент")
    ):
        score += 4
    if any(w in low_text for w in ("python", "питон", "автоматизац", "парсер", "бот")):
        score += 2
    if any(
        w in low_text
        for w in ("50 000", "60 000", "70 000", "80 000", "50к", "60к", "70к", "80к")
    ):
        score += 1
    return score


def is_ad_or_non_vacancy(low_text: str) -> bool:
    """Возвращает True, если пост похож на рекламу курсов, чужое резюме или обычную новость."""
    if any(junk in low_text for junk in AD_AND_RESUME_JUNK):
        return True
    return not any(sig in low_text for sig in VACANCY_SIGNALS)


_WHOLE_WORD_KEYWORDS = frozenset({
    "ios",
    "make",
    "rag",
    "mcp",
    "qa",
    "hr",
    "js",
    "ts",
    "go",
    "1c",
    "1с",
})
_WORD_BOUND_RE_CACHE: dict[str, re.Pattern[str]] = {}


def _kw_matches(kw: str, low_text: str) -> bool:
    """Проверяет ключевое слово; для коротких неоднозначных слов требует границы слова."""
    if kw in _WHOLE_WORD_KEYWORDS:
        pat = _WORD_BOUND_RE_CACHE.get(kw)
        if pat is None:
            pat = re.compile(rf"(?<![a-zа-яё0-9]){re.escape(kw)}(?![a-zа-яё0-9])")
            _WORD_BOUND_RE_CACHE[kw] = pat
        return pat.search(low_text) is not None
    return kw in low_text


def split_keywords(raw: str) -> list[str]:
    """Разбивает многострочную строку ключевых слов по запятым и переносам."""
    return [w.strip().lower() for w in re.split(r"[,\n]+", raw) if w.strip()]


_SORT_MODES = ("score", "date", "fresh")


def _parse_post_date(value: Any) -> datetime | None:
    """Разбирает дату поста вида «YYYY-MM-DD HH:MM» (naive UTC)."""
    try:
        return datetime.strptime(str(value)[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def _freshness_rank(score: int, date_value: Any, now: datetime) -> int:
    """Балл с бонусом за свежесть: сегодня +6, дальше −1 за каждый день."""
    dt = _parse_post_date(date_value)
    if dt is None:
        return score
    age_days = max(0, (now - dt).days)
    return score + max(0, 6 - age_days)


def filter_and_rank_posts(
    posts: list[dict[str, Any]], params: FilterParams, *, now: datetime | None = None
) -> list[dict[str, Any]]:
    """Фильтрует массив постов по параметрам профиля и сортирует результат."""
    plus_list = split_keywords(params.plus_raw)
    minus_list = split_keywords(params.minus_raw)
    query = params.search_query.strip().lower()

    seen_fp: set[str] = set()
    out: list[dict[str, Any]] = []

    for post in posts:
        key = post_uid(post)
        if key in params.hidden_keys and key not in params.starred_keys:
            continue
        if params.only_starred and key not in params.starred_keys:
            continue
        if params.hide_seen and key in params.seen_keys and key not in params.starred_keys:
            continue

        p_kind = post.get("kind", "Канал")
        if params.source_mode == "Только Каналы" and p_kind != "Канал":
            continue
        if params.source_mode == "Только Чаты" and p_kind != "Чат":
            continue

        text = str(post.get("text", ""))
        low = text.lower()

        if query and query not in low:
            continue

        if params.smart_antispam and is_ad_or_non_vacancy(low):
            continue

        matched_tags: list[str] = []
        if params.use_keywords:
            if any(_kw_matches(m, low) for m in minus_list):
                continue
            if plus_list:
                matched_tags = [p for p in plus_list if _kw_matches(p, low)]
                if not matched_tags:
                    continue

        if params.deduplicate:
            fp = fingerprint_text(text)
            if fp and fp in seen_fp:
                continue
            if fp:
                seen_fp.add(fp)

        score = calc_fit_score(low, len(matched_tags))
        item = dict(post)
        item["_key"] = key
        item["_score"] = score
        item["matched"] = ", ".join(matched_tags[:4]) if matched_tags else "все подряд"
        out.append(item)

    mode = params.sort_mode if params.sort_mode in _SORT_MODES else (
        "score" if params.sort_by_score else "date"
    )
    if mode == "score":
        out.sort(key=lambda x: (x["_score"], str(x.get("date", ""))), reverse=True)
    elif mode == "date":
        out.sort(key=lambda x: (str(x.get("date", "")), x["_score"]), reverse=True)
    else:
        ref = now or datetime.now(UTC).replace(tzinfo=None)
        out.sort(
            key=lambda x: (
                _freshness_rank(x["_score"], x.get("date", ""), ref),
                str(x.get("date", "")),
                x["_score"],
            ),
            reverse=True,
        )

    return out
