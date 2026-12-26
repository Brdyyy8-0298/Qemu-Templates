#!/usr/bin/env bash
# Windows 10/11 ARM64 VM (UEFI, QEMU). No Secure Boot.
#   DISK="$HOME/vm/windows-arm64.qcow2" VARS="$HOME/vm/windows-arm64_VARS.fd" ./Windows-arm64-UEFI.sh              run
#   RAM=8G CPUS=6 ./Windows-arm64-UEFI.sh     override for one run (after setting DISK and VARS)
#   DRY_RUN=true ./Windows-arm64-UEFI.sh      print the command only
set -euo pipefail

# ================= CONFIG (fork me: edit this block) =================
NAME="${NAME:-windows-arm64-uefi}"
UUID="${UUID:-}"              # empty = generate once, saved next to VARS

DISK="${DISK:-}"              # required, e.g. "$HOME/vm/windows.qcow2"
VARS="${VARS:-}"              # required, e.g. "$HOME/vm/windows_VARS.fd"
ISO="${ISO:-}"                # installer ISO; empty after install
VIRTIO_ISO="${VIRTIO_ISO:-}"  # virtio-win.iso (drivers)
DISK_SIZE="${DISK_SIZE:-64G}" # used only if DISK does not exist yet
EXTRA_DISKS="${EXTRA_DISKS:-}" # data disks, ":"-separated
EXTRA_DISK_SIZE="${EXTRA_DISK_SIZE:-32G}" # used only for missing files

CPUS="${CPUS:-4}"             # vCPUs
RAM="${RAM:-4G}"

VIRTIO="${VIRTIO:-false}"     # false = NVMe disk, for guests without virtio
TPM="${TPM:-true}"            # TPM 2.0 via swtpm (Windows 11)
DISPLAY_UI="${DISPLAY_UI:-sdl}" # sdl | gtk | none (serial console)
FULLSCREEN="${FULLSCREEN:-false}"
MOUSE="${MOUSE:-tablet}"      # tablet = desktop | mouse = FPS games
SHOW_CURSOR="${SHOW_CURSOR:-true}" # gtk + MOUSE=mouse: keep the cursor visible
XWAYLAND="${XWAYLAND:-false}" # true = SDL via XWayland with MOUSE=mouse
WARP_FIX="${WARP_FIX:-true}"  # MOUSE=mouse: stop QEMU warping the pointer
AUDIO="${AUDIO:-pipewire}"    # pipewire | pa | none
NET="${NET:-true}"
RDP_PORT="${RDP_PORT:-}"      # e.g. 3389 (reachable from this PC only)
ACCEL="${ACCEL:-auto}"        # auto | kvm | tcg (software emulation)

EXTRA=()                      # any additional QEMU flags
# =====================================================================

DRY_RUN="${DRY_RUN:-false}"
die() { echo "Error: $*" >&2; exit 1; }

# ---- checks ----
for v in VIRTIO TPM FULLSCREEN SHOW_CURSOR XWAYLAND WARP_FIX NET DRY_RUN; do
  [[ "${!v}" == true || "${!v}" == false ]] || die "$v must be true or false."
done
[[ "$CPUS" =~ ^[1-9][0-9]*$ ]] || die "CPUS must be a positive number."
[[ "$RAM" =~ ^[1-9][0-9]*[MG]$ ]] || die "RAM must look like 4096M or 4G."
[[ -z "$RDP_PORT" || "$RDP_PORT" =~ ^[0-9]+$ ]] || die "RDP_PORT must be a number."
[[ "$DISPLAY_UI" =~ ^(sdl|gtk|none)$ ]] || die "DISPLAY_UI must be sdl, gtk or none."
[[ "$MOUSE" =~ ^(tablet|mouse)$ ]] || die "MOUSE must be tablet or mouse."
[[ "$AUDIO" =~ ^(pipewire|pa|none)$ ]] || die "AUDIO must be pipewire, pa or none."
[[ "$ACCEL" =~ ^(auto|kvm|tcg)$ ]] || die "ACCEL must be auto, kvm or tcg."
[ -n "$DISK" ] || die "Set DISK."
[ -n "$VARS" ] || die "Set VARS."
[ -z "$ISO" ] || [ -f "$ISO" ] || die "ISO not found: $ISO"
[ -z "$VIRTIO_ISO" ] || [ -f "$VIRTIO_ISO" ] || die "VIRTIO_ISO not found: $VIRTIO_ISO"

