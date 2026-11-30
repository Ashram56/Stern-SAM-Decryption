#!/usr/bin/env python3
"""Mechanical check of the owner's STRICT RULE (2026-11-24) on a game repository.

    python check_strict_rule.py [REPO_ROOT]        exit 1 when a check fails

Checks (each failure is printed as FAIL, heuristics as WARN):
  1. CLAUDE.md carries the rule and the working rules 6-7 (no "I continue" turn ends, 15-minute reports).
  2. docs/boards_inventory.md exists, lists every board with its own CPU/MCU/ROM, and every row is "complet" (an absent board may be excused by an owner-approved line of docs/board_exceptions.md).
  3. No data file declares a PinMAME / trace / capture / emulation / render source (a source that starts with "replay" and names no PinMAME / MAME is
     a replay of the ROM's own code, accepted: knowledge/rom_replay.md), unless the path is
     listed in docs/pinmame_waivers.md with "approved by Vincent <date>" (last resort, owner asked first).
     Declared = CSV column source|origin|provenance (or a column ending in _source), JSON key of that name or a
     "capture" key, a "source:" line or a "captured / measured / recorded in the emulator" comment in the first
     10 lines of a text file (a show file, a YAML table). Reference traces (dirs traces/, captures/) are confirm-only and are skipped.
  4. If game code exists (game/ with a non-doc file), docs/functional_diagram.md (or docs/flow/) exists and
     cites ROM addresses: agent C codes nothing before agent A's diagram.
  5. Repository layout (knowledge/repo_layout.md): FAIL when a ROM image is committed (extension .rom .bin .zip .nv .7z .snd,
     or .aNN / .uNN), unless listed in docs/rom_exceptions.md with "approved by Vincent <date>". Everything else of the standard
     tree (required docs, rom_data/README.md, .gitignore ROM patterns, folder names, traces outside rom_data/) is a WARN;
     `--layout-strict` turns those warnings into failures (use it on a new game repository).
  6. DMD animation durations (knowledge/dmd_animation_durations.md): rom_data/dmd_durations.csv is validated when present
     (classes, ticks/ms/tick_ms, cited addresses, no capture method); missing next to a DMD effect table is a WARN `dmd:`.
"""
import csv, json, os, re, sys

MARKER = "STRICT RULE: DECOMPILE EVERYTHING"
MARKERS = (MARKER, "Never end a turn by announcing", "progress report at least every 15 minutes")
STATES = {"complet": "complet", "complete": "complet", "partiel": "partiel", "partial": "partiel", "absent": "absent"}
FIELDS = {"source", "origin", "provenance", "src"}
BAD = re.compile(r"pinmame|trace|capture|emulat|render|screenshot|observed in (?:play|the emulator)", re.I)
REPLAY = re.compile(r"^\s*replay\b", re.I)   # owner 2026-11-30: running the ROM's own code in a CPU emulator (knowledge/rom_replay.md)
NOT_REPLAY = re.compile(r"pinmame|\bmame\b|libpinmame|screenshot", re.I)
CAPTURED = re.compile(r"(?:captured|measured|recorded|rendered)\s+(?:in|from|with)\s+(?:the\s+)?(?:emulator|pinmame|libpinmame)", re.I)


def is_source_field(name):
    n = (name or "").lower()
    return n in FIELDS or n.endswith("_source")
SKIP_DIRS = {".git", "node_modules", "traces", "trace", "captures", "__pycache__", ".godot"}
ADDR = re.compile(r"0x[0-9a-fA-F]{3,}|\b[0-9a-fA-F]{1,2}:[0-9a-fA-F]{4}\b|\bFUN_[0-9a-fA-F]+")
TEXT_EXT = (".md", ".txt", ".yaml", ".yml", ".cfg", ".csv", ".json", ".jsonl")


def walk(root):
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            yield os.path.join(base, n)


def waivers(root):
    p = os.path.join(root, "docs", "pinmame_waivers.md")
    ok = set()
    if os.path.isfile(p):
        for line in open(p, encoding="utf-8", errors="replace"):
            m = re.search(r"`([^`]+)`.*approved by\s+\S+\s+\d{4}-\d{2}-\d{2}", line, re.I)
            if m:
                ok.add(m.group(1).strip("/"))
    return ok


