#!/bin/sh
# Banked 6809 ROM (WPC / WPC-95 / Whitestar) -> Ghidra decompile, with the generic pre-analysis (no hand-made lists needed).
# usage: run_wpc_ghidra.sh GHIDRA_DIR ROM_FILE WORK_DIR [LABELS_CSV [EXTRA_SEEDS_CSV]]   (extra seeds: lines `bank_hex,addr_hex,reason`, e.g. entries of in-bank pointer tables)
# old usage: run_wpc_ghidra.sh GHIDRA_DIR ROM_FILE WORK_DIR [LABELS_CSV]    (Ghidra 11.2.1 with install_fix.sh applied; python3 + capstone)
# steps: wpc_analyze.py (wrappers, inline pointers, seeds) -> wpc_os_sig.py match (names of the common OS routines)
#        -> Ghidra: WpcSetup (layout, inline args, far calls, task entries) + analysis + WpcSeeds (call targets, tables, gaps) + WpcExport
#        -> wpc_coverage.py (what no function covers)
# output in WORK_DIR: decomp.c, decomp.c.functions.csv, decomp.c.coverage.csv, coverage.md, analysis/{inline,seeds,os_labels}.csv, ghidra.log
# Names given to functions: call_*, gap_*, tbl_* mark the functions made by the generic passes (filter them when judging quality).
# env (optional): WPC_REG_PARAMS=file (from wpc_regargs.py, second pass) declares the register inputs of each function so call sites keep their arguments; WPC_INDIRECT_JMP_AS_CALL=1 makes every computed jump a call-return (no switch cases invented from unbounded tables);
#   WPC_FLOW_OVERRIDES=file lists Ghidra addresses (e.g. `b0d0`, `BANK2A::4fd5`) whose instruction becomes a call-return.
#   WPC_JMP_TAILS=file lists addresses (e.g. `c6aa`) of shared code reached by many `jmp` (task-end epilogue): each jmp becomes a call-return and the tail a function.
set -e
G=$1; R=$2; W=$3; L=${4:--}; S=$(cd "$(dirname "$0")" && pwd); mkdir -p "$W/proj" "$W/analysis"
grep -q 'op = ~op;' "$G/Ghidra/Processors/MC6800/data/languages/6x09.sinc" || { echo "stock 6809 semantics (blt, bgt, com, ror, daa wrong): run install_fix.sh $G full first" >&2; exit 1; }
for d in "$G"/Ghidra/Features/Decompiler/os/linux_x86_64/decompile; do [ ! -f "$d" ] || grep -q 'Condition decided by a constant' "$d" || { echo "stock decompiler (swaps the halves of D): run build_decompiler.sh $G first" >&2; exit 1; }; done
python3 "$S/wpc_analyze.py" "$R" "$W/analysis" | tee "$W/analysis.log"
if [ -f "$S/os_signatures/wpc95_os.json" ]; then
  python3 "$S/wpc_os_sig.py" match "$R" "$S/os_signatures/wpc95_os.json" "$W/analysis/os_labels.csv" | tee -a "$W/analysis.log"
  if [ "$L" = "-" ]; then L="$W/analysis/os_labels.csv"; else { head -1 "$L"; tail -n +2 "$W/analysis/os_labels.csv"; tail -n +2 "$L"; } > "$W/analysis/labels_merged.csv"; L="$W/analysis/labels_merged.csv"; fi
fi
[ -n "$5" ] && [ -f "$5" ] && cat "$5" >> "$W/analysis/seeds.csv"
printf '\0' > "$W/dummy.bin"
"$G/support/analyzeHeadless" "$W/proj" wpc -import "$W/dummy.bin" -overwrite -loader BinaryLoader -processor 6809:BE:16:default -scriptPath "$S" \
  -preScript WpcSetup.java "$R" "$W/analysis/inline.csv" "$L" "$W/analysis/seeds.csv" \
  -postScript WpcSeeds.java "$W/analysis/seeds.csv" -postScript WpcExport.java "$W/decomp.c" > "$W/ghidra.log" 2>&1
grep -E 'inline sites|seeded|call-target|gap fill|table seeds|decompiled' "$W/ghidra.log" | sed 's/^INFO  //; s/ (GhidraScript).*//' | cut -c1-200
python3 "$S/wpc_coverage.py" "$R" "$W/decomp.c.coverage.csv" "$W/coverage.md" "$W/coverage_classified.csv"
