#!/usr/bin/env python3
"""Switch 1: HPD pulse on "DP signal off / on" (Nintendo command 0x1C). Layered
on step 10.

After waking from sleep the Switch 1 toggles the dock's DP signal (command
0x1C, off then on) and expects the hot-plug event an official dock produces;
without it there was no picture after wake until the hub was replugged. The
hub now reports HPD low on "off" and HPD high on "on" (after the low one) in
DP Attention messages, through the stock Attention code. Bit 0x47 holds the
pending "on"; it is cleared on pa_pd_reset and at boot.

Offline only; never talks to a device. Hardware-tested: a Switch 1 docked on the
hub shows its picture again after sleep; Switch 2 docking unchanged.
"""
import hashlib

from . import overlay
from .vl103_crc import crc16_usb, stored_and_computed

BASE_SHA = 'c58387b0747997e470f99ab7a232f6b1fe02d052d55c3b663655b4aebbf46b93'
HOOKS = (
    # step 7's s1_reply: MOV A,#40 ; MOVX @DPTR,A -> LJMP s1_signal
    (0x7A60, bytes.fromhex('74 40 f0'), bytes.fromhex('02 73 00')),
    # step 9's p_ask_resume: MOV DPTR,#2B82 -> LJMP s1_hpd_pending
    (0x78F5, bytes.fromhex('90 2b 82'), bytes.fromhex('02 73 40')),
    # step 9's reset / boot veneers: CLR 45 + CLR opcode -> LJMP
    (0x7990, bytes.fromhex('c2 45 c2'), bytes.fromhex('02 73 68')),
    (0x7940, bytes.fromhex('c2 45 c2'), bytes.fromhex('02 73 74')),
)
REGIONS = ((0x7300, 0x7380),)
ENTRIES = (0x7300, 0x7340, 0x7368, 0x7374)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def build_candidate(base):
    if len(base) != 0x8000 or sha(base) != BASE_SHA:
        raise ValueError('requires the exact step 10 image')
    stored, computed = stored_and_computed(base)
    if stored != computed:
        raise ValueError('invalid base CRC')
    for at, old, new in HOOKS:
        if len(old) != len(new) or base[at:at + len(old)] != old:
            raise ValueError(f'Switch 1 HPD hook mismatch at {at:04X}')
    for lo, hi in REGIONS:
        if base[lo:hi] != b'\xff' * (hi - lo):
            raise ValueError(f'CODE region {lo:04X} not erased')
    code = overlay.assemble('switch1_hpd', REGIONS, ENTRIES)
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
        raise ValueError('unexpected Switch 1 HPD footprint')
    stored, computed = stored_and_computed(image)
    if stored != computed:
        raise ValueError('candidate CRC mismatch')
    return image, {
        'experiment': 'vl103-switch1-hpd',
        'base_sha256': BASE_SHA, 'output_sha256': sha(image),
        'source_sha256': sha((overlay.ASM / 'switch1_hpd.asm').read_bytes()),
        'crc16_usb': f'0x{stored:04X}', 'overlay_bytes': len(code),
        'hooks': [{'offset': at, 'old': old.hex(), 'new': new.hex()} for at, old, new in HOOKS],
        'hardware_validated': 'Switch 1 picture after sleep; Switch 2 docking unchanged',
        'changes': [{'offset': i, 'old': base[i], 'new': image[i]} for i in changed],
    }
