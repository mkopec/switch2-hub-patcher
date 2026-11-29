#!/usr/bin/env python3
"""Switch 2: HPD low on 23(1) (sleep), high again on the 3rd 20 poll after it
(wake). Layered on step 11.

Modelled on a third-party Switch 2 dock's firmware, which shuts its video side
down on 23(1) and restarts it on the next 20 poll. Raising HPD on the first
poll or on 23(0) made wakes alternate black / picture. The hub reports the change
to the console through step 11's Attention path; X:2BE0 remembers that HPD was
taken low for sleep, X:2BE1 counts polls; both are cleared on pa_pd_reset (and by main at boot).

Offline only; never talks to a device. Hardware-tested: Switch 2 wakes alternate
black / picture (step 11 alone: always black); Switch 1 sleep/wake and a laptop
unchanged.
"""
import hashlib

from . import overlay
from .vl103_crc import crc16_usb, stored_and_computed

BASE_SHA = '6b6803616ce97f6a5a8a7ade07955741e59d44e6ab574a552716ba54e1853dfd'
HOOKS = (
    # responder, command 0x20: SJMP expect2 -> AJMP s2_poll (7380)
    (0x7290, bytes.fromhex('80 3f'), bytes.fromhex('61 80')),
    # responder, command 0x23: SJMP expect3 -> AJMP s2_cmd23 (7390)
    (0x72B2, bytes.fromhex('80 14'), bytes.fromhex('61 90')),
    # step 11's reset veneer: LJMP 7994 -> LJMP s2_reset
    (0x736E, bytes.fromhex('02 79 94'), bytes.fromhex('02 73 f0')),
)
REGIONS = ((0x7380, 0x7400),)
ENTRIES = (0x7380, 0x7390, 0x73F0)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def build_candidate(base, name='switch2_sleep'):
    if len(base) != 0x8000 or sha(base) != BASE_SHA:
        raise ValueError('requires the exact step 11 image')
    stored, computed = stored_and_computed(base)
    if stored != computed:
        raise ValueError('invalid base CRC')
    for at, old, new in HOOKS:
        if len(old) != len(new) or base[at:at + len(old)] != old:
            raise ValueError(f'Switch 2 sleep hook mismatch at {at:04X}')
    for lo, hi in REGIONS:
        if base[lo:hi] != b'\xff' * (hi - lo):
            raise ValueError(f'CODE region {lo:04X} not erased')
    code = overlay.assemble(name, REGIONS, ENTRIES)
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
        raise ValueError('unexpected Switch 2 sleep footprint')
    stored, computed = stored_and_computed(image)
    if stored != computed:
        raise ValueError('candidate CRC mismatch')
    return image, {
        'experiment': 'vl103-switch2-sleep-hpd',
        'base_sha256': BASE_SHA, 'output_sha256': sha(image),
        'source_sha256': sha((overlay.ASM / f'{name}.asm').read_bytes()),
        'crc16_usb': f'0x{stored:04X}', 'overlay_bytes': len(code),
        'hooks': [{'offset': at, 'old': old.hex(), 'new': new.hex()} for at, old, new in HOOKS],
        'hardware_validated': 'Switch 2 picture on every other wake; Switch 1 and laptop unchanged',
        'changes': [{'offset': i, 'old': base[i], 'new': image[i]} for i in changed],
    }
