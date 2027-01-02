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
import ghidra.program.model.symbol.*;
import java.nio.file.*;
import java.util.*;

public class WpcSeeds extends GhidraScript {

  String nm(Address ad, String tag) { return tag + ad.toString().replace("BANK", "b").replace("::", "_").toLowerCase(); }
  // tier 1b: targets of call references from decoded code (the auto-analysis does not create these functions on 6809 when the call
  // site carries inline arguments); precise because the call site is an instruction Ghidra already decoded.
  int fillCallTargets() throws Exception {
    Listing l = currentProgram.getListing(); int made = 0; Set<Address> tg = new TreeSet<>();
    for (Instruction i : l.getInstructions(true)) { if (!i.getFlowType().isCall()) continue; Address ft = i.getFallThrough(); for (Address t : i.getFlows()) if (!t.equals(ft)) tg.add(t); }   // getFlows() also returns an overridden fall-through (every inline-argument site): not a call target (MB 1.06b: functions cut in the middle, 28:4607 instead of 28:4600)
    Set<Address> direct = new HashSet<>(); for (Instruction i : l.getInstructions(true)) { String m = i.getMnemonicString().toLowerCase(); if (m.equals("jsr") || m.equals("bsr") || m.equals("lbsr")) if (getFunctionContaining(i.getAddress()) != null) for (Address t : i.getFlows()) if (!t.equals(i.getFallThrough())) direct.add(t); }
    for (Address t : tg) {
      MemoryBlock mb = currentProgram.getMemory().getBlock(t); if (mb == null || !mb.isInitialized()) continue;   // a call into RAM / ASIC space (garbage decoded as code) is no function (MM 1.09c: 53 bogus functions at 0x0027..0x3fff)
      if (getFunctionAt(t) != null || getDataContaining(t) != null) continue;
      if (getFunctionContaining(t) != null && !(direct.contains(t) && l.getInstructionAt(t) != null)) continue;   // a `jsr` into the middle of a routine is a second entry: a function of its own (AFM 3f:ad2e inside ad2b, 3f:8ecf)
      if (l.getInstructionAt(t) == null) { if (getInstructionContaining(t) != null || !disassemble(t)) continue; }
      if (createFunction(t, nm(t, "call_")) != null) made++;
    }
    return made;
  }
  // tier 1c: inline-argument sites that no function contains. WpcSetup disassembles every site, so a routine that nothing calls (reached by a script or a 2-byte table) is half decoded:
  // the bytes before its first site stay undefined and the gap pass skips it. Walk back from the site to the end of the previous function / foreign data, decode from there, and keep the
  // function when its flow reaches the site. A clean routine found on the way (ends before the site) is kept too. Sites left over are printed (`orphan site`).
  Map<Address, Address> argOwner = null;
  // bytes that decode but are no code: FF filling (`stu $ffff`, AFM 0d:7e0f) or a table of small numbers (`ror $05 ; clr $02 ; jmp $03`, direct-page operations only: AFM 37:4bcb),
  // or a table of small words in front of the code (`neg $3d ; neg $3e ...`, four `neg` of the direct page: MM 1.09c 28:4ba8, all WPC 39:6138)
  boolean looksData(Function f) throws Exception {
    int n = 0, dp = 0, ff = 0, neg = 0; for (Instruction in : currentProgram.getListing().getInstructions(f.getBody(), true)) { byte[] b = in.getBytes(); n++; if ((b[0] & 0xff) < 0x10) dp++; if (b[0] == 0 && ++neg >= 4) return true; for (byte x : b) { ff = x == -1 ? ff + 1 : 0; if (ff >= 4) return true; } }
    return n > 0 && dp * 4 >= n * 3;
  }
  boolean sane(Function f) throws Exception {
    boolean any = false; Instruction last = null; for (Instruction in : currentProgram.getListing().getInstructions(f.getBody(), true)) { any = true; last = in; String m = in.getMnemonicString().toLowerCase(); if (m.startsWith("swi") || m.equals("sync") || m.equals("cwai")) return false;
      if (!in.getFlowType().isCall()) for (Address q : in.getFlows()) if (getInstructionAt(q) == null && !q.equals(in.getFallThrough()) && (getInstructionContaining(q) != null || !disassemble(q) || getInstructionAt(q) == null)) return false; }   // a branch into bytes that do not decode: text or a table read as code (MB 28:523c, 3a:5a10)
    if (looksData(f)) return false;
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
  // one try at a function that opens in a gap; null = refused (bytes cleared again), `negEnd` = end of the last `neg <$nn` of a refused body (a table of small words in front of the code)
  Address negEnd = null;
  AddressSet tryGap(Address ad, Address endGap, AddressSet decoded) throws Exception {
    Listing l = currentProgram.getListing(); negEnd = null; if (!disassemble(ad)) return null;
    Function f = createFunction(ad, nm(ad, "gap_"));
    if (f == null) { clearListing(ad, ad.add(Math.min(endGap.subtract(ad) + 1, 64) - 1)); return null; }
    // the body may run out of the gap only into code decoded before (`jsr effect ; jmp cb16`: the shared end lies in the fixed bank; Monster Bash 2e:478c, 26 task stubs were refused)
    AddressSetView body = f.getBody(); AddressSet inGap = new AddressSet(body).intersect(new AddressSet(ad, endGap)), out = new AddressSet(body).subtract(inGap); boolean ok = out.subtract(decoded).isEmpty() && inGap.getNumAddresses() >= 2;
    Instruction last = ok ? l.getInstructionContaining(inGap.getMaxAddress()) : null;
    if (ok) { ok = last != null && (last.getFlowType().isTerminal() || last.getFlowType().isJump() && last.getFallThrough() == null); }
    if (ok) { for (Instruction in : l.getInstructions(body, true)) if (in.getMnemonicString().toLowerCase().startsWith("swi") || in.getMnemonicString().equalsIgnoreCase("sync")) ok = false; }
    ok = ok && sane(f);   // a branch into bytes that do not decode: an image bank read as code
    if (!ok) { AddressSet bs = new AddressSet(body).intersect(new AddressSet(ad, endGap)); int neg = 0; Address ne = null; for (Instruction in : l.getInstructions(body, true)) if (in.getBytes()[0] == 0) { neg++; ne = in.getMaxAddress().add(1); } if (neg >= 4) negEnd = ne;
      removeFunction(f); clearListing(bs); return null; }   // clear only the gap itself: the flow of a rejected gap function may run into real code already decoded (MM 1.09c 2a:4fd5: body wiped)
    return inGap;
  }
  // tier 3: gap fill
  int fillGaps() throws Exception {
    Listing l = currentProgram.getListing(); int made = 0; AddressSet decoded = new AddressSet(); for (Instruction ii : l.getInstructions(true)) decoded.add(ii.getMinAddress(), ii.getMaxAddress());
    for (MemoryBlock b : currentProgram.getMemory().getBlocks()) {
      if (!b.isInitialized() || b.getName().equals("RAM")) continue;
      long size = b.getSize(); byte[] buf = new byte[(int) size]; b.getBytes(b.getStart(), buf);
      for (int i = 1; i < size; i++) {
        Address ad = b.getStart().add(i), prev = b.getStart().add(i - 1);
        if ((buf[i] & 0xff) == 0xff) continue;
        if (l.getFunctionContaining(prev) == null || l.getFunctionContaining(ad) != null || l.getInstructionContaining(ad) != null || l.getDefinedDataContaining(ad) != null) continue;
        int gapEnd = i; while (gapEnd < size && l.getFunctionContaining(b.getStart().add(gapEnd)) == null && l.getInstructionContaining(b.getStart().add(gapEnd)) == null && l.getDefinedDataContaining(b.getStart().add(gapEnd)) == null) gapEnd++;
        if (gapEnd - i < 3) continue;
        Address endGap = b.getStart().add(gapEnd - 1); AddressSet inGap = tryGap(ad, endGap, decoded);
        // the code behind the table: first usual opening opcode within 16 bytes (WPC 39:6192, the text entry behind the table 39:6138)
        if (inGap == null && negEnd != null) { Address e = negEnd; for (int k = 0; k < 16 && inGap == null && e.add(k).compareTo(endGap) < 0; k++) if ("34 bd 8d 86 cc 8e ce 10 c6 96 dc b6 fc 9e 0d 7d 0f 7f 32".contains(String.format("%02x", getByte(e.add(k)) & 0xff))) inGap = tryGap(e.add(k), endGap, decoded); }
        if (inGap == null) continue;
        made++; decoded.add(inGap); i = (int) inGap.getMaxAddress().subtract(b.getStart());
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
    // the condition interpreter of the WPC-95 OS (`jmp [a,y]` then `ldy`: 6e b6 10 ae, 3f:b0d0 on MM, AFM and MB) needs it every time: without it the decompiler dies on the routine (MM b0ab) and 70 bad instructions follow
    try { Memory mm = currentProgram.getMemory(); Address at = currentProgram.getAddressFactory().getDefaultAddressSpace().getAddress(0x8000); byte[] pat = {0x6e, (byte) 0xb6, 0x10, (byte) 0xae};
      for (at = mm.findBytes(at, pat, null, true, monitor); at != null && at.getAddressSpace().equals(currentProgram.getAddressFactory().getDefaultAddressSpace()); at = mm.findBytes(at.add(1), pat, null, true, monitor)) { Instruction i = getInstructionAt(at); if (i == null) { disassemble(at); i = getInstructionAt(at); } if (i != null) { i.setFlowOverride(FlowOverride.CALL_RETURN); n++; } } } catch (Exception e) { println("condition interpreter: " + e); }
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
  // Graphics, samples and text read as code: a routine with a branch or a fall through into bytes that do not decode, reached only by routines that nothing reaches. Dropped with those (at most three).
  boolean broken(Function f) {
    for (Instruction i : currentProgram.getListing().getInstructions(f.getBody(), true)) { List<Address> to = new ArrayList<>(); if (!i.getFlowType().isCall() || i.getFlowOverride() != FlowOverride.NONE) to.addAll(Arrays.asList(i.getFlows())); if (i.getFallThrough() != null) to.add(i.getFallThrough());
      for (Address q : to) { MemoryBlock mb = currentProgram.getMemory().getBlock(q); if (mb == null || !mb.isInitialized() || getInstructionAt(q) != null || getInstructionContaining(q) != null || currentProgram.getListing().getDefinedDataContaining(q) != null) continue;   // defined data after a call: its inline argument
        boolean dec = disassemble(q) && getInstructionAt(q) != null; if (!dec) { println("not decodable: " + i.getAddress() + " " + i + " -> " + q); return true; } println("decodable but not decoded: " + i.getAddress() + " -> " + q); } }
    return false;
  }
  boolean looksDataQuiet(Function f) { try { return looksData(f); } catch (Exception e) { return false; } }
  // Image and sound banks: under 1 % of the bank is held by functions, all of them from candidates of a table (Monster Bash banks 02, 05, 06, 0f: 16 `routines` made of pixels). Kept when code of another bank reaches them.
  void dropInDataBanks() {
    Set<String> data = new HashSet<>(); FunctionManager fm = currentProgram.getFunctionManager();
    for (MemoryBlock b : currentProgram.getMemory().getBlocks()) { if (!b.getName().startsWith("BANK")) continue; long n = 0; Iterator<Function> it = fm.getFunctions(new AddressSet(b.getStart(), b.getEnd()), true); while (it.hasNext()) n += it.next().getBody().getNumAddresses(); if (n <= 0 || n * 100 >= b.getSize()) continue; int[] h = new int[256]; byte[] buf = new byte[(int) b.getSize()]; try { b.getBytes(b.getStart(), buf); } catch (Exception x) { continue; } int top = 0; for (byte x : buf) top = Math.max(top, ++h[x & 0xff]); if (top * 10 < buf.length * 9) data.add(b.getName()); }   // a bank filled with one byte (bank 18: rts, the absent monitor) is no data
    Set<Address> del = new TreeSet<>();
    for (boolean more = true; more; ) { more = false;
      for (Function f : fm.getFunctions(true)) { MemoryBlock b = currentProgram.getMemory().getBlock(f.getEntryPoint()); if (b == null || !data.contains(b.getName()) || del.contains(f.getEntryPoint()) || entries.contains(f.getEntryPoint())) continue; boolean used = false;
        for (Reference r : getReferencesTo(f.getEntryPoint())) { Function c = getFunctionContaining(r.getFromAddress()); if (c != null && !c.equals(f) && !del.contains(c.getEntryPoint())) { MemoryBlock cb = currentProgram.getMemory().getBlock(c.getEntryPoint()); if (!data.contains(cb.getName())) used = true; } }
        if (!used) { del.add(f.getEntryPoint()); more = true; } } }
    for (Address e : del) { Function f = getFunctionAt(e); if (f != null) { AddressSetView body = f.getBody(); removeFunction(f); for (AddressRange g : body) try { clearListing(g.getMinAddress(), g.getMaxAddress()); } catch (Exception x) { } } }
    println("data banks " + new TreeSet<>(data) + ", routines dropped there: " + del.size() + " " + del);
  }
  void dropBroken() {
    Set<Address> del = new TreeSet<>();
    for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
      if (!broken(f) && !looksDataQuiet(f)) continue; Set<Address> up = new TreeSet<>(); Deque<Address> q = new ArrayDeque<>(); q.add(f.getEntryPoint()); boolean ok = true;
      while (!q.isEmpty() && ok) { Address e = q.poll(); if (!up.add(e)) continue; if (entries.contains(e) || up.size() > 3) { ok = false; break; }
        for (Reference r : getReferencesTo(e)) { Function c = getFunctionContaining(r.getFromAddress()); if (c != null) q.add(c.getEntryPoint()); } }
      if (ok) del.addAll(up); else println("broken but reached: " + f.getEntryPoint());
    }
    for (Address e : del) { Function f = getFunctionAt(e); if (f != null) removeFunction(f); }
    println("data read as code, routines dropped: " + del.size() + " " + del);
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
  // Split functions: Ghidra's "Shared Return Calls" analyzer turns a plain `jmp` / `bra` into CALL_RETURN, also when its target is only the rest of the same routine (`jmp` to the next
  // instruction, AFM 2f:4563, 35:4549). The rest then belongs to no function, and the orphan pass makes an `orph_` function of it: the decompilation loses the second half of the routine.
  // A jump is given back its flow when nothing calls its target and every jump to it comes from one routine; the routine is rebuilt. Jumps listed by hand (WPC_JMP_TAILS, WPC_FLOW_OVERRIDES) stay.
  Set<Address> listed(String env) { Set<Address> r = new HashSet<>(); String f = System.getenv(env); if (f == null || f.isEmpty()) return r;
    try { for (String ln : Files.readAllLines(Paths.get(f))) { ln = ln.trim(); if (ln.isEmpty() || ln.startsWith("#")) continue; Address a = currentProgram.getAddressFactory().getAddress(ln.split("[ ,]")[0]); if (a != null) r.add(a); } } catch (Exception e) { println(env + ": " + e); } return r; }
  Set<Address> healedTails = new TreeSet<>(); Map<Address, Address> healedOf = new TreeMap<>();
  Set<Address> entries = new HashSet<>();   // entries given by a hand-checked seed (`registry entry ...`: reason that does not start with table / call / static): real entries, never merged into the routine that jumps to them (Monster Bash 35:4fb6, effect 3b:6506)
  // Jump targets left undecoded: in `jsr X ; jmp next ; bcs ...` (a compiler stub for a test) the shared-return analyzer makes the `jmp` a CALL_RETURN before its target is decoded, and nothing decodes it later: no function, no orphan site,
  // no failure, the end of the routine is simply missing (Monster Bash 31:40c4, AFM 3a:7715; about 120 places per game). Decode every target of a jump that belongs to a function, then healSplits gives the flow back.
  int decodeJumpTargets() throws Exception {
    int n = 0; Listing l = currentProgram.getListing(); Set<Address> redo = new TreeSet<>();
    for (int r = 0; r < 20; r++) { List<Address[]> todo = new ArrayList<>();
      for (Instruction i : l.getInstructions(true)) { if (!i.getFlowType().isJump() && i.getFlowOverride() != FlowOverride.CALL_RETURN) continue; if (i.getMnemonicString().toLowerCase().matches("l?[jb]sr")) continue;
        for (Address t : i.getFlows()) { MemoryBlock b = currentProgram.getMemory().getBlock(t); if (b == null || !b.isInitialized() || l.getInstructionContaining(t) != null || l.getDefinedDataContaining(t) != null) continue;
          Function f = getFunctionContaining(i.getAddress()); if (f != null) todo.add(new Address[]{t, f.getEntryPoint()}); } }
      int m = 0; for (Address[] q : todo) if (l.getInstructionContaining(q[0]) == null && disassemble(q[0]) && l.getInstructionAt(q[0]) != null) { m++; redo.add(q[1]); }
      n += m; if (m == 0) break; }
    for (Address e : redo) { Function c = getFunctionAt(e); if (c != null) ghidra.app.cmd.function.CreateFunctionCmd.fixupFunctionBody(currentProgram, c, monitor); }
    println("undecoded jump targets decoded: " + n + " for " + redo.size() + " functions"); return n;
  }
  void readEntries(String file) throws Exception {
    AddressSpace sp = currentProgram.getAddressFactory().getDefaultAddressSpace();
    // a table candidate (`table 3b:710c stride 11 (run 24)`) counts as an entry when its table lies in a bank that holds code (5 functions or more: not graphics or text) and not right beside its target
    // (AFM 2b:4592, a lamp effect that another lamp effect also jumps to, 35:4a9b, 35:4af5, 3f:fa33)
    Map<String, Integer> nf = new HashMap<>(); for (Function f : currentProgram.getFunctionManager().getFunctions(true)) { MemoryBlock b = currentProgram.getMemory().getBlock(f.getEntryPoint()); if (b != null) nf.merge(b.getName(), 1, Integer::sum); }
    java.util.regex.Pattern tp = java.util.regex.Pattern.compile("table ([0-9a-f]{2}):([0-9a-f]{4}) .*"); int nt = 0;
    for (String line : Files.readAllLines(Paths.get(file))) { String[] p = line.split(",", 3); if (p.length < 3) continue; java.util.regex.Matcher m = tp.matcher(p[2]); if (!m.matches()) continue;
      int v = Integer.parseInt(p[1].trim(), 16), tv = Integer.parseInt(m.group(2), 16); boolean fx = p[0].equals("fix"); String tb = "BANK" + m.group(1).toUpperCase(), vb = "BANK" + p[0].trim().toUpperCase();
      if (tv < 0x8000 && nf.getOrDefault(tb, 0) < 5) continue; if ((fx ? tv >= 0x8000 : tb.equals(vb) && tv < 0x8000) && Math.abs(tv - v) < 0x200) continue;
      if (fx) entries.add(sp.getAddress(v)); else { MemoryBlock b = currentProgram.getMemory().getBlock(vb); if (b == null) continue; entries.add(b.getStart().add(v - 0x4000)); } nt++; }
    println("table candidates kept as entries: " + nt);
    for (String line : Files.readAllLines(Paths.get(file))) { String[] p = line.split(",", 3); if (p.length < 3 || p[2].matches("(table|call|static|task|vector|unreferenced|code-like|orphan|direct|start).*") || !p[1].trim().matches("[0-9a-fA-F]{4}")) continue; int v = Integer.parseInt(p[1].trim(), 16);
      if (p[0].equals("fix") || p[0].equalsIgnoreCase("3f")) entries.add(sp.getAddress(v)); else { MemoryBlock b = currentProgram.getMemory().getBlock("BANK" + p[0].trim().toUpperCase()); if (b != null) entries.add(b.getStart().add(v - 0x4000)); } }
  }
  // A tail healed early can turn out to be shared once more code is decoded (AFM 3f:c9c6, reached by `bra` / `jmp` from 20 routines): it becomes a function again and its jumps CALL_RETURN, else its body is copied into each of them.
  // Instructions decoded but in no function: the coverage report does not list them as a gap and no C shows them (Monster Bash 3b:69f0, 39:61a3, 33:42bc). A run reached by a jump of a function goes into that body, else it becomes a function.
  int adoptOrphans() throws Exception {
    Listing l = currentProgram.getListing(); int made = 0, grown = 0, refused = 0; Set<Address> bad = new HashSet<>();
    for (int r = 0; r < 10; r++) { int m = 0; AddressSet owned = new AddressSet(); for (Function f : l.getFunctions(true)) owned.add(f.getBody());
      Set<Address> redo = new TreeSet<>(); List<Address> starts = new ArrayList<>(); Address end = null;
      for (Instruction i : l.getInstructions(true)) { Address a = i.getMinAddress(); if (owned.contains(a) || !currentProgram.getMemory().getBlock(a).isInitialized()) continue;
        for (Reference q : getReferencesTo(a)) if (q.getReferenceType().isJump()) { Function f = getFunctionContaining(q.getFromAddress()); if (f != null) redo.add(f.getEntryPoint()); }
        if (end == null || !end.equals(a) || i.getFallFrom() == null) starts.add(a); end = i.getMaxAddress().add(1); }
      for (Address e : redo) { Function f = getFunctionAt(e); if (f == null) continue; long n = f.getBody().getNumAddresses(); ghidra.app.cmd.function.CreateFunctionCmd.fixupFunctionBody(currentProgram, f, monitor); if (f.getBody().getNumAddresses() > n) { grown++; m++; } }
      for (Address a : starts) { if (bad.contains(a) || getFunctionContaining(a) != null || l.getInstructionAt(a) == null) continue; Function f = createFunction(a, nm(a, "orph_")); if (f == null) { bad.add(a); continue; }
        if (!sane(f)) { removeFunction(f); bad.add(a); refused++; continue; } made++; m++; }
      if (m == 0) break; fillCallTargets(); analyzeChanges(currentProgram); }
    println("code in no function: functions added " + made + ", bodies completed " + grown + ", refused " + refused); return made + grown;
  }
  // `ldy #next ; jmp test ; next: ...`: the routine called before the RAM is trusted returns by `jmp ,y`. The address after the jump is code nobody refers to (WPC reset, Monster Bash 3f:8eb4: the whole start of the game hung on it).
  int returnsThroughY() throws Exception {
    Listing l = currentProgram.getListing(); int n = 0; List<Address> at = new ArrayList<>();
    for (Instruction i : l.getInstructions(true)) { byte[] b = i.getBytes(); if (b.length != 3 || (b[0] & 0xff) != 0x7e) continue; Instruction p = l.getInstructionBefore(i.getAddress()); if (p == null || !p.getMaxAddress().add(1).equals(i.getAddress())) continue;
      byte[] q = p.getBytes(); Address nx = i.getMaxAddress().add(1); if (q.length == 4 && (q[0] & 0xff) == 0x10 && (q[1] & 0xff) == 0x8e && ((q[2] & 0xff) << 8 | q[3] & 0xff) == (nx.getOffset() & 0xffff)) at.add(nx); }
    for (Address a : at) { if (getFunctionContaining(a) != null) continue; if (getInstructionAt(a) == null && !disassemble(a)) continue; if (createFunction(a, nm(a, "ret_")) != null) n++; }
    println("code returned to through Y: " + n + " of " + at); return n;
  }
  int reshareTails() throws Exception {
    int n = 0; Listing l = currentProgram.getListing(); Map<Address, List<Instruction>> by = new TreeMap<>();
    for (Instruction i : l.getInstructions(true)) { String m = i.getMnemonicString().toLowerCase(); if (!(m.equals("jmp") || m.equals("bra") || m.equals("lbra"))) continue; Address[] fl = i.getFlows(); if (fl.length == 1 && healedTails.contains(fl[0])) by.computeIfAbsent(fl[0], k -> new ArrayList<>()).add(i); }
    for (Address t : by.keySet()) {
      Set<Address> own = new TreeSet<>(); for (Instruction i : by.get(t)) { Iterator<Function> it = currentProgram.getFunctionManager().getFunctionsOverlapping(new AddressSet(i.getAddress())); while (it.hasNext()) own.add(it.next().getEntryPoint()); }
      Set<Address> far = new TreeSet<>(); Function host = getFunctionContaining(t); for (Instruction i : by.get(t)) { Function c = getFunctionContaining(i.getAddress()); if (c != null && (host == null || !c.equals(host))) far.add(c.getEntryPoint()); }
      if (getFunctionAt(t) == null && own.size() < 2 && far.isEmpty()) continue;
      if (getFunctionAt(t) == null) { if (createFunction(t, nm(t, "tail_")) == null) continue; }
      for (Instruction i : by.get(t)) { Function c = getFunctionContaining(i.getAddress()); if (c != null && !c.getEntryPoint().equals(t)) { i.setFlowOverride(FlowOverride.CALL_RETURN); own.add(c.getEntryPoint()); } }
      for (Address e : own) { Function c = getFunctionAt(e); if (c != null) ghidra.app.cmd.function.CreateFunctionCmd.fixupFunctionBody(currentProgram, c, monitor); } n++;
    }
    println("tails found shared after all: " + n); return n;
  }
  // Last pass: a plain `jmp` / `bra` to the entry of another function that something calls, or that two routines or more jump to, is a tail call. Ghidra's own analyzer misses the functions made late (table and gap passes):
  // their body was then copied into every routine that jumps to them (Monster Bash 3f:cb20, AFM 3f:8dd4 the reset routine: 8 copies).
  // True when the code at t pops or releases more stack than it pushed: it ends the frame of the routine that jumps to it, so it is a shared end and not a routine (Monster Bash 3f:cd7d, entered from cd61 and cd73).
  boolean opensFrame(Address t) throws Exception {
    Listing l = currentProgram.getListing(); Map<Address, Integer> seen = new HashMap<>(); Deque<Object[]> q = new ArrayDeque<>(); q.add(new Object[]{t, 0});
    while (!q.isEmpty() && seen.size() < 2000) { Object[] e = q.poll(); Address a = (Address) e[0]; int d = (Integer) e[1]; if (seen.containsKey(a)) continue; Instruction i = l.getInstructionAt(a); if (i == null) continue; seen.put(a, d);
      byte[] b = i.getBytes(); int op = b[0] & 0xff, pb = b.length > 1 ? b[1] & 0xff : 0;
      if (op == 0x34 || op == 0x35) { int n = 0; for (int k = 0; k < 8; k++) if ((pb >> k & 1) == 1) n += k < 4 ? 1 : 2; if (op == 0x34) d += n; else { if (d - (pb >> 7 == 1 ? n - 2 : n) < 0) return true; d -= n; if (pb >> 7 == 1) continue; } }
      else if (op == 0x32) { int off; if (pb < 0x80 && (pb & 0x60) == 0x60) off = (pb & 0x10) != 0 ? (pb & 0x1f) - 32 : pb & 0x1f; else if (pb == 0xe8) off = b[2]; else if (pb == 0xe9) off = b[2] << 8 | b[3] & 0xff; else return false; d -= off; if (d < 0) return true; }
      if (i.getFlowType().isTerminal() && i.getFlowOverride() == FlowOverride.NONE && op != 0x16 && op != 0x20 && op != 0x7e) continue;
      if (i.getFallThrough() != null) q.add(new Object[]{i.getFallThrough(), d});
      if (!i.getFlowType().isCall()) for (Address x : i.getFlows()) if (getFunctionAt(x) == null) q.add(new Object[]{x, d}); }
    return false;
  }
  // The shared ends made functions although they end their caller's frame: the function is removed and the jumps are plain jumps again; the decompiler then shows the end in each routine that reaches it.
  void dropFrameTails() throws Exception {
    Listing l = currentProgram.getListing(); Map<Address, List<Instruction>> by = new TreeMap<>(); Set<Address> called = new HashSet<>(); int n = 0; StringBuilder sb = new StringBuilder(); Set<Address> jt = listed("WPC_JMP_TAILS");
    for (Instruction i : l.getInstructions(true)) { String m = i.getMnemonicString().toLowerCase(); Address ft = i.getFallThrough(); Address[] fl = i.getFlows(); boolean sub = m.equals("jsr") || m.equals("bsr") || m.equals("lbsr");
      if (!sub && i.getFlowType().isJump() || i.getFlowOverride() == FlowOverride.CALL_RETURN && !sub) { for (Address x : fl) if (getFunctionAt(x) != null) by.computeIfAbsent(x, k -> new ArrayList<>()).add(i); } else if (sub) for (Address x : fl) if (!x.equals(ft)) called.add(x); }
    Set<Address> redo = new TreeSet<>();
    for (Address t : by.keySet()) { Function f = getFunctionAt(t); if (f == null || called.contains(t) || entries.contains(t) || jt.contains(t) || !f.getName().matches("(tail_|orph_|gap_|FUN_|call_).*") || !opensFrame(t)) continue;
      removeFunction(f); for (Instruction i : by.get(t)) { if (i.getFlowOverride() == FlowOverride.CALL_RETURN) i.setFlowOverride(FlowOverride.NONE); Function c = getFunctionContaining(i.getAddress()); if (c != null) redo.add(c.getEntryPoint()); } n++; sb.append(t + " "); }
    for (Address e : redo) { Function c = getFunctionAt(e); if (c != null) ghidra.app.cmd.function.CreateFunctionCmd.fixupFunctionBody(currentProgram, c, monitor); }
    println("shared ends that close their caller's frame, no longer functions: " + n + " " + sb);
  }
  void tailCalls() throws Exception {
    Listing l = currentProgram.getListing(); Map<Address, List<Instruction>> by = new TreeMap<>(); Set<Address> called = new HashSet<>(); int n = 0;
    for (Instruction i : l.getInstructions(true)) { String m = i.getMnemonicString().toLowerCase(); Address ft = i.getFallThrough(); Address[] fl = i.getFlows();
      if ((m.equals("jmp") || m.equals("bra") || m.equals("lbra")) && fl.length == 1) { if (getFunctionAt(fl[0]) != null) by.computeIfAbsent(fl[0], k -> new ArrayList<>()).add(i); }
      else if (i.getFlowType().isCall()) for (Address t : fl) if (!t.equals(ft)) called.add(t); }
    Set<Address> redo = new TreeSet<>();
    for (Address t : by.keySet()) { Set<Address> own = new TreeSet<>(); List<Instruction> js = new ArrayList<>();
      for (Instruction i : by.get(t)) { Function c = getFunctionContaining(i.getAddress()); if (c == null || c.getEntryPoint().equals(t)) continue; own.add(c.getEntryPoint()); if (i.getFlowOverride() == FlowOverride.NONE) js.add(i); }
      if (js.isEmpty() || own.size() < 2 && !called.contains(t)) continue;
      for (Instruction i : js) { i.setFlowOverride(FlowOverride.CALL_RETURN); redo.add(getFunctionContaining(i.getAddress()).getEntryPoint()); n++; } }
    for (Address e : redo) { Function c = getFunctionAt(e); if (c != null) ghidra.app.cmd.function.CreateFunctionCmd.fixupFunctionBody(currentProgram, c, monitor); }
    println("tail jumps made call-return: " + n + " in " + redo.size() + " functions");
  }
  int healSplits(boolean report) throws Exception {
    Listing l = currentProgram.getListing(); Set<Address> tails = listed("WPC_JMP_TAILS"), fixed = listed("WPC_FLOW_OVERRIDES"), rebuild = new TreeSet<>(); int n = 0;
    Map<Address, List<Instruction>> by = new TreeMap<>(); Set<Address> called = new HashSet<>();
    for (Instruction i : l.getInstructions(true)) { Address ft = i.getFallThrough();
      boolean ov = i.getFlowOverride() == FlowOverride.CALL_RETURN; String m = i.getMnemonicString().toLowerCase();
      if (m.equals("jmp") || m.equals("bra") || m.equals("lbra")) { Address[] fl = i.getFlows(); if (fl.length == 1 && !fixed.contains(i.getAddress()) && (ov || getFunctionAt(fl[0]) != null)) by.computeIfAbsent(fl[0], k -> new ArrayList<>()).add(i); }
      else if (i.getFlowType().isCall()) for (Address t : i.getFlows()) if (!t.equals(ft)) called.add(t); }
    for (Address t : by.keySet()) {
      if (tails.contains(t) || entries.contains(t) || called.contains(t) || !currentProgram.getMemory().getBlock(t).isInitialized()) continue;
      Function ft = getFunctionAt(t); if (ft != null && !ft.getName().matches("(orph_|gap_|call_|FUN_).*")) continue;   // a named or table entry is a real entry
      Set<Address> own = new TreeSet<>(); for (Instruction i : by.get(t)) { Function c = getFunctionContaining(i.getAddress()); if (c != null) own.add(c.getEntryPoint()); else own.add(i.getAddress()); }
      boolean other = false; for (ghidra.program.model.symbol.Reference r : getReferencesTo(t)) { if (r.getReferenceType().isCall() && !by.get(t).stream().anyMatch(i -> i.getAddress().equals(r.getFromAddress()))) other = true; if (r.getReferenceType().isData() && getInstructionAt(r.getFromAddress()) != null && r.getSource() != ghidra.program.model.symbol.SourceType.ANALYSIS) other = true; }
      if (report && (other || own.size() != 1)) { StringBuilder q = new StringBuilder(); for (ghidra.program.model.symbol.Reference r : getReferencesTo(t)) q.append(r.getReferenceType() + "<-" + r.getFromAddress() + " "); println("split kept " + t + " owners " + own + " refs " + q); }
      if (other || own.size() != 1) continue; Address e = own.iterator().next(); if (e.equals(t) || getFunctionAt(e) == null) continue;
      Function fe = getFunctionAt(e); if (fe.isThunk()) fe.setThunkedFunction(null);   // a stub `jmp t` is a thunk of t: Ghidra deletes it with t
      if (ft != null) removeFunction(ft); for (Instruction i : by.get(t)) i.setFlowOverride(FlowOverride.NONE); rebuild.add(e); healedTails.add(t); healedOf.put(t, e); n++; if (report) println("split healed " + e + " + " + t);
    }
    for (Address e : rebuild) { Function f = getFunctionAt(e); if (f != null) ghidra.app.cmd.function.CreateFunctionCmd.fixupFunctionBody(currentProgram, f, monitor); }
    for (Address t : healedOf.keySet()) if (getFunctionContaining(t) == null) println("heal lost " + t + " of " + healedOf.get(t) + " now in " + getFunctionAt(healedOf.get(t)));
    println("split functions healed: " + n); return n;
  }
  public void run() throws Exception {
    String[] args = getScriptArgs(); readEntries(args[0]);
    applyFlowOverrides();
    applyJmpTails();
    decodeJumpTargets();
    int callTotal = 0; for (int r = 0; r < 4; r++) { int c = fillCallTargets(); callTotal += c; if (c == 0) break; analyzeChanges(currentProgram); } println("call-target functions added: " + callTotal);
    for (int r = 0; r < 15; r++) { int d = decodeJumpTargets(); if (d > 0) { fillCallTargets(); analyzeChanges(currentProgram); } if (healSplits(false) == 0 && d == 0) break; }
    for (int r = 0; r < 4; r++) { int c = fillOrphanSites(false); if (c == 0) break; analyzeChanges(currentProgram); callTotal += fillCallTargets(); analyzeChanges(currentProgram); }
    println("call-target functions after the orphan pass: " + callTotal);
    for (int r = 0; r < 4 && returnsThroughY() > 0; r++) { analyzeChanges(currentProgram); decodeJumpTargets(); fillCallTargets(); analyzeChanges(currentProgram); }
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
    for (int r = 0; r < 15; r++) { int d = decodeJumpTargets(); if (d > 0) { fillCallTargets(); analyzeChanges(currentProgram); } if (healSplits(true) == 0 && d == 0) break; }
    adoptOrphans();
    reshareTails(); tailCalls(); dropFrameTails();
    applyFlowOverrides();   // again: code decoded by the tiers above
    dropBogusFunctions(); dropBroken(); dropInDataBanks();
    dropListedFunctions();
  }
}
