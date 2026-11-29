#!/usr/bin/env python3
"""Read-only live view of the RTD2142's RAM/registers while its firmware runs.

Uses the firmware's own debug interface at I2C address 0x35 over DP AUX
(protocol decoded by doublegate/switch2-hub-patcher, rtddbg.py):
  55 00 enter debug mode, 01 hi set the address high byte,
  3A lo read XDATA[hi:lo] (then an I2C read returns it), 2F 00 leave.
A self-check (FF23 must read 0x6A) runs first. Each value is read until two
reads agree, because a reply can lag one read behind. Nothing is written to the
chip except these debug-mode commands; the picture keeps running.

  contrib/rtkpeek.py BUS            the DP output colour/HDR state
  contrib/rtkpeek.py BUS E36C DCDF  any XDATA addresses (hex)
"""
import fcntl
import os
import sys
import time

DEFAULT = {
    0xE362: 'input context 1 HDR flags (bit 1 = metadata present)',
    0xDD9F: 'input context 1 HDR EOTF (& 7: 0 SDR, 2 PQ, 3 HLG)',
    0xE36C: 'input context 3 HDR flags (the DP output\'s)',
    0xDCDF: 'input context 3 HDR EOTF',
    0xDF2F: 'DP TX colorimetry index (bits 6:3; 0x0D = BT.2020 / extended)',
    0xDF2E: 'DP TX extended colorimetry (6 = BT.2020 RGB, 14 = BT.2020 YCbCr)',
    0xDF2D: 'DP TX pixel encoding (bits 2:0)',
    0xDF25: 'DP TX flags (bit 6 = sink takes colorimetry in VSC SDP)',
    0xBBB6: 'DP TX MSA MISC1 (bit 6 = colorimetry in VSC SDP)',
    0xBC00: 'DP TX SEC_FUNCTION_CTRL (bit 7 VSC SDP, bit 5 HDR SDP)',
    0xE3EB: 'staged VSC DB16 (pixel encoding << 4 | colorimetry)',
}


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    fd = os.open(f'/dev/i2c-{int(sys.argv[1])}', os.O_RDWR)
    fcntl.ioctl(fd, 0x0703, 0x35)

    def send(cmd, val):
        os.write(fd, bytes([cmd, val]))
        time.sleep(0.005)                 # the firmware's main loop executes it

    def read1(addr):
        send(0x01, addr >> 8)
        send(0x3A, addr & 0xFF)
        os.write(fd, bytes([0x3A]))
        return os.read(fd, 1)[0]

    def read(addr):
        prev = read1(addr)
        for _ in range(5):
            v = read1(addr)
            if v == prev:
                return v
            prev = v
        raise SystemExit(f'{addr:04X}: reads do not settle')

    addresses = [int(a, 16) for a in sys.argv[2:]] or list(DEFAULT)
    send(0x55, 0)
    try:
        check = read(0xFF23)
        if check != 0x6A:
            sys.exit(f'debug interface self-check failed (FF23 = {check:#04x}, expected 0x6a)')
        for a in addresses:
            print(f'{a:04X} = {read(a):02x}  {DEFAULT.get(a, "")}')
    finally:
        send(0x2F, 0)


if __name__ == '__main__':
    main()
