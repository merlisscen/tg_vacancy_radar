"""Асинхронный сервис работы с Telegram API (Telethon)."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from telethon import TelegramClient, errors
from telethon.tl.functions.channels import GetFullChannelRequest
from telethon.tl.functions.messages import CheckChatInviteRequest, GetHistoryRequest
from telethon.tl.types import (
    Channel,
    Chat,
    InputChannel,
    InputPeerChannel,
    InputPeerChat,
    Message,
)

from app.config import ENTITY_CACHE_FILE, AppEnvConfig
from app.parser_utils import build_post_url, extract_hidden_urls, parse_channel_entry

MAX_WAIT_SLEEP_SEC = 60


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


def session_file_path(cfg: AppEnvConfig) -> Path:
    """Полный путь к .session-файлу с учётом TG_SESSION_NAME."""
    return cfg.session_path.with_name(cfg.session_path.name + ".session")


def build_telegram_client(cfg: AppEnvConfig) -> TelegramClient:
    """Создаёт TelegramClient с параметрами устройства из конфигурации."""
    if cfg.api_id == 2040:
        dev_model, sys_ver, app_ver = "Desktop", "Windows 11", "6.6.2 x64"
    else:
        dev_model, sys_ver, app_ver = "Windows PC", "Windows 11", "1.42.0"
    return TelegramClient(
        str(cfg.session_path),
        cfg.api_id,
        cfg.api_hash,
        device_model=dev_model,
        system_version=sys_ver,
        app_version=app_ver,
        lang_code="ru",
        system_lang_code="ru-RU",
        connection_retries=5,
        retry_delay=2,
        timeout=25,
    )


class FloodWaitAbortError(RuntimeError):
    """Выбрасывается при длительном FloodWait (> 60с) для мгновенной остановки сбора."""


@dataclass
class _CachedPeer:
    id: int
    access_hash: int
    username: str | None
    title: str
    broadcast: bool
    peer_type: str  # "channel" | "chat"

    @property
    def input_peer(self) -> InputPeerChannel | InputPeerChat:
        if self.peer_type == "channel":
            return InputPeerChannel(channel_id=self.id, access_hash=self.access_hash)
        return InputPeerChat(chat_id=self.id)


def _format_wait_duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} сек"
    mins, sec = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours} ч {mins} мин"
    return f"{mins} мин {sec} сек"


class RadarTelegramService:
    """Инкапсулирует подключение к Telethon, кэш сущностей, обход FloodWait и выгрузку постов."""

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
        self.last_flood_wait: str | None = None
        self._entity_cache: dict[str, dict[str, Any]] = {}
        self._cache_dirty: bool = False
        self._resolved_via_network: int = 0

    def _load_entity_cache(self) -> None:
        if not ENTITY_CACHE_FILE.exists():
            self._entity_cache = {}
            return
        try:
            raw = json.loads(ENTITY_CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._entity_cache = {
                    str(k): v for k, v in raw.items() if isinstance(v, dict)
                }
        except (OSError, ValueError):
            self._entity_cache = {}

    def _save_entity_cache(self) -> None:
        if not self._cache_dirty:
            return
        try:
            ENTITY_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            ENTITY_CACHE_FILE.write_text(
                json.dumps(self._entity_cache, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            self._cache_dirty = False
        except OSError:
            pass

    def _cache_store(self, cache_key: str, chat_obj: Any) -> None:
        if isinstance(chat_obj, Channel):
            ah = int(getattr(chat_obj, "access_hash", 0) or 0)
            if ah == 0:
                return
            self._entity_cache[cache_key] = {
                "peer_type": "channel",
                "id": int(chat_obj.id),
                "access_hash": ah,
                "username": getattr(chat_obj, "username", None),
                "title": str(getattr(chat_obj, "title", "") or ""),
                "broadcast": bool(getattr(chat_obj, "broadcast", False)),
            }
            self._cache_dirty = True
        elif isinstance(chat_obj, Chat):
            self._entity_cache[cache_key] = {
                "peer_type": "chat",
                "id": int(chat_obj.id),
                "access_hash": 0,
                "username": None,
                "title": str(getattr(chat_obj, "title", "") or ""),
                "broadcast": False,
            }
            self._cache_dirty = True

    def _cache_store_peer(self, cache_key: str, peer: _CachedPeer) -> None:
        self._entity_cache[cache_key] = {
            "peer_type": peer.peer_type,
            "id": peer.id,
            "access_hash": peer.access_hash,
            "username": peer.username,
            "title": peer.title,
            "broadcast": peer.broadcast,
        }
        self._cache_dirty = True

    def _build_client(self) -> TelegramClient:
        return build_telegram_client(self.cfg)

    async def _connect_authorized(self) -> TelegramClient:
        session_file = session_file_path(self.cfg)
        if not session_file.exists():
            raise SessionAuthError(
                f"Файл сессии не найден: {session_file}\n\n"
                "Войдите в Telegram через кнопку «🔐 Войти в Telegram» "
                "(QR-код или номер телефона) или укажите имя сессии в .env -> TG_SESSION_NAME."
            )
        client = self._build_client()
        await client.connect()
        if not await client.is_user_authorized():
            await client.disconnect()
            raise SessionAuthError(
                f"Сессия {session_file.name} не авторизована или устарела."
            )
        return client

    async def _sleep_cancellable(self, seconds: float) -> None:
        end = asyncio.get_running_loop().time() + seconds
        while not self.stop_event.is_set():
            rem = end - asyncio.get_running_loop().time()
            if rem <= 0:
                break
            await asyncio.sleep(min(0.5, rem))

    async def _handle_flood_wait(self, fw: errors.FloodWaitError, context: str) -> None:
        raw_sec = int(getattr(fw, "seconds", 0) or 0)
        if raw_sec > MAX_WAIT_SLEEP_SEC:
            human = _format_wait_duration(raw_sec)
            msg = (
                f"Telegram включил ограничение FloodWait ({human}, {raw_sec}с) "
                f"на запросе «{context}».\n\n"
                "Сбор немедленно остановлен, чтобы не рисковать аккаунтом.\n"
                "Не запускайте парсер до окончания паузы."
            )
            self.last_flood_wait = msg
            self.on_log(f"🛑 АВАРИЙНЫЙ СТОП: FloodWait {human} ({raw_sec}с) [{context}]")
            raise FloodWaitAbortError(msg)

        wait_s = max(1, raw_sec) + 2
        self.on_log(f"[FloodWait] Короткая пауза {wait_s}с ({context})...")
        await self._sleep_cancellable(wait_s)

    async def _resolve_target(
        self, client: TelegramClient, raw: str, expected_kind: str = "Канал"
    ) -> tuple[Any, str, bool]:
        """Возвращает (chat_obj_или_CachedPeer, cache_key, из_кэша)."""
        target, invite_hash = parse_channel_entry(raw)
        if invite_hash:
            cache_key = f"inv:{invite_hash}"
        elif isinstance(target, str):
            cache_key = f"u:{target.lower()}"
        else:
            cache_key = f"id:{target}"

        # 1. Локальный JSON-кэш (0 сетевых запросов!)
        cached = self._entity_cache.get(cache_key)
        if cached:
            try:
                peer = _CachedPeer(
                    id=int(cached["id"]),
                    access_hash=int(cached.get("access_hash", 0)),
                    username=cached.get("username"),
                    title=str(cached.get("title") or raw),
                    broadcast=bool(cached.get("broadcast", False)),
                    peer_type=str(cached.get("peer_type", "channel")),
                )
                return peer, cache_key, True
            except (KeyError, TypeError, ValueError):
                self._entity_cache.pop(cache_key, None)
                self._cache_dirty = True

        # 2. Локальный SQLite-кэш сессии Telethon (без ResolveUsernameRequest)
        if isinstance(target, str):
            session_peer = None
            for candidate in (target, target.lower()):
                try:
                    session_peer = client.session.get_input_entity(candidate)
                    break
                except (ValueError, KeyError):
                    continue

            if isinstance(session_peer, InputPeerChannel) and session_peer.access_hash:
                fallback_peer = _CachedPeer(
                    id=int(session_peer.channel_id),
                    access_hash=int(session_peer.access_hash),
                    username=target,
                    title=f"@{target}",
                    broadcast=(expected_kind == "Канал"),
                    peer_type="channel",
                )
                try:
                    chat_obj = await client.get_entity(session_peer)
                    self._cache_store(cache_key, chat_obj)
                    return chat_obj, cache_key, True
                except errors.FloodWaitError as fw:
                    await self._handle_flood_wait(fw, raw)
                    self._cache_store_peer(cache_key, fallback_peer)
                    return fallback_peer, cache_key, True
                except (errors.RPCError, ValueError, OSError):
                    self._cache_store_peer(cache_key, fallback_peer)
                    return fallback_peer, cache_key, True
            elif isinstance(session_peer, InputPeerChat):
                fallback_chat = _CachedPeer(
                    id=int(session_peer.chat_id),
                    access_hash=0,
                    username=None,
                    title=raw,
                    broadcast=False,
                    peer_type="chat",
                )
                self._cache_store_peer(cache_key, fallback_chat)
                return fallback_chat, cache_key, True

        # 3. Сетевой ResolveUsernameRequest / CheckChatInviteRequest (только для новых!)
        if self._resolved_via_network > 0:
            await self._sleep_cancellable(max(self.cfg.channel_switch_delay, 2.5))

        try:
            if invite_hash:
                inv = await client(CheckChatInviteRequest(invite_hash))
                chat_obj = getattr(inv, "chat", None)
                if chat_obj is None:
                    raise RuntimeError("Аккаунт не состоит в этом закрытом чате")
            else:
                chat_obj = await client.get_entity(target)
        except errors.FloodWaitError as fw:
            await self._handle_flood_wait(fw, raw)
            if invite_hash:
                inv = await client(CheckChatInviteRequest(invite_hash))
                chat_obj = getattr(inv, "chat", None)
                if chat_obj is None:
                    raise RuntimeError("Аккаунт не состоит в этом закрытом чате")
            else:
                chat_obj = await client.get_entity(target)

        self._resolved_via_network += 1
        self._cache_store(cache_key, chat_obj)
        return chat_obj, cache_key, False

    async def discover_linked_chats(self, ch_list: list[str]) -> tuple[list[str], list[str]]:
        """Проверяет каналы и возвращает (найденные_чаты, элементы_которые_сами_чаты)."""
        self.last_flood_wait = None
        self._resolved_via_network = 0
        self._load_entity_cache()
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
                    obj, _ck, _from_cache = await self._resolve_target(client, raw, "Канал")
                    title = getattr(obj, "title", raw)
                    is_channel = isinstance(obj, Channel) or (
                        isinstance(obj, _CachedPeer) and obj.peer_type == "channel"
                    )
                    is_broadcast = bool(getattr(obj, "broadcast", False))
                    if not is_channel or not is_broadcast:
                        actually_chats.append(raw)
                        self.on_log(f"⇄ {raw} («{title}») перенесён во вкладку Чаты.")
                    else:
                        full_target = (
                            InputChannel(obj.id, obj.access_hash)
                            if isinstance(obj, _CachedPeer)
                            else obj
                        )
                        try:
                            full = await client(GetFullChannelRequest(full_target))
                        except errors.FloodWaitError as fw:
                            await self._handle_flood_wait(fw, raw)
                            full = await client(GetFullChannelRequest(full_target))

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
                                self._cache_store(f"u:{l_uname.lower()}", l_obj)
                                self.on_log(f"➕ Добавлен чат @{l_uname} ({l_title})")
                            else:
                                self.on_log(
                                    f"ℹ У «{title}» приватный чат «{l_title}» (нужно вступить)"
                                )
                except FloodWaitAbortError:
                    break
                except errors.FloodWaitError as fw:
                    try:
                        await self._handle_flood_wait(fw, raw)
                    except FloodWaitAbortError:
                        break
                except (TimeoutError, errors.RPCError, ConnectionError, OSError, ValueError, RuntimeError) as exc:
                    self.on_log(f"Пропуск {raw}: {exc}")

                if idx % 15 == 0:
                    self._save_entity_cache()
                await self._sleep_cancellable(self.cfg.channel_switch_delay)
        finally:
            self._save_entity_cache()
            await client.disconnect()

        return found_public_chats, actually_chats

    async def _fetch_single(
        self, client: TelegramClient, chat_obj: Any, actual_kind: str, label: str, task: SourceTask
    ) -> list[dict[str, Any]]:
        cutoff = datetime.now(UTC) - timedelta(days=task.days)
        entity = (
            chat_obj.input_peer
            if isinstance(chat_obj, _CachedPeer)
            else await client.get_input_entity(chat_obj)
        )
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
                await self._handle_flood_wait(fw, label)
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
            await self._sleep_cancellable(self.cfg.batch_delay)

        return collected

    async def fetch_sources(self, tasks: list[SourceTask]) -> list[dict[str, Any]]:
        """Последовательно скачивает сообщения по списку заданий каналов и чатов."""
        self.last_flood_wait = None
        self._resolved_via_network = 0
        self._load_entity_cache()
        client = await self._connect_authorized()
        fetched: list[dict[str, Any]] = []
        visited_ids: set[int] = set()
        total = len(tasks)

        try:
            self.on_log(
                f"Запуск сбора: {total} источников (в кэше ID: {len(self._entity_cache)})..."
            )
            for idx, task in enumerate(tasks, 1):
                if self.stop_event.is_set():
                    break
                self.on_progress(
                    idx, total, f"[{idx}/{total}] {task.expected_kind}: {task.raw_source}"
                )
                cache_key = ""
                from_cache = False
                try:
                    chat_obj, cache_key, from_cache = await self._resolve_target(
                        client, task.raw_source, task.expected_kind
                    )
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
                except FloodWaitAbortError:
                    break
                except errors.FloodWaitError as fw:
                    try:
                        await self._handle_flood_wait(fw, task.raw_source)
                    except FloodWaitAbortError:
                        break
                except (
                    errors.ChannelPrivateError,
                    errors.ChannelInvalidError,
                    errors.PeerIdInvalidError,
                    errors.UsernameNotOccupiedError,
                ) as exc:
                    if from_cache and cache_key in self._entity_cache:
                        self._entity_cache.pop(cache_key, None)
                        self._cache_dirty = True
                    self.on_log(f"[{idx}/{total}] Пропуск {task.raw_source}: {exc}")
                except (TimeoutError, errors.RPCError, ConnectionError, OSError, ValueError, RuntimeError) as exc:
                    self.on_log(f"[{idx}/{total}] Пропуск {task.raw_source}: {exc}")

                if idx % 15 == 0:
                    self._save_entity_cache()
                await self._sleep_cancellable(self.cfg.channel_switch_delay)
        finally:
            self._save_entity_cache()
            await client.disconnect()

        return fetched
