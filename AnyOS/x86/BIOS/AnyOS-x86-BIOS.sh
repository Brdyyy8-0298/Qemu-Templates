#!/usr/bin/env bash
# AnyOS x86 (32-bit), BIOS
#   DISK="$HOME/vm/anyos-x86.qcow2" ISO=installer.iso ./AnyOS-x86-BIOS.sh
#   DRY_RUN=true DISK="$HOME/vm/anyos-x86.qcow2" ./AnyOS-x86-BIOS.sh   print the command only
set -euo pipefail

GUEST=anyos ARCH=x86 FW=bios
EXTRA=()   # any additional QEMU flags

# shellcheck source=/dev/null
. "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/../../../lib/vm.sh"
