"""Backend execution engine: env builder, DRY_RUN preview, QMP client, lifecycle,
per-VM logs, disk-sharing locks, and live health/safety warnings.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import AppConfig
from .scripts import get_script_spec, resolve_script_path
from .storage import create_nvram, find_ovmf_vars_template
from .units import (
    expand_path,
    host_arch_normalized,
    read_host_cpus,
    read_host_memory_mb,
    size_to_mb,
)

SANDBOX_FLAGS: dict[str, list[str]] = {
    "off": [],
    # Safe seccomp baseline: compatible with virgl_render_server (Venus), PipeWire, and iothreads.
    "on": ["-sandbox", "on,obsolete=deny,elevateprivileges=deny"],
    # Strict blocks spawning helper processes (e.g. virgl_render_server) and resourcecontrol syscalls.
    "strict": ["-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny"],
}


def qmp_socket_path(vm_id: str, cfg: AppConfig) -> Path:
    return Path(cfg.run_dir) / f"{vm_id}.qmp"


def pid_file_path(vm_id: str, cfg: AppConfig) -> Path:
    return Path(cfg.run_dir) / f"{vm_id}.pid"


def log_file_path(vm_id: str, cfg: AppConfig) -> Path:
    return Path(cfg.log_dir) / f"{vm_id}.log"


def attached_disk_paths(vm: dict[str, Any]) -> list[str]:
    """Return canonical realpaths of all block disks attached to a VM."""
    raw_paths: list[str] = []
    for k in ("disk", "disk2", "usb_disk"):
        v = str(vm.get(k) or "").strip()
        if v:
            raw_paths.append(v)
    for ep in vm.get("extra_disks") or []:
        if str(ep).strip():
            raw_paths.append(str(ep).strip())
    out: list[str] = []
    seen: set[str] = set()
    for p in raw_paths:
        rp = os.path.realpath(expand_path(p))
        if rp not in seen:
            seen.add(rp)
            out.append(rp)
    return out


def build_env_vars(
    vm: dict[str, Any],
    cfg: AppConfig,
    dry_run: bool = False,
) -> dict[str, str]:
    """Build only the environment variables supported by the VM's template script."""
    spec = get_script_spec(str(vm.get("script_id") or ""))
    supported = spec.supported_vars if spec else None

    def _put(env: dict[str, str], key: str, value: str) -> None:
        if supported is None or key in supported:
            env[key] = value

    def _b(val: Any) -> str:
        return "true" if val else "false"

    env: dict[str, str] = {}
    _put(env, "NAME", str(vm.get("name") or "vm"))
    if vm.get("uuid"):
        _put(env, "UUID", str(vm["uuid"]))
    if vm.get("disk"):
        _put(env, "DISK", expand_path(str(vm["disk"])))
    if vm.get("disk_size"):
        _put(env, "DISK_SIZE", str(vm["disk_size"]))
    if vm.get("vars"):
        _put(env, "VARS", expand_path(str(vm["vars"])))
    if vm.get("iso"):
        _put(env, "ISO", expand_path(str(vm["iso"])))
    if vm.get("virtio_iso"):
        _put(env, "VIRTIO_ISO", expand_path(str(vm["virtio_iso"])))

    extras = [expand_path(str(p)) for p in (vm.get("extra_disks") or []) if str(p).strip()]
    if extras:
        _put(env, "EXTRA_DISKS", ":".join(extras))
        _put(env, "EXTRA_DISK_SIZE", str(vm.get("extra_disk_size") or "32G"))

    if vm.get("disk2"):
        _put(env, "DISK2", expand_path(str(vm["disk2"])))
        _put(env, "DISK2_SIZE", str(vm.get("disk2_size") or "50G"))
    if vm.get("usb_disk"):
        _put(env, "USB_DISK", expand_path(str(vm["usb_disk"])))
        _put(env, "USB_SIZE", str(vm.get("usb_size") or "16G"))
    if vm.get("boot"):
        _put(env, "BOOT", str(vm["boot"]))

    _put(env, "CPUS", str(int(vm.get("cpus") or 4)))
    _put(env, "RAM", str(vm.get("ram") or "4G"))
    _put(env, "VIRTIO", _b(vm.get("virtio", True)))
    _put(env, "GPU3D", _b(vm.get("gpu3d", True)))
    _put(env, "VENUS", _b(vm.get("venus", False)))
    _put(env, "GPU_MEM", str(vm.get("gpu_mem") or "1G"))
    _put(env, "RES_X", str(int(vm.get("res_x") or 1920)))
    _put(env, "RES_Y", str(int(vm.get("res_y") or 1080)))

    display_ui = str(vm.get("display_ui") or "sdl")
    if spec and not spec.supports_display_none and display_ui == "none":
        display_ui = "sdl"
    _put(env, "DISPLAY_UI", display_ui)
    _put(env, "FULLSCREEN", _b(vm.get("fullscreen", False)))
    _put(env, "MOUSE", str(vm.get("mouse") or "tablet"))
    _put(env, "SHOW_CURSOR", _b(vm.get("show_cursor", True)))
    _put(env, "XWAYLAND", _b(vm.get("xwayland", False)))
    _put(env, "WARP_FIX", _b(vm.get("warp_fix", True)))
    _put(env, "AUDIO", str(vm.get("audio") or "pipewire"))
    _put(env, "SOUND", str(vm.get("sound") or "hda"))
    _put(env, "NET", _b(vm.get("net", True)))

    if vm.get("ssh_port"):
        _put(env, "SSH_PORT", str(vm["ssh_port"]))
    if vm.get("rdp_port"):
        _put(env, "RDP_PORT", str(vm["rdp_port"]))
    if vm.get("accel"):
        _put(env, "ACCEL", str(vm["accel"]))
    if spec and spec.supports_tpm_toggle:
        _put(env, "TPM", _b(vm.get("tpm", False)))

    # Firmware overrides
    if spec:
        if spec.firmware_mode == "ovmf_dir":
            ovmf = expand_path(str(vm.get("ovmf_dir") or ""))
            if not ovmf:
                ovmf = cfg.ovmf_secboot_dir if (spec.requires_secboot or vm.get("secboot")) else cfg.ovmf_dir
            if ovmf:
                _put(env, "OVMF_DIR", ovmf)
        elif spec.firmware_mode == "fw_pair":
            if vm.get("fw_code"):
                _put(env, "FW_CODE", expand_path(str(vm["fw_code"])))
            if vm.get("fw_vars"):
                _put(env, "FW_VARS", expand_path(str(vm["fw_vars"])))
        elif spec.firmware_mode == "uboot":
            ub = expand_path(str(vm.get("uboot_path") or vm.get("fw_code") or ""))
            if ub:
                _put(env, "FW_CODE", ub)
                if spec.arch == "arm64":
                    _put(env, "UBOOT_ARM64", ub)
                elif spec.arch == "arm32":
                    _put(env, "UBOOT_ARM32", ub)

    _put(env, "DRY_RUN", "true" if dry_run else "false")

    # User-supplied custom env vars always win (except DRY_RUN during preview)
    for k, v in (vm.get("extra_env") or {}).items():
        ks = str(k).strip()
        if not ks:
            continue
        if dry_run and ks == "DRY_RUN":
            continue
        env[ks] = str(v)

    return env


