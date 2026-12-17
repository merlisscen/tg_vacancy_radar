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
    "@zarubezhom_jobs",
    "@foranalysts",
    "@gamedevjob",
    "@it_vakansii_jobs",
    "@vacancy_it_ulbitv",
    "@juniors_rabota_jobs",
    "@dev_connectablejobs",
    "@devjobs",
    "@jobforjunior",
    "@joboneC",
    "@Remoteit",
    "@young_june",
    "@youritjob",
    "@forproducts",
    "@young_relocate",
    "@forallqa",
    "@datasciencejobs",
    "@geekjobs",
    "@young_gamedev",
    "@csharpdevjob",
    "@ya_jobs",
    "@job_javadevs",
    "@job_python",
    "@habr_career",
    "@jobs_juniors_remote",
    "@forgamedev",
    "@job_react",
    "@jobfortm",
    "@forfrontend",
    "@opento_dev",
    "@choicy_work",
    "@devs_it",
    "@forallmobile",
    "@pythonrabota",
    "@devops_jobs_feed",
    "@backend_frontend_jobs",
    "@opento_data",
    "@digital_hr",
    "@juno_jobs",
    "@junior_designers",
    "@opento_crypto",
    "@JScript_jobs",
    "@it_interns",
    "@forcsharp",
    "@alljvmjobs",
    "@workayte",
    "@forcpp",
    "@DevZoneGD",
    "@FreeVacanciesIT",
    "@forgoandrust",
    "@jobforphp",
    "@fordevops",
    "@runello_rus_c",
    "@job_web3",
    "@bigtechjobs",
    "@Getitrussia",
    "@forpython",
    "@vakansii_it",
    "@forallsales",
    "@runello_rus_php",
    "@pythonpythonjobs",
    "@runello_rus_frontend",
    "@runello_rus_goland",
    "@runello_rus_python",
    "@runello_rus_c20",
    "@juniors_intern_developers",
    "@jc_it",
    "@frontendInterview",
    "@runello_rus_typescript",
    "@allgigs",
    "@HRTech_Jobs",
    "@runello_rus_html",
    "@runello_jobs_java",
    "@hiddengurus",
    "@itjobs_nocode",
    "@forruby",
    "@progjob",
    "@theyseeku_it",
    "@runello_rus_javascript",
    "@DevZoneJunior",
    "@it_sobes",
    "@product_work",
    "@runello_rus_mobileappdevelopment",
    "@ADina_1C",
    "@hrcpa",
    "@runello_rus_webdevelopment",
    "@runello_rus_backend",
    "@JobBoardOtus",
    "@jobs_in_it_remoute",
    "@it_vac",
    "@runello_rus_datascience",
    "@runello_jobs_analyst",
    "@puniapple_findjob",
    "@runello_jobs_erp_crm",
    "@runello_jobs_devops",
    "@runello_jobs_qa",
    "@runello_jobs_product",
    "@runello_jobs_sales",
    "@qa_jobs",
    "@javascript_jobs",
    "@devops_jobs",
    "@products_jobs",
    "@mobile_jobs",
    "@myjobit",
    "@qa_resumes",
    "@georgiaitjobs",
    "@workhrhr",
    "@distantsiya",
]

STARTER_CHATS = [
    "@injobwe",
    "@qa_jobs",
    "@python_cool",
    "@chat_zarubezhom_jobs",
    "@it_profs",
    "@r1_prem",
    "@chatjava",
]

VACANCY_SIGNALS = (
    "вакансия",
    "#вакансия",
    "ищем",
    "ищу в команду",
    "ищу разработчика",
    "ищу программиста",
    "ищу специалиста",
    "ищу инженера",
    "ищу ассистента",
    "ищу помощника",
    "ищу вайбкодера",
    "в поиске",
    "требуется",
    "требуются",
    "приглашаем в команду",
    "приглашаем на позицию",
    "приглашаем на роль",
    "ждем в команду",
    "открыта позиция",
    "позиция:",
    "роль:",
    "обязанности",
    "чем предстоит",
    "что делать",
    "задачи:",
    "требования",
    "ожидаем",
    "стек:",
    "условия",
    "формат работы",
    "занятость:",
    "опыт работы",
    "испытательный срок",
    "официальное трудоустройство",
    "тк рф",
    "договор гпх",
    "самозанят",
    "вилка",
    "оклад",
    "зп",
    "з/п",
    "отклик",
    "резюме",
    "контакт",
    "писать @",
    "пишите",
    "стажировк",
    "apply",
    "hiring",
    "responsibilities",
    "requirements",
    "youngjunior.ru",
    "geekjob.ru",
    "hh.ru",
    "career.habr.com",
    "superjob.ru",
    "getmatch.ru",
    "careerspace.app",
    "huntflow",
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
    "бесплатный вебинар",
    "бесплатный интенсив",
    "бесплатный марафон",
    "онлайн-интенсив",
    "регистрируйся на вебинар",
    "зарегистрироваться на вебинар",
    "по промокоду",
    "#ищуработу",
    "#ищу_работу",
    "#резюме",
    "#resume",
    "#opentowork",
    "open to work",
    "ищу работу",
    "ищу новую работу",
    "в поиске работы",
    "в поисках работы",
    "рассмотрю предложения",
    "рассматриваю предложения",
    "открыт к предложениям",
    "открыта к предложениям",
    "мое резюме",
    "индекс интересности:",
    "резюме в канале",
)


