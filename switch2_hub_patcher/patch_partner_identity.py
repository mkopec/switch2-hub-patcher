#!/usr/bin/env python3
"""Nintendo identity only for Nintendo partners. Layered on step 8.

For PD 3.0 partners the hub asks first: once per connection, while it is
the source and DFP in Src_Ready, it sends Discover Identity and waits for the
result itself (a failed request leaves it in Src_Ready). The stock receive path
stores the ACK (partner VID at X:28F3). Only a partner VID of 057E gets the
official Switch 2 dock identity (patch 4); anyone else, or a partner that did
not answer, gets the stock identity (VID 2109, PID 0103).
PD 2.0 partners are not asked and keep step 8's identity (VID 057E; as source
the Switch 1 dock): the Switch 1 swaps data roles right after PS_RDY, and
asking it left the hub unanswered on hardware.

Offline only; never talks to a device. Hardware-tested: Switch 1 TV mode in
HOS and Linux (third-party charger), Switch 2 docking.
"""
import hashlib

from . import overlay
from .vl103_crc import crc16_usb, stored_and_computed

ASM = overlay.ASM
BASE_SHA = '858e8c8e582a87d6282f220b3ce8877057d11b97b9528a4cb772fb57c15a1c25'
HOOKS = (
    # pa_pe_source Src_Ready idle: MOV DPTR,#2B82 -> LJMP p_ask
    (0x18E8, bytes.fromhex('90 2b 82'), bytes.fromhex('02 78 80')),
    # Discover Identity entry (patch 4's LJMP 7C40) -> LJMP p_identity
    (0x251F, bytes.fromhex('02 7c 40'), bytes.fromhex('02 79 00')),
    # VID reads (patch 3): MOV DPTR,#7C00/7C01 -> LJMP p_vid_lo/hi
    (0x2539, bytes.fromhex('90 7c 00'), bytes.fromhex('02 79 10')),
    (0x2542, bytes.fromhex('90 7c 01'), bytes.fromhex('02 79 20')),
    # step 8's PID low byte and identity tail: MOV DPTR,#1009/100A -> LJMP
    (0x7840, bytes.fromhex('90 10 09'), bytes.fromhex('02 79 30')),
    (0x7B00, bytes.fromhex('90 10 0a'), bytes.fromhex('02 79 60')),
    # pa_pd_reset veneer: CLR 45 ; CLR A -> LJMP p_reset
    (0x7A00, bytes.fromhex('c2 45 e4'), bytes.fromhex('02 79 90')),
    # boot veneer: CLR 45 + LJMP opcode -> LJMP p_boot
    (0x7A10, bytes.fromhex('c2 45 02'), bytes.fromhex('02 79 40')),
)
REGIONS = ((0x7860, 0x79A0),)
ENTRIES = (0x7860, 0x7880, 0x7900, 0x7910, 0x7920, 0x7930, 0x7940, 0x7960, 0x7990)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def build_candidate(base):
    if len(base) != 0x8000 or sha(base) != BASE_SHA:
        raise ValueError('requires the exact step 8 image')
    stored, computed = stored_and_computed(base)
    if stored != computed:
        raise ValueError('invalid base CRC')
    for at, old, new in HOOKS:
        if len(old) != len(new) or base[at:at + len(old)] != old:
            raise ValueError(f'partner identity hook mismatch at {at:04X}')
    for lo, hi in REGIONS:
        if base[lo:hi] != b'\xff' * (hi - lo):
            raise ValueError(f'CODE region {lo:04X} not erased')
    code = overlay.assemble('partner_identity', REGIONS, ENTRIES)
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
        raise ValueError('unexpected partner identity footprint')
    stored, computed = stored_and_computed(image)
    if stored != computed:
        raise ValueError('candidate CRC mismatch')
    return image, {
        'experiment': 'vl103-partner-identity',
        'base_sha256': BASE_SHA, 'output_sha256': sha(image),
        'source_sha256': sha((ASM / 'partner_identity.asm').read_bytes()),
        'crc16_usb': f'0x{stored:04X}', 'overlay_bytes': len(code),
        'hooks': [{'offset': at, 'old': old.hex(), 'new': new.hex()} for at, old, new in HOOKS],
        'hardware_validated': 'Switch 1 TV mode (HOS, Linux) and Switch 2 docking',
        'changes': [{'offset': i, 'old': base[i], 'new': image[i]} for i in changed],
    }
