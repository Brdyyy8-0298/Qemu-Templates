# shellcheck shell=bash
# Shared launcher for the thin VM scripts. Do not run directly.
# The calling script sets: GUEST (anyos|windows) ARCH (x86|x64|arm32|arm64)
# FW (bios|uefi), optional per-target defaults, and EXTRA=().

die() { echo "Error: $*" >&2; exit 1; }
[ -n "${GUEST:-}" ] && [ -n "${ARCH:-}" ] && [ -n "${FW:-}" ] || die "Run one of the scripts under AnyOS/ or Windows/."

NAME="${NAME:-$GUEST-$ARCH-$FW}"
DISK="${DISK:-}"                 # required
VARS="${VARS:-}"                 # required for UEFI
ISO="${ISO:-}"
VIRTIO_ISO="${VIRTIO_ISO:-}"
DISK_SIZE="${DISK_SIZE:-32G}"
EXTRA_DISKS="${EXTRA_DISKS:-}"   # ":"-separated
EXTRA_DISK_SIZE="${EXTRA_DISK_SIZE:-32G}"
CPUS="${CPUS:-2}"
RAM="${RAM:-2G}"
VIRTIO="${VIRTIO:-true}"
GPU3D="${GPU3D:-false}"
VENUS="${VENUS:-false}"
GPU_MEM="${GPU_MEM:-1G}"
DISPLAY_UI="${DISPLAY_UI:-sdl}"  # sdl | gtk | none (serial console only)
MOUSE="${MOUSE:-tablet}"
AUDIO="${AUDIO:-pipewire}"       # pipewire | pa | none
SOUND="${SOUND:-hda}"            # hda | ac97 (Windows XP)
NET="${NET:-true}"
SSH_PORT="${SSH_PORT:-}"
RDP_PORT="${RDP_PORT:-}"
ACCEL="${ACCEL:-auto}"           # auto | kvm | tcg
DRY_RUN="${DRY_RUN:-false}"

# ---- checks ----
for v in VIRTIO GPU3D VENUS NET DRY_RUN; do
  [[ "${!v}" == true || "${!v}" == false ]] || die "$v must be true or false."
done
[[ "$CPUS" =~ ^[1-9][0-9]*$ ]] || die "CPUS must be a positive number."
[[ "$RAM" =~ ^[1-9][0-9]*[MG]$ ]] || die "RAM must look like 2048M or 2G."
[[ "$DISPLAY_UI" =~ ^(sdl|gtk|none)$ ]] || die "DISPLAY_UI must be sdl, gtk or none."
[[ "$MOUSE" =~ ^(tablet|mouse)$ ]] || die "MOUSE must be tablet or mouse."
[[ "$AUDIO" =~ ^(pipewire|pa|none)$ ]] || die "AUDIO must be pipewire, pa or none."
[[ "$SOUND" =~ ^(hda|ac97)$ ]] || die "SOUND must be hda or ac97."
[[ "$ACCEL" =~ ^(auto|kvm|tcg)$ ]] || die "ACCEL must be auto, kvm or tcg."
for v in SSH_PORT RDP_PORT; do
  [[ -z "${!v}" || "${!v}" =~ ^[0-9]+$ ]] || die "$v must be a number."
done
[ -n "$DISK" ] || die "Set DISK."
[ "$FW" != uefi ] || [ -n "$VARS" ] || die "Set VARS."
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

# ---- emulator, machine, acceleration ----
case "$ARCH" in
  x86)   QEMU=qemu-system-i386;    MACHINE="${MACHINE:-q35}";  NATIVE="x86_64 i686" ;;
  x64)   QEMU=qemu-system-x86_64;  MACHINE="${MACHINE:-q35}";  NATIVE="x86_64" ;;
  arm64) QEMU=qemu-system-aarch64; MACHINE="${MACHINE:-virt}"; NATIVE="aarch64" ;;
  arm32) QEMU=qemu-system-arm;     MACHINE="${MACHINE:-virt}"; NATIVE="armv7l" ;;
  *) die "Unknown ARCH: $ARCH" ;;
