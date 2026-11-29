#!/usr/bin/env python3
"""Power floors for the consoles and the console-powered identity. Layered on
step 9.

- The 7 W hub reserve stays on every charger PDO, except that a fixed 15 V PDO
  is offered at least min(charger current, 2.60 A): the Switch 1 needs 2.60 A
  offered at 15 V (2.50 A failed in HOS); the Switch 2 docks even at 1.80 A.
  The official Nintendo adapter's 15 V / 2.60 A therefore passes through
  unchanged (with 7 W it was about 2.13 A and HOS did not dock). Patch 2's
  3 W reserve for 15 V / 3.00 A goes back to 7 W, so such a charger gives
  2.60 A. 5 V is the charger current minus 7 W, no longer a fixed 0.90 A.
- PD 2.0 partners get the Nintendo identity only while the hub is the power
  source; powered by the console, the stock identity (VID 2109, PID 0103).

Offline only; never talks to a device. Hardware-tested: Switch 1 and Switch 2
docking in HOS with the official Switch 1 adapter and with a 15 V / 3 A charger
(both at 2.60 A); Switch 1 powering the hub without a charger.
"""
import hashlib

from . import overlay
from .vl103_crc import crc16_usb, stored_and_computed

ASM = overlay.ASM
BASE_SHA = 'ed8ff56cdc6eafcf4e32fdd2e5371dfe8ba47317f2564dae3ae8eea1f4205c40'
HOOKS = (
    # pa_derive_pdos after the subtraction: LCALL fn_2bb7 (5 V rule) -> LJMP
    (0x342D, bytes.fromhex('12 2b b7'), bytes.fromhex('02 7b a0')),
    # patch 2's stub: MOV 14,#1E (3 W at 15 V / 3.00 A) -> MOV 14,#46 (7 W)
    (0x7B82, bytes.fromhex('75 14 1e'), bytes.fromhex('75 14 46')),
    # step 9's p_is_nintendo: JNB 03,p_yes -> LJMP
    (0x7860, bytes.fromhex('30 03 0c'), bytes.fromhex('02 7c 10')),
)
REGIONS = ((0x7BA0, 0x7C00), (0x7C10, 0x7C20))
ENTRIES = (0x7BA0, 0x7C10)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def build_candidate(base):
    if len(base) != 0x8000 or sha(base) != BASE_SHA:
        raise ValueError('requires the exact step 9 image')
    stored, computed = stored_and_computed(base)
    if stored != computed:
        raise ValueError('invalid base CRC')
    for at, old, new in HOOKS:
        if len(old) != len(new) or base[at:at + len(old)] != old:
            raise ValueError(f'power/identity hook mismatch at {at:04X}')
    for lo, hi in REGIONS:
        if base[lo:hi] != b'\xff' * (hi - lo):
            raise ValueError(f'CODE region {lo:04X} not erased')
    code = overlay.assemble('power_identity', REGIONS, ENTRIES)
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
        raise ValueError('unexpected power/identity footprint')
    stored, computed = stored_and_computed(image)
    if stored != computed:
        raise ValueError('candidate CRC mismatch')
    return image, {
        'experiment': 'vl103-power-identity',
        'base_sha256': BASE_SHA, 'output_sha256': sha(image),
        'source_sha256': sha((ASM / 'power_identity.asm').read_bytes()),
        'crc16_usb': f'0x{stored:04X}', 'overlay_bytes': len(code),
        'hooks': [{'offset': at, 'old': old.hex(), 'new': new.hex()} for at, old, new in HOOKS],
        'hardware_validated': 'Switch 1 and Switch 2 docking in HOS, official Switch 1 adapter and 15 V / 3 A charger',
        'changes': [{'offset': i, 'old': base[i], 'new': image[i]} for i in changed],
    }
