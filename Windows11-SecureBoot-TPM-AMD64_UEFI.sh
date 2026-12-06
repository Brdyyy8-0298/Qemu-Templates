#!/bin/bash
# Windows 11 guest: single disk, UEFI Secure Boot + TPM 2.0.
# Needs: qemu-desktop virglrenderer edk2-ovmf swtpm virt-firmware util-linux
set -euo pipefail

# ---- EDIT THESE ----
WIN_ISO=""       # Windows 11 installer ISO (empty this after install)
VIRTIO_ISO=""    # virtio-win.iso (empty if not needed)
WIN_DISK=""      # from mkdisk.sh, at least 64G
WIN_VARS=""      # from mkovmf.sh with Secure Boot = y (*_secboot.fd)
RAM="4096M"      # Windows 11 minimum; use 8192M if the host has 16 GB+
# --------------------

OVMF_DIR="${OVMF_DIR:-/usr/share/edk2/x64}"
OVMF_CODE="$OVMF_DIR/OVMF_CODE.secboot.4m.fd"

die() { echo "Error: $*" >&2; exit 1; }

for cmd in qemu-system-x86_64 swtpm uuidgen; do
  command -v "$cmd" >/dev/null || die "$cmd not found."
done
[ -f "$OVMF_CODE" ] || die "Missing $OVMF_CODE (install edk2-ovmf)."
[ -f "$WIN_DISK" ] || die "Set WIN_DISK to an existing disk (run mkdisk.sh)."
[ -f "$WIN_VARS" ] || die "Set WIN_VARS to an existing file (run mkovmf.sh)."
[[ "$WIN_VARS" == *_secboot.fd ]] || die "WIN_VARS must be a *_secboot.fd file."
[ -z "$WIN_ISO" ] || [ -f "$WIN_ISO" ] || die "WIN_ISO not found: $WIN_ISO"
[ -z "$VIRTIO_ISO" ] || [ -f "$VIRTIO_ISO" ] || die "VIRTIO_ISO not found: $VIRTIO_ISO"

case "$WIN_DISK" in
  *.qcow2) DISK_FMT=qcow2 ;;
  *.raw) DISK_FMT=raw ;;
  *) die "WIN_DISK must end in .qcow2 or .raw" ;;
esac

# Keep the UUID and TPM state next to the VARS file so they survive reboots.
STATE="${WIN_VARS%.fd}"
UUID_FILE="$STATE.uuid"
TPM_DIR="$STATE.tpm"
[ -s "$UUID_FILE" ] || uuidgen > "$UUID_FILE"
mkdir -p "$TPM_DIR"

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
[ -z "${WAYLAND_DISPLAY:-}" ] || export SDL_VIDEODRIVER=wayland

CPU="host,hv-passthrough"
if grep -q AuthenticAMD /proc/cpuinfo; then CPU+=",+topoext"; fi

# Start the software TPM; --terminate makes it exit when QEMU disconnects.
TPM_SOCK="$XDG_RUNTIME_DIR/swtpm-$(cat "$UUID_FILE").sock"
swtpm socket --tpm2 --tpmstate dir="$TPM_DIR" \
  --ctrl type=unixio,path="$TPM_SOCK" --terminate --daemon

CD_ARGS=()
if [ -n "$WIN_ISO" ]; then
  CD_ARGS+=(-drive file="$WIN_ISO",format=raw,if=none,id=wincd,media=cdrom,readonly=on
            -device ide-cd,drive=wincd,bus=ide.0,bootindex=2)
fi
if [ -n "$VIRTIO_ISO" ]; then
  CD_ARGS+=(-drive file="$VIRTIO_ISO",format=raw,if=none,id=viocd,media=cdrom,readonly=on
            -device ide-cd,drive=viocd,bus=ide.1)
fi

exec qemu-system-x86_64 -M q35,accel=kvm,vmport=off,smm=on \
  -name windows11 -uuid "$(cat "$UUID_FILE")" \
  -cpu "$CPU" \
  -smp 4,sockets=1,cores=2,threads=2 \
  -m "$RAM" \
  -object memory-backend-memfd,id=mem1,size="$RAM",share=on \
  -machine memory-backend=mem1 \
  -global driver=cfi.pflash01,property=secure,value=on \
  -drive if=pflash,format=raw,unit=0,readonly=on,file="$OVMF_CODE" \
  -drive if=pflash,format=raw,unit=1,file="$WIN_VARS" \
  -chardev socket,id=chrtpm,path="$TPM_SOCK" \
  -tpmdev emulator,id=tpm0,chardev=chrtpm \
  -device tpm-tis,tpmdev=tpm0 \
  -vga none \
  -device virtio-vga-gl,hostmem=1G,blob=true,venus=true,edid=on,xres=1920,yres=1080 \
  -display sdl,gl=on \
  -object iothread,id=iothread0 \
  -drive file="$WIN_DISK",format="$DISK_FMT",if=none,id=sysdisk,cache=writeback,aio=io_uring,discard=unmap \
  -device virtio-blk-pci,drive=sysdisk,iothread=iothread0,discard=on,bootindex=1 \
  "${CD_ARGS[@]}" \
  -device virtio-tablet-pci \
  -device virtio-keyboard-pci \
  -audiodev pipewire,id=pwsnd \
  -device ich9-intel-hda -device hda-duplex,audiodev=pwsnd \
  -netdev user,id=n0 -device virtio-net-pci,netdev=n0 \
  -monitor stdio \
  -boot menu=on
  
