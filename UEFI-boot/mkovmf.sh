#!/usr/bin/env bash
# Creates a per-VM UEFI NVRAM file, with or without Secure Boot keys.
set -euo pipefail

OVMF_DIR="${OVMF_DIR:-/usr/share/edk2/x64}"
SRC_VARS="$OVMF_DIR/OVMF_VARS.4m.fd"

die() { echo "Error: $*" >&2; exit 1; }

read -erp "Target directory: " VARS_DIR
VARS_DIR="${VARS_DIR/#\~/$HOME}"
[ -n "$VARS_DIR" ] || die "Target directory cannot be empty."

read -rp "VM name for NVRAM (e.g. win11, gentoo, fedora): " VM_NAME
[[ "$VM_NAME" =~ ^[A-Za-z0-9._-]+$ ]] || die "Use only letters, numbers, dot, dash, underscore."

read -rp "Enable Secure Boot? (y/n): " SECBOOT
case "$SECBOOT" in
  [Yy]*) SUFFIX="_secboot" ;;
  [Nn]*) SUFFIX="" ;;
  *) die "Please answer y or n." ;;
esac

[ -f "$SRC_VARS" ] || die "Template not found at $SRC_VARS (is edk2-ovmf installed?)"
if [ -n "$SUFFIX" ] && ! command -v virt-fw-vars >/dev/null; then
  die "virt-fw-vars not found. Install it: sudo pacman -S virt-firmware"
fi

mkdir -p "$VARS_DIR"
DEST_VARS="$VARS_DIR/OVMF_VARS_${VM_NAME}${SUFFIX}.fd"

if [ -e "$DEST_VARS" ]; then
  read -rp "File already exists at $DEST_VARS! Overwrite? (y/N): " CONFIRM
  [[ "$CONFIRM" =~ ^[Yy]$ ]] || { echo "Aborted."; exit 0; }
fi

if [ -n "$SUFFIX" ]; then
  # Arch ships no pre-enrolled VARS file, so enroll the keys ourselves.
  virt-fw-vars --input "$SRC_VARS" --output "$DEST_VARS" \
    --enroll-redhat --microsoft-db all --microsoft-kek all --secure-boot
else
  cp "$SRC_VARS" "$DEST_VARS"
fi
chmod 644 "$DEST_VARS"
echo "Done! Created: $DEST_VARS"