def check_rule_text(root):
    p = os.path.join(root, "CLAUDE.md")
    txt = open(p, encoding="utf-8", errors="replace").read() if os.path.isfile(p) else ""
    return [f'CLAUDE.md missing the rule text "{m}"' for m in MARKERS if m not in txt]


def board_exceptions(root):
    """docs/board_exceptions.md: a board with no firmware available may stay `absent` only if its line carries `Board name` in backticks and 'approved by Vincent YYYY-MM-DD' (owner decision, justification from the code)."""
    p = os.path.join(root, "docs", "board_exceptions.md")
    ok = []
    if os.path.isfile(p):
        for line in open(p, encoding="utf-8", errors="replace"):
            m = re.search(r"`([^`]+)`.*approved by\s+\S+\s+\d{4}-\d{2}-\d{2}", line, re.I)
            if m:
                ok.append(m.group(1).lower())
    return ok


def check_inventory(root):
    p = os.path.join(root, "docs", "boards_inventory.md")
    if not os.path.isfile(p):
        return ["docs/boards_inventory.md missing (step zero: every board with its own CPU/MCU/ROM)"]
    rows, col = [], None
    for line in open(p, encoding="utf-8"):
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        low = [c.lower() for c in cells]
        if low[0] == "board":                       # a table header: only a table with a decompile column counts
            col = next((i for i, c in enumerate(low) if "decompil" in c), None)
        elif col is not None and not set("".join(cells)) <= set("-: "):
            rows.append((cells + [""] * (col + 1 - len(cells)), col))
    if not rows:
        return ["docs/boards_inventory.md has no board row (columns: Board | CPU | ROM | Decompile state ...)"]
    out = []
    for c, col in rows:
        st = STATES.get(c[col].lower().split()[0] if c[col].strip() else "", None)
        if st is None:
            out.append(f"boards_inventory: board '{c[0]}' has no valid state (complet / partiel / absent): '{c[col]}'")
        elif st == "absent" and any(e in c[0].lower() for e in board_exceptions(root)):
            continue   # documented exception (docs/board_exceptions.md)
        elif st != "complet":
            out.append(f"boards_inventory: board '{c[0]}' is {st}, must be complet before any rule is coded from it")
    return out


def declared_sources(path):
    ext = path.lower().rsplit(".", 1)[-1]
    try:
        if ext == "csv":
            with open(path, newline="", encoding="utf-8", errors="replace") as f:
                r = csv.DictReader(f)
                cols = [c for c in (r.fieldnames or []) if is_source_field(c)]
                for row in r:
                    for c in cols:
                        yield row.get(c) or ""
        elif ext in ("json", "jsonl"):
            txt = open(path, encoding="utf-8", errors="replace").read()
            docs = [txt] if ext == "json" else txt.splitlines()[:50]
            for d in docs:
                try:
                    obj = json.loads(d)
                except ValueError:
                    continue
                stack = [obj]
                while stack:
                    o = stack.pop()
                    if isinstance(o, dict):
                        for k, v in o.items():
                            if is_source_field(k) and isinstance(v, str):
                                yield v
                            elif k.lower() == "capture" and isinstance(v, (str, bool)) and v:
                                yield "capture"
                            elif isinstance(v, (dict, list)):
                                stack.append(v)
                    elif isinstance(o, list):
                        stack.extend(o[:2000])
        else:
            for line in list(open(path, encoding="utf-8", errors="replace"))[:10]:
                m = re.match(r"\s*(?:#|//|<!--)?\s*\**(?:source|provenance)\**\s*:\s*(.+)", line, re.I)
                if m and not re.search(r"src/|\.(c|cpp|h)\b", m.group(1)):   # a cited PinMAME source file is documentation
                    yield m.group(1)
                elif re.match(r"\s*(?:#|//|<!--|;)", line) and CAPTURED.search(line):
                    yield CAPTURED.search(line).group(0)
    except OSError:
        return


