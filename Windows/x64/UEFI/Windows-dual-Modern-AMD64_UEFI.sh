#!/usr/bin/env bash
# Windows dual-boot VM (x86_64, UEFI, QEMU/KVM). No Secure Boot/TPM.
#   ./Windows-dual-Modern-AMD64_UEFI.sh                     run
#   RAM=8G CPUS=6 ./Windows-dual-Modern-AMD64_UEFI.sh       override for one run
#   DRY_RUN=true ./Windows-dual-Modern-AMD64_UEFI.sh        print the command only
set -euo pipefail

# ================= CONFIG (fork me: edit this block) =================
NAME="${NAME:-windows-dual}"
UUID="${UUID:-}"              # empty = generate once, saved next to VARS

DISK="${DISK:-}"              # required, e.g. "$HOME/vm/win11.qcow2"
DISK2="${DISK2:-}"            # second OS, e.g. "$HOME/vm/win10.qcow2" (empty = off)
USB_DISK="${USB_DISK:-}"      # virtual USB stick (empty = off)
BOOT="${BOOT:-1}"             # which disk boots first: 1 or 2
VARS="${VARS:-}"              # required, e.g. "$HOME/vm/win_VARS.fd"
ISO="${ISO:-}"                # Windows ISO; empty after install
VIRTIO_ISO="${VIRTIO_ISO:-}"  # virtio-win.iso (drivers)
DISK_SIZE="${DISK_SIZE:-50G}" # sizes are used only for missing files
DISK2_SIZE="${DISK2_SIZE:-50G}"
USB_SIZE="${USB_SIZE:-16G}"
EXTRA_DISKS="${EXTRA_DISKS:-}"  # data disks, ":"-separated, e.g. "$HOME/vm/data.qcow2:$HOME/vm/games.raw"
EXTRA_DISK_SIZE="${EXTRA_DISK_SIZE:-32G}" # used only for missing files

CPUS="${CPUS:-4}"             # vCPUs
RAM="${RAM:-4G}"

VIRTIO="${VIRTIO:-true}"      # false = SATA/e1000e/USB, no drivers needed
GPU3D="${GPU3D:-true}"        # false = plain VGA, no 3D
VENUS="${VENUS:-true}"        # Vulkan (needs GPU3D=true)
GPU_MEM="${GPU_MEM:-1G}"      # Vulkan blob window
RES_X="${RES_X:-1920}"
RES_Y="${RES_Y:-1080}"
DISPLAY_UI="${DISPLAY_UI:-sdl}"   # sdl | gtk | none (serial console)
FULLSCREEN="${FULLSCREEN:-false}"
MOUSE="${MOUSE:-tablet}"      # tablet = desktop | mouse = FPS games
SHOW_CURSOR="${SHOW_CURSOR:-true}" # gtk + MOUSE=mouse: keep the cursor visible
XWAYLAND="${XWAYLAND:-false}" # true = SDL via XWayland with MOUSE=mouse (try if the mouse is stuck)
WARP_FIX="${WARP_FIX:-true}"  # MOUSE=mouse: stop QEMU warping the pointer (drift fix)
AUDIO="${AUDIO:-pipewire}"    # pipewire | pa | none
NET="${NET:-true}"
RDP_PORT="${RDP_PORT:-}"      # e.g. 3389 (reachable from this PC only)

EXTRA=()                      # any additional QEMU flags
# =====================================================================

OVMF_DIR="${OVMF_DIR:-/usr/share/edk2/x64}"
DRY_RUN="${DRY_RUN:-false}"
die() { echo "Error: $*" >&2; exit 1; }

# ---- checks ----
for v in VIRTIO GPU3D VENUS FULLSCREEN SHOW_CURSOR XWAYLAND WARP_FIX NET DRY_RUN; do
  [[ "${!v}" == true || "${!v}" == false ]] || die "$v must be true or false."
done
[[ "$CPUS" =~ ^[1-9][0-9]*$ ]] || die "CPUS must be a positive number."
[[ "$RAM" =~ ^[1-9][0-9]*[MG]$ ]] || die "RAM must look like 4096M or 4G."
[[ -z "$RDP_PORT" || "$RDP_PORT" =~ ^[0-9]+$ ]] || die "RDP_PORT must be a number."
[[ "$DISPLAY_UI" == sdl || "$DISPLAY_UI" == gtk || "$DISPLAY_UI" == none ]] || die "DISPLAY_UI must be sdl, gtk or none."
[[ "$MOUSE" == tablet || "$MOUSE" == mouse ]] || die "MOUSE must be tablet or mouse."
[[ "$AUDIO" == pipewire || "$AUDIO" == pa || "$AUDIO" == none ]] || die "AUDIO must be pipewire, pa or none."
[ -n "$DISK" ] || die "Set DISK."
[ -n "$VARS" ] || die "Set VARS."
[ -z "$ISO" ] || [ -f "$ISO" ] || die "ISO not found: $ISO"
[ -z "$VIRTIO_ISO" ] || [ -f "$VIRTIO_ISO" ] || die "VIRTIO_ISO not found: $VIRTIO_ISO"

