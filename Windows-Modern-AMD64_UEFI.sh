#!/bin/bash
set -euo pipefail

export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export SDL_VIDEODRIVER=wayland

WIN_ISO=""
VIRTIO_ISO=""
WIN_DISK=""
WIN10_DISK=""
USB_DISK=""
WIN_VARS=""

# Auto-create main disk, removable USB disk, and isolated UEFI NVRAM if missing
[ -f "$WIN_DISK" ] || qemu-img create -f qcow2 "$WIN_DISK" 50G
[ -f "$USB_DISK" ] || qemu-img create -f qcow2 "$USB_DISK" 16G
[ -f "$WIN_VARS" ] || cp /usr/share/edk2/x64/OVMF_VARS.4m.fd "$WIN_VARS"

EXTRA_ARGS=()
[ -n "$WIN_ISO" ] && EXTRA_ARGS+=(-drive file="$WIN_ISO",format=raw,media=cdrom,readonly=on)
[ -n "$VIRTIO_ISO" ] && EXTRA_ARGS+=(-drive file="$VIRTIO_ISO",format=raw,media=cdrom,readonly=on)
[ -n "$WIN10_DISK" ] && EXTRA_ARGS+=(
  -device virtio-blk-pci,drive=win10disk,iothread=iothread0,discard=on
  -drive file="$WIN10_DISK",format=qcow2,if=none,id=win10disk,cache=writeback,aio=io_uring,discard=unmap
)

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
  -device virtio-blk-pci,drive=sysdisk,iothread=iothread0,discard=on \
  -drive file="$WIN_DISK",format=qcow2,if=none,id=sysdisk,cache=writeback,aio=io_uring,discard=unmap \
  -device qemu-xhci,id=xhci \
  -device virtio-tablet-pci \
  -device virtio-keyboard-pci \
  -drive file="$USB_DISK",format=qcow2,if=none,id=usbdisk1 \
  -device usb-storage,bus=xhci.0,drive=usbdisk1,removable=on \
  -audiodev pipewire,id=pwsnd \
  -device ich9-intel-hda -device hda-duplex,audiodev=pwsnd \
  -device virtio-net-pci,netdev=n0 -netdev user,id=n0,hostfwd=tcp::5900-:5900 \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/edk2/x64/OVMF_CODE.4m.fd \
  -drive if=pflash,format=raw,file="$WIN_VARS" \
  "${EXTRA_ARGS[@]}" \
  -monitor stdio \
  -boot menu=on
  