esac
if [ "$ACCEL" = auto ]; then
  ACCEL=tcg
  if [[ " $NATIVE " == *" $(uname -m) "* ]] && [ -w /dev/kvm ]; then ACCEL=kvm; fi
fi
if [ "$ACCEL" = kvm ]; then CPU="${CPU:-host}"
else
  case "$ARCH" in
    x86) CPU="${CPU:-qemu32}" ;;
    x64) CPU="${CPU:-max}" ;;
    arm64) CPU="${CPU:-cortex-a72}" ;;
    arm32) CPU="${CPU:-cortex-a15}" ;;
  esac
  echo "Note: no KVM for this guest, using software emulation (slow)." >&2
fi
if [ "$GUEST" = windows ] && [ "$ACCEL" = kvm ] && [ "$CPU" = host ]; then
  CPU="host,hv_relaxed,hv_vapic,hv_spinlocks=0x1fff,hv_time"
fi

# ---- firmware ----
# First readable file wins. FW_CODE / FW_VARS override the search.
find_fw() {
  local f
  for f in "$@"; do [ -r "$f" ] && { echo "$f"; return 0; }; done
  return 1
}
QEMU_SHARE="${QEMU_SHARE:-}"
if [ -z "$QEMU_SHARE" ]; then
  if command -v "$QEMU" >/dev/null; then
    QEMU_SHARE="$(dirname -- "$(dirname -- "$(readlink -f "$(command -v "$QEMU")")")")/share/qemu"
  else QEMU_SHARE=/usr/share/qemu
  fi
fi
FW_CODE="${FW_CODE:-}"; FW_VARS="${FW_VARS:-}"
if [ "$FW" = uefi ]; then
  case "$ARCH" in
    x86)
      code=("$QEMU_SHARE/edk2-i386-code.fd" /usr/share/OVMF/OVMF32_CODE_4M.fd /usr/share/edk2/ia32/OVMF_CODE.4m.fd /usr/share/edk2/ia32/OVMF_CODE.fd)
      vars=("$QEMU_SHARE/edk2-i386-vars.fd" /usr/share/OVMF/OVMF32_VARS_4M.fd /usr/share/edk2/ia32/OVMF_VARS.4m.fd /usr/share/edk2/ia32/OVMF_VARS.fd) ;;
    x64)
      code=(${OVMF_DIR:+"$OVMF_DIR/OVMF_CODE.4m.fd"} /usr/share/edk2/x64/OVMF_CODE.4m.fd /usr/share/OVMF/OVMF_CODE_4M.fd)
      vars=(${OVMF_DIR:+"$OVMF_DIR/OVMF_VARS.4m.fd"} /usr/share/edk2/x64/OVMF_VARS.4m.fd /usr/share/OVMF/OVMF_VARS_4M.fd) ;;
    arm64)
      code=(/usr/share/AAVMF/AAVMF_CODE.no-secboot.fd /usr/share/AAVMF/AAVMF_CODE.fd /usr/share/edk2/aarch64/QEMU_EFI-pflash.raw "$QEMU_SHARE/edk2-aarch64-code.fd")
      vars=(/usr/share/AAVMF/AAVMF_VARS.fd /usr/share/edk2/aarch64/vars-template-pflash.raw "$QEMU_SHARE/edk2-arm-vars.fd") ;;
    arm32)
      code=(/usr/share/AAVMF/AAVMF32_CODE.fd /usr/share/edk2/arm/QEMU_EFI-pflash.raw "$QEMU_SHARE/edk2-arm-code.fd")
      vars=(/usr/share/AAVMF/AAVMF32_VARS.fd /usr/share/edk2/arm/vars-template-pflash.raw "$QEMU_SHARE/edk2-arm-vars.fd") ;;
  esac
  [ -n "$FW_CODE" ] || FW_CODE=$(find_fw "${code[@]}") || die "No $ARCH UEFI firmware found. Set FW_CODE and FW_VARS."
  [ -n "$FW_VARS" ] || FW_VARS=$(find_fw "${vars[@]}") || die "No $ARCH UEFI vars template found. Set FW_VARS."
  [ -r "$FW_CODE" ] || die "Cannot read FW_CODE: $FW_CODE"
