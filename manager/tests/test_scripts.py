"""Tests for script registry completeness against the real Qemu-Templates repo."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vm_manager.scripts import (
    SCRIPT_SPECS,
    default_repo_root,
    find_matching_scripts,
    list_arches,
    list_firmwares,
    list_os_families,
)


class TestScriptsRegistry(unittest.TestCase):
    def test_all_repo_scripts_registered(self):
        root = default_repo_root()
        disk_scripts = sorted(
            str(p.relative_to(root))
            for p in list((root / "AnyOS").rglob("*.sh")) + list((root / "Windows").rglob("*.sh"))
        )
        reg_scripts = sorted(s.rel_path for s in SCRIPT_SPECS)
        self.assertEqual(reg_scripts, disk_scripts)

    def test_supported_vars_exist_in_scripts(self):
        root = default_repo_root()
        for spec in SCRIPT_SPECS:
            script = root / spec.rel_path
            self.assertTrue(script.is_file(), f"Missing {script}")
            txt = script.read_text(encoding="utf-8")
            for var in spec.supported_vars:
                # Every registered var must actually be referenced in its script
                self.assertRegex(
                    txt,
                    rf"\b{re.escape(var)}\b",
                    f"{spec.id}: var {var} not found in {spec.rel_path}",
                )

    def test_wizard_navigation_helpers(self):
        self.assertEqual(list_os_families(), ["AnyOS", "Windows"])
        self.assertIn("x64", list_arches("AnyOS"))
        self.assertIn("arm64", list_arches("Windows"))
        self.assertEqual(list_firmwares("Windows", "arm64"), ["uefi"])
        matches = find_matching_scripts("Windows", "x64", "uefi")
        self.assertEqual(len(matches), 3)


if __name__ == "__main__":
    unittest.main()
