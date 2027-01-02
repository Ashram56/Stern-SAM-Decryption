// Runs the vectors of semantics_vectors.py on Ghidra's p-code for 6809 and lists the instructions whose result differs. args: VECTORS
import ghidra.app.script.GhidraScript;
import ghidra.app.emulator.EmulatorHelper;
import ghidra.program.model.address.*;
import java.io.*; import java.util.*;
public class SemanticsBench extends GhidraScript {
  static int m(int i) { return (i * 167 + (i >> 8) * 59 + 13) & 255; }
  public void run() throws Exception {
    AddressSpace sp = currentProgram.getAddressFactory().getDefaultAddressSpace();
    byte[] all = new byte[65536]; for (int i = 0; i < 65536; i++) all[i] = (byte) m(i);
    String[] R = {"A", "B", "X", "Y", "U", "S", "DP", "CC", "PC"};
    // flags the manual leaves undefined, or that no WPC code reads: H except after ADD / ADC, V after DAA
    Map<String, Integer> n = new TreeMap<>(), bad = new TreeMap<>(); Map<String, String> ex = new TreeMap<>(); int tot = 0;
    BufferedReader br = new BufferedReader(new FileReader(getScriptArgs()[0])); String l;
    while ((l = br.readLine()) != null) {
      EmulatorHelper e = new EmulatorHelper(currentProgram); e.writeMemory(sp.getAddress(0), all.clone());   // a new one each time: it keeps the instruction decoded at an address
      String[] p = l.split("\\|", -1); String[] a = p[1].split(" "), b = p[2].split(" "); byte[] c = new byte[p[0].length() / 2];
      for (int i = 0; i < c.length; i++) c[i] = (byte) Integer.parseInt(p[0].substring(2 * i, 2 * i + 2), 16);
      e.writeMemory(sp.getAddress(0x1000), c); for (int i = 0; i < 8; i++) e.writeRegister(R[i], Integer.parseInt(a[i], 16)); e.writeRegister("PC", 0x1000);
      String k = (p[0].startsWith("10") || p[0].startsWith("11")) ? p[0].substring(0, 4) : p[0].substring(0, 2); n.merge(k, 1, Integer::sum); tot++; String w = "";
      e.getEmulator().setExecuteAddress(0x1000L);
      if (!e.step(monitor)) w = "error " + e.getLastError();
      else {
        int op = Integer.parseInt(k.length() == 4 ? k.substring(2) : k, 16), lo = op & 15; boolean add = k.length() == 2 && op >= 0x80 && (lo == 9 || lo == 11);
        int mask = (op >= 0x40 || op < 0x10) && !add ? 0xdf : op == 0x19 ? 0xfd : 0xff;
        for (int i = 0; i < 9; i++) { int g = e.readRegister(R[i]).intValue() & (b[i].length() == 2 ? 255 : 65535), x = Integer.parseInt(b[i], 16); if (i == 7) { g &= mask; x &= mask; } if (g != x) w += String.format(" %s=%x not %x", R[i], g, x); }
      }
      byte[] mem = e.readMemory(sp.getAddress(0), 65536); Map<Integer, Integer> exp = new TreeMap<>();
      if (!p[3].isEmpty()) for (String q : p[3].split(" ")) exp.put(Integer.parseInt(q.substring(0, 4), 16), Integer.parseInt(q.substring(5), 16));
      for (int i = 0; i < 65536; i++) { if (i >= 0x1000 && i < 0x1000 + c.length) continue; int x = exp.getOrDefault(i, m(i)), g = mem[i] & 255; if (g != x) w += String.format(" [%x]=%x not %x", i, g, x); }
      e.dispose();
      if (!w.isEmpty()) { bad.merge(k, 1, Integer::sum); ex.putIfAbsent(k, l + " ->" + w); }
    }
    for (String k : bad.keySet()) println("DIFF " + k + " " + bad.get(k) + "/" + n.get(k) + " " + ex.get(k));
    println("SUMMARY " + tot + " vectors, " + n.size() + " opcodes, " + bad.size() + " opcodes differ");
  }
}
