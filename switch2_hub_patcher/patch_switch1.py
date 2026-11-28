#!/usr/bin/env python3
"""Switch 1 dock personality for PD 2.0 partners, layered on the exact v7 image.

The Switch 1 is PD 2.0 and the Switch 2 is PD 3.0; the partner's PD revision
selects which dock the hub presents. PD 3.0 behaviour is unchanged.

PD 2.0 partners get, following the Switch 1 PD driver (bm92txx):
- Discover Identity PID 0x2003 (Nintendo dock); type AMA and VID 057E as before
- the DP mode VDO's pin assignments also in the receptacle byte
- the official dock's Nintendo command set (its MCU firmware 0x02590610,
  decompiled from the Switchbrew dump): LED 0x01, DP2HDMI fw 0x06, PDC-H fw
  0x0B, PDC-A fw 0x10, device state 0x16, MCU fw 0x18 (NDO 3), DP signal 0x1C,
  hub reset 0x1E, hub control 0x20 (NDO 2); the version values are the ones
  HOS recorded from an official dock (CradleFirmwareInfo in an error report)
- as power source, Discover SVIDs like the dock: NDO 2, 057EFF01
The Switch 2 command format is now accepted only from PD 3.0 partners.

Offline only; never talks to a device. Hardware-tested with step 8: Switch 1
TV mode in HOS (system 23.0.1) and under Linux; Switch 2 docking.
"""
import hashlib

from . import overlay
from .vl103_crc import crc16_usb, stored_and_computed

ASM = overlay.ASM
BASE_SHA = '6b5b0eff3e72be89b1b226739face9194f2ec30812b8c1fda5346cae90f4888e'
PID_CONSTANT = 0x7C02
PID = bytes.fromhex('03 20')                     # 0x2003, little-endian
HOOKS = (
    # Discover Identity (PD 2.0 path): PID reads from the new constant
    (0x255D, bytes.fromhex('90 10 09'), bytes.fromhex('90 7c 02')),
    (0x2566, bytes.fromhex('90 10 0a'), bytes.fromhex('90 7c 03')),
    # DP Discover Modes reply: MOV A,4B + JNB opcode -> LJMP s1_dp_modes
    (0x264D, bytes.fromhex('e5 4b 30'), bytes.fromhex('02 77 00')),
    # proprietary_validate: CJNE A,#1,reject -> LJMP s1_validate
    (0x7204, bytes.fromhex('b4 01 22'), bytes.fromhex('02 77 40')),
    # build_reply: MOV A,R0 ; ORL A,#40 -> LJMP s1_build
    (0x7416, bytes.fromhex('e8 44 40'), bytes.fromhex('02 78 00')),
    # Discover SVIDs reply: MOV A,4B + JNB opcode -> LJMP s1_svids
    (0x25FF, bytes.fromhex('e5 4b 30'), bytes.fromhex('02 76 20')),
)
REGIONS = ((0x7620, 0x7660), (0x7700, 0x7740), (0x7740, 0x7800), (0x7800, 0x7840),
           (0x7A60, 0x7B00))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def assemble():
    return overlay.assemble('switch1_dock', REGIONS, (0x7620, 0x7700, 0x7740, 0x7800, 0x7A60))


def build_candidate(base):
    if len(base) != 0x8000 or sha(base) != BASE_SHA:
        raise ValueError('requires the exact v7 (query 04/06) image')
    stored, computed = stored_and_computed(base)
    if stored != computed:
        raise ValueError('invalid base CRC')
    for at, old, new in HOOKS:
        if len(old) != len(new) or base[at:at + len(old)] != old:
            raise ValueError(f'Switch 1 hook mismatch at {at:04X}')
    if base[PID_CONSTANT:PID_CONSTANT + 2] != b'\xff\xff':
        raise ValueError('PID constant cave not erased')
    for lo, hi in REGIONS:
        if base[lo:hi] != b'\xff' * (hi - lo):
            raise ValueError(f'Switch 1 CODE region {lo:04X} not erased')
    code = assemble()
    image = bytearray(base)
    for at, _, new in HOOKS:
        image[at:at + len(new)] = new
    image[PID_CONSTANT:PID_CONSTANT + 2] = PID
    for at, byte in code.items():
        image[at] = byte
    image[-2:] = crc16_usb(image[:-2]).to_bytes(2, 'little')
    image = bytes(image)
    changed = [i for i, (a, b) in enumerate(zip(base, image)) if a != b]
    allowed = set(code) | {PID_CONSTANT, PID_CONSTANT + 1, 0x7FFE, 0x7FFF}
    for at, old, _ in HOOKS:
        allowed.update(range(at, at + len(old)))
    if not set(changed) <= allowed:
        raise ValueError('unexpected Switch 1 footprint')
    stored, computed = stored_and_computed(image)
    if stored != computed:
        raise ValueError('candidate CRC mismatch')
    return image, {
        'experiment': 'vl103-switch1-dock-pd2',
        'base_sha256': BASE_SHA, 'output_sha256': sha(image),
        'source_sha256': sha((ASM / 'switch1_dock.asm').read_bytes()),
        'crc16_usb': f'0x{stored:04X}', 'overlay_bytes': len(code),
        'hooks': [{'offset': at, 'old': old.hex(), 'new': new.hex()} for at, old, new in HOOKS],
        'hardware_validated': 'Switch 1 TV mode (HOS 23.0.1, Linux) and Switch 2 docking',
        'changes': [{'offset': i, 'old': base[i], 'new': image[i]} for i in changed],
    }
