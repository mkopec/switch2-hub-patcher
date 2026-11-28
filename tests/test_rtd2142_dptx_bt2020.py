"""RTD2142 DP output colorimetry index override, in the 8051 emulator.

Needs SDCC and S2HUB_RTD2142_DUMP (your own stock dump).
"""
import os
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'reverse'))
from emu51 import CPU  # noqa: E402

HAVE_SDCC = shutil.which('sdas8051') and shutil.which('sdld')
SENTINEL = 0xFFF0
INDEX = 0xDF2F           # colorimetry index in bits 6:3
FLAGS, EOTF = 0xE362, 0xDD9F


@unittest.skipUnless(HAVE_SDCC, 'SDCC (sdas8051/sdld) not installed')
class DptxColorimetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.environ.get('S2HUB_RTD2142_DUMP')
        if not path:
            raise unittest.SkipTest('S2HUB_RTD2142_DUMP not set')
        from switch2_hub_patcher import pipeline
        image = pipeline.patch_rtd2142(Path(path).read_bytes(), log=lambda _: None)
        cls.bank2 = image[0x20000:0x30000]
        cls.bank1 = image[0x10000:0x20000]

    def call(self, entry, df2f, flags, eotf, bank=2, extra=None, dptr=INDEX, keep=INDEX):
        cpu = CPU(self.bank1 if bank == 1 else self.bank2)
        cpu.xdata[INDEX], cpu.xdata[FLAGS], cpu.xdata[EOTF] = df2f, flags, eotf
        for a, v in (extra or {}).items():
            cpu.xdata[a] = v
        cpu.sfr[0x81] = 0x80
        cpu.push(SENTINEL & 255)
        cpu.push(SENTINEL >> 8)
        cpu.pc = entry
        for _ in range(200):
            if cpu.pc == SENTINEL:
                break
            cpu.step()
        else:
            self.fail('no return')
        self.assertEqual(cpu.dptr, dptr)
        self.assertEqual(cpu.xdata[INDEX], df2f, 'DF2F itself must not change')
        return cpu.a

    def test_hook_bytes(self):
        self.assertEqual(bytes(self.bank2[0x56B2:0x56B5]), bytes.fromhex('02 ff 10'))
        self.assertEqual(bytes(self.bank2[0x9FAA:0x9FAE]), bytes.fromhex('12 ff 18 00'))

    def test_index_forced_to_bt2020_under_pq_or_hlg(self):
        for eotf in (2, 3, 0xFA, 0xFB):                 # only bits 2:0 count
            for df2f in (0x00, 0x8F, 0x08, 0x68):
                with self.subTest(eotf=eotf, df2f=df2f):
                    self.assertEqual(self.call(0x56B2, df2f, 0x02, eotf), 0x0D)
                    self.assertEqual(self.call(0xFF18, df2f, 0x02, eotf), (df2f & 0x87) | 0x68)

    def test_index_unchanged_otherwise(self):
        for name, (flags, eotf) in {'SDR': (0x02, 0), 'traditional HDR gamma': (0x02, 1),
                                    'no metadata': (0x00, 2), 'other flag bits': (0xFD, 2)}.items():
            for df2f in (0x00, 0x8F, 0x08, 0x68):
                with self.subTest(name, df2f=df2f):
                    self.assertEqual(self.call(0x56B2, df2f, flags, eotf), (df2f >> 3) & 0x0F)
                    self.assertEqual(self.call(0xFF18, df2f, flags, eotf), df2f)


    def ext(self, df2d, df2e, flags, eotf):
        a = self.call(0xFF00, 0, flags, eotf, bank=1, extra={0xDF2D: df2d, 0xDF2E: df2e}, dptr=0xDF2E)
        return a

    def test_vsc_payload_index(self):
        self.assertEqual(bytes(self.bank1[0x9241:0x9245]), bytes.fromhex('12 ff 00 00'))
        for eotf in (2, 3):
            with self.subTest(eotf=eotf):
                self.assertEqual(self.ext(0x00, 0x01, 0x02, eotf), 6)     # RGB -> BT.2020 RGB
                self.assertEqual(self.ext(0xF8, 0x00, 0x02, eotf), 6)     # only bits 2:0 count
                for enc in (1, 2, 3):                                     # YCbCr 4:2:2/4:4:4/4:2:0
                    self.assertEqual(self.ext(enc, 0x09, 0x02, eotf), 14)
                for enc in (5, 6):                                        # Y-only, RAW: as sent
                    self.assertEqual(self.ext(enc, 0x09, 0x02, eotf), 0x09)
        for flags, eotf in ((0x02, 0), (0x00, 2)):                        # SDR, no metadata
            self.assertEqual(self.ext(0x00, 0x01, flags, eotf), 0x01)
            self.assertEqual(self.ext(0x02, 0x09, flags, eotf), 0x09)


    def test_context_3_trigger(self):
        """The DP output's HDR state lives in input context 3 (E36C / DCDF): live
        reads with a PC sending HDR showed E36C = 03, DCDF = 02, E362 = DD9F = 00."""
        ctx3 = lambda flags, eotf: {0xE36C: flags, 0xDCDF: eotf}
        for eotf in (2, 3):
            with self.subTest(eotf=eotf):
                self.assertEqual(self.call(0x56B2, 0x00, 0, 0, extra=ctx3(0x03, eotf)), 0x0D)
                self.assertEqual(self.call(0xFF18, 0x01, 0, 0, extra=ctx3(0x03, eotf)), 0x69)
                a = self.call(0xFF00, 0, 0, 0, bank=1, dptr=0xDF2E,
                              extra={**ctx3(0x03, eotf), 0xDF2D: 0x40, 0xDF2E: 0x00})
                self.assertEqual(a, 6)
        for name, state in {'ctx3 SDR': ctx3(0x03, 0), 'ctx3 flag clear': ctx3(0x01, 2)}.items():
            with self.subTest(name):
                self.assertEqual(self.call(0x56B2, 0x08, 0, 0, extra=state), 0x01)
                a = self.call(0xFF00, 0, 0, 0, bank=1, dptr=0xDF2E,
                              extra={**state, 0xDF2D: 0x40, 0xDF2E: 0x00})
                self.assertEqual(a, 0)


if __name__ == '__main__':
    unittest.main()
