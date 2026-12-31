# QEMU/KVM Templates

A QEMU/KVM template, awesome for those who are too lazy to type anything.
Just for fun. A Linux host is recommended (written for Arch / CachyOS).
 
Tested on : CachyOS AMD64, 8G RAM, 4Cores8Threads, KDE Plasma, Kernel 7.4.0-2-cachyos, E1404FA

READ BEFORE RUNNING

> These scripts are AI generated/assisted. Read them before running them.

## Contents

| File | Purpose |
|---|---|
| `manager/` | Keyboard-driven **TUI VM Manager** (zero external deps, libvirt-free, no X/Wayland needed) |
| `Disk-create/mkdisk.sh` | Create a virtual disk (qcow2 or raw) |
| `UEFI-boot/mkovmf.sh` | Create a per-VM UEFI NVRAM file, with or without Secure Boot |
| `AnyOS/<arch>/<BIOS\|UEFI>/` | Linux, BSD and other guests (`x86`, `x64`, `arm32`, `arm64`) |
| `Windows/<arch>/<BIOS\|UEFI>/` | Windows guests (`x86`, `x64`, `arm64` UEFI only) |
| `docs/NixOS.md`, `nix/shell.nix` | NixOS setup |

`x86` means 32-bit, `x64` means 64-bit. The four original scripts are in `AnyOS/x64/UEFI/` and `Windows/x64/UEFI/`.

## TUI VM Manager (Recommended Easy Way)

A fast, keyboard-driven terminal VM manager lives in [`manager/`](manager/). It wraps the scripts in this repo directly (passing only the environment variables each script supports), works over SSH / bare TTY / tmux with **no X/Wayland dependency**, and needs **no root and no libvirt**.

It uses Python's standard library only (`python3` 3.11+ with `curses` and `tomllib` — nothing to `pip install`).

### Run it

```bash
./manager/vm-manager
```

Or install it as `vm-manager` on your `PATH`:

```bash
# Arch / CachyOS (editable user install, no root)
pip install --user --no-build-isolation --no-deps -e ./manager

# Or just symlink the launcher
ln -s "$PWD/manager/vm-manager" ~/.local/bin/vm-manager
```

On NixOS, run it from inside `nix-shell nix/shell.nix`:

```bash
nix-shell nix/shell.nix --run ./manager/vm-manager
```

### What it gives you

- **Split Aethxl-style TUI:** VM list on the left (running/paused/stopped, vCPUs, RAM, `[P]` persistent / `[T]` temporary), full config and live warnings on the right (missing ISO, free host RAM, `/dev/kvm` access, Secure Boot `_secboot.fd` mismatch, disk conflicts, non-native arch emulation).
- **Guided create wizard (`n`):** pick OS → architecture → BIOS/UEFI → matching script → starting preset (built-in `low`/`mid`/`high` or your own TOML presets). Every field stays editable.
- **Full customization (`e`):** edit every script env var (`CPUS`, `RAM`, `DISK`, `VARS`, `ISO`, `VIRTIO_ISO`, `EXTRA_DISKS`, `DISK2`/`USB_DISK`/`BOOT`, `GPU3D`, `VENUS`, `DISPLAY_UI`, `MOUSE`, `AUDIO`, `SOUND`, `NET`, `SSH_PORT`, `RDP_PORT`, `ACCEL`, `OVMF_DIR`, `FW_CODE`, `FW_VARS`, `UBOOT`), plus **extra QEMU flags**, **arbitrary extra env vars**, and a **custom script path** per VM.
- **Security toggles:** Secure Boot NVRAM (`_secboot.fd`), TPM 2.0 (`swtpm`), QEMU seccomp sandbox (`-sandbox on,obsolete=deny,...`), temporary snapshot mode (`-snapshot`), `-no-shutdown`, start paused (`-S`), offline networking (`NET=false`).
- **Disk manager (`D`):** create, attach existing, detach, inspect (`qemu-img info`), and resize (warns before shrinking).
- **ISO / file browser:** browse directories right in the terminal for ISOs, VirtIO ISOs, disks, NVRAM, custom scripts, and JSON import files.
- **UEFI NVRAM helper (`N`):** auto-creates missing NVRAM on start or manually (Secure Boot files always end in `_secboot.fd`).
- **Background lifecycle via QMP:** VMs run detached with a per-VM log (`l`) and QMP socket for graceful ACPI shutdown (`s`), force stop (`K`), pause/resume (`p`), and reset (`R`). Refuses to start two VMs on the same disk.
- **Safe clone & delete:** cloning copies disk(s), NVRAM, generates a fresh UUID, and isolates `.tpm` state. Deleting asks twice — once for the VM entry, and **separately** before deleting disk/NVRAM/TPM files.
- **Command preview (`v`):** runs the real script with `DRY_RUN=true` and shows both the invocation and expanded QEMU command.
- **Search (`/`), themes (`T`), JSON export/import (`x` / `j`).**

