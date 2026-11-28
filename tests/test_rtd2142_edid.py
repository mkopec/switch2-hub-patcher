"""RTD2142 1440p60 EDID rule, run in the 8051 emulator on the patched image.

Needs SDCC and S2HUB_RTD2142_DUMP (your own stock dump). The EDIDs are
synthetic; a reference model of the rule checks the firmware's result.
"""
import os
import random
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'reverse'))
from emu51 import CPU  # noqa: E402

HAVE_SDCC = shutil.which('sdas8051') and shutil.which('sdld')
SENTINEL = 0xFFF0
DELL_1440P60 = bytes.fromhex('6b5e00a0a0a0295030203a00' '000000' '00001a')


def dtd(ha, va, hb, vb, refresh, size=b'\x52\x4e\x21'):
    pclk = max(1, min(round((ha + hb) * (va + vb) * refresh / 10000), 0xFFFF))
    return bytes([pclk & 255, pclk >> 8, ha & 255, hb & 255, (ha >> 8) << 4 | hb >> 8,
                  va & 255, vb & 255, (va >> 8) << 4 | vb >> 8, 48, 32, 0x3a, 0]) + size + b'\x00\x00\x1a'


def edid(cta_dtds, base_dtd=None, d=4, ext=1, bpc_byte=0xb5, formats=0x18, blocks=b''):
    e = bytearray(256)
    e[0:8] = bytes.fromhex('00ffffffffffff00')
    e[8:10] = b'\x10\xac'
    e[0x12:0x15] = bytes([1, 4, bpc_byte])
    e[0x18] = formats
    e[0x36:0x48] = dtd(3440, 1440, 160, 41, 60)
    if base_dtd:
        e[0x48:0x5A] = base_dtd
    e[0x7E] = ext
    e[0x80:0x84] = bytes([2, 3, d, 0])
    e[0x84:0x84 + len(blocks)] = blocks
    off = 0x80 + d
    for t in cta_dtds:
        e[off:off + 18] = t
        off += 18
    e[0x7F] = (-sum(e[:0x7F])) & 255
    e[0xFF] = (-sum(e[0x80:0xFF])) & 255
    return e


def hdmi_model(e):
    """The HDMI deep-colour stage as documented in asm/rtd2142_edid_hdmi.asm."""
    e = bytearray(e)
    if e[0x7E] < 1 or e[0x80] != 2 or e[0x82] < 4:
        return e
    s = 0x80 + e[0x82]
    if s >= 0xEF or not e[0x14] & 0x80 or (e[0x14] & 0x70) < 0x30:
        return e
    flags = 0x30 if (e[0x14] & 0x70) >= 0x40 else 0x10
    if e[0x18] & 0x08:
        flags |= 0x08
    i = 0x84
    while i < s:
        h = e[i]
        if h >> 5 == 3 and h & 31 >= 3 and e[i + 1:i + 4] == b'\x03\x0c\x00':
            return e
        i += 1 + (h & 31)
        if i > 0xFF:
            break
    if any(e[0xEF:0xFF]):
        return e
    e[s + 16:0xFF] = e[s:0xEF]
    e[s:s + 16] = bytes([0x67, 3, 0x0c, 0, 0x10, 0, flags, 0x44, 0x67, 0xd8, 0x5d, 0xc4, 1, 0x78, 0x80, 0])
    e[0x82] += 16
    e[0xFF] = (-sum(e[0x80:0xFF])) & 255
    return e


