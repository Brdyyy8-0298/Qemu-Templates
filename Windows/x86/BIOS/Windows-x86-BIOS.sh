#!/usr/bin/env bash
# Windows 32-bit, BIOS (XP / 7 / 10)
#   DISK="$HOME/vm/windows-x86.qcow2" ISO=installer.iso ./Windows-x86-BIOS.sh
#   DRY_RUN=true DISK="$HOME/vm/windows-x86.qcow2" ./Windows-x86-BIOS.sh   print the command only
set -euo pipefail

GUEST=windows ARCH=x86 FW=bios
VIRTIO="${VIRTIO:-false}"
MACHINE="${MACHINE:-pc}"
DISK_SIZE="${DISK_SIZE:-40G}"
EXTRA=()   # any additional QEMU flags

# shellcheck source=/dev/null
. "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/../../../lib/vm.sh"
