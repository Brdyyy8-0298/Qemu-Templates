#!/bin/bash
set -euo pipefail

export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export SDL_VIDEODRIVER=wayland

WIN_ISO=""
VIRTIO_DRIVERS_ISO=""
WIN_DISK=""
UEFI_FILE=""

EXTRA_ARGS=()
[ -n "$WIN_ISO" ] && EXTRA_ARGS+=(-drive file="$WIN_ISO",format=raw,media=cdrom,readonly=on)
[ -n "$VIRTIO_DRIVERS_ISO" ] && EXTRA_ARGS+=(-drive file="$VIRTIO_DRIVERS_ISO",format=raw,media=cdrom,readonly=on)

exec qemu-system-x86_64 -M q35,accel=kvm,vmport=off \
  -name windows-any -uuid "$(uuidgen)" \
  -cpu host,hv-passthrough,+topoext \
  -smp 4,sockets=1,cores=2,threads=2 \
  -m 4096M \
  -object memory-backend-memfd,id=mem1,size=4096M,share=on \
  -machine memory-backend=mem1 \
  -vga none \
  -device virtio-vga-gl,hostmem=1G,blob=true,venus=true,edid=on,xres=1920,yres=1080 \
  -display sdl,gl=on \
  -object iothread,id=iothread0 \
  -device virtio-blk-pci,drive=sysdisk,iothread=iothread0,discard=on,bootindex=1 \
  -drive file="$WIN_DISK",format=qcow2,if=none,id=sysdisk,cache=writeback,aio=io_uring,discard=unmap \
  -device virtio-tablet-pci \
  -device virtio-keyboard-pci \
  -audiodev pipewire,id=pwsnd \
  -device ich9-intel-hda -device hda-duplex,audiodev=pwsnd \
  -device virtio-net-pci,netdev=n0 -netdev user,id=n0,hostfwd=tcp::5900-:5900 \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/edk2/x64/OVMF_CODE.4m.fd \
  -drive if=pflash,format=raw,file="$UEFI_FILE" \
  "${EXTRA_ARGS[@]}" \
  -monitor stdio \
  -boot menu=on
  
