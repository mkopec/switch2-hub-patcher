#!/usr/bin/env python3
"""Switch 1 dock, part 2: identity only as power source, and source-first with a
charger. Layered on step 7.

The official Switch 1 dock is source-only. The hub's port A was a sink-first
DRP: the console powered the hub first (OTG) and HOS never treated it as a dock.

- Discover Identity as power source like the official dock: PID 0x2003,
  Cert Stat 0, AMA VDO 0x00000001. As sink the stock reply (generic DP hub).
- With a charger ready on port B, port A waits as source (I:44 = 5: source
  preferred, DRP kept for DR_Swap). Without one it stays the stock sink-first
  DRP. The power offer is the hub's normal PDO list: both the Switch 1 and the
  Switch 2 dock with it (an exact copy of the Switch 1 dock's 5 V / 0.5 A +
  15 V / 2.6 A offer was tried and is not needed).

Offline only; never talks to a device. Hardware-tested (behaviour of image
6a4c7f1e..., same code with the unused dock-profile parts still present): Switch 1
TV mode in HOS 23.0.1 and Linux, Switch 2 docking.
"""
import hashlib

from . import overlay
from .vl103_crc import crc16_usb, stored_and_computed

ASM = overlay.ASM
BASE_SHA = 'bb0147097ad6f1a85b34d42a41b6e2bc68ba866583a0c5f7d0f7426454a7205e'
HOOKS = (
    # Discover Identity PID reads (step 7 redirects) -> source-only identity
    (0x255D, bytes.fromhex('90 7c 02'), bytes.fromhex('02 78 40')),
    (0x2566, bytes.fromhex('90 7c 03'), bytes.fromhex('02 78 50')),
    # main loop: JB 3B,1E53 (stock "charger arrived" block) -> LJMP s2_policy
    (0x1E34, bytes.fromhex('20 3b 1c'), bytes.fromhex('02 79 a0')),
)
REGIONS = ((0x7840, 0x7860), (0x79A0, 0x7A00), (0x7B00, 0x7B40))
ENTRIES = (0x7840, 0x7850, 0x79A0, 0x7B00)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def build_candidate(base):
    if len(base) != 0x8000 or sha(base) != BASE_SHA:
        raise ValueError('requires the exact step 7 (Switch 1 dock) image')
    stored, computed = stored_and_computed(base)
    if stored != computed:
        raise ValueError('invalid base CRC')
    for at, old, new in HOOKS:
        if len(old) != len(new) or base[at:at + len(old)] != old:
            raise ValueError(f'Switch 1 power hook mismatch at {at:04X}')
    for lo, hi in REGIONS:
        if base[lo:hi] != b'\xff' * (hi - lo):
            raise ValueError(f'CODE region {lo:04X} not erased')
    code = overlay.assemble('switch1_power', REGIONS, ENTRIES)
    image = bytearray(base)
    for at, _, new in HOOKS:
        image[at:at + len(new)] = new
    for at, byte in code.items():
        image[at] = byte
    image[-2:] = crc16_usb(image[:-2]).to_bytes(2, 'little')
    image = bytes(image)
    changed = [i for i, (a, b) in enumerate(zip(base, image)) if a != b]
    allowed = set(code) | {0x7FFE, 0x7FFF}
    for at, old, _ in HOOKS:
        allowed.update(range(at, at + len(old)))
    if not set(changed) <= allowed:
        raise ValueError('unexpected Switch 1 power footprint')
    stored, computed = stored_and_computed(image)
    if stored != computed:
        raise ValueError('candidate CRC mismatch')
    return image, {
        'experiment': 'vl103-switch1-source-first',
        'base_sha256': BASE_SHA, 'output_sha256': sha(image),
        'source_sha256': sha((ASM / 'switch1_power.asm').read_bytes()),
        'crc16_usb': f'0x{stored:04X}', 'overlay_bytes': len(code),
        'hooks': [{'offset': at, 'old': old.hex(), 'new': new.hex()} for at, old, new in HOOKS],
        'hardware_validated': 'Switch 1 TV mode (HOS 23.0.1, Linux) and Switch 2 docking, as image 6a4c7f1e',
        'changes': [{'offset': i, 'old': base[i], 'new': image[i]} for i in changed],
    }
