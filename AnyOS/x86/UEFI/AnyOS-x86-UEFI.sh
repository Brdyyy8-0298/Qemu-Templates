#!/usr/bin/env bash
# AnyOS x86 (32-bit), UEFI
#   DISK="$HOME/vm/anyos-x86.qcow2" VARS="$HOME/vm/anyos-x86_VARS.fd" ISO=installer.iso ./AnyOS-x86-UEFI.sh
#   DRY_RUN=true DISK="$HOME/vm/anyos-x86.qcow2" VARS="$HOME/vm/anyos-x86_VARS.fd" ./AnyOS-x86-UEFI.sh   print the command only
set -euo pipefail

GUEST=anyos ARCH=x86 FW=uefi
EXTRA=()   # any additional QEMU flags

# shellcheck source=/dev/null
. "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/../../../lib/vm.sh"
