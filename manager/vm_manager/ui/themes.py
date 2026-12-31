"""Built-in and TOML-customizable color themes inspired by Aethxl VM Manager."""

from __future__ import annotations

import curses
from typing import Any

# Standard ANSI color names mapped to curses constants
_COLOR_MAP: dict[str, int] = {
    "default": -1,
    "black": curses.COLOR_BLACK,
    "red": curses.COLOR_RED,
    "green": curses.COLOR_GREEN,
    "yellow": curses.COLOR_YELLOW,
    "blue": curses.COLOR_BLUE,
    "magenta": curses.COLOR_MAGENTA,
    "cyan": curses.COLOR_CYAN,
    "white": curses.COLOR_WHITE,
    "bright_black": 8,
    "gray": 8,
    "grey": 8,
    "bright_red": 9,
    "bright_green": 10,
    "bright_yellow": 11,
    "bright_blue": 12,
    "bright_magenta": 13,
    "bright_cyan": 14,
    "bright_white": 15,
}

BUILTIN_THEMES: dict[str, dict[str, str]] = {
    "aethxl": {
        "title_fg": "bright_white", "title_bg": "blue",
        "header_fg": "cyan", "header_bg": "default",
        "sel_fg": "black", "sel_bg": "cyan",
        "status_fg": "yellow", "status_bg": "default",
        "keybar_fg": "black", "keybar_bg": "cyan",
        "ok_fg": "green", "warn_fg": "yellow", "err_fg": "red",
        "muted_fg": "bright_black", "text_fg": "white", "bright_fg": "bright_white",
        "border_fg": "bright_black", "modal_bg": "black",
        "modal_hdr_fg": "bright_white", "modal_hdr_bg": "red",
        "info_hdr_fg": "bright_white", "info_hdr_bg": "blue",
        "accent_fg": "cyan",
    },
    "dracula": {
        "title_fg": "bright_white", "title_bg": "magenta",
        "header_fg": "bright_cyan", "header_bg": "default",
        "sel_fg": "black", "sel_bg": "bright_magenta",
        "status_fg": "bright_yellow", "status_bg": "default",
        "keybar_fg": "black", "keybar_bg": "bright_cyan",
        "ok_fg": "bright_green", "warn_fg": "bright_yellow", "err_fg": "bright_red",
        "muted_fg": "bright_black", "text_fg": "white", "bright_fg": "bright_white",
        "border_fg": "magenta", "modal_bg": "black",
        "modal_hdr_fg": "bright_white", "modal_hdr_bg": "red",
        "info_hdr_fg": "bright_white", "info_hdr_bg": "magenta",
        "accent_fg": "bright_magenta",
    },
    "nord": {
        "title_fg": "bright_white", "title_bg": "blue",
        "header_fg": "bright_cyan", "header_bg": "default",
        "sel_fg": "black", "sel_bg": "bright_blue",
        "status_fg": "cyan", "status_bg": "default",
        "keybar_fg": "black", "keybar_bg": "blue",
        "ok_fg": "green", "warn_fg": "yellow", "err_fg": "red",
        "muted_fg": "bright_black", "text_fg": "white", "bright_fg": "bright_white",
        "border_fg": "blue", "modal_bg": "black",
        "modal_hdr_fg": "bright_white", "modal_hdr_bg": "red",
        "info_hdr_fg": "bright_white", "info_hdr_bg": "blue",
        "accent_fg": "bright_cyan",
    },
    "gruvbox": {
        "title_fg": "black", "title_bg": "yellow",
        "header_fg": "bright_yellow", "header_bg": "default",
        "sel_fg": "black", "sel_bg": "bright_green",
        "status_fg": "bright_yellow", "status_bg": "default",
        "keybar_fg": "black", "keybar_bg": "yellow",
        "ok_fg": "bright_green", "warn_fg": "bright_yellow", "err_fg": "bright_red",
        "muted_fg": "bright_black", "text_fg": "white", "bright_fg": "bright_white",
        "border_fg": "yellow", "modal_bg": "black",
        "modal_hdr_fg": "bright_white", "modal_hdr_bg": "red",
        "info_hdr_fg": "black", "info_hdr_bg": "yellow",
        "accent_fg": "bright_yellow",
    },
    "catppuccin": {
        "title_fg": "black", "title_bg": "bright_cyan",
        "header_fg": "bright_magenta", "header_bg": "default",
        "sel_fg": "black", "sel_bg": "bright_blue",
        "status_fg": "bright_yellow", "status_bg": "default",
        "keybar_fg": "black", "keybar_bg": "bright_magenta",
        "ok_fg": "bright_green", "warn_fg": "bright_yellow", "err_fg": "bright_red",
        "muted_fg": "bright_black", "text_fg": "white", "bright_fg": "bright_white",
        "border_fg": "bright_blue", "modal_bg": "black",
        "modal_hdr_fg": "bright_white", "modal_hdr_bg": "red",
        "info_hdr_fg": "black", "info_hdr_bg": "bright_cyan",
        "accent_fg": "bright_blue",
    },
    "mono": {
        "title_fg": "black", "title_bg": "white",
        "header_fg": "bright_white", "header_bg": "default",
        "sel_fg": "black", "sel_bg": "white",
        "status_fg": "white", "status_bg": "default",
        "keybar_fg": "black", "keybar_bg": "white",
        "ok_fg": "bright_white", "warn_fg": "white", "err_fg": "bright_white",
        "muted_fg": "white", "text_fg": "white", "bright_fg": "bright_white",
        "border_fg": "white", "modal_bg": "black",
        "modal_hdr_fg": "black", "modal_hdr_bg": "white",
        "info_hdr_fg": "black", "info_hdr_bg": "white",
        "accent_fg": "bright_white",
    },
}

