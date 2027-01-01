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
    for (Instruction i : l.getInstructions(true)) { if (!i.getFlowType().isCall()) continue; Address ft = i.getFallThrough(); for (Address t : i.getFlows()) if (!t.equals(ft)) tg.add(t); }   // getFlows() also returns an overridden fall-through (every inline-argument site): not a call target (MB 1.06b: functions cut in the middle, 28:4607 instead of 28:4600)
    for (Address t : tg) {
      MemoryBlock mb = currentProgram.getMemory().getBlock(t); if (mb == null || !mb.isInitialized()) continue;   // a call into RAM / ASIC space (garbage decoded as code) is no function (MM 1.09c: 53 bogus functions at 0x0027..0x3fff)
      if (getFunctionAt(t) != null || getFunctionContaining(t) != null || getDataContaining(t) != null) continue;
      if (l.getInstructionAt(t) == null) { if (getInstructionContaining(t) != null || !disassemble(t)) continue; }
      if (createFunction(t, nm(t, "call_")) != null) made++;
    }
    return made;
  }
  // tier 1c: inline-argument sites that no function contains. WpcSetup disassembles every site, so a routine that nothing calls (reached by a script or a 2-byte table) is half decoded:
  // the bytes before its first site stay undefined and the gap pass skips it. Walk back from the site to the end of the previous function / foreign data, decode from there, and keep the
  // function when its flow reaches the site. A clean routine found on the way (ends before the site) is kept too. Sites left over are printed (`orphan site`).
  Map<Address, Address> argOwner = null;
  boolean sane(Function f) {
    boolean any = false; Instruction last = null; for (Instruction in : currentProgram.getListing().getInstructions(f.getBody(), true)) { any = true; last = in; String m = in.getMnemonicString().toLowerCase(); if (m.startsWith("swi") || m.equals("sync") || m.equals("cwai")) return false;
      if (!in.getFlowType().isCall()) for (Address q : in.getFlows()) if (getInstructionAt(q) == null && !q.equals(in.getFallThrough()) && (getInstructionContaining(q) != null || !disassemble(q) || getInstructionAt(q) == null)) return false; }   // a branch into bytes that do not decode: text or a table read as code (MB 28:523c, 3a:5a10)
    return any && last != null && (last.getFallThrough() == null || getFunctionAt(last.getFallThrough()) != null);
  }
  int fillOrphanSites(boolean report) throws Exception {
    Listing l = currentProgram.getListing(); int made = 0, left = 0; List<Address> sites = new ArrayList<>(); argOwner = new HashMap<>();
    for (Instruction i : l.getInstructions(true)) { String pc = l.getComment(CodeUnit.PRE_COMMENT, i.getAddress()); if (pc == null || !(pc.startsWith("args") || pc.startsWith("jump_args"))) continue;
      sites.add(i.getAddress()); int n = pc.startsWith("jump_args") ? 3 : pc.trim().split("\\s+").length - 1; for (int k = 0; k < n; k++) argOwner.put(i.getMaxAddress().add(1 + k), i.getAddress()); }
    for (Address s : sites) {
      if (getFunctionContaining(s) != null || getInstructionAt(s) == null) continue;
      Address base = currentProgram.getMemory().getBlock(s).getStart(), st = s;
      for (int g = 0; g < 600 && st.compareTo(base) > 0; g++) { Address p = st.subtract(1);
        if (getFunctionContaining(p) != null) break;
        if (l.getDefinedDataContaining(p) != null) { Address ow = argOwner.get(p); if (ow == null || getFunctionContaining(ow) != null) break; }
        st = p; }
      boolean done = false;
      for (int tries = 0; tries < 12 && !done && st.compareTo(s) <= 0; tries++) {
        AddressSet before = new AddressSet(); for (Instruction ii : l.getInstructions(new AddressSet(st, s), true)) before.add(ii.getMinAddress(), ii.getMaxAddress());
        if (getInstructionContaining(st) == null && !disassemble(st)) break;
        if (getInstructionAt(st) == null) break;
        Function f = createFunction(st, nm(st, "orph_")); if (f == null) break;
        boolean hit = f.getBody().contains(s);
        if (!sane(f)) { AddressSet bs = new AddressSet(f.getBody()).intersect(new AddressSet(st, s)); removeFunction(f); clearListing(bs.subtract(before)); break; }
        made++; if (hit) { done = true; break; }
        Address nx = null; for (Address q = f.getBody().getMaxAddress().add(1); q.compareTo(s) <= 0; q = q.add(1)) { if (getFunctionContaining(q) != null) continue; Address ow = argOwner.get(q); if (ow != null && getFunctionContaining(ow) != null) continue; nx = q; break; }
        if (nx == null || nx.compareTo(st) <= 0) break; st = nx;
      }
      // a small table (2-byte pointers of the same bank, text) sits before the code: try the addresses its words point to, then the positions that open with a usual first opcode
      if (!done && getFunctionContaining(s) == null) {
        List<Address> cs = new ArrayList<>(); long span = s.subtract(st); TreeSet<Address> ptrs = new TreeSet<>();
        for (int k = 0; k + 1 < span && k < 400; k++) { int w = ((getByte(st.add(k)) & 0xff) << 8) | (getByte(st.add(k + 1)) & 0xff); long d = w - st.getOffset(); if (d > k + 1 && d <= span && k < 64) ptrs.add(st.add(d)); }
        cs.addAll(ptrs);
        for (int k = 1; k <= span && k < 400; k++) { int op = getByte(st.add(k)) & 0xff; if ("34 bd 8d 86 cc 8e ce 10 c6 96 dc b6 fc 9e 0d 7d 0f 7f 32".contains(String.format("%02x", op))) cs.add(st.add(k)); }
        for (Address c : cs) {
          if (getFunctionContaining(c) != null || getInstructionContaining(c) != null && getInstructionAt(c) == null || l.getDefinedDataContaining(c) != null) continue;
          AddressSet before = new AddressSet(); for (Instruction ii : l.getInstructions(new AddressSet(st, s), true)) before.add(ii.getMinAddress(), ii.getMaxAddress());
          if (getInstructionAt(c) == null && !disassemble(c)) continue;
          Function f = createFunction(c, nm(c, "orph_")); if (f == null) continue;
          if (f.getBody().contains(s) && sane(f)) { made++; done = true; break; }
          AddressSet bs = new AddressSet(f.getBody()).intersect(new AddressSet(st, s)); removeFunction(f); clearListing(bs.subtract(before));
        }
      }
      if (!done && getFunctionContaining(s) == null) { left++; if (report) println("orphan site " + s + " walk-back start " + st); }
    }
    println("orphan sites: functions added " + made + ", sites left " + left);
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
    if ("1".equals(System.getenv("WPC_INDIRECT_JMP_AS_CALL"))) {   // every computed jump: no invented switch cases (their tables are unbounded for Ghidra)
      int m = 0; for (Instruction ins : currentProgram.getListing().getInstructions(true)) { if (ins.getFlowType().isJump() && ins.getFlowType().isComputed()) { ins.setFlowOverride(FlowOverride.CALL_RETURN); m++; } }
      println("computed jumps made CALL_RETURN: " + m);
    }
    println("flow overrides applied: " + n);
  }
  // Functions known to be data decoded as code (env WPC_DROP_FUNCS = file, one Ghidra address a line, e.g. `BANK25::43be` or `8081`; `#` comments): removed with their
  // listing so the bytes are reported as data in the coverage report. The list is made by wpc_bad_flow_report.py from a first export: generic functions (call_*, gap_*,
  // tbl_*, FUN_*, caseD_*) that end in "Bad instruction" and that no other function calls (AFM 1.13b: 42 of them, none called; a data table whose address was taken by
  // `cmpy #addr` or a pointer-table seed). A bookmark test inside Ghidra was tried and dropped real functions (35:4cb6), so the decision stays with the report.
  void dropListedFunctions() throws Exception {
    int n = 0; String df = System.getenv("WPC_DROP_FUNCS");
    if (df != null && Files.exists(Paths.get(df))) for (String ln : Files.readAllLines(Paths.get(df))) {
      ln = ln.trim(); if (ln.isEmpty() || ln.startsWith("#")) continue;
      String[] pr = ln.split("\\s+"); ln = pr[0]; Address upto = pr.length > 1 ? currentProgram.getAddressFactory().getAddress(pr[1]) : null;
      Address ad = currentProgram.getAddressFactory().getAddress(ln); Function f = ad == null ? null : getFunctionAt(ad);
      if (f != null) {
        // the dropped body may run through the code of a real function (data decoded as code that flows into it: AFM 39:5a45 ran through 39:5a75..): clear only up to the first other function entry
        // inside the body, keep the rest and rebuild those functions so their body follows the code again (before this, 39:5a75 lost its code and ended in a Bad instruction).
        AddressSet bs = new AddressSet(f.getBody()); Address first = null; List<Function> keep = new ArrayList<>();
        for (Function g : currentProgram.getFunctionManager().getFunctions(true)) { if (g == f) continue; Address ge = g.getEntryPoint(); if (bs.contains(ge)) { keep.add(g); if (first == null || ge.compareTo(first) < 0) first = ge; } }
        println("drop " + ln + " body " + bs.getMinAddress() + "-" + bs.getMaxAddress() + " ranges " + bs.getNumAddressRanges() + " other entries inside: " + keep.size());
        removeFunction(f);
        if (first != null) bs = bs.subtract(new AddressSet(first, bs.getMaxAddress()));
        if (upto != null) { bs = bs.subtract(new AddressSet(upto, bs.getMaxAddress())); } // `ENTRY UPTO` in the drop file: the data decoded as code stops at UPTO, the real function starts there
        clearListing(bs); n++;
        if (upto != null && getFunctionAt(upto) == null) { disassemble(upto); createFunction(upto, null); }
        for (Function g : keep) { Address ge = g.getEntryPoint(); removeFunction(g); disassemble(ge); createFunction(ge, null); }
      }
    }
    println("functions dropped (WPC_DROP_FUNCS): " + n);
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
  // Shared jump tails (env WPC_JMP_TAILS = file, one Ghidra address per line, e.g. `c6aa`): code that many functions reach by `jmp` (a task-end epilogue,
  // AFM 3f:c6aa: 74 sites). Ghidra keeps such a tail as a label inside every function that jumps to it (its body is then copied into each decompilation and the
  // function seems to run on into the OS). Each `jmp` to the tail becomes CALL_RETURN, the tail becomes a function and the jumping functions are rebuilt.
  void applyJmpTails() {
    String f = System.getenv("WPC_JMP_TAILS"); int n = 0, fx = 0;
    if (f == null || f.isEmpty()) return;
    try { for (String line : Files.readAllLines(Paths.get(f))) {
      line = line.trim(); if (line.isEmpty() || line.startsWith("#")) continue;
      Address t = currentProgram.getAddressFactory().getAddress(line.split("[ ,]")[0]); if (t == null) continue;
      Function ft = getFunctionAt(t); if (ft == null) { disassemble(t); }
      Set<Address> entries = new HashSet<>();
      for (Instruction ins : currentProgram.getListing().getInstructions(true)) {
        if (!ins.getFlowType().isJump() || ins.getFlowType().isConditional() || ins.getFlowType().isComputed()) continue;
        Address[] fl = ins.getFlows(); if (fl.length != 1 || !fl[0].equals(t)) continue;
        ins.setFlowOverride(FlowOverride.CALL_RETURN); n++;
        Function c = currentProgram.getFunctionManager().getFunctionContaining(ins.getAddress()); if (c != null && !c.getEntryPoint().equals(t)) entries.add(c.getEntryPoint());
      }
      Function old = getFunctionAt(t); if (old != null) removeFunction(old);
      createFunction(t, "tail_" + t.toString().replace("::", "_"));
      for (Address e : entries) { Function c = getFunctionAt(e); if (c != null) removeFunction(c); disassemble(e); createFunction(e, null); fx++; }
    } } catch (Exception e) { println("jmp tails: " + e); }
    analyzeChanges(currentProgram);
    println("jump tails: jumps made call-return " + n + ", functions rebuilt " + fx);
  }
  public void run() throws Exception {
    applyFlowOverrides();
    applyJmpTails();
    String[] args = getScriptArgs(); int callTotal = 0; for (int r = 0; r < 4; r++) { int c = fillCallTargets(); callTotal += c; if (c == 0) break; analyzeChanges(currentProgram); } println("call-target functions added: " + callTotal);
    for (int r = 0; r < 4; r++) { int c = fillOrphanSites(false); if (c == 0) break; analyzeChanges(currentProgram); callTotal += fillCallTargets(); analyzeChanges(currentProgram); }
    println("call-target functions after the orphan pass: " + callTotal);
    int gapTotal = 0; for (int r = 0; r < 6; r++) { int g = fillGaps(); gapTotal += g; if (g == 0) break; analyzeChanges(currentProgram); }
    println("gap fill: functions added " + gapTotal);
    mergeTails(); analyzeChanges(currentProgram);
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
          Instruction last = l.getInstructionContaining(f.getBody().getMaxAddress()); ok = ok && n >= 4 && last != null && last.getFlowType().isTerminal(); }
        if (!ok) { if (f != null) { AddressSet bs = new AddressSet(f.getBody()); removeFunction(f); clearListing(bs.subtract(decoded)); } else { clearListing(ad, ad); } rejected++; continue; }
        added++; total++; decoded.add(f.getBody());
      }
      analyzeChanges(currentProgram);
      if (added == 0) break;
    }
    println("table seeds: candidates " + cand.size() + ", functions added " + total + ", rejected " + rejected + ", in already-decoded territory (counted per round) " + skipped + ", rounds " + (rounds + 1));
    fillOrphanSites(true);
    applyFlowOverrides();   // again: code decoded by the tiers above
    dropBogusFunctions();
    dropListedFunctions();
  }
}
