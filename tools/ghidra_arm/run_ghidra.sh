#!/bin/sh
# usage: run_ghidra.sh ROM SEEDS OUT.c [SIGS.tsv]   (GHIDRA_HOME and WORK env; first 8 MB of the ROM imported as flash at 0x04000000)
set -e
GH=${GHIDRA_HOME:-/tmp/claude-0/st/ghidra_11.4.2_PUBLIC}; W=${WORK:-/tmp/claude-0/st/work}
mkdir -p $W; head -c 8388608 "$1" > $W/flash8m.bin; rm -rf $W/proj; mkdir -p $W/proj
SD=$(cd "$(dirname "$0")" && pwd)
$GH/support/analyzeHeadless $W/proj p -import $W/flash8m.bin -overwrite -loader BinaryLoader -noanalysis -loader-baseAddr 0x04000000 -processor ARM:LE:32:v4t \
  -scriptPath $SD -preScript STSetup.java "$1" "$2" "$4" -postScript ClearNoReturn.java "$SD/../../ghidra/noreturn.tsv" -postScript STExport.java "$3" > "$3.log" 2>&1
grep -E 'seeded|noreturn cleared|noreturn set|tail calls|decompiled|Exception|ERROR' "$3.log" | head
