// Fixes a Ghidra defect on this ROM (ARM): a tail call written `pop {..., lr}` then `b <function>` is read as a plain jump, so the decompiler inlines
// the callee's body (task_sleep 0x0000acfc appears as scheduler code, `*(task + 0x20) = n - 1`, in 21+ functions) or loses the call.
// Fix: every unconditional branch to the entry of another function gets the flow override CALL_RETURN (call + return). Run before decompiling.
// Usage: TF_ROM=tf_180.bin TF_SEEDS=function_entries.txt analyzeHeadless PROJDIR NAME -import tf_180.bin -processor ARM:LE:32:v4t -noanalysis -scriptPath DIR -postScript FixTailCalls.java OUT.c [0xADDR ...]
// TF_SEEDS: one hex function entry per line (the headers of rom/code/tf_decompiled.c: grep -o '^// ==== [0-9a-f]\{8\}' | awk '{print $3}').
// With addresses as arguments only those functions are decompiled, else all. As -preScript with argument `-` it only sets up the program (memory, functions, names, overrides);
// the default analysis then identifies the parameters and TfExport.java (-postScript OUT.c) decompiles every function: this is the full pipeline.
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.mem.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import ghidra.app.cmd.disassemble.ArmDisassembleCommand;
import ghidra.app.cmd.function.CreateFunctionCmd;
import ghidra.app.decompiler.*;
import java.io.*;
import java.nio.file.*;
import java.util.*;

public class FixTailCalls extends GhidraScript {
  public void run() throws Exception {
    byte[] rom = Files.readAllBytes(Path.of(System.getenv("TF_ROM")));
    Memory mem = currentProgram.getMemory();
    for (MemoryBlock b : mem.getBlocks()) mem.removeBlock(b, monitor);
    MemoryBlock m = mem.createInitializedBlock("OS", toAddr(0), new ByteArrayInputStream(rom, 0, 0x30aa0), 0x30aa0, monitor, false);
    m.setRead(true); m.setWrite(false); m.setExecute(true);   // read-only: the literal-pool loads fold to constants
    byte[] g = new byte[0x100000]; System.arraycopy(rom, 0x40000, g, 0, 0x100000);
    m = mem.createInitializedBlock("GAME", toAddr(0x01000000L), new ByteArrayInputStream(g), 0x100000, monitor, false);
    m.setRead(true); m.setWrite(false); m.setExecute(true);
    Listing lst = currentProgram.getListing();
    // no-return halts (see docs/decompile_coverage.md)
    for (long a : new long[]{0x1d8L, 0x100d0L}) {
      new ArmDisassembleCommand(toAddr(a), null, false).applyTo(currentProgram, monitor);
      new CreateFunctionCmd(toAddr(a)).applyTo(currentProgram, monitor);
      Function f = lst.getFunctionAt(toAddr(a)); if (f != null) f.setNoReturn(true);
    }
    List<Long> seeds = new ArrayList<>();
    for (String l : Files.readAllLines(Path.of(System.getenv("TF_SEEDS")))) if (!l.isBlank()) seeds.add(Long.parseLong(l.trim(), 16));
    for (long a : seeds) {
      new ArmDisassembleCommand(toAddr(a), null, false).applyTo(currentProgram, monitor);
      if (lst.getFunctionAt(toAddr(a)) == null) new CreateFunctionCmd(toAddr(a)).applyTo(currentProgram, monitor);
    }
    if (System.getenv("TF_EXTRA") != null) for (String l : Files.readAllLines(Path.of(System.getenv("TF_EXTRA")))) if (!l.isBlank()) {   // entries only referenced from data tables, found by scanning the ROM for code pointers
      long a = Long.parseLong(l.trim(), 16); seeds.add(a);
      new ArmDisassembleCommand(toAddr(a), null, false).applyTo(currentProgram, monitor);
      if (lst.getFunctionAt(toAddr(a)) == null) new CreateFunctionCmd(toAddr(a)).applyTo(currentProgram, monitor);
    }
    if (System.getenv("TF_NAMES") != null) for (String l : Files.readAllLines(Path.of(System.getenv("TF_NAMES")))) {   // "addr name" per line
      String[] p = l.trim().split(" ");
      if (p.length < 2) continue;
      Function f = lst.getFunctionAt(toAddr(Long.parseLong(p[0], 16)));
      if (f != null) try { f.setName(p[1], SourceType.USER_DEFINED); } catch (Exception e) { }
    }
    Set<Long> entries = new HashSet<>(seeds);
    int fixed = 0;
    for (Function f : lst.getFunctions(true)) {
      InstructionIterator it = lst.getInstructions(f.getBody(), true);
      while (it.hasNext()) {
        Instruction i = it.next();
        if (!i.getMnemonicString().equals("b")) continue;
        Address[] fl = i.getFlows();
        if (fl.length != 1) continue;
        Address t = fl[0];
        if (!entries.contains(t.getOffset()) || t.equals(f.getEntryPoint())) continue;
        i.setFlowOverride(FlowOverride.CALL_RETURN); fixed++;
      }
    }
    println("tail calls overridden: " + fixed);
    if (getScriptArgs().length > 0 && getScriptArgs()[0].equals("-")) return;   // used as -preScript: analysis (parameter identification) then TfExport.java as -postScript
    PrintWriter w = new PrintWriter(getScriptArgs()[0]);
    DecompInterface di = new DecompInterface(); di.openProgram(currentProgram);
    if (getScriptArgs().length > 1) {
      for (int k = 1; k < getScriptArgs().length; k++) {
        long a = Long.decode(getScriptArgs()[k]);
        Function f = lst.getFunctionAt(toAddr(a));
        w.println("// ==== " + String.format("%08x", a) + " " + (f == null ? "none" : f.getName()));
        if (f == null) continue;
        DecompileResults r = di.decompileFunction(f, 120, monitor);
        w.println(r.getDecompiledFunction() == null ? "FAILED " + r.getErrorMessage() : r.getDecompiledFunction().getC());
      }
    } else {
      for (Function f : lst.getFunctions(true)) {
        DecompileResults r = di.decompileFunction(f, 90, monitor);
        w.println("// ==== " + String.format("%08x", f.getEntryPoint().getOffset()) + " " + f.getName());
        w.println(r.getDecompiledFunction() == null ? "/* decompile failed: " + r.getErrorMessage() + " */" : r.getDecompiledFunction().getC());
      }
    }
    w.close();
  }
}
