// Post-analysis: decompile every function to one C file (`// ==== <bank>:<addr> <name>` headers; a function that fails
// is exported as disassembly), write <out>.functions.csv and the coverage report <out>.coverage.csv.
// Coverage: for every non-empty ROM block, the byte ranges (not 0xff) that no function and no defined data covers = places
// Ghidra's analysis has not seen as code or data (candidates for missed code, or tables). Args: OUT_C [ROM_FILE]
import ghidra.app.script.GhidraScript;
import ghidra.program.model.symbol.SourceType;
import ghidra.program.model.data.Undefined2DataType;
import ghidra.program.model.data.ByteDataType;
import ghidra.program.model.listing.VariableStorage;
import java.util.*;
import ghidra.program.model.symbol.FlowType;
import ghidra.program.model.lang.Register;
import ghidra.app.decompiler.*;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.*;
import java.io.*;

public class WpcExport extends GhidraScript {
  // Flag-returning functions (MM 1.09c 3f:c90f, 3f:ca68): the result is the carry (or Z) flag, e.g. `andcc #$fe` = accept / `orcc #1` = refuse, the caller does `bcc`. Ghidra's 6809 calling convention returns A / B / D
  // only, so the decompiler drops every flag computation as dead code and the C of the function is empty. A function is flag-returning when (1) a caller tests a condition flag right after the call, or
  // (2) it ends in a call / jump to a flag-returning function (the flags pass through: puls ...pc without CC does not restore them). Their return storage is declared as the registers CC + D
  // (WPC_NO_FLAG_RETURN=1 turns this off). The return is the struct {cc, d} (CC and D = A:B) so the ordinary A / B / D result is kept.
  static final Set<String> COND = new HashSet<>(Arrays.asList("BCC","BCS","BEQ","BNE","BMI","BPL","BHI","BLS","BGE","BLT","BGT","BLE","BVC","BVS","BHS","BLO",
      "LBCC","LBCS","LBEQ","LBNE","LBMI","LBPL","LBHI","LBLS","LBGE","LBLT","LBGT","LBLE","LBVC","LBVS","LBHS","LBLO"));
  boolean isReturn(Instruction i) {
    if (i == null) return false; String m = i.getMnemonicString().toUpperCase();
    if (m.equals("RTS")) return true;
    if (m.equals("PULS") || m.equals("PULU")) { String t = " " + i.toString().toUpperCase() + " "; return t.contains(" PC ") && !t.contains(" CC "); }
    return false;
  }
  // instructions that leave the carry flag alone (6809): moves, loads, stores, tests, lea, push / pull without CC, nop
  static final Set<String> KEEPS_C = new HashSet<>(Arrays.asList("EXG","TFR","LEAS","LEAU","LEAX","LEAY","PSHS","PSHU","PULS","PULU","LDA","LDB","LDD","LDX","LDY","LDU","LDS",
      "STA","STB","STD","STX","STY","STU","STS","TST","TSTA","TSTB","NOP"));
  // the call at i is followed, through carry-neutral instructions only, by a return: the flags of the callee are the flags of the function
  boolean flagsReachReturn(Instruction i) {
    Listing l = currentProgram.getListing(); Address fa = i.getFallThrough(); int guard = 0;
    while (fa != null && guard++ < 8) {
      Instruction nx = l.getInstructionAt(fa); if (nx == null) return false;
      if (isReturn(nx)) return true;
      String m = nx.getMnemonicString().toUpperCase(), t = " " + nx.toString().toUpperCase() + " ";
      if (!KEEPS_C.contains(m) || ((m.equals("EXG") || m.equals("TFR") || m.equals("PULS") || m.equals("PULU")) && t.contains(" CC "))) return false;
      if (m.equals("EXG") || m.equals("TFR")) { if (t.contains("CC")) return false; }
      fa = nx.getFallThrough();
    }
    return false;
  }
  Map<Address, String> findFlagReturners() {
    Listing l = currentProgram.getListing(); Map<Address, String> fr = new TreeMap<>();
    for (Instruction i : l.getInstructions(true)) {
      if (!i.getFlowType().isCall()) continue; Address ft = i.getFallThrough(); if (ft == null) continue;
      Instruction nx = l.getInstructionAt(ft); if (nx == null || !COND.contains(nx.getMnemonicString().toUpperCase())) continue;
      for (Address t : i.getFlows()) if (l.getFunctionAt(t) != null) fr.putIfAbsent(t, "caller " + i.getAddress() + " tests " + nx.getMnemonicString() + " after the call");
    }
    boolean grew = true;
    while (grew) { grew = false;
      for (Function f : l.getFunctions(true)) {
        if (fr.containsKey(f.getEntryPoint())) continue;
        for (Instruction i : l.getInstructions(f.getBody(), true)) {
          FlowType ft = i.getFlowType(); Address tgt = null; String why = null;
          if (ft.isCall()) { if (flagsReachReturn(i)) for (Address t : i.getFlows()) if (fr.containsKey(t)) { tgt = t; why = "ends in the call of " + t + " (its flags are the result)"; } }
          else if (ft.isJump() && !ft.isConditional() && !ft.isComputed()) for (Address t : i.getFlows()) if (fr.containsKey(t) && !f.getBody().contains(t)) { tgt = t; why = "tail jump to " + t; }
          if (tgt != null) { fr.put(f.getEntryPoint(), why); grew = true; break; }
        }
      }
      // downwards: a flag-returning function whose flags come from the call / jump it ends with: that callee's flags are the result too (MM 1.09c 3f:ca68 -> 3f:98d9)
      for (Address fe : new ArrayList<>(fr.keySet())) { Function f = l.getFunctionAt(fe); if (f == null) continue;
        for (Instruction i : l.getInstructions(f.getBody(), true)) {
          FlowType ft = i.getFlowType();
          if (ft.isCall()) { if (flagsReachReturn(i)) for (Address t : i.getFlows()) if (!fr.containsKey(t) && l.getFunctionAt(t) != null) { fr.put(t, "the flags of " + f.getEntryPoint() + " come from its last call"); grew = true; } }
          else if (ft.isJump() && !ft.isConditional() && !ft.isComputed()) for (Address t : i.getFlows()) if (!fr.containsKey(t) && !f.getBody().contains(t) && l.getFunctionAt(t) != null) { fr.put(t, "tail jump from " + f.getEntryPoint()); grew = true; }
        }
      }
    }
    return fr;
  }
  public void run() throws Exception {
    String out = getScriptArgs()[0]; Listing l = currentProgram.getListing();
    DecompInterface di = new DecompInterface(); DecompileOptions o = new DecompileOptions(); o.setPRECommentIncluded(true); o.setEOLCommentIncluded(true); di.setOptions(o); di.toggleCCode(true); di.toggleSyntaxTree(false); di.openProgram(currentProgram);
    int n = 0, bad = 0, flagf = 0; Map<Address, String> flagRet = new TreeMap<>();
    if (!"1".equals(System.getenv("WPC_NO_FLAG_RETURN"))) {
      flagRet = findFlagReturners();
      for (Address a : flagRet.keySet()) { Function f = l.getFunctionAt(a); if (f == null) continue;
        try { f.setCallingConvention("__flagret"); flagf++; } catch (Exception e) { println("flag return failed " + a + ": " + e); } }
      println("flag-returning functions: " + flagf);
    }
    try (PrintWriter w = new PrintWriter(new FileWriter(out)); PrintWriter fc = new PrintWriter(new FileWriter(out + ".functions.csv"))) {
      fc.println("entry,name,bytes,decompiled");
      for (Function f : l.getFunctions(true)) {
        DecompileResults r = di.decompileFunction(f, 60, monitor); boolean ok = r != null && r.decompileCompleted();
        // Retry for "Overlapping input varnodes": declare the whole registers D, X, Y, U as parameters, so a read of A / B / D before any write is a piece of one declared input instead of two overlapping inputs
        String retried = "";
        if (!ok && r != null && String.valueOf(r.getErrorMessage()).contains("Overlapping input varnodes")) {
          try {
            f.setCustomVariableStorage(true);
            java.util.List<Variable> ps = new java.util.ArrayList<>();
            for (String rn : new String[] {"D", "X", "Y", "U"}) { Register rg = currentProgram.getRegister(rn); if (rg != null) ps.add(new ParameterImpl("in_" + rn, new Undefined2DataType(), rg, currentProgram)); }
            f.replaceParameters(ps, Function.FunctionUpdateType.CUSTOM_STORAGE, true, SourceType.USER_DEFINED);
            DecompileResults r2 = di.decompileFunction(f, 60, monitor);
            if (r2 != null && r2.decompileCompleted()) { r = r2; ok = true; retried = "/* retry: parameters D, X, Y, U declared (WpcExport, overlapping-input fix) */\n"; }
          } catch (Exception e) { println("retry failed " + f.getEntryPoint() + ": " + e); }
        }
        w.println("// ==== " + f.getEntryPoint() + " " + f.getName());
        if (flagRet.containsKey(f.getEntryPoint())) w.println("/* __flagret: the result is in the CC flags (carry / zero), with A when it is also written; " + flagRet.get(f.getEntryPoint()) + " (WpcExport, flag-return fix) */");
        if (ok) { w.print(retried); w.println(r.getDecompiledFunction().getC()); } else {
          w.println("/* decompile failed: " + (r == null ? "null" : String.valueOf(r.getErrorMessage()).replace("*/", "* /").replace("\n", " ")) + " (disassembly fallback below) */");
          for (Instruction ins : l.getInstructions(f.getBody(), true)) w.println("// " + ins.getAddress() + "  " + ins.toString());
          w.println(); bad++; }
        fc.println(f.getEntryPoint() + "," + f.getName() + "," + f.getBody().getNumAddresses() + "," + ok); n++;
      }
    }
    int gaps = 0; long gapBytes = 0, romBytes = 0;
    try (PrintWriter cv = new PrintWriter(new FileWriter(out + ".coverage.csv"))) {
      cv.println("block,start,end,bytes,kind");
      for (MemoryBlock b : currentProgram.getMemory().getBlocks()) {
        if (!b.isInitialized() || b.getName().equals("RAM")) continue;
        byte[] buf = new byte[(int) b.getSize()]; b.getBytes(b.getStart(), buf); long start = -1;
        for (int i = 0; i <= buf.length; i++) {
          boolean unc = false;
          if (i < buf.length && (buf[i] & 0xff) != 0xff) { romBytes++; Address ad = b.getStart().add(i); unc = l.getFunctionContaining(ad) == null && l.getInstructionContaining(ad) == null && l.getDefinedDataContaining(ad) == null; }
          if (unc) { if (start < 0) start = i; } else if (start >= 0) {
            int len = (int) (i - start); Address s = b.getStart().add(start);
            // kind: "code?" when the gap starts with a decodable instruction run of >= 4, else "data?"
            cv.println(b.getName() + "," + s + "," + b.getStart().add(i - 1) + "," + len + "," + (len >= 4 ? "gap" : "pad"));
            if (len >= 4) { gaps++; gapBytes += len; } start = -1; }
        }
      }
    }
    println("decompiled " + n + ", failed " + bad + ", flag-returning " + flagf + "; coverage gaps >= 4 bytes: " + gaps + " (" + gapBytes + " of " + romBytes + " non-FF ROM bytes)");
  }
}
