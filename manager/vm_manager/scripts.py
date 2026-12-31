"""Catalog and capability registry for all Qemu-Templates shell scripts.

Every entry mirrors the exact environment variables supported by its script,
so the manager never duplicates QEMU command-line construction and never sends
unsupported flags.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ScriptSpec:
    id: str
    rel_path: str
    os_family: str          # "AnyOS" | "Windows"
    arch: str               # "x64" | "x86" | "arm64" | "arm32"
    firmware: str           # "uefi" | "bios"
    label: str
    qemu_bin: str
    description: str
    supported_vars: frozenset[str]
    defaults: dict[str, Any] = field(default_factory=dict)
    requires_vars: bool = False
    requires_secboot: bool = False
    supports_tpm_toggle: bool = False
    has_always_tpm: bool = False
    supports_display_none: bool = True
    supports_accel: bool = True
    firmware_mode: str = "none"      # "none" | "ovmf_dir" | "fw_pair" | "uboot"
    uuid_anchor: str = "disk"        # "disk" | "vars" | "none" (AnyOS_AMD64-UEFI has hardcoded default)
    min_cpus: int = 1
    max_extra_disks: int | None = 6  # None = unlimited (with VIRTIO=true)
    max_extra_disks_no_virtio: int = 6
    extra_tags: tuple[str, ...] = ()


_BASE_VARS = frozenset({
    "NAME", "UUID", "DISK", "DISK_SIZE",
    "EXTRA_DISKS", "EXTRA_DISK_SIZE",
    "ISO", "CPUS", "RAM", "VIRTIO",
    "DISPLAY_UI", "FULLSCREEN", "MOUSE", "SHOW_CURSOR", "XWAYLAND", "WARP_FIX",
    "AUDIO", "NET", "DRY_RUN",
})

_GPU_VARS = frozenset({"GPU3D", "VENUS", "GPU_MEM", "RES_X", "RES_Y"})
_UEFI_VAR = frozenset({"VARS"})
_ACCEL_VAR = frozenset({"ACCEL"})
_SSH_VAR = frozenset({"SSH_PORT"})
_WIN_VARS = frozenset({"RDP_PORT", "VIRTIO_ISO"})
_OVMF_VAR = frozenset({"OVMF_DIR"})
_FW_PAIR_VARS = frozenset({"FW_CODE", "FW_VARS"})
_FW_CODE_VAR = frozenset({"FW_CODE"})
_DUAL_VARS = frozenset({"DISK2", "DISK2_SIZE", "USB_DISK", "USB_SIZE", "BOOT"})


SCRIPT_SPECS: tuple[ScriptSpec, ...] = (
    # ---- AnyOS / x64 ----
    ScriptSpec(
        id="anyos-x64-uefi",
        rel_path="AnyOS/x64/UEFI/AnyOS_AMD64-UEFI.sh",
        os_family="AnyOS", arch="x64", firmware="uefi",
        label="AnyOS x64 UEFI (KVM + 3D/Venus)",
        qemu_bin="qemu-system-x86_64",
        description="Linux/BSD/other 64-bit guest with OVMF UEFI, KVM, and VirtIO Venus 3D",
        supported_vars=_BASE_VARS | _GPU_VARS | _UEFI_VAR | _SSH_VAR | _OVMF_VAR,
        defaults={
            "cpus": 4, "ram": "4G", "disk_size": "32G",
            "virtio": True, "gpu3d": True, "venus": True,
        },
        requires_vars=True,
        supports_display_none=True,
        supports_accel=False,
        firmware_mode="ovmf_dir",
        uuid_anchor="none",
        max_extra_disks=None,
        extra_tags=("recommended", "original"),
    ),
    ScriptSpec(
        id="anyos-x64-bios",
        rel_path="AnyOS/x64/BIOS/AnyOS-x64-BIOS.sh",
        os_family="AnyOS", arch="x64", firmware="bios",
        label="AnyOS x64 BIOS",
        qemu_bin="qemu-system-x86_64",
        description="Legacy BIOS 64-bit Linux/BSD/other guest (supports serial DISPLAY_UI=none)",
        supported_vars=_BASE_VARS | _GPU_VARS | _SSH_VAR | _ACCEL_VAR,
        defaults={
            "cpus": 4, "ram": "4G", "disk_size": "32G",
            "virtio": True, "gpu3d": True, "venus": False, "accel": "auto",
        },
        supports_display_none=True,
        supports_accel=True,
        firmware_mode="none",
        uuid_anchor="disk",
        max_extra_disks=6,
    ),
    # ---- AnyOS / x86 (32-bit) ----
    ScriptSpec(
        id="anyos-x86-uefi",
        rel_path="AnyOS/x86/UEFI/AnyOS-x86-UEFI.sh",
        os_family="AnyOS", arch="x86", firmware="uefi",
        label="AnyOS x86 (32-bit) UEFI",
        qemu_bin="qemu-system-i386",
        description="32-bit x86 guest with IA32 UEFI firmware",
        supported_vars=_BASE_VARS | _GPU_VARS | _UEFI_VAR | _SSH_VAR | _ACCEL_VAR | _FW_PAIR_VARS,
        defaults={
            "cpus": 2, "ram": "2G", "disk_size": "32G",
            "virtio": True, "gpu3d": False, "venus": False, "accel": "auto",
        },
        requires_vars=True,
        supports_display_none=True,
        supports_accel=True,
        firmware_mode="fw_pair",
        uuid_anchor="vars",
        max_extra_disks=6,
    ),
    ScriptSpec(
        id="anyos-x86-bios",
        rel_path="AnyOS/x86/BIOS/AnyOS-x86-BIOS.sh",
        os_family="AnyOS", arch="x86", firmware="bios",
        label="AnyOS x86 (32-bit) BIOS",
        qemu_bin="qemu-system-i386",
        description="32-bit x86 guest with legacy BIOS",
        supported_vars=_BASE_VARS | _GPU_VARS | _SSH_VAR | _ACCEL_VAR,
        defaults={
            "cpus": 2, "ram": "2G", "disk_size": "32G",
            "virtio": True, "gpu3d": False, "venus": False, "accel": "auto",
        },
        supports_display_none=True,
        supports_accel=True,
        firmware_mode="none",
        uuid_anchor="disk",
        max_extra_disks=6,
    ),
    # ---- AnyOS / arm64 ----
    ScriptSpec(
        id="anyos-arm64-uefi",
        rel_path="AnyOS/arm64/UEFI/AnyOS-arm64-UEFI.sh",
        os_family="AnyOS", arch="arm64", firmware="uefi",
        label="AnyOS ARM64 UEFI",
        qemu_bin="qemu-system-aarch64",
        description="ARM64 guest with AAVMF/edk2-aarch64 UEFI (emulated on x86_64)",
        supported_vars=_BASE_VARS | _GPU_VARS | _UEFI_VAR | _SSH_VAR | _ACCEL_VAR | _FW_PAIR_VARS,
        defaults={
            "cpus": 2, "ram": "2G", "disk_size": "32G",
            "virtio": True, "gpu3d": False, "venus": False, "accel": "auto",
        },
        requires_vars=True,
        supports_display_none=True,
        supports_accel=True,
        firmware_mode="fw_pair",
        uuid_anchor="vars",
        max_extra_disks=6,
    ),
    ScriptSpec(
        id="anyos-arm64-bios",
        rel_path="AnyOS/arm64/BIOS/AnyOS-arm64-BIOS.sh",
        os_family="AnyOS", arch="arm64", firmware="bios",
        label="AnyOS ARM64 U-Boot (BIOS)",
        qemu_bin="qemu-system-aarch64",
        description="ARM64 guest booted via U-Boot (needs UBOOT_ARM64 or FW_CODE)",
        supported_vars=_BASE_VARS | _GPU_VARS | _SSH_VAR | _ACCEL_VAR | _FW_CODE_VAR | frozenset({"UBOOT_ARM64"}),
        defaults={
            "cpus": 2, "ram": "2G", "disk_size": "32G",
            "virtio": True, "gpu3d": False, "venus": False, "accel": "auto",
        },
        supports_display_none=True,
        supports_accel=True,
        firmware_mode="uboot",
        uuid_anchor="disk",
        max_extra_disks=6,
    ),
    # ---- AnyOS / arm32 ----
    ScriptSpec(
        id="anyos-arm32-uefi",
        rel_path="AnyOS/arm32/UEFI/AnyOS-arm32-UEFI.sh",
        os_family="AnyOS", arch="arm32", firmware="uefi",
        label="AnyOS ARM32 UEFI",
        qemu_bin="qemu-system-arm",
        description="ARM32 guest with AAVMF32/edk2-arm UEFI (emulated on x86_64)",
        supported_vars=_BASE_VARS | _GPU_VARS | _UEFI_VAR | _SSH_VAR | _ACCEL_VAR | _FW_PAIR_VARS,
        defaults={
            "cpus": 2, "ram": "2G", "disk_size": "32G",
            "virtio": True, "gpu3d": False, "venus": False, "accel": "auto",
        },
        requires_vars=True,
        supports_display_none=True,
        supports_accel=True,
        firmware_mode="fw_pair",
        uuid_anchor="vars",
        max_extra_disks=6,
    ),
    ScriptSpec(
        id="anyos-arm32-bios",
        rel_path="AnyOS/arm32/BIOS/AnyOS-arm32-BIOS.sh",
        os_family="AnyOS", arch="arm32", firmware="bios",
        label="AnyOS ARM32 U-Boot (BIOS)",
        qemu_bin="qemu-system-arm",
        description="ARM32 guest booted via U-Boot (needs UBOOT_ARM32 or FW_CODE)",
        supported_vars=_BASE_VARS | _GPU_VARS | _SSH_VAR | _ACCEL_VAR | _FW_CODE_VAR | frozenset({"UBOOT_ARM32"}),
        defaults={
            "cpus": 2, "ram": "2G", "disk_size": "32G",
            "virtio": True, "gpu3d": False, "venus": False, "accel": "auto",
        },
        supports_display_none=True,
        supports_accel=True,
        firmware_mode="uboot",
        uuid_anchor="disk",
        max_extra_disks=6,
    ),
    # ---- Windows / x64 ----
    ScriptSpec(
        id="windows-x64-uefi",
        rel_path="Windows/x64/UEFI/Windows-Modern-UEFI-AMD64.sh",
        os_family="Windows", arch="x64", firmware="uefi",
        label="Windows 10/11 x64 UEFI (Standard)",
        qemu_bin="qemu-system-x86_64",
        description="Modern Windows x64 with OVMF UEFI, KVM, Hyper-V enlightenments, no Secure Boot",
        supported_vars=_BASE_VARS | _GPU_VARS | _UEFI_VAR | _WIN_VARS | _OVMF_VAR,
        defaults={
            "cpus": 4, "ram": "4G", "disk_size": "64G",
            "virtio": True, "gpu3d": True, "venus": True,
        },
        requires_vars=True,
        supports_display_none=True,
        supports_accel=False,
        firmware_mode="ovmf_dir",
        uuid_anchor="vars",
        max_extra_disks=None,
        extra_tags=("recommended", "original"),
    ),
    ScriptSpec(
        id="windows11-x64-secboot",
        rel_path="Windows/x64/UEFI/Windows11-SecureBoot-TPM-AMD64_UEFI.sh",
        os_family="Windows", arch="x64", firmware="uefi",
        label="Windows 11 x64 UEFI (Secure Boot + TPM 2.0)",
        qemu_bin="qemu-system-x86_64",
        description="Windows 11 with OVMF Secure Boot (_secboot.fd) and swtpm TPM 2.0",
        supported_vars=_BASE_VARS | _GPU_VARS | _UEFI_VAR | _WIN_VARS | _OVMF_VAR,
        defaults={
            "cpus": 4, "ram": "4G", "disk_size": "64G",
            "virtio": True, "gpu3d": True, "venus": True,
            "secboot": True, "tpm": True,
        },
        requires_vars=True,
        requires_secboot=True,
        has_always_tpm=True,
        supports_display_none=True,
        supports_accel=False,
        firmware_mode="ovmf_dir",
        uuid_anchor="vars",
        min_cpus=2,
        max_extra_disks=None,
        extra_tags=("secboot", "tpm", "original"),
    ),
    ScriptSpec(
        id="windows-x64-dual-uefi",
        rel_path="Windows/x64/UEFI/Windows-dual-Modern-AMD64_UEFI.sh",
        os_family="Windows", arch="x64", firmware="uefi",
        label="Windows x64 Dual-Boot UEFI",
        qemu_bin="qemu-system-x86_64",
        description="Dual-boot template with DISK, DISK2, BOOT selector, and optional USB_DISK",
        supported_vars=_BASE_VARS | _GPU_VARS | _UEFI_VAR | _WIN_VARS | _OVMF_VAR | _DUAL_VARS,
        defaults={
            "cpus": 4, "ram": "4G", "disk_size": "50G", "disk2_size": "50G",
            "usb_size": "16G", "boot": "1",
            "virtio": True, "gpu3d": True, "venus": True,
        },
        requires_vars=True,
        supports_display_none=True,
        supports_accel=False,
        firmware_mode="ovmf_dir",
        uuid_anchor="vars",
        max_extra_disks=None,
        extra_tags=("dual-boot", "original"),
    ),
    ScriptSpec(
        id="windows-x64-bios",
        rel_path="Windows/x64/BIOS/Windows-x64-BIOS.sh",
        os_family="Windows", arch="x64", firmware="bios",
        label="Windows x64 BIOS",
        qemu_bin="qemu-system-x86_64",
        description="Legacy BIOS Windows x64 (SATA/e1000e defaults, no drivers needed)",
        supported_vars=_BASE_VARS | _GPU_VARS | _WIN_VARS | _ACCEL_VAR,
        defaults={
            "cpus": 4, "ram": "4G", "disk_size": "64G",
            "virtio": False, "gpu3d": False, "venus": False, "accel": "auto",
        },
        supports_display_none=True,
        supports_accel=True,
        firmware_mode="none",
        uuid_anchor="disk",
        max_extra_disks=6,
    ),
    # ---- Windows / x86 (32-bit) ----
    ScriptSpec(
        id="windows-x86-uefi",
        rel_path="Windows/x86/UEFI/Windows-x86-UEFI.sh",
        os_family="Windows", arch="x86", firmware="uefi",
        label="Windows x86 (32-bit) UEFI",
        qemu_bin="qemu-system-i386",
        description="32-bit Windows guest with IA32 UEFI firmware",
        supported_vars=_BASE_VARS | _GPU_VARS | _UEFI_VAR | _WIN_VARS | _ACCEL_VAR | _FW_PAIR_VARS,
        defaults={
            "cpus": 2, "ram": "2G", "disk_size": "40G",
            "virtio": False, "gpu3d": False, "venus": False, "accel": "auto",
        },
        requires_vars=True,
        supports_display_none=True,
        supports_accel=True,
        firmware_mode="fw_pair",
        uuid_anchor="vars",
        max_extra_disks=6,
    ),
    ScriptSpec(
        id="windows-x86-bios",
        rel_path="Windows/x86/BIOS/Windows-x86-BIOS.sh",
        os_family="Windows", arch="x86", firmware="bios",
        label="Windows x86 (32-bit) BIOS (XP/7/etc.)",
        qemu_bin="qemu-system-i386",
        description="32-bit Windows legacy BIOS (supports SOUND=hda|ac97 for XP)",
        supported_vars=_BASE_VARS | _GPU_VARS | _WIN_VARS | _ACCEL_VAR | frozenset({"SOUND"}),
        defaults={
            "cpus": 2, "ram": "2G", "disk_size": "40G",
            "virtio": False, "gpu3d": False, "venus": False, "accel": "auto", "sound": "hda",
        },
        supports_display_none=True,
        supports_accel=True,
        firmware_mode="none",
        uuid_anchor="disk",
        max_extra_disks=6,
    ),
    # ---- Windows / arm64 ----
    ScriptSpec(
        id="windows-arm64-uefi",
        rel_path="Windows/arm64/UEFI/Windows-arm64-UEFI.sh",
        os_family="Windows", arch="arm64", firmware="uefi",
        label="Windows ARM64 UEFI (optional TPM 2.0)",
        qemu_bin="qemu-system-aarch64",
        description="Windows on ARM64 UEFI with toggleable TPM=true|false (no Secure Boot)",
        supported_vars=_BASE_VARS | _UEFI_VAR | _WIN_VARS | _ACCEL_VAR | _FW_PAIR_VARS | frozenset({"TPM"}),
        defaults={
            "cpus": 4, "ram": "4G", "disk_size": "64G",
            "virtio": False, "tpm": True, "accel": "auto",
        },
        requires_vars=True,
        supports_tpm_toggle=True,
        supports_display_none=True,
        supports_accel=True,
        firmware_mode="fw_pair",
        uuid_anchor="vars",
        max_extra_disks=6,
        extra_tags=("tpm",),
    ),
)

SCRIPT_BY_ID: dict[str, ScriptSpec] = {s.id: s for s in SCRIPT_SPECS}
SCRIPT_BY_REL: dict[str, ScriptSpec] = {s.rel_path: s for s in SCRIPT_SPECS}


def get_script_spec(script_id: str) -> ScriptSpec | None:
    return SCRIPT_BY_ID.get(script_id) or SCRIPT_BY_REL.get(script_id)


def list_os_families() -> list[str]:
    seen: list[str] = []
    for s in SCRIPT_SPECS:
        if s.os_family not in seen:
            seen.append(s.os_family)
    return seen


def list_arches(os_family: str) -> list[str]:
    seen: list[str] = []
    for s in SCRIPT_SPECS:
        if s.os_family == os_family and s.arch not in seen:
            seen.append(s.arch)
    return seen


def list_firmwares(os_family: str, arch: str) -> list[str]:
    seen: list[str] = []
    for s in SCRIPT_SPECS:
        if s.os_family == os_family and s.arch == arch and s.firmware not in seen:
            seen.append(s.firmware)
    return seen


def find_matching_scripts(os_family: str, arch: str, firmware: str) -> list[ScriptSpec]:
    return [
        s for s in SCRIPT_SPECS
        if s.os_family == os_family and s.arch == arch and s.firmware == firmware
    ]


def default_repo_root() -> Path:
    """Return the Qemu-Templates repo root containing the manager/ folder."""
    return Path(__file__).resolve().parents[2]


def resolve_script_path(vm: dict[str, Any], scripts_dir: str | Path) -> Path:
    custom = str(vm.get("custom_script") or "").strip()
    if custom:
        return Path(custom).expanduser()
    spec = get_script_spec(str(vm.get("script_id") or ""))
    if spec is None:
        return Path(scripts_dir).expanduser() / str(vm.get("script_id") or "")
    return Path(scripts_dir).expanduser() / spec.rel_path
