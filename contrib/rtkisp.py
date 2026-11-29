#!/usr/bin/env python3
"""Flash tool for the hub's Realtek RTD2142 over DisplayPort AUX (I2C-over-AUX).

Same ISP protocol as flashrom's realtek_mst_i2c_spi programmer (I2C address
0x4A, flash ID check, GPIO 88 write-protect strap), but robust against this
hub's AUX link:

- the chip's 128-byte page buffer is filled in 8-byte transfers: some longer
  I2C writes over AUX fail with EPROTO depending on their data, which made
  flashrom abort in the middle of a block;
- a failed transfer leaves the buffer's write pointer misaligned, so every
  later page would be programmed rotated; before each sector the tool programs
  one chunk, reads it back and realigns the pointer;
- only 4 KiB sectors that differ are erased and rewritten, and each one is read
  back and compared, up to 5 attempts.

The chip stays in ISP mode afterwards (its firmware is halted, the monitor goes
dark): unplug and replug the hub to boot the new firmware. Needs read/write
access to /dev/i2c-N (the DP connector's AUX bus), not root.

  contrib/rtkisp.py BUS probe
  contrib/rtkisp.py BUS read OUT.bin
  contrib/rtkisp.py BUS write IMAGE.bin

Find BUS with: ls -d /sys/class/drm/card*-DP-*/i2c-*  (the connector that is
"connected" with a monitor on the hub). Offline image checks (hashes) are the
patcher's job; this tool only moves bytes.
"""
import argparse
import fcntl
import os
import sys
import time

I2C_SLAVE = 0x0703
ADDR = 0x4A
MCU_MODE, DATA_PORT = 0x6F, 0x70
SECTOR = 0x1000
CHUNK = 128
FLASH_ID = bytes.fromhex('0b4015')       # XTX XT25F16B, 2 MiB
FLASH_SIZE = 0x200000


def log(*args):
    print(time.strftime('%H:%M:%S'), *args, flush=True)


class Isp:
    def __init__(self, bus):
        self.fd = os.open(f'/dev/i2c-{bus}', os.O_RDWR)
        fcntl.ioctl(self.fd, I2C_SLAVE, ADDR)

    def wr(self, reg, val):
        os.write(self.fd, bytes([reg, val]))

    def rd(self, reg):
        os.write(self.fd, bytes([reg]))
        return os.read(self.fd, 1)[0]

    def wait(self, reg, mask, target, tries=1000):
        v = None
        for _ in range(tries):
            v = self.rd(reg)
            if v & mask == target:
                return v
        raise TimeoutError(f'reg {reg:02x} & {mask:02x} != {target:02x} (last {v:02x})')

    def idx_wr(self, addr, val):
        self.wr(0xF4, 0x9F); self.wr(0xF5, addr >> 8); self.wr(0xF4, addr & 0xFF); self.wr(0xF5, val)

    def idx_rd(self, addr):
        self.wr(0xF4, 0x9F); self.wr(0xF5, addr >> 8); self.wr(0xF4, addr & 0xFF)
        return self.rd(0xF5)

    def enter_isp(self):
        self.wr(MCU_MODE, 0x80)
        self.wait(MCU_MODE, 0x80, 0x80)
        self.wr(0xF4, 0x9F); self.wr(0xF5, 0x06); self.wr(0xF4, 0xA0); self.wr(0xF5, 0x74)

    def wp_release(self):                     # GPIO 88 strap (flash WP#) high
        v = self.idx_rd(0x104F)
        self.idx_wr(0x104F, (v & 0xF0) | 0x01)
        v = self.idx_rd(0xFE3F)
        self.idx_wr(0xFE3F, (v & 0xFE) | 0x01)

    def spi(self, opcode, args=b'', readcnt=0, kind='read'):
        ctrl = (len(args) << 3) | (readcnt << 1)
        ctrl |= {'read': 2 << 5, 'erase': (1 << 5) | (4 << 5)}[kind]
        self.wr(0x60, ctrl)
        self.wr(0x61, opcode)
        for i, b in enumerate(args):
            self.wr(0x64 + i, b)
        self.wr(0x60, ctrl | 1)
        self.wait(0x60, 0x01, 0)
        return bytes(self.rd(0x67 + i) for i in range(readcnt))

    def rdsr(self):
        return self.spi(0x05, readcnt=1)[0]

    def rdid(self):
        return self.spi(0x9F, readcnt=3)

    def erase_sector(self, addr):
        self.spi(0x20, bytes([addr >> 16 & 255, addr >> 8 & 255, addr & 255]), kind='erase')

    def map_page(self, addr):
        self.wr(0x64, addr >> 16 & 255); self.wr(0x65, addr >> 8 & 255); self.wr(0x66, addr & 255)

    def read(self, start, length):
        self.wr(0x60, 0x46); self.wr(0x61, 0x03)
        self.map_page(start - 1 & 0xFFFFFF)
        self.wr(0x6A, 0x03); self.wr(0x60, 0x47)
        self.wait(0x60, 0x01, 0)
        self.rd(DATA_PORT)                    # leading dummy byte
        out = bytearray()
        while len(out) < length:
            out += os.read(self.fd, min(CHUNK, length - len(out)))
        return bytes(out)

    def write_chunk(self, addr, data):
        """Program up to 128 bytes at addr; returns None or the failing step."""
        step = 'opcode'
        try:
            self.wr(0x6D, 0x02); self.wr(0x71, len(data) - 1)
            step = 'map page'; self.map_page(addr)
            step = 'wait buffer empty'; self.wait(MCU_MODE, 0x10, 0x10)
            step = 'data write'
            for off in range(0, len(data), 8):
                os.write(self.fd, bytes([DATA_PORT]) + data[off:off + 8])
            step = 'start write'; self.wr(MCU_MODE, 0xA0)
            step = 'wait write done'; self.wait(MCU_MODE, 0x20, 0)
            return None
        except (OSError, TimeoutError) as e:
            log(f'    chunk {addr:06x}: {step} failed: {e}')
            return step


