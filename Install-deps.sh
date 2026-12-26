#!/usr/bin/env bash
# Installs everything the QEMU/KVM templates need (QEMU, 3D/GPU libs, UEFI
# firmware, TPM, tools). Works on Arch, Debian/Ubuntu, Fedora, RHEL-family,
# openSUSE, Gentoo, Void and Alpine (and their derivatives).
#   ./install-deps.sh              show the plan, ask, install
#   ./install-deps.sh -y           no questions
#   ./install-deps.sh --dry-run    only print what would happen
#   ./install-deps.sh --epel       RHEL family: also enable EPEL first
set -euo pipefail

YES=false; DRY_RUN=false; EPEL=false
for a in "$@"; do
  case "$a" in
    -y|--yes) YES=true ;;
    -n|--dry-run) DRY_RUN=true ;;
    --epel) EPEL=true ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "Unknown option: $a (try --help)" >&2; exit 1 ;;
  esac
done

OS_RELEASE="${OS_RELEASE:-/etc/os-release}"
# The VM scripts look for firmware here. Missing names are symlinked to it.
OVMF_TARGET="${OVMF_TARGET:-/usr/share/edk2/x64}"
OVMF_SEARCH="${OVMF_SEARCH:-/usr/share /usr/lib}"

die() { echo "Error: $*" >&2; exit 1; }

as_root() {
  if [ "$DRY_RUN" = true ]; then printf '+ '; printf '%q ' "$@"; echo; return 0; fi
  if [ "$EUID" -eq 0 ]; then "$@"
  elif command -v sudo >/dev/null; then sudo "$@"
  elif command -v doas >/dev/null; then doas "$@"
  else die "Need root: run as root or install sudo/doas."
  fi
}

# ---- detect distro ----
[ -r "$OS_RELEASE" ] || die "Cannot read $OS_RELEASE."
ID=""; ID_LIKE=""; PRETTY_NAME=""
# shellcheck disable=SC1090
. "$OS_RELEASE"
IDS=" $ID $ID_LIKE "
[ "$ID" != nixos ] || die "NixOS: follow docs/NixOS.md instead (nix-shell nix/shell.nix)."
case "$IDS" in
  *" arch "*|*" cachyos "*)            FAMILY=arch ;;
  *" rhel "*|*" centos "*)             FAMILY=rhel ;;
  *" fedora "*)                        FAMILY=fedora ;;
  *" debian "*|*" ubuntu "*)           FAMILY=debian ;;
  *" suse "*|*" opensuse "*)           FAMILY=suse ;;
  *" gentoo "*)                        FAMILY=gentoo ;;
  *" void "*)                          FAMILY=void ;;
  *" alpine "*)                        FAMILY=alpine ;;
  *) die "Unsupported distro: ${PRETTY_NAME:-$ID}. Install QEMU, OVMF, swtpm, virglrenderer, util-linux and virt-firmware by hand." ;;
esac

# ---- package lists ----
REFRESH=()
case "$FAMILY" in
  arch)
    INSTALL=(pacman -S --needed --noconfirm)
    PKGS=(qemu-desktop virglrenderer edk2-ovmf util-linux swtpm virt-firmware) ;;
  debian)
    REFRESH=(apt-get update)
    INSTALL=(env DEBIAN_FRONTEND=noninteractive apt-get install -y)
    PKGS=(qemu-system-x86 qemu-utils qemu-system-gui qemu-system-modules-opengl
          libvirglrenderer1 mesa-vulkan-drivers ovmf swtpm swtpm-tools
          uuid-runtime python3-virt-firmware) ;;
  fedora)
    INSTALL=(dnf install -y)
    PKGS=(qemu-kvm qemu-img qemu-ui-sdl qemu-ui-gtk qemu-ui-opengl
          qemu-audio-pipewire qemu-device-display-virtio-gpu
          qemu-device-display-virtio-gpu-gl qemu-device-display-virtio-vga
          qemu-device-display-virtio-vga-gl virglrenderer edk2-ovmf swtpm
          swtpm-tools util-linux python3-virt-firmware) ;;
  rhel)
    if command -v dnf >/dev/null; then INSTALL=(dnf install -y); else INSTALL=(yum install -y); fi
    PKGS=(qemu-kvm qemu-img virglrenderer edk2-ovmf swtpm swtpm-tools
          util-linux python3-virt-firmware) ;;
  suse)
    REFRESH=(zypper --non-interactive refresh)
    INSTALL=(zypper --non-interactive install)
    PKGS=(qemu-x86 qemu-img qemu-ui-sdl qemu-ui-gtk qemu-ui-opengl
          qemu-audio-pipewire qemu-hw-display-virtio-gpu
          qemu-hw-display-virtio-gpu-pci qemu-hw-display-virtio-vga
          qemu-hw-display-virtio-vga-gl virglrenderer ovmf swtpm
          util-linux python3-virt-firmware) ;;
  gentoo)
    INSTALL=(emerge --noreplace --verbose)
    PKGS=(app-emulation/qemu app-emulation/virglrenderer sys-firmware/edk2-ovmf
          app-crypt/swtpm sys-apps/util-linux) ;;
  void)
    INSTALL=(xbps-install -Sy)
    PKGS=(qemu virglrenderer edk2-ovmf swtpm util-linux python3-virt-firmware) ;;
  alpine)
    REFRESH=(apk update)
    INSTALL=(apk add)
    PKGS=(qemu-system-x86_64 qemu-img qemu-ui-sdl qemu-ui-gtk qemu-ui-opengl
          qemu-audio-pipewire qemu-hw-display-virtio-gpu
          qemu-hw-display-virtio-gpu-gl qemu-hw-display-virtio-vga
          qemu-hw-display-virtio-vga-gl virglrenderer edk2-ovmf swtpm
          util-linux util-linux-misc) ;;
