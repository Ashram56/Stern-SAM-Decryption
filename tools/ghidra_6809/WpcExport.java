// Post-analysis: decompile every function to one C file (`// ==== <bank>:<addr> <name>` headers; a function that fails
// is exported as disassembly), write <out>.functions.csv and the coverage report <out>.coverage.csv.
// Coverage: for every non-empty ROM block, the byte ranges (not 0xff) that no function and no defined data covers = places
// Ghidra's analysis has not seen as code or data (candidates for missed code, or tables). Args: OUT_C [ROM_FILE]
import ghidra.app.script.GhidraScript;
import ghidra.program.model.symbol.SourceType;
import ghidra.program.model.data.*;
import ghidra.program.model.pcode.Varnode;
import ghidra.program.model.lang.Register;
import ghidra.app.decompiler.*;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.*;
import java.io.*;
import java.nio.file.*;

public class WpcExport extends GhidraScript {
  String rg(Function f) { StringBuilder b = new StringBuilder(); for (AddressRange r : f.getBody()) b.append(b.length() > 0 ? " " : "").append(r.getMinAddress()).append("-").append(r.getMaxAddress()); return b.toString(); }
  /** parameters of c as variables; half = null: as they are, "": without D, "A" / "B": D replaced by that half. */
  /** Conditional branches of the routine with no branch left in the decompiled p-code: the decompiler took their condition for a constant, with or without a "Removing unreachable block" warning. */
  java.util.List<Address> folded(DecompileResults r, Function f) { java.util.Set<Address> have = new java.util.HashSet<>(); java.util.List<Address> l = new java.util.ArrayList<>(); if (r == null || r.getHighFunction() == null) return l;
    java.util.Iterator<ghidra.program.model.pcode.PcodeOpAST> it = r.getHighFunction().getPcodeOps(); while (it.hasNext()) { ghidra.program.model.pcode.PcodeOp o = it.next(); if (o.getOpcode() == ghidra.program.model.pcode.PcodeOp.CBRANCH) have.add(o.getSeqnum().getTarget()); }
    for (Instruction i : currentProgram.getListing().getInstructions(f.getBody(), true)) if (i.getFlowType().isConditional() && i.getFlowType().isJump() && i.getFallThrough() != null && i.getFlows().length == 1 && !i.getFlows()[0].equals(i.getFallThrough()) && !have.contains(i.getAddress())) l.add(i.getAddress());
    return l; }
  int lost(DecompileResults r, Function f) { return r.getDecompiledFunction().getC().split("Removing unreachable").length - 1 + folded(r, f).size(); }
  java.util.List<Variable> pv(Function c, String half) throws Exception { java.util.List<Variable> l = new java.util.ArrayList<>();
    for (Parameter q : c.getParameters()) { Register g = q.getRegister(); boolean d = g != null && g.getName().equals("D"); if (d && half != null) { if (!half.isEmpty()) l.add(new ParameterImpl("in_" + half, ByteDataType.dataType, currentProgram.getRegister(half), currentProgram)); continue; } l.add(new ParameterImpl(q.getName(), q.getDataType(), q.getVariableStorage(), currentProgram)); }
    return l; }
  boolean stub(Function f) { if (f == null || System.getenv("WPC_FAR_THUNK") == null) return false; long o = f.getEntryPoint().getOffset(); return o >= 0x3400 && o < 0x3c00; }
  public void run() throws Exception {
    String out = getScriptArgs()[0]; Listing l = currentProgram.getListing();
    // the inline-argument sites set by WpcSetup are lost where WpcSeeds re-creates a function (the listing is cleared and the call is decoded again with the default fall-through): apply them again from analysis/inline_sites.csv
    try {
      java.nio.file.Path sp = java.nio.file.Paths.get(getScriptArgs()[0]).toAbsolutePath().getParent().resolve("analysis").resolve("inline_sites.csv");
      if (java.nio.file.Files.exists(sp)) { int fixed = 0, bad = 0; boolean first = true; Listing ll = currentProgram.getListing();
        for (String ln : java.nio.file.Files.readAllLines(sp)) { if (first) { first = false; continue; } String[] q = ln.split(","); if (q.length < 3) continue; int n = Integer.parseInt(q[1]); if (n <= 0) continue;
          try { Address st = currentProgram.getAddressFactory().getAddress(q[0]); Instruction in = ll.getInstructionAt(st); if (in == null) continue; String pc = ll.getComment(CodeUnit.PRE_COMMENT, st);
            if (pc != null && pc.startsWith("jump_args")) continue; if (pc != null && pc.startsWith("args") && in.getFallThrough() != null && in.getFallThrough().equals(st.add(3 + n))) continue;
            StringBuilder sb = new StringBuilder("args"); for (int k = 0; k < n; k++) sb.append(String.format(" %02x", currentProgram.getMemory().getByte(st.add(3 + k)) & 0xff));
            ll.clearCodeUnits(st.add(3), st.add(2 + n), false); in = ll.getInstructionAt(st); if (in == null) continue; in.setFallThrough(st.add(3 + n)); ll.setComment(st, CodeUnit.PRE_COMMENT, sb.toString()); fixed++; } catch (Exception ex) { bad++; } }
        println("inline sites re-applied before the export: " + fixed + ", failed " + bad); }
    } catch (Exception ex) { println("inline site re-apply failed: " + ex); }
    // the "Non-Returning Functions - Discovered" analyzer marks routines that do return (3f:8346: `swi` then `puls pc`, and thunks to small routines), and the decompiler then drops everything after each call: no WPC routine is declared
    // no-return, the real ends of task are jumps handled by WPC_JMP_TAILS. Clear the mark and rebuild the body of the callers (found on AFM by the decoding thread of that game, same on MB: 85 cut calls)
    { int cl = 0, ov = 0; java.util.Set<Function> callers = new java.util.HashSet<>();
      // a ROM routine that is only a far jump (Monster Bash 28:47d3, the START button) is made a thunk of the stub by Ghidra, and took its name: it must stay a routine of its own
      if (System.getenv("WPC_FAR_THUNK") != null) for (Function f : l.getFunctions(true)) if (f.isThunk() && !stub(f) && stub(f.getThunkedFunction(false))) { f.setThunkedFunction(null); println("far jump alone kept as a routine: " + f.getEntryPoint()); }
      for (Function f : l.getFunctions(true)) if (f.hasNoReturn()) { f.setNoReturn(false); cl++; callers.addAll(f.getCallingFunctions(monitor)); println("no-return cleared: " + f.getEntryPoint()); }
      for (Instruction ci : l.getInstructions(true)) { if (ci.getFlowOverride() != FlowOverride.CALL_RETURN || !ci.getMnemonicString().toLowerCase().matches("l?[jb]sr")) continue; String pc = l.getComment(CodeUnit.PRE_COMMENT, ci.getAddress()); if (pc != null && pc.startsWith("jump_args")) continue;
        ci.setFlowOverride(FlowOverride.NONE); ov++; Function c = getFunctionContaining(ci.getAddress()); if (c != null) callers.add(c); }   // the analyzer also turns each call of a marked function into a call-return
      for (Function c : callers) { try { ghidra.app.cmd.function.CreateFunctionCmd.fixupFunctionBody(currentProgram, c, monitor); } catch (Exception ex) { println("body not rebuilt: " + c.getEntryPoint() + " " + ex); } }
      println("no-return marks cleared: " + cl + ", calls given back their fall-through: " + ov + ", callers rebuilt: " + callers.size()); }
    DecompInterface di = new DecompInterface(); DecompileOptions o = new DecompileOptions(); o.setPRECommentIncluded(true); o.setEOLCommentIncluded(true); di.setOptions(o); di.toggleCCode(true); di.toggleSyntaxTree(true); di.openProgram(currentProgram);
    int n = 0, bad = 0; java.util.List<String> cuts = new java.util.ArrayList<>();
    // env WPC_REG_PARAMS = file `entry,regs` made by wpc_regargs.py: declare the registers a function reads before writing (D = A and/or B, X, Y, U) as its parameters BEFORE any decompile,
    // so every call site passes them (`lda #0x55 ; jsr c133` -> call_c133(0x55..) instead of call_c133(); AFM 1.13b 3f:bd9a)
    String rp = System.getenv("WPC_REG_PARAMS"); java.util.Set<Address> thru = new java.util.HashSet<>(); int cut = 0, mended = 0;
    if (rp != null && new File(rp).exists()) {
      int set = 0, retSet = 0, kept = 0;
      for (String line : Files.readAllLines(Paths.get(rp))) {
        String[] t = line.split(","); if (t.length < 2 || t[0].equals("entry")) continue; String keep = t.length > 3 ? t[3] : null; boolean pass = t.length > 4 && !t[4].isEmpty();
        Function f = null; for (Function g : l.getFunctions(true)) { if (g.getEntryPoint().toString().equals(t[0])) { f = g; break; } }
        if (f == null) continue;
        if (pass) thru.add(f.getEntryPoint());
        try {
          // fourth column `keep`: registers the callee gives back unchanged -> calling convention `keep_<regs>` (6809.cspec, made by spec/keep_models.py), so the caller's value goes through the call
          if (keep != null) { try { f.setCallingConvention("keep_" + keep); kept++; } catch (Exception e) { if (kept == 0) println("no keep_ calling conventions in this 6809.cspec: " + e); } }
          f.setCustomVariableStorage(true); java.util.List<Variable> ps = new java.util.ArrayList<>();
          for (char c : t[1].toCharArray()) { Register rg = currentProgram.getRegister(String.valueOf(c)); if (rg != null) ps.add(new ParameterImpl("in_" + c, new Undefined2DataType(), rg, currentProgram)); }
          f.replaceParameters(ps, Function.FunctionUpdateType.CUSTOM_STORAGE, true, SourceType.USER_DEFINED); set++;
          // third column `ret` (wpc_regargs.py): output registers read by the callers (CC = carry / zero flags, D, X, Y, U; at most three joined with `+`): declared as the return storage, so a caller's
          // `bcs` / `ldb` after the call reads the callee's result instead of an undefined register (AFM 3f:913d returns B and X; 3f:b4ca, 3f:879f return the carry)
          if (t.length > 3 && t[2].isEmpty()) f.setReturn(VoidDataType.dataType, VariableStorage.VOID_STORAGE, SourceType.USER_DEFINED);   // no caller reads a register: void (the default return `A` also confused loops, AFM 2d:4ac1)
          if (t.length > 2 && !t[2].isEmpty()) {
            try {
              java.util.List<Varnode> vn = new java.util.ArrayList<>(); int sz = 0;
              for (String rn : t[2].split("\\+")) { Register rg = currentProgram.getRegister(rn); if (rg != null) { vn.add(new Varnode(rg.getAddress(), rg.getMinimumByteSize())); sz += rg.getMinimumByteSize(); } }
              if (!vn.isEmpty()) {
                DataType dt = sz == 1 ? new Undefined1DataType() : sz == 2 ? new Undefined2DataType() : sz == 3 ? new Undefined3DataType() : sz == 4 ? new Undefined4DataType() : sz == 5 ? new Undefined5DataType() : sz == 6 ? new Undefined6DataType() : new Undefined7DataType();
                f.setReturn(dt, new VariableStorage(currentProgram, vn.toArray(new Varnode[0])), SourceType.USER_DEFINED); retSet++;
              }
            } catch (Exception e) { println("return storage failed " + t[0] + " " + t[2] + ": " + e); }
          }
        } catch (Exception e) { println("reg params failed " + t[0] + ": " + e); }
      }
      println("register parameters declared: " + set + ", return storages declared: " + retSet + ", keep conventions: " + kept);
    }
    // A routine that answers by the carry but whose callers are not seen to read it (reached through a table, or the test comes after another call) was declared void: its C was empty (Monster Bash 36:4b92, 36:4d54, 33:43b9: 160 routines).
    // Return CC when the code sets the carry on purpose (`orcc #1`, `andcc #fe`), or when the C of a small routine is empty although it has instructions.
    if (rp != null) { int c1 = 0, c2 = 0, c3 = 0; java.util.regex.Pattern empty = java.util.regex.Pattern.compile("\\)\\s*\\{\\s*(return;)?\\s*\\}\\s*$");
      for (Function f : l.getFunctions(true)) { if (f.isThunk() || !f.getReturn().getVariableStorage().isVoidStorage()) continue; boolean carry = false; int work = 0;
        for (Instruction ins : l.getInstructions(f.getBody(), true)) { byte[] b = ins.getBytes(); int op = b[0] & 0xff; if (b.length == 2 && (op == 0x1a && (b[1] & 1) == 1 || op == 0x1c && (b[1] & 1) == 0)) carry = true; if (op != 0x39 && op != 0x34 && op != 0x35 && op != 0x12 && op != 0x20 && op != 0x7e) work++; }
        if (work == 0) continue; boolean em = false;
        if (!carry) {   // flags set by arithmetic as the answer of a routine called through a table only (Monster Bash 34:777f: `lda $06fc ; suba #10 ; suba #1 ; puls a,pc`): without the flags as return value a test disappears
          DecompileResults r0 = di.decompileFunction(f, 20, monitor); int l0 = r0 != null && r0.decompileCompleted() ? lost(r0, f) : 0;
          if (l0 > 0) { f.setReturn(new Undefined1DataType(), new VariableStorage(currentProgram, currentProgram.getRegister("CC")), SourceType.USER_DEFINED); DecompileResults r1 = di.decompileFunction(f, 20, monitor);
            if (r1 != null && r1.decompileCompleted() && lost(r1, f) < l0) { c3++; continue; } f.setReturn(VoidDataType.dataType, VariableStorage.VOID_STORAGE, SourceType.USER_DEFINED); } }
        if (!carry) { if (f.getBody().getNumAddresses() > 80) continue; DecompileResults r = di.decompileFunction(f, 20, monitor); em = r != null && r.decompileCompleted() && empty.matcher(r.getDecompiledFunction().getC()).find(); if (!em) continue; }
        Register cc = currentProgram.getRegister("CC"); f.setReturn(new Undefined1DataType(), new VariableStorage(currentProgram, cc), SourceType.USER_DEFINED);
        if (em) { DecompileResults r = di.decompileFunction(f, 20, monitor); String c = r != null && r.decompileCompleted() ? r.getDecompiledFunction().getC() : ""; if (c.isEmpty() || java.util.regex.Pattern.compile("return \\w*CC;").matcher(c).find()) { f.setReturn(VoidDataType.dataType, VariableStorage.VOID_STORAGE, SourceType.USER_DEFINED); continue; } c2++; } else c1++; }
      println("carry declared as the answer: " + c1 + " routines that set it, " + c2 + " whose C was empty, " + c3 + " whose test disappeared"); }
    try (PrintWriter w = new PrintWriter(new FileWriter(out)); PrintWriter fc = new PrintWriter(new FileWriter(out + ".functions.csv"))) {
      fc.println("entry,name,bytes,decompiled,ranges");   // ranges: the body as `start-end` pieces separated by blanks (an address cited in a rule can lie inside a routine)
      for (Function f : l.getFunctions(true)) {
        if (stub(f)) continue;   // WPC_FAR_THUNK stubs (WpcSetup): not ROM code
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
        // Retry for blocks removed as unreachable: an argument D that the callee only passes through (half of D kept) can make the decompiler take the other half for the constant 0, and a whole loop goes (Monster Bash 30:5219,
        // `jsr 86bd` after a loop on A). Decompile once more without that argument on the callees, keep the result when fewer blocks are removed.
        // Same fold when D is declared whole but only A or B is an input and the other half is a loop counter (Monster Bash 36:4b51, its own argument; 34:749a, the argument `lda #8` of its callee): try A alone, then B alone, on the function and on each callee.
        if (ok) { int u0 = lost(r, f);
          if (u0 > 0) { cut++; int u1 = u0; java.util.Map<Function, java.util.List<Variable>> old = new java.util.LinkedHashMap<>(); StringBuilder how = new StringBuilder();
            java.util.Set<Function> cs = new java.util.LinkedHashSet<>(); cs.add(f); for (Function c : f.getCalledFunctions(monitor)) cs.add(c.isThunk() ? c.getThunkedFunction(true) : c); if (cs.size() > 40) cs.clear();
            for (int ps = 0; ps < 3 && u1 > 0; ps++) for (Function c : cs) { if (u1 == 0) break; if (ps == 0 && (c.equals(f) || !thru.contains(c.getEntryPoint()))) continue;
              java.util.List<Variable> a = pv(c, null); boolean d = false; for (Variable v : a) if (v.getRegister() != null && v.getRegister().getName().equals("D")) d = true; if (!d) continue; String half = ps == 0 ? "" : ps == 1 ? "A" : "B";
              java.util.List<Variable> full = pv(c, null); c.replaceParameters(pv(c, half), Function.FunctionUpdateType.CUSTOM_STORAGE, true, SourceType.USER_DEFINED);
              DecompileResults r2 = di.decompileFunction(f, 60, monitor); int u2 = r2 != null && r2.decompileCompleted() ? lost(r2, f) : 999;
              if (u2 < u1) { r = r2; u1 = u2; old.putIfAbsent(c, full); how.append(" ").append(c.getEntryPoint()).append(ps == 0 ? " without D" : " D read as " + half); } else c.replaceParameters(full, Function.FunctionUpdateType.CUSTOM_STORAGE, true, SourceType.USER_DEFINED); }
            for (Function c : old.keySet()) c.replaceParameters(old.get(c), Function.FunctionUpdateType.CUSTOM_STORAGE, true, SourceType.USER_DEFINED);
            if (u1 < u0) { mended++; retried = "/* retry: removed blocks and folded branches " + u0 + " -> " + u1 + ", argument D changed for this decompile:" + how + " */\n"; } } }
        w.println("// ==== " + f.getEntryPoint() + " " + f.getName());
        if (ok) { w.print(retried); String cs = r.getDecompiledFunction().getC(); w.println(cs);
          // the decompiler drops some pre-comments (merged statements, duplicated tails): list every inline-argument site of the body when the C shows fewer `args` comments than the listing has
          { StringBuilder sl = new StringBuilder(); int nl = 0, nc = 0; for (int ix = cs.indexOf("/* args "); ix >= 0; ix = cs.indexOf("/* args ", ix + 1)) nc++;
            for (Instruction ins : l.getInstructions(f.getBody(), true)) { String pc = l.getComment(CodeUnit.PRE_COMMENT, ins.getAddress()); if ((pc == null || !pc.startsWith("args")) && ins.getFlowType().isCall() && ins.getFallThrough() != null && ins.getFallThrough().compareTo(ins.getMaxAddress()) > 0 && ins.getFallThrough().subtract(ins.getMaxAddress()) > 1 && ins.getFallThrough().subtract(ins.getMaxAddress()) <= 12) { StringBuilder qb = new StringBuilder("args"); try { for (Address qa = ins.getMaxAddress().add(1); qa.compareTo(ins.getFallThrough()) < 0; qa = qa.add(1)) qb.append(String.format(" %02x", currentProgram.getMemory().getByte(qa) & 0xff)); pc = qb.toString() + " "; w.println("// no pre-comment at " + ins.getAddress() + " (bytes from the fall-through override)"); } catch (Exception ex) { } } if (pc != null && pc.startsWith("args")) { nl++; ghidra.program.model.symbol.Reference[] rf = ins.getReferencesFrom(); String tg = "?"; for (ghidra.program.model.symbol.Reference rr : rf) if (rr.getReferenceType().isCall() || rr.getReferenceType().isJump()) { tg = rr.getToAddress().toString(); { String fe = System.getenv("WPC_FAR_THUNK"); long to = rr.getToAddress().getOffset(); if (fe != null && !fe.isEmpty() && !rr.getToAddress().getAddressSpace().isOverlaySpace() && to >= 0x3800 && to < 0x3c00) tg = fe; } break; } sl.append(" ").append(ins.getAddress()).append("->").append(tg).append(":").append(pc.substring(4).trim().replace(" ", "")).append(";"); } }
            if (nl > 0) w.println("/* inline sites in this function (site->target:bytes), the C above shows " + nc + " of " + nl + ":" + sl + " */"); } } else {
          w.println("/* decompile failed: " + (r == null ? "null" : String.valueOf(r.getErrorMessage()).replace("*/", "* /").replace("\n", " ")) + " (disassembly fallback below) */");
          for (Instruction ins : l.getInstructions(f.getBody(), true)) w.println("// " + ins.getAddress() + "  " + ins.toString());
          w.println(); bad++; }
        if (ok) { String cs = r.getDecompiledFunction().getC();   // controls: code that the C does not show
          for (Address q : folded(r, f)) cuts.add(f.getEntryPoint() + "," + q + ",conditional branch folded," + getInstructionAt(q));
          for (Instruction ins : l.getInstructions(f.getBody(), true)) { Address ia = ins.getAddress(); boolean call = ins.getMnemonicString().toLowerCase().matches("l?[jb]sr"); String pc = l.getComment(CodeUnit.PRE_COMMENT, ia);
            if (call && (pc == null || !pc.startsWith("jump_args"))) { Address nx = ins.getFallThrough();
              if (nx == null) cuts.add(f.getEntryPoint() + "," + ia + ",call without fall-through,");
              else if (getInstructionAt(nx) == null) cuts.add(f.getEntryPoint() + "," + ia + ",code after the call not decoded," + nx);
              else if (!f.getBody().contains(nx)) cuts.add(f.getEntryPoint() + "," + ia + ",code after the call in another function," + nx); }
            for (Address t : ins.getFlows()) { if (ins.getFlowType().isJump() && currentProgram.getMemory().getBlock(t) != null && currentProgram.getMemory().getBlock(t).isInitialized() && getInstructionAt(t) == null) cuts.add(f.getEntryPoint() + "," + ia + ",jump target not decoded," + t);
              if (call) { Function g = getFunctionAt(t); if (g != null && cs.indexOf(g.getName()) < 0) cuts.add(f.getEntryPoint() + "," + ia + ",callee never named in the C," + g.getName()); } } } }
        fc.println(f.getEntryPoint() + "," + f.getName() + "," + f.getBody().getNumAddresses() + "," + ok + "," + rg(f)); n++;
      }
    }
    try (PrintWriter cw = new PrintWriter(new FileWriter(out + ".cuts.csv"))) { cw.println("function,instruction,problem,detail"); for (String q : cuts) cw.println(q); }
    { java.util.Map<String, Integer> kc = new java.util.TreeMap<>(); for (String q : cuts) kc.merge(q.split(",")[2], 1, Integer::sum); println("controls, code that the C does not show (decomp.c.cuts.csv): " + kc); }
    println("functions with removed blocks: " + cut + ", mended by the retry: " + mended);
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
    println("decompiled " + n + ", failed " + bad + "; coverage gaps >= 4 bytes: " + gaps + " (" + gapBytes + " of " + romBytes + " non-FF ROM bytes)");
  }
}
