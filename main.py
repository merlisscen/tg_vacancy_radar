#!/usr/bin/env python3
"""Точка входа TG Vacancy Radar."""

from __future__ import annotations

import tkinter as tk

from app.config import configure_logging, load_env_config
from app.gui import JobRadarApp, enable_ru_hotkeys, enable_windows_dpi


def main() -> None:
    cfg = load_env_config()
    configure_logging(cfg.log_level)
    enable_windows_dpi()
    root = tk.Tk()
    enable_ru_hotkeys(root)
    JobRadarApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