esac

GENTOO_USE='# QEMU/KVM templates (written by install-deps.sh)
app-emulation/qemu sdl gtk opengl virgl pipewire io_uring usb
app-emulation/virglrenderer vulkan
sys-firmware/edk2-ovmf secureboot'

# ---- plan ----
echo "Detected: ${PRETTY_NAME:-$ID} (family: $FAMILY)"
echo "Will install: ${PKGS[*]}"
[ "$FAMILY" != gentoo ] || echo "Will add USE flags to /etc/portage/package.use (QEMU compiles from source, can take a while)."
[ "$EPEL" = false ] || [ "$FAMILY" != rhel ] || echo "Will enable EPEL first."
if [ "$YES" = false ] && [ "$DRY_RUN" = false ]; then
  read -rp "Continue? (y/N): " ANS || ANS=n
  [[ "$ANS" =~ ^[Yy]$ ]] || { echo "Aborted."; exit 0; }
fi

FAILED=()
pkg_install() {
  if [ "$DRY_RUN" = true ]; then as_root "${INSTALL[@]}" "$@"; return 0; fi
  if as_root "${INSTALL[@]}" "$@"; then return 0; fi
  echo "Batch install failed, retrying one package at a time..."
  local p
  for p in "$@"; do as_root "${INSTALL[@]}" "$p" || FAILED+=("$p"); done
}

# ---- Gentoo USE flags ----
gentoo_use() {
  local d=/etc/portage/package.use
  if [ "$DRY_RUN" = true ]; then echo "+ write to $d:"; echo "$GENTOO_USE"; return 0; fi
  if [ -f "$d" ]; then
    grep -q 'install-deps.sh' "$d" || printf '\n%s\n' "$GENTOO_USE" | as_root tee -a "$d" >/dev/null
  else
    as_root mkdir -p "$d"
    printf '%s\n' "$GENTOO_USE" | as_root tee "$d/qemu-kvm-template" >/dev/null
  fi
}

# ---- install ----
if [ "$FAMILY" = rhel ] && [ "$EPEL" = true ]; then
  as_root "${INSTALL[@]}" epel-release || echo "Warning: could not enable EPEL (on RHEL install it from the Fedora EPEL docs)."
fi
[ "$FAMILY" != gentoo ] || gentoo_use
[ "${#REFRESH[@]}" -eq 0 ] || as_root "${REFRESH[@]}" || echo "Warning: refresh failed, continuing."
pkg_install "${PKGS[@]}"