elif [[ "$ARCH" == arm* ]]; then
  # ARM has no legacy BIOS: U-Boot is used as the firmware instead.
  if [ "$ARCH" = arm64 ]; then ub=(${UBOOT_ARM64:+"$UBOOT_ARM64"} /usr/lib/u-boot/qemu_arm64/u-boot.bin /usr/share/u-boot/qemu_arm64/u-boot.bin)
  else ub=(${UBOOT_ARM32:+"$UBOOT_ARM32"} /usr/lib/u-boot/qemu_arm/u-boot.bin /usr/share/u-boot/qemu_arm/u-boot.bin)
  fi
  [ -n "$FW_CODE" ] || FW_CODE=$(find_fw "${ub[@]}") || die "U-Boot not found. Set FW_CODE=/path/to/u-boot.bin"
  [ -r "$FW_CODE" ] || die "Cannot read FW_CODE: $FW_CODE"
fi

if [ "$DRY_RUN" = false ]; then
  command -v "$QEMU" >/dev/null || die "$QEMU not installed."
  [ -f "$DISK" ] || qemu-img create -f "$DISK_FMT" "$DISK" "$DISK_SIZE"
  for d in "${DATA_DISKS[@]}"; do
    [ -f "$d" ] || qemu-img create -f "$(fmt "$d")" "$d" "$EXTRA_DISK_SIZE"
  done
  if [ "$FW" = uefi ] && [ ! -f "$VARS" ]; then install -m 644 "$FW_VARS" "$VARS"; fi
fi

ARGS=(-name "$NAME" -machine "$MACHINE,accel=$ACCEL" -cpu "$CPU" -smp "$CPUS" -m "$RAM" -boot menu=on)

if [ "$FW" = uefi ]; then
  ARGS+=(-drive "if=pflash,format=raw,unit=0,readonly=on,file=$FW_CODE"
         -drive "if=pflash,format=raw,unit=1,file=$VARS")
elif [[ "$ARCH" == arm* ]]; then
  ARGS+=(-bios "$FW_CODE")
fi   # x86/x64 BIOS = QEMU's built-in SeaBIOS
[ "$GUEST" != windows ] || ARGS+=(-rtc base=localtime,driftfix=slew)

# ---- display + console ----
if [ "$DISPLAY_UI" = none ]; then
  ARGS+=(-display none -serial mon:stdio)
  [[ "$ARCH" == arm* ]] || ARGS+=(-vga std)
else
  UI="$DISPLAY_UI"
  if [[ "$ARCH" == arm* ]]; then
    GPU=virtio-gpu-pci
    [ "$GPU3D" = false ] || { GPU=virtio-gpu-gl-pci; UI+=",gl=on"; }
    ARGS+=(-device "$GPU" -serial mon:stdio)
  elif [ "$VIRTIO" = true ] && [ "$GUEST" = anyos ]; then
    GPU=virtio-vga
    if [ "$GPU3D" = true ]; then
      GPU=virtio-vga-gl; UI+=",gl=on"
      if [ "$VENUS" = true ]; then
        GPU+=",hostmem=$GPU_MEM,blob=true,venus=true"
        ARGS+=(-object "memory-backend-memfd,id=mem1,size=$RAM,share=on" -machine memory-backend=mem1)
      fi
    fi
    ARGS+=(-vga none -device "$GPU" -monitor stdio)
  elif [ "$GPU3D" = true ]; then
    ARGS+=(-vga none -device virtio-vga-gl -monitor stdio); UI+=",gl=on"
  else
    ARGS+=(-vga std -monitor stdio)
  fi
  ARGS+=(-display "$UI")
fi

# ---- input ----
if [[ "$ARCH" == arm* ]]; then
  ARGS+=(-device qemu-xhci -device usb-kbd -device "usb-$MOUSE")
elif [ "$VIRTIO" = true ]; then
  ARGS+=(-device virtio-keyboard-pci -device "virtio-$MOUSE-pci")
  # firmware and installers can't always use virtio input, so keep USB too
  ARGS+=(-device qemu-xhci -device usb-kbd)
