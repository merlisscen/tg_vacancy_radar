"""Офлайн-тесты хелперов авторизации Telegram (без сети и сессии)."""

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

from telethon import errors

from app.config import AppEnvConfig
from app.tg_auth import TelegramAuthController
from app.tg_service import session_file_path


class TestAuthHelpers(unittest.TestCase):
    @staticmethod
    def _cfg(session_name: str = "ayu_session") -> AppEnvConfig:
        return AppEnvConfig(
            api_id=2040,
            api_hash="x" * 32,
            session_path=Path("data") / session_name,
            channel_switch_delay=1.0,
            batch_delay=0.1,
            log_level="INFO",
        )

    def test_session_file_path_keeps_dots_and_adds_extension(self) -> None:
        self.assertEqual(
            session_file_path(self._cfg("ayu_session")).name, "ayu_session.session"
        )
        self.assertEqual(
            session_file_path(self._cfg("my.account")).name, "my.account.session"
        )

    def test_account_info_formats_name_and_username(self) -> None:
        me = SimpleNamespace(first_name="Иван", last_name="Петров", username="ivan", id=42)
        self.assertEqual(
            TelegramAuthController._account_info(me),
            {"name": "Иван Петров (@ivan)", "id": 42},
        )
        only_username = SimpleNamespace(first_name="", last_name="", username="onlyuser", id=7)
        self.assertEqual(TelegramAuthController._account_info(only_username)["name"], "onlyuser")
        empty = SimpleNamespace(first_name="", last_name="", username="", id=8)
        self.assertEqual(TelegramAuthController._account_info(empty)["name"], "без имени")

    def test_format_error_translates_known_errors(self) -> None:
        self.assertIn(
            "Неверный код",
            TelegramAuthController._format_error(errors.PhoneCodeInvalidError(request=None)),
        )
        self.assertIn(
            "облачный пароль",
            TelegramAuthController._format_error(errors.PasswordHashInvalidError(request=None)),
        )
        flood = errors.FloodWaitError(request=None, capture=17)
        self.assertIn("17 сек", TelegramAuthController._format_error(flood))
        self.assertIn(
            "Нет связи",
            TelegramAuthController._format_error(ConnectionError("boom")),
        )


if __name__ == "__main__":
    unittest.main()