def build_extra_qemu_args(
    vm: dict[str, Any],
    cfg: AppConfig,
    include_qmp: bool = True,
) -> tuple[bool, list[str] | str]:
    """Build trailing QEMU CLI arguments passed through the script's `"$@"`."""
    args: list[str] = []
    if include_qmp:
        sock = qmp_socket_path(vm["id"], cfg)
        args.extend(["-qmp", f"unix:{sock},server,nowait"])
    if vm.get("temporary"):
        args.append("-snapshot")
    if vm.get("no_shutdown"):
        args.append("-no-shutdown")
    if vm.get("start_paused"):
        args.append("-S")
    sandbox = str(vm.get("sandbox") or "off")
    args.extend(SANDBOX_FLAGS.get(sandbox, []))

    raw_extra = str(vm.get("extra_flags") or "").strip()
    if raw_extra:
        try:
            args.extend(shlex.split(raw_extra))
        except ValueError as exc:
            return False, f"Invalid extra QEMU flags syntax: {exc}"
    return True, args


def format_shell_invocation(script_path: Path, env_vars: dict[str, str], extra_args: list[str]) -> str:
    parts = [f"{k}={shlex.quote(v)}" for k, v in env_vars.items()]
    parts.append(shlex.quote(str(script_path)))
    parts.extend(shlex.quote(a) for a in extra_args)
    return " \\\n  ".join(parts)


