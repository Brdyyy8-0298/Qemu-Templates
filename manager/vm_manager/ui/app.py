"""Curses TUI VM Manager modeled after Aethxl Linux's src/vm/manager.js.

Arrow keys are the primary navigation defaults; every keybinding, preset, and
color theme is customizable via TOML (~/.config/qemu-templates-manager/config.toml).
Zero X/Wayland dependencies — works over bare TTY, SSH, tmux, or any terminal.
"""

from __future__ import annotations

import copy
import curses
import os
from pathlib import Path
from typing import Any

from ..backend import (
    VMRuntimeState,
    clear_log,
    collect_warnings,
    dry_run_command,
    force_stop_vm,
    get_vm_state,
    log_file_path,
    pause_resume_vm,
    read_log_tail,
    reboot_vm,
    run_vm_in_tty,
    shutdown_vm,
    start_vm,
)
from ..config import (
    AppConfig,
    VMStore,
    apply_preset,
    build_default_vm,
    normalize_vm,
)
from ..scripts import (
    SCRIPT_SPECS,
    find_matching_scripts,
    get_script_spec,
    list_arches,
    list_firmwares,
    list_os_families,
    resolve_script_path,
)
from ..storage import (
    check_resize_is_shrink,
    clone_vm,
    collect_vm_files,
    create_disk,
    create_nvram,
    delete_vm_files,
    disk_format_from_path,
    ensure_secboot_suffix,
    qemu_img_info,
    resize_disk,
)
from ..transfer import export_vm_to_file, export_vm_to_json, import_vm_from_file
from ..units import (
    expand_path,
    format_bytes,
    generate_uuid,
    make_unique_name,
    normalize_qemu_disk_size,
    normalize_qemu_ram,
    parse_port,
    parse_positive_int,
    read_host_memory_mb,
    sanitize_name,
)
from .themes import ThemeManager
from .widgets import (
    cycle_list,
    draw_input_bar,
    draw_modal_box,
    fill_line,
    format_key_label,
    initial_browse_dir,
    key_matches,
    list_directory_entries,
    safe_addstr,
)


def _fmt_size_short(path_str: str) -> str:
    p = Path(expand_path(path_str))
    if not p.exists():
        return "missing"
    ok, info = qemu_img_info(str(p))
    if not ok or not isinstance(info, dict):
        try:
            return format_bytes(p.stat().st_size)
        except OSError:
            return "?"
    vsz = format_bytes(int(info.get("virtual-size") or 0))
    asz = format_bytes(int(info.get("actual-size") or 0))
    fmt = str(info.get("format") or "?")
    return f"{fmt} {vsz} ({asz} on disk)"


