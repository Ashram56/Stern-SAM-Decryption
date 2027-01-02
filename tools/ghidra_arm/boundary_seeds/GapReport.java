// Lists every address range of the OS and GAME blocks that no function covers, with the instructions or data found there (postScript, arg = output).
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import java.io.*;
public class GapReport extends GhidraScript {
  public void run() throws Exception {
    AddressSet cov = new AddressSet();
    for (Function f : currentProgram.getListing().getFunctions(true)) cov.add(f.getBody());
    try (PrintWriter w = new PrintWriter(new FileWriter(getScriptArgs()[0]))) {
      for (String b : new String[]{"OS", "GAME"}) {
        AddressSet s = new AddressSet(currentProgram.getMemory().getBlock(b).getAddressRange()).subtract(cov) instanceof AddressSet ? (AddressSet) new AddressSet(currentProgram.getMemory().getBlock(b).getAddressRange()).subtract(cov) : null;
        for (AddressRange r : s) {
          int ins = 0; Address first = null;
          for (Instruction i : currentProgram.getListing().getInstructions(new AddressSet(r), true)) { if (first == null) first = i.getAddress(); ins++; }
          w.println(r.getMinAddress() + "\t" + r.getMaxAddress() + "\t" + r.getLength() + "\t" + ins + "\t" + (first == null ? "" : first));
        }
      }
    }
  }
}
