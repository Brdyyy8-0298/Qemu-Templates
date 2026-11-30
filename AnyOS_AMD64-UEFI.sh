#!/bin/bash
set -euo pipefail

export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export SDL_VIDEODRIVER=wayland

ISO=""
DISK=""
VARS=""

# Auto-create 32G disk and dedicated UEFI NVRAM if missing
# [ -f "$DEBIAN_DISK" ] || qemu-img create -f qcow2 "$DEBIAN_DISK" 32G
# [ -f "$DEBIAN_VARS" ] || cp /usr/share/edk2/x64/OVMF_VARS.4m.fd "$DEBIAN_VARS"

exec qemu-system-x86_64 -M q35,accel=kvm,vmport=off \
  -name AnyOS_AMD64-UEFI -uuid 7446f62c-b2d9-0563-fcc4-5c96923deece \
  -cpu host,+topoext \
  -smp 4,sockets=1,cores=2,threads=2 \
  -m 4096M \
  -object memory-backend-memfd,id=mem1,size=4096M,share=on \
  -machine memory-backend=mem1 \
  -vga none \
  -device virtio-vga-gl,hostmem=1G,blob=true,venus=true,edid=on,xres=1920,yres=1080 \
  -display sdl,gl=on \
  -device virtio-tablet-pci \
  -device virtio-keyboard-pci \
  -object iothread,id=iothread0 \
  -device virtio-blk-pci,drive=sysdisk,iothread=iothread0,discard=on \
  -drive file="$DISK",format=qcow2,if=none,id=sysdisk,cache=writeback,aio=io_uring,discard=unmap \
  -object rng-random,id=rng0,filename=/dev/urandom \
  -device virtio-rng-pci,rng=rng0 \
  -audiodev pipewire,id=pwsnd \
  -device ich9-intel-hda -device hda-duplex,audiodev=pwsnd \
  -device virtio-net-pci,netdev=n0 -netdev user,id=n0,hostfwd=tcp::5900-:5900 \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/edk2/x64/OVMF_CODE.4m.fd \
  -drive if=pflash,format=raw,file="$VARS" \
  -drive file="$ISO",format=raw,media=cdrom,readonly=on \
  -monitor stdio \
  -boot menu=on
