// Pre-script for banked 6809 pinball ROMs (Williams WPC, Stern Whitestar). Args: ROM_FILE [INLINE_CSV [LABELS_CSV [SEEDS_CSV]]]
// INLINE_CSV is written by wpc_analyze.py: target,inline_bytes|jumpN,calls,source,ptr_offset (ptr_offset = offset of an inline far pointer addr16+bank: far call, task create ...).
// SEEDS_CSV rows whose 3rd column starts with "table" are applied by WpcSeeds.java after the analysis (only in territory nothing else decoded).
// Map (PinMAME wpc.c): RAM 0x0000-0x2fff, DMD windows 0x3800-0x3bff, RAM 0x3c00-0x3faf, WPC ASIC 0x3fb0-0x3fff,
// banked ROM 0x4000-0x7fff (bank register 0x3ffc; bank B = file (B-0x20)*0x4000 for a 512 KB ROM), fixed 0x8000-0xffff = last 32 KB.
// Far call: JSR $88F5 ; .dw target ; .db bank. INLINE_CSV: lines `target_hex,n` = routines in the fixed area that take n inline bytes.
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.*;
import ghidra.program.model.symbol.*;
import java.io.*;
import java.nio.file.*;
import java.util.*;

public class WpcSetup extends GhidraScript {
  Memory mem; AddressSpace sp; byte[] rom; Map<Integer, Address> bankBase = new TreeMap<>(); Map<Integer, Integer> inl = new HashMap<>(); Map<Integer, Integer> ptrOff = new HashMap<>(); Map<Integer, String> wname = new HashMap<>(); Set<Integer> noret = new HashSet<>();
  Address a(int v) { return sp.getAddress(v); }
  int fileOff(int bank) { return rom.length - 0x10000 - (0x40 - bank) * 0x4000 + 0x8000; }
  public void run() throws Exception {
    // that analyzer marks routines that return as no-return (the OS error logger 3f:8346, the far-call wrapper 3f:8a05 when WPC_FAR_THUNK is not set) and overrides the flow of each of their calls: the code after the call is lost (MM 1.09c: 717 routines cut)
    for (String k : new String[]{"Non-Returning Functions - Discovered", "Non-Returning Functions - Known"}) { try { setAnalysisOption(currentProgram, k, "false"); println("analyzer off: " + k); } catch (Exception ex) { println("analyzer option not set: " + k + " " + ex); } }

    String[] args = getScriptArgs();
    rom = Files.readAllBytes(Paths.get(args[0]));
    mem = currentProgram.getMemory(); sp = currentProgram.getAddressFactory().getDefaultAddressSpace();
    for (MemoryBlock b : mem.getBlocks()) mem.removeBlock(b, monitor);
    // WPC_FAR_THUNK=<hex far wrapper address, e.g. 8a05>: each distinct far-call target gets a one-byte `rts` thunk function in 0x3400-0x3bff (DMD windows, never used as code),
    // thunked to the real banked function, and every `jsr <wrapper> hi lo bank` is rewritten (in the analysis image only) to `jsr <thunk>`: the decompiler then uses the target's own prototype (register outputs).
    String farEnv = System.getenv("WPC_FAR_THUNK"); int farAddr = (farEnv == null || farEnv.isEmpty()) ? -1 : Integer.parseInt(farEnv, 16);
    if (farAddr < 0) { MemoryBlock ram = mem.createUninitializedBlock("RAM", a(0x0000), 0x3fb0, false); ram.setWrite(true); ram.setExecute(false); }
    else {
      MemoryBlock r1 = mem.createUninitializedBlock("RAM", a(0x0000), 0x3400, false); r1.setWrite(true); r1.setExecute(false);
      byte[] rt = new byte[0x800]; Arrays.fill(rt, (byte) 0x39);
      MemoryBlock th = mem.createInitializedBlock("THUNK", a(0x3400), new ByteArrayInputStream(rt), 0x800, monitor, false); th.setExecute(true);
      MemoryBlock r2 = mem.createUninitializedBlock("RAM2", a(0x3c00), 0x3b0, false); r2.setWrite(true); r2.setExecute(false);
    }
    MemoryBlock io = mem.createUninitializedBlock("WPC_IO", a(0x3fb0), 0x50, false); io.setWrite(true); io.setVolatile(true);
    mem.createInitializedBlock("FIXED", a(0x8000), new ByteArrayInputStream(rom, rom.length - 0x8000, 0x8000), 0x8000, monitor, false);
    int firstBank = 0x40 - rom.length / 0x4000;
    for (int bk = firstBank; bk < 0x3e; bk++) {
      int o = (bk - firstBank) * 0x4000; boolean empty = true;
      for (int i = 0; i < 0x4000 && empty; i++) if ((rom[o + i] & 0xff) != 0xff && !(i == 0)) empty = false;
      if (empty) continue;
      MemoryBlock b = mem.createInitializedBlock(String.format("BANK%02X", bk), a(0x4000), new ByteArrayInputStream(rom, o, 0x4000), 0x4000, monitor, true);
      b.setWrite(false); bankBase.put(bk, b.getStart());
    }
    Map<String, Integer> inlBank = new HashMap<>();
    if (args.length > 1 && !args[1].equals("-")) for (String line : Files.readAllLines(Paths.get(args[1]))) {
      String[] p = line.split(","); if (p.length < 2 || p[0].startsWith("target")) continue;
      String v = p[1].trim();
      if (p[0].contains(":")) { // bank-local wrapper "bb:aaaa" (hex): only a jsr inside that bank block counts
        String[] q = p[0].trim().split(":"); inlBank.put(q[0].toUpperCase().replaceFirst("^0+(?=.)", "").toUpperCase() + ":" + Integer.parseInt(q[1], 16), Integer.parseInt(v)); continue; }
      int tg = Integer.parseInt(p[0].trim(), 16);
      if (p.length > 5 && !p[5].trim().isEmpty()) wname.put(tg, p[5].trim());
      if (p.length > 4 && !p[4].trim().isEmpty() && !p[4].trim().equals("-")) ptrOff.put(tg, Integer.parseInt(p[4].trim()));
      if (v.startsWith("jump")) { noret.add(tg); inl.put(tg, Integer.parseInt(v.substring(4))); } // far jump: n inline bytes, never returns
      else inl.put(tg, v.equals("var") ? -1 : Integer.parseInt(v));
    }
    Listing l = currentProgram.getListing();
    for (Map.Entry<Integer, String> e : wname.entrySet()) createLabel(a(e.getKey()), e.getValue(), true);
    // inline-argument call sites (far call and others) in every ROM block. Three passes, before any other
    // disassembly: (1) find the sites, (2) mark every site's inline bytes as data, (3) disassemble each site with
    // its fall-through moved past the data. Marking all the data first matters: disassembling one site flows into
    // the next ones, and a site whose argument bytes were already decoded as code could not be fixed any more
    // (the old one-pass loop lost most sites of a handler after the first; T2 2026-11-21).
    int sites = 0; Set<String> targets = new TreeSet<>(); List<Address> siteAt = new ArrayList<>(); List<Integer> siteN = new ArrayList<>(); List<Integer> siteT = new ArrayList<>();
    for (MemoryBlock b : mem.getBlocks()) {
      if (!b.isInitialized()) continue;
      byte[] buf = new byte[(int) b.getSize()]; b.getBytes(b.getStart(), buf);
      for (int o = 0; o + 6 <= buf.length; o++) {
        if ((buf[o] & 0xff) != 0xbd) continue;
        int t = ((buf[o + 1] & 0xff) << 8) | (buf[o + 2] & 0xff); Integer n = inl.get(t);
        if (n == null && t < 0x8000 && b.getName().startsWith("BANK")) n = inlBank.get(Integer.toHexString(Integer.parseInt(b.getName().substring(4), 16)).toUpperCase() + ":" + t);
        if (n == null) continue;
        Integer po = ptrOff.get(t);
        if (po != null && o + 3 + po + 3 <= buf.length) {
          int ta = ((buf[o + 3 + po] & 0xff) << 8) | (buf[o + 4 + po] & 0xff); int tb = buf[o + 5 + po] & 0xff;
          if (ta >= 0x4000 && (ta >= 0x8000 || bankBase.containsKey(tb))) targets.add((ta >= 0x8000 ? 0x3f : tb) + ":" + ta);
        }
        siteAt.add(b.getStart().add(o)); siteN.add(n); siteT.add(t);
      }
    }
    Map<String, Integer> thunkIdx = new LinkedHashMap<>(); int thunkSites = 0;
    // The call through a table entry of the fixed bank (3f:871d on MM, AFM and Monster Bash: two inline bytes = address of an entry `hi lo bank`) is found by its first bytes and resolved the same way: its target's
    // own arguments show in the C instead of a generic wrapper's (Monster Bash 3a:581a: the computed D was lost). The far jump (`jump3` in inline.csv) too.
    int tabAddr = -1; { byte[] sg = { 0x32, 0x7f, 0x34, 0x57, (byte) 0xee, 0x68, 0x37, 0x10, (byte) 0xef, 0x68, (byte) 0xec, (byte) 0x84, (byte) 0xdd, 0x12, (byte) 0xa6, 0x02 };
      for (int q = rom.length - 0x8000; q + sg.length <= rom.length && tabAddr < 0; q++) { int z = 0; while (z < sg.length && rom[q + z] == sg[z]) z++; if (z == sg.length) tabAddr = q - rom.length + 0x10000; } }
    if (tabAddr >= 0) println("call through a table entry of the fixed bank: " + Integer.toHexString(tabAddr));
    if (farAddr >= 0) for (int i = 0; i < siteAt.size(); i++) {
      boolean tab = siteT.get(i) == tabAddr, fj = noret.contains(siteT.get(i)) && siteN.get(i) == 3; if (siteT.get(i) != farAddr && !tab && !fj) continue; Address site = siteAt.get(i);
      try {
        if (tab) { int e = ((getByte(site.add(3)) & 0xff) << 8) | (getByte(site.add(4)) & 0xff); if (e < 0x8000 || e > 0xfffc) continue; int q = rom.length - 0x10000 + e, ea = ((rom[q] & 0xff) << 8) | (rom[q + 1] & 0xff), eb = rom[q + 2] & 0xff;
          if (ea < 0x4000 || (ea < 0x8000 && !bankBase.containsKey(eb))) continue; String key = (ea >= 0x8000 ? 0x3f : eb) + ":" + ea; Integer ix = thunkIdx.get(key);
          if (ix == null) { if (thunkIdx.size() >= 0x800) continue; ix = thunkIdx.size(); thunkIdx.put(key, ix); }
          int th = 0x3400 + ix; mem.setByte(site.add(1), (byte) (th >> 8)); mem.setByte(site.add(2), (byte) (th & 0xff)); thunkSites++; continue; }
        int ta = ((getByte(site.add(3)) & 0xff) << 8) | (getByte(site.add(4)) & 0xff); int tb = getByte(site.add(5)) & 0xff;
        if (ta < 0x4000 || (ta < 0x8000 && !bankBase.containsKey(tb))) continue;
        String key = (ta >= 0x8000 ? 0x3f : tb) + ":" + ta; Integer ix = thunkIdx.get(key);
        if (ix == null) { if (thunkIdx.size() >= 0x800) continue; ix = thunkIdx.size(); thunkIdx.put(key, ix); }
        int th = 0x3400 + ix; mem.setByte(site.add(1), (byte) (th >> 8)); mem.setByte(site.add(2), (byte) (th & 0xff)); thunkSites++;
      } catch (Exception e) { println("thunk rewrite failed " + site + ": " + e); }
    }
    for (int i = 0; i < siteAt.size(); i++) {
      Address site = siteAt.get(i); int n = siteN.get(i); if (n <= 0) continue;
      try {
        l.clearCodeUnits(site.add(3), site.add(2 + n), false);
        if (false) {
        } else for (int k = 0; k < n; k++) l.createData(site.add(3 + k), ByteDataType.dataType);
      } catch (Exception e) { }
    }
    for (int i = 0; i < siteAt.size(); i++) {
      Address site = siteAt.get(i); int n = siteN.get(i);
      try {
        if (n < 0 || noret.contains(siteT.get(i))) { // script interpreter / far jump: bytecode follows, native flow does not resume here
          disassemble(site); Instruction si = getInstructionAt(site); if (si != null) si.setFlowOverride(ghidra.program.model.listing.FlowOverride.CALL_RETURN);
          setEOLComment(site, "script_call: bytecode follows");
          { StringBuilder fb = new StringBuilder("jump_args"); for (int k = 0; k < 3; k++) fb.append(String.format(" %02x", getByte(site.add(3 + k)) & 0xff)); setPreComment(site, fb.toString() + " (far jump: hi lo bank; a script: first bytes)"); }   // the decompile keeps the bytes that follow (AFM 35:5243: far jump to 3d:6e60 was shown as a bare far_jump())
          sites++; continue;
        }
        disassemble(site);
        Instruction ins = getInstructionAt(site); if (ins == null) { println("inline site not code " + site); continue; }
        ins.setFallThrough(site.add(3 + n));
        StringBuilder sb = new StringBuilder("args"); for (int k = 0; k < n; k++) sb.append(String.format(" %02x", getByte(site.add(3 + k)) & 0xff));
        setPreComment(site, sb.toString()); // shown by the decompiler above the call, so the C keeps the inline arguments
        disassemble(site.add(3 + n)); sites++;
      } catch (Exception e) { println("inline site failed " + site + ": " + e); }
    }
    try { java.io.PrintWriter sw = new java.io.PrintWriter(Paths.get(args[1]).getParent().resolve("inline_sites.csv").toFile()); sw.println("site,n,target"); for (int i = 0; i < siteAt.size(); i++) sw.println(siteAt.get(i) + "," + siteN.get(i) + "," + Integer.toHexString(siteT.get(i))); sw.close(); } catch (Exception e) { println("inline_sites.csv failed " + e); }
    { int lost = 0; for (int i = 0; i < siteAt.size(); i++) { if (siteN.get(i) <= 0) continue; String pc = currentProgram.getListing().getComment(CodeUnit.PRE_COMMENT, siteAt.get(i)); if (pc == null || !pc.startsWith("args")) { lost++; println("site without args comment: " + siteAt.get(i) + " target " + Integer.toHexString(siteT.get(i)) + " n " + siteN.get(i) + " instr " + (currentProgram.getListing().getInstructionAt(siteAt.get(i)) != null)); } } println("sites without args comment after the loop: " + lost); }
    String[] vn = {"vec_reserved", "vec_swi3", "vec_swi2", "vec_firq", "vec_irq", "vec_swi", "vec_nmi", "vec_reset"};
    int vo = rom.length - 0x10;
    for (int i = 0; i < 8; i++) {
      Address va = a(0xfff0 + 2 * i); l.createData(va, PointerDataType.dataType); createLabel(va, vn[i], true);
      int t = ((rom[vo + 2 * i] & 0xff) << 8) | (rom[vo + 2 * i + 1] & 0xff);
      if (i >= 3) { disassemble(a(t)); createFunction(a(t), vn[i].replace("vec_", "") + "_handler"); }
    }
    for (String t : targets) {
      String[] p = t.split(":"); int bank = Integer.parseInt(p[0]); int ta = Integer.parseInt(p[1]);
      Address tgt = ta >= 0x8000 ? a(ta) : bankBase.get(bank).getNewAddress(ta);
      if (getFunctionAt(tgt) != null) continue;
      disassemble(tgt); createFunction(tgt, ta >= 0x8000 ? null : String.format("b%02x_%04x", bank, ta));
    }
    for (Map.Entry<String, Integer> e : thunkIdx.entrySet()) {
      String[] p = e.getKey().split(":"); int bank = Integer.parseInt(p[0]); int ta = Integer.parseInt(p[1]);
      try {
        Address tgt = ta >= 0x8000 ? a(ta) : bankBase.get(bank).getNewAddress(ta);
        Function tf = getFunctionAt(tgt);
        if (tf == null) { disassemble(tgt); tf = createFunction(tgt, ta >= 0x8000 ? null : String.format("b%02x_%04x", bank, ta)); }
        Address ta2 = a(0x3400 + e.getValue()); disassemble(ta2);
        Function f = createFunction(ta2, String.format("far_%02x_%04x", bank, ta));
        if (f != null && tf != null) f.setThunkedFunction(tf);
      } catch (Exception ex) { println("thunk function failed " + e.getKey() + ": " + ex); }
    }
    if (thunkIdx.size() >= 0x800) println("FAR THUNKS FULL: some far calls stay generic"); println("far thunks " + thunkIdx.size() + ", sites rewritten " + thunkSites);
    // labels: space(fix|ram|io|<bank hex>),hex address,name[,comment]
    if (args.length > 2 && !args[2].equals("-")) for (String line : Files.readAllLines(Paths.get(args[2]))) {
      String[] p = line.split(",", 4); if (p.length < 3 || p[0].equals("space")) continue;
      try {
        int v = Integer.parseInt(p[1].trim(), 16);
        Address ad = (p[0].equals("fix") || p[0].equals("ram") || p[0].equals("io")) ? a(v) : bankBase.get(Integer.parseInt(p[0], 16)).getNewAddress(v);
        createLabel(ad, p[2].trim(), true);
        if (!p[0].equals("ram") && !p[0].equals("io")) { if (getFunctionAt(ad) == null) { disassemble(ad); createFunction(ad, p[2].trim()); } else getFunctionAt(ad).setName(p[2].trim(), SourceType.USER_DEFINED); }
        if (p.length > 3) setEOLComment(ad, p[3].replace("\"", ""));
      } catch (Exception e) { println("label skip " + line + " " + e); }
    }
    // seeds: bank(hex|fix),hex address  (e.g. from emulator coverage: first executed address after a jump)
    if (args.length > 3) { int seeded = 0;
      int rejectedSeeds = 0;
      for (String line : Files.readAllLines(Paths.get(args[3]))) {
        String[] p = line.split(","); if (p.length < 2) continue;
        if (p[0].trim().equalsIgnoreCase("3f")) p[0] = "fix";     // the fixed bank written as its bank number (AFM seeds 3f,xxxx were silently dropped before)
        if (p[0].equals("cov") && p.length == 3) { try { int v = Integer.parseInt(p[2], 16);
            Address ad = p[1].equals("fix") ? a(v) : bankBase.get(Integer.parseInt(p[1], 16)).getNewAddress(v);
            if (getInstructionAt(ad) == null && getDataAt(ad) == null) { if (disassemble(ad)) seeded++; } } catch (Exception e) { } continue; }
        if (p[0].equals("inline")) continue;
        if (p.length > 2 && p[2].startsWith("table")) continue;   // tier 2: WpcSeeds.java, after the analysis
        try { int v = Integer.parseInt(p[1].trim(), 16);
          Address ad = p[0].equals("fix") ? a(v) : bankBase.get(Integer.parseInt(p[0], 16)).getNewAddress(v);
          if (getFunctionAt(ad) != null) continue; disassemble(ad); if (createFunction(ad, (p.length > 2 && p[2].startsWith("jsr")) ? "jsr_" + ad.toString().replace("BANK", "b").replace("::", "_").toLowerCase() : null) != null) seeded++;
        } catch (Exception e) { rejectedSeeds++; println("seed rejected: " + line + " (" + e + ")"); } }
      if (rejectedSeeds > 0) println("seeds rejected: " + rejectedSeeds);
      println("seeded " + seeded); }
    println("inline sites " + sites + ", far-call targets " + targets.size() + ", banks " + bankBase.keySet());
  }
}
