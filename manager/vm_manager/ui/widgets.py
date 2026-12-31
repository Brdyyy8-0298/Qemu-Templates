"""Shared curses rendering, keybinding matching, and reusable modal helpers."""

from __future__ import annotations

import curses
import os
from pathlib import Path
from typing import Any

from ..units import expand_path
from .themes import ThemeManager

_SPECIAL_KEY_NAMES: dict[str, set[int]] = {
    "UP": {curses.KEY_UP},
    "DOWN": {curses.KEY_DOWN},
    "LEFT": {curses.KEY_LEFT},
    "RIGHT": {curses.KEY_RIGHT},
    "HOME": {curses.KEY_HOME},
    "END": {curses.KEY_END},
    "PPAGE": {curses.KEY_PPAGE},
    "PGUP": {curses.KEY_PPAGE},
    "NPAGE": {curses.KEY_NPAGE},
    "PGDN": {curses.KEY_NPAGE},
    "ENTER": {10, 13, curses.KEY_ENTER},
    "RETURN": {10, 13, curses.KEY_ENTER},
    "ESC": {27},
    "ESCAPE": {27},
    "SPACE": {32},
    "TAB": {9},
    "BACKSPACE": {8, 127, curses.KEY_BACKSPACE},
    "DELETE": {curses.KEY_DC},
    "DC": {curses.KEY_DC},
}
for _fn in range(1, 13):
    _SPECIAL_KEY_NAMES[f"F{_fn}"] = {getattr(curses, f"KEY_F{_fn}", -1)}


def key_matches(ch: int, binding: str) -> bool:
    if not binding:
        return False
    b = binding.strip()
    upper = b.upper()
    if upper in _SPECIAL_KEY_NAMES:
        return ch in _SPECIAL_KEY_NAMES[upper]
    if upper.startswith("CTRL+") and len(upper) == 6:
        target = upper[5]
        if "A" <= target <= "Z":
            return ch == (ord(target) - 64)
    if len(b) == 1:
        return ch == ord(b)
    return False


def format_key_label(binding: str, ascii_mode: bool = False) -> str:
    upper = binding.strip().upper()
    if ascii_mode:
        return {
            "UP": "Up",
            "DOWN": "Dn",
            "LEFT": "Lt",
            "RIGHT": "Rt",
            "ENTER": "Enter",
            "RETURN": "Enter",
            "ESC": "Esc",
            "ESCAPE": "Esc",
            "SPACE": "Space",
            "PPAGE": "PgUp",
            "NPAGE": "PgDn",
            "DELETE": "Del",
            "BACKSPACE": "Bksp",
        }.get(upper, binding)
    return {
        "UP": "↑",
        "DOWN": "↓",
        "LEFT": "←",
        "RIGHT": "→",
        "ENTER": "Enter",
        "RETURN": "Enter",
        "ESC": "Esc",
        "ESCAPE": "Esc",
        "SPACE": "Space",
        "PPAGE": "PgUp",
        "NPAGE": "PgDn",
        "DELETE": "Del",
        "BACKSPACE": "Bksp",
    }.get(upper, binding)


def safe_addstr(win: curses.window, y: int, x: int, text: str, attr: int = 0) -> None:
    max_y, max_x = win.getmaxyx()
    if y < 0 or y >= max_y or x < 0 or x >= max_x:
        return
    avail = max_x - x
    if y == max_y - 1 and avail > 0:
        avail -= 1
    if avail <= 0:
        return
    try:
        win.addnstr(y, x, text, avail, attr)
    except curses.error:
        pass


def fill_line(win: curses.window, y: int, text: str, attr: int) -> None:
    _, max_x = win.getmaxyx()
    safe_addstr(win, y, 0, text[:max_x].ljust(max_x), attr)


def draw_modal_box(
    win: curses.window,
    themes: ThemeManager,
    title: str,
    body_lines: list[tuple[str, str]],
    footer: str,
    header_slot: str = "modal_hdr",
) -> None:
    rows, cols = win.getmaxyx()
    content_w = max([len(title) + 2, len(footer) + 2, *(len(t) + 2 for t, _ in body_lines)], default=40)
    box_w = max(36, min(cols - 4, content_w + 2))
    box_h = min(rows - 2, len(body_lines) + 2)
    bx = max(1, (cols - box_w) // 2)
    by = max(1, (rows - box_h) // 2)

    safe_addstr(win, by, bx, f" {title} "[:box_w].ljust(box_w), themes.attr(header_slot, curses.A_BOLD))
    max_body = max(1, box_h - 2)
    for i in range(max_body):
        if i >= len(body_lines):
            break
        text, slot = body_lines[i]
        safe_addstr(win, by + 1 + i, bx, f" {text}"[:box_w].ljust(box_w), themes.attr(slot))
    safe_addstr(win, by + 1 + min(max_body, len(body_lines)), bx, f" {footer} "[:box_w].ljust(box_w), themes.attr("modal", curses.A_BOLD))


def draw_input_bar(
    win: curses.window,
    themes: ThemeManager,
    label: str,
    buf: str,
    hint: str,
    err: str = "",
) -> None:
    rows, cols = win.getmaxyx()
    if err:
        fill_line(win, rows - 2, f" ! {err} ", themes.attr("input_err", curses.A_BOLD))
    else:
        fill_line(win, rows - 2, f" {hint} ", themes.attr("status"))
    shown = buf
    prefix = f" {label}: "
    max_buf = max(8, cols - len(prefix) - 24)
    if len(shown) > max_buf:
        shown = "…" + shown[-(max_buf - 1):]
    fill_line(win, rows - 1, f"{prefix}{shown}_   (Enter apply, Esc cancel)", themes.attr("input", curses.A_BOLD))


def list_directory_entries(
    cur_dir: Path,
    extensions: tuple[str, ...] | None = None,
    show_hidden: bool = False,
) -> list[tuple[str, Path, bool]]:
    """Return sorted list of (display_label, full_path, is_dir)."""
    entries: list[tuple[str, Path, bool]] = []
    parent = cur_dir.parent
    if parent != cur_dir:
        entries.append(("../", parent, True))
    try:
        children = list(cur_dir.iterdir())
    except OSError:
        return entries

    dirs: list[tuple[str, Path, bool]] = []
    files: list[tuple[str, Path, bool]] = []
    exts = tuple(e.lower() for e in extensions) if extensions else None

    for child in children:
        name = child.name
        if not show_hidden and name.startswith("."):
            continue
        try:
            is_dir = child.is_dir()
        except OSError:
            continue
        if is_dir:
            dirs.append((f"{name}/", child, True))
        else:
            if exts and not name.lower().endswith(exts):
                continue
            files.append((name, child, False))

    dirs.sort(key=lambda item: item[0].lower())
    files.sort(key=lambda item: item[0].lower())
    entries.extend(dirs)
    entries.extend(files)
    return entries


def initial_browse_dir(preferred: str, fallback: str) -> Path:
    for cand in (preferred, fallback, os.path.expanduser("~"), "/"):
        if not cand:
            continue
        p = Path(expand_path(cand))
        if p.is_file():
            return p.parent
        if p.is_dir():
            return p
    return Path("/")


def cycle_list(values: list[Any], current: Any, step: int = 1) -> Any:
    if not values:
        return current
    try:
        idx = values.index(current)
    except ValueError:
        return values[0]
    return values[(idx + step) % len(values)]
