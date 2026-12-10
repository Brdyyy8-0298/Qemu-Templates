# QEMU/KVM Templates

A QEMU/KVM template, awesome for those who are too lazy to type anything.
Just for fun. A Linux host is recommended (written for Arch / CachyOS).
 
Tested on : CachyOS AMD64, 8G RAM, 4Cores8Threads, Archlinux-like, KDE Plasma, Kernel 7.3.7-2-cachyos, Asus Vivobook Go 14 E1404FA

READ BEFORE RUNNING

> These scripts are AI generated/assisted. Read them before running them.

## Contents

| File | Purpose |
|---|---|
| `Disk-create/mkdisk.sh` | Create a virtual disk (qcow2 or raw) |
| `UEFI-boot/mkovmf.sh` | Create a per-VM UEFI NVRAM file, with or without Secure Boot |
| `AnyOS_AMD64-UEFI.sh` | Linux and other guests |
| `Windows-Modern-UEFI-AMD64.sh` | Windows, single disk, no Secure Boot/TPM |
| `Windows-dual-Modern-AMD64_UEFI.sh` | Windows, two disks + virtual USB, no Secure Boot/TPM |
| `Windows11-SecureBoot-TPM-AMD64_UEFI.sh` | Windows 11, Secure Boot + TPM 2.0 |

## Requirements

```bash
sudo pacman -S --needed qemu-desktop virglrenderer edk2-ovmf util-linux swtpm virt-firmware gcc
```

`swtpm` and `virt-firmware` are only needed for Secure Boot / TPM.
Your CPU must have virtualization enabled and you need access to `/dev/kvm`.

## Quick start

Make the scripts executable once:

```bash
chmod +x *.sh Disk-create/*.sh UEFI-boot/*.sh
```

**Linux / Windows (non-secure) templates** create a missing disk and NVRAM file for you.
The folder must already exist.

```bash
mkdir -p ~/vm
DISK="$HOME/vm/arch.qcow2" VARS="$HOME/vm/arch_VARS.fd" ISO="$HOME/iso/arch.iso" \
  ./AnyOS_AMD64-UEFI.sh
```

After installing, run it again without `ISO`.

**Windows 11 Secure Boot** works the same way. `VARS` must end in `_secboot.fd`.

```bash
DISK="$HOME/vm/win11.qcow2" VARS="$HOME/vm/win11_secboot.fd" \
ISO="$HOME/iso/win11.iso" VIRTIO_ISO="$HOME/iso/virtio-win.iso" \
  ./Windows11-SecureBoot-TPM-AMD64_UEFI.sh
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
DISK="$HOME/vm/arch.qcow2" VARS="$HOME/vm/arch_VARS.fd" ./AnyOS_AMD64-UEFI.sh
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
| Display stutters | `DISPLAY_UI=gtk` |
| Disk error with `O_DIRECT` / invalid argument | Change `cache=none` to `cache=writeback` |
| Free up host disk space | `sudo fstrim -av` (Linux) or "Optimize Drives" (Windows) |
| Choppy Windows animations | Disable transparency and animations (`SystemPropertiesPerformance.exe`) |

Never run two VMs on the same disk file at once.
