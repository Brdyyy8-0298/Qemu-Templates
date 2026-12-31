"""Tests for backend env filtering, DRY_RUN command generation, locks, and QMP lifecycle."""

import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vm_manager.backend import (
    QMPClient,
    attached_disk_paths,
    build_env_vars,
    build_extra_qemu_args,
    collect_warnings,
    dry_run_command,
    find_disk_conflicts,
    qmp_socket_path,
)
from vm_manager.config import AppConfig, build_default_vm, load_app_config
from vm_manager.scripts import default_repo_root


def _temp_cfg(tmp: str) -> AppConfig:
    cfg = load_app_config(Path(tmp) / "config.toml", create_if_missing=True)
    cfg.scripts_dir = str(default_repo_root())
    cfg.vm_dir = str(Path(tmp) / "vms")
    cfg.iso_dir = str(Path(tmp) / "isos")
    cfg.log_dir = str(Path(tmp) / "logs")
    cfg.run_dir = str(Path(tmp) / "run")
    Path(cfg.vm_dir).mkdir(parents=True, exist_ok=True)
    Path(cfg.iso_dir).mkdir(parents=True, exist_ok=True)
    Path(cfg.log_dir).mkdir(parents=True, exist_ok=True)
    Path(cfg.run_dir).mkdir(parents=True, exist_ok=True)
    return cfg


