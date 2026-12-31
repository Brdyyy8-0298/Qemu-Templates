"""Tests for TOML configuration, custom keybindings, custom presets, themes, and VMStore."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vm_manager.config import (
    DEFAULT_KEYBINDINGS,
    VMStore,
    apply_preset,
    build_default_vm,
    load_app_config,
    render_default_toml,
)
from vm_manager.ui.themes import available_themes, resolve_theme_dict


class TestConfig(unittest.TestCase):
    def test_default_toml_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            cfg = load_app_config(p, create_if_missing=True)
            self.assertTrue(p.is_file())
            self.assertEqual(cfg.keybindings["up"], "UP")
            self.assertEqual(cfg.keybindings["down"], "DOWN")
            self.assertIn("low", cfg.presets)
            self.assertIn("mid", cfg.presets)
            self.assertIn("high", cfg.presets)
            self.assertIn("dev-linux", cfg.presets)
            self.assertEqual(cfg.theme, "aethxl")

            # Ensure generated TOML parses cleanly
            import tomllib
            parsed = tomllib.loads(render_default_toml(cfg))
            self.assertEqual(parsed["ui"]["theme"], "aethxl")

    def test_custom_toml_overrides(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text(
                """
[paths]
vm_dir = "~/custom-vms"
iso_dir = "~/custom-isos"

[ui]
theme = "mytheme"

[keybindings]
up = "w"
down = "s"
start = "F5"

[presets.gaming]
label = "Gaming"
description = "8 cores, 8G RAM, Venus ON"
cpus = 8
ram = "8G"
venus = true
mouse = "mouse"
sandbox = "off"

[themes.mytheme]
title_bg = "green"
sel_bg = "yellow"
""",
                encoding="utf-8",
            )
            cfg = load_app_config(p)
            self.assertTrue(cfg.vm_dir.endswith("custom-vms"))
            self.assertEqual(cfg.keybindings["up"], "w")
            self.assertEqual(cfg.keybindings["start"], "F5")
            # Unspecified keybindings keep defaults
            self.assertEqual(cfg.keybindings["quit"], DEFAULT_KEYBINDINGS["quit"])
            self.assertIn("gaming", cfg.presets)
            self.assertIn("mytheme", available_themes(cfg.custom_themes))
            th = resolve_theme_dict("mytheme", cfg.custom_themes)
            self.assertEqual(th["title_bg"], "green")
            self.assertEqual(th["sel_bg"], "yellow")

            vm = build_default_vm("game-box", "anyos-x64-uefi", cfg, preset_id="gaming")
            self.assertEqual(vm["cpus"], 8)
            self.assertEqual(vm["mouse"], "mouse")
            self.assertTrue(vm["venus"])
            # Applying preset leaves fields editable
            vm["cpus"] = 6
            self.assertEqual(vm["cpus"], 6)
            apply_preset(vm, cfg.presets["low"])
            self.assertEqual(vm["cpus"], 2)

    def test_vm_store_crud(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = load_app_config(Path(td) / "config.toml")
            store = VMStore(Path(td) / "vms.json")
            self.assertEqual(store.load(cfg), [])
            vm1 = build_default_vm("alpha", "anyos-x64-uefi", cfg)
            vm2 = build_default_vm("beta", "windows11-x64-secboot", cfg)
            store.add(vm1)
            store.add(vm2)
            self.assertTrue(vm2["vars"].endswith("_secboot.fd"))

            # Reload from disk
            store2 = VMStore(Path(td) / "vms.json")
            loaded = store2.load(cfg)
            self.assertEqual([v["name"] for v in loaded], ["alpha", "beta"])
            self.assertEqual(store2.selected_id, vm2["id"])

            loaded[0]["description"] = "updated"
            store2.update(loaded[0])
            store2.remove(vm2["id"])
            self.assertEqual(len(store2.vms), 1)
            self.assertEqual(store2.vms[0]["description"], "updated")


if __name__ == "__main__":
    unittest.main()