def check_sources(root):
    ok, out = waivers(root), []
    for p in walk(root):
        rel = os.path.relpath(p, root).replace(os.sep, "/")
        if not rel.lower().endswith(TEXT_EXT) or rel == "docs/pinmame_waivers.md":
            continue
        if os.path.getsize(p) > 50_000_000:
            continue
        for v in declared_sources(p):
            if REPLAY.match(v) and not NOT_REPLAY.search(v):
                continue   # a replay of the ROM's own code, not a capture
            if BAD.search(v):
                if any(rel == w or rel.startswith(w + "/") for w in ok):
                    break
                out.append(f"{rel}: declared source '{v.strip()[:60]}' is an emulator capture (forbidden; decode from the ROM, or ask the owner and list it in docs/pinmame_waivers.md)")
                break
    return out


def check_diagram(root):
    g = os.path.join(root, "game")
    code = [p for p in walk(g) if not p.lower().endswith((".md", ".txt"))] if os.path.isdir(g) else []
    if not code:
        return []
    cands = [os.path.join(root, "docs", "functional_diagram.md")]
    fd = os.path.join(root, "docs", "flow")
    if os.path.isdir(fd):
        cands += list(walk(fd))
    hits = [c for c in cands if os.path.isfile(c) and c.lower().endswith(TEXT_EXT + (".svg", ".html", ".mmd"))
            and ADDR.search(open(c, encoding="utf-8", errors="replace").read())]
    if not hits:
        return ["game/ has code but docs/functional_diagram.md (or docs/flow/) is missing or cites no ROM address: agent A's diagram comes before agent C's code"]
    return []


ROM_EXT = (".rom", ".bin", ".zip", ".nv", ".7z", ".snd")
ROM_RE = re.compile(r"\.[au]\d{1,2}$|\.\d{3}$", re.I)       # lotr.a00, lotr-u7.101 (not .csv/.md)
STD_TOP = {"docs", "ghidra", "listings", "rom_data", "traces", "scenarios", "dmd", "sounds", "shows", "vpx", "tools",
           "tests", "game", "scripts", "rom", ".github", "archive"}
LEGACY_TOP = {"mpf": "game/", "rules": "docs/rules/", "io": "rom_data/io/", "mpf_package": "game/ or dmd/ + sounds/ + shows/",
              "work": "docs/ or scratch (not versioned)"}
GITIGNORE_ROM = ("*.rom", "*.zip")


def rom_exceptions(root):
    p = os.path.join(root, "docs", "rom_exceptions.md")
    ok = set()
    if os.path.isfile(p):
        for line in open(p, encoding="utf-8", errors="replace"):
            m = re.search(r"`([^`]+)`.*approved by\s+\S+\s+\d{4}-\d{2}-\d{2}", line, re.I)
            if m:
                ok.add(m.group(1).strip("/"))
    return ok


def check_roms(root):
    ok, out = rom_exceptions(root), []
    for p in walk(root):
        rel = os.path.relpath(p, root).replace(os.sep, "/")
        low = rel.lower()
        if (low.endswith(ROM_EXT) or ROM_RE.search(low)) and not any(rel == w or rel.startswith(w + "/") for w in ok):
            out.append(f"{rel}: looks like a ROM image or archive; ROMs are never committed (list it in docs/rom_exceptions.md only with the owner's approval)")
    return out


def layout_warnings(root):
    out = []
    top = {d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)) and not d.startswith(".git") or d == ".github"}
    for d in sorted(top - STD_TOP - {"rom"}):
        out.append(f"layout: top-level '{d}/' is not in the standard tree" + (f" (use {LEGACY_TOP[d]})" if d in LEGACY_TOP else " (knowledge/repo_layout.md)"))
    for rel in ("README.md", "docs/rom_first_look.md", "rom_data/README.md", "tools"):
        if not os.path.exists(os.path.join(root, rel)):
            out.append(f"layout: {rel} missing")
    gi = os.path.join(root, ".gitignore")
    txt = open(gi, encoding="utf-8", errors="replace").read() if os.path.isfile(gi) else ""
    for pat in GITIGNORE_ROM:
        if pat not in txt:
            out.append(f"layout: .gitignore lacks the ROM pattern {pat}")
    if os.path.isdir(os.path.join(root, "rom_data", "traces")):
        out.append("layout: rom_data/traces/ -> traces/ (traces confirm, they are not decoded data)")
    if os.path.isfile(os.path.join(root, "docs", "functional_diagram.md")) or os.path.isdir(os.path.join(root, "docs", "flow")):
        pass
    elif os.path.isdir(os.path.join(root, "game")):
        out.append("layout: game/ without docs/functional_diagram.md or docs/flow/")
    return out


