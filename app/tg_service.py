"""Асинхронный сервис работы с Telegram API (Telethon)."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from telethon import TelegramClient, errors
from telethon.tl.functions.channels import GetFullChannelRequest
from telethon.tl.functions.messages import CheckChatInviteRequest, GetHistoryRequest
from telethon.tl.types import Channel, Message

from app.config import AppEnvConfig
from app.parser_utils import build_post_url, extract_hidden_urls, parse_channel_entry


@dataclass(frozen=True)
class SourceTask:
    raw_source: str
    expected_kind: str  # "Канал" | "Чат"
    days: int
    limit_msgs: int
    min_len: int
    skip_replies: bool


class SessionAuthError(RuntimeError):
    """Выбрасывается, когда файл сессии Telethon отсутствует или не авторизован."""


class RadarTelegramService:
    """Инкапсулирует подключение к Telethon, обход FloodWait и выгрузку постов."""

    def __init__(
        self,
        cfg: AppEnvConfig,
        stop_event: threading.Event,
        on_log: Callable[[str], None],
        on_progress: Callable[[int, int, str], None],
    ) -> None:
        self.cfg = cfg
        self.stop_event = stop_event
        self.on_log = on_log
        self.on_progress = on_progress

    def _build_client(self) -> TelegramClient:
        if self.cfg.api_id == 2040:
            dev_model, sys_ver, app_ver = "Desktop", "Windows 11", "6.6.2 x64"
        else:
            dev_model, sys_ver, app_ver = "Windows PC", "Windows 11", "1.42.0"
        return TelegramClient(
            str(self.cfg.session_path),
            self.cfg.api_id,
            self.cfg.api_hash,
            device_model=dev_model,
            system_version=sys_ver,
            app_version=app_ver,
            lang_code="ru",
            system_lang_code="ru-RU",
            connection_retries=5,
            retry_delay=2,
            timeout=25,
        )

    async def _connect_authorized(self) -> TelegramClient:
        session_file = self.cfg.session_path.with_suffix(".session")
        if not session_file.exists():
            raise SessionAuthError(
                f"Файл сессии не найден: {session_file}\n\n"
                "Положите авторизованный .session файл в папку data/ "
                "(или укажите его имя в .env -> TG_SESSION_NAME)."
            )
        client = self._build_client()
        await client.connect()
        if not await client.is_user_authorized():
            await client.disconnect()
            raise SessionAuthError(
                f"Сессия {session_file.name} не авторизована или устарела."
            )
        return client

    @staticmethod
    async def _resolve_target(client: TelegramClient, raw: str) -> Any:
        target, invite_hash = parse_channel_entry(raw)
        if invite_hash:
            inv = await client(CheckChatInviteRequest(invite_hash))
            chat_obj = getattr(inv, "chat", None)
            if chat_obj is None:
                raise RuntimeError("Аккаунт не состоит в этом закрытом чате")
            return chat_obj
        return await client.get_entity(target)

    async def discover_linked_chats(self, ch_list: list[str]) -> tuple[list[str], list[str]]:
        """Проверяет каналы и возвращает (найденные_чаты, элементы_которые_сами_чаты)."""
        client = await self._connect_authorized()
        found_public_chats: list[str] = []
        actually_chats: list[str] = []
        total = len(ch_list)

        try:
            self.on_log(f"Ищу привязанные чаты у {total} источников...")
            for idx, raw in enumerate(ch_list, 1):
                if self.stop_event.is_set():
                    break
                self.on_progress(idx, total, f"Проверка {idx}/{total}: {raw}")
                try:
                    obj = await self._resolve_target(client, raw)
                    title = getattr(obj, "title", raw)
                    is_broadcast = bool(getattr(obj, "broadcast", False))
                    if not isinstance(obj, Channel) or not is_broadcast:
                        actually_chats.append(raw)
                        self.on_log(f"⇄ {raw} («{title}») перенесён во вкладку Чаты.")
                    else:
                        full = await client(GetFullChannelRequest(obj))
                        linked_id = getattr(full.full_chat, "linked_chat_id", None)
                        if linked_id:
                            l_obj = next(
                                (c for c in full.chats if getattr(c, "id", None) == linked_id),
                                None,
                            )
                            l_uname = getattr(l_obj, "username", None)
                            l_title = getattr(l_obj, "title", str(linked_id))
                            if l_uname:
                                found_public_chats.append(f"@{l_uname}")
                                self.on_log(f"➕ Добавлен чат @{l_uname} ({l_title})")
                            else:
                                self.on_log(
                                    f"ℹ У «{title}» приватный чат «{l_title}» (нужно вступить)"
                                )
                except errors.FloodWaitError as fw:
                    wait_s = int(fw.seconds) + 2
                    self.on_log(f"[FloodWait] Пауза {wait_s}с...")
                    await asyncio.sleep(wait_s)
                except (
                    errors.RPCError,
                    ConnectionError,
                    OSError,
                    asyncio.TimeoutError,
                    ValueError,
                    RuntimeError,
                ) as exc:
                    self.on_log(f"Пропуск {raw}: {exc}")

                await asyncio.sleep(self.cfg.channel_switch_delay)
        finally:
            await client.disconnect()

        return found_public_chats, actually_chats

    async def _fetch_single(
        self, client: TelegramClient, chat_obj: Any, actual_kind: str, label: str, task: SourceTask
    ) -> list[dict[str, Any]]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=task.days)
        entity = await client.get_input_entity(chat_obj)
        collected: list[dict[str, Any]] = []
        offset_id = 0
        scanned = 0

        while not self.stop_event.is_set() and scanned < task.limit_msgs:
            batch_limit = min(100, task.limit_msgs - scanned)
            try:
                res = await client(
                    GetHistoryRequest(
                        peer=entity,
                        offset_id=offset_id,
                        offset_date=None,
                        add_offset=0,
                        limit=batch_limit,
                        max_id=0,
                        min_id=0,
                        hash=0,
                    )
                )
            except errors.FloodWaitError as fw:
                wait_s = int(fw.seconds) + 2
                self.on_log(f"[FloodWait] Ждём {wait_s}с...")
                await asyncio.sleep(wait_s)
                continue

            items = [m for m in (getattr(res, "messages", None) or []) if getattr(m, "id", None)]
            if offset_id > 0:
                items = [m for m in items if m.id < offset_id]
            if not items:
                break

            items.sort(key=lambda m: m.id, reverse=True)
            offset_id = items[-1].id
            stop_by_date = False

            for item in items:
                scanned += 1
                dt = getattr(item, "date", None)
                if dt and dt < cutoff:
                    stop_by_date = True
                    break
                if not isinstance(item, Message):
                    continue

                if actual_kind == "Чат":
                    fwd = getattr(item, "fwd_from", None)
                    if fwd and getattr(fwd, "channel_post", None):
                        continue
                    if task.skip_replies:
                        rep = getattr(item, "reply_to", None)
                        if rep and not getattr(rep, "forum_topic", False):
                            continue

                raw_text = (getattr(item, "message", None) or "").strip()
                if len(raw_text) < task.min_len:
                    continue

                hidden_links = extract_hidden_urls(item, raw_text)
                if hidden_links:
                    links_block = "\n\n[Вшитые ссылки]:\n" + "\n".join(
                        f"- {u}" for u in hidden_links
                    )
                    full_text = raw_text + links_block
                else:
                    full_text = raw_text

                collected.append(
                    {
                        "date": dt.strftime("%Y-%m-%d %H:%M") if dt else "",
                        "source": label,
                        "kind": actual_kind,
                        "url": build_post_url(chat_obj, item.id),
                        "text": full_text,
                    }
                )

            if stop_by_date:
                break
            await asyncio.sleep(self.cfg.batch_delay)

        return collected

    async def fetch_sources(self, tasks: list[SourceTask]) -> list[dict[str, Any]]:
        """Последовательно скачивает сообщения по списку заданий каналов и чатов."""
        client = await self._connect_authorized()
        fetched: list[dict[str, Any]] = []
        visited_ids: set[int] = set()
        total = len(tasks)

        try:
            self.on_log(f"Запуск сбора: {total} источников...")
            for idx, task in enumerate(tasks, 1):
                if self.stop_event.is_set():
                    break
                self.on_progress(
                    idx, total, f"[{idx}/{total}] {task.expected_kind}: {task.raw_source}"
                )
                try:
                    chat_obj = await self._resolve_target(client, task.raw_source)
                    cid = getattr(chat_obj, "id", None)
                    if cid in visited_ids:
                        continue
                    if cid is not None:
                        visited_ids.add(cid)

                    uname = getattr(chat_obj, "username", None)
                    title = getattr(chat_obj, "title", task.raw_source)
                    label = f"@{uname}" if uname else str(title)
                    is_broadcast = bool(getattr(chat_obj, "broadcast", False))
                    actual_kind = "Канал" if is_broadcast else "Чат"

                    posts = await self._fetch_single(client, chat_obj, actual_kind, label, task)
                    fetched.extend(posts)
                    self.on_log(f"[{idx}/{total}] {label} ({actual_kind}): +{len(posts)}")
                except (
                    errors.RPCError,
                    ConnectionError,
                    OSError,
                    asyncio.TimeoutError,
                    ValueError,
                    RuntimeError,
                ) as exc:
                    self.on_log(f"[{idx}/{total}] Пропуск {task.raw_source}: {exc}")

                await asyncio.sleep(self.cfg.channel_switch_delay)
        finally:
            await client.disconnect()

        return fetched