[[ "$BOOT" == 1 || "$BOOT" == 2 ]] || die "BOOT must be 1 or 2."
[[ "$BOOT" == 1 || -n "$DISK2" ]] || die "BOOT=2 needs DISK2."
[[ -z "$DISK2" || "$DISK2" != "$DISK" ]] || die "DISK2 must differ from DISK."
[[ -z "$USB_DISK" || ( "$USB_DISK" != "$DISK" && "$USB_DISK" != "$DISK2" ) ]] || die "USB_DISK must be its own file."

fmt() {
  case "$1" in
    *.qcow2) echo qcow2 ;;
    *.raw) echo raw ;;
    *) die "$1 must end in .qcow2 or .raw" ;;
  esac
}
DISK_FMT=$(fmt "$DISK")
[ -z "$DISK2" ] || DISK2_FMT=$(fmt "$DISK2")
[ -z "$USB_DISK" ] || USB_FMT=$(fmt "$USB_DISK")

# ---- extra data disks ----
IFS=: read -ra DATA_DISKS <<< "$EXTRA_DISKS"
SEEN=("$DISK" "$DISK2" "$USB_DISK")
for i in "${!DATA_DISKS[@]}"; do
  d="${DATA_DISKS[i]}"
  [ -n "$d" ] || die "EXTRA_DISKS has an empty entry."
  [[ "$d" == *.qcow2 || "$d" == *.raw ]] || die "$d must end in .qcow2 or .raw"
  for s in "${SEEN[@]}"; do
    [ -z "$s" ] || [ "$(realpath -m -- "$d")" != "$(realpath -m -- "$s")" ] || die "$d is attached twice."
  done
  SEEN+=("$d")
