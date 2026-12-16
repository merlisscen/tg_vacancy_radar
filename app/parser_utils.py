"""Утилиты разбора ссылок Telegram/TGStat, скрытых URL и отпечатков текста."""

from __future__ import annotations

import re
from typing import Any


def parse_channel_entry(raw: str) -> tuple[str | int, str | None]:
    """Преобразует @имя, ссылку t.me или карточку TGStat в (target, invite_hash)."""
    clean = raw.strip().split("?", 1)[0].split("#", 1)[0].rstrip("/")

    m_tgstat = re.search(r"tgstat\.(?:ru|com)/channel/@([A-Za-z0-9_]{3,})", clean, re.IGNORECASE)
    if m_tgstat:
        return m_tgstat.group(1), None
    if re.search(r"tgstat\.(?:ru|com)/channel/", clean, re.IGNORECASE):
        raise ValueError("Закрытый источник TGStat без @имени (нужна t.me/+ ссылка)")

    m_inv = re.search(
        r"(?:t\.me|telegram\.me)/(?:\+|joinchat/)([A-Za-z0-9_-]+)", clean, re.IGNORECASE
    )
    if m_inv:
        return "", m_inv.group(1)

    m_priv = re.search(r"(?:t\.me|telegram\.me)/c/(\d+)", clean, re.IGNORECASE)
    if m_priv:
        return int(f"-100{m_priv.group(1)}"), None

    m_pub = re.search(
        r"(?:t\.me|telegram\.me)/(?:s/)?([A-Za-z0-9_]{3,})", clean, re.IGNORECASE
    )
    if m_pub and m_pub.group(1).lower() not in ("c", "joinchat"):
        return m_pub.group(1), None

    if re.fullmatch(r"-?\d+", clean):
        return int(clean), None

    no_spaces = clean.replace(" ", "")
    if re.fullmatch(r"@?[A-Za-z0-9_]{3,}", no_spaces):
        return no_spaces.lstrip("@"), None

    raise ValueError(f"Некорректная ссылка/юзернейм: {raw}")


def clean_source_lines(raw_text: str) -> list[str]:
    """Нормализует список каналов/чатов и удаляет дубликаты без потери порядка."""
    normalized: list[str] = []
    seen: set[str] = set()
    for line in raw_text.splitlines():
        clean = line.split("#", 1)[0].strip()
        if not clean:
            continue
        try:
            target, inv = parse_channel_entry(clean)
            if inv:
                pretty = f"https://t.me/+{inv}"
            elif isinstance(target, str):
                pretty = f"@{target}"
            else:
                pretty = str(target)
        except ValueError:
            pretty = clean

        low = pretty.lower()
        if low not in seen:
            seen.add(low)
            normalized.append(pretty)
    return normalized


def extract_hidden_urls(msg: Any, base_text: str) -> list[str]:
    """Извлекает гиперссылки из сущностей текста и inline-кнопок под постом."""
    urls: list[str] = []
    seen: set[str] = set()

    def _add(url_val: str | None) -> None:
        if not url_val:
            return
        u_clean = url_val.strip()
        if u_clean and u_clean not in seen and u_clean not in base_text:
            seen.add(u_clean)
            urls.append(u_clean)

    for ent in getattr(msg, "entities", None) or []:
        _add(getattr(ent, "url", None))

    markup = getattr(msg, "reply_markup", None)
    for row in getattr(markup, "rows", None) or []:
        for btn in getattr(row, "buttons", None) or []:
            _add(getattr(btn, "url", None))

    return urls


def build_post_url(chat_obj: Any, msg_id: int) -> str:
    """Формирует прямую ссылку на сообщение в публичном или приватном канале/чате."""
    uname = getattr(chat_obj, "username", None)
    if uname:
        return f"https://t.me/{uname}/{msg_id}"
    cid = str(getattr(chat_obj, "id", "")).lstrip("-")
    if cid.startswith("100") and len(cid) > 5:
        cid = cid[3:]
    return f"https://t.me/c/{cid}/{msg_id}" if cid else ""


_HASHTAG_TOKEN_RE = re.compile(r"#[a-zа-яё0-9_]+", re.IGNORECASE)
_ALNUM_RE = re.compile(r"[a-zа-яё0-9]")
_BOILERPLATE_LINE_RE = re.compile(
    r"(?:подпис\w*\s+на|прислать\s+ваканс|разместить\s+ваканс"
    r"|опубликовать\s+ваканс|больше\s+вакансий|канал\s+с\s+ваканси"
    r"|бот\s+для\s+размещения)",
    re.IGNORECASE,
)


def _is_noise_line(line: str) -> bool:
    stripped = _HASHTAG_TOKEN_RE.sub("", line)
    if _ALNUM_RE.search(stripped) is None:
        return True
    return len(line) < 180 and _BOILERPLATE_LINE_RE.search(line) is not None


def fingerprint_text(text: str) -> str:
    """Строит нормализованный отпечаток текста для отсечения репостов-дублей."""
    body = text.split("[Вшитые ссылки]:", 1)[0].lower().replace("ё", "е")
    lines = [
        clean
        for raw_line in body.splitlines()
        if (clean := raw_line.strip()) and not _is_noise_line(clean)
    ]
    cleaned = "\n".join(lines) if lines else body
    norm = re.sub(r"\W+", "", cleaned)
    return norm[:260]


def post_uid(post: dict[str, Any]) -> str:
    """Возвращает уникальный идентификатор поста для кэша и меток."""
    return str(post.get("url") or fingerprint_text(str(post.get("text", ""))))


_EXPORT_HEADER_RE = re.compile(
    r"^###\s*\[\d+\]\s*Балл:\s*\d+\s*\|\s*(.+)$",
    re.MULTILINE,
)


def parse_exported_txt_posts(raw_text: str) -> list[dict[str, Any]]:
    """Импортирует посты обратно из .txt файла, выгруженного приложением."""
    matches = list(_EXPORT_HEADER_RE.finditer(raw_text))
    if not matches:
        return []

    posts: list[dict[str, Any]] = []
    for idx, m in enumerate(matches):
        body_start = m.end()
        body_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_text)
        text = raw_text[body_start:body_end].strip()
        if not text:
            continue

        parts = [p.strip() for p in m.group(1).split("|")]
        source_raw = parts[0] if len(parts) >= 1 else "@imported"
        date_str = parts[1] if len(parts) >= 2 else ""
        url = parts[2] if len(parts) >= 3 else ""

        kind = "Канал"
        m_kind = re.match(r"^(.*?)\s*\((Канал|Чат)\)\s*$", source_raw)
        if m_kind:
            source = m_kind.group(1).strip()
            kind = m_kind.group(2)
        else:
            cleaned = source_raw.removeprefix("💬").strip()
            source = cleaned or "@imported"
            if source_raw.startswith("💬") or "chat" in source.lower():
                kind = "Чат"

        posts.append(
            {
                "date": date_str,
                "source": source,
                "kind": kind,
                "url": url,
                "text": text,
            }
        )
    return posts
