#!/usr/bin/env bash
# Windows 32-bit, UEFI (Windows 8.1 / 10)
#   DISK="$HOME/vm/windows-x86.qcow2" VARS="$HOME/vm/windows-x86_VARS.fd" ISO=installer.iso ./Windows-x86-UEFI.sh
#   DRY_RUN=true DISK="$HOME/vm/windows-x86.qcow2" VARS="$HOME/vm/windows-x86_VARS.fd" ./Windows-x86-UEFI.sh   print the command only
set -euo pipefail

GUEST=windows ARCH=x86 FW=uefi
VIRTIO="${VIRTIO:-false}"
DISK_SIZE="${DISK_SIZE:-40G}"
EXTRA=()   # any additional QEMU flags

# shellcheck source=/dev/null
. "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/../../../lib/vm.sh"
