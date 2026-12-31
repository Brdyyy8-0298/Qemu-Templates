"""Unit tests for size/RAM/port/name parsing and validation."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vm_manager.units import (
    GB,
    MB,
    TB,
    format_bytes,
    make_unique_name,
    normalize_qemu_disk_size,
    normalize_qemu_ram,
    parse_port,
    parse_positive_int,
    parse_size_bytes,
    sanitize_name,
)


class TestUnits(unittest.TestCase):
    def test_parse_size_bytes(self):
        self.assertEqual(parse_size_bytes("4G"), (True, 4 * GB))
        self.assertEqual(parse_size_bytes("512 MB"), (True, 512 * MB))
        self.assertEqual(parse_size_bytes("1.5T"), (True, int(1.5 * TB)))
        self.assertEqual(parse_size_bytes("2048", default_unit="M"), (True, 2048 * MB))
        self.assertFalse(parse_size_bytes("")[0])
        self.assertFalse(parse_size_bytes("-5G")[0])
        self.assertFalse(parse_size_bytes("10X")[0])
        self.assertFalse(parse_size_bytes("500K")[0])

    def test_normalize_qemu_ram(self):
        self.assertEqual(normalize_qemu_ram("4G"), (True, "4G"))
        self.assertEqual(normalize_qemu_ram("4096M"), (True, "4G"))
        self.assertEqual(normalize_qemu_ram("1536M"), (True, "1536M"))
        self.assertEqual(normalize_qemu_ram("8 gb"), (True, "8G"))
        self.assertFalse(normalize_qemu_ram("32M")[0])

    def test_normalize_qemu_disk_size(self):
        self.assertEqual(normalize_qemu_disk_size("64G"), (True, "64G"))
        self.assertEqual(normalize_qemu_disk_size("1024G"), (True, "1T"))
        self.assertEqual(normalize_qemu_disk_size("512 MB"), (True, "512M"))
        self.assertEqual(normalize_qemu_disk_size("1.5G"), (True, "1536M"))

    def test_format_bytes(self):
        self.assertEqual(format_bytes(4 * GB), "4G")
        self.assertEqual(format_bytes(256 * MB), "256M")
        self.assertEqual(format_bytes(2 * TB), "2T")

    def test_ports_and_ints(self):
        self.assertEqual(parse_port(""), (True, ""))
        self.assertEqual(parse_port("2222"), (True, "2222"))
        self.assertFalse(parse_port("0")[0])
        self.assertFalse(parse_port("70000")[0])
        self.assertFalse(parse_port("abc")[0])
        self.assertEqual(parse_positive_int("4", "CPUs", 1, 64), (True, 4))
        self.assertFalse(parse_positive_int("0", "CPUs", 1, 64)[0])

    def test_names(self):
        self.assertEqual(sanitize_name("My Win 11!"), "My-Win-11")
        self.assertEqual(make_unique_name("arch", ["arch", "arch-2"]), "arch-3")


if __name__ == "__main__":
    unittest.main()
