"""Switch 1 / Switch 2 dock personalities on the patched VL103 image, in the
emulator. Needs your own VL103 dump in S2HUB_VL103_DUMP and SDCC.

The requests are what the consoles send: the Switch 1 side follows the Switch 1
PD driver (bm92txx); the Switch 2 side follows the existing responder.
"""
import os
import shutil
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'reverse'))

from emu51 import CPU  # noqa: E402

HAVE_SDCC = all(shutil.which(t) for t in ('sdas8051', 'sdld'))
SENTINEL = 0xFFF0
PA_TX_START = 0x65D5
FALLBACK = 0x5D43                       # stock pa_src_ready_rx after the router


def vdm(*words):
    return b''.join(struct.pack('<I', w) for w in words)


@unittest.skipUnless(HAVE_SDCC, 'SDCC (sdas8051/sdld) not installed')
class PersonalityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.environ.get('S2HUB_VL103_DUMP')
        if not path:
            raise unittest.SkipTest('S2HUB_VL103_DUMP not set')
        from switch2_hub_patcher import pipeline
        cls.image = pipeline.patch_vl103(Path(path).read_bytes(), log=lambda _: None)

    def cpu(self, rev3):
        cpu = CPU(self.image)
        cpu.sfr[0x81] = 0xA1
        if rev3:
            cpu.iram[0x20] |= 0x08                # bit 03 pa_pd_rev3
        cpu.intercept = {PA_TX_START}
        cpu.sent = None

        def on_call(c, target):
            c.sent = bytes(c.xdata[0x1020:0x1040])
            return True
        cpu.on_call = on_call
        return cpu

    def run_until(self, cpu, entry, stops, max_steps=20000):
        cpu.push(SENTINEL & 0xFF)
        cpu.push(SENTINEL >> 8)
        cpu.pc = entry
        for _ in range(max_steps):
            if cpu.pc in stops or cpu.pc == SENTINEL:
                return cpu.pc
            cpu.step()
        self.fail(f'no stop after {max_steps} steps (pc {cpu.pc:04X})')

    def router(self, message, rev3, entered=True, setup=None):
        """Feed one received SOP VDM to the Src_Ready responder. Returns
        (reply bytes from 1020 or None, cpu)."""
        cpu = self.cpu(rev3)
        cpu.iram[0x42], cpu.iram[0x43] = 0x1D, 0x17      # Src_Ready
        cpu.iram[0x36] = 0x01                            # source, UFP
        cpu.iram[0x4B] = 0x10                            # message received
        cpu.iram[0x2C] = 0x2F                            # VDM
        cpu.iram[0x2B] = len(message) // 4               # NDO incl. header
        if entered:
            cpu.iram[0x28] |= 0x20                       # bit 45: mode entered
        cpu.xdata[0x28D1] = 0x01                         # transmitter idle
        cpu.xdata[0x28D3:0x28D3 + len(message)] = message
        if setup:
            setup(cpu)
        pc = self.run_until(cpu, 0x7000, {FALLBACK})
        if pc == FALLBACK:
            self.assertIsNone(cpu.sent)
            return None, cpu
        self.assertIsNotNone(cpu.sent, 'router returned without sending')
        return cpu.sent, cpu

    # ------------------------------------------------------------ Switch 1
    # The official Switch 1 dock's replies (its MCU firmware 0x02590610, and the
    # version values HOS recorded from it: CradleFirmwareInfo).
    DOCK_VDO2 = {0x01: 0, 0x06: 0x00181002, 0x0B: 0x00000C9A, 0x10: 0x00000C9A,
                 0x16: 0, 0x18: 0x02590610}

    def switch1_reply(self, cmd, status):
        """PD header (PD 2.0, UFP, source, Vendor_Defined) + reply VDOs."""
        ndo = 3 if cmd in self.DOCK_VDO2 else 2
        body = vdm(0x057E0040, status | 0x00000200 | ((cmd + 1) << 16))
        if ndo == 3:
            body += vdm(self.DOCK_VDO2[cmd])
        return bytes([0x4F, (ndo << 4) | 1]) + body

    def test_switch1_commands(self):
        cases = (  # request VDOs (VDO1 = [r/w, host, cmd, 0]), reply VDO1 byte 0
            ((0x00160100,), 0),                          # DEVICE_STATE (read)
            ((0x00010101, 0x40000080), 1),               # LED_CONTROL (write)
            ((0x00010100,), 0),                          # LED_CONTROL (read)
            ((0x00060100,), 0),                          # DP2HDMI fw version
            ((0x000B0100,), 0),                          # PDC-H fw version
            ((0x00100100,), 0),                          # PDC-A fw version
            ((0x00180100,), 0),                          # MCU fw version
            ((0x00200101,), 0),                          # HUB_CONTROL enable: not busy
            ((0x00200100,), 0),                          # HUB_CONTROL disable
            ((0x001E0100,), 0),                          # HUB_RESET
            ((0x001C0101,), 1),                          # DP_SIGNAL_DISABLE (sleep)
            ((0x001C0100,), 0),                          # DP_SIGNAL_DISABLE (wake)
            ((0x00160100, 0x12345678), 0),               # extra VDOs are ignored
        )
        for vdos, status in cases:
            cmd = (vdos[0] >> 16) & 0xFF
            with self.subTest(vdo1=hex(vdos[0])):
                sent, cpu = self.router(vdm(0x057E0000, *vdos), rev3=False)
                want = self.switch1_reply(cmd, status)
                self.assertEqual(sent[:len(want)], want)
                self.assertEqual(sent[len(want):], bytes(len(sent) - len(want)))
                self.assertEqual((cpu.iram[0x43], cpu.iram[0x42]), (0x72, 0x78))

    def test_switch1_device_state_not_old_firmware(self):
        sent, _ = self.router(vdm(0x057E0000, 0x00160100), rev3=False)
        self.assertEqual(sent[12] & 0x02, 0)            # VDO2 byte 2 bit 1

    def test_switch1_rejects(self):
        cases = (
            ('PD 3.0 partner', vdm(0x057E0000, 0x00160100), True, True),
            ('mode not entered', vdm(0x057E0000, 0x00160100), False, False),
            ('unknown command', vdm(0x057E0000, 0x00170100), False, True),
            ('no reply on dock (0x0D)', vdm(0x057E0000, 0x000D0100), False, True),
            ('dock as source', vdm(0x057E0000, 0x00160200), False, True),
            ('header only', vdm(0x057E0000), False, True),
            ('reply type', vdm(0x057E0040, 0x00160100), False, True),
        )
        for name, message, rev3, entered in cases:
            with self.subTest(name):
                sent, _ = self.router(message, rev3, entered)
                self.assertIsNone(sent)

    def test_switch1_enter_mode(self):
        sent, cpu = self.router(vdm(0x057E8104), rev3=False, entered=False)
        self.assertEqual(sent[:6], bytes([0x4F, 0x11]) + vdm(0x057E8144))
        self.assertTrue(cpu.iram[0x28] & 0x20)          # bit 45 set

    # ------------------------------------------------------------ Switch 2
    def test_switch2_commands_only_from_pd3(self):
        message = vdm(0x057E0001, 0x00000020)
        sent, _ = self.router(message, rev3=True)
        self.assertEqual(sent[:10], bytes([0x8F, 0x31]) + vdm(0x057E0041, 0x00000020))
        sent, _ = self.router(message, rev3=False)
        self.assertIsNone(sent)

    # ------------------------------------------------------------ identity / DP
    def identity(self, rev3, source=True, ama=False, partner_vid=0x057E):
        """Discover Identity reply VDOs, after the partner answered our own
        Discover Identity with `partner_vid` (None: no answer)."""
        cpu = self.cpu(rev3)
        if source:
            cpu.iram[0x36] |= 0x01                       # hub is the power source
        if partner_vid is not None:
            cpu.xdata[0x28F3:0x28F5] = partner_vid.to_bytes(2, 'little')
        cpu.xdata[0x28D1] = 0x01                         # transmitter idle
        cpu.setr(3, 1)
        cpu.setr(5, 1)
        self.run_until(cpu, 0x251B, {0x2579})
        return bytes(cpu.xdata[0x1026:0x1036 if ama else 0x1032])

    def test_identity_by_partner(self):
        stock = self.image
        stock_vdos = lambda rev3: (bytes([stock[0x1007], stock[0x1008]]) +
                                   (b'\x60' if rev3 else b'\x00') + stock[0x6860:0x6861] +
                                   stock[0x6861:0x6865] + stock[0x100B:0x100D] + stock[0x1009:0x100B])
        cases = (  # rev3, hub is source, partner VID -> expected VDOs (ID header..Product)
            (True, True, 0x057E, bytes.fromhex('7e056054 00000000 00006220')),   # Switch 2 dock
            (True, True, 0x2109, None), (True, True, None, None),
            (True, False, 0x057E, bytes.fromhex('7e056054 00000000 00006220')),
            (False, True, 0x057E, bytes.fromhex('7e05006c 00000000 01000320')),  # Switch 1 dock
            (False, True, 0x05AC, bytes.fromhex('7e05006c 00000000 01000320')),  # PD 2.0: never
            (False, True, None, bytes.fromhex('7e05006c 00000000 01000320')),    # asked, step 8
            (False, False, 0x057E, None),          # PD 2.0 powered by the console: stock
        )
        for rev3, source, vid, want in cases:
            with self.subTest(rev3=rev3, source=source, partner=vid):
                got = self.identity(rev3, source, partner_vid=vid)
                self.assertEqual(got, want if want else stock_vdos(rev3))
                if not want:
                    self.assertEqual(got[:2], bytes.fromhex('0921'))     # VID 2109
                    self.assertEqual(got[10:12], bytes.fromhex('0301'))  # PID 0103

    def test_identity_ama_vdo(self):
        self.assertEqual(self.identity(False, ama=True)[12:], vdm(0x00000001))
        stock = self.identity(False, source=False, ama=True)
        self.assertEqual(stock[12:], self.image[0x6869:0x686D])      # template AMA VDO
        self.assertEqual(stock[4:8], self.image[0x6861:0x6865])      # template Cert Stat

    def test_identity_pd2_is_switch1_dock(self):
        ids = self.identity(rev3=False)
        id_header, _, product = struct.unpack('<III', ids)
        self.assertEqual(id_header & 0xFFFF, 0x057E)     # VID
        self.assertEqual((id_header >> 27) & 7, 5)       # Alternate Mode Adapter
        self.assertEqual(product >> 16, 0x2003)          # PID: Nintendo dock
        self.assertEqual(ids[4:8], bytes(4))             # Cert Stat 0, as the dock

    def test_identity_as_sink_keeps_stock_pid(self):
        # powered by the console (OTG): no Nintendo dock PID, so the console
        # takes its generic DP-hub path
        _, _, product = struct.unpack('<III', self.identity(rev3=False, source=False))
        stock = self.image[0x1009] | self.image[0x100A] << 8
        self.assertEqual(product >> 16, stock)
        self.assertNotEqual(stock, 0x2003)

    def svids(self, rev3, source=True, nak=False):
        cpu = self.cpu(rev3)
        if source:
            cpu.iram[0x36] |= 0x01
        if nak:
            cpu.iram[0x24] |= 0x20
        cpu.xdata[0x1020:0x1022] = bytes([0x4F, 0x31])                # NDO 3 built
        cpu.xdata[0x1026:0x102E] = vdm(0xFF01057E, 0)
        self.run_until(cpu, 0x25FF, {0x260F})
        self.assertIsNotNone(cpu.sent)
        return cpu.sent[1] >> 4 & 7, cpu.sent[6:14]

    def test_discover_svids(self):
        # as the official Switch 1 dock: NDO 2, 057EFF01; otherwise unchanged
        self.assertEqual(self.svids(False), (2, vdm(0x057EFF01, 0)))
        self.assertEqual(self.svids(False, source=False), (3, vdm(0xFF01057E, 0)))
        self.assertEqual(self.svids(True), (3, vdm(0xFF01057E, 0)))
        self.assertEqual(self.svids(False, nak=True), (3, vdm(0xFF01057E, 0)))

    def dp_modes(self, rev3, nak=False, source=True):
        cpu = self.cpu(rev3)
        if source:
            cpu.iram[0x36] |= 0x01
        if nak:
            cpu.iram[0x24] |= 0x20                       # bit 25 pa_vdm_nak_flag
        cpu.xdata[0x1026:0x102A] = bytes.fromhex('050c0000')
        self.run_until(cpu, 0x264D, {0x265D})
        self.assertIsNotNone(cpu.sent)
        return cpu.sent[6:10]

    def test_dp_mode_vdo(self):
        self.assertEqual(self.dp_modes(rev3=False), bytes.fromhex('050c0c00'))
        self.assertEqual(self.dp_modes(rev3=True), bytes.fromhex('050c0000'))
        self.assertEqual(self.dp_modes(rev3=False, nak=True), bytes.fromhex('050c0000'))


    # ------------------------------------------------------------ hub asks first
    def ask(self, rev3, role=0x03, asked=False, evt0=0, result=0x01, evt1=0):
        cpu = self.cpu(rev3)
        cpu.result = result                              # TX outcome bits in pa_evt0

        def on_call(c, target):
            c.sent = bytes(c.xdata[0x1020:0x1040])
            c.iram[0x4B] |= c.result
            c.iram[0x4C] |= evt1
            return True
        cpu.on_call = on_call
        cpu.iram[0x36] = role
        cpu.iram[0x42], cpu.iram[0x43] = 0x1D, 0x17
        cpu.iram[0x4B] = evt0
        if asked:
            cpu.iram[0x28] |= 0x40                       # bit 46
        cpu.xdata[0x28D1] = 0x01
        pc = self.run_until(cpu, 0x18E8, {0x18EB})
        return pc, cpu

    def test_hub_asks_discover_identity(self):
        # PD 3.0 only; the hub waits for the TX result itself and stays in
        # Src_Ready whatever it was (the stock VDM wait only leaves on "sent")
        for name, result, left in (('sent', 0x01, 0x00), ('failed', 0x02, 0x00),
                                   ('discarded', 0x04, 0x00), ('soft reset', 0x80, 0x80),
                                   ('reply arrived', 0x11, 0x10)):
            with self.subTest(name):
                pc, cpu = self.ask(True, result=result)
                self.assertEqual(pc, SENTINEL)                # returned from pa_pe_source
                self.assertEqual(cpu.sent[:6], bytes.fromhex('af11 01a000ff'))
                self.assertEqual(cpu.sent[6:], bytes(len(cpu.sent) - 6))
                self.assertTrue(cpu.iram[0x28] & 0x40)
                self.assertEqual((cpu.iram[0x42], cpu.iram[0x43]), (0x1D, 0x17))
                self.assertEqual(cpu.iram[0x4B], left)
        pc, cpu = self.ask(True, result=0, evt1=0x02)         # Hard_Reset: stock handler
        self.assertEqual(pc, SENTINEL)
        self.assertEqual(cpu.iram[0x4C] & 0x02, 0x02)

    def test_hub_asks_only_once_as_dfp_source(self):
        for name, rev3, kw in (('PD 2.0', False, {}), ('already asked', True, dict(asked=True)),
                               ('UFP', True, dict(role=0x01)), ('sink', True, dict(role=0x02)),
                               ('RX pending', True, dict(evt0=0x10))):
            with self.subTest(name):
                pc, cpu = self.ask(rev3, **kw)
                self.assertEqual(pc, 0x18EB)                  # stock idle path
                self.assertIsNone(cpu.sent)

    def test_partner_forgotten_on_reset_and_boot(self):
        cpu = self.cpu(False)
        cpu.iram[0x28] |= 0x60
        cpu.xdata[0x28F3:0x28F5] = b'\x7e\x05'
        self.run_until(cpu, 0x591C, set())
        self.assertEqual(cpu.iram[0x28] & 0x60, 0)
        self.assertEqual(bytes(cpu.xdata[0x28F3:0x28F5]), b'\x00\x00')
        cpu = self.cpu(False)
        cpu.iram[0x28] |= 0x60
        self.assertEqual(self.run_until(cpu, 0x7A10, {0x1AE7}), 0x1AE7)
        self.assertEqual(cpu.iram[0x28] & 0x60, 0)

    # ------------------------------------------------------------ HPD pulse after wake
    DP_STATE, DP_STATE2, HPD_CODE, HPD_PREV = 0x2944, 0x2945, 0x294A, 0x2949

    def bit(self, cpu, n):
        return bool(cpu.iram[0x20 + (n >> 3)] & (1 << (n & 7)))

    def set_bit(self, cpu, n, v=True):
        if v:
            cpu.iram[0x20 + (n >> 3)] |= 1 << (n & 7)
        else:
            cpu.iram[0x20 + (n >> 3)] &= ~(1 << (n & 7)) & 0xFF

    def signal(self, cmd, off, dp_state=0x9A, dp_state2=0x01):
        """Step 7's Switch 1 reply builder entry (7A60) for `cmd`, r/w bit `off`."""
        cpu = self.cpu(False)
        cpu.xdata[self.DP_STATE], cpu.xdata[self.DP_STATE2] = dp_state, dp_state2
        cpu.xdata[self.HPD_CODE] = cpu.xdata[self.HPD_PREV] = 0x02
        cpu.setr(0, cmd)
        cpu.setr(1, 1 if off else 0)
        cpu.dptr = 0x1022
        self.assertEqual(self.run_until(cpu, 0x7A60, {0x7A63}), 0x7A63)
        self.assertEqual(cpu.dptr, 0x1022)
        self.assertEqual(cpu.xdata[0x1022], 0x40)           # replayed reply byte
        return cpu

    def test_dp_signal_off_reports_hpd_low(self):
        cpu = self.signal(0x1C, off=True)
        self.assertEqual(cpu.xdata[self.DP_STATE], 0x1A)      # HPD (bit 7) cleared
        self.assertEqual(cpu.xdata[self.DP_STATE2], 0x00)     # IRQ_HPD cleared
        self.assertEqual((cpu.xdata[self.HPD_CODE], cpu.xdata[self.HPD_PREV]), (1, 1))
        self.assertTrue(self.bit(cpu, 0x1C))                 # Attention requested
        self.assertFalse(self.bit(cpu, 0x47))

    def test_dp_signal_on_waits_for_the_low_attention(self):
        cpu = self.signal(0x1C, off=False, dp_state=0x1A)
        self.assertTrue(self.bit(cpu, 0x47))                 # pending
        self.assertEqual(cpu.xdata[self.DP_STATE], 0x1A)      # not raised yet
        cpu = self.signal(0x1C, off=False, dp_state=0x9A)    # HPD already high
        self.assertFalse(self.bit(cpu, 0x47))
        for cmd in (0x16, 0x20, 0x01):                       # other commands untouched
            with self.subTest(cmd=cmd):
                cpu = self.signal(cmd, off=True)
                self.assertEqual(cpu.xdata[self.DP_STATE], 0x9A)
                self.assertFalse(self.bit(cpu, 0x1C) or self.bit(cpu, 0x47))

    def pending(self, b47, b1c):
        cpu = self.cpu(False)
        cpu.xdata[self.DP_STATE] = 0x1A
        cpu.xdata[self.HPD_CODE] = cpu.xdata[self.HPD_PREV] = 0x01
        self.set_bit(cpu, 0x47, b47)
        self.set_bit(cpu, 0x1C, b1c)
        self.assertEqual(self.run_until(cpu, 0x78F5, {0x18EB}), 0x18EB)
        self.assertEqual(cpu.dptr, 0x2B82)                    # replayed
        return cpu

    def test_hpd_raised_after_the_low_attention(self):
        cpu = self.pending(b47=True, b1c=True)                # low Attention still pending
        self.assertEqual(cpu.xdata[self.DP_STATE], 0x1A)
        self.assertTrue(self.bit(cpu, 0x47))
        cpu = self.pending(b47=True, b1c=False)               # it was queued: raise HPD
        self.assertEqual(cpu.xdata[self.DP_STATE], 0x9A)
        self.assertEqual((cpu.xdata[self.HPD_CODE], cpu.xdata[self.HPD_PREV]), (2, 2))
        self.assertTrue(self.bit(cpu, 0x1C) and self.bit(cpu, 0x22))
        self.assertFalse(self.bit(cpu, 0x47))
        cpu = self.pending(b47=False, b1c=False)              # nothing pending
        self.assertEqual(cpu.xdata[self.DP_STATE], 0x1A)
        self.assertFalse(self.bit(cpu, 0x1C))

    def test_hpd_pending_cleared_on_reset_and_boot(self):
        for entry, stop in ((0x7990, 0x7994), (0x7940, 0x1AE7)):
            with self.subTest(entry=hex(entry)):
                cpu = self.cpu(False)
                cpu.iram[0x28] |= 0xE0                        # bits 45, 46, 47
                self.assertEqual(self.run_until(cpu, entry, {stop}), stop)
                self.assertEqual(cpu.iram[0x28] & 0xE0, 0)

    # ------------------------------------------------------------ Switch 2 sleep / wake
    SLEEP_LOW, POLL_CNT = 0x2BE0, 0x2BE1

    def switch2(self, cmd, *args, dp_state=0x9A, sleep_low=0, polls=0):
        def setup(cpu):
            cpu.xdata[self.DP_STATE], cpu.xdata[self.DP_STATE2] = dp_state, 0x01
            cpu.xdata[self.HPD_CODE] = cpu.xdata[self.HPD_PREV] = 0x02
            cpu.xdata[self.SLEEP_LOW], cpu.xdata[self.POLL_CNT] = sleep_low, polls
        sent, cpu = self.router(vdm(0x057E0001, cmd, *args), rev3=True, setup=setup)
        self.assertEqual(sent[2:10], vdm(0x057E0041, cmd))      # echo reply as before
        return cpu

    def test_switch2_sleep_reports_hpd_low(self):
        cpu = self.switch2(0x23, 1, polls=2)
        self.assertEqual(cpu.xdata[self.DP_STATE], 0x1A)
        self.assertEqual(cpu.xdata[self.DP_STATE2], 0x00)
        self.assertEqual((cpu.xdata[self.HPD_CODE], cpu.xdata[self.HPD_PREV]), (1, 1))
        self.assertTrue(self.bit(cpu, 0x1C))
        self.assertEqual((cpu.xdata[self.SLEEP_LOW], cpu.xdata[self.POLL_CNT]), (1, 0))
        cpu = self.switch2(0x23, 1, dp_state=0x1A)              # HPD already low
        self.assertFalse(self.bit(cpu, 0x1C))
        self.assertEqual(cpu.xdata[self.SLEEP_LOW], 0)

    def test_switch2_wake_raises_hpd_on_the_third_poll(self):
        for polls in (0, 1):
            cpu = self.switch2(0x20, dp_state=0x1A, sleep_low=1, polls=polls)
            self.assertFalse(self.bit(cpu, 0x47))
            self.assertEqual((cpu.xdata[self.SLEEP_LOW], cpu.xdata[self.POLL_CNT]), (1, polls + 1))
        cpu = self.switch2(0x20, dp_state=0x1A, sleep_low=1, polls=2)
        self.assertTrue(self.bit(cpu, 0x47))                     # step 11 raises it
        self.assertEqual((cpu.xdata[self.SLEEP_LOW], cpu.xdata[self.POLL_CNT]), (0, 0))
        cpu = self.switch2(0x20, dp_state=0x9A, sleep_low=1, polls=2)   # came back
        self.assertFalse(self.bit(cpu, 0x47))
        cpu = self.switch2(0x20, dp_state=0x1A)                  # not lowered by us
        self.assertFalse(self.bit(cpu, 0x47))
        self.assertEqual(cpu.xdata[self.POLL_CNT], 0)

    def test_switch2_other_commands_untouched(self):
        for cmd, args in ((0x23, (0,)), (0x23, (2,)), (0x23, (0x101,)), (0x41, (0,)),
                          (0x51, (0,)), (0x29, (0, 0, 0x64))):
            with self.subTest(cmd=hex(cmd), args=args):
                cpu = self.switch2(cmd, *args, dp_state=0x1A, sleep_low=1, polls=2)
                self.assertFalse(self.bit(cpu, 0x47) or self.bit(cpu, 0x1C))
                self.assertEqual((cpu.xdata[self.SLEEP_LOW], cpu.xdata[self.POLL_CNT]), (1, 2))

    def test_switch2_sleep_flag_cleared_on_reset(self):
        cpu = self.cpu(False)
        cpu.xdata[self.SLEEP_LOW] = cpu.xdata[self.POLL_CNT] = 1
        cpu.iram[0x28] |= 0xE0
        self.assertEqual(self.run_until(cpu, 0x7990, {0x7994}), 0x7994)
        self.assertEqual((cpu.xdata[self.SLEEP_LOW], cpu.xdata[self.POLL_CNT]), (0, 0))
        self.assertEqual(cpu.iram[0x28] & 0xE0, 0)

    # ------------------------------------------------------------ power / Type-C
    CHARGER = {  # charger PDOs: (volt 50 mV, current 10 mA)
        '15V3A': ((100, 300), (180, 300), (300, 300), (400, 300)),
    }
    BIT3B = 0x08                                         # in I:27

    def offer(self, charger):
        """Source_Capabilities sent to the console for these charger PDOs, as
        (volt 50 mV, current 10 mA)."""
        cpu = self.cpu(False)
        cpu.intercept = {PA_TX_START}
        cpu.iram[0x2F] = 0x01                            # charger attached
        cpu.iram[0x40] = len(charger)
        cpu.iram[0x36] = 0x01
        cpu.xdata[0x28D1] = 0x01
        for i, (v, c) in enumerate(charger):
            cpu.xdata[0x2950 + 7 * i:0x2957 + 7 * i] = bytes([0, 0, 0]) + struct.pack('>HH', v, c)
        self.run_until(cpu, 0x3DD1, set(), max_steps=400000)
        ndo = (cpu.sent[1] >> 4) & 7
        pdos = struct.unpack(f'<{ndo}I', cpu.sent[2:2 + 4 * ndo])
        return [((p >> 10) & 0x3FF, p & 0x3FF) for p in pdos]

    def test_offer_is_the_normal_list(self):
        # source-first changes when the hub offers power, not what: both the
        # Switch 1 and the Switch 2 dock with the hub's normal PDO list
        # (5 V: 3.00 A - 7 W = 1.60 A; 15 V / 3.00 A: floor 2.60 A)
        self.assertEqual(self.offer(self.CHARGER['15V3A']),
                         [(100, 160), (180, 222), (300, 260), (400, 300)])

    def test_offer_15v_floor(self):
        # 7 W reserve, but a fixed 15 V PDO keeps at least min(charger, 2.60 A):
        # the Switch 1 needs 2.60 A offered (2.50 A failed in HOS); the
        # Switch 2 docks even at 1.80 A. Official Switch 1 adapter:
        # 5 V / 1.5 A + 15 V / 2.6 A
        for cur, want in ((260, 260), (150, 150), (180, 180), (250, 250), (280, 260),
                          (300, 260), (306, 260), (307, 260), (308, 261), (400, 353),
                          (500, 453)):
            with self.subTest(current=cur):
                self.assertEqual(self.offer(((100, 150), (300, cur))), [(100, 10), (300, want)])
        self.assertEqual(self.offer(((100, 300), (180, 260))), [(100, 160), (180, 182)])  # 9 V: 7 W
        self.assertEqual(self.offer(((100, 300), (400, 300))), [(100, 160), (400, 300)])  # 20 V/60 W: stock 0
        self.assertEqual(self.offer(((100, 300), (400, 325))), [(100, 160), (400, 290)])  # 20 V/65 W: 7 W

    def policy(self, prev, port_b, ready, i44, b3b=False, state=0x16):
        cpu = self.cpu(False)
        cpu.iram[0x46], cpu.iram[0x45], cpu.iram[0x44], cpu.iram[0x41] = prev, state, i44, 0x08
        cpu.iram[0x75] = port_b
        cpu.iram[0x30] = 0x01 if ready else 0
        if b3b:
            cpu.iram[0x27] |= self.BIT3B
        self.assertEqual(self.run_until(cpu, 0x1E34, {0x1E53}), 0x1E53)
        return cpu.iram[0x44], cpu.iram[0x45], bool(cpu.iram[0x27] & self.BIT3B)

    def test_port_a_policy(self):
        cases = (  # prev, port B state, charger ready, I:44, B_3B -> I:44, state, B_3B
            ('charger ready: source-first', (0x03, 0x05, True, 0x04, True), (0x05, 0x06, True)),
            ('already waiting as source', (0x06, 0x05, True, 0x05, True), (0x05, 0x16, True)),
            ('detach left it as sink', (0x03, 0x05, True, 0x05, False), (0x05, 0x06, False)),
            ('contract not ready: stock', (0x03, 0x05, False, 0x04, False), (0x04, 0x03, True)),
            ('stock block done once', (0x03, 0x05, False, 0x04, True), (0x04, 0x16, True)),
            ('charger gone: sink-first', (0x06, 0x03, False, 0x05, True), (0x04, 0x03, False)),
            ('no charger, stock DRP', (0x03, 0x03, False, 0x04, False), (0x04, 0x16, False)),
            ('attached: untouched', (0x08, 0x05, True, 0x04, False), (0x04, 0x16, False)),
        )
        for name, args, want in cases:
            with self.subTest(name):
                self.assertEqual(self.policy(*args), want)


if __name__ == '__main__':
    unittest.main()
