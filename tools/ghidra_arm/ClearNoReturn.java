// Post-analysis (analysis itself is off, see run_ghidra.sh): clear any no-return flag, then set it only on the functions listed in
// ghidra/noreturn.tsv (real halts: infinite loop, nothing follows the call, the bytes after it are literal pool = no "bad instruction").
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.*;
import java.nio.file.*;

public class ClearNoReturn extends GhidraScript {
  public void run() throws Exception {
    int n = 0, s = 0;
    for (Function f : currentProgram.getListing().getFunctions(true)) if (f.hasNoReturn()) { f.setNoReturn(false); n++; }
    String[] args = getScriptArgs();
    if (args.length > 0 && Files.exists(Path.of(args[0]))) for (String l : Files.readAllLines(Path.of(args[0]))) {
      if (l.isBlank() || l.startsWith("#")) continue;
      Function f = currentProgram.getListing().getFunctionAt(toAddr(Long.parseLong(l.trim(), 16)));
      if (f != null) { f.setNoReturn(true); s++; }
    }
    println("noreturn cleared: " + n + ", set: " + s);
  }
}