BUILTIN_PROFILES: dict[str, dict[str, Any]] = {
    "1. Вайбкодинг, ИИ и Автоматизация": {
        "use_kw": True,
        "plus": (
            "вайбкод, вайб-код, вайб код, vibecod, vibe cod, vibe-cod, "
            "claude, cursor, windsurf, codex, opencode, antigravity, "
            "автоматиз, ии-агент, ai-агент, ai агент, ии агент, мультиагент, "
            "нейро, llm, gpt, chatgpt, gemini, deepseek, openai, промпт, prompt, "
            "rag, mcp, n8n, make, zapier, nocode, no-code, ноукод, lowcode, low-code, "
            "интегр, внедр, ai-разраб, ai разраб, ии-разраб, ии разраб, "
            "ai-специалист, ai специалист, ии-специалист, ии специалист, "
            "ai-инженер, ai инженер, ии-инженер, ии инженер, "
            "ai-программ, ai программ, ии-программ, ии программ, "
            "ai-автомат, ии-автомат, ai-универсал, ии-универсал, ai product, "
            "ai-инструмент, ии-инструмент, ai-помощник, ии-помощник, парсер, парсинг"
        ),
        "minus": (
            "senior, сеньор, синьор, middle, мидл, миддл, team lead, тимлид, "
            "tech lead, staff, principal, архитектор, architect, "
            "руководитель отдела, руководитель проекта, руководитель направления, "
            "руководитель группы, коммерческий директор, финансовый директор, "
            "генеральный директор, исполнительный директор, арт-директор, "
            "маркетолог, менеджер по продажам, b2b-продаж, холодн, "
            "от 2 лет, от 2-3 лет, от 3 лет, от 4 лет, от 5 лет, 2-3 года, 3-6 лет, "
            "2+ года, 2+ лет, 3+ года, 3+ лет, 2+ years, 3+ years, 4+ years, 5+ years, "
            "только офис, формат работы: офис, формат работы - офис, формат: офис, "
            "строго офис, onsite, on-site, c++, golang, java-разработчик, aqa java, "
            "kotlin, swift, ios, android, pytorch, tensorflow, computer vision, "
            "крипт, казино, арбитраж, гемблинг, беттинг"
        ),
    },
    "2. Python Junior / Стажёр / Боты": {
        "use_kw": True,
        "plus": (
            "python, питон, парсер, парсинг, telethon, aiogram, telegram-бот, "
            "телеграм-бот, чат-бот, junior, джун, стажер, стажировк, intern, "
            "trainee, без опыта, начинающ, sdet, автотест, pytest, fastapi"
        ),
        "minus": (
            "senior, сеньор, синьор, #middle, middle, middle+, мидл, миддл, "
            "team lead, тимлид, tech lead, staff, principal, архитектор, architect, "
            "руководитель отдела, руководитель проекта, маркетолог, менеджер по продажам, "
            "от 2 лет, от 2-3 лет, от 3 лет, от 4 лет, 3-6 лет, 2+ года, 2+ лет, "
            "3+ года, 3+ лет, 3+ years, только офис, формат работы: офис, "
            "формат работы - офис, формат: офис, строго офис, onsite, on-site, "
            "холодн, крипт, казино, арбитраж, гемблинг"
        ),
    },
    "3. Чат-поддержка / Саппорт": {
        "use_kw": True,
        "plus": (
            "поддержк, саппорт, support, оператор чата, в чатах, без звонков, "
            "клиентский сервис, техподдержк, технический специалист, "
            "helpdesk, хелпдеск, service desk"
        ),
        "minus": (
            "холодн, исходящие звонки, исходящих звонков, обзвон, голосовой, "
            "на телефоне, senior, middle, мидл, миддл, руководитель отдела, "
            "тимлид, team lead, только офис, формат работы: офис, "
            "формат работы - офис, формат: офис, onsite, on-site, "
            "вебкам, брачное, крипт, казино, арбитраж"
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


def merge_hh_queries(
    default_queries: list[tuple[str, str]],
    saved_queries: object,
    legacy_custom_queries: object = None,
    *,
    limit: int = 100,
) -> list[dict[str, str]]:
    """Собирает полный список HH-запросов с миграцией старого формата.

    Если в настройках уже есть сохранённый полный список (`hh_queries`),
    используется он. Иначе берутся встроенные запросы плюс пользовательские
    из старого ключа `hh_custom_queries`.
    """
    if isinstance(saved_queries, list):
        return normalize_hh_custom_queries(saved_queries, limit=limit)

    merged = [{"title": title, "query": query} for title, query in default_queries]
    merged.extend(normalize_hh_custom_queries(legacy_custom_queries, limit=limit))
    return normalize_hh_custom_queries(merged, limit=limit)