### Default keybindings (all customizable)

Arrow keys are the default for navigation (no `hjkl` required). Edit `[keybindings]` in `~/.config/qemu-templates-manager/config.toml` to change any key.

| Key | Action |
|---|---|
| `↑` / `↓` | Select VM / move cursor |
| `Enter` | Start selected VM (or open/edit in modals) |
| `s` / `K` | Graceful ACPI shutdown / Force stop |
| `p` / `R` | Pause or resume / Reset VM |
| `n` | Guided new VM wizard (`1`/`2`/`3` quick preset) |
| `e` | Edit full VM config |
| `D` | Virtual disk manager (create/attach/detach/resize) |
| `c` / `d` | Clone VM / Delete VM (separate disk-file confirm) |
| `t` | Toggle temporary mode (`-snapshot`) |
| `m` | Toggle TTY text mode (`DISPLAY_UI=none`, serial console) |
| `N` | Create UEFI NVRAM file |
| `v` | Show QEMU command (`DRY_RUN=true`) |
| `l` | View / refresh / clear per-VM log |
| `/` | Search / filter VM list |
| `x` / `j` | Export / import VM config (JSON) |
| `T` | Cycle color theme |
| `?` | Show config paths & active keybindings |
| `r` / `q` | Refresh states / Quit |

### Config file (TOML)

On first run the manager generates `~/.config/qemu-templates-manager/config.toml` (regenerate with `./manager/vm-manager --init-config --force`). You can configure:

- `[paths]` — `scripts_dir`, `vm_dir`, `iso_dir`, `ovmf_dir`, `ovmf_secboot_dir`, `log_dir`, `vms_file`
- `[ui]` — `theme` (`aethxl`, `dracula`, `nord`, `gruvbox`, `catppuccin`, `mono`, or your own), `refresh_interval_sec`
- `[defaults]` — `display_ui`, `audio`, `disk_format`, `sandbox`, `auto_create_nvram`, `confirm_delete`, `qmp_timeout_sec`
- `[keybindings]` — remap any action (`UP`, `DOWN`, `ENTER`, `F5`, `CTRL+K`, or single characters)
- `[presets.<name>]` — add user-defined presets or override `low` / `mid` / `high`
- `[themes.<name>]` — define custom color palettes

Non-interactive CLI helpers are also available:

```bash
./manager/vm-manager --text          # ASCII-safe monochrome UI for bare Linux TTYs
./manager/vm-manager --list
./manager/vm-manager --dry-run my-vm
./manager/vm-manager --config /path/to/config.toml
```

For TTY-only VMs, press **`m`** on a VM (or set `DISPLAY_UI=none` in the editor). Starting it suspends the manager and runs the VM's serial console right in your terminal (`Ctrl+A` then `X` to quit, `Ctrl+A` then `C` for QEMU monitor). Note that the guest OS must output to serial (`console=ttyS0` on Linux); Windows guests normally need `sdl`/`gtk`.

Run the manager tests:

```bash
python3 -m unittest discover -s manager/tests -v
```

## Newer scripts (BIOS, 32-bit, ARM)

```bash
DISK="$HOME/vm/bsd.qcow2" ISO="$HOME/iso/freebsd.iso" ./AnyOS/x64/BIOS/AnyOS-x64-BIOS.sh
```