def warnings(root):
    out = []
    for p in walk(os.path.join(root, "game")):
        if re.search(r"gen_media|from_pinmame|capture", os.path.basename(p), re.I) and p.endswith((".py", ".sh", ".gd")):
            out.append(f"{os.path.relpath(p, root)}: builds game assets from captures? check it decodes the ROM instead")
    return out


DUR_COLS = ("game", "animation_id", "class", "ticks", "ms", "end_addr", "loop_addr", "min_ticks", "max_ticks", "decider_addr", "method", "wait_sites")
DUR_ADDR = re.compile(r"\b(?:fix|3f|[0-9a-fA-F]{2}):[0-9a-fA-F]{4}\b|0x[0-9a-fA-F]{3,}|\bFUN_[0-9a-fA-F]+")
DUR_CLASSES = ("finite", "loop", "held", "state_dependent", "empty", "unmeasured")
DUR_METHODS = ("exec_hooked", "static_path", "both")


def check_durations(root):
    """knowledge/dmd_animation_durations.md: rom_data/dmd_durations.csv, one normalised row per DMD animation."""
    p = os.path.join(root, "rom_data", "dmd_durations.csv")
    for sub in ("v109c",):   # a rebased version (rom_data/<version>/) replaces the root file when the root one is archived
        if not os.path.isfile(p) and os.path.isfile(os.path.join(root, "rom_data", sub, "dmd_durations.csv")):
            p = os.path.join(root, "rom_data", sub, "dmd_durations.csv")
    rd = os.path.join(root, "rom_data")
    if not os.path.isfile(p):
        has = os.path.isdir(rd) and any(re.match(r"dmd_(?:.*effects.*|deff.*|animations)\.csv$", n) for n in os.listdir(rd))
        return [], (["dmd: DMD effect table present but rom_data/dmd_durations.csv missing (knowledge/dmd_animation_durations.md)"] if has else [])
    fails, unm = [], 0
    with open(p, newline="", encoding="utf-8", errors="replace") as f:
        r = csv.DictReader(f)
        miss = [c for c in DUR_COLS if c not in (r.fieldnames or [])]
        if miss:
            return ["rom_data/dmd_durations.csv: missing columns " + ", ".join(miss)], []
        for n, row in enumerate(r, 2):
            who = f"dmd_durations.csv line {n} ({row['animation_id']})"
            cl = (row["class"] or "").strip()
            g = lambda k: (row.get(k) or "").strip()
            if cl not in DUR_CLASSES:
                fails.append(f"{who}: class '{cl}' not in {DUR_CLASSES}"); continue
            if cl == "unmeasured":
                unm += 1
                if not g("notes"):
                    fails.append(f"{who}: unmeasured needs a note (why no state accepts it)")
                continue
            if g("method") not in DUR_METHODS and cl != "empty":
                fails.append(f"{who}: method '{g('method')}' must be one of {DUR_METHODS} (no capture-derived duration)")
            if cl == "empty":
                if g("ticks") not in ("0", ""):
                    fails.append(f"{who}: empty animation with ticks {g('ticks')}")
                continue
            if not g("wait_sites") or not DUR_ADDR.search(g("wait_sites")) and not re.search(r"[0-9a-fA-F]+:\d+", g("wait_sites")):
                fails.append(f"{who}: wait_sites missing (the waits summed, addr:ticks)")
            if cl in ("finite", "loop", "held"):
                try:
                    t = int(g("ticks"))
                except ValueError:
                    fails.append(f"{who}: ticks missing or not numeric"); continue
                tick = _tick_ms(root, g("game"), g("board"))
                if g("ms"):                      # ms may stay empty while the base frequency is unknown (dmd_tick.csv tick_ms empty)
                    try:
                        ms = float(g("ms"))
                    except ValueError:
                        fails.append(f"{who}: ms not numeric"); continue
                    if tick and abs(ms - t * tick) > 0.5:
                        fails.append(f"{who}: ms {ms} != ticks {t} * tick_ms {tick}")
                elif tick:
                    fails.append(f"{who}: ms empty although tick_ms {tick} is known")
            if cl == "finite" and not DUR_ADDR.search(g("end_addr")):
                fails.append(f"{who}: finite without a cited end_addr")
            if cl in ("loop", "held") and not DUR_ADDR.search(g("loop_addr")):
                fails.append(f"{who}: {cl} without a cited loop_addr")
            if cl == "state_dependent":
                if not (g("min_ticks").isdigit() and g("max_ticks").isdigit()) or not DUR_ADDR.search(g("decider_addr")):
                    fails.append(f"{who}: state_dependent needs min_ticks, max_ticks and a cited decider_addr")
    return fails, ([f"dmd: {unm} animation(s) still unmeasured in rom_data/dmd_durations.csv"] if unm else [])


