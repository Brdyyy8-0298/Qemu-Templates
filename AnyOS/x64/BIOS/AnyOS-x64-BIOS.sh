#!/usr/bin/env bash
# AnyOS x86_64, BIOS
#   DISK="$HOME/vm/anyos-x64.qcow2" ISO=installer.iso ./AnyOS-x64-BIOS.sh
#   DRY_RUN=true DISK="$HOME/vm/anyos-x64.qcow2" ./AnyOS-x64-BIOS.sh   print the command only
set -euo pipefail

GUEST=anyos ARCH=x64 FW=bios
CPUS="${CPUS:-4}"
RAM="${RAM:-4G}"
GPU3D="${GPU3D:-true}"
EXTRA=()   # any additional QEMU flags

# shellcheck source=/dev/null
. "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/../../../lib/vm.sh"
