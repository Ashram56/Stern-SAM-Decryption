#!/bin/sh
# Rebuild Ghidra's native decompiler with spec/decompiler_11.2.1.patch and install it (about 1 minute on 4 cores; needs g++, make, bison, flex). Sources: those shipped inside the Ghidra release.
#   transform.cc   stock bug on every big-endian processor: when a 16-bit register is split in its two halves, each half receives the "bytes used" mask of the other one, and the useful half is replaced by 0
#                  (Monster Bash 28:4d6f returned B = 0, 28:55b4 lost its loop counter). Little-endian processors (the SAM's ARM) are not touched.
#   coreaction.cc  a header line `Condition decided by a constant at 0x...` for each test that the decompiler removes ("Removing unreachable block" says nothing when the block stays reachable another way)
# usage: build_decompiler.sh GHIDRA_DIR [revert]      control: run_wpc_ghidra.sh refuses a decompiler without the patch
set -e
G=$(cd "${1:?GHIDRA_DIR}" && pwd); H=$(cd "$(dirname "$0")" && pwd); D=$G/Ghidra/Features/Decompiler; O=$D/os/linux_x86_64/decompile
if [ "$2" = revert ]; then [ -f "$O.stock" ] && cp "$O.stock" "$O"; echo "stock decompiler back"; exit 0; fi
grep -q 'application.version=11\.2\.1' "$G/Ghidra/application.properties" || { echo "the patch is for Ghidra 11.2.1" >&2; exit 1; }
for t in g++ make bison flex patch; do command -v $t >/dev/null || { echo "missing: $t (apt-get install -y g++ make bison flex patch)" >&2; exit 1; }; done
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; cp -r "$D/src/decompile/cpp" "$W/cpp"; cd "$W/cpp"; patch -p1 < "$H/spec/decompiler_11.2.1.patch"
make -j"$(nproc)" ghidra_opt > "$W/make.log" 2>&1 || { tail -5 "$W/make.log" >&2; exit 1; }
[ -f "$O.stock" ] || cp "$O" "$O.stock"; strip ghidra_opt; cp ghidra_opt "$O"
echo "patch sha256 $(sha256sum "$H/spec/decompiler_11.2.1.patch" | cut -c1-16), decompiler sha256 $(sha256sum "$O" | cut -c1-16) ($(g++ -dumpfullversion)), stock kept in $O.stock"
