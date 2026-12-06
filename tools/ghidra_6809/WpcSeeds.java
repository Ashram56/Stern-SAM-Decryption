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
      MemoryBlock mb = currentProgram.getMemory().getBlock(t); if (mb == null || !mb.isInitialized()) continue;   // a call into RAM / ASIC space (garbage decoded as code) is no function (MM 1.09c: 53 bogus functions at 0x0027..0x3fff)
      if (getFunctionAt(t) != null || getFunctionContaining(t) != null || getDataContaining(t) != null) continue;
      if (l.getInstructionAt(t) == null) { if (getInstructionContaining(t) != null || !disassemble(t)) continue; }
      if (createFunction(t, nm(t, "call_")) != null) made++;
    }
    return made;
  }
  // a table of >= 16 records ("(run N)" in the seed reason) is strong evidence that every record is an entry (MM 1.09c: the 122 display-effect entries, 35 records in one run): such an entry is
  // kept when its flow ends in code that is already decoded (the effect routine runs on into a neighbouring function) and never runs into undecoded bytes
  boolean strongTable(String reason) { java.util.regex.Matcher m = java.util.regex.Pattern.compile("\\(run (\\d+)\\)").matcher(reason); return m.find() && Integer.parseInt(m.group(1)) >= 16 && strideOf(reason) <= 8; }
  int strideOf(String reason) { java.util.regex.Matcher m = java.util.regex.Pattern.compile("stride (\\d+)").matcher(reason); return m.find() ? Integer.parseInt(m.group(1)) : 99; }   // a long run of 24-byte records is graphics data that decodes like code (MM 1.09c bank 0: run 115)
  boolean dangling(Function f) { Listing l = currentProgram.getListing();
    for (Instruction i : l.getInstructions(f.getBody(), true)) { Address ft = i.getFallThrough(); if (i.getFlowType().hasFallthrough() && ft != null && l.getInstructionAt(ft) == null) return true; } return false; }
  // a branch / jump / call whose target is not decoded after the flow was followed: the disassembly ran into data (MM 1.09c bank 6, run of 24-byte records of graphics: `bra` into bytes that are no instruction)
  boolean badFlow(Function f) { Listing l = currentProgram.getListing();
    for (Instruction i : l.getInstructions(f.getBody(), true)) { if (i.getFlowType().isComputed()) continue;
      for (Address t : i.getFlows()) { MemoryBlock mb = currentProgram.getMemory().getBlock(t); if (mb != null && mb.isInitialized() && l.getInstructionAt(t) == null) return true; } }
    return false; }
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
        if (!ok) { AddressSet bs = new AddressSet(body).intersect(new AddressSet(ad, b.getStart().add(gapEnd - 1))); removeFunction(f); clearListing(bs); continue; }   // clear only the gap itself: the flow of a rejected gap function may run into real code already decoded (MM 1.09c 2a:4fd5: body wiped)
        made++; i = (int) body.getMaxAddress().subtract(b.getStart());
      }
    }
    return made;
  }
  // Flow overrides (env WPC_FLOW_OVERRIDES = file, one Ghidra address per line, e.g. `b0d0` or `BANK2A::4fd5`): the instruction there becomes
  // CALL_RETURN. Use it for a computed jump whose table Ghidra cannot bound (`jmp [a,y]`): without it the decompiler invents switch cases
  // from the words after the table (MM 1.09c 3f:b0c9: 73 bogus cases). The real targets are given as seeds instead.
  void applyFlowOverrides() {
    String f = System.getenv("WPC_FLOW_OVERRIDES"); int n = 0;
    if (f != null && !f.isEmpty()) try { for (String line : Files.readAllLines(Paths.get(f))) {
      line = line.trim(); if (line.isEmpty() || line.startsWith("#")) continue;
      Address ad = currentProgram.getAddressFactory().getAddress(line.split("[ ,]")[0]); if (ad == null) continue;
      Instruction ins = getInstructionAt(ad); if (ins == null) { disassemble(ad); ins = getInstructionAt(ad); }
      if (ins != null) { ins.setFlowOverride(FlowOverride.CALL_RETURN); n++; }
    } } catch (Exception e) { println("flow overrides: " + e); }
    if (!"0".equals(System.getenv("WPC_INDIRECT_JMP_AS_CALL"))) {   // default ON (set 0 to turn off)   // every computed jump: no invented switch cases (their tables are unbounded for Ghidra)
      int m = 0; for (Instruction ins : currentProgram.getListing().getInstructions(true)) { if (ins.getFlowType().isJump() && ins.getFlowType().isComputed()) { ins.setFlowOverride(FlowOverride.CALL_RETURN); m++; } }
      println("computed jumps made CALL_RETURN: " + m);
    }
    println("flow overrides applied: " + n);
  }
  // Functions whose entry is in uninitialized memory (RAM / ASIC window) are no code: they come from the switch tables Ghidra invents
  // (caseD_*) or from garbage decoded as code. Dropped before the export (MM 1.09c: 44 of them, all `halt_baddata`).
  void dropBogusFunctions() {
    int n = 0; List<Function> del = new ArrayList<>();
    for (Function f : currentProgram.getFunctionManager().getFunctions(true)) { MemoryBlock mb = currentProgram.getMemory().getBlock(f.getEntryPoint()); if (mb == null || !mb.isInitialized()) del.add(f); }
    for (Function f : del) { removeFunction(f); n++; }
    println("functions dropped (entry in uninitialized memory): " + n);
  }
  // Merge tails (env WPC_MERGE_TAILS = file, lines `TAIL ENTRY`, Ghidra addresses such as `BANK39::5644 BANK39::5496`): a `jmp` into the middle of a function that
  // the gap pass turned into a second function (its decompilation cannot see the caller's stack frame: "Overlapping input varnodes", MM 1.09c 39:5644 / 39:5496).
  // The TAIL function is removed and the ENTRY function is rebuilt so that its body follows the jump.
  void mergeTails() {
    String f = System.getenv("WPC_MERGE_TAILS"); int n = 0;
    if (f == null || f.isEmpty()) return;
    try { for (String line : Files.readAllLines(Paths.get(f))) {
      line = line.trim(); if (line.isEmpty() || line.startsWith("#")) continue;
      String[] p = line.split("[ ,]+"); if (p.length < 2) continue;
      Address tail = currentProgram.getAddressFactory().getAddress(p[0]), entry = currentProgram.getAddressFactory().getAddress(p[1]); if (tail == null || entry == null) continue;
      Function ft = getFunctionAt(tail), fe = getFunctionAt(entry);
      if (ft != null) removeFunction(ft); if (fe != null) removeFunction(fe);
      disassemble(entry); createFunction(entry, null); n++;
    } } catch (Exception e) { println("merge tails: " + e); }
    println("tails merged: " + n);
  }
  public void run() throws Exception {
    applyFlowOverrides();
    String[] args = getScriptArgs(); int callTotal = 0; for (int r = 0; r < 4; r++) { int c = fillCallTargets(); callTotal += c; if (c == 0) break; analyzeChanges(currentProgram); } println("call-target functions added: " + callTotal);
    int gapTotal = 0; for (int r = 0; r < 6; r++) { int g = fillGaps(); gapTotal += g; if (g == 0) break; analyzeChanges(currentProgram); }
    println("gap fill: functions added " + gapTotal);
    mergeTails(); analyzeChanges(currentProgram);
    Listing l = currentProgram.getListing(); Memory mem = currentProgram.getMemory();
    AddressSpace sp = currentProgram.getAddressFactory().getDefaultAddressSpace();
    List<Object[]> cand = new ArrayList<>();
    for (String line : Files.readAllLines(Paths.get(args[0]))) {
      String[] p = line.split(",", 3); if (p.length < 3 || !(p[2].startsWith("table") || p[2].startsWith("wtable"))) continue;
      int v = Integer.parseInt(p[1].trim(), 16); Address ad;
      if (p[0].equals("fix")) ad = sp.getAddress(v); else { MemoryBlock b = mem.getBlock("BANK" + p[0].trim().toUpperCase()); if (b == null) continue; ad = b.getStart().add(v - 0x4000); }
      cand.add(new Object[]{ad, p[2]});   // p[2]: "table ..." (records addr16 + bank) or "wtable ..." (stride-2 word table, fixed area: dispatch stubs such as `ldu #body ; jmp common`, 2 instructions are enough)
    }
    int total = 0, rounds = 0, rejected = 0, skipped = 0;
    for (; rounds < 6; rounds++) {
      int added = 0; AddressSet decoded = new AddressSet(); for (Instruction ii : l.getInstructions(true)) decoded.add(ii.getMinAddress(), ii.getMaxAddress());   // code decoded before this round: a rejected seed must not wipe it
      for (Object[] c : cand) {
        Address ad = (Address) c[0];
        if (getFunctionAt(ad) != null || getFunctionContaining(ad) != null || getDataContaining(ad) != null) { skipped++; continue; }
        if (l.getInstructionAt(ad) != null) { if (createFunction(ad, nm(ad, "tbl_")) != null) { added++; total++; } continue; }   // already decoded code, only the entry was missing
        if (getInstructionContaining(ad) != null) { skipped++; continue; }
        if (!disassemble(ad)) { rejected++; continue; }
        Function f = createFunction(ad, nm(ad, "tbl_"));
        boolean ok = f != null;
        if (ok) { int n = 0; for (Instruction i : l.getInstructions(f.getBody(), true)) { n++; String m = i.getMnemonicString().toLowerCase(); if (m.startsWith("swi") || m.equals("sync") || m.equals("cwai")) ok = false; }
          Instruction last = l.getInstructionContaining(f.getBody().getMaxAddress()); ok = ok && n >= (((String) c[1]).startsWith("wtable") ? 2 : 4) && last != null && (last.getFlowType().isTerminal() || (strongTable((String) c[1]) && !dangling(f)) || (((String) c[1]).startsWith("wtable") && last.getFlowType().isJump() && !last.getFlowType().isConditional()));
          if (ok && badFlow(f)) ok = false;   // a stub ends in `jmp common` (a computed jump until applyFlowOverrides)
          if (ok && ((String) c[1]).startsWith("wtable")) {   // word-table targets are judged harder: an instruction that falls through to undecoded bytes means the flow ran into data (MM 1.09c 3f:84b7, d774, e696 were such)
            for (Instruction i : l.getInstructions(f.getBody(), true)) { Address ft = i.getFallThrough(); if (i.getFlowType().hasFallthrough() && ft != null && l.getInstructionAt(ft) == null) { ok = false; break; } } } }
        if (!ok) { if (f != null) { AddressSet bs = new AddressSet(f.getBody()); removeFunction(f); clearListing(bs.subtract(decoded)); } else { clearListing(ad, ad); } rejected++; continue; }
        added++; total++; decoded.add(f.getBody());
        // a dispatch stub `ldu #body ; jmp common` hands `body` to the common routine, which calls it (`jsr ,u`): the body is code nothing else points at (MM 1.09c 3f:f773 -> f779, 3f:f77f -> f785, f863 -> f869, f9a5 -> f9ab)
        if (((String) c[1]).startsWith("wtable")) { Instruction first = l.getInstructionAt(ad); String fm = first == null ? "" : first.getMnemonicString().toUpperCase();
          if ((fm.equals("LDU") || fm.equals("LDX") || fm.equals("LDY")) && first.getNumOperands() == 1 && first.getScalar(0) != null) {
            Address tb = sp.getAddress(first.getScalar(0).getUnsignedValue());
            if (tb.getOffset() >= 0x8000 && tb.getOffset() < 0x10000 && getFunctionAt(tb) == null && getFunctionContaining(tb) == null && getDataContaining(tb) == null && (l.getInstructionAt(tb) != null || (getInstructionContaining(tb) == null && disassemble(tb)))) {
              if (createFunction(tb, nm(tb, "stubbody_")) != null) { added++; total++; } } } }
      }
      analyzeChanges(currentProgram);
      if (added == 0) break;
    }
    println("table seeds: candidates " + cand.size() + ", functions added " + total + ", rejected " + rejected + ", in already-decoded territory (counted per round) " + skipped + ", rounds " + (rounds + 1));
    // the bodies that dispatch stubs hand to a common routine (`ldu #body ; jmp common`, MM 1.09c 3f:f773 -> f779) are right after the stub: one more gap pass, and the call targets of what it decoded
    int more = 0; for (int r = 0; r < 4; r++) { int c = fillCallTargets() + fillGaps(); more += c; if (c == 0) break; analyzeChanges(currentProgram); }
    println("after table seeds: call-target / gap functions added " + more);
    applyFlowOverrides();   // again: code decoded by the tiers above
    dropBogusFunctions();
  }
}