class VMManagerApp:
    def __init__(self, stdscr: curses.window, cfg: AppConfig, store: VMStore):
        self.stdscr = stdscr
        self.cfg = cfg
        self.store = store
        self.themes = ThemeManager(cfg.custom_themes)
        self.themes.init_curses(cfg.theme)
        self.ascii = bool(cfg.text_mode)
        self.g_ptr = ">" if self.ascii else "▸"
        self.g_sep = "|" if self.ascii else "│"
        self.g_arr = "->" if self.ascii else "→"
        self.g_nav = "Up/Dn" if self.ascii else "↑/↓"

        # Modes:
        # "list" | "search" | "viewer" | "wizard" | "edit" | "edit_input"
        # "disks" | "disk_input" | "confirm_shrink" | "extra_env" | "env_input"
        # "file_browser" | "confirm_delete" | "confirm_delete_files"
        # "confirm_clone" | "nvram" | "preset_pick"
        self.mode = "list"
        self.selected_idx = 0
        self.list_scroll = 0
        self.search_query = ""
        self.status_msg = "↑/↓ select, Enter start, n new, e edit, D disks, v preview, / search, ? keys."
        self.status_level = "status"

        # Runtime state cache
        self.states: dict[str, VMRuntimeState] = {}
        self.warnings_cache: dict[str, list[str]] = {}

        # Viewer state
        self.viewer_title = ""
        self.viewer_lines: list[str] = []
        self.viewer_scroll = 0
        self.viewer_kind = ""  # "preview" | "logs" | "info" | "export" | "disk_info"
        self.export_vm_obj: dict[str, Any] | None = None

        # Wizard state
        self.wiz_step = 0  # 0=OS, 1=Arch, 2=FW, 3=Script, 4=Preset
        self.wiz_cursor = 0
        self.wiz_os = "AnyOS"
        self.wiz_arch = "x64"
        self.wiz_fw = "uefi"
        self.wiz_script_id = "anyos-x64-uefi"
        self.wiz_preset_id = "mid"

        # Editor state
        self.edit_vm: dict[str, Any] | None = None
        self.edit_is_new = False
        self.edit_idx = 0
        self.edit_scroll = 0

        # Input bar state
        self.input_label = ""
        self.input_buf = ""
        self.input_hint = ""
        self.input_err = ""
        self.input_return_mode = "list"
        self.input_callback = None

        # Disk manager state
        self.disk_idx = 0
        self.disk_parent_mode = "list"  # "list" | "edit"
        self.disk_target_vm: dict[str, Any] | None = None
        self.pending_shrink: tuple[str, str, int, int] | None = None

        # Extra env editor state
        self.env_idx = 0
        self.env_keys: list[str] = []

        # File browser state
        self.fb_dir = Path.home()
        self.fb_entries: list[tuple[str, Path, bool]] = []
        self.fb_idx = 0
        self.fb_scroll = 0
        self.fb_exts: tuple[str, ...] | None = None
        self.fb_use_filter = True
        self.fb_show_hidden = False
        self.fb_title = "Select File"
        self.fb_return_mode = "edit"
        self.fb_callback = None
        self.fb_allow_dir = False

        # Delete / Clone confirmation state
        self.delete_target: dict[str, Any] | None = None
        self.delete_files_list: list[str] = []

        # NVRAM creator state
        self.nvram_secboot = False

        # Preset picker state
        self.preset_idx = 0
        self.preset_target_mode = "create"  # "create" | "apply_edit"

        self._restore_selection()
        self.refresh_states()

    # ---- Helpers ----

    def _restore_selection(self) -> None:
        vms = self.visible_vms()
        if not vms:
            self.selected_idx = 0
            return
        for i, vm in enumerate(vms):
            if vm["id"] == self.store.selected_id:
                self.selected_idx = i
                return
        self.selected_idx = min(self.selected_idx, len(vms) - 1)

    def visible_vms(self) -> list[dict[str, Any]]:
        q = self.search_query.strip().lower()
        if not q:
            return self.store.vms
        out: list[dict[str, Any]] = []
        for vm in self.store.vms:
            st = self.states.get(vm["id"], VMRuntimeState()).status
            hay = " ".join([
                str(vm.get("name") or ""),
                str(vm.get("description") or ""),
                str(vm.get("script_id") or ""),
                str(vm.get("custom_script") or ""),
                " ".join(vm.get("tags") or []),
                st,
            ]).lower()
            if q in hay:
                out.append(vm)
        return out

    def selected_vm(self) -> dict[str, Any] | None:
        vms = self.visible_vms()
        if not vms:
            return None
        self.selected_idx = max(0, min(self.selected_idx, len(vms) - 1))
        return vms[self.selected_idx]

    def set_status(self, msg: str, level: str = "status") -> None:
        self.status_msg = msg
        self.status_level = level

    def bind(self, action: str) -> str:
        return self.cfg.keybindings.get(action, "")

    def is_action(self, ch: int, action: str) -> bool:
        return key_matches(ch, self.bind(action))

    def refresh_states(self) -> None:
        self.states = {vm["id"]: get_vm_state(vm["id"], self.cfg) for vm in self.store.vms}
        self.warnings_cache = {
            vm["id"]: collect_warnings(vm, self.store.vms, self.cfg) for vm in self.store.vms
        }

    def prompt_input(
        self,
        label: str,
        initial: str,
        hint: str,
        return_mode: str,
        callback,
    ) -> None:
        self.input_label = label
        self.input_buf = initial
        self.input_hint = hint
        self.input_err = ""
        self.input_return_mode = return_mode
        self.input_callback = callback
        self.mode = "input_prompt"

    def open_file_browser(
        self,
        title: str,
        start_path: str,
        fallback_dir: str,
        return_mode: str,
        callback,
        extensions: tuple[str, ...] | None = None,
        allow_dir: bool = False,
    ) -> None:
        self.fb_title = title
        self.fb_dir = initial_browse_dir(start_path, fallback_dir)
        self.fb_exts = extensions
        self.fb_use_filter = extensions is not None
        self.fb_show_hidden = False
        self.fb_idx = 0
        self.fb_scroll = 0
        self.fb_return_mode = return_mode
        self.fb_callback = callback
        self.fb_allow_dir = allow_dir
        self._reload_fb()
        self.mode = "file_browser"

    def _reload_fb(self) -> None:
        exts = self.fb_exts if self.fb_use_filter else None
        self.fb_entries = list_directory_entries(self.fb_dir, extensions=exts, show_hidden=self.fb_show_hidden)
        self.fb_idx = max(0, min(self.fb_idx, max(0, len(self.fb_entries) - 1)))

    # ---- Rendering ----

    def render(self) -> None:
        self.stdscr.erase()
        rows, cols = self.stdscr.getmaxyx()
        if rows < 12 or cols < 48:
            safe_addstr(self.stdscr, 0, 0, f"Terminal too small ({cols}x{rows}). Resize to >= 48x12.", self.themes.attr("err"))
            self.stdscr.refresh()
            return

        if self.mode == "viewer":
            self.render_viewer(rows, cols)
        elif self.mode == "wizard":
            self.render_wizard(rows, cols)
        elif self.mode == "edit":
            self.render_edit(rows, cols)
        elif self.mode == "disks":
            self.render_disks(rows, cols)
        elif self.mode == "extra_env":
            self.render_extra_env(rows, cols)
        elif self.mode == "file_browser":
            self.render_file_browser(rows, cols)
        elif self.mode == "preset_pick":
            self.render_preset_pick(rows, cols)
        elif self.mode == "input_prompt":
            # Keep context screen underneath
            self._render_underlying(self.input_return_mode, rows, cols)
            draw_input_bar(self.stdscr, self.themes, self.input_label, self.input_buf, self.input_hint, self.input_err)
        elif self.mode == "confirm_shrink":
            self.render_disks(rows, cols)
            if self.pending_shrink:
                path_s, new_sz, cur_b, target_b = self.pending_shrink
                draw_modal_box(
                    self.stdscr, self.themes,
                    "WARNING: Disk Shrink Data Loss",
                    [
                        (f"Disk: {path_s}", "modal"),
                        (f"Shrink {format_bytes(cur_b)} -> {format_bytes(target_b)} ({new_sz})!", "warn"),
                        ("Shrinking can CORRUPT filesystems or lose data.", "warn"),
                    ],
                    "y Shrink anyway   n / Esc Cancel",
                )
        elif self.mode == "confirm_delete":
            self.render_list(rows, cols)
            t = self.delete_target
            draw_modal_box(
                self.stdscr, self.themes,
                "Confirm Delete VM",
                [
                    (f"Delete VM config '{t['name'] if t else ''}' from list?", "modal"),
                    ("You will be asked separately before deleting disk files.", "warn"),
                ],
                "y Remove VM config   n / Esc Cancel",
            )
        elif self.mode == "confirm_delete_files":
            self.render_list(rows, cols)
            t = self.delete_target
            body: list[tuple[str, str]] = [
                (f"Also DELETE associated files for '{t['name'] if t else ''}'?", "warn"),
            ]
            for fp in self.delete_files_list[:8]:
                body.append((f"  - {fp}", "modal"))
            if len(self.delete_files_list) > 8:
                body.append((f"  ... (+{len(self.delete_files_list) - 8} more)", "muted"))
            draw_modal_box(
                self.stdscr, self.themes,
                "Confirm DELETE Disk / NVRAM / TPM Files",
                body,
                "y PERMANENTLY DELETE files   n / Esc Keep files",
            )
        elif self.mode == "nvram":
            self.render_list(rows, cols)
            sel = self.selected_vm()
            vp = sel.get("vars", "") if sel else ""
            shown = ensure_secboot_suffix(vp) if self.nvram_secboot else vp
            draw_modal_box(
                self.stdscr, self.themes,
                "Create UEFI NVRAM File",
                [
                    (f"VM: {sel['name'] if sel else '(none)'}", "modal"),
                    (f"Secure Boot: {'ON (requires virt-fw-vars)' if self.nvram_secboot else 'OFF'}", "accent"),
                    (f"Output: {shown or '(set VARS path first)'}", "modal"),
                ],
                "s Toggle Secure Boot   Enter Create   Esc Cancel",
                header_slot="info_hdr",
            )
        else:
            self.render_list(rows, cols)
        self.stdscr.refresh()

    def _render_underlying(self, underlying: str, rows: int, cols: int) -> None:
        if underlying == "edit":
            self.render_edit(rows, cols)
        elif underlying == "disks":
            self.render_disks(rows, cols)
        elif underlying == "extra_env":
            self.render_extra_env(rows, cols)
        elif underlying == "file_browser":
            self.render_file_browser(rows, cols)
        elif underlying == "viewer":
            self.render_viewer(rows, cols)
        else:
            self.render_list(rows, cols)

    def _format_keybar_line(self, items: list[tuple[str, str]]) -> str:
        parts = []
        for action, label in items:
            if action == "up":
                k = f"{format_key_label(self.bind('up'), self.ascii)}/{format_key_label(self.bind('down'), self.ascii)}"
            else:
                k = format_key_label(self.bind(action), self.ascii)
            parts.append(f"{k} {label}")
        return " " + "  ".join(parts) + " "

    def render_list(self, rows: int, cols: int) -> None:
        vms = self.visible_vms()
        sel = self.selected_vm()
        avail_mb, total_mb = read_host_memory_mb()
        mem_info = f"RAM {avail_mb}/{total_mb} MiB free" if total_mb else "RAM ?"
        kvm_ok = os.path.exists("/dev/kvm") and os.access("/dev/kvm", os.W_OK)
        title = f" Qemu-Templates VM Manager  |  KVM:{'OK' if kvm_ok else 'NO'}  |  {mem_info}  |  Theme: {self.themes.current_name} "
        fill_line(self.stdscr, 0, title, self.themes.attr("title", curses.A_BOLD))

        split = max(30, min(46, int(cols * 0.40)))
        ftag = f" [/{self.search_query}]" if self.search_query else ""
        left_hdr = f" Virtual Machines ({len(vms)}/{len(self.store.vms)}){ftag} "
        right_hdr = " Spec & Warnings  ([RUN] [SEC] [ENV] [QEM]) "
        safe_addstr(self.stdscr, 1, 0, left_hdr[:split].ljust(split), self.themes.attr("header", curses.A_BOLD))
        safe_addstr(self.stdscr, 1, split, self.g_sep, self.themes.attr("border"))
        safe_addstr(self.stdscr, 1, split + 1, right_hdr[:max(0, cols - split - 1)].ljust(max(0, cols - split - 1)), self.themes.attr("header", curses.A_BOLD))

        body_top = 2
        body_bot = rows - 4
        max_vis = max(1, body_bot - body_top + 1)

        for r in range(body_top, body_bot + 1):
            safe_addstr(self.stdscr, r, split, self.g_sep, self.themes.attr("border"))

        if not vms:
            msg = " (no matching VMs)" if self.search_query else " (no VMs configured yet)"
            safe_addstr(self.stdscr, body_top + 1, 1, msg[:split - 2], self.themes.attr("muted"))
            if not self.search_query:
                safe_addstr(self.stdscr, body_top + 3, 1, f" '{format_key_label(self.bind('new_vm'))}' wizard  |  '1/2/3' preset  |  '{format_key_label(self.bind('import_vm'))}' import"[:split - 2], self.themes.attr("accent"))
        else:
            list_rows = max(1, max_vis - 3)
            if self.selected_idx < self.list_scroll:
                self.list_scroll = self.selected_idx
            if self.selected_idx >= self.list_scroll + list_rows:
                self.list_scroll = self.selected_idx - list_rows + 1

            for i in range(min(list_rows, len(vms) - self.list_scroll)):
                idx = self.list_scroll + i
                vm = vms[idx]
                st = self.states.get(vm["id"], VMRuntimeState())
                warns = self.warnings_cache.get(vm["id"], [])
                st_tag = "RUN" if st.status == "running" else ("PAU" if st.status == "paused" else "OFF")
                mode_tag = "[T]" if vm.get("temporary") else ("[S]" if vm.get("display_ui") == "none" else "[P]")
                w_mark = "!" if warns else " "
                spec_txt = f"{int(vm.get('cpus') or 0):>2}C/{str(vm.get('ram') or '?'):<4}"
                name_w = max(4, split - 20)
                name_str = str(vm.get("name") or "vm")[:name_w].ljust(name_w)
                marker = self.g_ptr if idx == self.selected_idx else " "
                line = f" {marker} {name_str} {spec_txt} {st_tag} {mode_tag}{w_mark}"[:split].ljust(split)
                if idx == self.selected_idx:
                    safe_addstr(self.stdscr, body_top + i, 0, line, self.themes.attr("sel", curses.A_BOLD))
                else:
                    row_attr = self.themes.attr("ok") if st.status == "running" else (
                        self.themes.attr("warn") if st.status == "paused" else self.themes.attr("text")
                    )
                    safe_addstr(self.stdscr, body_top + i, 0, line, row_attr)

            if body_bot - 2 >= body_top + min(list_rows, len(vms) - self.list_scroll):
                safe_addstr(self.stdscr, body_bot - 2, 1, "RUN=Running  PAU=Paused  OFF=Stopped"[:split - 2], self.themes.attr("ok"))
                safe_addstr(self.stdscr, body_bot - 1, 1, "[P]=Persist [T]=Temp [S]=TTY serial"[:split - 2], self.themes.attr("muted"))
                safe_addstr(self.stdscr, body_bot, 1, "!=Warning  /=Search  m=TextMode"[:split - 2], self.themes.attr("warn"))

        if sel:
            self.render_detail(sel, body_top, body_bot, split + 2, max(10, cols - split - 3))

        if self.mode == "search":
            fill_line(self.stdscr, rows - 3, f" Filter: {self.search_query}_   (Enter keep filter, Esc clear)", self.themes.attr("input", curses.A_BOLD))
        else:
            fill_line(self.stdscr, rows - 3, f" {self.status_msg}", self.themes.attr(self.status_level))

        f1 = self._format_keybar_line([
            ("up", "Sel"), ("start", "Start"), ("shutdown", "Stop"), ("force_stop", "Kill"),
            ("new_vm", "New"), ("edit", "Edit"), ("clone", "Clone"), ("delete", "Del"),
            ("disks", "Disks"),
        ])
        f2 = self._format_keybar_line([
            ("command_preview", "Cmd"), ("logs", "Logs"), ("temp_mode", "Temp"),
            ("text_mode", "TTY"), ("nvram_create", "NV"), ("search", "Find"),
            ("export_vm", "Exp"), ("import_vm", "Imp"),
            ("theme_cycle", "Thm"), ("config_info", "Cfg"), ("quit", "Quit"),
        ])
        fill_line(self.stdscr, rows - 2, f1, self.themes.attr("keybar"))
        fill_line(self.stdscr, rows - 1, f2, self.themes.attr("keybar"))

    def render_detail(self, vm: dict[str, Any], top: int, bot: int, x: int, width: int) -> None:
        st = self.states.get(vm["id"], VMRuntimeState())
        spec = get_script_spec(str(vm.get("script_id") or ""))
        script_path = resolve_script_path(vm, self.cfg.scripts_dir)
        warns = self.warnings_cache.get(vm["id"], [])

        state_str = st.status.upper()
        if st.pid:
            state_str += f" PID:{st.pid}"
        if st.qmp_status and st.qmp_status != st.status:
            state_str += f" ({st.qmp_status})"

        extras = vm.get("extra_disks") or []
        disks_summary = str(vm.get("disk") or "(none)")
        if extras:
            disks_summary += f" (+{len(extras)} extra)"
        if vm.get("disk2"):
            disks_summary += f" | DISK2: {Path(vm['disk2']).name} boot={vm.get('boot', '1')}"

        sec_bits = [
            f"SecBoot={'ON' if vm.get('secboot') else 'off'}",
            f"TPM={'ON' if vm.get('tpm') else 'off'}",
            f"Sandbox={vm.get('sandbox', 'off')}",
            f"Temp={'ON' if vm.get('temporary') else 'off'}",
        ]
        if vm.get("no_shutdown"):
            sec_bits.append("NoShut=ON")
        if vm.get("start_paused"):
            sec_bits.append("PausedStart=ON")

        rows_data: list[tuple[str, str, str, str]] = [
            ("[RUN]", "Name", f"{vm.get('name')}  [{state_str}]", "ok" if st.status == "running" else ("warn" if st.status == "paused" else "bright")),
            ("[ENV]", "Desc", str(vm.get("description") or "(none)"), "text"),
            ("[ENV]", "Script", f"{script_path.name}" + (" (custom)" if vm.get("custom_script") else ""), "accent"),
            ("[ENV]", "Arch/FW", f"{spec.os_family}/{spec.arch}/{spec.firmware.upper()}" if spec else "custom", "text"),
            ("[ENV]", "UUID", str(vm.get("uuid") or "(auto)"), "muted"),
            ("[ENV]", "CPU / RAM", f"{vm.get('cpus')} vCPU  |  {vm.get('ram')}  |  accel={vm.get('accel', 'auto')}", "bright"),
            ("[ENV]", "Disk", disks_summary, "text"),
            ("[ENV]", "Disk Size", f"{vm.get('disk_size', '32G')} ({vm.get('disk_format', 'qcow2')}) | extra={vm.get('extra_disk_size', '32G')}", "text"),
            ("[ENV]", "VARS/NVRAM", str(vm.get("vars") or "(none / BIOS)"), "text"),
            ("[ENV]", "ISO", str(vm.get("iso") or "(none)"), "text"),
        ]
        if vm.get("virtio_iso") or (spec and "VIRTIO_ISO" in spec.supported_vars):
            rows_data.append(("[ENV]", "VirtIO ISO", str(vm.get("virtio_iso") or "(none)"), "text"))
        rows_data.extend([
            ("[ENV]", "Display", f"{vm.get('display_ui')} {vm.get('res_x')}x{vm.get('res_y')} GPU3D={'ON' if vm.get('gpu3d') else 'off'} Venus={'ON' if vm.get('venus') else 'off'} mem={vm.get('gpu_mem')}", "text"),
            ("[ENV]", "Devices", f"VirtIO={'ON' if vm.get('virtio') else 'off'} Mouse={vm.get('mouse')} Audio={vm.get('audio')} FS={'ON' if vm.get('fullscreen') else 'off'}", "text"),
            ("[ENV]", "Network", f"NET={'ON' if vm.get('net') else 'off'}" + (f" SSH{self.g_arr}127.0.0.1:{vm['ssh_port']}" if vm.get("ssh_port") else "") + (f" RDP{self.g_arr}127.0.0.1:{vm['rdp_port']}" if vm.get("rdp_port") else ""), "text"),
            ("[SEC]", "Security", "  ".join(sec_bits), "accent"),
            ("[QEM]", "Extra Args", str(vm.get("extra_flags") or "(none)"), "text"),
        ])
        if vm.get("extra_env"):
            ev_s = " ".join(f"{k}={v}" for k, v in vm["extra_env"].items())
            rows_data.append(("[QEM]", "Extra Env", ev_s, "text"))

        y = top
        for badge, label, val, val_slot in rows_data:
            if y > bot:
                break
            b_slot = "accent" if badge == "[SEC]" else ("muted" if badge == "[QEM]" else "ok")
            safe_addstr(self.stdscr, y, x, badge, self.themes.attr(b_slot))
            safe_addstr(self.stdscr, y, x + 6, f"{label}:".ljust(12), self.themes.attr("bright", curses.A_BOLD))
            safe_addstr(self.stdscr, y, x + 18, str(val)[:max(4, width - 18)], self.themes.attr(val_slot))
            y += 1

        if warns and y + 1 <= bot:
            y += 1
            for w in warns:
                if y > bot:
                    break
                safe_addstr(self.stdscr, y, x, f"! {w}"[:width], self.themes.attr("warn"))
                y += 1

    def render_viewer(self, rows: int, cols: int) -> None:
        fill_line(self.stdscr, 0, f" {self.viewer_title} ", self.themes.attr("title", curses.A_BOLD))
        max_vis = max(1, rows - 3)
        max_scroll = max(0, len(self.viewer_lines) - max_vis)
        self.viewer_scroll = max(0, min(self.viewer_scroll, max_scroll))
        for i in range(max_vis):
            idx = self.viewer_scroll + i
            if idx >= len(self.viewer_lines):
                break
            safe_addstr(self.stdscr, 1 + i, 1, self.viewer_lines[idx][:max(1, cols - 2)], self.themes.attr("text"))
        fill_line(self.stdscr, rows - 2, f" Line {self.viewer_scroll + 1}/{max(1, len(self.viewer_lines))}  {self.status_msg}", self.themes.attr("status"))
        extra = ""
        if self.viewer_kind == "logs":
            extra = "  r Refresh  c Clear"
        elif self.viewer_kind == "export":
            extra = "  s Save to .json file"
        fill_line(self.stdscr, rows - 1, f" {self.g_nav}/PgUp/PgDn Scroll{extra}  Esc/q Back ", self.themes.attr("keybar"))

    # ---- Wizard ----

    def _wizard_options(self) -> tuple[str, list[tuple[str, str]]]:
        if self.wiz_step == 0:
            return "Step 1/5 — Select Guest OS Family", [(o, o) for o in list_os_families()]
        if self.wiz_step == 1:
            return f"Step 2/5 — Select Architecture ({self.wiz_os})", [(a, a) for a in list_arches(self.wiz_os)]
        if self.wiz_step == 2:
            return f"Step 3/5 — Select Firmware ({self.wiz_os} / {self.wiz_arch})", [
                (f, f.upper() + (" (U-Boot on ARM)" if f == "bios" and self.wiz_arch.startswith("arm") else ""))
                for f in list_firmwares(self.wiz_os, self.wiz_arch)
            ]
        if self.wiz_step == 3:
            matches = find_matching_scripts(self.wiz_os, self.wiz_arch, self.wiz_fw)
            return "Step 4/5 — Select Matching Script Template", [
                (s.id, f"{s.label}  ({s.rel_path})") for s in matches
            ]
        items = [
            (pid, f"{p.get('label', pid)} — {p.get('description', '')}")
            for pid, p in self.cfg.presets.items()
        ]
        items.append(("__defaults__", "Script defaults only (no preset overrides)"))
        return "Step 5/5 — Starting Preset (every field stays editable)", items

    def render_wizard(self, rows: int, cols: int) -> None:
        title, opts = self._wizard_options()
        fill_line(self.stdscr, 0, f" Create New VM Wizard  |  {title} ", self.themes.attr("title", curses.A_BOLD))
        safe_addstr(self.stdscr, 2, 2, f"Selection: OS={self.wiz_os}  Arch={self.wiz_arch}  FW={self.wiz_fw.upper()}", self.themes.attr("header", curses.A_BOLD))
        self.wiz_cursor = max(0, min(self.wiz_cursor, max(0, len(opts) - 1)))
        for i, (_val, label) in enumerate(opts):
            if 4 + i >= rows - 3:
                break
            is_sel = i == self.wiz_cursor
            line = f"  {self.g_ptr if is_sel else ' '} {label}"[:cols - 2].ljust(cols - 2)
            safe_addstr(self.stdscr, 4 + i, 1, line, self.themes.attr("sel", curses.A_BOLD) if is_sel else self.themes.attr("text"))
        fill_line(self.stdscr, rows - 2, f" {self.status_msg}", self.themes.attr("status"))
        fill_line(self.stdscr, rows - 1, f" {self.g_nav} Choose   Enter Next   Backspace Back   Esc Cancel ", self.themes.attr("keybar"))

    def render_preset_pick(self, rows: int, cols: int) -> None:
        presets = list(self.cfg.presets.items())
        fill_line(self.stdscr, 0, " Select Preset (all fields remain editable afterwards) ", self.themes.attr("title", curses.A_BOLD))
        self.preset_idx = max(0, min(self.preset_idx, max(0, len(presets) - 1)))
        for i, (pid, p) in enumerate(presets):
            if 2 + i * 2 >= rows - 3:
                break
            is_sel = i == self.preset_idx
            line = f"  {self.g_ptr if is_sel else ' '} {str(p.get('label', pid)):16s}  {p.get('description', '')}"[:cols - 2].ljust(cols - 2)
            safe_addstr(self.stdscr, 2 + i * 2, 1, line, self.themes.attr("sel", curses.A_BOLD) if is_sel else self.themes.attr("text"))
        fill_line(self.stdscr, rows - 1, f" {self.g_nav} Select   Enter Apply   Esc Cancel ", self.themes.attr("keybar"))

    # ---- Full Editor ----

    def _build_edit_fields(self, vm: dict[str, Any]) -> list[dict[str, Any]]:
        spec = get_script_spec(str(vm.get("script_id") or ""))
        sup = spec.supported_vars if spec else None

        def _has(var: str) -> bool:
            return sup is None or var in sup

        script_choices = [s.id for s in SCRIPT_SPECS]
        return [
            # General
            {"key": "name", "group": "General", "badge": "[ENV]", "label": "VM Name", "kind": "text", "val": vm["name"], "hint": "Letters, numbers, dot, dash, underscore"},
            {"key": "description", "group": "General", "badge": "[CFG]", "label": "Description", "kind": "text", "val": vm.get("description") or "(none)", "hint": "Optional note"},
            {"key": "tags", "group": "General", "badge": "[CFG]", "label": "Tags (comma-sep)", "kind": "text", "val": ", ".join(vm.get("tags") or []) or "(none)", "hint": "e.g. linux, dev, gaming"},
            {"key": "script_id", "group": "General", "badge": "[CFG]", "label": "Script Template", "kind": "cycle", "choices": script_choices, "val": vm.get("script_id"), "hint": "←/→ cycle template script"},
            {"key": "custom_script", "group": "General", "badge": "[QEM]", "label": "Custom Script Path", "kind": "browse", "val": vm.get("custom_script") or "(use template)", "hint": "Enter browse file, ←/→ clear"},
            {"key": "uuid", "group": "General", "badge": "[ENV]", "label": "UUID", "kind": "text", "val": vm.get("uuid") or "(auto)", "hint": "Enter edit, or type 'new' to regenerate"},
            # Compute
            {"key": "cpus", "group": "Compute", "badge": "[ENV]", "label": "vCPUs (CPUS)", "kind": "text", "val": str(vm.get("cpus")), "hint": "Whole number (1-256)"},
            {"key": "ram", "group": "Compute", "badge": "[ENV]", "label": "RAM", "kind": "text", "val": str(vm.get("ram")), "hint": "e.g. 512M, 4G, 16G"},
            {"key": "accel", "group": "Compute", "badge": "[ENV]" if _has("ACCEL") else "[N/A]", "label": "Acceleration", "kind": "cycle", "choices": ["auto", "kvm", "tcg"], "val": vm.get("accel", "auto"), "hint": "auto | kvm | tcg (ignored by x64 UEFI originals)"},
            # Storage
            {"key": "__disks__", "group": "Storage", "badge": "[ENV]", "label": "Virtual Disks Manager", "kind": "action", "val": f"DISK + {len(vm.get('extra_disks') or [])} extra [Enter]", "hint": "Create, attach, detach, resize disks"},
            {"key": "disk", "group": "Storage", "badge": "[ENV]", "label": "Primary DISK", "kind": "browse", "exts": (".qcow2", ".raw"), "val": vm.get("disk") or "(required)", "hint": "Enter browse, or type path with 'p'"},
            {"key": "disk_size", "group": "Storage", "badge": "[ENV]", "label": "DISK_SIZE (if new)", "kind": "text", "val": str(vm.get("disk_size", "32G")), "hint": "e.g. 32G, 64G, 1T"},
            {"key": "disk_format", "group": "Storage", "badge": "[CFG]", "label": "Default Disk Format", "kind": "cycle", "choices": ["qcow2", "raw"], "val": vm.get("disk_format", "qcow2"), "hint": "qcow2 | raw"},
            {"key": "extra_disk_size", "group": "Storage", "badge": "[ENV]", "label": "EXTRA_DISK_SIZE", "kind": "text", "val": str(vm.get("extra_disk_size", "32G")), "hint": "Size for auto-created extra disks"},
            # Boot & Firmware
            {"key": "iso", "group": "Boot", "badge": "[ENV]", "label": "ISO Image", "kind": "browse", "exts": (".iso", ".img"), "val": vm.get("iso") or "(none)", "hint": "Enter browse ISO, ←/→ clear"},
            {"key": "virtio_iso", "group": "Boot", "badge": "[ENV]" if _has("VIRTIO_ISO") else "[N/A]", "label": "VIRTIO_ISO", "kind": "browse", "exts": (".iso",), "val": vm.get("virtio_iso") or "(none)", "hint": "Windows virtio-win.iso (Enter browse, ←/→ clear)"},
            {"key": "vars", "group": "Boot", "badge": "[ENV]" if _has("VARS") else "[N/A]", "label": "UEFI VARS (NVRAM)", "kind": "browse", "exts": (".fd", ".raw"), "val": vm.get("vars") or "(none / BIOS)", "hint": "Enter browse (.fd), ←/→ clear"},
            {"key": "ovmf_dir", "group": "Boot", "badge": "[ENV]" if _has("OVMF_DIR") else "[N/A]", "label": "OVMF_DIR override", "kind": "text", "val": vm.get("ovmf_dir") or "(config default)", "hint": "Folder containing OVMF_CODE*.fd"},
            {"key": "fw_code", "group": "Boot", "badge": "[ENV]" if _has("FW_CODE") else "[N/A]", "label": "FW_CODE override", "kind": "browse", "val": vm.get("fw_code") or "(auto)", "hint": "Firmware code path (ARM/x86 UEFI/U-Boot)"},
            {"key": "fw_vars", "group": "Boot", "badge": "[ENV]" if _has("FW_VARS") else "[N/A]", "label": "FW_VARS override", "kind": "browse", "val": vm.get("fw_vars") or "(auto)", "hint": "Firmware vars template path"},
            {"key": "uboot_path", "group": "Boot", "badge": "[ENV]" if (_has("UBOOT_ARM64") or _has("UBOOT_ARM32")) else "[N/A]", "label": "U-Boot Binary", "kind": "browse", "val": vm.get("uboot_path") or "(auto)", "hint": "Path to u-boot.bin for ARM BIOS scripts"},
            # Dual-boot
            {"key": "disk2", "group": "DualBoot", "badge": "[ENV]" if _has("DISK2") else "[N/A]", "label": "DISK2", "kind": "browse", "exts": (".qcow2", ".raw"), "val": vm.get("disk2") or "(off)", "hint": "Second OS disk (Windows-dual only)"},
            {"key": "disk2_size", "group": "DualBoot", "badge": "[ENV]" if _has("DISK2_SIZE") else "[N/A]", "label": "DISK2_SIZE", "kind": "text", "val": str(vm.get("disk2_size", "50G")), "hint": "Size for DISK2 if created"},
            {"key": "usb_disk", "group": "DualBoot", "badge": "[ENV]" if _has("USB_DISK") else "[N/A]", "label": "USB_DISK", "kind": "browse", "exts": (".qcow2", ".raw"), "val": vm.get("usb_disk") or "(off)", "hint": "Virtual USB disk image"},
            {"key": "usb_size", "group": "DualBoot", "badge": "[ENV]" if _has("USB_SIZE") else "[N/A]", "label": "USB_SIZE", "kind": "text", "val": str(vm.get("usb_size", "16G")), "hint": "Size for USB_DISK if created"},
            {"key": "boot", "group": "DualBoot", "badge": "[ENV]" if _has("BOOT") else "[N/A]", "label": "BOOT disk (1 or 2)", "kind": "cycle", "choices": ["1", "2"], "val": str(vm.get("boot", "1")), "hint": "1 | 2"},
            # Display / Input
            {"key": "display_ui", "group": "Display", "badge": "[ENV]", "label": "DISPLAY_UI", "kind": "cycle", "choices": ["sdl", "gtk", "none"] if (not spec or spec.supports_display_none) else ["sdl", "gtk"], "val": vm.get("display_ui", "sdl"), "hint": "sdl | gtk | none (serial where supported)"},
            {"key": "gpu3d", "group": "Display", "badge": "[ENV]" if _has("GPU3D") else "[N/A]", "label": "GPU3D (OpenGL virgl)", "kind": "toggle", "val": "ON" if vm.get("gpu3d") else "OFF", "hint": "Space/Enter toggle"},
            {"key": "venus", "group": "Display", "badge": "[ENV]" if _has("VENUS") else "[N/A]", "label": "VENUS (Vulkan)", "kind": "toggle", "val": "ON" if vm.get("venus") else "OFF", "hint": "Requires GPU3D=true"},
            {"key": "gpu_mem", "group": "Display", "badge": "[ENV]" if _has("GPU_MEM") else "[N/A]", "label": "GPU_MEM (blob window)", "kind": "text", "val": str(vm.get("gpu_mem", "1G")), "hint": "e.g. 512M, 1G, 2G"},
            {"key": "res_x", "group": "Display", "badge": "[ENV]" if _has("RES_X") else "[N/A]", "label": "RES_X", "kind": "text", "val": str(vm.get("res_x", 1920)), "hint": "Width in pixels (e.g. 1920)"},
            {"key": "res_y", "group": "Display", "badge": "[ENV]" if _has("RES_Y") else "[N/A]", "label": "RES_Y", "kind": "text", "val": str(vm.get("res_y", 1080)), "hint": "Height in pixels (e.g. 1080)"},
            {"key": "fullscreen", "group": "Display", "badge": "[ENV]", "label": "FULLSCREEN", "kind": "toggle", "val": "ON" if vm.get("fullscreen") else "OFF", "hint": "Start fullscreen"},
            {"key": "mouse", "group": "Input", "badge": "[ENV]", "label": "MOUSE mode", "kind": "cycle", "choices": ["tablet", "mouse"], "val": vm.get("mouse", "tablet"), "hint": "tablet (desktop) | mouse (FPS games)"},
            {"key": "show_cursor", "group": "Input", "badge": "[ENV]", "label": "SHOW_CURSOR (GTK)", "kind": "toggle", "val": "ON" if vm.get("show_cursor", True) else "OFF", "hint": "Keep cursor visible with GTK + MOUSE=mouse"},
            {"key": "xwayland", "group": "Input", "badge": "[ENV]", "label": "XWAYLAND (SDL mouse)", "kind": "toggle", "val": "ON" if vm.get("xwayland") else "OFF", "hint": "Force XWayland for SDL relative mouse"},
            {"key": "warp_fix", "group": "Input", "badge": "[ENV]", "label": "WARP_FIX (needs gcc)", "kind": "toggle", "val": "ON" if vm.get("warp_fix", True) else "OFF", "hint": "Build LD_PRELOAD pointer warp fix"},
            # Devices & Network
            {"key": "virtio", "group": "Devices", "badge": "[ENV]", "label": "VIRTIO", "kind": "toggle", "val": "ON" if vm.get("virtio", True) else "OFF", "hint": "OFF = SATA/e1000e/USB (no drivers needed)"},
            {"key": "audio", "group": "Devices", "badge": "[ENV]", "label": "AUDIO backend", "kind": "cycle", "choices": ["pipewire", "pa", "none"], "val": vm.get("audio", "pipewire"), "hint": "pipewire | pa | none"},
            {"key": "sound", "group": "Devices", "badge": "[ENV]" if _has("SOUND") else "[N/A]", "label": "SOUND card (x86 BIOS)", "kind": "cycle", "choices": ["hda", "ac97"], "val": vm.get("sound", "hda"), "hint": "hda | ac97 (use ac97 for Windows XP)"},
            {"key": "net", "group": "Network", "badge": "[ENV]", "label": "NET enabled", "kind": "toggle", "val": "ON" if vm.get("net", True) else "OFF", "hint": "OFF = completely disconnected"},
            {"key": "ssh_port", "group": "Network", "badge": "[ENV]" if _has("SSH_PORT") else "[N/A]", "label": "SSH_PORT (localhost)", "kind": "text", "val": vm.get("ssh_port") or "(off)", "hint": "Host port -> guest :22 (empty=off)"},
            {"key": "rdp_port", "group": "Network", "badge": "[ENV]" if _has("RDP_PORT") else "[N/A]", "label": "RDP_PORT (localhost)", "kind": "text", "val": vm.get("rdp_port") or "(off)", "hint": "Host port -> guest :3389 (empty=off)"},
            # Security & Isolation
            {"key": "secboot", "group": "Security", "badge": "[SEC]", "label": "Secure Boot NVRAM", "kind": "toggle", "val": "ON" if vm.get("secboot") else "OFF", "hint": "Uses _secboot.fd suffix (full Secure Boot needs Win11 script)"},
            {"key": "tpm", "group": "Security", "badge": "[SEC]", "label": "TPM 2.0 (swtpm)", "kind": "toggle", "val": "ON" if vm.get("tpm") else "OFF", "hint": "Mapped to TPM= on Win ARM64; always on for Win11 SecBoot"},
            {"key": "sandbox", "group": "Security", "badge": "[SEC]", "label": "QEMU Seccomp Sandbox", "kind": "cycle", "choices": ["off", "on", "strict"], "val": vm.get("sandbox", "off"), "hint": "off | on (safe) | strict (may hang GPU3D/Venus/PipeWire!)"},
            {"key": "temporary", "group": "Security", "badge": "[SEC]", "label": "Temporary Mode (-snapshot)", "kind": "toggle", "val": "ON" if vm.get("temporary") else "OFF", "hint": "Discard all disk changes on shutdown"},
            {"key": "no_shutdown", "group": "Security", "badge": "[SEC]", "label": "No-Shutdown (-no-shutdown)", "kind": "toggle", "val": "ON" if vm.get("no_shutdown") else "OFF", "hint": "Keep QEMU paused instead of exiting on guest poweroff"},
            {"key": "start_paused", "group": "Security", "badge": "[SEC]", "label": "Start Paused (-S)", "kind": "toggle", "val": "ON" if vm.get("start_paused") else "OFF", "hint": "Start frozen until resumed via QMP"},
            {"key": "net_restrict", "group": "Security", "badge": "[SEC]", "label": "Net Isolation Reminder", "kind": "toggle", "val": "ON" if vm.get("net_restrict") else "OFF", "hint": "Warns if NET=true (use NET=false for full offline)"},
            # Customisation
            {"key": "extra_flags", "group": "Custom", "badge": "[QEM]", "label": "Extra QEMU Flags", "kind": "text", "val": vm.get("extra_flags") or "(none)", "hint": "Passed via script \"$@\" (shell-quoted)"},
            {"key": "__extra_env__", "group": "Custom", "badge": "[QEM]", "label": "Extra Env Vars", "kind": "action", "val": f"{len(vm.get('extra_env') or {})} var(s) [Enter]", "hint": "Arbitrary KEY=VALUE env vars for script"},
        ]

    def render_edit(self, rows: int, cols: int) -> None:
        vm = self.edit_vm
        if not vm:
            return
        fields = self._build_edit_fields(vm)
        self.edit_idx = max(0, min(self.edit_idx, len(fields) - 1))
        hdr = f" {'Create VM' if self.edit_is_new else 'Edit VM'}: {vm['name']}  |  s Save  |  P Apply Preset  |  Esc Cancel "
        fill_line(self.stdscr, 0, hdr, self.themes.attr("title", curses.A_BOLD))
        sub = " ↑/↓ Field   Enter Edit/Browse   ←/→/Space Cycle/Toggle   p Type Path   s Save   Esc Cancel "
        fill_line(self.stdscr, 1, sub, self.themes.attr("header", curses.A_BOLD))

        max_vis = max(4, rows - 5)
        if self.edit_idx < self.edit_scroll:
            self.edit_scroll = self.edit_idx
        if self.edit_idx >= self.edit_scroll + max_vis:
            self.edit_scroll = self.edit_idx - max_vis + 1

        for i in range(max_vis):
            fi = self.edit_scroll + i
            if fi >= len(fields):
                break
            f = fields[fi]
            r = 2 + i
            is_sel = fi == self.edit_idx
            badge = f["badge"]
            line = f" {self.g_ptr if is_sel else ' '} {badge} {f['group']:8s} {f['label']:26s} {f['val']}"
            if is_sel:
                fill_line(self.stdscr, r, line, self.themes.attr("sel", curses.A_BOLD))
            else:
                b_slot = "muted" if badge == "[N/A]" else ("accent" if badge == "[SEC]" else ("bright" if badge == "[QEM]" else "ok"))
                safe_addstr(self.stdscr, r, 3, badge, self.themes.attr(b_slot))
                safe_addstr(self.stdscr, r, 9, f"{f['group']:8s}", self.themes.attr("header"))
                safe_addstr(self.stdscr, r, 18, f"{f['label']:26s}", self.themes.attr("muted" if badge == "[N/A]" else "text"))
                safe_addstr(self.stdscr, r, 45, str(f["val"])[:max(4, cols - 46)], self.themes.attr("bright"))

        warns = collect_warnings(vm, self.store.vms, self.cfg)
        tip = fields[self.edit_idx]["hint"]
        if warns:
            fill_line(self.stdscr, rows - 3, f" ! {warns[0]}" + (f" (+{len(warns) - 1} more)" if len(warns) > 1 else ""), self.themes.attr("warn"))
        else:
            fill_line(self.stdscr, rows - 3, f" {self.status_msg}", self.themes.attr("ok"))
        fill_line(self.stdscr, rows - 2, f" Tip: {tip}", self.themes.attr("muted"))
        fill_line(self.stdscr, rows - 1, " ↑/↓ Field  Enter Edit  p Type Path  ←/→/Space Toggle  P Preset  s Save  Esc Cancel ", self.themes.attr("keybar"))

    def _disk_entries(self, vm: dict[str, Any]) -> list[tuple[str, str, int]]:
        """Return list of (role, path, extra_index_or_-1)."""
        items: list[tuple[str, str, int]] = [("DISK (primary)", str(vm.get("disk") or ""), -1)]
        for i, ep in enumerate(vm.get("extra_disks") or []):
            items.append((f"EXTRA_DISK #{i + 1}", str(ep), i))
        if vm.get("disk2"):
            items.append(("DISK2 (dual)", str(vm["disk2"]), -2))
        if vm.get("usb_disk"):
            items.append(("USB_DISK", str(vm["usb_disk"]), -3))
        return items

    def render_disks(self, rows: int, cols: int) -> None:
        vm = self.disk_target_vm
        if not vm:
            return
        entries = self._disk_entries(vm)
        self.disk_idx = max(0, min(self.disk_idx, max(0, len(entries) - 1)))
        fill_line(self.stdscr, 0, f" Virtual Disk Manager — {vm['name']} ", self.themes.attr("title", curses.A_BOLD))
        safe_addstr(self.stdscr, 1, 2, "Role              Info                       Path", self.themes.attr("header", curses.A_BOLD))
        for i, (role, path_s, _ei) in enumerate(entries):
            if 3 + i >= rows - 4:
                break
            info = _fmt_size_short(path_s) if path_s else "(empty)"
            is_sel = i == self.disk_idx
            line = f" {self.g_ptr if is_sel else ' '} {role:16s}  {info:25s}  {path_s}"[:cols - 1].ljust(cols - 1)
            safe_addstr(self.stdscr, 3 + i, 0, line, self.themes.attr("sel", curses.A_BOLD) if is_sel else self.themes.attr("text"))

        fill_line(self.stdscr, rows - 3, f" {self.status_msg}", self.themes.attr(self.status_level))
        fill_line(self.stdscr, rows - 2, " Note: Detach extra disks while installing an OS so you don't pick the wrong one.", self.themes.attr("muted"))
        fill_line(self.stdscr, rows - 1, f" {self.g_nav} Sel  a Create  i Attach  d Detach  r Resize  o Info  Esc Back ", self.themes.attr("keybar"))

    def render_extra_env(self, rows: int, cols: int) -> None:
        vm = self.edit_vm
        if not vm:
            return
        env = vm.get("extra_env") or {}
        self.env_keys = sorted(env.keys())
        fill_line(self.stdscr, 0, f" Extra Environment Variables — {vm['name']} ", self.themes.attr("title", curses.A_BOLD))
        if not self.env_keys:
            safe_addstr(self.stdscr, 3, 2, "(none — press 'a' to add KEY=VALUE, e.g. SDL_VIDEODRIVER=x11)", self.themes.attr("muted"))
        else:
            self.env_idx = max(0, min(self.env_idx, len(self.env_keys) - 1))
            for i, k in enumerate(self.env_keys):
                if 2 + i >= rows - 3:
                    break
                is_sel = i == self.env_idx
                line = f" {self.g_ptr if is_sel else ' '} {k} = {env[k]}"[:cols - 1].ljust(cols - 1)
                safe_addstr(self.stdscr, 2 + i, 0, line, self.themes.attr("sel", curses.A_BOLD) if is_sel else self.themes.attr("text"))
        fill_line(self.stdscr, rows - 2, f" {self.status_msg}", self.themes.attr(self.status_level))
        fill_line(self.stdscr, rows - 1, f" {self.g_nav} Sel   a Add   Enter Edit   d Delete   Esc Back ", self.themes.attr("keybar"))

    def render_file_browser(self, rows: int, cols: int) -> None:
        flt = f"filter={','.join(self.fb_exts)}" if (self.fb_exts and self.fb_use_filter) else "all files"
        fill_line(self.stdscr, 0, f" {self.fb_title}  |  {self.fb_dir}  [{flt}] ", self.themes.attr("title", curses.A_BOLD))
        max_vis = max(2, rows - 4)
        self.fb_idx = max(0, min(self.fb_idx, max(0, len(self.fb_entries) - 1)))
        if self.fb_idx < self.fb_scroll:
            self.fb_scroll = self.fb_idx
        if self.fb_idx >= self.fb_scroll + max_vis:
            self.fb_scroll = self.fb_idx - max_vis + 1

        if not self.fb_entries:
            safe_addstr(self.stdscr, 2, 2, "(empty directory)", self.themes.attr("muted"))
        else:
            for i in range(min(max_vis, len(self.fb_entries) - self.fb_scroll)):
                idx = self.fb_scroll + i
                label, path_obj, is_dir = self.fb_entries[idx]
                size_s = ""
                if not is_dir:
                    try:
                        size_s = format_bytes(path_obj.stat().st_size)
                    except OSError:
                        size_s = "?"
                is_sel = idx == self.fb_idx
                line = f" {self.g_ptr if is_sel else ' '} {label:<50s} {size_s:>8s}"[:cols - 1].ljust(cols - 1)
                slot = "sel" if is_sel else ("accent" if is_dir else "text")
                safe_addstr(self.stdscr, 1 + i, 0, line, self.themes.attr(slot, curses.A_BOLD if is_sel else 0))

        fill_line(self.stdscr, rows - 2, f" {self.status_msg}", self.themes.attr("status"))
        extra = "  s Use dir" if self.fb_allow_dir else ""
        fill_line(self.stdscr, rows - 1, f" {self.g_nav} Move  Enter Open/Pick  Bksp Up  f Filter  h Hidden  g Jump Path{extra}  Esc Cancel ", self.themes.attr("keybar"))

    # ---- Actions ----

    def open_preview(self, vm: dict[str, Any]) -> None:
        ok, cmd_out, invocation = dry_run_command(vm, self.cfg)
        self.viewer_title = f"Command Preview (DRY_RUN=true) — {vm['name']}"
        self.viewer_lines = [
            f"VM: {vm['name']}  ({'OK' if ok else 'DRY_RUN ERROR'})",
            "=" * 64,
            "# Script invocation (env vars + script + trailing QEMU args):",
            *invocation.splitlines(),
            "",
            "# Expanded QEMU command from script (DRY_RUN=true):",
            *(cmd_out.splitlines() if cmd_out else ["(no output)"]),
        ]
        self.viewer_scroll = 0
        self.viewer_kind = "preview"
        self.mode = "viewer"

    def open_logs(self, vm: dict[str, Any]) -> None:
        lp = log_file_path(vm["id"], self.cfg)
        self.viewer_title = f"Logs — {vm['name']} ({lp})"
        self.viewer_lines = read_log_tail(vm["id"], self.cfg, lines=500).splitlines()
        self.viewer_scroll = max(0, len(self.viewer_lines) - 10)
        self.viewer_kind = "logs"
        self.mode = "viewer"

    def open_export(self, vm: dict[str, Any]) -> None:
        text = export_vm_to_json(vm)
        self.export_vm_obj = vm
        self.viewer_title = f"Export JSON — {vm['name']}"
        self.viewer_lines = text.splitlines()
        self.viewer_scroll = 0
        self.viewer_kind = "export"
        self.set_status("Press 's' to save JSON to a file.", "status")
        self.mode = "viewer"

    def open_config_info(self) -> None:
        lines = [
            f"Config file : {self.cfg.path}",
            f"VM store    : {self.store.path}",
            f"Scripts dir : {self.cfg.scripts_dir}",
            f"VM dir      : {self.cfg.vm_dir}",
            f"ISO dir     : {self.cfg.iso_dir}",
            f"OVMF dir    : {self.cfg.ovmf_dir}",
            f"SecBoot dir : {self.cfg.ovmf_secboot_dir}",
            f"Log dir     : {self.cfg.log_dir}",
            f"Run dir     : {self.cfg.run_dir}",
            f"Theme       : {self.themes.current_name}",
            f"Presets     : {', '.join(self.cfg.presets.keys())}",
            "",
            "Active Keybindings (customize [keybindings] in config.toml):",
            "-" * 60,
        ]
        for action, key in self.cfg.keybindings.items():
            lines.append(f"  {action:18s} = {key}")
        self.viewer_title = "Configuration, Presets & Keybindings"
        self.viewer_lines = lines
        self.viewer_scroll = 0
        self.viewer_kind = "info"
        self.mode = "viewer"

    def open_editor(self, vm: dict[str, Any], is_new: bool) -> None:
        self.edit_vm = copy.deepcopy(vm)
        self.edit_is_new = is_new
        self.edit_idx = 0
        self.edit_scroll = 0
        self.mode = "edit"
        self.set_status("Edit any field; press 's' to save or Esc to cancel.", "status")

    def open_disks(self, vm: dict[str, Any], parent_mode: str) -> None:
        self.disk_target_vm = vm
        self.disk_parent_mode = parent_mode
        self.disk_idx = 0
        self.mode = "disks"

    def start_wizard(self) -> None:
        self.wiz_step = 0
        self.wiz_cursor = 0
        self.wiz_os = "AnyOS"
        self.wiz_arch = "x64"
        self.wiz_fw = "uefi"
        self.mode = "wizard"
        self.set_status("Choose guest OS, architecture, firmware, script, and starting preset.", "status")

    def _apply_edit_text(self, key: str, raw: str) -> str | None:
        vm = self.edit_vm
        if not vm:
            return None
        s = raw.strip()
        if key == "name":
            if not s:
                return "VM name cannot be empty."
            clean = sanitize_name(s)
            if clean.lower() in {n.lower() for n in self.store.names(exclude_id=vm["id"])}:
                return f"VM name '{clean}' already exists."
            vm["name"] = clean
        elif key == "description":
            vm["description"] = s
        elif key == "tags":
            vm["tags"] = [t.strip() for t in s.split(",") if t.strip()]
        elif key == "uuid":
            if s.lower() == "new" or not s:
                vm["uuid"] = generate_uuid()
            else:
                vm["uuid"] = s
        elif key == "cpus":
            ok, val = parse_positive_int(s, "CPUs", 1, 256)
            if not ok:
                return str(val)
            vm["cpus"] = int(val)
        elif key == "ram":
            ok, val = normalize_qemu_ram(s)
            if not ok:
                return val
            vm["ram"] = val
        elif key in ("disk_size", "extra_disk_size", "disk2_size", "usb_size", "gpu_mem"):
            ok, val = normalize_qemu_disk_size(s)
            if not ok:
                return val
            vm[key] = val
        elif key == "res_x":
            ok, val = parse_positive_int(s, "RES_X", 320, 16384)
            if not ok:
                return str(val)
            vm["res_x"] = int(val)
        elif key == "res_y":
            ok, val = parse_positive_int(s, "RES_Y", 200, 16384)
            if not ok:
                return str(val)
            vm["res_y"] = int(val)
        elif key in ("ssh_port", "rdp_port"):
            ok, val = parse_port(s, key.upper())
            if not ok:
                return val
            vm[key] = val
        elif key in ("disk", "iso", "virtio_iso", "vars", "ovmf_dir", "fw_code", "fw_vars", "uboot_path", "disk2", "usb_disk", "custom_script", "extra_flags"):
            vm[key] = s
        return None

    # ---- Input Handlers ----

    def handle_key(self, ch: int) -> bool:
        if self.mode == "input_prompt":
            return self._key_input_prompt(ch)
        if self.mode == "search":
            return self._key_search(ch)
        if self.mode == "viewer":
            return self._key_viewer(ch)
        if self.mode == "wizard":
            return self._key_wizard(ch)
        if self.mode == "preset_pick":
            return self._key_preset_pick(ch)
        if self.mode == "edit":
            return self._key_edit(ch)
        if self.mode == "disks":
            return self._key_disks(ch)
        if self.mode == "confirm_shrink":
            return self._key_confirm_shrink(ch)
        if self.mode == "extra_env":
            return self._key_extra_env(ch)
        if self.mode == "file_browser":
            return self._key_file_browser(ch)
        if self.mode == "confirm_delete":
            return self._key_confirm_delete(ch)
        if self.mode == "confirm_delete_files":
            return self._key_confirm_delete_files(ch)
        if self.mode == "nvram":
            return self._key_nvram(ch)
        return self._key_list(ch)

    def _key_input_prompt(self, ch: int) -> bool:
        if ch == 27:
            self.mode = self.input_return_mode
            self.input_err = ""
            return True
        if ch in (10, 13, curses.KEY_ENTER):
            if self.input_callback:
                prev_cb = self.input_callback
                prev_ret = self.input_return_mode
                err = prev_cb(self.input_buf)
                if err:
                    self.input_err = err
                    return True
                # If the callback transitioned to another mode or chained a new prompt, keep it
                if self.mode != "input_prompt" or self.input_callback is not prev_cb:
                    self.input_err = ""
                    return True
                self.input_err = ""
                self.mode = prev_ret
                return True
            self.input_err = ""
            self.mode = self.input_return_mode
            return True
        if ch in (8, 127, curses.KEY_BACKSPACE):
            self.input_buf = self.input_buf[:-1]
            self.input_err = ""
        elif ch == 21:  # Ctrl+U
            self.input_buf = ""
            self.input_err = ""
        elif 32 <= ch <= 126:
            self.input_buf += chr(ch)
            self.input_err = ""
        return True

    def _key_search(self, ch: int) -> bool:
        if ch == 27:
            self.search_query = ""
            self.selected_idx = 0
            self.mode = "list"
            self.set_status("Filter cleared.", "status")
        elif ch in (10, 13, curses.KEY_ENTER):
            self.mode = "list"
            self.selected_idx = 0
            self.set_status(f"Filtered by '{self.search_query}'." if self.search_query else "Filter cleared.", "status")
        elif ch in (8, 127, curses.KEY_BACKSPACE):
            self.search_query = self.search_query[:-1]
            self.selected_idx = 0
        elif 32 <= ch <= 126:
            self.search_query += chr(ch)
            self.selected_idx = 0
        return True

    def _key_viewer(self, ch: int) -> bool:
        if ch in (27, ord("q"), ord("Q")):
            self.mode = "disks" if self.viewer_kind == "disk_info" else "list"
        elif ch == curses.KEY_UP or self.is_action(ch, "up"):
            self.viewer_scroll -= 1
        elif ch == curses.KEY_DOWN or self.is_action(ch, "down"):
            self.viewer_scroll += 1
        elif ch == curses.KEY_PPAGE or self.is_action(ch, "page_up"):
            self.viewer_scroll -= 15
        elif ch == curses.KEY_NPAGE or self.is_action(ch, "page_down"):
            self.viewer_scroll += 15
        elif self.viewer_kind == "logs" and ch == ord("r"):
            vm = self.selected_vm()
            if vm:
                self.open_logs(vm)
        elif self.viewer_kind == "logs" and ch == ord("c"):
            vm = self.selected_vm()
            if vm and clear_log(vm["id"], self.cfg):
                self.open_logs(vm)
                self.set_status(f"Cleared log for '{vm['name']}'.", "ok")
        elif self.viewer_kind == "export" and ch in (ord("s"), ord("S")) and self.export_vm_obj:
            default_out = str(Path(self.cfg.vm_dir) / f"{self.export_vm_obj['name']}.vm.json")
            vm_to_exp = self.export_vm_obj

            def _save_exp(path_s: str) -> str | None:
                ok, res = export_vm_to_file(vm_to_exp, path_s)
                if not ok:
                    return res
                self.set_status(f"Exported to {res}", "ok")
                return None

            self.prompt_input("Save JSON path", default_out, "Path for exported VM JSON file", "viewer", _save_exp)
        return True

    def _key_wizard(self, ch: int) -> bool:
        _title, opts = self._wizard_options()
        if ch == 27:
            self.mode = "list"
            self.set_status("Create wizard canceled.", "status")
        elif ch in (8, 127, curses.KEY_BACKSPACE):
            if self.wiz_step > 0:
                self.wiz_step -= 1
                self.wiz_cursor = 0
        elif ch == curses.KEY_UP or self.is_action(ch, "up"):
            if opts:
                self.wiz_cursor = (self.wiz_cursor - 1) % len(opts)
        elif ch == curses.KEY_DOWN or self.is_action(ch, "down"):
            if opts:
                self.wiz_cursor = (self.wiz_cursor + 1) % len(opts)
        elif ch in (10, 13, curses.KEY_ENTER) and opts:
            choice = opts[self.wiz_cursor][0]
            if self.wiz_step == 0:
                self.wiz_os = choice
                self.wiz_step = 1
                self.wiz_cursor = 0
            elif self.wiz_step == 1:
                self.wiz_arch = choice
                self.wiz_step = 2
                self.wiz_cursor = 0
            elif self.wiz_step == 2:
                self.wiz_fw = choice
                matches = find_matching_scripts(self.wiz_os, self.wiz_arch, self.wiz_fw)
                if len(matches) == 1:
                    self.wiz_script_id = matches[0].id
                    self.wiz_step = 4
                else:
                    self.wiz_step = 3
                self.wiz_cursor = 0
            elif self.wiz_step == 3:
                self.wiz_script_id = choice
                self.wiz_step = 4
                self.wiz_cursor = 0
            elif self.wiz_step == 4:
                preset = None if choice == "__defaults__" else choice
                name = make_unique_name(f"{self.wiz_os.lower()}-{self.wiz_arch}", self.store.names())
                vm = build_default_vm(name, self.wiz_script_id, self.cfg, preset_id=preset)
                self.open_editor(vm, is_new=True)
                self.set_status("Customize any field (ISO, disk, security, extra flags), then press 's' to save.", "ok")
        return True

    def _key_preset_pick(self, ch: int) -> bool:
        items = list(self.cfg.presets.items())
        if ch == 27:
            self.mode = "edit" if self.preset_target_mode == "apply_edit" else "list"
        elif ch == curses.KEY_UP or self.is_action(ch, "up"):
            if items:
                self.preset_idx = (self.preset_idx - 1) % len(items)
        elif ch == curses.KEY_DOWN or self.is_action(ch, "down"):
            if items:
                self.preset_idx = (self.preset_idx + 1) % len(items)
        elif ch in (10, 13, curses.KEY_ENTER) and items:
            pid, pdata = items[self.preset_idx]
            if self.preset_target_mode == "apply_edit" and self.edit_vm:
                spec = get_script_spec(str(self.edit_vm.get("script_id") or ""))
                apply_preset(self.edit_vm, pdata, spec)
                self.mode = "edit"
                self.set_status(f"Applied preset '{pdata.get('label', pid)}'. Every field stays editable.", "ok")
        return True

    def _key_edit(self, ch: int) -> bool:
        vm = self.edit_vm
        if not vm:
            self.mode = "list"
            return True
        fields = self._build_edit_fields(vm)
        cur = fields[self.edit_idx]
        key = cur["key"]

        if ch == 27:
            self.mode = "list"
            self.edit_vm = None
            self.set_status("Edit canceled.", "status")
            return True
        if ch == ord("s") or ch == ord("S"):
            if self.edit_is_new:
                name = make_unique_name(vm["name"], self.store.names())
                vm["name"] = name
                self.store.add(normalize_vm(vm, self.cfg))
                self.set_status(f"Created VM '{name}'.", "ok")
            else:
                self.store.update(normalize_vm(vm, self.cfg))
                self.set_status(f"Saved VM '{vm['name']}'.", "ok")
            self.edit_vm = None
            self.mode = "list"
            self.refresh_states()
            self._restore_selection()
            return True
        if ch == ord("P"):
            self.preset_target_mode = "apply_edit"
            self.preset_idx = 0
            self.mode = "preset_pick"
            return True
        if ch == curses.KEY_UP or self.is_action(ch, "up"):
            self.edit_idx = (self.edit_idx - 1) % len(fields)
        elif ch == curses.KEY_DOWN or self.is_action(ch, "down"):
            self.edit_idx = (self.edit_idx + 1) % len(fields)
        elif ch in (curses.KEY_LEFT, curses.KEY_RIGHT, 32):
            step = -1 if ch == curses.KEY_LEFT else 1
            if cur["kind"] == "toggle":
                vm[key] = not bool(vm.get(key))
                if key == "secboot" and vm.get("vars"):
                    if vm["secboot"]:
                        vm["vars"] = ensure_secboot_suffix(str(vm["vars"]))
            elif cur["kind"] == "cycle":
                vm[key] = cycle_list(cur["choices"], vm.get(key), step)
            elif cur["kind"] == "browse" and ch in (curses.KEY_LEFT, curses.KEY_RIGHT):
                vm[key] = ""
                self.set_status(f"Cleared {cur['label']}.", "status")
        elif ch == ord("p") and cur["kind"] in ("browse", "text"):
            init_val = str(vm.get(key) or "")
            self.prompt_input(cur["label"], init_val, cur["hint"], "edit", lambda v: self._apply_edit_text(key, v))
        elif ch in (10, 13, curses.KEY_ENTER):
            if cur["kind"] == "action":
                if key == "__disks__":
                    self.open_disks(vm, parent_mode="edit")
                elif key == "__extra_env__":
                    self.env_idx = 0
                    self.mode = "extra_env"
            elif cur["kind"] == "toggle":
                vm[key] = not bool(vm.get(key))
                if key == "secboot" and vm.get("vars") and vm["secboot"]:
                    vm["vars"] = ensure_secboot_suffix(str(vm["vars"]))
            elif cur["kind"] == "cycle":
                vm[key] = cycle_list(cur["choices"], vm.get(key), 1)
            elif cur["kind"] == "browse":
                fallback = self.cfg.iso_dir if key in ("iso", "virtio_iso") else (
                    self.cfg.scripts_dir if key == "custom_script" else self.cfg.vm_dir
                )

                def _picked(path_s: str, _k=key) -> None:
                    vm[_k] = ensure_secboot_suffix(path_s) if (_k == "vars" and vm.get("secboot")) else path_s
                    self.set_status(f"Set {_k} = {vm[_k]}", "ok")

                self.open_file_browser(
                    f"Select {cur['label']}",
                    str(vm.get(key) or ""),
                    fallback,
                    "edit",
                    _picked,
                    extensions=cur.get("exts"),
                )
            elif cur["kind"] == "text":
                init_val = ", ".join(vm.get("tags") or []) if key == "tags" else str(vm.get(key) or "")
                self.prompt_input(cur["label"], init_val, cur["hint"], "edit", lambda v: self._apply_edit_text(key, v))
        return True

    def _key_disks(self, ch: int) -> bool:
        vm = self.disk_target_vm
        if not vm:
            self.mode = self.disk_parent_mode
            return True
        entries = self._disk_entries(vm)
        if ch in (27, ord("q")):
            if self.disk_parent_mode == "list":
                self.store.update(vm)
                self.refresh_states()
            self.mode = self.disk_parent_mode
            return True
        if ch == curses.KEY_UP or self.is_action(ch, "up"):
            if entries:
                self.disk_idx = (self.disk_idx - 1) % len(entries)
        elif ch == curses.KEY_DOWN or self.is_action(ch, "down"):
            if entries:
                self.disk_idx = (self.disk_idx + 1) % len(entries)
        elif ch == ord("a"):
            default_path = str(Path(self.cfg.vm_dir) / f"{vm['name']}-data{len(vm.get('extra_disks') or []) + 1}.{vm.get('disk_format', 'qcow2')}")

            def _create_path(path_s: str) -> str | None:
                if not path_s.strip():
                    return "Path cannot be empty."

                def _create_sz(sz_s: str) -> str | None:
                    ok, msg = create_disk(path_s, sz_s, fmt=disk_format_from_path(path_s))
                    if not ok:
                        return msg
                    vm.setdefault("extra_disks", []).append(msg)
                    if self.disk_parent_mode == "list":
                        self.store.update(vm)
                    self.set_status(f"Created and attached {msg}", "ok")
                    return None

                self.prompt_input("Disk size", str(vm.get("extra_disk_size", "32G")), "e.g. 16G, 64G, 1T", "disks", _create_sz)
                return None

            self.prompt_input("New disk path", default_path, "Full path ending in .qcow2 or .raw", "disks", _create_path)
        elif ch == ord("i"):
            def _attach(path_s: str) -> None:
                extras = vm.setdefault("extra_disks", [])
                if path_s not in extras and path_s != vm.get("disk"):
                    extras.append(path_s)
                    if self.disk_parent_mode == "list":
                        self.store.update(vm)
                    self.set_status(f"Attached {path_s}", "ok")
                else:
                    self.set_status("Disk is already attached.", "warn")

            self.open_file_browser("Attach Existing Disk", "", self.cfg.vm_dir, "disks", _attach, extensions=(".qcow2", ".raw"))
        elif ch == ord("d") and entries:
            _role, path_s, ei = entries[self.disk_idx]
            if ei >= 0:
                vm["extra_disks"].pop(ei)
                if self.disk_parent_mode == "list":
                    self.store.update(vm)
                self.set_status(f"Detached {path_s} (file kept on disk).", "ok")
            else:
                self.set_status("Primary/special disk cannot be detached here; edit its path instead.", "warn")
        elif ch == ord("r") and entries:
            _role, path_s, _ei = entries[self.disk_idx]
            if not path_s or not os.path.exists(expand_path(path_s)):
                self.set_status("Disk file does not exist yet.", "warn")
                return True

            def _do_resize(sz_s: str) -> str | None:
                is_shrink, cur_b, target_b, err = check_resize_is_shrink(path_s, sz_s)
                if err:
                    return err
                if is_shrink:
                    self.pending_shrink = (path_s, sz_s, cur_b, target_b)
                    self.mode = "confirm_shrink"
                    return None
                ok, msg = resize_disk(path_s, sz_s, allow_shrink=False)
                if not ok:
                    return msg
                self.set_status(msg, "ok")
                return None

            self.prompt_input("New disk size", str(vm.get("disk_size", "64G")), "Warning shown automatically if shrinking", "disks", _do_resize)
        elif ch == ord("o") and entries:
            _role, path_s, _ei = entries[self.disk_idx]
            ok, info = qemu_img_info(path_s)
            self.viewer_title = f"Disk Info — {path_s}"
            if ok and isinstance(info, dict):
                self.viewer_lines = [f"{k}: {v}" for k, v in info.items()]
            else:
                self.viewer_lines = [str(info)]
            self.viewer_scroll = 0
            self.viewer_kind = "disk_info"
            self.mode = "viewer"
        return True

    def _key_confirm_shrink(self, ch: int) -> bool:
        if ch in (ord("y"), ord("Y")) and self.pending_shrink:
            path_s, sz_s, _cb, _tb = self.pending_shrink
            ok, msg = resize_disk(path_s, sz_s, allow_shrink=True)
            self.set_status(msg, "ok" if ok else "err")
            self.pending_shrink = None
            self.mode = "disks"
        elif ch in (ord("n"), ord("N"), 27):
            self.pending_shrink = None
            self.set_status("Disk shrink canceled.", "status")
            self.mode = "disks"
        return True

    def _key_extra_env(self, ch: int) -> bool:
        vm = self.edit_vm
        if not vm:
            self.mode = "edit"
            return True
        env = vm.setdefault("extra_env", {})
        if ch in (27, ord("q")):
            self.mode = "edit"
            return True
        if ch == curses.KEY_UP or self.is_action(ch, "up"):
            if self.env_keys:
                self.env_idx = (self.env_idx - 1) % len(self.env_keys)
        elif ch == curses.KEY_DOWN or self.is_action(ch, "down"):
            if self.env_keys:
                self.env_idx = (self.env_idx + 1) % len(self.env_keys)
        elif ch == ord("a"):
            def _add_kv(raw: str) -> str | None:
                if "=" not in raw:
                    return "Use KEY=VALUE format (e.g. SDL_VIDEODRIVER=x11)."
                k, v = raw.split("=", 1)
                k = k.strip()
                if not k:
                    return "Key cannot be empty."
                env[k] = v.strip()
                self.set_status(f"Set {k}={env[k]}", "ok")
                return None

            self.prompt_input("Add env var", "", "KEY=VALUE", "extra_env", _add_kv)
        elif ch in (10, 13, curses.KEY_ENTER) and self.env_keys:
            k = self.env_keys[self.env_idx]

            def _edit_v(val: str, _k=k) -> str | None:
                env[_k] = val
                return None

            self.prompt_input(f"Value for {k}", env[k], "New value", "extra_env", _edit_v)
        elif ch == ord("d") and self.env_keys:
            k = self.env_keys[self.env_idx]
            env.pop(k, None)
            self.set_status(f"Removed env var {k}.", "ok")
        return True

    def _key_file_browser(self, ch: int) -> bool:
        if ch == 27:
            self.mode = self.fb_return_mode
            return True
        if ch in (8, 127, curses.KEY_BACKSPACE):
            if self.fb_dir.parent != self.fb_dir:
                self.fb_dir = self.fb_dir.parent
                self.fb_idx = 0
                self.fb_scroll = 0
                self._reload_fb()
        elif ch == ord("f"):
            self.fb_use_filter = not self.fb_use_filter
            self.fb_idx = 0
            self._reload_fb()
        elif ch == ord("h"):
            self.fb_show_hidden = not self.fb_show_hidden
            self.fb_idx = 0
            self._reload_fb()
        elif ch == ord("s") and self.fb_allow_dir:
            if self.fb_callback:
                self.fb_callback(str(self.fb_dir))
            self.mode = self.fb_return_mode
        elif ch == ord("g"):
            def _jump(p_s: str) -> str | None:
                p = Path(expand_path(p_s))
                if p.is_file() and self.fb_callback:
                    self.fb_callback(str(p))
                    self.mode = self.fb_return_mode
                    return None
                if not p.is_dir():
                    return f"Directory not found: {p}"
                self.fb_dir = p
                self.fb_idx = 0
                self.fb_scroll = 0
                self._reload_fb()
                return None

            self.prompt_input("Jump to path", str(self.fb_dir), "Directory or file path (~ supported)", "file_browser", _jump)
        elif ch == curses.KEY_UP or self.is_action(ch, "up"):
            if self.fb_entries:
                self.fb_idx = (self.fb_idx - 1) % len(self.fb_entries)
        elif ch == curses.KEY_DOWN or self.is_action(ch, "down"):
            if self.fb_entries:
                self.fb_idx = (self.fb_idx + 1) % len(self.fb_entries)
        elif ch == curses.KEY_PPAGE or self.is_action(ch, "page_up"):
            self.fb_idx = max(0, self.fb_idx - 12)
        elif ch == curses.KEY_NPAGE or self.is_action(ch, "page_down"):
            self.fb_idx = min(max(0, len(self.fb_entries) - 1), self.fb_idx + 12)
        elif ch in (10, 13, curses.KEY_ENTER) and self.fb_entries:
            _label, path_obj, is_dir = self.fb_entries[self.fb_idx]
            if is_dir:
                self.fb_dir = path_obj
                self.fb_idx = 0
                self.fb_scroll = 0
                self._reload_fb()
            else:
                if self.fb_callback:
                    self.fb_callback(str(path_obj))
                self.mode = self.fb_return_mode
        return True

    def _key_confirm_delete(self, ch: int) -> bool:
        if ch in (ord("y"), ord("Y")) and self.delete_target:
            target = self.delete_target
            files = collect_vm_files(target)
            self.store.remove(target["id"])
            self.refresh_states()
            self._restore_selection()
            if files:
                self.delete_files_list = files
                self.mode = "confirm_delete_files"
            else:
                self.set_status(f"Removed VM config '{target['name']}'.", "ok")
                self.delete_target = None
                self.mode = "list"
        elif ch in (ord("n"), ord("N"), 27):
            self.delete_target = None
            self.mode = "list"
            self.set_status("Delete canceled.", "status")
        return True

    def _key_confirm_delete_files(self, ch: int) -> bool:
        target = self.delete_target
        if ch in (ord("y"), ord("Y")) and self.delete_files_list:
            deleted, errs = delete_vm_files(self.delete_files_list)
            if errs:
                self.set_status(f"Deleted {len(deleted)} item(s); {len(errs)} error(s): {errs[0]}", "err")
            else:
                self.set_status(f"Deleted '{target['name'] if target else ''}' and {len(deleted)} file(s).", "ok")
        else:
            self.set_status(f"Removed VM config '{target['name'] if target else ''}' (disk files kept).", "ok")
        self.delete_target = None
        self.delete_files_list = []
        self.mode = "list"
        return True

    def _key_nvram(self, ch: int) -> bool:
        sel = self.selected_vm()
        if ch == 27 or not sel:
            self.mode = "list"
            return True
        if ch in (ord("s"), ord("S")):
            self.nvram_secboot = not self.nvram_secboot
        elif ch in (10, 13, curses.KEY_ENTER):
            vp = sel.get("vars") or str(Path(self.cfg.vm_dir) / f"OVMF_VARS_{sel['name']}.fd")
            ok, msg = create_nvram(vp, sel, self.cfg, secboot=self.nvram_secboot, overwrite=False)
            if ok:
                sel["vars"] = msg
                if self.nvram_secboot:
                    sel["secboot"] = True
                self.store.update(sel)
                self.refresh_states()
                self.set_status(f"Created NVRAM: {msg}", "ok")
            else:
                self.set_status(msg, "err")
            self.mode = "list"
        return True

    def _key_list(self, ch: int) -> bool:
        vms = self.visible_vms()
        sel = self.selected_vm()

        if self.is_action(ch, "quit"):
            return False
        if ch == curses.KEY_UP or self.is_action(ch, "up"):
            if vms:
                self.selected_idx = (self.selected_idx - 1) % len(vms)
                self.store.selected_id = vms[self.selected_idx]["id"]
            return True
        if ch == curses.KEY_DOWN or self.is_action(ch, "down"):
            if vms:
                self.selected_idx = (self.selected_idx + 1) % len(vms)
                self.store.selected_id = vms[self.selected_idx]["id"]
            return True
        if self.is_action(ch, "new_vm"):
            self.start_wizard()
            return True
        if self.is_action(ch, "search"):
            self.mode = "search"
            return True
        if self.is_action(ch, "import_vm"):
            def _imp(path_s: str) -> None:
                ok, res, _ren, notes = import_vm_from_file(path_s, self.store.names(), self.cfg)
                if not ok:
                    self.set_status(str(res), "err")
                else:
                    self.store.add(res)  # type: ignore[arg-type]
                    self.refresh_states()
                    self._restore_selection()
                    note_s = f" ({notes[0]})" if notes else ""
                    self.set_status(f"Imported '{res['name']}'{note_s}.", "ok")  # type: ignore[index]

            self.open_file_browser("Import VM JSON", "", self.cfg.vm_dir, "list", _imp, extensions=(".json",))
            return True
        if self.is_action(ch, "preset_1") or self.is_action(ch, "preset_2") or self.is_action(ch, "preset_3"):
            preset_keys = list(self.cfg.presets.keys())
            pidx = 0 if self.is_action(ch, "preset_1") else (1 if self.is_action(ch, "preset_2") else 2)
            if pidx < len(preset_keys):
                pid = preset_keys[pidx]
                name = make_unique_name(f"linux-{pid}", self.store.names())
                vm = build_default_vm(name, "anyos-x64-uefi", self.cfg, preset_id=pid)
                self.open_editor(vm, is_new=True)
                self.set_status(f"Pre-filled from preset '{pid}'. Edit any field and press 's' to save.", "ok")
            return True
        if self.is_action(ch, "refresh"):
            self.refresh_states()
            self.set_status("Refreshed VM states and warnings.", "status")
            return True
        if self.is_action(ch, "theme_cycle"):
            nxt = self.themes.cycle()
            self.set_status(f"Theme: '{nxt}' (set ui.theme in config.toml to persist).", "ok")
            return True
        if self.is_action(ch, "config_info"):
            self.open_config_info()
            return True

        if not sel:
            self.set_status("No VM selected. Press 'n' to create one.", "warn")
            return True

        st = self.states.get(sel["id"], VMRuntimeState())
        if self.is_action(ch, "start"):
            if sel.get("display_ui") == "none":
                self._launch_in_tty(sel)
            else:
                ok, msg = start_vm(sel, self.store.vms, self.cfg)
                self.set_status(msg, "ok" if ok else "err")
            self.refresh_states()
        elif self.is_action(ch, "text_mode"):
            if sel.get("display_ui") == "none":
                prev = str(sel.get("last_gui_display") or self.cfg.default_display_ui or "sdl")
                if prev == "none":
                    prev = "sdl"
                sel["display_ui"] = prev
                self.store.update(sel)
                self.refresh_states()
                self.set_status(f"'{sel['name']}' switched to GUI mode (DISPLAY_UI={prev}).", "ok")
            else:
                sel["last_gui_display"] = str(sel.get("display_ui") or "sdl")
                sel["display_ui"] = "none"
                self.store.update(sel)
                self.refresh_states()
                self.set_status(f"'{sel['name']}' set to TTY text mode (DISPLAY_UI=none). Press Enter to launch in TTY.", "ok")
        elif self.is_action(ch, "shutdown"):
            ok, msg = shutdown_vm(sel, self.cfg)
            self.set_status(msg, "ok" if ok else "err")
            self.refresh_states()
        elif self.is_action(ch, "force_stop"):
            ok, msg = force_stop_vm(sel, self.cfg)
            self.set_status(msg, "ok" if ok else "err")
            self.refresh_states()
        elif self.is_action(ch, "pause_resume"):
            ok, msg = pause_resume_vm(sel, self.cfg)
            self.set_status(msg, "ok" if ok else "err")
            self.refresh_states()
        elif self.is_action(ch, "reboot"):
            ok, msg = reboot_vm(sel, self.cfg)
            self.set_status(msg, "ok" if ok else "err")
            self.refresh_states()
        elif self.is_action(ch, "edit"):
            if st.status != "stopped":
                self.set_status("Stop the VM before editing its config.", "warn")
            else:
                self.open_editor(sel, is_new=False)
        elif self.is_action(ch, "clone"):
            if st.status != "stopped":
                self.set_status("Stop the VM before cloning (so disk/NVRAM/TPM copies are consistent).", "warn")
            else:
                def _do_clone(new_name: str) -> str | None:
                    ok, res = clone_vm(sel, self.store.names(), self.cfg, new_name=new_name or None)
                    if not ok:
                        return str(res)
                    self.store.add(res)  # type: ignore[arg-type]
                    self.refresh_states()
                    self._restore_selection()
                    self.set_status(f"Cloned '{sel['name']}' -> '{res['name']}' (new disk, NVRAM, UUID, TPM).", "ok")  # type: ignore[index]
                    return None

                suggested = make_unique_name(f"{sel['name']}-clone", self.store.names())
                self.prompt_input("Clone name", suggested, "Gets its own disk, NVRAM, UUID, and TPM state", "list", _do_clone)
        elif self.is_action(ch, "delete"):
            if st.status != "stopped":
                self.set_status("Stop the VM before deleting it.", "warn")
            else:
                self.delete_target = sel
                self.mode = "confirm_delete"
        elif self.is_action(ch, "disks"):
            self.open_disks(sel, parent_mode="list")
        elif self.is_action(ch, "temp_mode"):
            sel["temporary"] = not bool(sel.get("temporary"))
            self.store.update(sel)
            self.refresh_states()
            self.set_status(
                f"'{sel['name']}' temporary mode {'ON (-snapshot: changes discarded on shutdown)' if sel['temporary'] else 'OFF (persistent disks)'}.",
                "warn" if sel["temporary"] else "ok",
            )
        elif self.is_action(ch, "nvram_create"):
            self.nvram_secboot = bool(sel.get("secboot")) or str(sel.get("vars") or "").endswith("_secboot.fd")
            self.mode = "nvram"
        elif self.is_action(ch, "command_preview"):
            self.open_preview(sel)
        elif self.is_action(ch, "logs"):
            self.open_logs(sel)
        elif self.is_action(ch, "export_vm"):
            self.open_export(sel)
        return True

    def _launch_in_tty(self, vm: dict[str, Any]) -> None:
        curses.def_prog_mode()
        curses.endwin()
        try:
            print(f"\n=== Launching '{vm['name']}' in TTY text mode (DISPLAY_UI=none) ===")
            print("Controls: Ctrl+A then X to exit QEMU, Ctrl+A then C for QEMU monitor.")
            print("Note: Guest OS must output to serial console (console=ttyS0).\n")
            ok, msg = run_vm_in_tty(vm, self.store.vms, self.cfg)
            print(f"\n=== {msg} ===")
            try:
                input("Press Enter to return to vm-manager...")
            except EOFError:
                pass
            self.set_status(msg, "ok" if ok else "err")
        finally:
            curses.reset_prog_mode()
            self.stdscr.keypad(True)
            self.stdscr.refresh()

    def run(self) -> int:
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        self.stdscr.keypad(True)
        timeout_ms = max(250, int(self.cfg.refresh_interval_sec * 1000))
        self.stdscr.timeout(timeout_ms)

        running = True
        while running:
            self.render()
            ch = self.stdscr.getch()
            if ch == -1:
                if self.mode == "list":
                    self.refresh_states()
                continue
            if ch == curses.KEY_RESIZE:
                continue
            running = self.handle_key(ch)
        return 0


def run_tui(cfg: AppConfig, store: VMStore) -> int:
    os.environ.setdefault("ESCDELAY", "25")

    def _entry(stdscr: curses.window) -> int:
        app = VMManagerApp(stdscr, cfg, store)
        return app.run()

    try:
        return curses.wrapper(_entry)
    except KeyboardInterrupt:
        return 0
