"""Validate OH251 output and export the FF bank at offset zero for STC ISP."""
from pathlib import Path
import hashlib
import re

root = Path(__file__).resolve().parent
build = root / 'build'


def load(path, bank):
    image = {}
    base = 0
    eof = False
    for line in path.read_text('ascii').splitlines():
        if eof or not line.startswith(':'):
            raise ValueError('Unexpected record')
        r = bytes.fromhex(line[1:])
        n, addr, kind, data = r[0], int.from_bytes(r[1:3], 'big'), r[3], r[4:-1]
        if len(r) != n+5 or sum(r) % 256:
            raise ValueError('Bad Intel HEX checksum or length')
        if kind == 0:
            for i, value in enumerate(data, base+addr-bank):
                if not 0 <= i < 65536 or i in image:
                    raise ValueError('Overlapping data or unexpected code bank')
                image[i] = value
        elif kind in (2, 4) and n == 2 and not addr:
            base = int.from_bytes(data, 'big') << (4 if kind == 2 else 16)
        elif kind == 1 and not n and not addr:
            eof = True
        else:
            raise ValueError('Unsupported record: '+line)
    if not eof:
        raise ValueError('Missing EOF')
    for vector in (0, 11, 35):
        target = image[vector+1]*256 + image[vector+2]
        if image[vector] != 2 or target not in image:
            raise ValueError('Invalid LJMP vector')
    return image


def record(addr, data):
    body = bytes([len(data), addr >> 8, addr & 255, 0]) + data
    return ':' + body.hex().upper() + '%02X' % (-sum(body) & 255)


image = load(build / 'Receiver.hex', 0xff0000)
binary = bytes(image.get(i, 255) for i in range(max(image)+1))
layout = (build / 'Receiver.map').read_text('ascii', errors='replace')


def segment(name):
    match = re.search(r'^FF([0-9A-F]{4})H\s+FF([0-9A-F]{4})H[^\n]*\s'
                      + re.escape(name) + r'\s*$', layout, re.M)
    if not match:
        raise ValueError('Missing code segment: '+name)
    return tuple(int(s, 16) for s in match.groups())


tfpu = segment('RXTFPU')[0]
reference = root.parent / 'firmware_raw.bin'
if reference.exists() and hashlib.sha256(reference.read_bytes()).hexdigest() == \
        '91c5250f848c7d8f5f437d9b30f45996232e8c0c3e2697c0cd40d69a6bc30bcf':
    original = reference.read_bytes()
    for label, start, end in [('RXTFPU', 0x177a, 0x17fa), ('RXMDU', 0x1df8, 0x1e10),
                              ('?PR?WORD_AT?DSP', 0x1cd9, 0x1cfa),
                              ('?PR?ATAN2?_?ATAN2', 0x1ae1, 0x1b26)]:
        lo, hi = segment(label)
        expected = original[start:end]
        if start == 0x1ae1:
            # Relocate only the four LCALL operands, not the control flow.
            for target in (0x1786, 0x17ba, 0x178e, 0x177a):
                expected = expected.replace(b'\x12'+target.to_bytes(2, 'big'),
                                            b'\x12'+(tfpu+target-0x177a).to_bytes(2, 'big'))
        if binary[lo:hi+1] != expected:
            raise ValueError('V2.1 mismatch: '+label)
        print('PASS:', label, len(expected), 'bytes', '(relocated calls)' if start==0x1ae1 else '')
else:
    print('V2.1 reference not present or different; skipping original code comparison')
lines = []
buf = bytearray()
start = 0
for addr in sorted(image):
    if addr != start+len(buf) or len(buf) == 16:
        lines.append(record(start, buf))
        start, buf = addr, bytearray()
    buf.append(image[addr])
lines.extend([record(start, buf), ':00000001FF'])
out = build / 'Receiver_STC.hex'
out.write_text('\n'.join(lines)+'\n', encoding='ascii')
if load(out, 0) != image:
    raise ValueError('Export failed round trip')
print('PASS: %d bytes, reset/T0/UART vectors, checksums and STC round trip' % len(image))