PAIR_SLOTS = (
    "title", "header", "sel", "status", "keybar",
    "ok", "warn", "err", "muted", "text", "bright",
    "border", "modal", "modal_hdr", "info_hdr", "accent",
    "input", "input_err",
)


def available_themes(custom_themes: dict[str, dict[str, Any]] | None = None) -> list[str]:
    names = list(BUILTIN_THEMES.keys())
    if custom_themes:
        for k in custom_themes:
            if k not in names:
                names.append(k)
    return names


def resolve_theme_dict(name: str, custom_themes: dict[str, dict[str, Any]] | None = None) -> dict[str, str]:
    base = dict(BUILTIN_THEMES["aethxl"])
    if name in BUILTIN_THEMES:
        base.update(BUILTIN_THEMES[name])
    if custom_themes and name in custom_themes:
        for k, v in custom_themes[name].items():
            if isinstance(v, str):
                base[k] = v.strip().lower()
    return base


def _resolve_color(name: str, has_16: bool) -> int:
    c = _COLOR_MAP.get(str(name or "default").strip().lower(), -1)
    if c >= 8 and not has_16:
        return c - 8
    return c


class ThemeManager:
    def __init__(self, custom_themes: dict[str, dict[str, Any]] | None = None):
        self.custom_themes = custom_themes or {}
        self.current_name = "aethxl"
        self.pairs: dict[str, int] = {}
        self.has_colors = False
        self.has_16 = False

    def init_curses(self, theme_name: str = "aethxl") -> None:
        try:
            if curses.has_colors():
                curses.start_color()
                try:
                    curses.use_default_colors()
                except curses.error:
                    pass
                self.has_colors = True
                self.has_16 = curses.COLORS >= 16
        except curses.error:
            self.has_colors = False
        self.apply(theme_name)

    def apply(self, theme_name: str) -> str:
        names = available_themes(self.custom_themes)
        if theme_name not in names:
            theme_name = "aethxl"
        self.current_name = theme_name
        spec = resolve_theme_dict(theme_name, self.custom_themes)

        if not self.has_colors:
            self.pairs = {slot: 0 for slot in PAIR_SLOTS}
            return theme_name

        slot_colors = {
            "title": (spec["title_fg"], spec["title_bg"]),
            "header": (spec["header_fg"], spec["header_bg"]),
            "sel": (spec["sel_fg"], spec["sel_bg"]),
            "status": (spec["status_fg"], spec["status_bg"]),
            "keybar": (spec["keybar_fg"], spec["keybar_bg"]),
            "ok": (spec["ok_fg"], "default"),
            "warn": (spec["warn_fg"], "default"),
            "err": (spec["err_fg"], "default"),
            "muted": (spec["muted_fg"], "default"),
            "text": (spec["text_fg"], "default"),
            "bright": (spec["bright_fg"], "default"),
            "border": (spec["border_fg"], "default"),
            "modal": (spec["bright_fg"], spec["modal_bg"]),
            "modal_hdr": (spec["modal_hdr_fg"], spec["modal_hdr_bg"]),
            "info_hdr": (spec["info_hdr_fg"], spec["info_hdr_bg"]),
            "accent": (spec["accent_fg"], "default"),
            "input": (spec["title_fg"], spec["title_bg"]),
            "input_err": ("bright_white", "red"),
        }

        for idx, slot in enumerate(PAIR_SLOTS, start=1):
            fg_n, bg_n = slot_colors[slot]
            fg = _resolve_color(fg_n, self.has_16)
            bg = _resolve_color(bg_n, self.has_16)
            try:
                curses.init_pair(idx, fg, bg)
                self.pairs[slot] = curses.color_pair(idx)
            except curses.error:
                self.pairs[slot] = 0
        return theme_name

    def attr(self, slot: str, extra: int = 0) -> int:
        base = self.pairs.get(slot, 0)
        if not self.has_colors:
            if slot in ("title", "sel", "keybar", "modal_hdr", "info_hdr", "input"):
                return curses.A_REVERSE | extra
            if slot in ("header", "bright"):
                return curses.A_BOLD | extra
        return base | extra

    def cycle(self) -> str:
        names = available_themes(self.custom_themes)
        idx = names.index(self.current_name) if self.current_name in names else 0
        nxt = names[(idx + 1) % len(names)]
        return self.apply(nxt)