def check_tick_sources(root):
    p = os.path.join(root, "rom_data", "dmd_tick.csv")
    if not os.path.isfile(p):
        return []
    out = []
    with open(p, newline="", encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f):
            src = (row.get("base_hz_source") or row.get("irq_hz_source") or "").strip().lower()
            if not src.startswith(("code", "schematic", "measured")):
                out.append(f"dmd: tick of {row.get('game', '?')} {row.get('board', '')} rests on an external interrupt frequency ('{src[:30]}'): ms are provisional (cite the code, a schematic or a measurement)")
    return out


def _tick_ms(root, game, board=""):
    p = os.path.join(root, "rom_data", "dmd_tick.csv")
    if os.path.isfile(p):
        with open(p, newline="", encoding="utf-8", errors="replace") as f:
            for row in csv.DictReader(f):
                if (not game or row.get("game", "") == game) and (not board or board.lower() in (row.get("board") or "").lower()):
                    try:
                        return float(row["tick_ms"])
                    except (KeyError, ValueError):
                        return None
    return None


ARCHIVE_REF = re.compile(r"archive/v\d+")

def check_archive_refs(root):
    """Files moved to archive/<version>/ hold the numbering of ANOTHER ROM version: a current document may cite them only on a line that says which version it is (V1.00, ...)."""
    out = []
    for p in walk(root):
        rel = os.path.relpath(p, root).replace(os.sep, "/")
        if rel.startswith(("archive/", "ghidra/", "listings/")) or not rel.endswith((".md", ".py", ".csv", ".sh")):
            continue
        try:
            lines = open(p, encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        for n, line in enumerate(lines, 1):
            m = ARCHIVE_REF.search(line)
            if m and not re.search(r"\bV?1\.00\b|\bV\d\.\d|other version|old version", line, re.I):
                out.append(f"archive: {rel}:{n} cites {m.group(0)}/ without naming the version it belongs to (write e.g. 'V1.00')")
    return out


def run(root, layout_strict=False):
    fails = check_archive_refs(root) + check_rule_text(root) + check_inventory(root) + check_sources(root) + check_diagram(root) + check_roms(root)
    warns = warnings(root) + layout_warnings(root)
    df, dw = check_durations(root)
    fails, warns = fails + df, warns + dw + check_tick_sources(root)
    if layout_strict:
        fails, warns = fails + [w for w in warns if w.startswith(("layout:", "dmd:"))], [w for w in warns if not w.startswith(("layout:", "dmd:"))]
    return fails, warns


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    root = os.path.abspath(args[0] if args else ".")
    fails, warns = run(root, "--layout-strict" in sys.argv)
    for w in warns:
        print("WARN", w)
    for f in fails:
        print("FAIL", f)
    print(f"strict rule: {len(fails)} failure(s), {len(warns)} warning(s)")
    sys.exit(1 if fails else 0)
