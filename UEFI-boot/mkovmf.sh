#!/bin/bash
set -euo pipefail

OVMF_STD="/usr/share/edk2/x64/OVMF_VARS.4m.fd"
OVMF_SEC="/usr/share/edk2/x64/OVMF_VARS.secboot.4m.fd"

read -erp "Target directory: " VARS_DIR
VARS_DIR="${VARS_DIR/#\~/$HOME}"
if [ -z "$VARS_DIR" ]; then
  echo "Error: Target directory cannot be empty."
  exit 1
fi

read -rp "VM name for NVRAM (e.g. win11, gentoo, fedora): " VM_NAME
if [ -z "$VM_NAME" ]; then
  echo "Error: VM name cannot be empty."
  exit 1
fi

read -rp "Enable Secure Boot template? (y/n): " SECBOOT
case "$SECBOOT" in
  [Yy]*)
    SRC_VARS="$OVMF_SEC"
    SUFFIX="_secboot"
    ;;
  [Nn]*)
    SRC_VARS="$OVMF_STD"
    SUFFIX=""
    ;;
  *)
    echo "Error: Please answer y or n."
    exit 1
    ;;
esac

if [ ! -f "$SRC_VARS" ]; then
  echo "Error: Template not found at $SRC_VARS (is edk2-ovmf installed?)"
  exit 1
fi

mkdir -p "$VARS_DIR"
DEST_VARS="$VARS_DIR/OVMF_VARS_${VM_NAME}${SUFFIX}.fd"

if [ -f "$DEST_VARS" ]; then
  read -rp "File already exists at $DEST_VARS! Overwrite? (y/N): " CONFIRM
  [[ "$CONFIRM" =~ ^[Yy]$ ]] || { echo "Aborted."; exit 0; }
fi

cp "$SRC_VARS" "$DEST_VARS"
chmod 644 "$DEST_VARS"
echo "Done! Created: $DEST_VARS"
