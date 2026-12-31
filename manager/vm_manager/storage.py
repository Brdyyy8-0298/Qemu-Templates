"""Disk management (qemu-img), UEFI NVRAM creation, and safe VM cloning."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .config import AppConfig, normalize_vm
from .scripts import get_script_spec
from .units import expand_path, generate_uuid, make_unique_name, normalize_qemu_disk_size, parse_size_bytes


def ensure_secboot_suffix(path_str: str) -> str:
    """Ensure Secure Boot NVRAM path ends in `_secboot.fd`."""
    s = str(path_str or "").strip()
    if not s:
        return s
    if s.endswith("_secboot.fd"):
        return s
    if s.endswith(".fd"):
        return s[:-3] + "_secboot.fd"
    return s + "_secboot.fd"


def tpm_dir_for_vars(vars_path: str) -> str:
    s = str(vars_path or "").strip()
    if not s:
        return ""
    base = s[:-3] if s.endswith(".fd") else s
    return base + ".tpm"


def uuid_file_for_vm(vm: dict[str, Any]) -> str:
    spec = get_script_spec(str(vm.get("script_id") or ""))
    if spec and spec.uuid_anchor == "vars" and vm.get("vars"):
        v = str(vm["vars"])
        return (v[:-3] if v.endswith(".fd") else v) + ".uuid"
    if vm.get("disk"):
        d = str(vm["disk"])
        root, _ext = os.path.splitext(d)
        return root + ".uuid"
    return ""


def disk_format_from_path(path_str: str) -> str:
    return "raw" if str(path_str or "").lower().endswith(".raw") else "qcow2"


def qemu_img_info(path_str: str) -> tuple[bool, dict[str, Any] | str]:
    path = Path(expand_path(path_str))
    if not path.exists():
        return False, f"Disk not found: {path}"
    if not shutil.which("qemu-img"):
        return False, "qemu-img not found in PATH."
    proc = subprocess.run(
        ["qemu-img", "info", "--output=json", str(path)],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip() or "qemu-img info failed"
    try:
        return True, json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return False, f"Failed to parse qemu-img output: {exc}"


def create_disk(path_str: str, size: str, fmt: str | None = None, overwrite: bool = False) -> tuple[bool, str]:
    path = Path(expand_path(path_str))
    ok_size, norm_size = normalize_qemu_disk_size(size)
    if not ok_size:
        return False, norm_size
    disk_fmt = (fmt or disk_format_from_path(str(path))).lower()
    if disk_fmt not in ("qcow2", "raw"):
        return False, "Disk format must be qcow2 or raw."
    if not str(path).lower().endswith(f".{disk_fmt}"):
        path = Path(f"{path}.{disk_fmt}")
    if path.exists() and not overwrite:
        return False, f"Disk already exists: {path}"
    if not shutil.which("qemu-img"):
        return False, "qemu-img not found in PATH."
    path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["qemu-img", "create", "-f", disk_fmt, str(path), norm_size],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip() or "qemu-img create failed"
    return True, str(path)


def check_resize_is_shrink(path_str: str, new_size: str) -> tuple[bool, int, int, str]:
    """Return (is_shrink, current_bytes, target_bytes, error_msg)."""
    ok_sz, target_bytes = parse_size_bytes(new_size, default_unit="G")
    if not ok_sz:
        return False, 0, 0, str(target_bytes)
    ok_info, info = qemu_img_info(path_str)
    if not ok_info:
        return False, 0, int(target_bytes), str(info)
    cur_bytes = int(info.get("virtual-size") or 0)
    return int(target_bytes) < cur_bytes, cur_bytes, int(target_bytes), ""


def resize_disk(path_str: str, new_size: str, allow_shrink: bool = False) -> tuple[bool, str]:
    path = Path(expand_path(path_str))
    ok_sz, norm_size = normalize_qemu_disk_size(new_size)
    if not ok_sz:
        return False, norm_size
    is_shrink, cur_b, target_b, err = check_resize_is_shrink(str(path), norm_size)
    if err:
        return False, err
    if is_shrink and not allow_shrink:
        return False, "Shrinking a disk can cause data loss; confirmation required."
    cmd = ["qemu-img", "resize"]
    if is_shrink:
        cmd.append("--shrink")
    cmd.extend([str(path), norm_size])
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip() or "qemu-img resize failed"
    return True, f"Resized {path.name} to {norm_size}."


def find_ovmf_vars_template(vm: dict[str, Any], cfg: AppConfig) -> str:
    spec = get_script_spec(str(vm.get("script_id") or ""))
    if vm.get("fw_vars"):
        cand = expand_path(str(vm["fw_vars"]))
        if os.path.isfile(cand):
            return cand
    if spec and spec.firmware_mode == "fw_pair":
        candidates: list[str] = []
        if spec.arch == "arm64":
            candidates = [
                "/usr/share/AAVMF/AAVMF_VARS.fd",
                "/usr/share/edk2/aarch64/vars-template-pflash.raw",
                "/usr/share/qemu/edk2-arm-vars.fd",
            ]
        elif spec.arch == "arm32":
            candidates = [
                "/usr/share/AAVMF/AAVMF32_VARS.fd",
                "/usr/share/edk2/arm/vars-template-pflash.raw",
                "/usr/share/qemu/edk2-arm-vars.fd",
            ]
        elif spec.arch == "x86":
            candidates = [
                "/usr/share/qemu/edk2-i386-vars.fd",
                "/usr/share/OVMF/OVMF32_VARS_4M.fd",
                "/usr/share/edk2/ia32/OVMF_VARS.4m.fd",
            ]
        for c in candidates:
            if os.path.isfile(c):
                return c
        return ""
    ovmf_dir = expand_path(str(vm.get("ovmf_dir") or (cfg.ovmf_secboot_dir if vm.get("secboot") else cfg.ovmf_dir)))
    cand = os.path.join(ovmf_dir, "OVMF_VARS.4m.fd")
    if os.path.isfile(cand):
        return cand
    return ""


def create_nvram(
    dest_path: str,
    vm: dict[str, Any],
    cfg: AppConfig,
    secboot: bool = False,
    overwrite: bool = False,
) -> tuple[bool, str]:
    dest = ensure_secboot_suffix(expand_path(dest_path)) if secboot else expand_path(dest_path)
    if not dest:
        return False, "NVRAM path cannot be empty."
    if os.path.exists(dest) and not overwrite:
        return False, f"NVRAM already exists: {dest}"
    src = find_ovmf_vars_template(vm, cfg)
    if not src:
        return False, "UEFI VARS template not found. Set ovmf_dir or fw_vars in config/VM."
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    if secboot:
        if not shutil.which("virt-fw-vars"):
            return False, "virt-fw-vars not found (install virt-firmware for Secure Boot key enrollment)."
        proc = subprocess.run(
            [
                "virt-fw-vars",
                "--input", src,
                "--output", dest,
                "--enroll-redhat",
                "--microsoft-db", "all",
                "--microsoft-kek", "all",
                "--secure-boot",
            ],
            capture_output=True, text=True, check=False,
        )
        if proc.returncode != 0:
            return False, (proc.stderr or proc.stdout).strip() or "virt-fw-vars failed"
    else:
        shutil.copyfile(src, dest)
    try:
        os.chmod(dest, 0o644)
    except OSError:
        pass
    return True, dest


def _copy_file_reflink(src: str, dst: str) -> None:
    """Fast copy preferring CoW reflink on btrfs/xfs, falling back to shutil.copy2."""
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    if shutil.which("cp"):
        proc = subprocess.run(["cp", "--reflink=auto", "--", src, dst], capture_output=True, check=False)
        if proc.returncode == 0:
            return
    shutil.copy2(src, dst)


def clone_vm(
    src_vm: dict[str, Any],
    existing_names: list[str],
    cfg: AppConfig,
    new_name: str | None = None,
    copy_files: bool = True,
) -> tuple[bool, dict[str, Any] | str]:
    """Clone a VM with its own disk(s), NVRAM, UUID, and TPM state."""
    cloned = copy.deepcopy(src_vm)
    cloned["id"] = f"vm_{generate_uuid()[:8]}"
    cloned["uuid"] = generate_uuid()
    cloned["name"] = make_unique_name(new_name or f"{src_vm['name']}-clone", existing_names)
    from datetime import datetime, timezone
    cloned["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    vm_dir = Path(cfg.vm_dir)
    if copy_files:
        vm_dir.mkdir(parents=True, exist_ok=True)

    def _clone_disk(orig_path: str, tag: str) -> str:
        if not orig_path:
            return ""
        p = Path(expand_path(orig_path))
        ext = p.suffix or f".{cloned.get('disk_format', 'qcow2')}"
        dest = vm_dir / f"{cloned['name']}{tag}{ext}"
        counter = 2
        while dest.exists():
            dest = vm_dir / f"{cloned['name']}{tag}-{counter}{ext}"
            counter += 1
        if copy_files and p.is_file():
            _copy_file_reflink(str(p), str(dest))
        return str(dest)

    try:
        cloned["disk"] = _clone_disk(src_vm.get("disk", ""), "")
        new_extras: list[str] = []
        for idx, ep in enumerate(src_vm.get("extra_disks") or []):
            new_extras.append(_clone_disk(ep, f"-data{idx + 1}"))
        cloned["extra_disks"] = new_extras
        if src_vm.get("disk2"):
            cloned["disk2"] = _clone_disk(src_vm["disk2"], "-disk2")
        if src_vm.get("usb_disk"):
            cloned["usb_disk"] = _clone_disk(src_vm["usb_disk"], "-usb")

        src_vars = expand_path(str(src_vm.get("vars") or ""))
        if src_vars:
            is_sb = bool(src_vm.get("secboot")) or src_vars.endswith("_secboot.fd")
            suffix = "_secboot.fd" if is_sb else ".fd"
            dest_vars = vm_dir / f"OVMF_VARS_{cloned['name']}{suffix}"
            if copy_files and os.path.isfile(src_vars):
                shutil.copy2(src_vars, dest_vars)
                try:
                    os.chmod(dest_vars, 0o644)
                except OSError:
                    pass
            cloned["vars"] = str(dest_vars)

            # Clone TPM state directory next to VARS so clones never share TPM state
            src_tpm = tpm_dir_for_vars(src_vars)
            dest_tpm = tpm_dir_for_vars(str(dest_vars))
            if copy_files and src_tpm and os.path.isdir(src_tpm):
                if os.path.exists(dest_tpm):
                    shutil.rmtree(dest_tpm)
                shutil.copytree(src_tpm, dest_tpm)
    except OSError as exc:
        return False, f"Clone failed: {exc}"

    return True, normalize_vm(cloned, cfg)


def collect_vm_files(vm: dict[str, Any]) -> list[str]:
    """Return all existing files/dirs associated with a VM (disks, NVRAM, uuid, tpm)."""
    candidates: list[str] = []
    for k in ("disk", "disk2", "usb_disk", "vars"):
        val = expand_path(str(vm.get(k) or ""))
        if val:
            candidates.append(val)
    for ep in vm.get("extra_disks") or []:
        val = expand_path(str(ep))
        if val:
            candidates.append(val)
    uf = uuid_file_for_vm(vm)
    if uf:
        candidates.append(expand_path(uf))
    if vm.get("vars"):
        td = tpm_dir_for_vars(str(vm["vars"]))
        if td:
            candidates.append(expand_path(td))
    # Deduplicate preserving order, keep existing only
    seen: set[str] = set()
    existing: list[str] = []
    for c in candidates:
        if c not in seen and os.path.exists(c):
            seen.add(c)
            existing.append(c)
    return existing


def delete_vm_files(paths: list[str]) -> tuple[list[str], list[str]]:
    deleted: list[str] = []
    errors: list[str] = []
    for raw in paths:
        p = expand_path(raw)
        try:
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
                deleted.append(p)
            elif os.path.exists(p) or os.path.islink(p):
                os.unlink(p)
                deleted.append(p)
        except OSError as exc:
            errors.append(f"{p}: {exc}")
    return deleted, errors
