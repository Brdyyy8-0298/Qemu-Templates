"""CLI entry point for qemu-templates-manager."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .backend import dry_run_command, get_vm_state
from .config import VMStore, default_config_path, load_app_config, render_default_toml


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="vm-manager",
        description="Keyboard-driven, libvirt-free TUI VM manager for Qemu-Templates",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--config", type=Path, default=None, help="Path to TOML config file")
    p.add_argument("--vms", type=Path, default=None, help="Override path to vms.json registry")
    p.add_argument(
        "--init-config", action="store_true",
        help="Write default TOML config file (if missing, or with --force) and exit",
    )
    p.add_argument("--force", action="store_true", help="Overwrite config with --init-config")
    p.add_argument("--list", action="store_true", help="Print VMs and exit (non-interactive)")
    p.add_argument("--dry-run", metavar="VM_NAME", help="Print DRY_RUN command for a VM and exit")
    p.add_argument(
        "--text", "--ascii", dest="text_mode", action="store_true",
        help="Run the TUI in ASCII-safe monochrome text mode for bare Linux TTYs",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg_path = args.config or default_config_path()

    if args.init_config:
        if cfg_path.exists() and not args.force:
            print(f"Config already exists: {cfg_path} (pass --force to overwrite)")
            return 0
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(render_default_toml(), encoding="utf-8")
        print(f"Wrote default config: {cfg_path}")
        return 0

    try:
        cfg = load_app_config(args.config, create_if_missing=True)
    except Exception as exc:
        print(f"Error loading config {cfg_path}: {exc}", file=sys.stderr)
        return 1

    vms_path = args.vms or cfg.vms_file
    store = VMStore(vms_path)
    store.load(cfg)

    if args.list:
        if not store.vms:
            print("No VMs configured. Run `vm-manager` to create one.")
            return 0
        for vm in store.vms:
            st = get_vm_state(vm["id"], cfg).status.upper()
            tmp = " [TEMP]" if vm.get("temporary") else ""
            print(f"{st:7s}  {vm['name']:24s}  {vm['cpus']:>2}C/{str(vm['ram']):<5s}  {vm['script_id']}{tmp}")
        return 0

    if args.dry_run:
        target = next((v for v in store.vms if v["name"] == args.dry_run or v["id"] == args.dry_run), None)
        if not target:
            print(f"VM not found: {args.dry_run}", file=sys.stderr)
            return 1
        ok, cmd_out, invocation = dry_run_command(target, cfg)
        print("# Invocation:")
        print(invocation)
        print("\n# Script DRY_RUN=true output:")
        print(cmd_out)
        return 0 if ok else 1

    if args.text_mode:
        cfg.text_mode = True
        cfg.theme = "mono"

    from .ui.app import run_tui
    return run_tui(cfg, store)


if __name__ == "__main__":
    raise SystemExit(main())
