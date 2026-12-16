"""Фоновая авторизация Telegram через Telethon: QR-код, номер телефона и 2FA."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from collections.abc import Callable, Coroutine
from typing import Any

from telethon import TelegramClient, errors

from app.config import AppEnvConfig
from app.tg_service import build_telegram_client, session_file_path

logger = logging.getLogger(__name__)

FATAL_AUTH_ERRORS = tuple(
    cls
    for name in (
        "AuthKeyUnregisteredError",
        "SessionRevokedError",
        "AuthKeyDuplicatedError",
        "UserDeactivatedError",
        "UserDeactivatedBanError",
    )
    if (cls := getattr(errors, name, None)) is not None
)


class TelegramAuthController:
    """Управляет входом в Telegram в отдельном потоке с asyncio-циклом.

    События для UI отправляются через on_event(kind, payload). Возможные kind:
    status, session_ok, need_login, check_error, qr, code_sent, need_2fa, error, success.
    """

    def __init__(self, cfg: AppEnvConfig, on_event: Callable[[str, Any], None]) -> None:
        self.cfg = cfg
        self._on_event = on_event
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, name="tg-auth", daemon=True)
        self._client: TelegramClient | None = None
        self._phone = ""
        self._phone_code_hash = ""
        self._password_future: asyncio.Future[str] | None = None
        self._flow_task: asyncio.Task[Any] | None = None
        self._fresh_login_started = False
        self._login_completed = False
        self._closed = False
        self._thread.start()

    # --- Публичный интерфейс (вызывается из Tk-потока) ---
    def check_session(self) -> None:
        self._submit(self._check_session_wrapper())

    def start_qr_login(self) -> None:
        self._submit(self._qr_login_wrapper())

    def request_code(self, phone: str) -> None:
        self._submit(self._request_code_wrapper(phone))

    def confirm_code(self, code: str) -> None:
        self._submit(self._confirm_code_wrapper(code))

    def submit_password(self, password: str) -> None:
        try:
            self._loop.call_soon_threadsafe(self._resolve_password, password)
        except RuntimeError:
            pass

    def cancel_flow(self) -> None:
        self._submit(self._cancel_flow_async())

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True

        async def _shutdown() -> None:
            current = asyncio.current_task()
            tasks = [
                task
                for task in asyncio.all_tasks(self._loop)
                if task is not current and not task.done()
            ]
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            if self._fresh_login_started and not self._login_completed:
                await self._cleanup_fresh_login()
            else:
                await self._close_client()

        try:
            asyncio.run_coroutine_threadsafe(_shutdown(), self._loop).result(timeout=5)
        except (RuntimeError, OSError, TimeoutError) as exc:
            logger.debug("Не удалось корректно остановить auth-поток: %s", exc)
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
        except RuntimeError:
            pass
        self._thread.join(timeout=2)
        if not self._loop.is_running():
            with contextlib.suppress(RuntimeError):
                self._loop.close()

    # --- Инфраструктура ---
    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _emit(self, kind: str, payload: Any = None) -> None:
        try:
            self._on_event(kind, payload)
        except Exception as exc:  # noqa: BLE001 - сбой UI-колбэка не должен ронять поток
            logger.debug("Не удалось отправить событие авторизации %s: %s", kind, exc)

    def _submit(self, coro: Coroutine[Any, Any, Any]) -> Any:
        if self._closed:
            coro.close()
            return None
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _resolve_password(self, password: str) -> None:
        future = self._password_future
        if future is not None and not future.done():
            future.set_result(password)

    async def _cancel_active_flow(self) -> None:
        task = self._flow_task
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    def _reset_login_fields(self) -> None:
        self._phone = ""
        self._phone_code_hash = ""
        self._password_future = None

    def _remove_session_files(self) -> None:
        base = session_file_path(self.cfg)
        aux = (
            base.with_name(base.name + "-journal"),
            base.with_name(base.name + "-wal"),
            base.with_name(base.name + "-shm"),
        )
        for path in (base, *aux):
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)

    async def _connect_fresh_client(self) -> TelegramClient:
        client = build_telegram_client(self.cfg)
        self._client = client
        await client.connect()
        return client

    async def _close_client(self) -> None:
        client = self._client
        self._client = None
        if client is None:
            return
        with contextlib.suppress(Exception):
            await client.disconnect()
        with contextlib.suppress(Exception):
            session_obj = getattr(client, "session", None)
            if session_obj is not None:
                session_obj.close()

    async def _cleanup_fresh_login(self) -> None:
        await self._close_client()
        if self._fresh_login_started and not self._login_completed:
            self._remove_session_files()
        self._fresh_login_started = False
        self._reset_login_fields()

    async def _reset_login_state(self) -> None:
        await self._cancel_active_flow()
        await self._close_client()
        self._remove_session_files()
        self._reset_login_fields()
        self._fresh_login_started = True
        self._login_completed = False

    # --- Проверка существующей сессии ---
    async def _check_session_wrapper(self) -> None:
        await self._cancel_active_flow()
        if self._fresh_login_started and not self._login_completed:
            await self._cleanup_fresh_login()
        task = asyncio.current_task()
        self._flow_task = task
        try:
            await self._check_session_flow()
        finally:
            if self._flow_task is task:
                self._flow_task = None

    async def _check_session_flow(self) -> None:
        session_file = session_file_path(self.cfg)
        if not session_file.exists():
            self._emit("need_login", "Файл сессии ещё не создан.")
            return

        result: tuple[str, Any] | None = None
        client = build_telegram_client(self.cfg)
        try:
            await client.connect()
            if not await client.is_user_authorized():
                result = ("need_login", "Сессия не авторизована или устарела.")
            else:
                me = await client.get_me()
                result = ("session_ok", self._account_info(me))
        except FATAL_AUTH_ERRORS as exc:
            result = (
                "need_login",
                f"Сессия сброшена Telegram ({type(exc).__name__}). Нужен новый вход.",
            )
        except (errors.RPCError, OSError, ConnectionError, TimeoutError, ValueError) as exc:
            result = ("check_error", f"Не удалось проверить сессию: {exc}")
        except Exception as exc:  # noqa: BLE001 - любая ошибка проверки должна вернуться в UI
            result = (
                "check_error",
                f"Не удалось проверить сессию: {type(exc).__name__}: {exc}",
            )
        finally:
            with contextlib.suppress(Exception):
                await client.disconnect()
            with contextlib.suppress(Exception):
                client.session.close()

        if result is not None:
            self._emit(*result)

    @staticmethod
    def _account_info(me: Any) -> dict[str, Any]:
        first = str(getattr(me, "first_name", "") or "")
        last = str(getattr(me, "last_name", "") or "")
        username = str(getattr(me, "username", "") or "")
        name = f"{first} {last}".strip() or username or "без имени"
        if username and username != name:
            name = f"{name} (@{username})"
        return {"name": name, "id": getattr(me, "id", "")}

    # --- QR-вход ---
    async def _qr_login_wrapper(self) -> None:
        await self._reset_login_state()
        task = asyncio.current_task()
        self._flow_task = task
        try:
            await self._qr_login_flow()
        except asyncio.CancelledError:
            await self._cleanup_fresh_login()
            raise
        except Exception as exc:  # noqa: BLE001 - ошибка входа должна вернуться в UI
            await self._cleanup_fresh_login()
            self._emit("error", self._format_error(exc))
        finally:
            if self._flow_task is task:
                self._flow_task = None

    async def _qr_login_flow(self) -> None:
        client = await self._connect_fresh_client()
        qr = await client.qr_login()
        self._emit("qr", qr.url)
        while True:
            try:
                await qr.wait(timeout=30)
                break
            except TimeoutError:
                self._emit("status", "QR-код истёк, обновляю…")
                try:
                    await qr.recreate()
                except errors.SessionPasswordNeededError:
                    await self._password_flow()
                    return
                self._emit("qr", qr.url)
            except errors.SessionPasswordNeededError:
                await self._password_flow()
                return
        await self._finish_success()

    # --- Вход по номеру телефона ---
    async def _request_code_wrapper(self, phone: str) -> None:
        await self._reset_login_state()
        task = asyncio.current_task()
        self._flow_task = task
        try:
            self._phone = phone.strip()
            client = await self._connect_fresh_client()
            sent = await client.send_code_request(self._phone)
            self._phone_code_hash = str(getattr(sent, "phone_code_hash", "") or "")
            delivery_type = type(getattr(sent, "type", None)).__name__
            if "App" in delivery_type:
                message = "Код отправлен в Telegram (проверь чат Telegram и папку «Архив»)."
            elif "Sms" in delivery_type or "Firebase" in delivery_type:
                message = (
                    "Код отправлен по SMS/Firebase. Если не приходит — попробуй QR-код "
                    "или укажи свой TG_API_ID/TG_API_HASH в .env."
                )
            else:
                message = f"Код отправлен (способ доставки: {delivery_type})."
            self._emit("code_sent", {"delivery": delivery_type, "message": message})
        except asyncio.CancelledError:
            await self._cleanup_fresh_login()
            raise
        except Exception as exc:  # noqa: BLE001 - ошибка запроса кода должна вернуться в UI
            await self._cleanup_fresh_login()
            self._emit("error", self._format_error(exc))
        finally:
            if self._flow_task is task:
                self._flow_task = None

    async def _confirm_code_wrapper(self, code: str) -> None:
        if self._client is None or not self._phone_code_hash:
            self._emit("error", "Сначала запроси код по номеру телефона.")
            return
        task = asyncio.current_task()
        self._flow_task = task
        try:
            await self._confirm_code_flow(code.strip())
        except asyncio.CancelledError:
            await self._cleanup_fresh_login()
            raise
        except (
            errors.PhoneCodeInvalidError,
            errors.PhoneCodeEmptyError,
            errors.PhoneCodeExpiredError,
        ) as exc:
            self._emit("error", self._format_error(exc))
        except Exception as exc:  # noqa: BLE001 - ошибка подтверждения должна вернуться в UI
            await self._cleanup_fresh_login()
            self._emit("error", self._format_error(exc))
        finally:
            if self._flow_task is task:
                self._flow_task = None

    async def _confirm_code_flow(self, code: str) -> None:
        if not code:
            self._emit("error", "Введи код из Telegram.")
            return
        client = self._client
        if client is None:
            raise RuntimeError("Клиент Telegram не подключён")
        try:
            await client.sign_in(
                phone=self._phone,
                code=code,
                phone_code_hash=self._phone_code_hash,
            )
        except errors.SessionPasswordNeededError:
            await self._password_flow()
            return
        await self._finish_success()

    # --- 2FA и завершение ---
    async def _password_flow(self) -> None:
        while True:
            future = self._loop.create_future()
            self._password_future = future
            self._emit("need_2fa", None)
            try:
                password = await future
            finally:
                if self._password_future is future:
                    self._password_future = None

            if not password:
                self._emit("error", "Введи облачный пароль 2FA.")
                continue

            client = self._client
            if client is None:
                raise RuntimeError("Клиент Telegram не подключён")
            try:
                await client.sign_in(password=password)
            except errors.PasswordHashInvalidError:
                self._emit("error", "Неверный облачный пароль 2FA. Попробуй ещё раз.")
                continue
            break
        await self._finish_success()

    async def _finish_success(self) -> None:
        client = self._client
        if client is None:
            raise RuntimeError("Клиент Telegram не подключён")
        me = await client.get_me()
        info = self._account_info(me)
        self._login_completed = True
        self._fresh_login_started = False
        self._phone_code_hash = ""
        await self._close_client()
        self._emit("success", info)

    async def _cancel_flow_async(self) -> None:
        await self._cancel_active_flow()
        if self._fresh_login_started and not self._login_completed:
            await self._cleanup_fresh_login()

    @staticmethod
    def _format_error(exc: Exception) -> str:
        if isinstance(exc, errors.FloodWaitError):
            seconds = int(getattr(exc, "seconds", 0) or 0)
            return f"Telegram просит подождать {seconds} сек. перед повтором (FloodWait)."
        friendly = (
            ("PasswordHashInvalidError", "Неверный облачный пароль 2FA."),
            ("PhoneCodeInvalidError", "Неверный код из Telegram. Проверь цифры и попробуй снова."),
            ("PhoneCodeExpiredError", "Код истёк. Запроси новый код."),
            ("PhoneCodeEmptyError", "Введи код из Telegram."),
            ("ApiIdInvalidError", "Неверный TG_API_ID или TG_API_HASH в .env."),
            ("PhoneNumberInvalidError", "Неверный номер телефона. Укажи формат +7…"),
            ("PhoneNumberBannedError", "Этот номер заблокирован в Telegram."),
        )
        for name, message in friendly:
            cls = getattr(errors, name, None)
            if cls is not None and isinstance(exc, cls):
                return message
        if FATAL_AUTH_ERRORS and isinstance(exc, FATAL_AUTH_ERRORS):
            return (
                f"Telegram отозвал сессию ({type(exc).__name__}). "
                "Попробуй войти ещё раз, при повторе укажи свой TG_API_ID/TG_API_HASH."
            )
        if isinstance(exc, (OSError, ConnectionError, TimeoutError)):
            return f"Нет связи с Telegram: {exc}"
        return f"Ошибка авторизации: {type(exc).__name__}: {exc}"