def model(e):
    """Both stages: HDMI deep-colour blocks, then the 1440p60 rule
    (asm/rtd2142_edid_1440p60.asm)."""
    e = hdmi_model(e)
    if e[0x7E] < 1 or e[0x80] != 2 or e[0x82] < 4:
        return bytes(e)
    offs = [o for o in (0x36, 0x48, 0x5A, 0x6C) if e[o] | e[o + 1]]
    o = 0x80 + e[0x82]
    while o + 18 <= 0xFF and (e[o] | e[o + 1]):
        offs.append(o)
        o += 18
    faster = sixty = False
    size = bytes(3)
    for o in offs:
        ha = e[o + 2] | (e[o + 4] & 0xF0) << 4
        va = e[o + 5] | (e[o + 7] & 0xF0) << 4
        if (ha, va) != (2560, 1440):
            continue
        tot = (ha + (e[o + 3] | (e[o + 4] & 15) << 8)) * (va + (e[o + 6] | (e[o + 7] & 15) << 8))
        x = (e[o] | e[o + 1] << 8) * 10000
        if x >= 61 * tot:
            faster, size = True, bytes(e[o + 12:o + 15])
        elif x >= 59 * tot:
            sixty = True
    if not faster or sixty:
        return bytes(e)
    o = 0x80 + e[0x82]
    while o + 18 <= 0xFF and (e[o] | e[o + 1]):
        o += 18
    if o + 18 > 0xFF or any(e[o:o + 18]):
        return bytes(e)
    e[o:o + 18] = DELL_1440P60
    e[o + 12:o + 15] = size
    e[0xFF] = (-sum(e[0x80:0xFF])) & 255
    return bytes(e)


