#!/usr/bin/env bash
# AnyOS ARM32, BIOS-style (U-Boot)
#   DISK="$HOME/vm/anyos-arm32.qcow2" ISO=installer.iso ./AnyOS-arm32-BIOS.sh
#   DRY_RUN=true DISK="$HOME/vm/anyos-arm32.qcow2" ./AnyOS-arm32-BIOS.sh   print the command only
set -euo pipefail

GUEST=anyos ARCH=arm32 FW=bios
EXTRA=()   # any additional QEMU flags

# shellcheck source=/dev/null
. "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/../../../lib/vm.sh"
