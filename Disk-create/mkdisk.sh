#!/usr/bin/env bash
# Creates a VM disk image.
set -euo pipefail

die() { echo "Error: $*" >&2; exit 1; }

command -v qemu-img >/dev/null || die "qemu-img not found (is QEMU installed?)"

read -erp "Target directory: " DISK_DIR
DISK_DIR="${DISK_DIR/#\~/$HOME}"
[ -n "$DISK_DIR" ] || die "Target directory cannot be empty."

read -rp "Disk filename (without extension, e.g. archlinux): " DISK_NAME
[[ "$DISK_NAME" =~ ^[A-Za-z0-9._-]+$ ]] || die "Use only letters, numbers, dot, dash, underscore."

read -rp "Disk size (e.g. 40G, 64G): " DISK_SIZE
[[ "$DISK_SIZE" =~ ^[1-9][0-9]*[MGT]$ ]] || die "Size must look like 512M, 64G or 1T."

read -rp "Disk format (qcow2 / raw) [qcow2]: " DISK_FMT
DISK_FMT="${DISK_FMT:-qcow2}"
DISK_FMT="${DISK_FMT,,}"
case "$DISK_FMT" in
  qcow2|raw) ;;
  *) die "Format must be qcow2 or raw." ;;
esac

# Avoid names like arch.qcow2.qcow2
DISK_NAME="${DISK_NAME%."$DISK_FMT"}"

mkdir -p "$DISK_DIR"
FULL_PATH="$DISK_DIR/${DISK_NAME}.${DISK_FMT}"

if [ -e "$FULL_PATH" ]; then
  echo "WARNING: $FULL_PATH exists. Overwriting ERASES everything on that disk."
  read -rp "Type 'yes' to overwrite: " CONFIRM
  [ "$CONFIRM" = "yes" ] || { echo "Aborted."; exit 0; }
fi

qemu-img create -f "$DISK_FMT" "$FULL_PATH" "$DISK_SIZE"
echo "Done! Created: $FULL_PATH"
if [ "$DISK_FMT" = raw ]; then
  echo "Note: in templates that hardcode format=qcow2, change it to format=raw."
fi