def dry_run_command(vm: dict[str, Any], cfg: AppConfig) -> tuple[bool, str, str]:
    """Run the script with DRY_RUN=true.

    Returns (ok, expanded_qemu_cmd_or_error, script_invocation).
    """
    script_path = resolve_script_path(vm, cfg.scripts_dir)
    env_vars = build_env_vars(vm, cfg, dry_run=True)
    ok_args, extra_args = build_extra_qemu_args(vm, cfg, include_qmp=True)
    if not ok_args:
        return False, str(extra_args), ""
    invocation = format_shell_invocation(script_path, env_vars, list(extra_args))

    if not script_path.is_file():
        return False, f"Script not found: {script_path}", invocation

    full_env = os.environ.copy()
    full_env.update(env_vars)
    cmd = ["bash", str(script_path), *extra_args]
    try:
        proc = subprocess.run(cmd, env=full_env, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"DRY_RUN failed: {exc}", invocation

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip() or f"Script exited with {proc.returncode}"
        return False, err, invocation

    out = proc.stdout.strip()
    if proc.stderr.strip():
        out = f"{proc.stderr.strip()}\n\n{out}" if out else proc.stderr.strip()
    return True, out, invocation


# ---- QMP client ----

class QMPClient:
    def __init__(self, sock_path: Path | str, timeout: float = 2.0):
        self.sock_path = str(sock_path)
        self.timeout = timeout

    def execute(self, command: str, arguments: dict[str, Any] | None = None) -> tuple[bool, dict[str, Any] | str]:
        if not os.path.exists(self.sock_path):
            return False, "QMP socket not found"
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        try:
            sock.connect(self.sock_path)
            reader = sock.makefile("r", encoding="utf-8", errors="replace")
            # 1. Greeting
            greet = reader.readline()
            if not greet:
                return False, "Empty QMP greeting"
            # 2. Negotiate capabilities
            sock.sendall(b'{"execute":"qmp_capabilities"}\n')
            _read_qmp_reply(reader)
            # 3. Execute command
            payload: dict[str, Any] = {"execute": command}
            if arguments:
                payload["arguments"] = arguments
            sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
            reply = _read_qmp_reply(reader)
            if reply is None:
                return False, "No QMP response"
            if "error" in reply:
                return False, reply["error"].get("desc", str(reply["error"]))
            return True, reply
        except OSError as exc:
            return False, str(exc)
        finally:
            try:
                sock.close()
            except OSError:
                pass


def _read_qmp_reply(reader) -> dict[str, Any] | None:
    """Skip async QMP events until a `return` or `error` object arrives."""
    for _ in range(16):
        line = reader.readline()
        if not line:
            return None
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "return" in obj or "error" in obj:
            return obj
    return None


@dataclass
class VMRuntimeState:
    status: str = "stopped"   # "stopped" | "running" | "paused" | "unknown"
    pid: int | None = None
    qmp_status: str = ""


def _read_pid(vm_id: str, cfg: AppConfig) -> int | None:
    pf = pid_file_path(vm_id, cfg)
    if not pf.is_file():
        return None
    try:
        pid = int(pf.read_text(encoding="utf-8").strip())
        if pid > 0 and _pid_alive(pid):
            return pid
    except (OSError, ValueError):
        pass
    try:
        pf.unlink()
    except OSError:
        pass
    return None


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # Check zombie status via /proc/<pid>/stat
    try:
        stat_txt = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        rparen = stat_txt.rfind(")")
        if rparen != -1:
            state = stat_txt[rparen + 2:rparen + 3]
            if state == "Z":
                return False
    except OSError:
        pass
    return True


def get_vm_state(vm_id: str, cfg: AppConfig) -> VMRuntimeState:
    sock = qmp_socket_path(vm_id, cfg)
    pid = _read_pid(vm_id, cfg)
    if sock.exists():
        ok, reply = QMPClient(sock, timeout=min(cfg.qmp_timeout_sec, 0.4)).execute("query-status")
        if ok and isinstance(reply, dict):
            ret = reply.get("return") or {}
            qstat = str(ret.get("status") or "")
            running = bool(ret.get("running"))
            if running:
                return VMRuntimeState(status="running", pid=pid, qmp_status=qstat)
            return VMRuntimeState(status="paused", pid=pid, qmp_status=qstat)
        if pid is None:
            # Stale socket left over from a crash
            try:
                sock.unlink()
            except OSError:
                pass
    if pid is not None:
        return VMRuntimeState(status="running", pid=pid, qmp_status="no-qmp")
    return VMRuntimeState(status="stopped", pid=None, qmp_status="")


def find_disk_conflicts(
    vm: dict[str, Any],
    all_vms: list[dict[str, Any]],
    cfg: AppConfig,
) -> list[tuple[str, str]]:
    """Return list of (conflicting_vm_name, disk_path) for running VMs sharing a disk."""
    mine = set(attached_disk_paths(vm))
    if not mine:
        return []
    conflicts: list[tuple[str, str]] = []
    for other in all_vms:
        if other["id"] == vm["id"]:
            continue
        state = get_vm_state(other["id"], cfg)
        if state.status == "stopped":
            continue
        for dp in attached_disk_paths(other):
            if dp in mine:
                conflicts.append((other["name"], dp))
    return conflicts


def _prepare_launch(
    vm: dict[str, Any],
    all_vms: list[dict[str, Any]],
    cfg: AppConfig,
) -> tuple[bool, dict[str, Any] | str]:
    """Validate locks, firmware/NVRAM, script path, env vars, and extra QEMU args."""
    state = get_vm_state(vm["id"], cfg)
    if state.status != "stopped":
        return False, f"'{vm['name']}' is already {state.status}."

    conflicts = find_disk_conflicts(vm, all_vms, cfg)
    if conflicts:
        other_name, disk_p = conflicts[0]
        return False, f"Disk already in use by running VM '{other_name}': {disk_p}"

    spec = get_script_spec(str(vm.get("script_id") or ""))
    script_path = resolve_script_path(vm, cfg.scripts_dir)
    if not script_path.is_file():
        return False, f"Script not found: {script_path}"

    # Validate Secure Boot VARS suffix before launch
    if spec and spec.requires_secboot and vm.get("vars"):
        if not str(vm["vars"]).endswith("_secboot.fd"):
            return False, "Secure Boot VARS must end in _secboot.fd."

    # Auto-create UEFI NVRAM when enabled and missing
    if cfg.auto_create_nvram and spec and spec.requires_vars and vm.get("vars"):
        vp = expand_path(str(vm["vars"]))
        if not os.path.exists(vp):
            if find_ovmf_vars_template(vm, cfg):
                secb = bool(vm.get("secboot") or spec.requires_secboot or vp.endswith("_secboot.fd"))
                ok_nv, msg_nv = create_nvram(vp, vm, cfg, secboot=secb)
                if not ok_nv:
                    return False, f"Auto NVRAM failed: {msg_nv}"

    # Ensure target disk directory exists so scripts can auto-create missing disks
    if vm.get("disk"):
        Path(expand_path(str(vm["disk"]))).parent.mkdir(parents=True, exist_ok=True)
    if vm.get("vars"):
        Path(expand_path(str(vm["vars"]))).parent.mkdir(parents=True, exist_ok=True)

    env_vars = build_env_vars(vm, cfg, dry_run=False)
    ok_args, extra_args = build_extra_qemu_args(vm, cfg, include_qmp=True)
    if not ok_args:
        return False, str(extra_args)

    # Clear stale socket before launch
    sock = qmp_socket_path(vm["id"], cfg)
    sock.parent.mkdir(parents=True, exist_ok=True)
    if sock.exists():
        try:
            sock.unlink()
        except OSError:
            pass

    full_env = os.environ.copy()
    full_env.update(env_vars)
    return True, {
        "script_path": script_path,
        "env_vars": env_vars,
        "full_env": full_env,
        "extra_args": list(extra_args),
        "sock": sock,
    }


def start_vm(
    vm: dict[str, Any],
    all_vms: list[dict[str, Any]],
    cfg: AppConfig,
) -> tuple[bool, str]:
    ok_prep, prep = _prepare_launch(vm, all_vms, cfg)
    if not ok_prep or not isinstance(prep, dict):
        return False, str(prep)

    script_path = prep["script_path"]
    env_vars = prep["env_vars"]
    full_env = prep["full_env"]
    extra_args = prep["extra_args"]

    log_path = log_file_path(vm["id"], cfg)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        f"\n===== START {vm['name']} ({time.strftime('%Y-%m-%d %H:%M:%S')}) =====\n"
        f"CMD: {format_shell_invocation(script_path, env_vars, extra_args)}\n"
        f"------------------------------------------------------------\n"
    )

    with open(log_path, "a", encoding="utf-8") as log_fh:
        log_fh.write(header)
        log_fh.flush()
        proc = subprocess.Popen(
            ["bash", str(script_path), *extra_args],
            env=full_env,
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )

    pid_file_path(vm["id"], cfg).write_text(f"{proc.pid}\n", encoding="utf-8")

    # Wait briefly to catch immediate script errors (bad env, missing ISO, no /dev/kvm)
    time.sleep(0.35)
    rc = proc.poll()
    if rc is not None:
        try:
            pid_file_path(vm["id"], cfg).unlink()
        except OSError:
            pass
        tail = read_log_tail(vm["id"], cfg, lines=6).strip()
        last = tail.splitlines()[-1] if tail else f"exited with code {rc}"
        return False, f"Failed to start '{vm['name']}': {last}"

    mode_note = " (temporary -snapshot)" if vm.get("temporary") else ""
    return True, f"Started '{vm['name']}' (PID {proc.pid}){mode_note}."


