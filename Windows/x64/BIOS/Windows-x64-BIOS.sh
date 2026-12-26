#!/usr/bin/env bash
# Windows 64-bit, BIOS (7 / 10)
#   DISK="$HOME/vm/windows-x64.qcow2" ISO=installer.iso ./Windows-x64-BIOS.sh
#   DRY_RUN=true DISK="$HOME/vm/windows-x64.qcow2" ./Windows-x64-BIOS.sh   print the command only
set -euo pipefail

GUEST=windows ARCH=x64 FW=bios
VIRTIO="${VIRTIO:-false}"
CPUS="${CPUS:-4}"
RAM="${RAM:-4G}"
DISK_SIZE="${DISK_SIZE:-64G}"
EXTRA=()   # any additional QEMU flags

# shellcheck source=/dev/null
. "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/../../../lib/vm.sh"
