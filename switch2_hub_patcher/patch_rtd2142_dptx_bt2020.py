#!/usr/bin/env python3
"""RTD2142 DP output: BT.2020 colorimetry when PQ/HLG HDR metadata is present.

Layered on the EDID image. The DP output (TX1) sends colorimetry in a VSC SDP
only when the parsed input colorimetry index (DF2F bits 6:3) is 0x0D (BT.2020);
the Switch 2's BT.2020 is not parsed as such, so its HDR looked washed out on
the hub's DP output. With PQ/HLG metadata present in input context 1 (the HDMI
patch's trigger) or context 3 (the DP output's: E36C / DCDF), both readers of the index (getter 56B2 and the VSC decision
at 9FAA) see 0x0D, and the VSC payload builder (bank 1 91F2) reads the extended
colorimetry index DF2E as BT.2020 (6 for RGB, 14 for YCbCr), so DB16 says
BT.2020 instead of what the console sent. Register roles from the RTD2172 Realtek tool database
(via doublegate/switch2-hub-patcher research notes) and this firmware.

Offline only; never touches hardware. Hardware-tested: Switch 2 HDR on the hub's
DP output (Dell AW3426DWM) has correct colours; a PC's HDR is unchanged.
"""
import hashlib

from . import overlay

BASE_SHA = 'c398eab4a7d12ea3df061db11277472b7cd7dc8322d87c631d3b575388acd17e'
BANK = 2
REGIONS = ((0xFF10, 0xFF80),)
ENTRIES = (0xFF10, 0xFF18)
# (bank-2 address, original bytes, new bytes)
HOOKS = (
    (0x56B2, bytes.fromhex('90 df 2f'), bytes.fromhex('02 ff 10')),        # ljmp dptx_index
    (0x9FAA, bytes.fromhex('90 df 2f e0'), bytes.fromhex('12 ff 18 00')),  # lcall dptx_byte; nop
)


BANK1_REGIONS = ((0xFF00, 0xFF80),)
BANK1_HOOK = (0x9241, bytes.fromhex('90 df 2e e0'), bytes.fromhex('12 ff 00 00'))   # lcall; nop


def build(base):
    if len(base) != 0x200000 or hashlib.sha256(base).hexdigest() != BASE_SHA:
        raise ValueError('requires the exact EDID RTD2142 image')
    at0 = BANK * 0x10000
    for lo, hi in REGIONS:
        if base[at0 + lo:at0 + hi] != b'\xff' * (hi - lo):
            raise ValueError(f'bank 2 region {lo:04X} not erased')
    image = bytearray(base)
    for at, byte in overlay.assemble('rtd2142_dptx_bt2020', REGIONS, ENTRIES).items():
        image[at0 + at] = byte
    for at, old, new in HOOKS:
        if base[at0 + at:at0 + at + len(old)] != old:
            raise ValueError(f'DP colorimetry hook mismatch at {at:04X}')
        image[at0 + at:at0 + at + len(new)] = new
    if image[at0 + 0xFF10:at0 + 0xFF12] != bytes.fromhex('f1 18'):     # acall dptx_byte
        raise ValueError('entry layout changed')
    at1 = 0x10000
    for lo, hi in BANK1_REGIONS:
        if base[at1 + lo:at1 + hi] != b'\xff' * (hi - lo):
            raise ValueError(f'bank 1 region {lo:04X} not erased')
    for at, byte in overlay.assemble('rtd2142_dptx_bt2020_bank1', BANK1_REGIONS, (0xFF00,)).items():
        image[at1 + at] = byte
    at, old, new = BANK1_HOOK
    if base[at1 + at:at1 + at + 4] != old:
        raise ValueError('DF2E hook mismatch at bank 1 9241')
    image[at1 + at:at1 + at + 4] = new
    return bytes(image)
