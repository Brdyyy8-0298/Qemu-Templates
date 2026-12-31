"""TOML configuration (dirs, themes, keybindings, presets) and JSON VM registry.

Zero external dependencies: reads TOML with stdlib `tomllib` and writes a clean,
well-commented TOML template on first run.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .scripts import default_repo_root, get_script_spec
from .units import expand_path, generate_uuid, sanitize_name

APP_NAME = "qemu-templates-manager"

DEFAULT_KEYBINDINGS: dict[str, str] = {
    "up": "UP",
    "down": "DOWN",
    "left": "LEFT",
    "right": "RIGHT",
    "page_up": "PPAGE",
    "page_down": "NPAGE",
    "select": "ENTER",
    "start": "ENTER",
    "shutdown": "s",
    "force_stop": "K",
    "pause_resume": "p",
    "reboot": "R",
    "new_vm": "n",
    "edit": "e",
    "clone": "c",
    "delete": "d",
    "disks": "D",
    "command_preview": "v",
    "logs": "l",
    "temp_mode": "t",
    "text_mode": "m",
    "search": "/",
    "export_vm": "x",
    "import_vm": "j",
    "preset_1": "1",
    "preset_2": "2",
    "preset_3": "3",
    "theme_cycle": "T",
    "nvram_create": "N",
    "config_info": "?",
    "refresh": "r",
    "quit": "q",
}

BUILTIN_PRESETS: dict[str, dict[str, Any]] = {
    "low": {
        "label": "Low-end",
        "description": "2 vCPU, 2G RAM, 32G disk, plain VGA (good for light Linux/BSD)",
        "cpus": 2,
        "ram": "2G",
        "disk_size": "32G",
        "extra_disk_size": "16G",
        "virtio": True,
        "gpu3d": False,
        "venus": False,
        "gpu_mem": "512M",
        "res_x": 1280,
        "res_y": 720,
        "display_ui": "sdl",
        "mouse": "tablet",
        "audio": "pipewire",
        "net": True,
        "sandbox": "off",
    },
    "mid": {
        "label": "Mid-range",
        "description": "4 vCPU, 4G RAM, 64G disk, VirtIO 3D OpenGL",
        "cpus": 4,
        "ram": "4G",
        "disk_size": "64G",
        "extra_disk_size": "32G",
        "virtio": True,
        "gpu3d": True,
        "venus": False,
        "gpu_mem": "1G",
        "res_x": 1920,
        "res_y": 1080,
        "display_ui": "sdl",
        "mouse": "tablet",
        "audio": "pipewire",
        "net": True,
        "sandbox": "off",
    },
    "high": {
        "label": "High-end",
        "description": "8 vCPU, 8G RAM, 128G disk, VirtIO 3D + Venus Vulkan",
        "cpus": 8,
        "ram": "8G",
        "disk_size": "128G",
        "extra_disk_size": "64G",
        "virtio": True,
        "gpu3d": True,
        "venus": True,
        "gpu_mem": "2G",
        "res_x": 1920,
        "res_y": 1080,
        "display_ui": "sdl",
        "mouse": "tablet",
        "audio": "pipewire",
        "net": True,
        "sandbox": "off",
    },
}

DEFAULT_VM_FIELDS: dict[str, Any] = {
    "id": "",
    "name": "my-vm",
    "description": "",
    "tags": [],
    "script_id": "anyos-x64-uefi",
    "custom_script": "",
    "uuid": "",
    # Storage
    "disk": "",
    "disk_size": "32G",
    "disk_format": "qcow2",
    "extra_disks": [],
    "extra_disk_size": "32G",
    "disk2": "",
    "disk2_size": "50G",
    "usb_disk": "",
    "usb_size": "16G",
    "boot": "1",
    # Firmware / Boot media
    "vars": "",
    "iso": "",
    "virtio_iso": "",
    "ovmf_dir": "",
    "fw_code": "",
    "fw_vars": "",
    "uboot_path": "",
    # Compute
    "cpus": 4,
    "ram": "4G",
    "accel": "auto",
    # Display / Input / Devices
    "virtio": True,
    "gpu3d": True,
    "venus": True,
    "gpu_mem": "1G",
    "res_x": 1920,
    "res_y": 1080,
    "display_ui": "sdl",
    "fullscreen": False,
    "mouse": "tablet",
    "show_cursor": True,
    "xwayland": False,
    "warp_fix": True,
    "audio": "pipewire",
    "sound": "hda",
    # Network & Ports
    "net": True,
    "ssh_port": "",
    "rdp_port": "",
    # Security & Isolation
    "secboot": False,
    "tpm": False,
    "sandbox": "off",        # "off" | "on" | "strict"
    "temporary": False,      # appends -snapshot (discard disk writes on shutdown)
    "no_shutdown": False,    # appends -no-shutdown
    "start_paused": False,   # appends -S
    "net_restrict": False,   # note/flag when user wants offline or extra isolation
    # Customisation
    "extra_flags": "",       # raw QEMU flags appended via "$@"
    "extra_env": {},         # dict[str, str] extra environment variables
    "created_at": "",
}


def xdg_config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / APP_NAME


def xdg_data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return Path(base) / APP_NAME


def xdg_state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return Path(base) / APP_NAME


def xdg_runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    p = Path(base) / APP_NAME
    try:
        p.mkdir(parents=True, exist_ok=True)
        return p
    except OSError:
        fallback = Path(tempfile.gettempdir()) / f"{APP_NAME}-{os.getuid()}"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def default_config_path() -> Path:
    return xdg_config_dir() / "config.toml"


def default_vms_path() -> Path:
    return xdg_data_dir() / "vms.json"


@dataclass
class AppConfig:
    path: Path
    scripts_dir: str
    vm_dir: str
    iso_dir: str
    ovmf_dir: str
    ovmf_secboot_dir: str
    log_dir: str
    run_dir: str
    vms_file: str
    theme: str = "aethxl"
    text_mode: bool = False
    default_display_ui: str = "sdl"
    default_audio: str = "pipewire"
    default_disk_format: str = "qcow2"
    default_sandbox: str = "off"
    auto_create_nvram: bool = True
    confirm_delete: bool = True
    qmp_timeout_sec: float = 2.0
    refresh_interval_sec: float = 1.5
    keybindings: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_KEYBINDINGS))
    presets: dict[str, dict[str, Any]] = field(default_factory=lambda: copy.deepcopy(BUILTIN_PRESETS))
    custom_themes: dict[str, dict[str, Any]] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


def _default_ovmf_dir() -> str:
    return os.environ.get("OVMF_DIR") or "/usr/share/edk2/x64"


def _default_ovmf_secboot_dir() -> str:
    return os.environ.get("OVMF_SECBOOT_DIR") or _default_ovmf_dir()


def render_default_toml(cfg: AppConfig | None = None) -> str:
    scripts_dir = cfg.scripts_dir if cfg else str(default_repo_root())
    vm_dir = cfg.vm_dir if cfg else "~/vm"
    iso_dir = cfg.iso_dir if cfg else "~/iso"
    ovmf_dir = cfg.ovmf_dir if cfg else _default_ovmf_dir()
    ovmf_sb = cfg.ovmf_secboot_dir if cfg else _default_ovmf_secboot_dir()
    log_dir = cfg.log_dir if cfg else str(xdg_state_dir() / "logs")
    vms_file = cfg.vms_file if cfg else str(default_vms_path())
    theme = cfg.theme if cfg else "aethxl"

    lines = [
        "# Configuration for qemu-templates-manager",
        "# Edit freely. Delete this file or run `vm-manager --init-config` to regenerate.",
        "",
        "[paths]",
        f'scripts_dir = {json.dumps(scripts_dir)}',
        f'vm_dir = {json.dumps(vm_dir)}',
        f'iso_dir = {json.dumps(iso_dir)}',
        f'ovmf_dir = {json.dumps(ovmf_dir)}',
        f'ovmf_secboot_dir = {json.dumps(ovmf_sb)}',
        f'log_dir = {json.dumps(log_dir)}',
        f'vms_file = {json.dumps(vms_file)}',
        "",
        "[ui]",
        '# Built-in themes: "aethxl", "dracula", "nord", "gruvbox", "catppuccin", "mono"',
        f'theme = {json.dumps(theme)}',
        "text_mode = false          # true = ASCII-safe UI for bare Linux TTYs (--text)",
        "refresh_interval_sec = 1.5",
        "",
        "[defaults]",
        'display_ui = "sdl"        # sdl | gtk | none',
        'audio = "pipewire"        # pipewire | pa | none',
        'disk_format = "qcow2"     # qcow2 | raw',
        'sandbox = "off"           # off | on | strict  (QEMU -sandbox seccomp filter)',
        "auto_create_nvram = true",
        "confirm_delete = true",
        "qmp_timeout_sec = 2.0",
        "",
        "[keybindings]",
        "# Use curses key names (UP, DOWN, LEFT, RIGHT, ENTER, ESC, SPACE, PPAGE, NPAGE, F1..F12)",
        "# or single characters (e.g. \"n\", \"e\", \"K\", \"/\"). Arrow keys are used by default.",
    ]
    for action, key in DEFAULT_KEYBINDINGS.items():
        lines.append(f'{action} = {json.dumps(key)}')

    lines.extend([
        "",
        "# User-defined presets (all fields remain editable after applying a preset).",
        "# You can also override built-in presets [presets.low], [presets.mid], [presets.high].",
        "[presets.dev-linux]",
        'label = "Dev Linux"',
        'description = "6 vCPU, 6G RAM, 80G disk, VirtIO 3D"',
        "cpus = 6",
        'ram = "6G"',
        'disk_size = "80G"',
        "virtio = true",
        "gpu3d = true",
        "venus = false",
        'sandbox = "off"',
        "",
        "# Custom theme example (uncomment and set ui.theme = \"mytheme\"):",
        "# [themes.mytheme]",
        '# title_fg = "white"',
        '# title_bg = "blue"',
        '# header_fg = "cyan"',
        '# header_bg = "default"',
        '# sel_fg = "black"',
        '# sel_bg = "cyan"',
        '# status_fg = "yellow"',
        '# status_bg = "default"',
        '# keybar_fg = "black"',
        '# keybar_bg = "cyan"',
        '# ok_fg = "green"',
        '# warn_fg = "yellow"',
        '# err_fg = "red"',
        '# muted_fg = "bright_black"',
        '# text_fg = "white"',
        '# border_fg = "bright_black"',
        '# modal_bg = "black"',
        '# modal_hdr_fg = "white"',
        '# modal_hdr_bg = "red"',
        "",
    ])
    return "\n".join(lines)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_app_config(config_path: Path | None = None, create_if_missing: bool = True) -> AppConfig:
    path = Path(expand_path(str(config_path))) if config_path else default_config_path()
    raw: dict[str, Any] = {}
    if path.exists():
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    elif create_if_missing:
        _atomic_write_text(path, render_default_toml())
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)

    paths = raw.get("paths") or {}
    ui = raw.get("ui") or {}
    defaults = raw.get("defaults") or {}

    scripts_dir = expand_path(paths.get("scripts_dir") or str(default_repo_root()))
    vm_dir = expand_path(paths.get("vm_dir") or "~/vm")
    iso_dir = expand_path(paths.get("iso_dir") or "~/iso")
    ovmf_dir = expand_path(paths.get("ovmf_dir") or _default_ovmf_dir())
    ovmf_secboot_dir = expand_path(paths.get("ovmf_secboot_dir") or _default_ovmf_secboot_dir())
    log_dir = expand_path(paths.get("log_dir") or str(xdg_state_dir() / "logs"))
    run_dir = expand_path(paths.get("run_dir") or str(xdg_runtime_dir()))
    vms_file = expand_path(paths.get("vms_file") or str(default_vms_path()))

    keybindings = dict(DEFAULT_KEYBINDINGS)
    user_keys = raw.get("keybindings") or {}
    if isinstance(user_keys, dict):
        for k, v in user_keys.items():
            if isinstance(v, str) and v.strip():
                keybindings[k] = v.strip()

    presets = copy.deepcopy(BUILTIN_PRESETS)
    user_presets = raw.get("presets") or {}
    if isinstance(user_presets, dict):
        for name, pdata in user_presets.items():
            if isinstance(pdata, dict):
                merged = dict(presets.get(name, {}))
                merged.update(pdata)
                merged.setdefault("label", name)
                merged.setdefault("description", "Custom preset")
                presets[name] = merged

    custom_themes: dict[str, dict[str, Any]] = {}
    user_themes = raw.get("themes") or {}
    if isinstance(user_themes, dict):
        for tname, tdata in user_themes.items():
            if isinstance(tdata, dict):
                custom_themes[tname] = dict(tdata)

    return AppConfig(
        path=path,
        scripts_dir=scripts_dir,
        vm_dir=vm_dir,
        iso_dir=iso_dir,
        ovmf_dir=ovmf_dir,
        ovmf_secboot_dir=ovmf_secboot_dir,
        log_dir=log_dir,
        run_dir=run_dir,
        vms_file=vms_file,
        theme=str(ui.get("theme") or "aethxl"),
        text_mode=bool(ui.get("text_mode", False)),
        default_display_ui=str(defaults.get("display_ui") or "sdl"),
        default_audio=str(defaults.get("audio") or "pipewire"),
        default_disk_format=str(defaults.get("disk_format") or "qcow2"),
        default_sandbox=str(defaults.get("sandbox") or "off"),
        auto_create_nvram=bool(defaults.get("auto_create_nvram", True)),
        confirm_delete=bool(defaults.get("confirm_delete", True)),
        qmp_timeout_sec=float(defaults.get("qmp_timeout_sec", 2.0)),
        refresh_interval_sec=float(ui.get("refresh_interval_sec", 1.5)),
        keybindings=keybindings,
        presets=presets,
        custom_themes=custom_themes,
        raw=raw,
    )


def normalize_vm(raw: dict[str, Any] | None, cfg: AppConfig | None = None) -> dict[str, Any]:
    """Ensure a VM config dict has every known key with sane types."""
    vm = copy.deepcopy(DEFAULT_VM_FIELDS)
    if isinstance(raw, dict):
        for k, v in raw.items():
            vm[k] = copy.deepcopy(v)

    if not vm.get("id"):
        vm["id"] = f"vm_{generate_uuid()[:8]}"
    vm["name"] = sanitize_name(str(vm.get("name") or "vm"), fallback="vm")
    if not vm.get("uuid"):
        vm["uuid"] = generate_uuid()

    spec = get_script_spec(str(vm.get("script_id") or ""))
    if spec is None and not vm.get("custom_script"):
        vm["script_id"] = "anyos-x64-uefi"
        spec = get_script_spec("anyos-x64-uefi")

    # Normalize lists/dicts
    extra_disks = vm.get("extra_disks") or []
    if isinstance(extra_disks, str):
        extra_disks = [p.strip() for p in extra_disks.split(":") if p.strip()]
    vm["extra_disks"] = [str(p) for p in extra_disks if str(p).strip()]

    tags = vm.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    vm["tags"] = [str(t) for t in tags if str(t).strip()]

    extra_env = vm.get("extra_env") or {}
    if isinstance(extra_env, dict):
        vm["extra_env"] = {str(k): str(v) for k, v in extra_env.items() if str(k).strip()}
    else:
        vm["extra_env"] = {}

    vm["cpus"] = max(1, int(vm.get("cpus") or 4))
    vm["res_x"] = max(320, int(vm.get("res_x") or 1920))
    vm["res_y"] = max(200, int(vm.get("res_y") or 1080))
    vm["disk_format"] = "raw" if str(vm.get("disk_format") or "qcow2").lower() == "raw" else "qcow2"
    vm["display_ui"] = str(vm.get("display_ui") or (cfg.default_display_ui if cfg else "sdl"))
    vm["audio"] = str(vm.get("audio") or (cfg.default_audio if cfg else "pipewire"))
    vm["mouse"] = "mouse" if str(vm.get("mouse") or "tablet") == "mouse" else "tablet"
    vm["sound"] = "ac97" if str(vm.get("sound") or "hda") == "ac97" else "hda"
    vm["accel"] = str(vm.get("accel") or "auto")
    if vm["accel"] not in ("auto", "kvm", "tcg"):
        vm["accel"] = "auto"
    vm["boot"] = "2" if str(vm.get("boot") or "1") == "2" else "1"
    if str(vm.get("sandbox") or "off") not in ("off", "on", "strict"):
        vm["sandbox"] = "off"

    # Booleans
    for bkey in ("virtio", "gpu3d", "venus", "fullscreen", "show_cursor", "xwayland",
                 "warp_fix", "net", "secboot", "tpm", "temporary", "no_shutdown",
                 "start_paused", "net_restrict"):
        vm[bkey] = bool(vm.get(bkey))

    if spec and spec.requires_secboot:
        vm["secboot"] = True
    if spec and spec.has_always_tpm:
        vm["tpm"] = True

    return vm


def build_default_vm(
    name: str,
    script_id: str,
    cfg: AppConfig,
    preset_id: str | None = None,
    iso: str = "",
) -> dict[str, Any]:
    spec = get_script_spec(script_id)
    vm = copy.deepcopy(DEFAULT_VM_FIELDS)
    vm["id"] = f"vm_{generate_uuid()[:8]}"
    vm["uuid"] = generate_uuid()
    vm["name"] = sanitize_name(name)
    vm["script_id"] = spec.id if spec else script_id
    vm["display_ui"] = cfg.default_display_ui
    vm["audio"] = cfg.default_audio
    vm["disk_format"] = cfg.default_disk_format
    vm["sandbox"] = cfg.default_sandbox
    vm["iso"] = iso

    if spec:
        for k, v in spec.defaults.items():
            vm[k] = copy.deepcopy(v)
        if spec.firmware_mode == "ovmf_dir":
            vm["ovmf_dir"] = cfg.ovmf_secboot_dir if spec.requires_secboot else cfg.ovmf_dir
        if not spec.supports_display_none and vm["display_ui"] == "none":
            vm["display_ui"] = "sdl"

    if preset_id and preset_id in cfg.presets:
        apply_preset(vm, cfg.presets[preset_id], spec)

    ext = vm.get("disk_format", "qcow2")
    vm["disk"] = str(Path(cfg.vm_dir) / f"{vm['name']}.{ext}")
    if spec and spec.requires_vars:
        suffix = "_secboot" if (spec.requires_secboot or vm.get("secboot")) else ""
        vm["vars"] = str(Path(cfg.vm_dir) / f"OVMF_VARS_{vm['name']}{suffix}.fd")
    elif not spec:
        vm["vars"] = ""

    from datetime import datetime, timezone
    vm["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return normalize_vm(vm, cfg)


def apply_preset(vm: dict[str, Any], preset: dict[str, Any], spec=None) -> dict[str, Any]:
    allowed = {
        "cpus", "ram", "disk_size", "extra_disk_size", "virtio", "gpu3d", "venus",
        "gpu_mem", "res_x", "res_y", "display_ui", "mouse", "audio", "net",
        "sandbox", "accel", "sound", "fullscreen", "temporary", "extra_flags",
        "no_shutdown", "start_paused",
    }
    for k, v in preset.items():
        if k in allowed:
            if k == "display_ui" and v == "none" and spec and not spec.supports_display_none:
                continue
            vm[k] = copy.deepcopy(v)
    if spec and spec.min_cpus and int(vm.get("cpus") or 1) < spec.min_cpus:
        vm["cpus"] = spec.min_cpus
    return vm


class VMStore:
    """Persistent JSON registry of VM configurations."""

    def __init__(self, path: Path | str):
        self.path = Path(expand_path(str(path)))
        self.vms: list[dict[str, Any]] = []
        self.selected_id: str = ""

    def load(self, cfg: AppConfig | None = None) -> list[dict[str, Any]]:
        if not self.path.exists():
            self.vms = []
            self.selected_id = ""
            return self.vms
        with open(self.path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        raw_vms = data.get("vms") if isinstance(data, dict) else data
        if not isinstance(raw_vms, list):
            raw_vms = []
        self.vms = [normalize_vm(v, cfg) for v in raw_vms if isinstance(v, dict)]
        sel = data.get("selected_id", "") if isinstance(data, dict) else ""
        if sel and any(v["id"] == sel for v in self.vms):
            self.selected_id = sel
        elif self.vms:
            self.selected_id = self.vms[0]["id"]
        else:
            self.selected_id = ""
        return self.vms

    def save(self) -> None:
        payload = {
            "version": 1,
            "selected_id": self.selected_id,
            "vms": self.vms,
        }
        _atomic_write_text(self.path, json.dumps(payload, indent=2) + "\n")

    def get(self, vm_id: str) -> dict[str, Any] | None:
        for vm in self.vms:
            if vm["id"] == vm_id:
                return vm
        return None

    def add(self, vm: dict[str, Any]) -> None:
        self.vms.append(vm)
        self.selected_id = vm["id"]
        self.save()

    def update(self, vm: dict[str, Any]) -> None:
        for i, existing in enumerate(self.vms):
            if existing["id"] == vm["id"]:
                self.vms[i] = vm
                self.save()
                return
        self.add(vm)

    def remove(self, vm_id: str) -> dict[str, Any] | None:
        for i, vm in enumerate(self.vms):
            if vm["id"] == vm_id:
                removed = self.vms.pop(i)
                if self.vms:
                    self.selected_id = self.vms[min(i, len(self.vms) - 1)]["id"]
                else:
                    self.selected_id = ""
                self.save()
                return removed
        return None

    def names(self, exclude_id: str | None = None) -> list[str]:
        return [v["name"] for v in self.vms if v["id"] != exclude_id]
