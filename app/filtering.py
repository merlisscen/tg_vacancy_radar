"""Логика фильтрации, антиспама, дедупликации и расчёта релевантности вакансий."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.config import AD_AND_RESUME_JUNK, VACANCY_SIGNALS
from app.parser_utils import fingerprint_text, post_uid

_DASH_RE = re.compile(r"[\u2012-\u2015\u2212]")
_SPACE_RE = re.compile(r"\s+")
_ALNUM_CLASS = "a-zа-яё0-9"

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
    "ai",
    "ии",
    "it",
    "ит",
    "ml",
    "cv",
    "bi",
    "ui",
    "ux",
    "pm",
    "ba",
    "rpa",
    "php",
    "seo",
    "smm",
    "ceo",
    "cto",
    "зп",
    "ип",
    "тз",
    "гпх",
    "vibe",
    "middle",
    "техлид",
})

_ROLE_OR_GRADE_MINUS = frozenset({
    "senior",
    "сеньор",
    "синьор",
    "middle",
    "мидл",
    "миддл",
    "team lead",
    "тимлид",
    "tech lead",
    "техлид",
    "staff",
    "principal",
    "архитектор",
    "architect",
    "руководитель",
    "директор",
})

_NEGATION_PREFIX_RE = re.compile(
    r"(?:^|[\s(\[/])(?:без|не|нет|кроме|никаких|никакого)\s+$"
)
_SAFE_ROLE_PREFIX_RE = re.compile(
    r"(?:^|[\s(\[/])(?:"
    r"до\s+"
    r"|(?:рост|выраст\w*|переход|перейти|развитие|повышение|грейд)\s+(?:до|в)\s+"
    r"|(?:junior|джун)\+?\s*[/\-]\s*"
    r"|(?:ментор|наставник)[\s:-]+"
    r"|под\s+руководством\s+"
    r"|ревью\s+от\s+"
    r"|(?:вместе|рядом|в\s+паре)\s+с\s+"
    r"|в\s+команде\s+(?:с\s+|есть\s+|работа\w*\s+)?"
    r")$"
)

_FIT_SALARY_RE = re.compile(
    rf"(?<![{_ALNUM_CLASS}])(?:"
    r"(?:[5-9]\d|1[0-5]\d)\s?000"
    r"|(?:[5-9]\d|1[0-5]\d)\s?(?:к|k|тыс\.?)"
    r"|[$€]\s?(?:[6-9]\d{2}|1\d{3})"
    rf")(?![{_ALNUM_CLASS}])"
)
_SALARY_SIGNAL_RE = re.compile(
    rf"(?<![{_ALNUM_CLASS}])(?:"
    r"\d{2,3}\s?000"
    r"|\d{2,3}\s?(?:к|k|тыс\.?)"
    r"|[$€]\s?\d{3,5}"
    r"|\d{3,5}\s?(?:[$€]|usd|eur|₽|руб\.?)"
    rf")(?![{_ALNUM_CLASS}])"
)
_CONTACT_SIGNAL_RE = re.compile(
    rf"(?<![{_ALNUM_CLASS}._-])@[a-z0-9_]{{4,}}"
    r"|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}"
    r"|https?://|t\.me/"
)

_HARD_AD_SIGNALS = ("erid=", "#реклама", "о рекламодателе")
_PROMO_BOT_HINTS = (
    "бесплатный курс",
    "бесплатный урок",
    "бесплатное обучение",
    "бесплатный гайд",
    "вебинар",
    "гайд",
    "марафон",
    "интенсив",
    "подарок",
    "забирай",
    "скидк",
    "промокод",
)
_DEEP_VACANCY_SIGNALS = (
    "обязанности",
    "чем предстоит",
    "требования",
    "условия",
    "вилка",
    "оклад",
    "мы предлагаем",
)
_FORMAT_SIGNALS = (
    "удален",
    "remote",
    "из дома",
    "дистанцион",
    "гибрид",
    "фуллтайм",
    "фулл-тайм",
    "full-time",
    "fulltime",
    "парт-тайм",
    "part-time",
    "5/2",
    "полная занятость",
    "частичная занятость",
    "проектная занятость",
    "гибкий график",
    "свободный график",
)
_ROLE_SIGNALS = (
    "junior",
    "джун",
    "intern",
    "trainee",
    "стажер",
    "разработчик",
    "программист",
    "вайбкод",
    "инженер",
    "специалист",
    "аналитик",
    "тестировщик",
    "sdet",
    "ассистент",
    "автоматизатор",
    "интегратор",
    "саппорт",
    "оператор",
    "developer",
    "engineer",
    "support",
)
_JOB_DETAIL_SIGNALS = (
    "задачи",
    "стек",
    "без опыта",
    "навыки",
    "будет плюсом",
    "предлагаем",
    "тестовое",
    "собеседован",
    "оформление",
    "выплаты",
    "на руки",
    "gross",
    "гпх",
    "самозанят",
    "тк рф",
)

_WORD_BOUND_RE_CACHE: dict[str, re.Pattern[str]] = {}
_KW_NORM_CACHE: dict[str, str] = {}
_SORT_MODES = ("score", "date", "fresh")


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


def normalize_text(text: str) -> str:
    """Приводит текст к единому виду: нижний регистр, ё -> е, тире -> дефис."""
    out = text.lower().replace("ё", "е")
    out = _DASH_RE.sub("-", out)
    return _SPACE_RE.sub(" ", out)


def _normalize_kw(kw: str) -> str:
    cached = _KW_NORM_CACHE.get(kw)
    if cached is not None:
        return cached
    norm = normalize_text(kw).strip()
    if len(_KW_NORM_CACHE) < 4096:
        _KW_NORM_CACHE[kw] = norm
    return norm


def _get_kw_pattern(kw_norm: str) -> re.Pattern[str]:
    pat = _WORD_BOUND_RE_CACHE.get(kw_norm)
    if pat is None:
        left = rf"(?<![{_ALNUM_CLASS}])" if kw_norm[0].isalnum() else ""
        right = (
            rf"(?![{_ALNUM_CLASS}])"
            if kw_norm in _WHOLE_WORD_KEYWORDS and kw_norm[-1].isalnum()
            else ""
        )
        pat = re.compile(f"{left}{re.escape(kw_norm)}{right}")
        _WORD_BOUND_RE_CACHE[kw_norm] = pat
    return pat


def _kw_matches_norm(kw_norm: str, norm_text: str) -> bool:
    if not kw_norm or kw_norm not in norm_text:
        return False
    if kw_norm[0].isalnum() or kw_norm in _WHOLE_WORD_KEYWORDS:
        return _get_kw_pattern(kw_norm).search(norm_text) is not None
    return True


def _kw_matches(kw: str, low_text: str) -> bool:
    """Проверяет ключевое слово с учётом ё/е и границ слов."""
    return _kw_matches_norm(_normalize_kw(kw), normalize_text(low_text))


def _minus_matches_norm(kw_norm: str, norm_text: str) -> bool:
    """Проверяет минус-слово, игнорируя отрицания и контекст роста/менторства."""
    if not kw_norm or kw_norm not in norm_text:
        return False
    pat = _get_kw_pattern(kw_norm)
    is_role = kw_norm in _ROLE_OR_GRADE_MINUS
    for match in pat.finditer(norm_text):
        prefix = norm_text[max(0, match.start() - 40) : match.start()]
        if _NEGATION_PREFIX_RE.search(prefix):
            continue
        if is_role and _SAFE_ROLE_PREFIX_RE.search(prefix):
            continue
        return True
    return False


def _calc_fit_score_norm(norm_text: str, matched_count: int) -> int:
    score = min(4, matched_count)
    if any(
        _kw_matches_norm(w, norm_text)
        for w in (
            "без опыта",
            "стажер",
            "стажировк",
            "junior",
            "джун",
            "intern",
            "trainee",
            "начинающ",
        )
    ):
        score += 4
    if any(
        _kw_matches_norm(w, norm_text)
        for w in ("удален", "remote", "из дома", "дистанцион")
    ):
        score += 3
    if any(
        _kw_matches_norm(w, norm_text)
        for w in (
            "вайбкод",
            "вайб-код",
            "вайб код",
            "vibecod",
            "vibe cod",
            "vibe-cod",
            "vibe",
            "claude",
            "cursor",
            "codex",
            "opencode",
            "ии-агент",
            "ai-агент",
            "ai агент",
            "ии агент",
        )
    ):
        score += 4
    if any(
        _kw_matches_norm(w, norm_text)
        for w in ("python", "питон", "автоматиз", "парсер", "парсинг", "бот")
    ):
        score += 2
    if _FIT_SALARY_RE.search(norm_text):
        score += 1
    return score


def calc_fit_score(low_text: str, matched_count: int) -> int:
    """Начисляет баллы релевантности под профиль Junior + Remote + AI/Python."""
    return _calc_fit_score_norm(normalize_text(low_text), matched_count)


def _is_ad_or_non_vacancy_norm(norm_text: str) -> bool:
    if any(_kw_matches_norm(s, norm_text) for s in _HARD_AD_SIGNALS):
        return True

    for junk in AD_AND_RESUME_JUNK:
        j_norm = _normalize_kw(junk)
        if j_norm == "_bot?start=":
            continue
        if _kw_matches_norm(j_norm, norm_text):
            return True

    if "_bot?start=" in norm_text:
        deep_hits = sum(
            1 for s in _DEEP_VACANCY_SIGNALS if _kw_matches_norm(s, norm_text)
        )
        has_promo = any(_kw_matches_norm(h, norm_text) for h in _PROMO_BOT_HINTS)
        if deep_hits < 2 or has_promo:
            return True

    if any(_kw_matches_norm(_normalize_kw(sig), norm_text) for sig in VACANCY_SIGNALS):
        return False

    has_salary = _SALARY_SIGNAL_RE.search(norm_text) is not None
    has_contact = _CONTACT_SIGNAL_RE.search(norm_text) is not None
    if not (has_salary or has_contact):
        return True

    weak_hits = int(has_salary) + int(has_contact)
    weak_hits += int(any(_kw_matches_norm(s, norm_text) for s in _FORMAT_SIGNALS))
    weak_hits += int(any(_kw_matches_norm(s, norm_text) for s in _ROLE_SIGNALS))
    weak_hits += int(any(_kw_matches_norm(s, norm_text) for s in _JOB_DETAIL_SIGNALS))
    return weak_hits < 3


def is_ad_or_non_vacancy(low_text: str) -> bool:
    """Возвращает True, если пост похож на рекламу курсов, резюме или новость."""
    return _is_ad_or_non_vacancy_norm(normalize_text(low_text))


def split_keywords(raw: str) -> list[str]:
    """Разбивает многострочную строку ключевых слов по запятым и переносам."""
    return [w.strip().lower() for w in re.split(r"[,\n]+", raw) if w.strip()]


def _parse_post_date(value: Any) -> datetime | None:
    """Разбирает дату поста вида «YYYY-MM-DD HH:MM» (naive UTC)."""
    try:
        return datetime.strptime(str(value)[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def _freshness_rank(score: int, date_value: Any, now: datetime) -> int:
    """Балл с бонусом за свежесть: сегодня +6, дальше -1 за каждый день."""
    dt = _parse_post_date(date_value)
    if dt is None:
        return score
    age_days = max(0, (now - dt).days)
    return score + max(0, 6 - age_days)


def _item_sort_key(
    mode: str, score: int, date_str: str, ref: datetime
) -> tuple[Any, ...]:
    if mode == "score":
        return (score, date_str)
    if mode == "date":
        return (date_str, score)
    return (_freshness_rank(score, date_str, ref), date_str, score)


def filter_and_rank_posts(
    posts: list[dict[str, Any]], params: FilterParams, *, now: datetime | None = None
) -> list[dict[str, Any]]:
    """Фильтрует массив постов по параметрам профиля и сортирует результат."""
    plus_list = list(
        dict.fromkeys(
            w for raw_w in split_keywords(params.plus_raw) if (w := _normalize_kw(raw_w))
        )
    )
    minus_list = list(
        dict.fromkeys(
            w for raw_w in split_keywords(params.minus_raw) if (w := _normalize_kw(raw_w))
        )
    )
    query = normalize_text(params.search_query).strip()

    mode = (
        params.sort_mode
        if params.sort_mode in _SORT_MODES
        else ("score" if params.sort_by_score else "date")
    )
    ref = now if now is not None else datetime.now(UTC)
    if ref.tzinfo is not None:
        ref = ref.astimezone(UTC).replace(tzinfo=None)

    best_idx_by_fp: dict[str, int] = {}
    best_rank_by_fp: dict[str, tuple[Any, ...]] = {}
    out: list[dict[str, Any]] = []

    for post in posts:
        key = post_uid(post)
        is_starred = key in params.starred_keys
        if key in params.hidden_keys and not is_starred:
            continue
        if params.only_starred and not is_starred:
            continue
        if params.hide_seen and key in params.seen_keys and not is_starred:
            continue

        p_kind = post.get("kind", "Канал")
        if params.source_mode == "Только Каналы" and p_kind != "Канал":
            continue
        if params.source_mode == "Только Чаты" and p_kind != "Чат":
            continue

        text = str(post.get("text", ""))
        norm = normalize_text(text)

        if query and query not in norm:
            continue

        if params.smart_antispam and _is_ad_or_non_vacancy_norm(norm):
            continue

        matched_tags: list[str] = []
        if params.use_keywords:
            if any(_minus_matches_norm(m, norm) for m in minus_list):
                continue
            if plus_list:
                matched_tags = [p for p in plus_list if _kw_matches_norm(p, norm)]
                if not matched_tags:
                    continue

        score = _calc_fit_score_norm(norm, len(matched_tags))
        date_str = str(post.get("date", ""))
        item = dict(post)
        item["_key"] = key
        item["_score"] = score
        item["matched"] = ", ".join(matched_tags[:4]) if matched_tags else "все подряд"

        if params.deduplicate:
            fp = fingerprint_text(text)
            if fp:
                dedup_rank = (
                    is_starred,
                    _item_sort_key(mode, score, date_str, ref),
                    len(text),
                )
                prev_idx = best_idx_by_fp.get(fp)
                if prev_idx is not None:
                    if dedup_rank > best_rank_by_fp[fp]:
                        out[prev_idx] = item
                        best_rank_by_fp[fp] = dedup_rank
                    continue
                best_idx_by_fp[fp] = len(out)
                best_rank_by_fp[fp] = dedup_rank

        out.append(item)

    out.sort(
        key=lambda x: _item_sort_key(
            mode, x["_score"], str(x.get("date", "")), ref
        ),
        reverse=True,
    )
    return out