def rotation(have, want):
    """r with have[i] == want[(i + r) % 128], or None."""
    for r in range(CHUNK):
        if all(have[i] == want[(i + r) % CHUNK] for i in range(CHUNK)):
            return r
    return None


def align(isp, sec, want):
    """Program the sector's first chunk, read it back and pad the page buffer's
    write pointer back to 0 if the data came out rotated."""
    isp.erase_sector(sec)
    first = want[:CHUNK]
    if isp.write_chunk(sec, first):
        return False
    r = rotation(isp.read(sec, CHUNK), first)
    if r is None:
        log(f'    {sec:06x}: first chunk read back wrong')
        return False
    pointer = (-r) % CHUNK
    if pointer:
        pad = (CHUNK - pointer) % CHUNK
        log(f'    buffer write pointer was {pointer}, padding {pad} bytes')
        for off in range(0, pad, 8):
            os.write(isp.fd, bytes([DATA_PORT]) + b'\xff' * min(8, pad - off))
    return True


def write_image(isp, image):
    bad, rewritten = [], 0
    for sec in range(0, len(image), SECTOR):
        want = image[sec:sec + SECTOR]
        for attempt in range(1, 6):
            try:
                have = isp.read(sec, SECTOR)
            except (OSError, TimeoutError) as e:
                log(f'  {sec:06x}: read failed ({e}), retrying')
                time.sleep(0.2)
                continue
            if have == want:
                break
            log(f'  {sec:06x}: differs ({sum(a != b for a, b in zip(have, want))} bytes), '
                f'erase + write, attempt {attempt}')
            rewritten += attempt == 1
            try:
                if not align(isp, sec, want):
                    time.sleep(0.2)
                    continue
                isp.erase_sector(sec)
            except (OSError, TimeoutError) as e:
                log(f'    erase failed: {e}')
                time.sleep(0.2)
                continue
            for off in range(0, SECTOR, CHUNK):
                chunk = want[off:off + CHUNK]
                if chunk == b'\xff' * CHUNK:
                    continue
                for t in range(5):
                    if isp.write_chunk(sec + off, chunk) is None:
                        break
                    time.sleep(0.05 * (t + 1))
        else:
            log(f'  {sec:06x}: STILL DIFFERENT after 5 attempts')
            bad.append(sec)
    return bad, rewritten


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('bus', type=int, help='I2C bus number of the hub\'s DP AUX channel')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('probe', help='enter ISP mode and show the flash ID')
    r = sub.add_parser('read', help='dump the whole flash')
    r.add_argument('out')
    w = sub.add_parser('write', help='write a 2 MiB image (only differing sectors)')
    w.add_argument('image')
    args = ap.parse_args()

    image = None
    if args.cmd == 'write':
        image = open(args.image, 'rb').read()
        if len(image) != FLASH_SIZE:
            sys.exit(f'{args.image}: {len(image)} bytes, expected {FLASH_SIZE}')

    isp = Isp(args.bus)
    try:
        mode = isp.rd(MCU_MODE)
    except OSError as e:
        sys.exit(f'no answer from the RTD2142 on bus {args.bus} ({e.strerror})')
    if not mode & 0x80:
        isp.enter_isp()
    isp.wp_release()
    flash_id, status = isp.rdid(), isp.rdsr()
    log(f'ISP mode (MCU_MODE 0x{isp.rd(MCU_MODE):02x}), flash ID {flash_id.hex()}, status 0x{status:02x}')
    if flash_id != FLASH_ID:
        sys.exit(f'unexpected flash ID {flash_id.hex()} (expected {FLASH_ID.hex()}, XT25F16B)')
    if status & 0x9C:
        sys.exit(f'flash status 0x{status:02x}: block protection set, not writing')

    if args.cmd == 'probe':
        log('first bytes', isp.read(0, 16).hex(' '))
    elif args.cmd == 'read':
        with open(args.out, 'wb') as f:
            for sec in range(0, FLASH_SIZE, SECTOR):
                f.write(isp.read(sec, SECTOR))
                if sec % 0x40000 == 0:
                    log(f'  {sec:06x}')
        log(f'wrote {args.out}')
    else:
        bad, rewritten = write_image(isp, image)
        if bad:
            sys.exit(f'FAILED sectors: {[hex(b) for b in bad]} (chip still in ISP mode: run again, '
                     'do not unplug)')
        log(f'all sectors verified ({rewritten} rewritten)')
    log('the chip is in ISP mode: unplug and replug the hub to run the firmware')


if __name__ == '__main__':
    main()
