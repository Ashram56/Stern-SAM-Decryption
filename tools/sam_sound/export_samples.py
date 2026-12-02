#!/usr/bin/env python3
"""Exports every ROM sample stream to 16-bit mono WAV (sounds/export/, ROM-derived, git-ignored) and writes rom_data/sample_export.csv (ROM address of each stream).
Code: stream = header (u32 sample count, u16 1, u8 rate divisor, u8) + 4-bit IMA-style ADPCM from +8, low nibble first (snd_stream_decode_adpcm4 0x00025cf0,
ima_adpcm_decode_nibble 0x00027444: step table 0x00031ac0 (89 x s32), index table 0x00031a80 (16 x s32), index clamped 0..0x58, predictor clamped to s16, both start at 0);
rate = 24000 / divisor Hz (mixer decoders 0x25cf0 / 0x25d84 / 0x25e84). Streams: rom_data/sound_streams.csv (tools/sounds.py).
Usage: python tools/export_samples.py ROM.bin [OUTDIR=sounds/export]"""
import csv, os, struct, sys, wave
rom = open(sys.argv[1], 'rb').read()
out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(__file__), '..', 'sounds', 'export')
root = os.path.join(os.path.dirname(__file__), '..')
STEP = struct.unpack_from('<89i', rom, 0x31ac0)
INDEX = struct.unpack_from('<16i', rom, 0x31a80)

def decode(off, count):
    pred = idx = 0
    pcm = bytearray()
    for n in range(count):
        b = rom[off + 8 + (n >> 1)]
        nib = (b >> 4) if (n & 1) else (b & 0xf)
        step = STEP[idx]
        d = step >> 3
        if nib & 4: d += step
        if nib & 2: d += step >> 1
        if nib & 1: d += step >> 2
        if nib & 8: d = -d
        pred = max(-0x8000, min(0x7fff, pred + d))
        idx = max(0, min(0x58, idx + INDEX[nib]))
        pcm += struct.pack('<h', pred)
    return bytes(pcm)

os.makedirs(out, exist_ok=True)
seen = {}
rows = []
for r in csv.DictReader(open(os.path.join(root, 'rom_data', 'sound_streams.csv'))):
    s, off, cnt, rate = int(r['sample_id']), int(r['stream_file_offset'], 16), int(r['adpcm_samples']), int(r['rate_hz'])
    k = seen.get(s, 0); seen[s] = k + 1
    name = 'sample_%04d.wav' % s if k == 0 else 'sample_%04d_%d.wav' % (s, k)
    with wave.open(os.path.join(out, name), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(decode(off, cnt))
    rows.append((s, name, hex(off), cnt, rate, 'code (0x00025cf0, 0x00027444; stream file offset = ROM address)'))
with open(os.path.join(root, 'rom_data', 'sample_export.csv'), 'w', newline='') as f:
    o = csv.writer(f); o.writerow(['sample_id', 'wav', 'stream_file_offset', 'adpcm_samples', 'rate_hz', 'source']); o.writerows(rows)
print(len(rows), 'streams exported to', out)