def run_vm_in_tty(
    vm: dict[str, Any],
    all_vms: list[dict[str, Any]],
    cfg: AppConfig,
) -> tuple[bool, str]:
    """Run a VM attached directly to the current TTY (for DISPLAY_UI=none text mode)."""
    ok_prep, prep = _prepare_launch(vm, all_vms, cfg)
    if not ok_prep or not isinstance(prep, dict):
        return False, str(prep)

    script_path = prep["script_path"]
    full_env = prep["full_env"]
    extra_args = prep["extra_args"]
    sock = prep["sock"]

    proc = subprocess.Popen(["bash", str(script_path), *extra_args], env=full_env)
    pid_file_path(vm["id"], cfg).write_text(f"{proc.pid}\n", encoding="utf-8")
    try:
        rc = proc.wait()
    finally:
        for p in (pid_file_path(vm["id"], cfg), sock):
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
    if rc == 0:
        return True, f"TTY session for '{vm['name']}' ended."
    return False, f"TTY session for '{vm['name']}' exited with code {rc}."


def shutdown_vm(vm: dict[str, Any], cfg: AppConfig) -> tuple[bool, str]:
    state = get_vm_state(vm["id"], cfg)
    if state.status == "stopped":
        return False, f"'{vm['name']}' is already stopped."
    sock = qmp_socket_path(vm["id"], cfg)
    ok, res = QMPClient(sock, timeout=cfg.qmp_timeout_sec).execute("system_powerdown")
    if ok:
        return True, f"Sent ACPI shutdown (system_powerdown) to '{vm['name']}'."
    return False, f"ACPI shutdown failed: {res} (try force stop)."


