"""Графический интерфейс Tkinter для TG Vacancy Radar."""

from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import os
import queue
import re
import sys
import threading
import tkinter as tk
import webbrowser
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk
from typing import Any
from urllib.parse import urlencode

from app.config import (
    AI_PROMPT_FILE,
    BUILTIN_PROFILES,
    CACHE_FILE,
    CHANNELS_FILE,
    CHATS_FILE,
    DATA_DIR,
    EXPORTS_DIR,
    SETTINGS_FILE,
    STARTER_CHANNELS,
    STARTER_CHATS,
    TGSTAT_IT_URL,
    AppEnvConfig,
    load_env_config,
    merge_hh_queries,
    normalize_hh_custom_queries,
)
from app.export_utils import (
    build_csv_text,
    build_export_path,
    build_plain_txt,
    build_prompt_export_text,
    collect_export_runs,
    select_posts_for_export,
)
from app.filtering import FilterParams, filter_and_rank_posts
from app.parser_utils import clean_source_lines, parse_exported_txt_posts
from app.run_utils import format_run_badge, merge_posts_with_run
from app.tg_auth import TelegramAuthController
from app.tg_service import RadarTelegramService, SessionAuthError, SourceTask

logger = logging.getLogger(__name__)

SORT_SCORE_LABEL = "🔥 Сначала подходящие мне"
SORT_DATE_LABEL = "🕒 Сначала самые свежие"
SORT_FRESH_LABEL = "🆕 Новые + высокий балл"
SORT_LABELS = (SORT_SCORE_LABEL, SORT_DATE_LABEL, SORT_FRESH_LABEL)


