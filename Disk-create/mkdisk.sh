#!/bin/bash
set -euo pipefail

read -erp "Target directory: " DISK_DIR
DISK_DIR="${DISK_DIR/#\~/$HOME}"
if [ -z "$DISK_DIR" ]; then
  echo "Error: Target directory cannot be empty."
  exit 1
fi

read -rp "Disk filename (without extension, e.g. archlinux): " DISK_NAME
if [ -z "$DISK_NAME" ]; then
  echo "Error: Disk name cannot be empty."
  exit 1
fi

read -rp "Disk size (e.g. 40G, 50G, 16G): " DISK_SIZE
if [ -z "$DISK_SIZE" ]; then
  echo "Error: Disk size cannot be empty."
  exit 1
fi

read -rp "Disk format (qcow2 / raw): " DISK_FMT
if [ -z "$DISK_FMT" ]; then
  echo "Error: Disk format cannot be empty."
  exit 1
fi

mkdir -p "$DISK_DIR"
FULL_PATH="$DISK_DIR/${DISK_NAME}.${DISK_FMT}"

if [ -f "$FULL_PATH" ]; then
  read -rp "File already exists at $FULL_PATH! Overwrite? (y/N): " CONFIRM
  [[ "$CONFIRM" =~ ^[Yy]$ ]] || { echo "Aborted."; exit 0; }
fi

qemu-img create -f "$DISK_FMT" "$FULL_PATH" "$DISK_SIZE"
echo "Done! Created: $FULL_PATH"