def force_stop_vm(vm: dict[str, Any], cfg: AppConfig) -> tuple[bool, str]:
    state = get_vm_state(vm["id"], cfg)
    if state.status == "stopped":
        return False, f"'{vm['name']}' is already stopped."
    sock = qmp_socket_path(vm["id"], cfg)
    ok, _ = QMPClient(sock, timeout=cfg.qmp_timeout_sec).execute("quit")
    if ok:
        time.sleep(0.25)
    # Fallback signals if still alive
    pid = state.pid or _read_pid(vm["id"], cfg)
    if pid and _pid_alive(pid):
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except OSError:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        for _ in range(10):
            if not _pid_alive(pid):
                break
            time.sleep(0.1)
        if _pid_alive(pid):
            try:
                os.killpg(os.getpgid(pid), signal.SIGKILL)
            except OSError:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
    for p in (pid_file_path(vm["id"], cfg), sock):
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
    return True, f"Force-stopped '{vm['name']}'."


def pause_resume_vm(vm: dict[str, Any], cfg: AppConfig) -> tuple[bool, str]:
    state = get_vm_state(vm["id"], cfg)
    if state.status == "stopped":
        return False, f"'{vm['name']}' is stopped."
    sock = qmp_socket_path(vm["id"], cfg)
    if state.status == "paused":
        ok, res = QMPClient(sock, timeout=cfg.qmp_timeout_sec).execute("cont")
        return (True, f"Resumed '{vm['name']}'.") if ok else (False, f"Resume failed: {res}")
    ok, res = QMPClient(sock, timeout=cfg.qmp_timeout_sec).execute("stop")
    return (True, f"Paused '{vm['name']}'.") if ok else (False, f"Pause failed: {res}")


