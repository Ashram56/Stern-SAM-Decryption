// Pre-analysis for the SAM ARM7 image: memory map and function seeds (names and signatures are added later by tables).
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.mem.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import ghidra.app.cmd.disassemble.ArmDisassembleCommand;
import ghidra.app.cmd.function.CreateFunctionCmd;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.Instruction;

public class STSetup extends GhidraScript {
  MemoryBlock blk(String n, long a, byte[] rom, int off, int len, boolean x, boolean w) throws Exception {
    byte[] b = new byte[len];
    int c = Math.max(0, Math.min(len, rom.length - off));
    System.arraycopy(rom, off, b, 0, c);
    MemoryBlock m = currentProgram.getMemory().createInitializedBlock(n, toAddr(a), new ByteArrayInputStream(b), len, monitor, false);
    m.setRead(true); m.setWrite(w); m.setExecute(x);
    return m;
  }
  public void run() throws Exception {
    String[] args = getScriptArgs();   // rom seeds names.tsv(optional)
    byte[] rom = Files.readAllBytes(Path.of(args[0]));
    Memory mem = currentProgram.getMemory();
    for (MemoryBlock b : mem.getBlocks()) { b.setWrite(false); b.setExecute(false); b.setName("FLASH"); }
    blk("OS", 0, rom, 0, 0x339e8, true, false);
    blk("RAM", 0x339e8, rom, 0x339e8, 0x100000 - 0x339e8, false, true);
    blk("GAME", 0x01000000, rom, 0x40000, 0x7db30, true, false);
    MemoryBlock nv = mem.createUninitializedBlock("NVRAM", toAddr(0x02100000), 0x20000, false); nv.setWrite(true);
    MemoryBlock io = mem.createUninitializedBlock("IO", toAddr(0x02400000), 0x1000, false); io.setWrite(true); io.setVolatile(true);
    Listing lst = currentProgram.getListing();
    int made = 0;
    // Pass 1: disassemble every seed. Pass 2: an unconditional branch to another seed is a tail call (pop {..,lr}; b fn): mark it CALL_RETURN so
    // Ghidra keeps the call instead of inlining the callee into the caller (defect found on Transformers, same OS). Pass 3: create the functions.
    List<String[]> rows = new ArrayList<>(); Set<Long> seedSet = new HashSet<>();
    for (String l : Files.readAllLines(Path.of(args[1]))) {
      if (l.isBlank()) continue;
      String[] p = l.split("\t", -1);
      Address ad = toAddr(Long.parseLong(p[0], 16));
      if (!mem.contains(ad)) continue;
      new ArmDisassembleCommand(ad, null, false).applyTo(currentProgram, monitor);
      rows.add(p); seedSet.add(ad.getOffset());
    }
    int tail = 0;
    for (Instruction in : lst.getInstructions(true)) {
      if (!in.getFlowType().isJump() || !in.getFlowType().isUnConditional() || in.getFlowType().isComputed()) continue;
      if ((mem.getInt(in.getAddress()) & 0xF0000000) != 0xE0000000) continue;   // condition field must be AL
      Address[] fl = in.getFlows();
      if (fl.length != 1 || !seedSet.contains(fl[0].getOffset())) continue;
      in.setFlowOverride(FlowOverride.CALL_RETURN); tail++;
    }
    println("tail calls marked: " + tail);
    for (String[] p : rows) {
      Address ad = toAddr(Long.parseLong(p[0], 16));
      Function f = lst.getFunctionAt(ad);
      if (f == null) { new CreateFunctionCmd(ad).applyTo(currentProgram, monitor); f = lst.getFunctionAt(ad); }
      if (f == null) continue;
      made++;
      f.setNoReturn(false);
      if (p.length > 1 && !p[1].isEmpty()) f.setName(p[1], SourceType.USER_DEFINED);
    }
    if (args.length > 2 && Files.exists(Path.of(args[2]))) for (String l : Files.readAllLines(Path.of(args[2]))) {
      if (l.isBlank() || l.startsWith("#")) continue;
      String[] p = l.split("\t");
      Address ad = toAddr(Long.parseLong(p[0], 16));
      Function f = lst.getFunctionAt(ad);
      if (f == null) { println("no func " + p[0]); continue; }
      applySig(f, p[1]);
    }
    println("functions seeded: " + made);
  }
  DataType dt(String t) {
    t = t.trim();
    DataTypeManager dm = currentProgram.getDataTypeManager();
    boolean ptr = t.endsWith("*");
    String b = ptr ? t.substring(0, t.length()-1).trim() : t;
    DataType d;
    switch (b) {
      case "int": d = IntegerDataType.dataType; break;
      case "uint": case "unsigned int": d = UnsignedIntegerDataType.dataType; break;
      case "short": d = ShortDataType.dataType; break;
      case "ushort": d = UnsignedShortDataType.dataType; break;
      case "char": d = CharDataType.dataType; break;
      case "uchar": case "byte": case "bool": d = ByteDataType.dataType; break;
      case "void": d = VoidDataType.dataType; break;
      default: d = Undefined4DataType.dataType;
    }
    return ptr ? new PointerDataType(d) : d;
  }
  void applySig(Function f, String s) throws Exception {
    // "ret name(type a, type b, ...)"
    int lp = s.indexOf('('), rp = s.lastIndexOf(')');
    String head = s.substring(0, lp).trim();
    int sp = Math.max(head.lastIndexOf(' '), head.lastIndexOf('*'));
    String ret = head.substring(0, sp+1).trim(); String name = head.substring(sp+1).trim();
    String args = s.substring(lp+1, rp).trim();
    List<ParameterImpl> ps = new ArrayList<>();
    boolean varargs = false;
    if (!args.isEmpty() && !args.equals("void")) {
      int i = 0;
      for (String a : args.split(",")) {
        a = a.trim();
        if (a.equals("...")) { varargs = true; continue; }
        int k = Math.max(a.lastIndexOf(' '), a.lastIndexOf('*'));
        String ty = k > 0 ? a.substring(0, k+1) : a; String pn = k > 0 ? a.substring(k+1).trim() : "p" + i;
        if (pn.isEmpty()) pn = "p" + i;
        ps.add(new ParameterImpl(pn, dt(ty), currentProgram));
        i++;
      }
    }
    f.setName(name, SourceType.USER_DEFINED);
    f.updateFunction("__stdcall", new ReturnParameterImpl(dt(ret), currentProgram), ps,
        Function.FunctionUpdateType.DYNAMIC_STORAGE_ALL_PARAMS, true, SourceType.USER_DEFINED);
    f.setVarArgs(varargs);
  }
}
