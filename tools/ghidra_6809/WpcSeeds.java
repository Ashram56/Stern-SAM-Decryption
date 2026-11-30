// Post-analysis, tiers 2 and 3.
// Tier 3 (always): gap fill. Code that follows a function's last instruction (rts, rti, jmp, bra...) with nothing calling it
// (the next routine of the bank) is invisible to recursive descent; an uncovered range that starts right after a function is
// disassembled and kept if it forms a clean function (every byte decodes, ends in a terminator inside the gap).
// Tier 2: function entries found as code pointers stored in data tables (wpc_analyze.py, provenance "table ...").
// A table pointer is only a candidate: it is applied where nothing else decoded (no instruction, no data, not inside a function),
// then Ghidra follows its flow; the function is kept only if its disassembly is sane (>= 2 instructions, no bad flow).
// Repeats until no new function appears (a new function can call undecoded neighbours). Args: SEEDS_CSV
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.*;
import java.nio.file.*;
import java.util.*;

public class WpcSeeds extends GhidraScript {

  String nm(Address ad, String tag) { return tag + ad.toString().replace("BANK", "b").replace("::", "_").toLowerCase(); }
  // tier 1b: targets of call references from decoded code (the auto-analysis does not create these functions on 6809 when the call
  // site carries inline arguments); precise because the call site is an instruction Ghidra already decoded.
  int fillCallTargets() throws Exception {
    Listing l = currentProgram.getListing(); int made = 0; Set<Address> tg = new TreeSet<>();
    for (Instruction i : l.getInstructions(true)) { if (!i.getFlowType().isCall()) continue; for (Address t : i.getFlows()) tg.add(t); }
    for (Address t : tg) {
      if (getFunctionAt(t) != null || getFunctionContaining(t) != null || getDataContaining(t) != null) continue;
      if (l.getInstructionAt(t) == null) { if (getInstructionContaining(t) != null || !disassemble(t)) continue; }
      if (createFunction(t, nm(t, "call_")) != null) made++;
    }
    return made;
  }
  // tier 3: gap fill
  int fillGaps() throws Exception {
    Listing l = currentProgram.getListing(); int made = 0;
    for (MemoryBlock b : currentProgram.getMemory().getBlocks()) {
      if (!b.isInitialized() || b.getName().equals("RAM")) continue;
      long size = b.getSize(); byte[] buf = new byte[(int) size]; b.getBytes(b.getStart(), buf);
      for (int i = 1; i < size; i++) {
        Address ad = b.getStart().add(i), prev = b.getStart().add(i - 1);
        if ((buf[i] & 0xff) == 0xff) continue;
        if (l.getFunctionContaining(prev) == null || l.getFunctionContaining(ad) != null || l.getInstructionContaining(ad) != null || l.getDefinedDataContaining(ad) != null) continue;
        int gapEnd = i; while (gapEnd < size && l.getFunctionContaining(b.getStart().add(gapEnd)) == null && l.getInstructionContaining(b.getStart().add(gapEnd)) == null && l.getDefinedDataContaining(b.getStart().add(gapEnd)) == null) gapEnd++;
        if (gapEnd - i < 3) continue;
        if (!disassemble(ad)) { continue; }
        Function f = createFunction(ad, nm(ad, "gap_"));
        if (f == null) { clearListing(ad, ad.add(Math.min(gapEnd - i, 64) - 1)); continue; }
        AddressSetView body = f.getBody(); boolean ok = body.getMaxAddress().compareTo(b.getStart().add(gapEnd - 1)) <= 0 && body.getNumAddresses() >= 2;
        Instruction last = ok ? l.getInstructionContaining(body.getMaxAddress()) : null;
        if (ok) { ok = last != null && last.getFlowType().isTerminal(); }
        if (ok) { for (Instruction in : l.getInstructions(body, true)) if (in.getMnemonicString().toLowerCase().startsWith("swi") || in.getMnemonicString().equalsIgnoreCase("sync")) ok = false; }
        if (!ok) { AddressSet bs = new AddressSet(body); removeFunction(f); clearListing(bs); continue; }
        made++; i = (int) body.getMaxAddress().subtract(b.getStart());
      }
    }
    return made;
  }
  public void run() throws Exception {
    String[] args = getScriptArgs(); int callTotal = 0; for (int r = 0; r < 4; r++) { int c = fillCallTargets(); callTotal += c; if (c == 0) break; analyzeChanges(currentProgram); } println("call-target functions added: " + callTotal);
    int gapTotal = 0; for (int r = 0; r < 6; r++) { int g = fillGaps(); gapTotal += g; if (g == 0) break; analyzeChanges(currentProgram); }
    println("gap fill: functions added " + gapTotal);
    Listing l = currentProgram.getListing(); Memory mem = currentProgram.getMemory();
    AddressSpace sp = currentProgram.getAddressFactory().getDefaultAddressSpace();
    List<Object[]> cand = new ArrayList<>();
    for (String line : Files.readAllLines(Paths.get(args[0]))) {
      String[] p = line.split(",", 3); if (p.length < 3 || !p[2].startsWith("table")) continue;
      int v = Integer.parseInt(p[1].trim(), 16); Address ad;
      if (p[0].equals("fix")) ad = sp.getAddress(v); else { MemoryBlock b = mem.getBlock("BANK" + p[0].trim().toUpperCase()); if (b == null) continue; ad = b.getStart().add(v - 0x4000); }
      cand.add(new Object[]{ad, p[2]});
    }
    int total = 0, rounds = 0, rejected = 0, skipped = 0;
    for (; rounds < 6; rounds++) {
      int added = 0;
      for (Object[] c : cand) {
        Address ad = (Address) c[0];
        if (getFunctionAt(ad) != null || getFunctionContaining(ad) != null || getDataContaining(ad) != null) { skipped++; continue; }
        if (l.getInstructionAt(ad) != null) { if (createFunction(ad, nm(ad, "tbl_")) != null) { added++; total++; } continue; }   // already decoded code, only the entry was missing
        if (getInstructionContaining(ad) != null) { skipped++; continue; }
        if (!disassemble(ad)) { rejected++; continue; }
        Function f = createFunction(ad, nm(ad, "tbl_"));
        boolean ok = f != null;
        if (ok) { int n = 0; for (Instruction i : l.getInstructions(f.getBody(), true)) { n++; String m = i.getMnemonicString().toLowerCase(); if (m.startsWith("swi") || m.equals("sync") || m.equals("cwai")) ok = false; }
          Instruction last = l.getInstructionContaining(f.getBody().getMaxAddress()); ok = ok && n >= 4 && last != null && last.getFlowType().isTerminal(); }
        if (!ok) { if (f != null) { AddressSet bs = new AddressSet(f.getBody()); removeFunction(f); clearListing(bs); } rejected++; continue; }
        added++; total++;
      }
      analyzeChanges(currentProgram);
      if (added == 0) break;
    }
    println("table seeds: candidates " + cand.size() + ", functions added " + total + ", rejected " + rejected + ", in already-decoded territory (counted per round) " + skipped + ", rounds " + (rounds + 1));
  }
}