- UEFI ones also need `VARS`. Every script is standalone with its own CONFIG block.
- `DISPLAY_UI=none` gives a serial console. `VIRTIO=false` is for guests without virtio drivers (BSDs may need it).
- ARM guests on an x86 PC are emulated, so they are slow. Use ARM images, not x86 ISOs.
- ARM has no legacy BIOS, so the ARM "BIOS" scripts boot U-Boot (Debian/Ubuntu: `u-boot-qemu`, Arch: AUR `u-boot-qemu-bin`, or set `FW_CODE=`).
- `Windows/arm64/UEFI/` adds a TPM (needs `swtpm`, or `TPM=false`) but no Secure Boot, so Windows 11 setup may need the `LabConfig` `BypassSecureBootCheck` registry value. Attach `VIRTIO_ISO` for the network driver.
- There are no Windows ARM BIOS or ARM32 scripts: Windows on ARM needs UEFI, and there is no regular ARM32 Windows installer for VMs.
- Windows 11 has no 32-bit version. For Windows XP use `SOUND=ac97`.
- macOS is not covered.

## Requirements

NixOS: see [docs/NixOS.md](docs/NixOS.md). For ARM guests also install your distro's ARM QEMU and firmware packages.

```bash
sudo pacman -S --needed qemu-desktop virglrenderer edk2-ovmf util-linux swtpm virt-firmware gcc
```

`swtpm` and `virt-firmware` are only needed for Secure Boot / TPM.
Your CPU must have virtualization enabled and you need access to `/dev/kvm`.

## Quick start

Make the scripts executable once:

```bash
chmod +x *.sh Disk-create/*.sh UEFI-boot/*.sh AnyOS/*/*/*.sh Windows/*/*/*.sh
```

**Linux / Windows (non-secure) templates** create a missing disk and NVRAM file for you.
The folder must already exist.

```bash
mkdir -p ~/vm
DISK="$HOME/vm/arch.qcow2" VARS="$HOME/vm/arch_VARS.fd" ISO="$HOME/iso/arch.iso" \
  ./AnyOS/x64/UEFI/AnyOS_AMD64-UEFI.sh
```

After installing, run it again without `ISO`.

**Windows 11 Secure Boot** works the same way. `VARS` must end in `_secboot.fd`.

```bash
DISK="$HOME/vm/win11.qcow2" VARS="$HOME/vm/win11_secboot.fd" \
ISO="$HOME/iso/win11.iso" VIRTIO_ISO="$HOME/iso/virtio-win.iso" \
  ./Windows/x64/UEFI/Windows11-SecureBoot-TPM-AMD64_UEFI.sh
```

Keep the `.uuid` file and `.tpm` folder created next to your NVRAM file.

## Configuration

Edit the CONFIG block at the top, or override for one run: `RAM=8G CPUS=6 ./script.sh`.

| Variable | Default | Meaning |
|---|---|---|
| `DISK`, `VARS` | empty (required) | Disk image and UEFI NVRAM file |
| `ISO` | empty | Installer ISO |
| `EXTRA_DISKS` | empty | Data disks, `:`-separated (`.qcow2` / `.raw`); missing files are created |
| `EXTRA_DISK_SIZE` | `32G` | Size for newly created extra disks |
| `CPUS` / `RAM` | `4` / `4G` | vCPUs and memory |
| `VIRTIO` | `true` | `false` = SATA, e1000e, USB input (no drivers needed) |
| `GPU3D` / `VENUS` | `true` / `true` | OpenGL 3D / Vulkan |
| `GPU_MEM` | `1G` | Vulkan blob window |
| `RES_X`, `RES_Y` | `1920`, `1080` | Guest resolution |
| `DISPLAY_UI` | `sdl` | `sdl` or `gtk` |
| `FULLSCREEN` | `false` | Start in fullscreen |
| `MOUSE` | `tablet` | `tablet` for desktop, `mouse` for FPS games |
| `SHOW_CURSOR` | `true` | GTK with `MOUSE=mouse`: keep the cursor visible. `false` if an extra arrow shows in games |
| `XWAYLAND` | `false` | SDL with `MOUSE=mouse`: run through XWayland (try if the mouse is stuck) |
| `WARP_FIX` | `true` | With `MOUSE=mouse`: block QEMU pointer warps that cause drift (needs `gcc`) |
| `AUDIO` | `pipewire` | `pipewire`, `pa` or `none` |
| `NET` | `true` | `false` = no network |
| `DRY_RUN` | `false` | Print the QEMU command without running it |
| `EXTRA=()` | empty | Extra QEMU flags (edit in the file) |

