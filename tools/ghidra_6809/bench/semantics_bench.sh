#!/bin/sh
# semantics_bench.sh GHIDRA_DIR [cases_per_opcode]: every 6809 instruction, Ghidra's p-code against ../m6809.py (DIFF per opcode, SUMMARY)
H=$(cd "$(dirname "$0")" && pwd); D=$(mktemp -d); python3 "$H/semantics_vectors.py" "$D/v.txt" ${2:-20}; head -c 65536 /dev/zero > "$D/z.bin"
"$1/support/analyzeHeadless" "$D" p -import "$D/z.bin" -overwrite -noanalysis -loader BinaryLoader -loader-baseAddr 0 -processor 6809:BE:16:default -scriptPath "$H" -postScript SemanticsBench.java "$D/v.txt" 2>&1 | grep -E "DIFF|SUMMARY|ERROR|error:|Exception" | sed 's/^INFO *SemanticsBench.java> //; s/ (GhidraScript) *$//'
rm -rf "$D"