fmt() {
  case "$1" in
    *.qcow2) echo qcow2 ;;
    *.raw) echo raw ;;
    *) die "$1 must end in .qcow2 or .raw" ;;
  esac
}
DISK_FMT=$(fmt "$DISK")

# ---- extra data disks ----
IFS=: read -ra DATA_DISKS <<< "$EXTRA_DISKS"
SEEN=("$DISK")
for d in "${DATA_DISKS[@]}"; do
  [ -n "$d" ] || die "EXTRA_DISKS has an empty entry."
  fmt "$d" >/dev/null
  for s in "${SEEN[@]}"; do
    [ "$(realpath -m -- "$d")" != "$(realpath -m -- "$s")" ] || die "$d is attached twice."
  done
  SEEN+=("$d")
done
(( ${#DATA_DISKS[@]} <= 6 )) || die "At most 6 EXTRA_DISKS."

# ---- acceleration ----
if [ "$ACCEL" = auto ]; then
  ACCEL=tcg
  if [[ "$(uname -m)" == aarch64 ]] && [ -w /dev/kvm ]; then ACCEL=kvm; fi
fi
[ "$ACCEL" = kvm ] || echo "Note: no KVM for this guest, using software emulation (slow)." >&2

# ---- UEFI firmware (first readable file wins; FW_CODE / FW_VARS override) ----
find_fw() {
  local f
  for f in "$@"; do [ -r "$f" ] && { echo "$f"; return 0; }; done
  return 1
}
if command -v qemu-system-aarch64 >/dev/null; then
  QEMU_SHARE="$(dirname -- "$(dirname -- "$(readlink -f "$(command -v qemu-system-aarch64)")")")/share/qemu"
else
  QEMU_SHARE=/usr/share/qemu
fi
FW_CODE="${FW_CODE:-$(find_fw /usr/share/AAVMF/AAVMF_CODE.no-secboot.fd /usr/share/AAVMF/AAVMF_CODE.fd /usr/share/edk2/aarch64/QEMU_EFI-pflash.raw "$QEMU_SHARE/edk2-aarch64-code.fd" || true)}"
FW_VARS="${FW_VARS:-$(find_fw /usr/share/AAVMF/AAVMF_VARS.fd /usr/share/edk2/aarch64/vars-template-pflash.raw "$QEMU_SHARE/edk2-arm-vars.fd" || true)}"
[ -r "$FW_CODE" ] || die "UEFI firmware not found. Set FW_CODE."
[ -r "$FW_VARS" ] || die "UEFI vars template not found. Set FW_VARS."

if [ "$DRY_RUN" = false ]; then
  command -v qemu-system-aarch64 >/dev/null || die "qemu-system-aarch64 not installed."
  [ "$TPM" = false ] || command -v swtpm >/dev/null || die "swtpm not installed (or set TPM=false)."
  # Create missing disks / NVRAM; existing files are never touched
  [ -f "$DISK" ] || qemu-img create -f "$DISK_FMT" "$DISK" "$DISK_SIZE"
  for d in "${DATA_DISKS[@]}"; do
    [ -f "$d" ] || qemu-img create -f "$(fmt "$d")" "$d" "$EXTRA_DISK_SIZE"
  done
  [ -f "$VARS" ] || install -m 644 "$FW_VARS" "$VARS"
fi

# ---- stable UUID ----
if [ -z "$UUID" ]; then
  UUID_FILE="${VARS%.fd}.uuid"
  if [ -s "$UUID_FILE" ]; then UUID="$(cat "$UUID_FILE")"
  else
    UUID="$(cat /proc/sys/kernel/random/uuid)"
    [ "$DRY_RUN" = true ] || echo "$UUID" > "$UUID_FILE"
  fi
fi

# ---- CPU ----
if [ "$ACCEL" = kvm ]; then CPU=host; else CPU=max; fi
SMP="$CPUS"

ARGS=(
  -name "$NAME" -uuid "$UUID"
  -machine "virt,accel=$ACCEL"
  -cpu "$CPU"
  -smp "$SMP"
  -m "$RAM"
  -drive "if=pflash,format=raw,unit=0,readonly=on,file=$FW_CODE"
  -drive "if=pflash,format=raw,unit=1,file=$VARS"
  -drive "file=$DISK,format=$DISK_FMT,if=none,id=sysdisk,discard=unmap"
  -rtc base=localtime
  -boot menu=on
)

# ---- graphics + console ----
if [ "$DISPLAY_UI" = none ]; then
  ARGS+=(-display none -serial mon:stdio)
else
  UI="$DISPLAY_UI"
  [ "$FULLSCREEN" = false ] || UI+=",full-screen=on"
  [[ "$DISPLAY_UI" != gtk || "$MOUSE" != mouse || "$SHOW_CURSOR" != true ]] || UI+=",show-cursor=on"
  # ramfb: Windows ARM64 has no built-in virtio-gpu driver
  ARGS+=(-device ramfb -display "$UI" -monitor stdio)
fi

# ---- disk + input ----
ARGS+=(-device qemu-xhci -device usb-kbd -device "usb-$MOUSE")
if [ "$VIRTIO" = true ]; then
  ARGS+=(-device virtio-blk-pci,drive=sysdisk,bootindex=1)
  NIC=virtio-net-pci
else
  ARGS+=(-device nvme,drive=sysdisk,serial=sys0,bootindex=1)
  NIC=e1000e
fi
NIC=virtio-net-pci   # install NetKVM (ARM64) from virtio-win for network

# ---- extra data disks (never bootable by default) ----
if [ "$VIRTIO" = false ] && (( ${#DATA_DISKS[@]} )); then
  ARGS+=(-device ich9-ahci,id=ahci1)
fi
for i in "${!DATA_DISKS[@]}"; do
  d="${DATA_DISKS[i]}"
  ARGS+=(-drive "file=$d,format=$(fmt "$d"),if=none,id=data$i,discard=unmap")
  if [ "$VIRTIO" = true ]; then
    ARGS+=(-device "virtio-blk-pci,drive=data$i,serial=data$i")
  else
    ARGS+=(-device "ide-hd,drive=data$i,bus=ahci1.$i,serial=data$i")
  fi
done

# ---- installer ----
if [ -n "$ISO" ]; then
  ARGS+=(
    -drive "file=$ISO,format=raw,if=none,id=cd0,media=cdrom,readonly=on"
    -device usb-storage,drive=cd0,bootindex=2
  )
fi
if [ -n "$VIRTIO_ISO" ]; then
  ARGS+=(
    -drive "file=$VIRTIO_ISO,format=raw,if=none,id=cd1,media=cdrom,readonly=on"
    -device usb-storage,drive=cd1
  )
fi

# ---- audio ----
if [ "$AUDIO" != none ]; then
  ARGS+=(-audiodev "$AUDIO,id=snd0")
  ARGS+=(-device usb-audio,audiodev=snd0)
fi

# ---- network ----
if [ "$NET" = true ]; then
  NETDEV="user,id=n0"
  [ -z "$RDP_PORT" ] || NETDEV+=",hostfwd=tcp:127.0.0.1:$RDP_PORT-:3389"
  ARGS+=(-netdev "$NETDEV" -device "$NIC,netdev=n0")
else
  ARGS+=(-nic none)
fi

# ---- TPM 2.0 ----
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ "$TPM" = true ]; then
  TPM_DIR="${VARS%.fd}.tpm"
  TPM_SOCK="$XDG_RUNTIME_DIR/swtpm-$UUID.sock"
  ARGS+=(
    -chardev "socket,id=chrtpm,path=$TPM_SOCK"
    -tpmdev emulator,id=tpm0,chardev=chrtpm
    -device tpm-tis-device,tpmdev=tpm0
  )
fi

# ---- host session ----
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -n "${WAYLAND_DISPLAY:-}" ]; then
  if [ "$MOUSE" = mouse ] && [ -n "${DISPLAY:-}" ] &&
     { [ "$DISPLAY_UI" = gtk ] || [ "$XWAYLAND" = true ]; }; then
    # GTK can't warp the pointer on native Wayland, so it uses XWayland.
    # SDL stays native: on XWayland, warps can make the pointer drift or jump.
    export SDL_VIDEODRIVER=x11 GDK_BACKEND=x11
  else
    export SDL_VIDEODRIVER=wayland
  fi
fi

CMD=(qemu-system-aarch64 "${ARGS[@]}" "${EXTRA[@]}" "$@")
if [ "$DRY_RUN" = true ]; then
  printf '%q ' "${CMD[@]}"; echo
  exit 0
fi
# ---- pointer warp fix (gaming mouse drift), built into this script ----
if [ "$MOUSE" = mouse ] && [ "$WARP_FIX" = true ]; then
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

# Started last so a failed check never leaves it running.
if [ "$TPM" = true ]; then
  mkdir -p "$TPM_DIR"
  swtpm socket --tpm2 --tpmstate dir="$TPM_DIR" \
    --ctrl type=unixio,path="$TPM_SOCK" --terminate --daemon
fi

exec "${CMD[@]}"
