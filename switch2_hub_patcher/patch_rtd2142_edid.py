#!/usr/bin/env python3
"""RTD2142 EDID fixes for the Switch 2: 1440p60, and HDMI deep-colour blocks.

Layered on the HDR AVI image. The converter copies the monitor's EDID into its
own buffer and serves that to the source (it trims it to the buffer size and
fixes the base checksum). The three EDID finalisers (bank 2 A340 / EA29,
bank 5 A3xx) end with the final store through 20FF; the hooks run edid_fix
(bank 5) right after it. If the EDID has a 2560x1440 DTD at >= 61 Hz and none
at 59..61 Hz, the first free CTA DTD slot gets the monitor maker's own 1440p60
timing (Dell AW3426DWM HDMI EDID: 241.71 MHz, H 48/32/80, V 3/10/28) with the
faster DTD's image size, and the CTA checksum is recomputed.

Before that, hdmi_fix (bank 7) gives a DisplayPort-style EDID (digital, >= 10
bpc, no HDMI VSDB) an HDMI VSDB with DC_30bit (DC_36bit, DC_Y444 as the base
block allows) and an HF-VSDB (600 MHz): the Switch 2 takes deep colour, and so
HDR support, only from the HDMI block (the official dock converts to HDMI).

Offline only; never touches hardware. Hardware-tested on the hub's DP output
(Dell AW3426DWM): the Switch 2 offers 1440p at 60 and 120 Hz, and HDR.
"""
import hashlib

from . import overlay

BASE_SHA = 'f242d130c7a0947f75bc673eb6100160c3cdb8e1d2f5cb9d1a5dca5332a742f1'
EDID_FIX = 0xFD83
# (bank, address, original bytes, new bytes)
HOOKS = (
    (2, 0xA458, bytes.fromhex('02 20 ff'), bytes.fromhex('02 ff 00')),   # ljmp 20ff
    (2, 0xEA7D, bytes.fromhex('12 20 ff'), bytes.fromhex('12 ff 00')),   # lcall 20ff ; ret
    (5, 0xA512, bytes.fromhex('02 20 ff'), bytes.fromhex('02 fd 80')),   # ljmp 20ff
)
OVERLAYS = (
    # (bank, asm name, regions, entry points)
    (5, 'rtd2142_edid_1440p60', ((0xFD80, 0xFFF0),), (0xFD80, EDID_FIX)),
    (2, 'rtd2142_edid_bank2', ((0xFF00, 0xFF10),), (0xFF00,)),
    (7, 'rtd2142_edid_hdmi', ((0x8000, 0x8200),), (0x8000,)),
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def build(base):
    if len(base) != 0x200000 or sha(base) != BASE_SHA:
        raise ValueError('requires the exact HDR AVI RTD2142 image')
    image = bytearray(base)
    for bank, name, regions, entries in OVERLAYS:
        for lo, hi in regions:
            at = bank * 0x10000
            if base[at + lo:at + hi] != b'\xff' * (hi - lo):
                raise ValueError(f'bank {bank} region {lo:04X} not erased')
        for at, byte in overlay.assemble(name, regions, entries).items():
            image[bank * 0x10000 + at] = byte
    for bank, at, old, new in HOOKS:
        at += bank * 0x10000
        if base[at:at + len(old)] != old:
            raise ValueError(f'EDID hook mismatch at {at:06X}')
        image[at:at + len(new)] = new
    image = bytes(image)
    # the bank 2 stub calls edid_fix by address: it must be the routine's entry
    if image[5 * 0x10000 + 0xFD80:5 * 0x10000 + 0xFD83] != bytes.fromhex('12 20 ff') or \
            image[2 * 0x10000 + 0xFF03:2 * 0x10000 + 0xFF06] != bytes([0x90, EDID_FIX >> 8, EDID_FIX & 255]):
        raise ValueError('bank 5 entry layout changed')
    return image
