"""Size, RAM, port, resolution, UUID, and name parsing/validation helpers."""

from __future__ import annotations

import os
import re
import uuid
from typing import Any

KB = 1024
MB = 1024 ** 2
GB = 1024 ** 3
TB = 1024 ** 4

_SIZE_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)\s*([a-zA-Z]*)$")
_INT_SIZE_RE = re.compile(r"^([1-9][0-9]*)([MGT])$", re.IGNORECASE)
_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def generate_uuid() -> str:
    return str(uuid.uuid4())


def is_valid_uuid(value: str) -> bool:
    return bool(_UUID_RE.match(str(value or "").strip()))


def expand_path(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    return os.path.expanduser(os.path.expandvars(s))


def sanitize_name(raw: str, fallback: str = "vm") -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", str(raw or "").strip()).strip("-")
    return (s[:48] or fallback)


def make_unique_name(base: str, existing_names: list[str] | set[str]) -> str:
    clean = sanitize_name(base)
    taken = {n.lower() for n in existing_names}
    if clean.lower() not in taken:
        return clean
    i = 2
    while f"{clean}-{i}".lower() in taken and i < 10000:
        i += 1
    return f"{clean}-{i}"


def parse_size_bytes(raw: str | int | float, default_unit: str = "G") -> tuple[bool, int | str]:
    """Parse flexible human sizes like '4G', '4096M', '512 MB', '1.5 TB' into bytes."""
    s = str(raw if raw is not None else "").strip()
    if not s:
        return False, "Value cannot be empty (e.g. 512M, 4G, 64G)."
    m = _SIZE_RE.match(s)
    if not m:
        return False, f"Invalid size '{s}'. Use a number plus M, G, or T (e.g. 4G)."
    num = float(m.group(1))
    if num <= 0:
        return False, "Size must be greater than 0."
    unit = (m.group(2) or default_unit).upper()
    if unit in ("B",):
        mult = 1
    elif unit in ("K", "KB", "KIB"):
        mult = KB
    elif unit in ("M", "MB", "MIB"):
        mult = MB
    elif unit in ("G", "GB", "GIB"):
        mult = GB
    elif unit in ("T", "TB", "TIB"):
        mult = TB
    else:
        return False, f"Unknown unit '{m.group(2)}'. Use M, G, or T."
    total = int(round(num * mult))
    if total < MB:
        return False, "Size must be at least 1M."
    return True, total


def format_bytes(num_bytes: int | float, compact: bool = True) -> str:
    b = max(0, int(num_bytes))
    for unit, label in ((TB, "T"), (GB, "G"), (MB, "M"), (KB, "K")):
        if b >= unit:
            val = b / unit
            if abs(val - round(val)) < 0.01:
                num = str(int(round(val)))
            else:
                num = f"{val:.2f}".rstrip("0").rstrip(".")
            return f"{num}{label}" if compact else f"{num} {label}iB"
    return f"{b}B"


def normalize_qemu_ram(raw: str) -> tuple[bool, str]:
    """Normalize RAM to script-compatible '<int>M' or '<int>G' (scripts validate ^[1-9][0-9]*[MG]$)."""
    ok, res = parse_size_bytes(raw, default_unit="G")
    if not ok:
        return False, str(res)
    total = int(res)
    if total < 64 * MB:
        return False, "RAM must be at least 64M."
    if total % GB == 0:
        return True, f"{total // GB}G"
    mb = max(64, int(round(total / MB)))
    return True, f"{mb}M"


def normalize_qemu_disk_size(raw: str) -> tuple[bool, str]:
    """Normalize disk size to script/qemu-img compatible '<int>M', '<int>G', or '<int>T'."""
    ok, res = parse_size_bytes(raw, default_unit="G")
    if not ok:
        return False, str(res)
    total = int(res)
    if total % TB == 0:
        return True, f"{total // TB}T"
    if total % GB == 0:
        return True, f"{total // GB}G"
    mb = max(1, int(round(total / MB)))
    return True, f"{mb}M"


def size_to_mb(raw: str) -> int:
    ok, res = parse_size_bytes(raw, default_unit="G")
    if not ok:
        return 0
    return int(res) // MB


def parse_positive_int(raw: str, label: str, minimum: int = 1, maximum: int = 1024) -> tuple[bool, int | str]:
    s = str(raw if raw is not None else "").strip()
    if not s:
        return False, f"{label} cannot be empty."
    try:
        val = int(s)
    except ValueError:
        return False, f"{label} must be a whole number (got '{s}')."
    if val < minimum or val > maximum:
        return False, f"{label} must be between {minimum} and {maximum}."
    return True, val


def parse_port(raw: str, label: str = "Port") -> tuple[bool, str]:
    s = str(raw if raw is not None else "").strip()
    if not s:
        return True, ""
    try:
        p = int(s)
    except ValueError:
        return False, f"{label} must be empty or a number (1-65535)."
    if not (1 <= p <= 65535):
        return False, f"{label} must be between 1 and 65535."
    return True, str(p)


def parse_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    s = str(raw or "").strip().lower()
    return s in ("1", "true", "yes", "on", "y")


def read_host_memory_mb() -> tuple[int, int]:
    """Return (available_mb, total_mb) from /proc/meminfo, or (0, 0) if unavailable."""
    total_kb = 0
    avail_kb = 0
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    total_kb = int(line.split()[1])
                elif line.startswith("MemAvailable:"):
                    avail_kb = int(line.split()[1])
    except OSError:
        return 0, 0
    return avail_kb // 1024, total_kb // 1024


def read_host_cpus() -> int:
    return os.cpu_count() or 1


def host_arch_normalized() -> str:
    import platform
    m = platform.machine().lower()
    if m in ("x86_64", "amd64"):
        return "x64"
    if m in ("i386", "i486", "i586", "i686", "x86"):
        return "x86"
    if m in ("aarch64", "arm64"):
        return "arm64"
    if m.startswith("arm"):
        return "arm32"
    return m