elif [[ "$MACHINE" == pc* ]]; then
  ARGS+=(-usb -device "usb-$MOUSE")           # USB 1.1, works on XP
else
  ARGS+=(-device qemu-xhci -device usb-kbd -device "usb-$MOUSE")
fi

# ---- system disk ----
ARGS+=(-drive "file=$DISK,format=$DISK_FMT,if=none,id=sysdisk,discard=unmap")
if [ "$VIRTIO" = true ]; then
  ARGS+=(-device virtio-blk-pci,drive=sysdisk,bootindex=1)
  NIC=virtio-net-pci
elif [[ "$ARCH" == arm* ]]; then
  ARGS+=(-device nvme,drive=sysdisk,serial=sys0,bootindex=1)
  NIC=e1000e
elif [[ "$MACHINE" == pc* ]]; then
  ARGS+=(-device ide-hd,drive=sysdisk,bus=ide.0,unit=0,bootindex=1)
  NIC=e1000
else
  ARGS+=(-device ide-hd,drive=sysdisk,bus=ide.0,bootindex=1)
  NIC=e1000e
fi

# ---- extra disks ----
if (( ${#DATA_DISKS[@]} )); then
  [ "$VIRTIO" = true ] || ARGS+=(-device ich9-ahci,id=ahci1)
  for i in "${!DATA_DISKS[@]}"; do
    d="${DATA_DISKS[i]}"
    ARGS+=(-drive "file=$d,format=$(fmt "$d"),if=none,id=data$i,discard=unmap")
    if [ "$VIRTIO" = true ]; then ARGS+=(-device "virtio-blk-pci,drive=data$i,serial=data$i")
    else ARGS+=(-device "ide-hd,drive=data$i,bus=ahci1.$i,serial=data$i")
    fi
  done
fi

# ---- CD drives ----
[[ "$ARCH" != arm* ]] || [ -z "$ISO$VIRTIO_ISO" ] || ARGS+=(-device virtio-scsi-pci,id=scsi0)
n=0
for iso in "$ISO" "$VIRTIO_ISO"; do
  [ -n "$iso" ] || continue
  ARGS+=(-drive "file=$iso,format=raw,if=none,id=cd$n,media=cdrom,readonly=on")
  boot=""; if [ "$n" = 0 ] && [ -n "$ISO" ]; then boot=",bootindex=2"; fi
  if [[ "$ARCH" == arm* ]]; then ARGS+=(-device "scsi-cd,drive=cd$n,bus=scsi0.0$boot")
  elif [[ "$MACHINE" == pc* ]]; then ARGS+=(-device "ide-cd,drive=cd$n,bus=ide.1,unit=$n$boot")
  else ARGS+=(-device "ide-cd,drive=cd$n,bus=ide.$((n + 1))$boot")
  fi
  n=$((n + 1))
done

# ---- audio ----
if [ "$AUDIO" != none ]; then
  ARGS+=(-audiodev "$AUDIO,id=snd0")
  if [ "$SOUND" = ac97 ]; then ARGS+=(-device AC97,audiodev=snd0)
  else ARGS+=(-device intel-hda -device hda-duplex,audiodev=snd0)
  fi
fi

# ---- network ----
if [ "$NET" = true ]; then
  NETDEV="user,id=n0"
  [ -z "$SSH_PORT" ] || NETDEV+=",hostfwd=tcp:127.0.0.1:$SSH_PORT-:22"
  [ -z "$RDP_PORT" ] || NETDEV+=",hostfwd=tcp:127.0.0.1:$RDP_PORT-:3389"
  ARGS+=(-netdev "$NETDEV" -device "$NIC,netdev=n0")
else
  ARGS+=(-nic none)
fi

CMD=("$QEMU" "${ARGS[@]}" "${EXTRA[@]}" "$@")
if [ "$DRY_RUN" = true ]; then printf '%q ' "${CMD[@]}"; echo; exit 0; fi
exec "${CMD[@]}"
