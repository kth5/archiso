#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Boot an ArchPOWER ISO in DingusPPC's NewWorld "Power Macintosh G3 Blue and White" (pmg3nw) machine.
#
# usage: dingusppc.sh ISO [DISK_IMAGE]
#   ROM=/path/to/newworld-1MiB.rom   required: a 1 MiB NewWorld ROM dumped from your own hardware
#   DINGUSPPC=/path/to/dingusppc     default: the macOS build next to this repository
#   RAM=512                          MB in RAM bank 1 (8, 16, 32, 64, 128, 256 or 512)
#   SERIAL=1                         also connect the first serial port to this terminal
set -euo pipefail

iso="${1:?usage: $0 ISO [DISK_IMAGE]}"
disk="${2:-}"
rom="${ROM:?set ROM=/path/to/1MiB-NewWorld.rom (dump it from your own Power Mac G3 B&W; it is not distributed)}"
bin="${DINGUSPPC:-$HOME/code/mine/dingusppc/build/bin/dingusppc.app/Contents/MacOS/dingusppc}"

[[ -x "${bin}" ]] || { echo "dingusppc not found at ${bin}; set DINGUSPPC=" >&2; exit 1; }
[[ "$(stat -f %z "${rom}")" == 1048576 ]] || { echo "${rom} is not a 1 MiB NewWorld ROM" >&2; exit 1; }

args=(-b "${rom}" -m pmg3nw --rambank1_size="${RAM:-512}" --cdr_img="${iso}")
if [[ -n "${disk}" ]]; then
    [[ -e "${disk}" ]] || truncate -s 16G "${disk}"
    args+=(--hdd_img="${disk}")
fi
[[ -z "${SERIAL:-}" ]] || args+=(--serial_backend=stdio)

# -r runs immediately; leave it out (use -d) to start in the built-in debugger instead.
exec "${bin}" "${args[@]}" -r