done
[ "$VIRTIO" = true ] || (( ${#DATA_DISKS[@]} <= 6 )) || die "VIRTIO=false supports at most 6 EXTRA_DISKS."

if [ "$DRY_RUN" = false ]; then
  command -v qemu-system-x86_64 >/dev/null || die "QEMU not installed."
  [ -w /dev/kvm ] || die "No access to /dev/kvm (enable virtualization / check permissions)."
  [ -f "$OVMF_DIR/OVMF_CODE.4m.fd" ] || die "OVMF missing (install edk2-ovmf)."
  # Create missing disk / NVRAM; existing files are never touched
  [ -f "$DISK" ] || qemu-img create -f "$DISK_FMT" "$DISK" "$DISK_SIZE"
  for d in "${DATA_DISKS[@]}"; do
    [ -f "$d" ] || qemu-img create -f "${d##*.}" "$d" "$EXTRA_DISK_SIZE"
  done
  [ -z "$DISK2" ] || [ -f "$DISK2" ] || qemu-img create -f "$DISK2_FMT" "$DISK2" "$DISK2_SIZE"
  [ -z "$USB_DISK" ] || [ -f "$USB_DISK" ] || qemu-img create -f "$USB_FMT" "$USB_DISK" "$USB_SIZE"
  [ -f "$VARS" ] || install -m 644 "$OVMF_DIR/OVMF_VARS.4m.fd" "$VARS"
fi

# ---- stable UUID (a new one each boot can upset activation) ----
if [ -z "$UUID" ]; then
  UUID_FILE="${VARS%.fd}.uuid"
  if [ -s "$UUID_FILE" ]; then UUID="$(cat "$UUID_FILE")"
  else
    UUID="$(cat /proc/sys/kernel/random/uuid)"
    [ "$DRY_RUN" = true ] || echo "$UUID" > "$UUID_FILE"
  fi
fi

# ---- CPU topology (SMT pairs when CPUS is even) ----
CPU="host,hv-passthrough"   # Hyper-V enlightenments
THREADS=1
if (( CPUS % 2 == 0 )); then
  if grep -q AuthenticAMD /proc/cpuinfo; then CPU+=",+topoext"; THREADS=2
  elif grep -q GenuineIntel /proc/cpuinfo; then THREADS=2
  fi
fi

# CD is always bootindex 2, so an empty first disk falls through to it
BOOT1=1; BOOT2=3
[ "$BOOT" = 1 ] || { BOOT1=3; BOOT2=1; }

ARGS=(
  -device qemu-xhci,id=xhci
  -name "$NAME" -uuid "$UUID"
  -machine q35,accel=kvm,vmport=off,memory-backend=mem1
  -cpu "$CPU"
  -smp "$CPUS,sockets=1,cores=$((CPUS / THREADS)),threads=$THREADS"
  -m "$RAM"
  -object "memory-backend-memfd,id=mem1,size=$RAM,share=on"
  -drive "if=pflash,format=raw,unit=0,readonly=on,file=$OVMF_DIR/OVMF_CODE.4m.fd"
  -drive "if=pflash,format=raw,unit=1,file=$VARS"
  -drive "file=$DISK,format=$DISK_FMT,if=none,id=sysdisk,cache=none,aio=io_uring,discard=unmap"
  -rtc base=localtime,driftfix=slew
  -boot menu=on
)

# ---- graphics ----
if [ "$DISPLAY_UI" = none ]; then
  ARGS+=(-display none -serial mon:stdio -vga std)
else
  UI="$DISPLAY_UI"
  if [ "$GPU3D" = true ]; then
    GPU="virtio-vga-gl,edid=on,xres=$RES_X,yres=$RES_Y"
    [ "$VENUS" = false ] || GPU+=",hostmem=$GPU_MEM,blob=true,venus=true"
    UI+=",gl=on"
  else
    GPU="VGA,edid=on,xres=$RES_X,yres=$RES_Y"
  fi
  [ "$FULLSCREEN" = false ] || UI+=",full-screen=on"
  # QEMU's GTK window blanks the cursor while grabbed. Not for SDL: there,
  # show-cursor=on would also turn off relative mouse mode.
  if [ "$DISPLAY_UI" = gtk ] && [ "$MOUSE" = mouse ] && [ "$SHOW_CURSOR" = true ]; then
    UI+=",show-cursor=on"
  fi
  ARGS+=(-vga none -device "$GPU" -display "$UI" -monitor stdio)
fi

# ---- disk + input ----
if [ "$VIRTIO" = true ]; then
  ARGS+=(
    -object iothread,id=iothread0
    -device "virtio-blk-pci,drive=sysdisk,iothread=iothread0,discard=on,bootindex=$BOOT1"
    -device virtio-keyboard-pci
    -device "virtio-$MOUSE-pci"
  )
  NIC=virtio-net-pci
else
  ARGS+=(
    -device "ide-hd,drive=sysdisk,bus=ide.1,bootindex=$BOOT1"
    -device usb-kbd,bus=xhci.0
    -device "usb-$MOUSE,bus=xhci.0"
  )
  NIC=e1000e
fi

# ---- second OS disk ----
if [ -n "$DISK2" ]; then
  ARGS+=(-drive "file=$DISK2,format=$DISK2_FMT,if=none,id=disk2,cache=none,aio=io_uring,discard=unmap")
  if [ "$VIRTIO" = true ]; then
    ARGS+=(-device "virtio-blk-pci,drive=disk2,iothread=iothread0,discard=on,bootindex=$BOOT2")
  else
    ARGS+=(-device "ide-hd,drive=disk2,bus=ide.3,bootindex=$BOOT2")
  fi
fi

# ---- virtual USB stick ----
if [ -n "$USB_DISK" ]; then
  ARGS+=(
    -drive "file=$USB_DISK,format=$USB_FMT,if=none,id=usbdisk1"
    -device usb-storage,bus=xhci.0,drive=usbdisk1,removable=on
  )
fi

# ---- extra data disks (never bootable by default) ----
if [ "$VIRTIO" = false ] && (( ${#DATA_DISKS[@]} )); then
  ARGS+=(-device ich9-ahci,id=ahci1)   # separate controller, 6 free ports
fi
for i in "${!DATA_DISKS[@]}"; do
  d="${DATA_DISKS[i]}"
  ARGS+=(-drive "file=$d,format=${d##*.},if=none,id=data$i,cache=none,aio=io_uring,discard=unmap")
  if [ "$VIRTIO" = true ]; then
    ARGS+=(-device "virtio-blk-pci,drive=data$i,iothread=iothread0,discard=on,serial=data$i")
  else
    ARGS+=(-device "ide-hd,drive=data$i,bus=ahci1.$i,serial=data$i")
  fi
done

# ---- installer ----
if [ -n "$ISO" ]; then
  ARGS+=(
    -drive "file=$ISO,format=raw,if=none,id=cd0,media=cdrom,readonly=on"
    -device ide-cd,drive=cd0,bus=ide.0,bootindex=2
  )
fi

if [ -n "$VIRTIO_ISO" ]; then
  ARGS+=(
    -drive "file=$VIRTIO_ISO,format=raw,if=none,id=cd1,media=cdrom,readonly=on"
    -device ide-cd,drive=cd1,bus=ide.2
  )
fi

# ---- audio ----
if [ "$AUDIO" != none ]; then
  ARGS+=(-audiodev "$AUDIO,id=snd0" -device ich9-intel-hda -device hda-duplex,audiodev=snd0)
fi

# ---- network ----
if [ "$NET" = true ]; then
  NETDEV="user,id=n0"
  [ -z "$RDP_PORT" ] || NETDEV+=",hostfwd=tcp:127.0.0.1:$RDP_PORT-:3389"
  ARGS+=(-netdev "$NETDEV" -device "$NIC,netdev=n0")
else
  ARGS+=(-nic none)
fi

# ---- host session ----
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ "$DISPLAY_UI" != none ] && [ -n "${WAYLAND_DISPLAY:-}" ]; then
  if [ "$MOUSE" = mouse ] && [ -n "${DISPLAY:-}" ] &&
     { [ "$DISPLAY_UI" = gtk ] || [ "$XWAYLAND" = true ]; }; then
    # GTK can't warp the pointer on native Wayland, so it uses XWayland.
    # SDL stays native: on XWayland, warps can make the pointer drift or jump.
    export SDL_VIDEODRIVER=x11 GDK_BACKEND=x11
  else
    export SDL_VIDEODRIVER=wayland
  fi
fi

CMD=(qemu-system-x86_64 "${ARGS[@]}" "${EXTRA[@]}" "$@")
if [ "$DRY_RUN" = true ]; then
  printf '%q ' "${CMD[@]}"; echo
  exit 0
fi
# ---- pointer warp fix (gaming mouse drift), built into this script ----
if [ "$DISPLAY_UI" != none ] && [ "$MOUSE" = mouse ] && [ "$WARP_FIX" = true ]; then
  command -v cc >/dev/null || die "C compiler needed for the mouse fix (install gcc, or set WARP_FIX=false)."
  SO="${XDG_CACHE_HOME:-$HOME/.cache}/qemu-templates/nowarp.so"
  mkdir -p "$(dirname -- "$SO")"
  cc -shared -fPIC -O2 -o "$SO.$$" -x c - -ldl <<'NOWARP_C'
/* Stops QEMU from warping the host pointer in relative (gaming) mouse mode.
 * QEMU passes guest cursor coordinates to the warp call without correcting for
 * window scale or borders, which shows up as pointer drift and jumps.
 * Built below and loaded with LD_PRELOAD when MOUSE=mouse. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stddef.h>

static void *real(const char *name, const char *lib)
{
    void *f = dlsym(RTLD_NEXT, name);
    if (!f) {
        void *h = dlopen(lib, RTLD_LAZY | RTLD_NOLOAD);
        if (h) f = dlsym(h, name);
    }
    return f;
}

/* SDL: drop the warp while in relative mode. */
void SDL_WarpMouseInWindow(void *window, int x, int y)
{
    const char *lib = "libSDL2-2.0.so.0";
    int (*relative)(void) = real("SDL_GetRelativeMouseMode", lib);
    void (*warp)(void *, int, int) = real("SDL_WarpMouseInWindow", lib);

    if (warp && !(relative && relative()))
        warp(window, x, y);
}

/* GTK: only allow the jump back to the monitor centre, which QEMU needs so the
 * pointer doesn't stop at the screen edge. */
void gdk_device_warp(void *device, void *screen, int x, int y)
{
    const char *lib = "libgdk-3.so.0";
    void *(*get_display)(void *) = real("gdk_device_get_display", lib);
    void (*get_pos)(void *, void **, int *, int *) = real("gdk_device_get_position", lib);
    void *(*monitor_at)(void *, int, int) = real("gdk_display_get_monitor_at_point", lib);
    void (*geometry)(void *, int *) = real("gdk_monitor_get_geometry", lib);
    void (*warp)(void *, void *, int, int) = real("gdk_device_warp", lib);
    int px = 0, py = 0, r[4]; /* x, y, width, height */

    if (!warp || !get_display || !get_pos || !monitor_at || !geometry)
        return;
    get_pos(device, NULL, &px, &py);
    geometry(monitor_at(get_display(device), px, py), r);
    if (x == r[0] + r[2] / 2 && y == r[1] + r[3] / 2)
        warp(device, screen, x, y);
}
NOWARP_C
  mv -f "$SO.$$" "$SO"
  export LD_PRELOAD="$SO${LD_PRELOAD:+:$LD_PRELOAD}"
fi

exec "${CMD[@]}"