# ---- firmware names: the scripts expect Arch-style file names ----
pick() {  # first existing file among the given names
  local n f d
  for n in "$@"; do
    for d in $OVMF_SEARCH; do
      [ -d "$d" ] || continue
      f=$(find "$d" -maxdepth 4 -name "$n" ! -path "$OVMF_TARGET/*" 2>/dev/null | head -n1 || true)
      [ -z "$f" ] || { echo "$f"; return 0; }
    done
  done
  return 1
}
link_ovmf() {
  local code vars sec cs vs ss
  if [ -f "$OVMF_TARGET/OVMF_CODE.4m.fd" ] && [ -f "$OVMF_TARGET/OVMF_VARS.4m.fd" ] && [ -f "$OVMF_TARGET/OVMF_CODE.secboot.4m.fd" ]; then
    echo "Firmware already in place: $OVMF_TARGET"; return 0
  fi
  code=$(pick OVMF_CODE.4m.fd OVMF_CODE_4M.fd OVMF_CODE.fd) || { echo "Warning: no OVMF firmware found."; return 0; }
  vars=$(pick OVMF_VARS.4m.fd OVMF_VARS_4M.fd OVMF_VARS.fd) || { echo "Warning: no OVMF_VARS found."; return 0; }
  sec=$(pick OVMF_CODE.secboot.4m.fd OVMF_CODE_4M.secboot.fd OVMF_CODE.secboot.fd OVMF_CODE.secboot.fd) || sec=""
  cs=$(stat -c%s "$code"); vs=$(stat -c%s "$vars")
  [ "$cs" = "$vs" ] || { echo "Warning: firmware CODE/VARS sizes differ ($code vs $vars), not linking."; return 0; }
  as_root mkdir -p "$OVMF_TARGET"
  [ -e "$OVMF_TARGET/OVMF_CODE.4m.fd" ] || as_root ln -s "$code" "$OVMF_TARGET/OVMF_CODE.4m.fd"
  [ -e "$OVMF_TARGET/OVMF_VARS.4m.fd" ] || as_root ln -s "$vars" "$OVMF_TARGET/OVMF_VARS.4m.fd"
  if [ -n "$sec" ]; then
    ss=$(stat -c%s "$sec")
    if [ "$ss" = "$vs" ]; then
      [ -e "$OVMF_TARGET/OVMF_CODE.secboot.4m.fd" ] || as_root ln -s "$sec" "$OVMF_TARGET/OVMF_CODE.secboot.4m.fd"
    else
      echo "Warning: secure boot firmware size differs from VARS, not linking (Win11 script won't work)."
    fi
  else
    echo "Warning: no Secure Boot firmware found (needed for the Win11 script)."
  fi
}
link_ovmf

# ---- /dev/kvm access ----
NEED_RELOGIN=false
USER_NAME="${SUDO_USER:-$(id -un)}"
if [ "$USER_NAME" != root ] && getent group kvm >/dev/null; then
  if ! id -nG "$USER_NAME" | tr ' ' '\n' | grep -qx kvm; then
    if command -v usermod >/dev/null; then as_root usermod -aG kvm "$USER_NAME"; else as_root addgroup "$USER_NAME" kvm; fi
    NEED_RELOGIN=true
  fi
fi

[ "$DRY_RUN" = false ] || { echo "Dry run finished, nothing was changed."; exit 0; }

# ---- verify ----
echo; echo "== Check =="
MISSING=0
for c in qemu-system-x86_64 qemu-img swtpm uuidgen; do
  if command -v "$c" >/dev/null; then echo "OK   $c"; else echo "MISS $c"; MISSING=1; fi
done
if command -v virt-fw-vars >/dev/null; then echo "OK   virt-fw-vars"
else echo "MISS virt-fw-vars (only for Win11 Secure Boot; try: pipx install virt-firmware)"; fi
for f in OVMF_CODE.4m.fd OVMF_VARS.4m.fd OVMF_CODE.secboot.4m.fd; do
  if [ -e "$OVMF_TARGET/$f" ]; then echo "OK   $OVMF_TARGET/$f"; else echo "MISS $OVMF_TARGET/$f"; MISSING=1; fi
done
[ -e /dev/kvm ] && echo "OK   /dev/kvm" || { echo "MISS /dev/kvm (enable virtualization in BIOS/UEFI)"; MISSING=1; }
if command -v qemu-system-x86_64 >/dev/null; then
  VER=$(qemu-system-x86_64 --version | sed -n 's/.*version \([0-9]*\)\.\([0-9]*\).*/\1 \2/p' | head -n1 || true)
  if [ -n "$VER" ]; then
    set -- $VER
    if [ "$1" -lt 9 ] || { [ "$1" -eq 9 ] && [ "$2" -lt 2 ]; }; then
      echo "NOTE QEMU $1.$2 is older than 9.2: Vulkan (Venus) may not work. Use VENUS=false."
    fi
  fi
fi
[ "${#FAILED[@]}" -eq 0 ] || echo "Packages that failed (often just different names on your distro): ${FAILED[*]}"
[ "$NEED_RELOGIN" = false ] || echo "Added $USER_NAME to the kvm group: log out and back in."
[ "$MISSING" -eq 0 ] && echo "All set!" || echo "Some things are missing, see MISS lines above."