class TestBackend(unittest.TestCase):
    def test_env_filtering_per_script(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = _temp_cfg(td)
            anyos = build_default_vm("linux-box", "anyos-x64-uefi", cfg)
            anyos["ssh_port"] = "2222"
            anyos["rdp_port"] = "3389"
            anyos["accel"] = "tcg"
            env = build_env_vars(anyos, cfg, dry_run=True)
            self.assertEqual(env["SSH_PORT"], "2222")
            self.assertNotIn("RDP_PORT", env)
            self.assertNotIn("ACCEL", env)
            self.assertEqual(env["DRY_RUN"], "true")
            self.assertTrue(env["UUID"])  # Must override hardcoded default in AnyOS_AMD64-UEFI.sh

            arm_win = build_default_vm("win-arm", "windows-arm64-uefi", cfg)
            arm_win["tpm"] = False
            env2 = build_env_vars(arm_win, cfg, dry_run=True)
            self.assertEqual(env2["TPM"], "false")
            self.assertNotIn("GPU3D", env2)
            self.assertNotIn("VENUS", env2)
            self.assertNotIn("OVMF_DIR", env2)

            xp = build_default_vm("winxp", "windows-x86-bios", cfg)
            xp["sound"] = "ac97"
            env3 = build_env_vars(xp, cfg, dry_run=True)
            self.assertEqual(env3["SOUND"], "ac97")
            self.assertNotIn("VARS", env3)

    def test_extra_qemu_args_security_and_temp(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = _temp_cfg(td)
            vm = build_default_vm("secvm", "anyos-x64-uefi", cfg)
            vm["temporary"] = True
            vm["sandbox"] = "on"
            vm["no_shutdown"] = True
            vm["extra_flags"] = "-cpu host,-hypervisor -rtc base=utc"
            ok, args = build_extra_qemu_args(vm, cfg, include_qmp=True)
            self.assertTrue(ok)
            self.assertIn("-qmp", args)
            self.assertIn("-snapshot", args)
            self.assertIn("-no-shutdown", args)
            self.assertIn("-sandbox", args)
            self.assertIn("on,obsolete=deny,elevateprivileges=deny", args)
            self.assertNotIn("spawn=deny", " ".join(args))
            self.assertIn("-cpu", args)
            self.assertIn("host,-hypervisor", args)

            vm["sandbox"] = "strict"
            ok_st, args_st = build_extra_qemu_args(vm, cfg, include_qmp=False)
            self.assertTrue(ok_st)
            self.assertIn("spawn=deny", " ".join(args_st))
            self.assertTrue(any("Sandbox=strict" in w for w in collect_warnings(vm, [vm], cfg)))

            vm["extra_flags"] = "'unterminated"
            ok_bad, err = build_extra_qemu_args(vm, cfg)
            self.assertFalse(ok_bad)
            self.assertIn("Invalid extra", str(err))

    def test_dry_run_real_scripts(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = _temp_cfg(td)
            for script_id in ("anyos-x64-uefi", "anyos-x64-bios", "windows11-x64-secboot", "windows-x86-bios"):
                vm = build_default_vm(f"t-{script_id}", script_id, cfg)
                ok, cmd_out, inv = dry_run_command(vm, cfg)
                self.assertTrue(ok, f"{script_id} failed DRY_RUN: {cmd_out}")
                self.assertIn("qemu-system-", cmd_out)
                self.assertIn("-qmp", cmd_out)
                self.assertIn("DRY_RUN=true", inv)

    def test_dry_run_text_mode_original_uefi_scripts(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = _temp_cfg(td)
            for script_id in ("anyos-x64-uefi", "windows-x64-uefi", "windows-x64-dual-uefi", "windows11-x64-secboot"):
                vm = build_default_vm(f"tty-{script_id}", script_id, cfg)
                vm["display_ui"] = "none"
                ok, cmd_out, _inv = dry_run_command(vm, cfg)
                self.assertTrue(ok, f"{script_id} text mode failed: {cmd_out}")
                self.assertIn("-display none", cmd_out)
                self.assertIn("-serial mon:stdio", cmd_out)
                self.assertNotIn("-monitor stdio", cmd_out)

    def test_warnings_secboot_and_missing_iso(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = _temp_cfg(td)
            vm = build_default_vm("w11", "windows11-x64-secboot", cfg)
            vm["vars"] = str(Path(cfg.vm_dir) / "bad_name.fd")
            vm["iso"] = str(Path(cfg.iso_dir) / "missing.iso")
            vm["cpus"] = 1
            vm["temporary"] = True
            warns = collect_warnings(vm, [vm], cfg)
            joined = "\n".join(warns)
            self.assertIn("_secboot.fd", joined)
            self.assertIn("Missing ISO", joined)
            self.assertIn("at least 2 CPUs", joined)
            self.assertIn("Temporary mode", joined)

    def test_qmp_lifecycle_and_disk_conflict_lock(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = _temp_cfg(td)
            vm1 = build_default_vm("vm1", "anyos-x64-bios", cfg)
            vm2 = build_default_vm("vm2", "anyos-x64-bios", cfg)
            # Share the same disk path via symlink to test realpath detection
            disk_real = Path(cfg.vm_dir) / "shared.qcow2"
            disk_real.write_bytes(b"")
            disk_link = Path(cfg.vm_dir) / "shared_link.qcow2"
            disk_link.symlink_to(disk_real)
            vm1["disk"] = str(disk_real)
            vm2["disk"] = str(disk_link)
            self.assertEqual(attached_disk_paths(vm1), attached_disk_paths(vm2))

            sock = qmp_socket_path(vm1["id"], cfg)
            proc = subprocess.Popen(
                [
                    "qemu-system-x86_64", "-display", "none", "-accel", "tcg", "-m", "64M",
                    "-monitor", "stdio", "-qmp", f"unix:{sock},server,nowait",
                ],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            try:
                for _ in range(30):
                    if sock.exists():
                        break
                    time.sleep(0.05)
                ok, rep = QMPClient(sock).execute("query-status")
                self.assertTrue(ok, rep)
                self.assertEqual(rep["return"]["status"], "running")

                conflicts = find_disk_conflicts(vm2, [vm1, vm2], cfg)
                self.assertEqual(len(conflicts), 1)
                self.assertEqual(conflicts[0][0], "vm1")

                ok_p, _ = QMPClient(sock).execute("stop")
                self.assertTrue(ok_p)
                ok_s, rep2 = QMPClient(sock).execute("query-status")
                self.assertTrue(ok_s)
                self.assertFalse(rep2["return"]["running"])

                ok_q, _ = QMPClient(sock).execute("quit")
                self.assertTrue(ok_q)
                proc.wait(timeout=3)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    unittest.main()