def enable_windows_dpi() -> None:
    """Включает чёткое масштабирование шрифтов на экранах Windows с высоким DPI."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError) as exc:
            logger.debug("DPI awareness недоступен: %s", exc)


def enable_ru_hotkeys(root: tk.Tk) -> None:
    """Обеспечивает работу Ctrl+C / Ctrl+V / Ctrl+X / Ctrl+A на русской раскладке."""

    def _on_ctrl_key(event: tk.Event) -> str | None:
        if (event.keysym or "").lower() in ("c", "v", "x", "a"):
            return None
        w = event.widget
        if event.keycode == 67:
            w.event_generate("<<Copy>>")
            return "break"
        if event.keycode == 86:
            w.event_generate("<<Paste>>")
            return "break"
        if event.keycode == 88:
            w.event_generate("<<Cut>>")
            return "break"
        if event.keycode == 65:
            if isinstance(w, tk.Text):
                w.tag_add("sel", "1.0", "end-1c")
                return "break"
            if isinstance(w, (tk.Entry, ttk.Entry)):
                w.selection_range(0, "end")
                return "break"
        return None

    root.bind_all("<Control-KeyPress>", _on_ctrl_key, add="+")


HH_DEFAULT_QUERIES: list[tuple[str, str]] = [
    (
        "Вайбкодинг и ИИ-агенты (Claude Code / Cursor / Codex)",
        (
            '("Claude Code" OR Cursor OR Codex OR Windsurf OR OpenCode OR Antigravity '
            'OR Cline OR вайбкод* OR vibecod* OR "vibe coding" OR "вайб-кодер" '
            'OR "вайб-кодинг") NOT NAME:(продаж* OR менеджер OR маркетолог OR дизайнер '
            'OR SMM OR копирайтер OR контент* OR ассистент OR помощник OR руководитель '
            'OR директор OR бухгалтер OR рекрутер OR SEO OR преподаватель OR ментор '
            'OR куратор OR Senior OR Lead OR Middle OR мидл OR миддл OR сеньор '
            'OR тимлид OR ведущий OR старший OR архитектор OR Head)'
        ),
    ),
    (
        "AI-разработчики, автоматизаторы и интеграторы",
        (
            '(NAME:(автоматиз* OR интегр* OR внедрен* OR мультиагент* OR вайбкод*) '
            'OR (NAME:(AI OR ИИ) AND NAME:(разработчик OR программист OR специалист '
            'OR инженер OR универсал* OR engineer))) AND (Python OR API OR LLM OR GPT '
            'OR ChatGPT OR Claude OR n8n OR Make OR RAG OR MCP) NOT NAME:(продаж* '
            'OR менеджер OR маркетолог OR QA OR тестировщик OR аналитик OR ассистент '
            'OR помощник OR руководитель OR директор OR преподаватель OR 1С OR 1C '
            'OR Битрикс* OR ML OR Senior OR Lead OR Middle OR мидл OR сеньор OR тимлид '
            'OR ведущий OR старший OR архитектор)'
        ),
    ),
    (
        "ИИ-агенты, шлюзы, RAG и MCP на Python",
        (
            '(MCP OR RAG OR мультиагент* OR agentic OR LangChain OR LangGraph '
            'OR ((AI OR ИИ) AND агент*)) AND Python NOT (PyTorch OR TensorFlow '
            'OR "Computer Vision" OR CUDA) NOT NAME:(Senior OR Lead OR Middle OR мидл '
            'OR сеньор OR тимлид OR ведущий OR старший OR архитектор OR руководитель '
            'OR директор OR аналитик OR менеджер OR продаж* OR маркетолог OR ассистент '
            'OR помощник OR преподаватель OR ML OR "Data Scientist" OR QA OR тестировщик)'
        ),
    ),
    (
        "Автоматизация рутины, таблиц и ботов",
        (
            '(автоматиз* OR "no-code" OR "low-code" OR ноукод) AND (n8n OR Make '
            'OR Zapier OR "Google Sheets" OR "Apps Script" OR (Google AND таблиц*) '
            'OR Telegram OR бот* OR "чат-бот") AND (Python OR AI OR ИИ OR LLM OR GPT '
            'OR ChatGPT OR Claude OR нейросет*) NOT NAME:(менеджер OR маркетолог '
            'OR продаж* OR таргетолог OR SMM OR SEO OR дизайнер OR копирайтер '
            'OR аналитик OR рекрутер OR ассистент OR помощник OR руководитель '
            'OR директор OR преподаватель OR 1С OR 1C OR Битрикс* OR Senior OR Lead '
            'OR Middle OR мидл OR сеньор OR тимлид OR ведущий OR старший)'
        ),
    ),
    (
        "Junior Python, стажёры, парсеры и боты",
        (
            'NAME:(Python OR разработчик OR программист OR стажер OR junior OR младший '
            'OR intern OR trainee) AND (GPT OR ChatGPT OR Claude OR LLM OR Cursor '
            'OR нейросет* OR парс* OR бот* OR "чат-бот" OR aiogram OR telethon) '
            'NOT NAME:(Senior OR Lead OR Middle OR мидл OR сеньор OR тимлид OR ведущий '
            'OR старший OR преподаватель OR ментор OR ассистент OR менеджер '
            'OR маркетолог OR продаж* OR SMM OR дизайнер OR 1С OR 1C OR "C#" OR "C++" '
            'OR Java OR Flutter OR PHP OR Golang OR Kotlin OR Swift OR iOS OR Android '
            'OR Frontend OR фронтенд OR React OR Unity OR Битрикс*)'
        ),
    ),
    (
        "Junior QA / автотесты с Python и ИИ",
        (
            'NAME:(QA OR AQA OR SDET OR тестиров* OR автотест* OR "инженер по качеству" '
            'OR "Engineer in Test") AND (Python OR AI OR ИИ OR LLM OR ChatGPT OR Claude) '
            'AND (Junior OR стажер OR младший OR intern OR trainee OR "без опыта" '
            'OR начинающ*) NOT NAME:(Senior OR Lead OR Middle OR мидл OR сеньор '
            'OR тимлид OR ведущий OR старший OR Java OR Kotlin OR "C#" OR Swift OR iOS '
            'OR Android OR мобильн* OR 1С OR 1C OR преподаватель OR ментор)'
        ),
    ),
    (
        "Чат-поддержка в IT без холодных звонков",
        (
            'NAME:(поддержк* OR саппорт OR support OR helpdesk OR хелпдеск '
            'OR "service desk") AND (чат* OR тикет* OR "без звонков" OR текстов* '
            'OR ИИ OR AI OR вайбкод*) NOT ("холодные звонки" OR "холодных звонков" '
            'OR "исходящие звонки" OR "исходящих звонков" OR "входящие звонки" '
            'OR "прием звонков" OR "горячая линия" OR обзвон OR "колл-центр" '
            'OR "call-центр" OR "продажи по телефону" OR вебкам OR onlyfans OR брачн*) '
            'NOT NAME:(продаж* OR руководитель OR директор OR Senior OR Lead OR Middle '
            'OR старший OR ведущий OR тимлид OR L2 OR L3 OR 1С OR 1C OR Битрикс*)'
        ),
    ),
    (
        "Product Builder / AI Product (вайбкодинг и ИИ)",
        (
            '("vibe coding" OR вайбкод* OR vibecod* OR "Claude Code" OR Cursor '
            'OR Lovable OR Replit) AND NAME:("Product Builder" OR "Product Manager" '
            'OR продакт* OR "AI Product") NOT NAME:(Senior OR Lead OR Middle OR мидл '
            'OR сеньор OR руководитель OR директор OR Head OR аналитик)'
        ),
    ),
]


def build_hh_search_url(
    query: str,
    *,
    remote_only: bool = True,
    junior_exp: bool = True,
    sort_by_date: bool = True,
    area_code: str = "",
) -> str:
    """Формирует URL поиска hh.ru с нужными параметрами фильтров."""
    params: list[tuple[str, str]] = [
        ("text", query),
        ("ored_clusters", "true"),
    ]
    if area_code:
        params.append(("area", area_code))
    if remote_only:
        params.append(("work_format", "REMOTE"))
    if junior_exp:
        params.append(("experience", "noExperience"))
        params.append(("experience", "between1And3"))
    if sort_by_date:
        params.append(("order_by", "publication_time"))
    return f"https://hh.ru/search/vacancy?{urlencode(params)}"


class HHQueryEditDialog(tk.Toplevel):
    """Диалог создания или редактирования запроса hh.ru."""

    def __init__(self, parent: tk.Misc, *, title: str = "", query: str = "") -> None:
        super().__init__(parent)
        self.title("Запрос hh.ru")
        self.geometry("680x420")
        self.minsize(560, 340)
        self.transient(parent)
        self.result: tuple[str, str] | None = None

        wrap = ttk.Frame(self, padding=10)
        wrap.pack(fill=tk.BOTH, expand=True)

        ttk.Label(wrap, text="Название запроса:").pack(anchor=tk.W)
        self.title_var = tk.StringVar(value=title)
        title_entry = ttk.Entry(wrap, textvariable=self.title_var)
        title_entry.pack(fill=tk.X, pady=(2, 8))

        ttk.Label(wrap, text="Текст запроса для hh.ru:").pack(anchor=tk.W)
        self.query_txt = scrolledtext.ScrolledText(wrap, height=10, wrap=tk.WORD)
        self.query_txt.pack(fill=tk.BOTH, expand=True, pady=(2, 8))
        self.query_txt.insert("1.0", query)

        ttk.Label(
            wrap,
            text=(
                "Можно использовать операторы hh.ru: AND, OR, NOT, NAME: и кавычки "
                "для точной фразы. Например: NAME:(Python OR разработчик) "
                "AND (LLM OR ChatGPT)."
            ),
            justify=tk.LEFT,
            wraplength=620,
        ).pack(anchor=tk.W, pady=(0, 8))

        btns = ttk.Frame(wrap)
        btns.pack(fill=tk.X)
        ttk.Button(btns, text="Сохранить", command=self._on_save).pack(side=tk.RIGHT)
        ttk.Button(btns, text="Отмена", command=self.destroy).pack(side=tk.RIGHT, padx=(0, 6))

        self.bind("<Escape>", lambda _e: self.destroy())
        if title:
            self.query_txt.focus_set()
        else:
            title_entry.focus_set()
        self.grab_set()
        self.wait_window(self)

    def _on_save(self) -> None:
        title = self.title_var.get().strip()
        query = self.query_txt.get("1.0", tk.END).strip()
        if not query:
            messagebox.showwarning(
                "Пустой запрос", "Введите поисковый запрос для hh.ru.", parent=self
            )
            return
        self.result = (title, query)
        self.destroy()


class HHSearchDialog(tk.Toplevel):
    """Окно поиска по hh.ru с готовыми и пользовательскими запросами."""

    def __init__(
        self,
        parent: tk.Tk,
        *,
        queries: list[dict[str, str]] | None = None,
        on_queries_changed: Callable[[list[dict[str, str]]], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("HH.ru Поиск — готовые и свои запросы")
        self.geometry("1000x700")
        self.minsize(820, 560)
        self.transient(parent)

        self.on_queries_changed = on_queries_changed
        if queries is None:
            queries = merge_hh_queries(HH_DEFAULT_QUERIES, None)
        self.query_items: list[dict[str, str]] = normalize_hh_custom_queries(queries)
        self.queries: list[tuple[str, str]] = [
            (item["title"], item["query"]) for item in self.query_items
        ]
        self.checked: list[bool] = [True] * len(self.queries)
        self.queue_pos: int = 0

        self.var_remote = tk.BooleanVar(value=True)
        self.var_exp = tk.BooleanVar(value=True)
        self.var_sort = tk.BooleanVar(value=True)
        self.var_area = tk.StringVar(value="Пусто (без area — все регионы)")

        self._build_ui()
        self._rebuild_tree(select_idx=0)

    def _area_code(self) -> str:
        return "113" if "113" in self.var_area.get() else ""

    def _build_url_for(self, query: str) -> str:
        return build_hh_search_url(
            query,
            remote_only=self.var_remote.get(),
            junior_exp=self.var_exp.get(),
            sort_by_date=self.var_sort.get(),
            area_code=self._area_code(),
        )

    def _build_ui(self) -> None:
        wrap = ttk.Frame(self, padding=10)
        wrap.pack(fill=tk.BOTH, expand=True)

        info = ttk.LabelFrame(
            wrap, text="Как работают галочки и что проверять на hh.ru", padding=8
        )
        info.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(
            info,
            text=(
                "• Галочки ниже — это фильтры hh.ru. Стоит галочка — фильтр применяется, "
                "снята — hh показывает все варианты по этому параметру.\n"
                "• «Только удалённо»: включено — ищем только удалённую работу; выключено — "
                "на месте, гибрид и разъездной формат.\n"
                "• «Без опыта + 1–3 года»: включено — только эти два уровня; выключено — "
                "любой опыт.\n"
                "• На странице вакансии проверяйте галочку проверки компании на hh и "
                "рейтинг (не 1.0–2.0).\n"
                "• Если hh.ru подставит регион по кукам, выберите справа нужный вариант."
            ),
            justify=tk.LEFT,
            wraplength=940,
        ).pack(anchor=tk.W)

        flt = ttk.Frame(wrap)
        flt.pack(fill=tk.X, pady=(0, 8))
        ttk.Checkbutton(
            flt,
            text="Только удалённо (иначе — все форматы)",
            variable=self.var_remote,
            command=self._refresh_preview,
        ).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Checkbutton(
            flt,
            text="Опыт: без опыта + 1–3 года (иначе — любой)",
            variable=self.var_exp,
            command=self._refresh_preview,
        ).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Checkbutton(
            flt,
            text="Сортировка: по дате",
            variable=self.var_sort,
            command=self._refresh_preview,
        ).pack(side=tk.LEFT, padx=(0, 12))

        ttk.Label(flt, text="Регион:").pack(side=tk.LEFT)
        cb_area = ttk.Combobox(
            flt,
            textvariable=self.var_area,
            values=["Пусто (без area — все регионы)", "Россия целиком (area=113)"],
            state="readonly",
            width=30,
        )
        cb_area.pack(side=tk.LEFT, padx=(4, 0))
        cb_area.bind("<<ComboboxSelected>>", lambda _e: self._refresh_preview())

        tree_frame = ttk.Frame(wrap)
        tree_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
        cols = ("use", "num", "title", "query")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="browse")
        self.tree.heading("use", text="✓")
        self.tree.heading("num", text="#")
        self.tree.heading("title", text="Направление поиска")
        self.tree.heading("query", text="Поисковый запрос")
        self.tree.column("use", width=36, anchor=tk.CENTER, stretch=False)
        self.tree.column("num", width=34, anchor=tk.CENTER, stretch=False)
        self.tree.column("title", width=290, stretch=False)
        self.tree.column("query", width=520, stretch=True)

        sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._refresh_preview())
        self.tree.bind("<Double-1>", lambda _e: self._open_selected())
        self.tree.bind("<space>", self._toggle_space)
        self.tree.bind("<Button-1>", self._on_tree_click)

        manage = ttk.Frame(wrap)
        manage.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(manage, text="➕ Добавить запрос", command=self._add_query).pack(
            side=tk.LEFT
        )
        ttk.Button(manage, text="✏ Изменить", command=self._edit_query).pack(
            side=tk.LEFT, padx=(6, 0)
        )
        ttk.Button(manage, text="🗑 Удалить", command=self._delete_query).pack(
            side=tk.LEFT, padx=(6, 0)
        )
        ttk.Label(
            manage,
            text="Любой запрос можно изменить или удалить — список сохраняется в настройках.",
            foreground="gray",
        ).pack(side=tk.RIGHT)

        ttk.Label(wrap, text="Формула и итоговая ссылка выбранного запроса:").pack(anchor=tk.W)
        self.preview_txt = scrolledtext.ScrolledText(
            wrap, height=5, font=("Consolas", 9), wrap=tk.WORD
        )
        self.preview_txt.pack(fill=tk.X, pady=(2, 8))

        btns = ttk.Frame(wrap)
        btns.pack(fill=tk.X)
        ttk.Button(btns, text="🌐 Открыть выбранный", command=self._open_selected).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self.btn_next = ttk.Button(btns, text="➡ Открыть следующий", command=self._open_next)
        self.btn_next.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(
            btns,
            text="🚀 Открыть все отмеченные",
            command=self._open_all_checked,
        ).pack(side=tk.LEFT, padx=(0, 6))

        ttk.Button(btns, text="Закрыть", command=self.destroy).pack(side=tk.RIGHT)
        ttk.Button(btns, text="🔗 Копировать URL", command=self._copy_url).pack(
            side=tk.RIGHT, padx=(0, 6)
        )
        ttk.Button(btns, text="📋 Копировать формулу", command=self._copy_query).pack(
            side=tk.RIGHT, padx=(0, 6)
        )

    def _rebuild_tree(self, select_idx: int | None = None) -> None:
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        for idx, (title, query) in enumerate(self.queries):
            mark = "☑" if self.checked[idx] else "☐"
            self.tree.insert("", tk.END, iid=str(idx), values=(mark, idx + 1, title, query))

        if self.queries:
            if select_idx is None:
                select_idx = 0
            select_idx = max(0, min(select_idx, len(self.queries) - 1))
            self.tree.selection_set(str(select_idx))
            self.tree.focus(str(select_idx))
            self.tree.see(str(select_idx))

        self._refresh_preview()
        self._update_next_button()

    def _selected_idx(self) -> int:
        sel = self.tree.selection()
        if not sel:
            return 0
        try:
            idx = int(sel[0])
        except ValueError:
            return 0
        return idx if 0 <= idx < len(self.queries) else 0

    def _on_tree_click(self, event: tk.Event) -> None:
        if self.tree.identify_column(event.x) == "#1":
            iid = self.tree.identify_row(event.y)
            if iid:
                self._toggle_idx(int(iid))

    def _toggle_space(self, _event: tk.Event) -> str:
        self._toggle_idx(self._selected_idx())
        return "break"

    def _toggle_idx(self, idx: int) -> None:
        if not 0 <= idx < len(self.checked):
            return
        self.checked[idx] = not self.checked[idx]
        title, query = self.queries[idx]
        mark = "☑" if self.checked[idx] else "☐"
        self.tree.item(str(idx), values=(mark, idx + 1, title, query))

    def _refresh_preview(self) -> None:
        self.preview_txt.configure(state=tk.NORMAL)
        self.preview_txt.delete("1.0", tk.END)
        if self.queries:
            idx = self._selected_idx()
            title, query = self.queries[idx]
            url = self._build_url_for(query)
            self.preview_txt.insert(
                "1.0", f"[{idx + 1}] {title}\nЗапрос: {query}\nURL: {url}"
            )
        self.preview_txt.configure(state=tk.DISABLED)

    def _update_next_button(self) -> None:
        enabled = [i for i, flag in enumerate(self.checked) if flag]
        if not enabled:
            self.btn_next.config(text="➡ Открыть следующий")
            return
        next_idx = enabled[self.queue_pos % len(enabled)]
        self.btn_next.config(
            text=f"➡ Открыть следующий ({next_idx + 1}/{len(self.queries)})"
        )

    def _notify_queries_changed(self) -> None:
        if self.on_queries_changed is None:
            return
        self.on_queries_changed([dict(item) for item in self.query_items])

    def _add_query(self) -> None:
        dialog = HHQueryEditDialog(self)
        if not dialog.result:
            return
        title, query = dialog.result
        if any(existing_query == query for _title, existing_query in self.queries):
            messagebox.showinfo(
                "Запрос уже есть", "Такой запрос уже есть в списке.", parent=self
            )
            return
        if not title:
            title = f"Мой запрос {len(self.query_items) + 1}"
        self.query_items.append({"title": title, "query": query})
        self.queries.append((title, query))
        self.checked.append(True)
        self._notify_queries_changed()
        self._rebuild_tree(select_idx=len(self.queries) - 1)

    def _edit_query(self) -> None:
        if not self.queries:
            return
        idx = self._selected_idx()
        item = self.query_items[idx]
        dialog = HHQueryEditDialog(self, title=item["title"], query=item["query"])
        if not dialog.result:
            return
        title, query = dialog.result
        if any(
            i != idx and existing_query == query
            for i, (_title, existing_query) in enumerate(self.queries)
        ):
            messagebox.showinfo(
                "Запрос уже есть", "Такой запрос уже есть в списке.", parent=self
            )
            return
        if not title:
            title = item["title"]
        self.query_items[idx] = {"title": title, "query": query}
        self.queries[idx] = (title, query)
        self._notify_queries_changed()
        self._rebuild_tree(select_idx=idx)

    def _delete_query(self) -> None:
        if not self.queries:
            return
        idx = self._selected_idx()
        title, _query = self.queries[idx]
        if not messagebox.askyesno(
            "Удалить запрос", f"Удалить «{title}» из списка?", parent=self
        ):
            return
        del self.query_items[idx]
        del self.queries[idx]
        del self.checked[idx]
        self._notify_queries_changed()
        self._rebuild_tree(select_idx=min(idx, len(self.queries) - 1))

    def _open_selected(self) -> None:
        if not self.queries:
            return
        idx = self._selected_idx()
        _, query = self.queries[idx]
        webbrowser.open_new_tab(self._build_url_for(query))

    def _open_next(self) -> None:
        if not self.queries:
            return
        enabled = [i for i, flag in enumerate(self.checked) if flag]
        if not enabled:
            enabled = list(range(len(self.queries)))
        pos = self.queue_pos % len(enabled)
        idx = enabled[pos]
        self.tree.selection_set(str(idx))
        self.tree.focus(str(idx))
        self.tree.see(str(idx))
        self._refresh_preview()
        _, query = self.queries[idx]
        webbrowser.open_new_tab(self._build_url_for(query))

        self.queue_pos = (pos + 1) % len(enabled)
        self._update_next_button()

    def _open_all_checked(self) -> None:
        urls = [
            self._build_url_for(self.queries[i][1])
            for i, flag in enumerate(self.checked)
            if flag
        ]
        if not urls:
            messagebox.showinfo("Нет выбранных", "Отметьте хотя бы один запрос галочкой ☑.", parent=self)
            return
        for i, url in enumerate(urls):
            self.after(i * 350, lambda u=url: webbrowser.open_new_tab(u))

    def _copy_query(self) -> None:
        if not self.queries:
            return
        idx = self._selected_idx()
        self.clipboard_clear()
        self.clipboard_append(self.queries[idx][1])

    def _copy_url(self) -> None:
        if not self.queries:
            return
        idx = self._selected_idx()
        self.clipboard_clear()
        self.clipboard_append(self._build_url_for(self.queries[idx][1]))


class TelegramAuthDialog(tk.Toplevel):
    """Окно входа в Telegram по QR-коду или номеру телефона."""

    POLL_MS = 120

    def __init__(
        self,
        parent: tk.Tk,
        cfg: AppEnvConfig,
        on_success: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("Авторизация Telegram")
        self.geometry("590x760")
        self.minsize(550, 700)
        self.transient(parent)
        self._cfg = cfg
        self._on_success = on_success
        self._events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._closed = False
        self._poll_job: str | None = None
        self._code_requested = False

        self._method_var = tk.StringVar(value="qr")
        self._phone_var = tk.StringVar()
        self._code_var = tk.StringVar()
        self._password_var = tk.StringVar()

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Escape>", lambda _e: self._on_close())
        self._auth = TelegramAuthController(
            cfg, lambda kind, payload=None: self._events.put((kind, payload))
        )
        self._poll_job = self.after(self.POLL_MS, self._poll_events)
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self._auth.check_session()

    def _build_ui(self) -> None:
        wrap = ttk.Frame(self, padding=12)
        wrap.pack(fill=tk.BOTH, expand=True)

        self.status_lbl = ttk.Label(
            wrap,
            text="Проверяю сессию Telegram…",
            wraplength=545,
            justify=tk.LEFT,
            font=("Segoe UI", 10, "bold"),
        )
        self.status_lbl.pack(fill=tk.X, pady=(0, 8))

        bar = ttk.Frame(wrap)
        bar.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))
        ttk.Button(bar, text="🔄 Проверить сессию", command=self._check_session).pack(side=tk.LEFT)
        ttk.Button(bar, text="Закрыть", command=self._on_close).pack(side=tk.RIGHT)

        body = ttk.Frame(wrap)
        body.pack(fill=tk.BOTH, expand=True)
        self._body = body

        self.account_frame = ttk.LabelFrame(body, text="Текущая сессия", padding=8)
        self.account_lbl = ttk.Label(self.account_frame, text="", wraplength=510, justify=tk.LEFT)
        self.account_lbl.pack(anchor=tk.W)
        ttk.Button(
            self.account_frame,
            text="Войти под другим аккаунтом",
            command=self._confirm_relogin,
        ).pack(anchor=tk.W, pady=(8, 0))

        self.login_frame = ttk.Frame(body)
        method_row = ttk.Frame(self.login_frame)
        method_row.pack(fill=tk.X)
        ttk.Radiobutton(
            method_row,
            text="📱 QR-код",
            variable=self._method_var,
            value="qr",
            command=self._on_method_change,
        ).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Radiobutton(
            method_row,
            text="☎ Номер телефона",
            variable=self._method_var,
            value="phone",
            command=self._on_method_change,
        ).pack(side=tk.LEFT)
        ttk.Label(
            self.login_frame,
            text=(
                "QR удобнее: не нужен код из SMS/Firebase. Для входа по номеру код придёт "
                "в Telegram или по SMS в зависимости от TG_API_ID в .env."
            ),
            wraplength=540,
            justify=tk.LEFT,
            foreground="gray",
        ).pack(anchor=tk.W, pady=(4, 6))

        self.qr_frame = ttk.LabelFrame(self.login_frame, text="Вход по QR-коду", padding=8)
        ttk.Label(
            self.qr_frame,
            text=(
                "Открой Telegram на телефоне → Настройки → Устройства → "
                "Подключить устройство и отсканируй QR-код."
            ),
            wraplength=510,
            justify=tk.LEFT,
        ).pack(anchor=tk.W)
        self.qr_canvas = tk.Canvas(
            self.qr_frame,
            width=260,
            height=260,
            bg="white",
            highlightthickness=1,
            highlightbackground="#cccccc",
        )
        self.qr_canvas.pack(pady=6)
        self.qr_status_lbl = ttk.Label(
            self.qr_frame, text="Нажми «Запустить QR-вход»", wraplength=510, justify=tk.LEFT
        )
        self.qr_status_lbl.pack(anchor=tk.W)
        self.btn_qr = ttk.Button(
            self.qr_frame, text="Запустить QR-вход", command=self._start_qr
        )
        self.btn_qr.pack(anchor=tk.W, pady=(6, 0))

        self.phone_frame = ttk.LabelFrame(
            self.login_frame, text="Вход по номеру телефона", padding=8
        )
        row_phone = ttk.Frame(self.phone_frame)
        row_phone.pack(fill=tk.X)
        ttk.Label(row_phone, text="Номер (в формате +7…):").pack(side=tk.LEFT)
        self.phone_entry = ttk.Entry(row_phone, textvariable=self._phone_var, width=23)
        self.phone_entry.pack(side=tk.LEFT, padx=(6, 6))
        self.btn_send_code = ttk.Button(
            row_phone, text="Отправить код", command=self._request_code
        )
        self.btn_send_code.pack(side=tk.LEFT)
        self.phone_status_lbl = ttk.Label(
            self.phone_frame, text="", wraplength=510, justify=tk.LEFT
        )
        self.phone_status_lbl.pack(anchor=tk.W, pady=(6, 0))
        row_code = ttk.Frame(self.phone_frame)
        row_code.pack(fill=tk.X, pady=(6, 0))
        ttk.Label(row_code, text="Код из Telegram:").pack(side=tk.LEFT)
        self.code_entry = ttk.Entry(
            row_code, textvariable=self._code_var, width=12, state=tk.DISABLED
        )
        self.code_entry.pack(side=tk.LEFT, padx=(6, 6))
        self.btn_confirm_code = ttk.Button(
            row_code, text="Подтвердить код", command=self._confirm_code, state=tk.DISABLED
        )
        self.btn_confirm_code.pack(side=tk.LEFT)
        self.btn_resend_code = ttk.Button(
            self.phone_frame,
            text="Отправить код ещё раз",
            command=self._request_code,
            state=tk.DISABLED,
        )
        self.btn_resend_code.pack(anchor=tk.W, pady=(6, 0))

        self.twofa_frame = ttk.LabelFrame(body, text="Облачный пароль 2FA", padding=8)
        ttk.Label(
            self.twofa_frame,
            text="У аккаунта включена двухфакторная защита. Введи облачный пароль:",
        ).pack(anchor=tk.W)
        row_2fa = ttk.Frame(self.twofa_frame)
        row_2fa.pack(fill=tk.X, pady=(6, 0))
        self.password_entry = ttk.Entry(
            row_2fa, textvariable=self._password_var, show="*", width=28
        )
        self.password_entry.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_2fa = ttk.Button(row_2fa, text="Войти", command=self._submit_2fa)
        self.btn_2fa.pack(side=tk.LEFT)
        self.password_entry.bind("<Return>", lambda _e: self._submit_2fa())

    # --- Управление видимыми блоками ---
    def _hide_all_frames(self) -> None:
        self.account_frame.pack_forget()
        self.login_frame.pack_forget()
        self.twofa_frame.pack_forget()

    def _sync_method_frame(self) -> None:
        self.qr_frame.pack_forget()
        self.phone_frame.pack_forget()
        if self._method_var.get() == "phone":
            self.phone_frame.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        else:
            self.qr_frame.pack(fill=tk.BOTH, expand=True, pady=(4, 0))

    def _show_login(self, *, show_2fa: bool = False) -> None:
        self._hide_all_frames()
        self.login_frame.pack(fill=tk.BOTH, expand=True)
        self._sync_method_frame()
        if show_2fa:
            self.twofa_frame.pack(fill=tk.X, pady=(8, 0))

    def _show_account(self) -> None:
        self._hide_all_frames()
        self.account_frame.pack(fill=tk.X)

    def _reset_login_ui(self) -> None:
        self._code_requested = False
        self.qr_canvas.delete("all")
        self.qr_status_lbl.config(text="Нажми «Запустить QR-вход»")
        self.btn_qr.config(text="Запустить QR-вход", state=tk.NORMAL)
        self.phone_status_lbl.config(text="")
        self._code_var.set("")
        self._password_var.set("")
        self.code_entry.config(state=tk.DISABLED)
        self.btn_confirm_code.config(state=tk.DISABLED)
        self.btn_resend_code.config(state=tk.DISABLED)
        self.btn_send_code.config(state=tk.NORMAL)
        self.btn_2fa.config(state=tk.NORMAL)

    def _render_qr(self, url: str) -> None:
        self.qr_canvas.delete("all")
        try:
            import qrcode
        except ImportError:
            self.qr_status_lbl.config(
                text="Не установлен модуль qrcode. Выполни: pip install -r requirements.txt"
            )
            return
        qr = qrcode.QRCode(border=2)
        qr.add_data(url)
        qr.make(fit=True)
        matrix = qr.get_matrix()
        size = len(matrix)
        cell = max(2, 244 // size)
        offset = (260 - cell * size) // 2
        for row_idx, row in enumerate(matrix):
            for col_idx, dark in enumerate(row):
                if dark:
                    x0 = offset + col_idx * cell
                    y0 = offset + row_idx * cell
                    self.qr_canvas.create_rectangle(
                        x0, y0, x0 + cell, y0 + cell, fill="black", outline="black"
                    )

    # --- Действия пользователя ---
    def _check_session(self) -> None:
        self._reset_login_ui()
        self._hide_all_frames()
        self.status_lbl.config(text="Проверяю сессию Telegram…")
        self._auth.check_session()

    def _confirm_relogin(self) -> None:
        if not messagebox.askyesno(
            "Повторный вход",
            "Текущая сессия на этом компьютере будет заменена новой. Продолжить?",
            parent=self,
        ):
            return
        self._reset_login_ui()
        self.status_lbl.config(text="Начинаю новый вход в Telegram…")
        self._start_qr()

    def _on_method_change(self) -> None:
        self._auth.cancel_flow()
        self._reset_login_ui()
        self._show_login()
        if self._method_var.get() == "phone":
            self.status_lbl.config(text="Введи номер телефона и нажми «Отправить код».")
            self.phone_entry.focus_set()
        else:
            self.status_lbl.config(text="Нажми «Запустить QR-вход».")

    def _start_qr(self) -> None:
        self._method_var.set("qr")
        self._reset_login_ui()
        self._show_login()
        self.qr_status_lbl.config(text="Получаю QR-код…")
        self.status_lbl.config(text="Запрашиваю QR-код у Telegram…")
        self._auth.start_qr_login()

    def _request_code(self) -> None:
        phone = self._phone_var.get().strip()
        if not phone:
            messagebox.showwarning(
                "Пустой номер", "Введи номер телефона в формате +7…", parent=self
            )
            self.phone_entry.focus_set()
            return
        self._code_requested = False
        self._code_var.set("")
        self.code_entry.config(state=tk.DISABLED)
        self.btn_confirm_code.config(state=tk.DISABLED)
        self.btn_resend_code.config(state=tk.DISABLED)
        self.phone_status_lbl.config(text="Отправляю код…")
        self.status_lbl.config(text="Запрашиваю код подтверждения у Telegram…")
        self._show_login()
        self._auth.request_code(phone)

    def _confirm_code(self) -> None:
        code = self._code_var.get().strip()
        if not code:
            self.phone_status_lbl.config(text="Введи код из Telegram.")
            self.code_entry.focus_set()
            return
        self.btn_confirm_code.config(state=tk.DISABLED)
        self.status_lbl.config(text="Проверяю код…")
        self._auth.confirm_code(code)

    def _submit_2fa(self) -> None:
        password = self._password_var.get()
        if not password:
            self.status_lbl.config(text="Введи облачный пароль 2FA.")
            self.password_entry.focus_set()
            return
        self._password_var.set("")
        self.btn_2fa.config(state=tk.DISABLED)
        self.status_lbl.config(text="Проверяю пароль 2FA…")
        self._auth.submit_password(password)

    # --- События фонового контроллера ---
    def _poll_events(self) -> None:
        if self._closed:
            return
        try:
            while True:
                kind, payload = self._events.get_nowait()
                self._handle_event(kind, payload)
                if self._closed:
                    return
        except queue.Empty:
            pass
        self._poll_job = self.after(self.POLL_MS, self._poll_events)

    def _handle_event(self, kind: str, payload: Any) -> None:
        if kind == "status":
            self.status_lbl.config(text=str(payload or ""))
        elif kind == "session_ok":
            info = payload or {}
            session_name = self._cfg.session_path.name + ".session"
            self.status_lbl.config(text="✅ Вход в Telegram уже выполнен.")
            self.account_lbl.config(
                text=(
                    f"Аккаунт: {info.get('name', '')} (ID: {info.get('id', '')})\n"
                    f"Файл сессии: data/{session_name}"
                )
            )
            self._show_account()
        elif kind == "need_login":
            reason = str(payload or "")
            self.status_lbl.config(text=f"Нужен вход в Telegram: {reason}")
            if self._method_var.get() == "qr":
                self._start_qr()
            else:
                self._show_login()
                self.phone_entry.focus_set()
        elif kind == "check_error":
            self.status_lbl.config(text=f"⚠ {payload}")
            self._show_login()
        elif kind == "qr":
            self._render_qr(str(payload or ""))
            self.qr_status_lbl.config(text="Отсканируй QR-код в Telegram…")
            self.btn_qr.config(text="🔄 Обновить QR")
            self.status_lbl.config(text="Ожидаю подтверждения входа в Telegram…")
        elif kind == "code_sent":
            info = payload or {}
            self._code_requested = True
            self.phone_status_lbl.config(text=str(info.get("message", "Код отправлен.")))
            self.status_lbl.config(text="Ожидаю код из Telegram…")
            self.code_entry.config(state=tk.NORMAL)
            self.btn_confirm_code.config(state=tk.NORMAL)
            self.btn_resend_code.config(state=tk.NORMAL)
            self.code_entry.focus_set()
        elif kind == "need_2fa":
            self.status_lbl.config(text="Требуется облачный пароль 2FA.")
            self._show_login(show_2fa=True)
            self.btn_2fa.config(state=tk.NORMAL)
            self._password_var.set("")
            self.password_entry.focus_set()
        elif kind == "error":
            self.status_lbl.config(text=f"❌ {payload}")
            self.btn_qr.config(state=tk.NORMAL)
            self.btn_send_code.config(state=tk.NORMAL)
            self.btn_2fa.config(state=tk.NORMAL)
            if self._code_requested:
                self.btn_confirm_code.config(state=tk.NORMAL)
            elif self._method_var.get() == "phone":
                self.phone_status_lbl.config(text="Не удалось получить код. Попробуй ещё раз.")
            elif not self.qr_canvas.find_all():
                self.qr_status_lbl.config(text="Нажми «Запустить QR-вход» ещё раз.")
                self.btn_qr.config(text="Запустить QR-вход")
            if self.twofa_frame.winfo_manager():
                self.password_entry.focus_set()
        elif kind == "success":
            info = payload or {}
            name = str(info.get("name") or "аккаунт")
            self.status_lbl.config(text=f"✅ Вход выполнен: {name}")
            if self._on_success is not None:
                self._on_success(info)
            messagebox.showinfo(
                "Вход выполнен",
                f"Telegram: вход выполнен.\nАккаунт: {name}\nСессия сохранена в data/.",
                parent=self,
            )
            self._on_close()

    def _on_close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._poll_job is not None:
            try:
                self.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        auth = getattr(self, "_auth", None)
        if auth is not None:
            auth.close()
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class ExportDialog(tk.Toplevel):
    """Единое окно выгрузки: запуск, количество, формат, промпт и назначение."""

    def __init__(self, parent: tk.Tk, posts: list[dict[str, Any]]) -> None:
        super().__init__(parent)
        self.title("Экспорт вакансий")
        self.geometry("590x490")
        self.minsize(550, 460)
        self.transient(parent)
        self._posts = posts
        self.result: dict[str, Any] | None = None

        runs, unmarked = collect_export_runs(posts)
        self._run_keys: list[int | str | None] = [None]
        run_values = [f"Все запуски ({len(posts)} шт.)"]
        for run in runs:
            self._run_keys.append(int(run["number"]))
            run_values.append(f"{run['label']} — {run['count']} шт.")
        if unmarked:
            self._run_keys.append("unmarked")
            run_values.append(f"Без метки запуска — {unmarked} шт.")

        self._run_var = tk.StringVar(value=run_values[0])
        self._count_mode = tk.StringVar(value="all")
        self._limit_var = tk.StringVar(value="35")
        self._format_var = tk.StringVar(value="txt")
        self._prompt_var = tk.BooleanVar(value=False)
        self._dest_var = tk.StringVar(value="file")

        self._build_ui(run_values, len(posts))
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _e: self._cancel())
        self._sync_limit_entry()
        self._sync_prompt_state()
        self._update_preview()
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def _build_ui(self, run_values: list[str], total: int) -> None:
        wrap = ttk.Frame(self, padding=12)
        wrap.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            wrap,
            text=(
                f"Текущая выборка после фильтров: {total} шт. "
                "Выбери, что и в каком виде выгрузить."
            ),
            wraplength=550,
            justify=tk.LEFT,
        ).pack(fill=tk.X, pady=(0, 8))

        run_frame = ttk.LabelFrame(wrap, text="Запуск сбора", padding=6)
        run_frame.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(run_frame, text="Какой запуск:").pack(side=tk.LEFT)
        self.run_cb = ttk.Combobox(
            run_frame,
            textvariable=self._run_var,
            values=run_values,
            state="readonly",
            width=42,
        )
        self.run_cb.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0))
        self.run_cb.bind("<<ComboboxSelected>>", lambda _e: self._update_preview())

        count_frame = ttk.LabelFrame(wrap, text="Количество вакансий", padding=6)
        count_frame.pack(fill=tk.X, pady=(0, 6))
        ttk.Radiobutton(
            count_frame,
            text=f"Все, что отображается через фильтры ({total} шт.)",
            variable=self._count_mode,
            value="all",
            command=self._sync_limit_entry,
        ).pack(anchor=tk.W)
        limit_row = ttk.Frame(count_frame)
        limit_row.pack(fill=tk.X, pady=(4, 0))
        ttk.Radiobutton(
            limit_row,
            text="Первые",
            variable=self._count_mode,
            value="limit",
            command=self._on_limit_mode,
        ).pack(side=tk.LEFT)
        self.limit_entry = ttk.Entry(limit_row, textvariable=self._limit_var, width=6)
        self.limit_entry.pack(side=tk.LEFT, padx=(6, 4))
        ttk.Label(limit_row, text="шт. (напиши своё число, например 30–50)").pack(
            side=tk.LEFT
        )
        self._limit_var.trace_add("write", lambda *_a: self._update_preview())

        fmt_frame = ttk.LabelFrame(wrap, text="Формат и состав", padding=6)
        fmt_frame.pack(fill=tk.X, pady=(0, 6))
        fmt_row = ttk.Frame(fmt_frame)
        fmt_row.pack(fill=tk.X)
        ttk.Radiobutton(
            fmt_row,
            text="TXT (текст для ИИ)",
            variable=self._format_var,
            value="txt",
            command=self._on_format_change,
        ).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Radiobutton(
            fmt_row,
            text="CSV (таблица для Excel)",
            variable=self._format_var,
            value="csv",
            command=self._on_format_change,
        ).pack(side=tk.LEFT)
        self.prompt_chk = ttk.Checkbutton(
            fmt_frame,
            text="Добавить промпт для ИИ (только для TXT)",
            variable=self._prompt_var,
            command=self._update_preview,
        )
        self.prompt_chk.pack(anchor=tk.W, pady=(6, 0))

        dest_frame = ttk.LabelFrame(wrap, text="Куда", padding=6)
        dest_frame.pack(fill=tk.X, pady=(0, 6))
        ttk.Radiobutton(
            dest_frame,
            text="Сохранить файл в exports/",
            variable=self._dest_var,
            value="file",
            command=self._update_preview,
        ).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Radiobutton(
            dest_frame,
            text="Скопировать в буфер обмена",
            variable=self._dest_var,
            value="clipboard",
            command=self._update_preview,
        ).pack(side=tk.LEFT)

        self.preview_lbl = ttk.Label(
            wrap,
            text="",
            wraplength=550,
            justify=tk.LEFT,
            font=("Segoe UI", 9, "bold"),
        )
        self.preview_lbl.pack(fill=tk.X, pady=(4, 8))

        btns = ttk.Frame(wrap)
        btns.pack(fill=tk.X, pady=(8, 0))
        self.btn_export = ttk.Button(btns, text="💾 Сохранить", command=self._submit)
        self.btn_export.pack(side=tk.RIGHT)
        ttk.Button(btns, text="Отмена", command=self._cancel).pack(
            side=tk.RIGHT, padx=(0, 6)
        )

    def _sync_limit_entry(self) -> None:
        if self._count_mode.get() == "limit":
            self.limit_entry.config(state=tk.NORMAL)
        else:
            self.limit_entry.config(state=tk.DISABLED)
        self._update_preview()

    def _on_limit_mode(self) -> None:
        self.limit_entry.config(state=tk.NORMAL)
        self.limit_entry.focus_set()
        self.limit_entry.selection_clear()
        self.limit_entry.selection_range(0, tk.END)
        self._update_preview()

    def _sync_prompt_state(self) -> None:
        if self._format_var.get() == "csv":
            if self._prompt_var.get():
                self._prompt_var.set(False)
            self.prompt_chk.config(state=tk.DISABLED)
        else:
            self.prompt_chk.config(state=tk.NORMAL)

    def _on_format_change(self) -> None:
        self._sync_prompt_state()
        self._update_preview()

    def _current_run_key(self) -> int | str | None:
        idx = self.run_cb.current()
        if 0 <= idx < len(self._run_keys):
            return self._run_keys[idx]
        return None

    def _compute_selected(self) -> list[dict[str, Any]] | None:
        limit: int | None = None
        if self._count_mode.get() == "limit":
            raw = self._limit_var.get().strip()
            try:
                limit = int(raw)
            except ValueError:
                return None
            if limit <= 0:
                return None
        return select_posts_for_export(
            self._posts, run_key=self._current_run_key(), limit=limit
        )

    def _update_preview(self) -> None:
        if not hasattr(self, "preview_lbl"):
            return
        self.btn_export.config(
            text="📋 Скопировать"
            if self._dest_var.get() == "clipboard"
            else "💾 Сохранить"
        )
        selected = self._compute_selected()
        if selected is None:
            self.preview_lbl.config(
                text="⚠ Укажи целое положительное число вакансий (например, 40)."
            )
            return
        pool = select_posts_for_export(
            self._posts, run_key=self._current_run_key(), limit=None
        )
        fmt = self._format_var.get()
        if fmt == "csv":
            fmt_label = "CSV"
        elif self._prompt_var.get():
            fmt_label = "TXT + промпт"
        else:
            fmt_label = "TXT"
        dest_label = (
            "в буфер обмена"
            if self._dest_var.get() == "clipboard"
            else "в файл exports/"
        )
        if not selected:
            self.preview_lbl.config(
                text=f"В выбранном запуске нет вакансий (всего в выборке {len(self._posts)})."
            )
        else:
            self.preview_lbl.config(
                text=(
                    f"К выгрузке: {len(selected)} шт. из {len(pool)} в выбранном запуске "
                    f"(всего в выборке {len(self._posts)}).\n"
                    f"Формат: {fmt_label} · {dest_label}"
                )
            )

    def _submit(self) -> None:
        selected = self._compute_selected()
        if selected is None:
            messagebox.showwarning(
                "Неверное количество",
                "Укажи целое положительное число вакансий.",
                parent=self,
            )
            self.limit_entry.focus_set()
            return
        if not selected:
            messagebox.showwarning(
                "Пусто",
                "В выбранном запуске нет вакансий для выгрузки.",
                parent=self,
            )
            return
        fmt = self._format_var.get()
        self.result = {
            "posts": selected,
            "format": fmt,
            "with_prompt": fmt == "txt" and self._prompt_var.get(),
            "destination": self._dest_var.get(),
        }
        self._cancel()

    def _cancel(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class JobRadarApp:
    """Главное окно приложения TG Vacancy Radar."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("TG Vacancy Radar v5.0 — Агрегатор вакансий из каналов и чатов")
        self.root.geometry("1380x860")
        self.root.minsize(1080, 700)

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.stop_event = threading.Event()
        self.worker_thread: threading.Thread | None = None
        self._closing = False
        self._poll_job: str | None = None

        self.profiles: dict[str, dict[str, Any]] = {
            k: dict(v) for k, v in BUILTIN_PROFILES.items()
        }
        self.active_profile_name: str = next(iter(BUILTIN_PROFILES))

        self.all_posts: list[dict[str, Any]] = []
        self.filtered_posts: list[dict[str, Any]] = []
        self.seen_keys: set[str] = set()
        self.starred_keys: set[str] = set()
        self.hidden_keys: set[str] = set()
        self.hh_queries: list[dict[str, str]] = merge_hh_queries(
            HH_DEFAULT_QUERIES, None
        )
        self.run_counter: int = 0

        self._build_ui()
        self._load_sources()
        self._load_settings()
        self._load_cached_posts()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._poll_job = self.root.after(120, self._poll_queue)

    def _build_ui(self) -> None:
        main_pane = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_pane.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        # ==================== ЛЕВАЯ КОЛОНКА (ШАГ 1) ====================
        left_col = ttk.Frame(main_pane, padding=4)
        main_pane.add(left_col, weight=1)

        src_nb = ttk.Notebook(left_col)
        src_nb.pack(fill=tk.BOTH, expand=True)

        tab_ch = ttk.Frame(src_nb, padding=6)
        src_nb.add(tab_ch, text="📢 Каналы")

        self.ch_lbl = ttk.Label(tab_ch, text="ТГ-каналы (по 1 на строке):")
        self.ch_lbl.pack(anchor=tk.W)
        self.channels_txt = scrolledtext.ScrolledText(
            tab_ch, width=28, height=10, font=("Consolas", 10)
        )
        self.channels_txt.pack(fill=tk.BOTH, expand=True, pady=(2, 6))

        ch_cfg = ttk.LabelFrame(tab_ch, text="Настройки для КАНАЛОВ", padding=4)
        ch_cfg.pack(fill=tk.X)
        g1 = ttk.Frame(ch_cfg)
        g1.pack(fill=tk.X)
        ttk.Label(g1, text="Дней назад:").grid(row=0, column=0, sticky=tk.W, pady=1)
        self.ch_days_var = tk.StringVar(value="7")
        ttk.Entry(g1, textvariable=self.ch_days_var, width=6).grid(row=0, column=1, sticky=tk.E)

        ttk.Label(g1, text="Макс. постов:").grid(row=1, column=0, sticky=tk.W, pady=1)
        self.ch_limit_var = tk.StringVar(value="150")
        ttk.Entry(g1, textvariable=self.ch_limit_var, width=6).grid(row=1, column=1, sticky=tk.E)

        ttk.Label(g1, text="Мин. символов:").grid(row=2, column=0, sticky=tk.W, pady=1)
        self.ch_minlen_var = tk.StringVar(value="110")
        ttk.Entry(g1, textvariable=self.ch_minlen_var, width=6).grid(row=2, column=1, sticky=tk.E)
        g1.columnconfigure(0, weight=1)

        tab_grp = ttk.Frame(src_nb, padding=6)
        src_nb.add(tab_grp, text="💬 Чаты")

        self.grp_lbl = ttk.Label(tab_grp, text="ТГ-чаты и группы (по 1 на строке):")
        self.grp_lbl.pack(anchor=tk.W)
        self.chats_txt = scrolledtext.ScrolledText(
            tab_grp, width=28, height=10, font=("Consolas", 10)
        )
        self.chats_txt.pack(fill=tk.BOTH, expand=True, pady=(2, 6))

        grp_cfg = ttk.LabelFrame(tab_grp, text="Настройки для ЧАТОВ", padding=4)
        grp_cfg.pack(fill=tk.X)
        g2 = ttk.Frame(grp_cfg)
        g2.pack(fill=tk.X)
        ttk.Label(g2, text="Дней назад:").grid(row=0, column=0, sticky=tk.W, pady=1)
        self.grp_days_var = tk.StringVar(value="3")
        ttk.Entry(g2, textvariable=self.grp_days_var, width=6).grid(row=0, column=1, sticky=tk.E)

        ttk.Label(g2, text="Макс. сообщ.:").grid(row=1, column=0, sticky=tk.W, pady=1)
        self.grp_limit_var = tk.StringVar(value="400")
        ttk.Entry(g2, textvariable=self.grp_limit_var, width=6).grid(row=1, column=1, sticky=tk.E)

        ttk.Label(g2, text="Мин. символов:").grid(row=2, column=0, sticky=tk.W, pady=1)
        self.grp_minlen_var = tk.StringVar(value="140")
        ttk.Entry(g2, textvariable=self.grp_minlen_var, width=6).grid(row=2, column=1, sticky=tk.E)
        g2.columnconfigure(0, weight=1)

        self.skip_replies_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            grp_cfg,
            text="Пропускать короткие ответы (реплаи)",
            variable=self.skip_replies_var,
        ).pack(anchor=tk.W, pady=(4, 0))

        act_box = ttk.LabelFrame(left_col, text="Запуск сбора (кэш суммируется)", padding=6)
        act_box.pack(fill=tk.X, pady=(6, 6))

        util_row = ttk.Frame(act_box)
        util_row.pack(fill=tk.X, pady=(0, 4))
        ttk.Button(
            util_row, text="💾 Сохранить списки", command=self._normalize_and_save_all
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2))
        ttk.Button(
            util_row, text="🌐 TGStat", width=9, command=lambda: webbrowser.open(TGSTAT_IT_URL)
        ).pack(side=tk.RIGHT)

        self.btn_auth = ttk.Button(
            act_box,
            text="🔐 Войти в Telegram (QR или номер)",
            command=self.open_auth_dialog,
        )
        self.btn_auth.pack(fill=tk.X, pady=(0, 6))

        self.btn_discover = ttk.Button(
            act_box,
            text="🔍 Найти чаты каналов -> во вкладку Чаты",
            command=self.start_discover_chats,
        )
        self.btn_discover.pack(fill=tk.X, pady=(0, 6))

        self.btn_run_ch = ttk.Button(
            act_box, text="▶ Качать ТОЛЬКО КАНАЛЫ", command=lambda: self.start_fetch("channels")
        )
        self.btn_run_ch.pack(fill=tk.X, pady=1)

        self.btn_run_grp = ttk.Button(
            act_box, text="▶ Качать ТОЛЬКО ЧАТЫ", command=lambda: self.start_fetch("chats")
        )
        self.btn_run_grp.pack(fill=tk.X, pady=1)

        run_all_row = ttk.Frame(act_box)
        run_all_row.pack(fill=tk.X, pady=(2, 0))
        self.btn_run_both = ttk.Button(
            run_all_row, text="▶▶ Качать ВСЁ", command=lambda: self.start_fetch("both")
        )
        self.btn_run_both.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))

        self.btn_stop = ttk.Button(
            run_all_row, text="⏹ Стоп", width=7, command=self.stop_worker, state=tk.DISABLED
        )
        self.btn_stop.pack(side=tk.RIGHT)

        cache_row = ttk.Frame(act_box)
        cache_row.pack(fill=tk.X, pady=(5, 0))
        ttk.Button(
            cache_row, text="📂 Импорт .TXT/.JSON", command=self.import_posts_from_file
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        ttk.Button(cache_row, text="🧹 Очистить кэш", command=self._clear_cache).pack(
            side=tk.RIGHT, fill=tk.X, expand=True
        )

        ttk.Button(
            act_box,
            text="🔎 HH.ru Поиск",
            command=self.open_hh_search,
        ).pack(fill=tk.X, pady=(5, 0))

        self.progress = ttk.Progressbar(act_box, mode="determinate")
        self.progress.pack(fill=tk.X, pady=(6, 2))
        self.prog_lbl = ttk.Label(act_box, text="Готов к работе", font=("Segoe UI", 8))
        self.prog_lbl.pack(anchor=tk.W)

        log_box = ttk.LabelFrame(left_col, text="Журнал", padding=4)
        log_box.pack(fill=tk.BOTH, expand=False)
        self.log_txt = scrolledtext.ScrolledText(log_box, width=28, height=7, font=("Consolas", 8))
        self.log_txt.pack(fill=tk.BOTH, expand=True)

        # ==================== ПРАВАЯ КОЛОНКА (ШАГ 2 И ШАГ 3) ====================
        right_col = ttk.Frame(main_pane, padding=4)
        main_pane.add(right_col, weight=4)

        flt_box = ttk.LabelFrame(
            right_col,
            text="ШАГ 2. Фильтрация и Умный Антишум (мгновенно по скачанному кэшу)",
            padding=6,
        )
        flt_box.pack(fill=tk.X, pady=(0, 6))

        prof_row = ttk.Frame(flt_box)
        prof_row.pack(fill=tk.X, pady=(0, 5))

        ttk.Label(prof_row, text="Профиль:", width=13).pack(side=tk.LEFT)
        self.profile_var = tk.StringVar(value=self.active_profile_name)
        self.profile_cb = ttk.Combobox(
            prof_row, textvariable=self.profile_var, state="readonly", width=36
        )
        self.profile_cb.pack(side=tk.LEFT, padx=(0, 6))
        self.profile_cb.bind("<<ComboboxSelected>>", self._on_profile_selected)

        ttk.Button(
            prof_row, text="💾 Сохранить слова", command=self._save_current_to_profile
        ).pack(side=tk.LEFT, padx=2)
        ttk.Button(prof_row, text="➕ Новый", command=self._create_new_profile).pack(
            side=tk.LEFT, padx=2
        )
        ttk.Button(prof_row, text="🗑 Удалить", command=self._delete_current_profile).pack(
            side=tk.LEFT, padx=2
        )
        ttk.Button(
            prof_row, text="↺ Обновить стандартные", command=self._reset_builtin_profiles
        ).pack(side=tk.RIGHT)

        row_plus = ttk.Frame(flt_box)
        row_plus.pack(fill=tk.X, pady=2)
        ttk.Label(row_plus, text="Плюс-слова (+):", width=13).pack(side=tk.LEFT, anchor=tk.N, pady=2)
        self.plus_txt = scrolledtext.ScrolledText(
            row_plus, height=2, wrap=tk.WORD, font=("Segoe UI", 9)
        )
        self.plus_txt.pack(side=tk.LEFT, fill=tk.X, expand=True)

        row_minus = ttk.Frame(flt_box)
        row_minus.pack(fill=tk.X, pady=2)
        ttk.Label(row_minus, text="Минус-слова (-):", width=13).pack(
            side=tk.LEFT, anchor=tk.N, pady=2
        )
        self.minus_txt = scrolledtext.ScrolledText(
            row_minus, height=2, wrap=tk.WORD, font=("Segoe UI", 9)
        )
        self.minus_txt.pack(side=tk.LEFT, fill=tk.X, expand=True)

        opt1 = ttk.Frame(flt_box)
        opt1.pack(fill=tk.X, pady=(4, 2))

        self.use_keywords_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            opt1,
            text="Учитывать +/- слова",
            variable=self.use_keywords_var,
            command=self.apply_filters,
        ).pack(side=tk.LEFT)

        self.smart_antispam_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            opt1,
            text="🛡 Антишум (резать новости, рекламу курсов и чужие резюме)",
            variable=self.smart_antispam_var,
            command=self.apply_filters,
        ).pack(side=tk.LEFT, padx=(12, 0))

        self.dedup_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            opt1, text="Без дублей", variable=self.dedup_var, command=self.apply_filters
        ).pack(side=tk.LEFT, padx=(12, 0))

        self.hide_seen_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            opt1,
            text="Скрыть прочитанные",
            variable=self.hide_seen_var,
            command=self.apply_filters,
        ).pack(side=tk.LEFT, padx=(12, 0))

        self.only_starred_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            opt1, text="Избранные ⭐", variable=self.only_starred_var, command=self.apply_filters
        ).pack(side=tk.LEFT, padx=(12, 0))

        opt2 = ttk.Frame(flt_box)
        opt2.pack(fill=tk.X, pady=(2, 0))

        ttk.Label(opt2, text="Источник:").pack(side=tk.LEFT)
        self.src_filter_var = tk.StringVar(value="Все")
        src_cb = ttk.Combobox(
            opt2,
            textvariable=self.src_filter_var,
            values=["Все", "Только Каналы", "Только Чаты"],
            state="readonly",
            width=15,
        )
        src_cb.pack(side=tk.LEFT, padx=(4, 12))
        src_cb.bind("<<ComboboxSelected>>", lambda _e: self.apply_filters())

        ttk.Label(opt2, text="Сортировка:").pack(side=tk.LEFT)
        self.sort_var = tk.StringVar(value=SORT_SCORE_LABEL)
        sort_cb = ttk.Combobox(
            opt2,
            textvariable=self.sort_var,
            values=list(SORT_LABELS),
            state="readonly",
            width=26,
        )
        sort_cb.pack(side=tk.LEFT, padx=(4, 12))
        sort_cb.bind("<<ComboboxSelected>>", lambda _e: self.apply_filters())

        ttk.Label(opt2, text="Поиск:").pack(side=tk.LEFT)
        self.search_var = tk.StringVar(value="")
        e_search = ttk.Entry(opt2, textvariable=self.search_var, width=18)
        e_search.pack(side=tk.LEFT, padx=4)
        e_search.bind("<Return>", lambda _e: self.apply_filters())

        ttk.Button(opt2, text="✅ Применить", command=self.apply_filters).pack(side=tk.LEFT, padx=2)

        self.count_lbl = ttk.Label(
            opt2, text="Найдено: 0 (в кэше: 0)", font=("Segoe UI", 9, "bold")
        )
        self.count_lbl.pack(side=tk.RIGHT, padx=4)

        res_box = ttk.LabelFrame(
            right_col,
            text=(
                "ШАГ 3. Вакансии (Двойной клик = ⭐, Delete = скрыть мусор; "
                "клик по «Дата» = новые + балл)"
            ),
            padding=6,
        )
        res_box.pack(fill=tk.BOTH, expand=True)

        res_pane = ttk.PanedWindow(res_box, orient=tk.VERTICAL)
        res_pane.pack(fill=tk.BOTH, expand=True)

        tree_frame = ttk.Frame(res_pane)
        res_pane.add(tree_frame, weight=3)

        cols = ("status", "score", "date", "run", "source", "matched", "preview")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="browse")
        self.tree.heading("status", text="Метка")
        self.tree.heading(
            "score", text="Балл", command=lambda: self._set_sort_mode("score")
        )
        self.tree.heading(
            "date", text="Дата (UTC)", command=self._on_date_heading_click
        )
        self.tree.heading("run", text="Запуск")
        self.tree.heading("source", text="Источник")
        self.tree.heading("matched", text="Ключи")
        self.tree.heading("preview", text="Краткий текст вакансии")

        self.tree.column("status", width=52, anchor=tk.CENTER, stretch=False)
        self.tree.column("score", width=52, anchor=tk.CENTER, stretch=False)
        self.tree.column("date", width=115, stretch=False)
        self.tree.column("run", width=92, anchor=tk.CENTER, stretch=False)
        self.tree.column("source", width=165, stretch=False)
        self.tree.column("matched", width=175, stretch=False)
        self.tree.column("preview", width=430, stretch=True)

        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.bind("<<TreeviewSelect>>", self._on_select_post)
        self.tree.bind("<Double-1>", lambda _e: self._toggle_star_selected())
        self.tree.bind("<Delete>", lambda _e: self._hide_selected_post())

        detail_frame = ttk.Frame(res_pane)
        res_pane.add(detail_frame, weight=2)

        bar = ttk.Frame(detail_frame)
        bar.pack(fill=tk.X, pady=(4, 4))

        ttk.Button(bar, text="⭐ Избранное", command=self._toggle_star_selected).pack(
            side=tk.LEFT, padx=(0, 3)
        )
        ttk.Button(bar, text="🗑 Скрыть (Del)", command=self._hide_selected_post).pack(
            side=tk.LEFT, padx=2
        )
        ttk.Button(bar, text="🌐 Открыть в ТГ", command=self._open_current_url).pack(
            side=tk.LEFT, padx=2
        )
        ttk.Button(bar, text="📋 Ссылка", command=self._copy_current_url).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="✓ Все прочитано", command=self._mark_all_visible_seen).pack(
            side=tk.LEFT, padx=(6, 2)
        )

        ttk.Button(bar, text="📤 Экспорт...", command=self.open_export_dialog).pack(
            side=tk.RIGHT, padx=(4, 0)
        )
        ttk.Button(
            bar, text="📂 Папка exports", command=self.open_exports_folder
        ).pack(side=tk.RIGHT, padx=(4, 0))

        self.url_var = tk.StringVar(value="")
        self.detail_txt = scrolledtext.ScrolledText(
            detail_frame, wrap=tk.WORD, font=("Segoe UI", 10)
        )
        self.detail_txt.pack(fill=tk.BOTH, expand=True)

    # --- Работа с виджетами и профилями ---
    @staticmethod
    def _set_text_widget(widget: tk.Text, value: str) -> None:
        widget.delete("1.0", tk.END)
        widget.insert("1.0", value)

    @staticmethod
    def _get_text_widget(widget: tk.Text) -> str:
        return widget.get("1.0", "end-1c").strip()

    def _refresh_profile_combo(self) -> None:
        names = list(self.profiles.keys())
        self.profile_cb["values"] = names
        if self.active_profile_name not in self.profiles and names:
            self.active_profile_name = names[0]
        self.profile_var.set(self.active_profile_name)

    def _apply_profile_to_widgets(self, name: str) -> None:
        prof = self.profiles.get(name)
        if not prof:
            return
        self.active_profile_name = name
        self.profile_var.set(name)
        self.use_keywords_var.set(bool(prof.get("use_kw", True)))
        self._set_text_widget(self.plus_txt, str(prof.get("plus", "")))
        self._set_text_widget(self.minus_txt, str(prof.get("minus", "")))

    def _on_profile_selected(self, _event: tk.Event) -> None:
        self._apply_profile_to_widgets(self.profile_var.get())
        self.apply_filters()

    def _save_current_to_profile(self) -> None:
        name = self.profile_var.get() or self.active_profile_name
        self.profiles[name] = {
            "use_kw": self.use_keywords_var.get(),
            "plus": self._get_text_widget(self.plus_txt),
            "minus": self._get_text_widget(self.minus_txt),
        }
        self._save_settings()
        self._log(f"Сохранён профиль «{name}».")
        self.apply_filters()

    def _create_new_profile(self) -> None:
        title = simpledialog.askstring(
            "Новый профиль", "Название нового профиля:", parent=self.root
        )
        if not title or not title.strip():
            return
        name = title.strip()
        self.profiles[name] = {
            "use_kw": self.use_keywords_var.get(),
            "plus": self._get_text_widget(self.plus_txt),
            "minus": self._get_text_widget(self.minus_txt),
        }
        self.active_profile_name = name
        self._refresh_profile_combo()
        self._save_settings()

    def _delete_current_profile(self) -> None:
        name = self.profile_var.get()
        if len(self.profiles) <= 1:
            return
        if name in self.profiles:
            del self.profiles[name]
            self._refresh_profile_combo()
            self._apply_profile_to_widgets(self.active_profile_name)
            self._save_settings()
            self.apply_filters()

    def _reset_builtin_profiles(self) -> None:
        custom_profiles = {
            k: v for k, v in self.profiles.items() if k not in BUILTIN_PROFILES
        }
        self.profiles = {k: dict(v) for k, v in BUILTIN_PROFILES.items()}
        self.profiles.update(custom_profiles)
        self._refresh_profile_combo()
        self._apply_profile_to_widgets(self.active_profile_name)
        self._save_settings()
        self.apply_filters()
        self._log("Стандартные профили обновлены.")

    # --- Хранение списков и настроек в data/ ---
    def _normalize_and_save_all(self) -> tuple[list[str], list[str]]:
        ch_list = clean_source_lines(self._get_text_widget(self.channels_txt))
        grp_list = clean_source_lines(self._get_text_widget(self.chats_txt))

        self._set_text_widget(self.channels_txt, "\n".join(ch_list))
        self._set_text_widget(self.chats_txt, "\n".join(grp_list))
        self.ch_lbl.config(text=f"ТГ-каналы ({len(ch_list)} шт.):")
        self.grp_lbl.config(text=f"ТГ-чаты и группы ({len(grp_list)} шт.):")

        try:
            CHANNELS_FILE.write_text(
                json.dumps(ch_list, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            CHATS_FILE.write_text(
                json.dumps(grp_list, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            self._log(f"[Ошибка записи списков]: {exc}")
        return ch_list, grp_list

    def _load_sources(self) -> None:
        channels = list(STARTER_CHANNELS)
        chats = list(STARTER_CHATS)
        if CHANNELS_FILE.exists():
            try:
                loaded = json.loads(CHANNELS_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, list) and loaded:
                    channels = [str(x) for x in loaded]
            except (OSError, ValueError) as exc:
                logger.debug("Не удалось загрузить каналы: %s", exc)
        if CHATS_FILE.exists():
            try:
                loaded = json.loads(CHATS_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, list) and loaded:
                    chats = [str(x) for x in loaded]
            except (OSError, ValueError) as exc:
                logger.debug("Не удалось загрузить чаты: %s", exc)

        self._set_text_widget(self.channels_txt, "\n".join(channels))
        self._set_text_widget(self.chats_txt, "\n".join(chats))
        self.ch_lbl.config(text=f"ТГ-каналы ({len(channels)} шт.):")
        self.grp_lbl.config(text=f"ТГ-чаты и группы ({len(chats)} шт.):")

    def _load_settings(self) -> None:
        if SETTINGS_FILE.exists():
            try:
                s = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                if not isinstance(s, dict):
                    raise TypeError("ожидался JSON-объект настроек")
                saved_profs = s.get("profiles")
                if isinstance(saved_profs, dict) and saved_profs:
                    self.profiles.update(saved_profs)
                self.active_profile_name = s.get("active_profile", self.active_profile_name)
                self.ch_days_var.set(str(s.get("ch_days", "7")))
                self.ch_limit_var.set(str(s.get("ch_limit", "150")))
                self.ch_minlen_var.set(str(s.get("ch_minlen", "110")))
                self.grp_days_var.set(str(s.get("grp_days", "3")))
                self.grp_limit_var.set(str(s.get("grp_limit", "400")))
                self.grp_minlen_var.set(str(s.get("grp_minlen", "140")))
                self.skip_replies_var.set(bool(s.get("skip_replies", True)))
                self.smart_antispam_var.set(bool(s.get("smart_antispam", True)))
                self.dedup_var.set(bool(s.get("dedup", True)))
                self.hide_seen_var.set(bool(s.get("hide_seen", False)))
                saved_sort = s.get("sort_mode", "")
                if saved_sort in SORT_LABELS:
                    self.sort_var.set(saved_sort)
                self.seen_keys = set(s.get("seen_keys", []))
                self.starred_keys = set(s.get("starred_keys", []))
                self.hidden_keys = set(s.get("hidden_keys", []))
                self.hh_queries = merge_hh_queries(
                    HH_DEFAULT_QUERIES,
                    s.get("hh_queries"),
                    s.get("hh_custom_queries", []),
                )
                try:
                    self.run_counter = max(0, int(s.get("run_counter", 0) or 0))
                except (TypeError, ValueError):
                    self.run_counter = 0
            except (OSError, ValueError, TypeError) as exc:
                logger.debug("Не удалось прочитать настройки: %s", exc)
        self._refresh_profile_combo()
        self._apply_profile_to_widgets(self.active_profile_name)
        self._update_sort_headings()

    def _save_settings(self) -> None:
        data = {
            "profiles": self.profiles,
            "active_profile": self.active_profile_name,
            "ch_days": self.ch_days_var.get().strip(),
            "ch_limit": self.ch_limit_var.get().strip(),
            "ch_minlen": self.ch_minlen_var.get().strip(),
            "grp_days": self.grp_days_var.get().strip(),
            "grp_limit": self.grp_limit_var.get().strip(),
            "grp_minlen": self.grp_minlen_var.get().strip(),
            "skip_replies": self.skip_replies_var.get(),
            "smart_antispam": self.smart_antispam_var.get(),
            "dedup": self.dedup_var.get(),
            "hide_seen": self.hide_seen_var.get(),
            "sort_mode": self.sort_var.get(),
            "seen_keys": list(self.seen_keys)[-6000:],
            "starred_keys": list(self.starred_keys),
            "hidden_keys": list(self.hidden_keys)[-3000:],
            "hh_queries": self.hh_queries,
            "run_counter": self.run_counter,
        }
        try:
            SETTINGS_FILE.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            logger.debug("Ошибка сохранения настроек: %s", exc)

    def _load_cached_posts(self) -> None:
        if not CACHE_FILE.exists():
            self._log("Кэш пуст. Запусти скачивание Каналов или Чатов слева.")
            return
        try:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                self.all_posts = data
                self._log(f"Загружено из кэша: {len(self.all_posts)} сообщ.")
                self.apply_filters()
        except (OSError, ValueError) as exc:
            logger.debug("Ошибка чтения кэша: %s", exc)

    def _merge_into_cache(
        self,
        new_posts: list[dict[str, Any]],
        *,
        run_number: int | None = None,
        run_at: str | None = None,
    ) -> int:
        merged, added = merge_posts_with_run(
            self.all_posts,
            new_posts,
            run_number=run_number,
            run_at=run_at,
        )
        self.all_posts = merged
        try:
            CACHE_FILE.write_text(
                json.dumps(self.all_posts, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            self._log(f"[Ошибка кэша]: {exc}")
        return added

    def _clear_cache(self) -> None:
        if not messagebox.askyesno("Очистка кэша", "Очистить все скачанные посты из кэша?"):
            return
        self.all_posts = []
        if CACHE_FILE.exists():
            try:
                CACHE_FILE.unlink()
            except OSError as exc:
                logger.debug("Не удалось удалить кэш: %s", exc)
        self.apply_filters()
        self._log("Кэш очищен.")

    def import_posts_from_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Импорт вакансий из .TXT или .JSON",
            filetypes=[
                ("Экспорт / Кэш вакансий", "*.txt *.json"),
                ("Текстовые файлы", "*.txt"),
                ("JSON файлы", "*.json"),
                ("Все файлы", "*.*"),
            ],
        )
        if not path:
            return
        try:
            content = Path(path).read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            messagebox.showerror("Ошибка чтения", f"Не удалось открыть файл:\n{exc}")
            return

        imported: list[dict[str, Any]] = []
        if path.lower().endswith(".json"):
            try:
                loaded = json.loads(content)
                if isinstance(loaded, list):
                    imported = [p for p in loaded if isinstance(p, dict) and p.get("text")]
            except ValueError as exc:
                messagebox.showerror("Ошибка JSON", f"Некорректный JSON:\n{exc}")
                return
        else:
            imported = parse_exported_txt_posts(content)

        if not imported:
            messagebox.showwarning(
                "Вакансии не найдены",
                "Не удалось распознать вакансии в выбранном файле.\n"
                "Поддерживаются .txt файлы, сохранённые через «💾 .TXT», и JSON-кэш vacancies_cache.json.",
            )
            return

        added = self._merge_into_cache(imported)
        self.apply_filters()
        self._log(f"Импорт из {Path(path).name}: загружено {len(imported)}, новых в кэше +{added}.")
        messagebox.showinfo(
            "Импорт завершён",
            f"Прочитано вакансий из файла: {len(imported)}\n"
            f"Добавлено новых в кэш: {added}\n"
            f"Всего в кэше: {len(self.all_posts)}",
        )

    def open_hh_search(self) -> None:
        HHSearchDialog(
            self.root,
            queries=self.hh_queries,
            on_queries_changed=self._set_hh_queries,
        )

    def _set_hh_queries(self, queries: list[dict[str, str]]) -> None:
        self.hh_queries = normalize_hh_custom_queries(queries)
        self._save_settings()

    def open_auth_dialog(self) -> None:
        TelegramAuthDialog(
            self.root,
            load_env_config(),
            on_success=self._on_auth_success,
        )

    def _on_auth_success(self, info: dict[str, Any]) -> None:
        self._log(f"Telegram: вход выполнен ({info.get('name', 'аккаунт')}).")

    def _on_close(self) -> None:
        self._closing = True
        self.stop_event.set()
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        self._normalize_and_save_all()
        self._save_settings()
        self.root.destroy()

    def _log(self, msg: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_txt.insert(tk.END, f"[{stamp}] {msg}\n")
        self.log_txt.see(tk.END)

    # --- Фоновые задачи Telethon ---
    def _poll_queue(self) -> None:
        if self._closing:
            return
        try:
            while True:
                kind, payload = self.ui_queue.get_nowait()
                if kind == "log":
                    self._log(str(payload))
                elif kind == "progress":
                    cur, total, text = payload
                    self.progress["maximum"] = max(1, total)
                    self.progress["value"] = cur
                    self.prog_lbl.config(text=text)
                elif kind == "posts_fetched":
                    fetched, run_number, run_at = payload
                    added = self._merge_into_cache(
                        fetched, run_number=run_number, run_at=run_at
                    )
                    self.apply_filters()
                    self._set_busy(False)
                    self._log(
                        f"Запуск #{run_number}: новых {added}, всего в кэше {len(self.all_posts)}."
                    )
                    self.prog_lbl.config(
                        text=(
                            f"Готово! Запуск #{run_number}: +{added} новых "
                            f"(всего {len(self.all_posts)})"
                        )
                    )
                elif kind == "discovered_chats":
                    new_chats, moved_from_ch = payload
                    cur_ch = clean_source_lines(self._get_text_widget(self.channels_txt))
                    cur_grp = clean_source_lines(self._get_text_widget(self.chats_txt))
                    moved_low = {m.lower() for m in moved_from_ch}
                    cur_ch = [x for x in cur_ch if x.lower() not in moved_low]
                    combined_grp = cur_grp + moved_from_ch + new_chats
                    self._set_text_widget(self.channels_txt, "\n".join(cur_ch))
                    self._set_text_widget(self.chats_txt, "\n".join(combined_grp))
                    self._normalize_and_save_all()
                    self._set_busy(False)
                    self.prog_lbl.config(text="Чаты обновлены")
                elif kind == "worker_done":
                    self._set_busy(False)
                    self.prog_lbl.config(text="Готов к работе")
                elif kind == "auth_error":
                    self._set_busy(False)
                    if messagebox.askyesno(
                        "Нужна авторизация Telegram",
                        f"{payload}\n\nОткрыть окно входа в Telegram (QR-код или номер)?",
                    ):
                        self.open_auth_dialog()
                elif kind == "flood_wait":
                    messagebox.showwarning("Ограничение Telegram (FloodWait)", str(payload))
        except queue.Empty:
            pass
        if not self._closing:
            self._poll_job = self.root.after(120, self._poll_queue)

    def _set_busy(self, busy: bool) -> None:
        st = tk.DISABLED if busy else tk.NORMAL
        self.btn_auth.config(state=st)
        self.btn_run_ch.config(state=st)
        self.btn_run_grp.config(state=st)
        self.btn_run_both.config(state=st)
        self.btn_discover.config(state=st)
        self.btn_stop.config(state=tk.NORMAL if busy else tk.DISABLED)

    def stop_worker(self) -> None:
        self.stop_event.set()
        self._log("Останавливаю после текущего источника...")

    def _make_service(self) -> RadarTelegramService:
        cfg = load_env_config()
        return RadarTelegramService(
            cfg=cfg,
            stop_event=self.stop_event,
            on_log=lambda m: self.ui_queue.put(("log", m)),
            on_progress=lambda c, t, tx: self.ui_queue.put(("progress", (c, t, tx))),
        )

    def start_discover_chats(self) -> None:
        ch_list, _ = self._normalize_and_save_all()
        if not ch_list:
            messagebox.showinfo("Пусто", "Во вкладке Каналы нет источников.")
            return
        self.stop_event.clear()
        self._set_busy(True)

        async def _job() -> None:
            svc = self._make_service()
            res = await svc.discover_linked_chats(ch_list)
            self.ui_queue.put(("discovered_chats", res))
            if svc.last_flood_wait:
                self.ui_queue.put(("flood_wait", svc.last_flood_wait))

        self.worker_thread = threading.Thread(target=self._run_coro, args=(_job(),), daemon=True)
        self.worker_thread.start()

    def start_fetch(self, mode: str) -> None:
        ch_list, grp_list = self._normalize_and_save_all()
        self._save_settings()
        try:
            ch_days = max(1, int(self.ch_days_var.get().strip()))
            ch_lim = max(10, int(self.ch_limit_var.get().strip()))
            ch_min = max(0, int(self.ch_minlen_var.get().strip()))
            grp_days = max(1, int(self.grp_days_var.get().strip()))
            grp_lim = max(10, int(self.grp_limit_var.get().strip()))
            grp_min = max(0, int(self.grp_minlen_var.get().strip()))
        except ValueError:
            messagebox.showerror("Ошибка", "Дни, лимит и мин. длина должны быть целыми числами.")
            return

        tasks: list[SourceTask] = []
        skip_rep = self.skip_replies_var.get()
        if mode in ("channels", "both"):
            for src in ch_list:
                tasks.append(SourceTask(src, "Канал", ch_days, ch_lim, ch_min, False))
        if mode in ("chats", "both"):
            for src in grp_list:
                tasks.append(SourceTask(src, "Чат", grp_days, grp_lim, grp_min, skip_rep))

        if not tasks:
            messagebox.showinfo("Пустой список", "Нет источников для выбранного режима.")
            return

        self.run_counter += 1
        run_number = self.run_counter
        run_at = datetime.now().strftime("%Y-%m-%d %H:%M")
        self._save_settings()
        self._log(f"Запуск #{run_number}: старт сбора.")
        self.stop_event.clear()
        self._set_busy(True)
        self.progress["value"] = 0

        async def _job() -> None:
            svc = self._make_service()
            fetched = await svc.fetch_sources(tasks)
            self.ui_queue.put(("posts_fetched", (fetched, run_number, run_at)))
            if svc.last_flood_wait:
                self.ui_queue.put(("flood_wait", svc.last_flood_wait))

        self.worker_thread = threading.Thread(target=self._run_coro, args=(_job(),), daemon=True)
        self.worker_thread.start()

    def _run_coro(self, coro: Any) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(coro)
        except SessionAuthError as exc:
            self.ui_queue.put(("auth_error", str(exc)))
        except (OSError, RuntimeError, ValueError) as exc:
            self.ui_queue.put(("log", f"[Сбой]: {type(exc).__name__}: {exc}"))
            self.ui_queue.put(("worker_done", None))
        finally:
            loop.close()

    # --- Фильтрация и отображение ---
    def _status_badge(self, key: str) -> str:
        star = "⭐" if key in self.starred_keys else ""
        seen = "✓" if key in self.seen_keys else "🆕"
        return f"{star} {seen}".strip()

    def _current_sort_mode(self) -> str:
        """Возвращает текущий режим сортировки: score, date или fresh."""
        value = self.sort_var.get()
        if value == SORT_FRESH_LABEL:
            return "fresh"
        if value == SORT_DATE_LABEL:
            return "date"
        return "score"

    def _set_sort_mode(self, mode: str) -> None:
        """Переключает сортировку по клику на заголовок колонки."""
        label = {
            "score": SORT_SCORE_LABEL,
            "date": SORT_DATE_LABEL,
            "fresh": SORT_FRESH_LABEL,
        }.get(mode)
        if label is None:
            return
        if self.sort_var.get() != label:
            self.sort_var.set(label)
        self.apply_filters()

    def _on_date_heading_click(self) -> None:
        """Клик по «Дата»: сначала новые + балл, повторно — чистая хронология."""
        self._set_sort_mode("date" if self._current_sort_mode() == "fresh" else "fresh")

    def _update_sort_headings(self) -> None:
        """Показывает стрелкой, по какой колонке сейчас отсортирована таблица."""
        mode = self._current_sort_mode()
        self.tree.heading("score", text="Балл ▼" if mode == "score" else "Балл")
        if mode == "fresh":
            self.tree.heading("date", text="Дата (UTC) ⚡")
        elif mode == "date":
            self.tree.heading("date", text="Дата (UTC) ▼")
        else:
            self.tree.heading("date", text="Дата (UTC)")

    def apply_filters(self) -> None:
        self._save_settings()
        params = FilterParams(
            use_keywords=self.use_keywords_var.get(),
            smart_antispam=self.smart_antispam_var.get(),
            deduplicate=self.dedup_var.get(),
            hide_seen=self.hide_seen_var.get(),
            only_starred=self.only_starred_var.get(),
            source_mode=self.src_filter_var.get(),
            sort_mode=self._current_sort_mode(),
            plus_raw=self._get_text_widget(self.plus_txt),
            minus_raw=self._get_text_widget(self.minus_txt),
            search_query=self.search_var.get(),
            seen_keys=self.seen_keys,
            starred_keys=self.starred_keys,
            hidden_keys=self.hidden_keys,
        )
        self.filtered_posts = filter_and_rank_posts(self.all_posts, params)

        self.tree.delete(*self.tree.get_children())
        for i, p in enumerate(self.filtered_posts):
            preview = re.sub(r"\s+", " ", str(p["text"]))[:135]
            badge = self._status_badge(p["_key"])
            sc_str = f"🔥 {p['_score']}" if p["_score"] >= 8 else str(p["_score"])
            src_disp = p["source"] if p.get("kind") == "Канал" else f"💬 {p['source']}"
            run_label = format_run_badge(p)
            self.tree.insert(
                "",
                tk.END,
                iid=str(i),
                values=(badge, sc_str, p["date"], run_label, src_disp, p["matched"], preview),
            )
        self.count_lbl.config(
            text=f"Найдено: {len(self.filtered_posts)} (в кэше: {len(self.all_posts)})"
        )
        self._update_sort_headings()

    def _on_select_post(self, _event: tk.Event) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.filtered_posts):
            post = self.filtered_posts[idx]
            key = post["_key"]
            self.seen_keys.add(key)
            self.tree.set(sel[0], "status", self._status_badge(key))

            self.url_var.set(post.get("url", ""))
            self.detail_txt.delete("1.0", tk.END)
            run_label = format_run_badge(post)
            run_line = f"Добавлено: запуск {run_label}\n" if run_label else ""
            header = (
                f"Источник: {post['source']} ({post.get('kind', '')}) | "
                f"Дата: {post['date']} | Балл пользы: {post['_score']}\n"
                f"Ссылка: {post.get('url', '')}\n"
                + run_line
                + ("-" * 72)
                + "\n\n"
            )
            self.detail_txt.insert("1.0", header + str(post["text"]))

    def _toggle_star_selected(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.filtered_posts):
            key = self.filtered_posts[idx]["_key"]
            if key in self.starred_keys:
                self.starred_keys.remove(key)
            else:
                self.starred_keys.add(key)
            self.tree.set(sel[0], "status", self._status_badge(key))
            self._save_settings()

    def _hide_selected_post(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.filtered_posts):
            key = self.filtered_posts[idx]["_key"]
            self.hidden_keys.add(key)
            self.apply_filters()

    def _mark_all_visible_seen(self) -> None:
        for p in self.filtered_posts:
            self.seen_keys.add(p["_key"])
        self._save_settings()
        self.apply_filters()

    def _open_current_url(self) -> None:
        url = self.url_var.get().strip()
        if url:
            webbrowser.open(url)

    def _copy_current_url(self) -> None:
        url = self.url_var.get().strip()
        if url:
            self.root.clipboard_clear()
            self.root.clipboard_append(url)

    # --- Выгрузка результатов ---
    def _load_ai_prompt_header(self) -> list[str]:
        if AI_PROMPT_FILE.exists():
            try:
                custom = AI_PROMPT_FILE.read_text(encoding="utf-8").strip()
                if custom:
                    return [*custom.splitlines(), "=" * 72]
            except OSError as exc:
                logger.debug("Не удалось прочитать %s: %s", AI_PROMPT_FILE, exc)
        return [
            "Проанализируй эту подборку вакансий из Telegram под мой профиль:",
            "- Формат: только удалённая работа (Junior / стажёр / Python / AI-автоматизация).",
            "- Отсей: скрытых Middle/Senior, офис/гибрид, холодные звонки, инфобизнес и рекламный мусор.",
            "- Выпиши только реально подходящие вакансии, объясни почему подходят и предложи короткий живой отклик.",
            "=" * 72,
        ]

    def open_exports_folder(self) -> None:
        try:
            EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
            if hasattr(os, "startfile"):
                os.startfile(str(EXPORTS_DIR))
            else:
                webbrowser.open(EXPORTS_DIR.resolve().as_uri())
        except OSError as exc:
            self._log(f"Не удалось открыть папку exports: {exc}")
            messagebox.showerror(
                "Ошибка", f"Не удалось открыть папку exports:\n{exc}"
            )

    def open_export_dialog(self) -> None:
        if not self.filtered_posts:
            messagebox.showinfo("Нет данных", "В выборке пусто.")
            return
        dialog = ExportDialog(self.root, self.filtered_posts)
        self.root.wait_window(dialog)
        if dialog.result is None:
            return
        self._perform_export(dialog.result)

    def _perform_export(self, options: dict[str, Any]) -> None:
        posts: list[dict[str, Any]] = options["posts"]
        fmt = options["format"]
        with_prompt = bool(options.get("with_prompt")) and fmt == "txt"
        destination = options["destination"]

        if fmt == "csv":
            content = build_csv_text(posts, self.starred_keys)
            ext = ".csv"
            prefix = "tg_vacancies"
            encoding = "utf-8-sig"
            label = "CSV"
        elif with_prompt:
            prompt_lines = self._load_ai_prompt_header()
            content = build_prompt_export_text(
                prompt_lines, posts, self.active_profile_name
            )
            ext = ".txt"
            prefix = "tg_vacancies_ai"
            encoding = "utf-8"
            label = "TXT с промптом"
        else:
            content = build_plain_txt(posts, self.active_profile_name)
            ext = ".txt"
            prefix = "tg_vacancies"
            encoding = "utf-8"
            label = "TXT"

        if destination == "clipboard":
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(content)
            except tk.TclError as exc:
                self._log(f"Не удалось скопировать в буфер: {exc}")
                messagebox.showerror(
                    "Ошибка буфера", f"Не удалось скопировать в буфер:\n{exc}"
                )
                return
            self._log(f"Скопировано в буфер ({label}): {len(posts)} шт.")
            messagebox.showinfo(
                "Скопировано в буфер",
                f"Скопировано {len(posts)} шт. ({label}).\n"
                "Теперь можно вставить в чат с ИИ или документ.",
            )
            return

        try:
            EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
            path = build_export_path(EXPORTS_DIR, ext, prefix=prefix)
            with open(path, "w", encoding=encoding, newline="") as f:
                f.write(content)
        except OSError as exc:
            self._log(f"Не удалось сохранить {label}: {exc}")
            messagebox.showerror(
                "Ошибка сохранения", f"Не удалось сохранить {label}:\n{exc}"
            )
            return
        self._log(f"Сохранено ({label}): {len(posts)} шт. → {path}")
        messagebox.showinfo("Сохранено", f"{label}: {len(posts)} шт.\nФайл: {path}")
