#!/usr/bin/env python3
"""Replays the sound script of every sound call (loops, delays, stream opens, waits) and writes one mono 16-bit WAV per call
(sounds/export/calls/call_NNNN.wav, ROM-derived, git-ignored) plus rom_data/call_export.csv (script address, ticks, streams opened, notes).
Code: script of a call = entry of table 0x30158 (bank<<24|offset, snd_script_header_byte 0x000270d4); bytes 0 = 5, 1 = header byte, opcodes start at +7
(snd_script_start, voice +0x3c pointer = script + 7); opcode table 0x319e4 {handler, operand length}; interpreter snd_voice_script_tick 0x00025b5c (handler return
1 = next opcode in the same tick, 2 = yield to the next tick). Opcodes replayed: 0 end 0x25498 (stops the voice once the envelopes of op 9 are done), 3 / 7 loop end /
begin 0x255c4 / 0x25680 (begin pushes {ptr, count}; end: count 0 = forever, else the body runs `count` times), 10 stream open 0x2585c (u8 slot, u32 bank<<24|off),
11 streams stop 0x25900, 15 delay 0x259c8 (n ticks), 16 wait streams done 0x25a34 (waits while any masked stream is active), 17 wait value or timeout 0x25ab0
(replayed as the timeout; the value is set by game code), 9 envelope define 0x25704 (end waits count * ticks-per-step ticks, mixer envelope loop in the tick at 0x27700).
Tick = one mixer tick: every active stream decodes 6 samples (snd_stream_decode_adpcm4 0x25cf0, 24000 Hz) -> 250 us; a stream ends in the tick where
count // 6 ticks have elapsed (decoder clears flag +0x36), the script sees it the next tick. Not replayed (mixed at unity): slot levels (op 2), routing (op 4),
channel masks (op 1), group level (op 12), ducking. A script that loops forever is cut at MAX_S seconds (note `cut`).
Usage: python tools/export_calls.py ROM.bin [OUTDIR]"""
import csv, os, struct, sys, wave
rom = open(sys.argv[1], 'rb').read()
root = os.path.join(os.path.dirname(__file__), '..')
out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(root, 'sounds', 'export', 'calls')
os.makedirs(out, exist_ok=True)
MAX_S = 60
u32 = lambda a: struct.unpack_from('<I', rom, a)[0]
STEP = struct.unpack_from('<89i', rom, 0x31ac0)
INDEX = struct.unpack_from('<16i', rom, 0x31a80)
OPLEN = [u32(0x319e8 + 8 * i) for i in range(18)]
def foff(p): return (p >> 24) * 0x800000 + (p & 0xffffff)
_cache = {}
def decode(off):
    if off in _cache: return _cache[off]
    cnt = u32(off); pred = idx = 0; pcm = []
    for n in range(cnt):
        b = rom[off + 8 + (n >> 1)]; nib = (b >> 4) if n & 1 else b & 15
        step = STEP[idx]; d = step >> 3
        if nib & 4: d += step
        if nib & 2: d += step >> 1
        if nib & 1: d += step >> 2
        if nib & 8: d = -d
        pred = max(-0x8000, min(0x7fff, pred + d)); idx = max(0, min(0x58, idx + INDEX[nib]))
        pcm.append(pred)
    _cache[off] = pcm
    return pcm

def replay(start):
    pc = start; delay = 0; wv = 0; loops = []; env_end = 0
    streams = {}; log = []             # slot -> [t0, offset, active, count, stop tick]
    placed = []                        # (t0, pcm, end_tick)
    opened = 0; tick = 0; note = ''; stop_cut = True
    while True:
        if tick >= MAX_S * 4000:
            note = 'cut'; break
        stop = False
        while True:                    # snd_voice_script_tick: run opcodes until a handler yields
            op = rom[pc]; pc += 1
            if op > 0x11: continue
            ln = OPLEN[op]
            if op == 0:
                if tick < env_end: pc -= 1; break
                stop = True; break
            elif op == 7:
                loops.append([pc + 1, rom[pc]]); pc += 1
            elif op == 3:
                if loops:
                    l = loops[-1]
                    if l[1] == 0: pc = l[0]
                    else:
                        l[1] -= 1
                        if l[1] != 0: pc = l[0]
                        else: loops.pop()
            elif op == 10:
                slot = rom[pc]; p = u32(pc + 1); pc += 5
                o = foff(p); cnt = u32(o)
                rec = [tick, o, True, cnt, None]; streams[slot] = rec; log.append(rec); opened += 1
            elif op == 11:
                m = rom[pc]; pc += 1
                for s in range(8):
                    if m >> s & 1 and s in streams and streams[s][2]: streams[s][2] = False; streams[s][4] = tick
            elif op == 15:
                n = u32(pc)
                if n == 0: pc += 4
                else:
                    if delay == 0: delay = n; pc -= 1; break
                    delay -= 1
                    if delay: pc -= 1; break
                    pc += 4
            elif op == 16:
                m = rom[pc]
                if any(m >> s & 1 and s in streams and streams[s][2] for s in range(8)): pc -= 1; break
                pc += 1
            elif op == 17:
                n = u32(pc + 4)
                if n == 0: pc += 8
                else:
                    if delay == 0: delay = n; pc -= 1; break
                    delay -= 1
                    if delay: pc -= 1; break
                    pc += 8
            elif op == 9:
                per, cnt = u32(pc + 1), u32(pc + 5); pc += 15
                env_end = max(env_end, tick + per * cnt)
            else:
                pc += ln
        if stop: break
        for s, st in streams.items():  # mixer decode (after the scripts of the tick)
            if st[2] and tick - st[0] >= st[3] // 6: st[2] = False; st[4] = st[0] + st[3] // 6 + 1
        tick += 1
    for st in log:
        pcm = decode(st[1]); natural = st[0] + st[3] // 6 + 1
        end = st[4] if st[4] is not None else (min(natural, tick) if stop_cut else natural)
        placed.append((st[0], pcm[:6 * (end - st[0])], end))
    return tick, opened, placed, note

hdr = u32(0x30144); langs = rom[hdr + 5]; table = u32(0x30158)
rows = []
n = sum(1 for _ in csv.DictReader(open(os.path.join(root, 'rom_data', 'sound_calls.csv'))))
for call in range(n):
    e = u32(table + langs * call * 4)
    if not e: continue
    off = foff(e)
    if rom[off] != 5: continue
    tick, opened, placed, note = replay(off + 7)
    total = max([tick] + [p[2] for p in placed]) if placed else tick
    buf = [0] * (6 * total)
    for t0, pcm, _ in placed:
        for i, v in enumerate(pcm):
            j = 6 * t0 + i
            if j >= len(buf): break
            buf[j] += v
    name = 'call_%04d.wav' % call
    with wave.open(os.path.join(out, name), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
        w.writeframes(b''.join(struct.pack('<h', max(-0x8000, min(0x7fff, v))) for v in buf))
    rows.append((call, name, hex(off), hex(off + 7), tick, opened, round(len(buf) / 24000, 3), note))
with open(os.path.join(root, 'rom_data', 'call_export.csv'), 'w', newline='') as f:
    o = csv.writer(f); o.writerow(['call_id', 'wav', 'script_file_offset', 'first_opcode', 'end_tick', 'streams_opened', 'duration_s', 'note'])
    o.writerows(rows)
print(len(rows), 'calls exported to', out)