@unittest.skipUnless(HAVE_SDCC, 'SDCC (sdas8051/sdld) not installed')
class EdidRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.environ.get('S2HUB_RTD2142_DUMP')
        if not path:
            raise unittest.SkipTest('S2HUB_RTD2142_DUMP not set')
        from switch2_hub_patcher import pipeline
        image = pipeline.patch_rtd2142(Path(path).read_bytes(), log=lambda _: None)
        cls.banks = [image[b * 0x10000:(b + 1) * 0x10000] for b in range(8)]

    def run_hook(self, e, bank=5, entry=0xFD80, buf=0xC600, sp=0x90):
        """Enter the hook as the finaliser does: DPTR = 7F, A = base checksum,
        R3:R2:R1 = buffer. The bank 2 stub goes through the firmware's real
        bank 5 trampoline (the emulator swaps code banks on writes to FFFF)."""
        cpu = CPU(self.banks[bank])
        cpu.iram[0x51] = bank

        def on_xwrite(c, addr, v):
            if addr == 0xFFFF:
                c.code = bytearray(self.banks[v & 7])
                c._dec = {}
        cpu.on_xwrite = on_xwrite
        e = bytearray(e)
        checksum, e[0x7F] = e[0x7F], 0x55
        cpu.xdata[buf:buf + len(e)] = e
        for i in range(8, 256):
            cpu.iram[i] = (i * 7 + 3) & 255
        cpu.iram[0x51] = bank
        before = bytes(cpu.iram)
        cpu.sfr[0x81] = sp
        cpu.setr(1, buf & 255)
        cpu.setr(2, buf >> 8)
        cpu.setr(3, 1)
        cpu.setr(7, 0x5A)
        cpu.dptr, cpu.a = 0x007F, checksum
        cpu.push(SENTINEL & 255)
        cpu.push(SENTINEL >> 8)
        cpu.pc = entry
        for _ in range(300000):
            if cpu.pc == SENTINEL:
                break
            cpu.step()
        else:
            self.fail(f'no return (pc {cpu.pc:04X})')
        self.assertEqual(cpu.sfr[0x81], sp)
        self.assertEqual(cpu.r(7), 0x5A)
        self.assertEqual(cpu.code, bytearray(self.banks[bank]), 'caller bank not restored')
        outside = [i for i in range(8, 256) if cpu.iram[i] != before[i]
                   and not sp - 1 <= i <= sp + 64 and i != 0x51]
        self.assertEqual(outside, [], 'IRAM changed outside the stack frame')
        return bytes(cpu.xdata[buf:buf + len(e)])

    def test_adds_dell_1440p60_after_faster_1440p(self):
        e = edid([dtd(2560, 1440, 160, 82, 120)])
        got = self.run_hook(e)
        self.assertEqual(got[0x84:0x94], bytes.fromhex('6703 0c00 1000 1844 67d8 5dc4 0178 8000'))
        self.assertEqual(got[0x82], 4 + 16)
        self.assertEqual(got[0xA6:0xB8], DELL_1440P60[:12] + b'\x52\x4e\x21' + DELL_1440P60[15:])
        self.assertEqual(got, model(e))
        self.assertEqual(sum(got[:128]) & 255, 0)
        self.assertEqual(sum(got[128:]) & 255, 0)
        self.assertEqual(self.run_hook(got), got, 'idempotent')

    def test_bank2_stub_through_trampoline(self):
        e = edid([dtd(2560, 1440, 160, 82, 144)], d=20)
        self.assertEqual(self.run_hook(e, bank=2, entry=0xFF00), model(e))
        self.assertNotEqual(model(e), bytes(e))

    def test_no_1440p60_added(self):
        # (8 bpc fixtures: the HDMI stage leaves these alone too)
        cases = {
            'already has 1440p60': edid([dtd(2560, 1440, 160, 82, 120), dtd(2560, 1440, 160, 41, 60)], bpc_byte=0xa5),
            'only 1440p60 (CVT, not reduced blanking)': edid([dtd(2560, 1440, 928, 52, 59.96)], bpc_byte=0xa5),
            'no 1440p': edid([dtd(1920, 1080, 280, 45, 120)], bpc_byte=0xa5),
            'no extension': edid([dtd(2560, 1440, 160, 82, 120)], ext=0),
            'DTD list full': edid([dtd(2560, 1440, 160, 82, 120)] + [dtd(1920, 1080, 280, 45, 60)] * 6),
        }
        for name, e in cases.items():
            with self.subTest(name):
                self.assertEqual(self.run_hook(e), bytes(e))

    def test_hdmi_blocks(self):
        vsdb = bytes.fromhex('6503 0c00 1000')                         # an HDMI monitor's own block
        cases = {   # name: (EDID, expected VSDB deep-colour flags or None = unchanged)
            '10 bpc, 4:4:4': (edid([], d=4), 0x18),
            '12 bpc, RGB only': (edid([], bpc_byte=0xc5, formats=0x00), 0x30),
            '8 bpc': (edid([], bpc_byte=0xa5), None),
            'analog': (edid([], bpc_byte=0x05), None),
            'already HDMI': (edid([], d=4 + len(vsdb), blocks=vsdb), None),
            'no room': (edid([dtd(1920, 1080, 280, 45, 60)] * 6, d=20), None),
        }
        for name, (e, flags) in cases.items():
            with self.subTest(name):
                got = self.run_hook(e)
                self.assertEqual(got, model(e))
                if flags is None:
                    self.assertEqual(got, bytes(e))
                else:
                    self.assertEqual(got[0x80 + e[0x82] + 6], flags)
                    self.assertEqual(got[0x80 + e[0x82] + 16:0xFF], e[0x80 + e[0x82]:0xEF])

    def test_128_byte_buffer(self):
        e = edid([])[:128]
        e[0x7E] = 0
        e[0x7F] = (-sum(e[:0x7F])) & 255
        self.assertEqual(self.run_hook(e, buf=0xC500), bytes(e))

    def test_matches_model(self):
        rnd = random.Random(1)
        for n in range(150):
            d = rnd.choice([4, 20, 60, 100])
            ts = []
            for _ in range(rnd.randint(0, 7)):
                if rnd.random() < 0.7:
                    ts.append(dtd(2560, 1440, rnd.choice([160, 280, 400]), rnd.choice([41, 50, 77]),
                                  rnd.choice([30, 50, 58.5, 59.94, 60, 61, 75, 100, 120, 144, 165])))
                else:
                    ts.append(dtd(rnd.choice([1920, 3440]), rnd.choice([1080, 1440]), 280, 45, 60))
            ts = ts[:(0xFF - 0x80 - d) // 18]
            base = dtd(2560, 1440, 160, 41, rnd.choice([60, 120])) if rnd.random() < 0.3 else None
            e = edid(ts, base, d)
            with self.subTest(n=n):
                self.assertEqual(self.run_hook(e), model(e))


if __name__ == '__main__':
    unittest.main()
