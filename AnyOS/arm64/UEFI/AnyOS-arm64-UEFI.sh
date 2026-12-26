#!/usr/bin/env bash
# AnyOS ARM64, UEFI
#   DISK="$HOME/vm/anyos-arm64.qcow2" VARS="$HOME/vm/anyos-arm64_VARS.fd" ISO=installer.iso ./AnyOS-arm64-UEFI.sh
#   DRY_RUN=true DISK="$HOME/vm/anyos-arm64.qcow2" VARS="$HOME/vm/anyos-arm64_VARS.fd" ./AnyOS-arm64-UEFI.sh   print the command only
set -euo pipefail

GUEST=anyos ARCH=arm64 FW=uefi
RAM="${RAM:-2G}"
EXTRA=()   # any additional QEMU flags

# shellcheck source=/dev/null
. "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/../../../lib/vm.sh"
