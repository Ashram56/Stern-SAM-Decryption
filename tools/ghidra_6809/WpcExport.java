// Post-analysis: decompile every function to one C file (`// ==== <bank>:<addr> <name>` headers; a function that fails
// is exported as disassembly), write <out>.functions.csv and the coverage report <out>.coverage.csv.
// Coverage: for every non-empty ROM block, the byte ranges (not 0xff) that no function and no defined data covers = places
// Ghidra's analysis has not seen as code or data (candidates for missed code, or tables). Args: OUT_C [ROM_FILE]
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.*;
import java.io.*;

public class WpcExport extends GhidraScript {
  public void run() throws Exception {
    String out = getScriptArgs()[0]; Listing l = currentProgram.getListing();
    DecompInterface di = new DecompInterface(); DecompileOptions o = new DecompileOptions(); o.setPRECommentIncluded(true); o.setEOLCommentIncluded(true); di.setOptions(o); di.toggleCCode(true); di.toggleSyntaxTree(false); di.openProgram(currentProgram);
    int n = 0, bad = 0;
    try (PrintWriter w = new PrintWriter(new FileWriter(out)); PrintWriter fc = new PrintWriter(new FileWriter(out + ".functions.csv"))) {
      fc.println("entry,name,bytes,decompiled");
      for (Function f : l.getFunctions(true)) {
        DecompileResults r = di.decompileFunction(f, 60, monitor); boolean ok = r != null && r.decompileCompleted();
        w.println("// ==== " + f.getEntryPoint() + " " + f.getName());
        if (ok) w.println(r.getDecompiledFunction().getC()); else {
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
    println("decompiled " + n + ", failed " + bad + "; coverage gaps >= 4 bytes: " + gaps + " (" + gapBytes + " of " + romBytes + " non-FF ROM bytes)");
  }
}
