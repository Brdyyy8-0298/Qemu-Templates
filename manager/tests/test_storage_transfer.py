"""Tests for disk create/info/resize (incl. shrink warning), NVRAM, clone isolation, and JSON transfer."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vm_manager.config import build_default_vm, load_app_config
from vm_manager.storage import (
    check_resize_is_shrink,
    clone_vm,
    collect_vm_files,
    create_disk,
    create_nvram,
    delete_vm_files,
    ensure_secboot_suffix,
    qemu_img_info,
    resize_disk,
    tpm_dir_for_vars,
)
from vm_manager.transfer import export_vm_to_file, export_vm_to_json, import_vm_from_file, import_vm_from_json
from vm_manager.units import GB, MB


class TestStorageAndTransfer(unittest.TestCase):
    def test_secboot_suffix(self):
        self.assertEqual(ensure_secboot_suffix("/vm/win11.fd"), "/vm/win11_secboot.fd")
        self.assertEqual(ensure_secboot_suffix("/vm/win11_secboot.fd"), "/vm/win11_secboot.fd")
        self.assertEqual(ensure_secboot_suffix("/vm/win11"), "/vm/win11_secboot.fd")

    def test_disk_create_info_resize_and_shrink_guard(self):
        with tempfile.TemporaryDirectory() as td:
            dpath = str(Path(td) / "disk1.qcow2")
            ok, created = create_disk(dpath, "1G", fmt="qcow2")
            self.assertTrue(ok, created)
            ok_i, info = qemu_img_info(created)
            self.assertTrue(ok_i, info)
            self.assertEqual(info["virtual-size"], 1 * GB)

            # Growing works without allow_shrink
            is_shrink, cur_b, target_b, err = check_resize_is_shrink(created, "2G")
            self.assertFalse(is_shrink)
            self.assertEqual(err, "")
            ok_g, msg_g = resize_disk(created, "2G")
            self.assertTrue(ok_g, msg_g)

            # Shrinking must be flagged and refused unless allow_shrink=True
            is_shrink2, cur_b2, target_b2, err2 = check_resize_is_shrink(created, "512M")
            self.assertTrue(is_shrink2)
            self.assertEqual(cur_b2, 2 * GB)
            self.assertEqual(target_b2, 512 * MB)
            ok_refused, msg_ref = resize_disk(created, "512M", allow_shrink=False)
            self.assertFalse(ok_refused)
            self.assertIn("data loss", msg_ref)

            # With explicit confirmation, raw disk shrink works
            rpath = str(Path(td) / "r1.raw")
            ok_r, rcreated = create_disk(rpath, "64M", fmt="raw")
            self.assertTrue(ok_r, rcreated)
            ok_sh, msg_sh = resize_disk(rcreated, "32M", allow_shrink=True)
            self.assertTrue(ok_sh, msg_sh)
            _, rinfo = qemu_img_info(rcreated)
            self.assertEqual(rinfo["virtual-size"], 32 * MB)

    def test_nvram_creation_non_secboot(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = load_app_config(Path(td) / "config.toml")
            cfg.vm_dir = str(Path(td) / "vms")
            vm = build_default_vm("lin", "anyos-x64-uefi", cfg)
            ok, dest = create_nvram(vm["vars"], vm, cfg, secboot=False)
            if os.path.isfile(os.path.join(cfg.ovmf_dir, "OVMF_VARS.4m.fd")):
                self.assertTrue(ok, dest)
                self.assertTrue(os.path.isfile(dest))
            else:
                self.assertFalse(ok)

    def test_clone_isolation_disk_nvram_uuid_tpm(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = load_app_config(Path(td) / "config.toml")
            cfg.vm_dir = str(Path(td) / "vms")
            vm = build_default_vm("win11", "windows11-x64-secboot", cfg)
            Path(cfg.vm_dir).mkdir(parents=True, exist_ok=True)
            # Create real dummy disk, extra disk, secboot NVRAM, and TPM state dir
            Path(vm["disk"]).write_bytes(b"disk-data")
            extra = str(Path(cfg.vm_dir) / "extra.qcow2")
            Path(extra).write_bytes(b"extra-data")
            vm["extra_disks"] = [extra]
            Path(vm["vars"]).write_bytes(b"nvram-data")
            src_tpm = Path(tpm_dir_for_vars(vm["vars"]))
            src_tpm.mkdir(parents=True)
            (src_tpm / "tpm2-00.permall").write_bytes(b"tpm-state")

            ok, cloned = clone_vm(vm, [vm["name"]], cfg, new_name="win11-copy")
            self.assertTrue(ok, cloned)
            self.assertNotEqual(cloned["id"], vm["id"])
            self.assertNotEqual(cloned["uuid"], vm["uuid"])
            self.assertNotEqual(cloned["disk"], vm["disk"])
            self.assertNotEqual(cloned["extra_disks"][0], vm["extra_disks"][0])
            self.assertNotEqual(cloned["vars"], vm["vars"])
            self.assertTrue(cloned["vars"].endswith("_secboot.fd"))
            self.assertEqual(Path(cloned["disk"]).read_bytes(), b"disk-data")
            self.assertEqual(Path(cloned["vars"]).read_bytes(), b"nvram-data")
            dest_tpm = Path(tpm_dir_for_vars(cloned["vars"]))
            self.assertNotEqual(dest_tpm, src_tpm)
            self.assertEqual((dest_tpm / "tpm2-00.permall").read_bytes(), b"tpm-state")

            # Collect & delete files test
            files = collect_vm_files(cloned)
            self.assertIn(cloned["disk"], files)
            self.assertIn(cloned["vars"], files)
            self.assertIn(str(dest_tpm), files)
            deleted, errs = delete_vm_files(files)
            self.assertEqual(errs, [])
            self.assertEqual(len(deleted), len(files))
            # Original VM files must remain completely untouched
            self.assertTrue(Path(vm["disk"]).is_file())
            self.assertTrue((src_tpm / "tpm2-00.permall").is_file())

    def test_export_import_json(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = load_app_config(Path(td) / "config.toml")
            vm = build_default_vm("dev-box", "anyos-x64-uefi", cfg)
            vm["extra_flags"] = "-rtc base=utc"
            vm["extra_env"] = {"SDL_VIDEODRIVER": "x11"}
            vm["sandbox"] = "on"

            txt = export_vm_to_json(vm)
            ok, imp, renamed, notes = import_vm_from_json(txt, ["dev-box"], cfg)
            self.assertTrue(ok, imp)
            self.assertTrue(renamed)
            self.assertEqual(imp["name"], "dev-box-2")
            self.assertNotEqual(imp["uuid"], vm["uuid"])
            self.assertEqual(imp["extra_flags"], "-rtc base=utc")
            self.assertEqual(imp["extra_env"], {"SDL_VIDEODRIVER": "x11"})
            self.assertEqual(imp["sandbox"], "on")
            self.assertTrue(notes)

            exp_file = Path(td) / "dev-box.json"
            ok_e, _ = export_vm_to_file(vm, exp_file)
            self.assertTrue(ok_e)
            ok_i, imp2, _ren2, _notes2 = import_vm_from_file(exp_file, [], cfg)
            self.assertTrue(ok_i)
            self.assertEqual(imp2["name"], "dev-box")

            self.assertFalse(import_vm_from_json("{bad json", [], cfg)[0])


if __name__ == "__main__":
    unittest.main()
