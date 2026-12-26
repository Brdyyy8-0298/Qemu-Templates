#!/usr/bin/env bash
# AnyOS ARM64, BIOS-style (U-Boot)
#   DISK="$HOME/vm/anyos-arm64.qcow2" ISO=installer.iso ./AnyOS-arm64-BIOS.sh
#   DRY_RUN=true DISK="$HOME/vm/anyos-arm64.qcow2" ./AnyOS-arm64-BIOS.sh   print the command only
set -euo pipefail

GUEST=anyos ARCH=arm64 FW=bios
RAM="${RAM:-2G}"
EXTRA=()   # any additional QEMU flags

# shellcheck source=/dev/null
. "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/../../../lib/vm.sh"