def reboot_vm(vm: dict[str, Any], cfg: AppConfig) -> tuple[bool, str]:
    state = get_vm_state(vm["id"], cfg)
    if state.status == "stopped":
        return False, f"'{vm['name']}' is stopped."
    sock = qmp_socket_path(vm["id"], cfg)
    ok, res = QMPClient(sock, timeout=cfg.qmp_timeout_sec).execute("system_reset")
    return (True, f"Sent reset to '{vm['name']}'.") if ok else (False, f"Reset failed: {res}")


def read_log_tail(vm_id: str, cfg: AppConfig, lines: int = 200) -> str:
    lp = log_file_path(vm_id, cfg)
    if not lp.is_file():
        return "(No log output yet for this VM.)"
    try:
        content = lp.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"(Cannot read log: {exc})"
    all_lines = content.splitlines()
    return "\n".join(all_lines[-lines:]) if all_lines else "(Log file is empty.)"


def clear_log(vm_id: str, cfg: AppConfig) -> bool:
    lp = log_file_path(vm_id, cfg)
    try:
        lp.parent.mkdir(parents=True, exist_ok=True)
        lp.write_text("", encoding="utf-8")
        return True
    except OSError:
        return False


def collect_warnings(
    vm: dict[str, Any],
    all_vms: list[dict[str, Any]],
    cfg: AppConfig,
) -> list[str]:
    """Compute non-blocking, actionable warnings for the selected VM."""
    warns: list[str] = []
    spec = get_script_spec(str(vm.get("script_id") or ""))
    script_path = resolve_script_path(vm, cfg.scripts_dir)

    if not script_path.is_file():
        warns.append(f"Script missing: {script_path}")

    # QEMU binary
    if spec and not shutil.which(spec.qemu_bin):
        warns.append(f"Missing binary: {spec.qemu_bin}")

    # KVM access
    needs_kvm = bool(spec and (not spec.supports_accel or vm.get("accel") == "kvm"))
    is_native = bool(spec and spec.arch == host_arch_normalized())
    if not os.path.exists("/dev/kvm"):
        if needs_kvm:
            warns.append("No /dev/kvm found (enable SVM/VT-x in BIOS/UEFI).")
    elif not os.access("/dev/kvm", os.W_OK):
        warns.append("No write access to /dev/kvm (add user to kvm group & relogin).")

    # Emulation warning
    if spec and spec.arch != host_arch_normalized() and spec.arch != "x86":
        warns.append(f"Non-native arch ({spec.arch} on {host_arch_normalized()}): TCG emulation will be slow.")

    # Host RAM
    avail_mb, total_mb = read_host_memory_mb()
    req_mb = size_to_mb(str(vm.get("ram") or "4G"))
    if avail_mb > 0 and req_mb > avail_mb:
        warns.append(f"RAM {vm.get('ram')} exceeds free host RAM ({avail_mb} MiB free / {total_mb} MiB total).")
    elif total_mb > 0 and req_mb > total_mb:
        warns.append(f"RAM {vm.get('ram')} exceeds total host RAM ({total_mb} MiB).")

    # Host CPUs
    host_cpus = read_host_cpus()
    if int(vm.get("cpus") or 1) > host_cpus:
        warns.append(f"vCPUs ({vm.get('cpus')}) exceed host threads ({host_cpus}).")

    # Missing ISOs
    iso = expand_path(str(vm.get("iso") or ""))
    if iso and not os.path.isfile(iso):
        warns.append(f"Missing ISO: {iso}")
    viso = expand_path(str(vm.get("virtio_iso") or ""))
    if viso and not os.path.isfile(viso):
        warns.append(f"Missing VIRTIO_ISO: {viso}")

    # Disks
    if not vm.get("disk"):
        warns.append("Primary DISK path is empty.")
    elif not str(vm["disk"]).lower().endswith((".qcow2", ".raw")):
        warns.append("DISK should end in .qcow2 or .raw.")
    elif not os.path.exists(expand_path(str(vm["disk"]))):
        warns.append(f"DISK does not exist yet (will be created as {vm.get('disk_size', '32G')} on start).")

    # Extra disks limit
    extra_disks = vm.get("extra_disks") or []
    if spec:
        lim = spec.max_extra_disks if vm.get("virtio", True) else spec.max_extra_disks_no_virtio
        if lim is not None and len(extra_disks) > lim:
            warns.append(f"Too many EXTRA_DISKS ({len(extra_disks)} > limit {lim} for this script/mode).")
    for ed in extra_disks:
        if not str(ed).lower().endswith((".qcow2", ".raw")):
            warns.append(f"Extra disk must end in .qcow2 or .raw: {ed}")

    # Running disk conflicts
    for other_name, dp in find_disk_conflicts(vm, all_vms, cfg):
        warns.append(f"Disk conflict with running VM '{other_name}': {dp}")

    # UEFI / Secure Boot / TPM checks
    if spec and spec.requires_vars:
        vp = expand_path(str(vm.get("vars") or ""))
        if not vp:
            warns.append("VARS path required for UEFI.")
        elif spec.requires_secboot and not vp.endswith("_secboot.fd"):
            warns.append("Secure Boot VARS must end in _secboot.fd.")
        elif vp and not os.path.exists(vp):
            warns.append("VARS file missing (will be auto-created on start if template exists).")
        if spec.requires_secboot and not shutil.which("virt-fw-vars") and not (vp and os.path.exists(vp)):
            warns.append("Missing virt-fw-vars (install virt-firmware for Secure Boot NVRAM).")
        if spec.firmware_mode == "ovmf_dir":
            od = expand_path(str(vm.get("ovmf_dir") or (cfg.ovmf_secboot_dir if spec.requires_secboot else cfg.ovmf_dir)))
            code_name = "OVMF_CODE.secboot.4m.fd" if spec.requires_secboot else "OVMF_CODE.4m.fd"
            if not os.path.isfile(os.path.join(od, code_name)):
                warns.append(f"Missing firmware: {os.path.join(od, code_name)}")
        if spec.requires_secboot and int(vm.get("cpus") or 1) < spec.min_cpus:
            warns.append(f"Script requires at least {spec.min_cpus} CPUs.")
        if (spec.has_always_tpm or (spec.supports_tpm_toggle and vm.get("tpm"))) and not shutil.which("swtpm"):
            warns.append("TPM enabled but swtpm not found in PATH.")

    if spec and not spec.supports_display_none and vm.get("display_ui") == "none":
        warns.append("This script does not support DISPLAY_UI=none (will use sdl).")
    elif spec and spec.os_family == "Windows" and vm.get("display_ui") == "none":
        warns.append("Text mode (DISPLAY_UI=none) is serial-only; Windows guests normally need sdl/gtk.")
    elif vm.get("display_ui") == "none":
        warns.append("Text mode ON (DISPLAY_UI=none): launches in your TTY (Ctrl+A X quits, Ctrl+A C monitor).")

    if vm.get("temporary"):
        warns.append("Temporary mode ON (-snapshot): disk changes discarded on shutdown.")

    if vm.get("secboot") and spec and not spec.requires_secboot:
        warns.append("Script does not enable Secure Boot SMM; switch to Win11 Secure Boot script for full Secure Boot.")

    if vm.get("tpm") and spec and not (spec.has_always_tpm or spec.supports_tpm_toggle):
        warns.append("Script does not manage swtpm; TPM toggle only applies to Win11 SecBoot / Win ARM64 scripts (or pass extra QEMU flags).")

    if vm.get("net_restrict") and vm.get("net"):
        warns.append("Net restrict note: scripts hardcode -netdev user; set NET=false for full offline isolation.")

    if is_native and vm.get("gpu3d") and not os.path.exists("/dev/dri"):
        warns.append("GPU3D enabled but /dev/dri not found (consider GPU3D=false).")

    if vm.get("sandbox") == "strict" and (vm.get("gpu3d") or vm.get("venus") or vm.get("audio") != "none"):
        warns.append("Sandbox=strict blocks spawn/resourcecontrol; can hang Venus/GPU3D/PipeWire at boot (use on or off).")

    return warns
