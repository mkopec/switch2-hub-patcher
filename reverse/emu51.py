"""Small, exact 8051 emulator for differential testing.

Memory: code (64 KiB), iram (256: 0x00-0x7F direct+indirect, 0x80-0xFF indirect
only), sfr (0x80-0xFF direct), xdata (64 KiB). No peripherals or interrupts:
SFRs and XDATA are plain memory, every access can be observed through hooks.

Hooks (all optional):
  on_call(emu, target) -> bool   called for LCALL/ACALL and for LJMP/AJMP/SJMP
                                 into a target in `emu.intercept`; return True if
                                 the callee was emulated (the emulator then
                                 returns to the caller itself)
  on_xread(emu, addr) -> value or None   (a value overrides what is read)
  on_xwrite(emu, addr, value)
  on_sfr_write(emu, addr, value)
"""
from mcs51 import decode


class Halt(Exception):
    pass


ACC, B, PSW, SP, DPL, DPH = 0xE0, 0xF0, 0xD0, 0x81, 0x82, 0x83


class CPU:
    def __init__(self, code):
        self.code = bytearray(code) + bytearray(0x10000 - len(code))
        self.iram = bytearray(256)
        self.sfr = bytearray(256)          # index 0x80..0xFF used
        self.xdata = bytearray(0x10000)
        self.pc = 0
        self.intercept = set()
        self.on_call = None
        self.on_xread = None
        self.on_xwrite = None
        self.on_sfr_write = None
        self.on_exec = None
        self._dec = {}
        self.steps = 0

    # ------------------------------------------------------------ registers
    @property
    def a(self):
        return self.sfr[ACC]

    @a.setter
    def a(self, v):
        self.sfr[ACC] = v & 0xFF

    @property
    def cy(self):
        return self.sfr[PSW] >> 7

    @cy.setter
    def cy(self, v):
        self.sfr[PSW] = (self.sfr[PSW] & 0x7F) | (0x80 if v else 0)

    @property
    def dptr(self):
        return self.sfr[DPH] << 8 | self.sfr[DPL]

    @dptr.setter
    def dptr(self, v):
        self.sfr[DPH] = (v >> 8) & 0xFF
        self.sfr[DPL] = v & 0xFF

    def rbase(self):
        return self.sfr[PSW] & 0x18

    def r(self, n):
        return self.iram[self.rbase() + n]

    def setr(self, n, v):
        self.iram[self.rbase() + n] = v & 0xFF

    # ------------------------------------------------------------ memory
    def psw_read(self):
        p = bin(self.sfr[ACC]).count('1') & 1
        return (self.sfr[PSW] & 0xFE) | p

    def rd(self, addr):                    # direct addressing
        if addr < 0x80:
            return self.iram[addr]
        if addr == PSW:
            return self.psw_read()
        return self.sfr[addr]

    def wr(self, addr, v):
        v &= 0xFF
        if addr < 0x80:
            self.iram[addr] = v
        else:
            self.sfr[addr] = v
            if self.on_sfr_write and addr not in (ACC, B, PSW, SP, DPL, DPH):
                self.on_sfr_write(self, addr, v)

    def ird(self, addr):                   # indirect (@Ri, stack)
        return self.iram[addr & 0xFF]

    def iwr(self, addr, v):
        self.iram[addr & 0xFF] = v & 0xFF

    def xrd(self, addr):
        if self.on_xread:
            v = self.on_xread(self, addr)
            if v is not None:            # hook may model a volatile register
                self.xdata[addr] = v
        return self.xdata[addr]

    def xwr(self, addr, v):
        self.xdata[addr] = v & 0xFF
        if self.on_xwrite:
            self.on_xwrite(self, addr, v & 0xFF)

    def bit_addr(self, b):
        if b < 0x80:
            return 0x20 + (b >> 3), b & 7
        return b & 0xF8, b & 7

    def bget(self, b):
        a, n = self.bit_addr(b)
        return (self.rd(a) >> n) & 1

    def bset(self, b, v):
        a, n = self.bit_addr(b)
        cur = self.iram[a] if a < 0x80 else self.sfr[a]
        new = (cur | (1 << n)) if v else (cur & ~(1 << n))
        self.wr(a, new)

    def push(self, v):
        self.sfr[SP] = (self.sfr[SP] + 1) & 0xFF
        self.iwr(self.sfr[SP], v)

    def pop(self):
        v = self.ird(self.sfr[SP])
        self.sfr[SP] = (self.sfr[SP] - 1) & 0xFF
        return v

    def ret(self):
        hi = self.pop()
        lo = self.pop()
        self.pc = hi << 8 | lo

    # ------------------------------------------------------------ arithmetic
    def _add(self, v, c):
        a = self.a
        r = a + v + c
        ac = ((a & 0xF) + (v & 0xF) + c) > 0xF
        ov = ((a ^ r) & (v ^ r) & 0x80) != 0
        self._flags(r > 0xFF, ac, ov)
        self.a = r

    def _subb(self, v):
        a, c = self.a, self.cy
        r = a - v - c
        ac = ((a & 0xF) - (v & 0xF) - c) < 0
        ov = ((a ^ v) & (a ^ r) & 0x80) != 0
        self._flags(r < 0, ac, ov)
        self.a = r & 0xFF

    def _flags(self, cy, ac, ov):
        p = self.sfr[PSW] & ~(0x80 | 0x40 | 0x04)
        self.sfr[PSW] = p | (0x80 if cy else 0) | (0x40 if ac else 0) | (0x04 if ov else 0)

    # ------------------------------------------------------------ operands
    def get(self, op):
        k, v = op
        if k == 'a':
            return self.a
        if k == 'r':
            return self.r(v)
        if k == '@r':
            return self.ird(self.r(v))
        if k == 'dir':
            return self.rd(v)
        if k in ('#', '#16'):
            return v
        raise ValueError(op)

    def put(self, op, val):
        k, v = op
        if k == 'a':
            self.a = val
        elif k == 'r':
            self.setr(v, val)
        elif k == '@r':
            self.iwr(self.r(v), val)
        elif k == 'dir':
            self.wr(v, val)
        else:
            raise ValueError(op)

    # read-modify-write on a port SFR reads the latch; plain memory here anyway

    # ------------------------------------------------------------ execute
    def step(self):
        pc = self.pc
        ins = self._dec.get(pc)
        if ins is None:
            ins = decode(self.code, pc)
            if ins is None:
                raise Halt(f'undecodable opcode at {pc:04X}')
            self._dec[pc] = ins
        if self.on_exec:
            self.on_exec(self, pc)
        self.steps += 1
        nxt = pc + ins.size
        self.pc = nxt
        m, ops = ins.mnem, ins.ops

        if m in ('lcall', 'acall'):
            t = ops[0][1]
            if t in self.intercept and self.on_call and self.on_call(self, t):
                return
            self.push(nxt & 0xFF)
            self.push(nxt >> 8)
            self.pc = t
        elif m in ('ljmp', 'ajmp', 'sjmp'):
            t = ops[0][1]
            if t in self.intercept and self.on_call and self.on_call(self, t):
                self.ret()                  # tail call: callee returns to our caller
                return
            self.pc = t
        elif m in ('ret', 'reti'):
            self.ret()
        elif m == 'mov':
            d, s = ops
            if d[0] == 'dptr':
                self.dptr = s[1]
            elif d[0] == 'c':
                self.cy = self.bget(s[1])
            elif d[0] == 'bit':
                self.bset(d[1], self.cy)
            else:
                self.put(d, self.get(s))
        elif m == 'movx':
            d, s = ops
            if d[0] == 'a':
                addr = self.dptr if s[0] == '@dptr' else (self.sfr[0xA0] << 8 | self.r(s[1]))
                self.a = self.xrd(addr)
            else:
                addr = self.dptr if d[0] == '@dptr' else (self.sfr[0xA0] << 8 | self.r(d[1]))
                self.xwr(addr, self.a)
        elif m == 'movc':
            base = self.dptr if ops[1][0] == '@a+dptr' else nxt
            self.a = self.code[(base + self.a) & 0xFFFF]
        elif m == 'push':
            self.push(self.rd(ops[0][1]))
        elif m == 'pop':
            self.wr(ops[0][1], self.pop())
        elif m == 'xch':
            d, s = ops
            t = self.get(s)
            self.put(s, self.a)
            self.a = t
        elif m == 'xchd':
            t = self.get(ops[1])
            a = self.a
            self.put(ops[1], (t & 0xF0) | (a & 0x0F))
            self.a = (a & 0xF0) | (t & 0x0F)
        elif m == 'add':
            self._add(self.get(ops[1]), 0)
        elif m == 'addc':
            self._add(self.get(ops[1]), self.cy)
        elif m == 'subb':
            self._subb(self.get(ops[1]))
        elif m == 'inc':
            if ops[0][0] == 'dptr':
                self.dptr = (self.dptr + 1) & 0xFFFF
            else:
                self.put(ops[0], self.get(ops[0]) + 1)
        elif m == 'dec':
            self.put(ops[0], self.get(ops[0]) - 1)
        elif m == 'mul':
            r = self.a * self.sfr[B]
            self.a = r
            self.sfr[B] = r >> 8
            self._flags(0, (self.sfr[PSW] >> 6) & 1, r > 0xFF)
        elif m == 'div':
            a, b = self.a, self.sfr[B]
            if b == 0:
                self._flags(0, (self.sfr[PSW] >> 6) & 1, 1)
            else:
                self.a, self.sfr[B] = a // b, a % b
                self._flags(0, (self.sfr[PSW] >> 6) & 1, 0)
        elif m == 'da':
            a, c = self.a, self.cy
            if (a & 0xF) > 9 or (self.sfr[PSW] & 0x40):
                a += 6
                if a > 0xFF:
                    c = 1
                a &= 0x1FF
            if ((a >> 4) & 0x1F) > 9 or c:
                a += 0x60
                if a > 0xFF:
                    c = 1
            self.a = a
            self.cy = c
        elif m in ('anl', 'orl', 'xrl'):
            d, s = ops
            if d[0] == 'c':
                bit = self.bget(s[1])
                if s[0] == '/bit':
                    bit ^= 1
                self.cy = (self.cy & bit) if m == 'anl' else (self.cy | bit)
            else:
                x, y = self.get(d), self.get(s)
                self.put(d, x & y if m == 'anl' else x | y if m == 'orl' else x ^ y)
        elif m == 'clr':
            k = ops[0][0]
            if k == 'a':
                self.a = 0
            elif k == 'c':
                self.cy = 0
            else:
                self.bset(ops[0][1], 0)
        elif m == 'setb':
            if ops[0][0] == 'c':
                self.cy = 1
            else:
                self.bset(ops[0][1], 1)
        elif m == 'cpl':
            k = ops[0][0]
            if k == 'a':
                self.a = ~self.a
            elif k == 'c':
                self.cy = self.cy ^ 1
            else:
                self.bset(ops[0][1], self.bget(ops[0][1]) ^ 1)
        elif m == 'rl':
            a = self.a
            self.a = (a << 1) | (a >> 7)
        elif m == 'rr':
            a = self.a
            self.a = (a >> 1) | ((a & 1) << 7)
        elif m == 'rlc':
            a = self.a
            self.a = (a << 1) | self.cy
            self.cy = a >> 7
        elif m == 'rrc':
            a = self.a
            self.a = (a >> 1) | (self.cy << 7)
            self.cy = a & 1
        elif m == 'swap':
            a = self.a
            self.a = (a << 4) | (a >> 4)
        elif m == 'nop':
            pass
        elif m in ('jz', 'jnz'):
            if (self.a == 0) == (m == 'jz'):
                self.pc = ops[0][1]
        elif m in ('jc', 'jnc'):
            if self.cy == (m == 'jc'):
                self.pc = ops[0][1]
        elif m in ('jb', 'jnb', 'jbc'):
            b = self.bget(ops[0][1])
            if m == 'jnb':
                take = not b
            else:
                take = b
                if m == 'jbc' and b:
                    self.bset(ops[0][1], 0)
            if take:
                self.pc = ops[1][1]
        elif m == 'cjne':
            x, y = self.get(ops[0]), self.get(ops[1])
            self.cy = x < y
            if x != y:
                self.pc = ops[2][1]
        elif m == 'djnz':
            v = (self.get(ops[0]) - 1) & 0xFF
            self.put(ops[0], v)
            if v:
                self.pc = ops[1][1]
        elif m == 'jmp':
            self.pc = (self.dptr + self.a) & 0xFFFF
        else:
            raise Halt(f'unimplemented {m} at {pc:04X}')

    def run_call(self, entry, sentinel=0xFFF0, max_steps=200000):
        """Call `entry` with a sentinel return address; run until it returns."""
        self.push(sentinel & 0xFF)
        self.push(sentinel >> 8)
        self.pc = entry
        start = self.steps
        while self.pc != sentinel:
            if self.steps - start > max_steps:
                raise Halt(f'step limit at {self.pc:04X}')
            self.step()