Script-specific:

| Variable | Script | Meaning |
|---|---|---|
| `SSH_PORT` | AnyOS | Forward a local port to guest SSH |
| `RDP_PORT` | Windows, dual, Win11 | Forward a local port to guest Remote Desktop |
| `VIRTIO_ISO` | Windows, dual, Win11 | virtio-win driver ISO |
| `DISK2`, `USB_DISK` | dual | Second OS disk and virtual USB (empty = off) |
| `BOOT` | dual | Disk to boot first: `1` or `2` |

Extra disks (all four VM scripts), added on top of `DISK`:

```bash
EXTRA_DISKS="$HOME/vm/data.qcow2:$HOME/vm/games.qcow2" EXTRA_DISK_SIZE=100G \
DISK="$HOME/vm/arch.qcow2" VARS="$HOME/vm/arch_VARS.fd" ./AnyOS/x64/UEFI/AnyOS_AMD64-UEFI.sh
```

New disks are blank: partition and format them inside the guest. With `VIRTIO=false` the limit is 6.
Detach extra disks while installing an OS so you don't pick the wrong one.

Forking tip: give each VM its own `DISK` and `VARS`. For AnyOS, also change `UUID`.

## Windows notes

**Drivers during setup:** click "Load driver" and browse the virtio-win CD:
`viostor\w11\amd64` (disk) and `NetKVM\w11\amd64` (network). Use `w10` for Windows 10.

**3D acceleration:** the [Yttrium GPU driver](https://github.com/arehnman/yttrium-virtio-gpu/tree/yttrium-wddm2)
(WDDM 2.0) is recommended for a smooth desktop. Before installing it, run this in an
Administrator CMD and reboot:

```
bcdedit /set testsigning on
```

> **Warning:** test signing lowers Windows security. It also requires Secure Boot to be off,
> so it does not work with the Windows 11 Secure Boot script.

**Dual boot:** install each OS with only its own disk attached (as `DISK`, with `DISK2` empty),
so each disk gets its own bootloader. Then attach both. Turn off Fast Startup in both.

## Controls and troubleshooting

| Problem / action | Fix |
|---|---|
| Gaming mouse (`MOUSE=mouse`) | Click inside the window to grab. On Wayland, GTK uses XWayland; SDL stays native unless `XWAYLAND=true` |
| Release mouse and keyboard | `Ctrl + Alt + G` |
| Toggle fullscreen | `Ctrl + Alt + F` |
| UEFI menu | Press `Esc` at the boot splash |
| Shut down cleanly | Type `system_powerdown` in the terminal (`quit` force stops) |
| Black screen / GPU error | `VENUS=false`, then `GPU3D=false` |
| Guest hangs at `Triggering uevents...` | Set `sandbox = off` (or `on`, not `strict`), try `VENUS=false` / `GPU3D=false`, and leave at least ~1 GB host RAM free |
| Display stutters | `DISPLAY_UI=gtk` |
| Disk error with `O_DIRECT` / invalid argument | Change `cache=none` to `cache=writeback` |
| `virt/tdx: TDX not supported by the host platform` | Harmless Linux kernel message on AMD and consumer Intel CPUs (Intel TDX is Xeon confidential-computing hardware). Safe to ignore; it does not stop the guest from booting. |
| Free up host disk space | `sudo fstrim -av` (Linux) or "Optimize Drives" (Windows) |
| Choppy Windows animations | Disable transparency and animations (`SystemPropertiesPerformance.exe`) |

Never run two VMs on the same disk file at once.
