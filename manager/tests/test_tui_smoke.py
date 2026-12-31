"""PTY smoke test launching the real curses TUI and driving screens with arrow keys."""

import os
import pty
import select
import struct
import fcntl
import sys
import tempfile
import termios
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vm_manager.config import VMStore, build_default_vm, load_app_config
from vm_manager.scripts import default_repo_root


class TestTUISmoke(unittest.TestCase):
    def _set_winsize(self, fd: int, rows: int, cols: int) -> None:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def _drain(self, fd: int, timeout: float = 0.25) -> bytes:
        buf = bytearray()
        end = time.time() + timeout
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], max(0.01, end - time.time()))
            if not r:
                break
            try:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                buf.extend(chunk)
            except OSError:
                break
        return bytes(buf)

    def test_tui_pty_screens(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.toml"
            vms_path = Path(td) / "vms.json"
            cfg = load_app_config(cfg_path, create_if_missing=True)
            cfg.scripts_dir = str(default_repo_root())
            store = VMStore(vms_path)
            store.add(build_default_vm("arch-dev", "anyos-x64-uefi", cfg, preset_id="mid"))
            store.add(build_default_vm("win11-sec", "windows11-x64-secboot", cfg, preset_id="high"))

            launcher = str(default_repo_root() / "manager" / "vm-manager")
            pid, master_fd = pty.fork()
            if pid == 0:
                env = os.environ.copy()
                env["TERM"] = "xterm-256color"
                os.execve(
                    sys.executable,
                    [sys.executable, launcher, "--config", str(cfg_path), "--vms", str(vms_path)],
                    env,
                )

            try:
                self._set_winsize(master_fd, 32, 110)
                out = self._drain(master_fd, 0.7)
                txt = out.decode("utf-8", errors="replace")
                self.assertIn("Qemu-Templates VM Manager", txt)
                self.assertIn("arch-dev", txt)
                self.assertIn("win11-sec", txt)

                # Arrow up to select arch-dev, open editor ('e'), navigate down, Esc
                os.write(master_fd, b"\x1b[A")
                self._drain(master_fd, 0.2)
                os.write(master_fd, b"e")
                ed_out = self._drain(master_fd, 0.4).decode("utf-8", errors="replace")
                self.assertIn("Edit VM", ed_out)
                self.assertIn("VM Name", ed_out)
                os.write(master_fd, b"\x1b")
                self._drain(master_fd, 0.2)

                # Open DRY_RUN command preview ('v'), Esc
                os.write(master_fd, b"v")
                pv_out = self._drain(master_fd, 0.6).decode("utf-8", errors="replace")
                self.assertIn("Command Preview", pv_out)
                os.write(master_fd, b"\x1b")
                self._drain(master_fd, 0.2)

                # Open New VM wizard ('n'), Esc
                os.write(master_fd, b"n")
                wz_out = self._drain(master_fd, 0.4).decode("utf-8", errors="replace")
                self.assertIn("Create New VM Wizard", wz_out)
                os.write(master_fd, b"\x1b")
                self._drain(master_fd, 0.2)

                # Cycle theme ('T')
                os.write(master_fd, b"T")
                th_out = self._drain(master_fd, 0.3).decode("utf-8", errors="replace")
                self.assertIn("dracula", th_out)

                # Search filter ('/')
                os.write(master_fd, b"/arch\r")
                sr_out = self._drain(master_fd, 0.3).decode("utf-8", errors="replace")
                self.assertIn("arch-dev", sr_out)

                # Quit ('q')
                os.write(master_fd, b"q")
                _, status = os.waitpid(pid, 0)
                self.assertEqual(os.waitstatus_to_exitcode(status), 0)
            finally:
                try:
                    os.close(master_fd)
                except OSError:
                    pass

    def test_tui_text_ascii_mode_and_toggle(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.toml"
            vms_path = Path(td) / "vms.json"
            cfg = load_app_config(cfg_path, create_if_missing=True)
            cfg.scripts_dir = str(default_repo_root())
            store = VMStore(vms_path)
            store.add(build_default_vm("tty-linux", "anyos-x64-uefi", cfg, preset_id="low"))

            launcher = str(default_repo_root() / "manager" / "vm-manager")
            pid, master_fd = pty.fork()
            if pid == 0:
                env = os.environ.copy()
                env["TERM"] = "linux"
                os.execve(
                    sys.executable,
                    [sys.executable, launcher, "--text", "--config", str(cfg_path), "--vms", str(vms_path)],
                    env,
                )
            try:
                self._set_winsize(master_fd, 30, 100)
                out = self._drain(master_fd, 0.6).decode("utf-8", errors="replace")
                self.assertIn("Qemu-Templates VM Manager", out)
                self.assertIn("Theme: mono", out)
                self.assertNotIn("▸", out)
                self.assertNotIn("│", out)

                # Toggle VM TTY text mode ('m')
                os.write(master_fd, b"m")
                tm_out = self._drain(master_fd, 0.4).decode("utf-8", errors="replace")
                self.assertIn("TTY text mode", tm_out)

                os.write(master_fd, b"q")
                _, status = os.waitpid(pid, 0)
                self.assertEqual(os.waitstatus_to_exitcode(status), 0)
            finally:
                try:
                    os.close(master_fd)
                except OSError:
                    pass


if __name__ == "__main__":
    unittest.main()
