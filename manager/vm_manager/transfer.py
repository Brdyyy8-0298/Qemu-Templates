"""JSON export/import for VM configurations."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import AppConfig, normalize_vm
from .scripts import get_script_spec
from .units import expand_path, generate_uuid, make_unique_name

EXPORT_SCHEMA = "qemu-templates-vm-v1"


def export_vm_to_json(vm: dict[str, Any]) -> str:
    clean = copy.deepcopy(vm)
    clean.pop("id", None)
    payload = {
        "schema": EXPORT_SCHEMA,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "vm": clean,
    }
    return json.dumps(payload, indent=2) + "\n"


def export_vm_to_file(vm: dict[str, Any], dest_path: str | Path) -> tuple[bool, str]:
    p = Path(expand_path(str(dest_path)))
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(export_vm_to_json(vm), encoding="utf-8")
        return True, str(p)
    except OSError as exc:
        return False, f"Export failed: {exc}"


def import_vm_from_json(
    json_text: str,
    existing_names: list[str],
    cfg: AppConfig,
) -> tuple[bool, dict[str, Any] | str, bool, list[str]]:
    """Parse and validate VM JSON.

    Returns (ok, vm_or_error, was_renamed, notes).
    """
    notes: list[str] = []
    try:
        parsed = json.loads(str(json_text or "").strip())
    except json.JSONDecodeError as exc:
        return False, f"Invalid JSON: {exc}", False, notes

    if not isinstance(parsed, dict):
        return False, "JSON root must be an object.", False, notes

    raw_vm = parsed.get("vm") if "vm" in parsed else parsed
    if not isinstance(raw_vm, dict):
        return False, "JSON must contain a 'vm' object.", False, notes

    # Assign fresh manager ID and UUID on import to avoid collisions
    candidate = copy.deepcopy(raw_vm)
    candidate["id"] = f"vm_{generate_uuid()[:8]}"
    candidate["uuid"] = generate_uuid()

    script_id = str(candidate.get("script_id") or "")
    custom_script = str(candidate.get("custom_script") or "").strip()
    if script_id and get_script_spec(script_id) is None and not custom_script:
        notes.append(f"Unknown script_id '{script_id}'; defaulted to anyos-x64-uefi.")
        candidate["script_id"] = "anyos-x64-uefi"

    orig_name = str(candidate.get("name") or "imported-vm")
    vm = normalize_vm(candidate, cfg)
    unique_name = make_unique_name(orig_name, existing_names)
    renamed = unique_name != orig_name
    vm["name"] = unique_name
    if renamed:
        notes.append(f"Renamed '{orig_name}' -> '{unique_name}' for uniqueness.")
    notes.append("Assigned a fresh UUID to avoid conflicts.")

    return True, vm, renamed, notes


def import_vm_from_file(
    src_path: str | Path,
    existing_names: list[str],
    cfg: AppConfig,
) -> tuple[bool, dict[str, Any] | str, bool, list[str]]:
    p = Path(expand_path(str(src_path)))
    if not p.is_file():
        return False, f"File not found: {p}", False, []
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        return False, f"Cannot read file: {exc}", False, []
    return import_vm_from_json(text, existing_names, cfg)
