"""Конфигурация приложения, чтение .env и базовые профили фильтрации."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
EXPORTS_DIR = ROOT_DIR / "exports"
ENV_FILE = ROOT_DIR / ".env"

CHANNELS_FILE = DATA_DIR / "job_channels.json"
CHATS_FILE = DATA_DIR / "job_chats.json"
SETTINGS_FILE = DATA_DIR / "radar_settings.json"
CACHE_FILE = DATA_DIR / "vacancies_cache.json"
AI_PROMPT_FILE = DATA_DIR / "ai_prompt.txt"

ENTITY_CACHE_FILE = DATA_DIR / "entity_cache.json"

TGSTAT_IT_URL = "https://tgstat.ru/career"

DEFAULT_API_ID = 2040
DEFAULT_API_HASH = "b18441a1ff607e10a989891a5462e627"

STARTER_CHANNELS = [
    "@young_june",
    "@geekjobs",
    "@forpython",
    "@habr_career",
    "@distantsiya",
    "@jobforjunior",
    "@Remoteit",
    "@job_python",
    "@pythonrabota",
    "@juno_jobs",
    "@it_interns",
    "@jobs404",
]

STARTER_CHATS = [
    "@injobwe",
    "@qa_jobs",
    "@python_cool",
    "@chat_zarubezhom_jobs",
]

VACANCY_SIGNALS = (
    "вакансия",
    "#вакансия",
    "ищем",
    "в поиске",
    "требуется",
    "обязанности",
    "чем предстоит",
    "что делать",
    "требования",
    "ожидаем",
    "условия",
    "вилка",
    "оклад",
    "зп",
    "з/п",
    "отклик",
    "резюме",
    "контакт",
    "писать @",
    "пишите",
    "apply",
    "hiring",
    "responsibilities",
    "requirements",
    "youngjunior.ru",
    "geekjob.ru",
    "hh.ru",
    "talanto.work",
    "docs.google.com/forms",
    "forms.gle",
)

AD_AND_RESUME_JUNK = (
    "erid=",
    "#реклама",
    "_bot?start=",
    "о рекламодателе",
    "мама в декрете",
    "работая с телефона",
    "работать с телефона",
    "запустить бота",
    "запускай бота",
    "запускай бесплатное обучение",
    "#ищуработу",
    "#резюме",
    "#resume",
    "ищу работу:",
    "рассмотрю предложения",
    "моё резюме",
    "индекс интересности:",
    "резюме в канале",
)

BUILTIN_PROFILES: dict[str, dict[str, Any]] = {
    "1. Вайбкодинг, ИИ и Автоматизация": {
        "use_kw": True,
        "plus": (
            "вайбкод, vibe, claude, cursor, windsurf, opencode, автоматизац, "
            "ии-агент, ai-агент, ai агент, ии агент, нейро, llm, gpt, rag, mcp, "
            "n8n, make, интеграц, внедрен, ai-разработчик, ии-разработчик, "
            "ai-специалист, ии-специалист, ai product, парсер, парсинг"
        ),
        "minus": (
            "senior, сеньор, синьор, middle, мидл, миддл, team lead, тимлид, "
            "tech lead, руководитель, директор, архитектор, architect, "
            "маркетолог, менеджер по продажам, b2b-продаж, холодн, "
            "от 2 лет, от 2–3 лет, от 3 лет, от 4 лет, 3–6 лет, 2+ года, "
            "3+ года, 3+ years, коммерческого опыта в, только офис, "
            "формат работы: офис, формат работы — офис, onsite, "
            "c++, golang, java-разработчик, aqa java, kotlin, swift, ios, android, "
            "pytorch, tensorflow, computer vision, крипта, казино, арбитраж"
        ),
    },
    "2. Python Junior / Стажёр / Боты": {
        "use_kw": True,
        "plus": (
            "python, питон, парсер, парсинг, telethon, aiogram, telegram-бот, "
            "телеграм-бот, чат-бот, junior, джун, стажер, стажёр, intern, "
            "без опыта, начинающий, sdet, автотест"
        ),
        "minus": (
            "senior, сеньор, синьор, #middle, middle+, миддл, team lead, тимлид, "
            "tech lead, архитектор, architect, маркетолог, менеджер по продажам, "
            "от 2 лет, от 3 лет, 3–6 лет, 3+ года, 3+ years, "
            "только офис, формат работы: офис, onsite, холодн, крипта, казино, арбитраж"
        ),
    },
    "3. Чат-поддержка / Саппорт": {
        "use_kw": True,
        "plus": (
            "поддержк, саппорт, support, оператор чата, в чатах, без звонков, "
            "клиентский сервис, техподдержк, технический специалист"
        ),
        "minus": (
            "холодн, исходящие звонки, обзвон, голосовой, на телефоне, "
            "senior, middle, миддл, руководитель, тимлид, только офис, "
            "вебкам, брачное, крипта, казино"
        ),
    },
    "4. ВСЕ ПОСТЫ ПОДРЯД (без +/- слов)": {
        "use_kw": False,
        "plus": "",
        "minus": "",
    },
}


@dataclass(frozen=True)
class AppEnvConfig:
    api_id: int
    api_hash: str
    session_path: Path
    channel_switch_delay: float
    batch_delay: float
    log_level: str


def read_env_dict(env_path: Path = ENV_FILE) -> dict[str, str]:
    """Читает локальный .env файл без сторонних зависимостей."""
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    try:
        content = env_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        logger.debug("Не удалось прочитать .env: %s", exc)
        return values

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip().strip("'\"")
    return values


def load_env_config(env_path: Path = ENV_FILE) -> AppEnvConfig:
    """Собирает итоговую конфигурацию из переменных окружения и .env."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    file_vars = read_env_dict(env_path)

    def _get(name: str, default: str) -> str:
        return os.environ.get(name) or file_vars.get(name) or default

    raw_id = _get("TG_API_ID", str(DEFAULT_API_ID))
    try:
        api_id = int(raw_id)
    except ValueError:
        api_id = DEFAULT_API_ID

    api_hash = _get("TG_API_HASH", DEFAULT_API_HASH)
    if len(api_hash) < 16 or api_hash == "your_api_hash_here":
        api_hash = DEFAULT_API_HASH

    session_name = _get("TG_SESSION_NAME", "ayu_session").removesuffix(".session")

    try:
        ch_delay = max(0.5, float(_get("CHANNEL_SWITCH_DELAY", "1.8")))
    except ValueError:
        ch_delay = 1.8

    try:
        b_delay = max(0.05, float(_get("BATCH_DELAY", "0.25")))
    except ValueError:
        b_delay = 0.25

    log_level = _get("LOG_LEVEL", "INFO").upper()

    return AppEnvConfig(
        api_id=api_id,
        api_hash=api_hash,
        session_path=DATA_DIR / session_name,
        channel_switch_delay=ch_delay,
        batch_delay=b_delay,
        log_level=log_level,
    )


def configure_logging(level_name: str = "INFO") -> None:
    """Инициализирует стандартное логирование приложения."""
    level = getattr(logging, level_name.upper(), None)
    if not isinstance(level, int):
        level = logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def normalize_hh_custom_queries(raw: object, *, limit: int = 100) -> list[dict[str, str]]:
    """Приводит сохранённые пользовательские запросы hh.ru к безопасному списку."""
    if not isinstance(raw, list):
        return []

    queries: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw:
        if len(queries) >= limit:
            break
        if not isinstance(item, dict):
            continue
        title = item.get("title")
        query = item.get("query")
        title = title.strip() if isinstance(title, str) else ""
        query = query.strip() if isinstance(query, str) else ""
        if not query or query in seen:
            continue
        if not title:
            title = f"Мой запрос {len(queries) + 1}"
        if len(title) > 120:
            title = title[:117] + "..."
        queries.append({"title": title, "query": query})
        seen.add(query)
    return queries
