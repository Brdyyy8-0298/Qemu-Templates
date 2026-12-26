#!/usr/bin/env bash
# AnyOS ARM32, UEFI
#   DISK="$HOME/vm/anyos-arm32.qcow2" VARS="$HOME/vm/anyos-arm32_VARS.fd" ISO=installer.iso ./AnyOS-arm32-UEFI.sh
#   DRY_RUN=true DISK="$HOME/vm/anyos-arm32.qcow2" VARS="$HOME/vm/anyos-arm32_VARS.fd" ./AnyOS-arm32-UEFI.sh   print the command only
set -euo pipefail

GUEST=anyos ARCH=arm32 FW=uefi
EXTRA=()   # any additional QEMU flags

# shellcheck source=/dev/null
. "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/../../../lib/vm.sh"
