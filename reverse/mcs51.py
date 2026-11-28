"""Minimal 8051 (MCS-51) instruction decoder producing sdas8051 syntax.

decode(code, pc) -> Insn with: size, mnemonic, operands (formatted with a
`sym` callback so callers can substitute labels / SFR / bit names), and
control-flow info (targets, falls_through, is_call).
"""
from dataclasses import dataclass, field

SFR = {
    0x80: 'P0', 0x81: 'SP', 0x82: 'DPL', 0x83: 'DPH', 0x87: 'PCON', 0x88: 'TCON',
    0x89: 'TMOD', 0x8a: 'TL0', 0x8b: 'TL1', 0x8c: 'TH0', 0x8d: 'TH1', 0x90: 'P1',
    0x98: 'SCON', 0x99: 'SBUF', 0xa0: 'P2', 0xa8: 'IE', 0xb0: 'P3', 0xb8: 'IP',
    0xc8: 'T2CON', 0xca: 'RCAP2L', 0xcb: 'RCAP2H', 0xcc: 'TL2', 0xcd: 'TH2',
    0xd0: 'PSW', 0xe0: 'ACC', 0xf0: 'B',
}
# Named bits of bit-addressable SFRs (others print as REG.n)
SFR_BITS = {
    0x88: ['IT0', 'IE0', 'IT1', 'IE1', 'TR0', 'TF0', 'TR1', 'TF1'],
    0xa8: ['EX0', 'ET0', 'EX1', 'ET1', 'ES', 'ET2', 'IE.6', 'EA'],
    0xd0: ['P', 'PSW.1', 'OV', 'RS0', 'RS1', 'F0', 'AC', 'CY'],
    0xc8: ['CP_RL2', 'C_T2', 'TR2', 'EXEN2', 'TCLK', 'RCLK', 'EXF2', 'TF2'],
}


def bit_name(b):
    """Readable name of bit address b (comment use only)."""
    if b < 0x80:
        return f'{0x20 + (b >> 3):02X}h.{b & 7}'
    base = b & 0xf8
    if base in SFR_BITS:
        return SFR_BITS[base][b & 7]
    return f'{SFR.get(base, f"{base:02X}h")}.{b & 7}'


@dataclass
class Insn:
    pc: int
    size: int
    mnem: str
    ops: list                      # list of (kind, value) operands
    targets: list = field(default_factory=list)   # code addresses
    falls: bool = True             # execution may continue at pc+size
    call: bool = False
    indirect: bool = False         # jmp @a+dptr
    raw: bytes = b''


R = ['r0', 'r1', 'r2', 'r3', 'r4', 'r5', 'r6', 'r7']

# kinds: 'a','c','ab','dptr','@dptr','@a+dptr','@a+pc','@r','r','#','#16','dir','bit','/bit','code','rel'


def _ops(spec, b, pc, size):
    """Parse operand spec list using bytes b[1:]."""
    out = []
    i = 1
    for s in spec:
        if s in ('a', 'c', 'ab', 'dptr', '@dptr', '@a+dptr', '@a+pc'):
            out.append((s, None))
        elif s.startswith('@r'):
            out.append(('@r', int(s[2])))
        elif s.startswith('r') and s[1:].isdigit():
            out.append(('r', int(s[1])))
        elif s == '#':
            out.append(('#', b[i])); i += 1
        elif s == '#16':
            out.append(('#16', (b[i] << 8) | b[i + 1])); i += 2
        elif s == 'dir':
            out.append(('dir', b[i])); i += 1
        elif s == 'bit':
            out.append(('bit', b[i])); i += 1
        elif s == '/bit':
            out.append(('/bit', b[i])); i += 1
        elif s == 'rel':
            off = b[i] - 256 if b[i] & 0x80 else b[i]
            out.append(('code', (pc + size + off) & 0xffff)); i += 1
        elif s == 'addr16':
            out.append(('code', (b[i] << 8) | b[i + 1])); i += 2
        elif s == 'addr11':
            hi = (b[0] >> 5) & 7
            out.append(('code', ((pc + size) & 0xf800) | (hi << 8) | b[i])); i += 1
        else:
            raise ValueError(s)
    return out


# opcode -> (mnemonic, size, operand spec, flow)
# flow: None normal, 'jmp' unconditional, 'cond' conditional, 'call', 'ret', 'ind'
OPS = {}


def _add(op, mnem, size, spec, flow=None):
    OPS[op] = (mnem, size, spec, flow)


_add(0x00, 'nop', 1, [])
for hi in range(8):
    _add(hi << 5 | 0x01, 'ajmp', 2, ['addr11'], 'jmp')
    _add(hi << 5 | 0x11, 'acall', 2, ['addr11'], 'call')
_add(0x02, 'ljmp', 3, ['addr16'], 'jmp')
_add(0x03, 'rr', 1, ['a'])
_add(0x04, 'inc', 1, ['a'])
_add(0x05, 'inc', 2, ['dir'])
_add(0x06, 'inc', 1, ['@r0']); _add(0x07, 'inc', 1, ['@r1'])
for n in range(8):
    _add(0x08 + n, 'inc', 1, [f'r{n}'])
    _add(0x18 + n, 'dec', 1, [f'r{n}'])
    _add(0x28 + n, 'add', 1, ['a', f'r{n}'])
    _add(0x38 + n, 'addc', 1, ['a', f'r{n}'])
    _add(0x48 + n, 'orl', 1, ['a', f'r{n}'])
    _add(0x58 + n, 'anl', 1, ['a', f'r{n}'])
    _add(0x68 + n, 'xrl', 1, ['a', f'r{n}'])
    _add(0x78 + n, 'mov', 2, [f'r{n}', '#'])
    _add(0x88 + n, 'mov', 2, ['dir', f'r{n}'])
    _add(0x98 + n, 'subb', 1, ['a', f'r{n}'])
    _add(0xa8 + n, 'mov', 2, [f'r{n}', 'dir'])
    _add(0xb8 + n, 'cjne', 3, [f'r{n}', '#', 'rel'], 'cond')
    _add(0xc8 + n, 'xch', 1, ['a', f'r{n}'])
    _add(0xd8 + n, 'djnz', 2, [f'r{n}', 'rel'], 'cond')
    _add(0xe8 + n, 'mov', 1, ['a', f'r{n}'])
    _add(0xf8 + n, 'mov', 1, [f'r{n}', 'a'])
for n in (0, 1):
    ri = f'@r{n}'
    _add(0x26 + n, 'add', 1, ['a', ri]); _add(0x36 + n, 'addc', 1, ['a', ri])
    _add(0x46 + n, 'orl', 1, ['a', ri]); _add(0x56 + n, 'anl', 1, ['a', ri])
    _add(0x66 + n, 'xrl', 1, ['a', ri]); _add(0x76 + n, 'mov', 2, [ri, '#'])
    _add(0x86 + n, 'mov', 2, ['dir', ri]); _add(0x96 + n, 'subb', 1, ['a', ri])
    _add(0xa6 + n, 'mov', 2, [ri, 'dir']); _add(0xb6 + n, 'cjne', 3, [ri, '#', 'rel'], 'cond')
    _add(0xc6 + n, 'xch', 1, ['a', ri]); _add(0xd6 + n, 'xchd', 1, ['a', ri])
    _add(0xe2 + n, 'movx', 1, ['a', ri]); _add(0xe6 + n, 'mov', 1, ['a', ri])
    _add(0xf2 + n, 'movx', 1, [ri, 'a']); _add(0xf6 + n, 'mov', 1, [ri, 'a'])
    _add(0x16 + n, 'dec', 1, [ri])
_add(0x10, 'jbc', 3, ['bit', 'rel'], 'cond')
_add(0x12, 'lcall', 3, ['addr16'], 'call')
_add(0x13, 'rrc', 1, ['a']); _add(0x14, 'dec', 1, ['a']); _add(0x15, 'dec', 2, ['dir'])
_add(0x20, 'jb', 3, ['bit', 'rel'], 'cond')
_add(0x22, 'ret', 1, [], 'ret'); _add(0x23, 'rl', 1, ['a'])
_add(0x24, 'add', 2, ['a', '#']); _add(0x25, 'add', 2, ['a', 'dir'])
_add(0x30, 'jnb', 3, ['bit', 'rel'], 'cond')
_add(0x32, 'reti', 1, [], 'ret'); _add(0x33, 'rlc', 1, ['a'])
_add(0x34, 'addc', 2, ['a', '#']); _add(0x35, 'addc', 2, ['a', 'dir'])
_add(0x40, 'jc', 2, ['rel'], 'cond')
_add(0x42, 'orl', 2, ['dir', 'a']); _add(0x43, 'orl', 3, ['dir', '#'])
_add(0x44, 'orl', 2, ['a', '#']); _add(0x45, 'orl', 2, ['a', 'dir'])
_add(0x50, 'jnc', 2, ['rel'], 'cond')
_add(0x52, 'anl', 2, ['dir', 'a']); _add(0x53, 'anl', 3, ['dir', '#'])
_add(0x54, 'anl', 2, ['a', '#']); _add(0x55, 'anl', 2, ['a', 'dir'])
_add(0x60, 'jz', 2, ['rel'], 'cond')
_add(0x62, 'xrl', 2, ['dir', 'a']); _add(0x63, 'xrl', 3, ['dir', '#'])
_add(0x64, 'xrl', 2, ['a', '#']); _add(0x65, 'xrl', 2, ['a', 'dir'])
_add(0x70, 'jnz', 2, ['rel'], 'cond')
_add(0x72, 'orl', 2, ['c', 'bit']); _add(0x73, 'jmp', 1, ['@a+dptr'], 'ind')
_add(0x74, 'mov', 2, ['a', '#'])
_add(0x75, 'mov', 3, ['dir', '#'])
_add(0x80, 'sjmp', 2, ['rel'], 'jmp')
_add(0x82, 'anl', 2, ['c', 'bit']); _add(0x83, 'movc', 1, ['a', '@a+pc'])
_add(0x84, 'div', 1, ['ab'])
_add(0x85, 'mov', 3, ['dir', 'dir'])  # NB: encoded src,dst -- fixed up below
_add(0x90, 'mov', 3, ['dptr', '#16'])
_add(0x92, 'mov', 2, ['bit', 'c']); _add(0x93, 'movc', 1, ['a', '@a+dptr'])
_add(0x94, 'subb', 2, ['a', '#']); _add(0x95, 'subb', 2, ['a', 'dir'])
_add(0xa0, 'orl', 2, ['c', '/bit']); _add(0xa2, 'mov', 2, ['c', 'bit'])
_add(0xa3, 'inc', 1, ['dptr']); _add(0xa4, 'mul', 1, ['ab'])
_add(0xa5, '.db', 1, [])  # reserved
_add(0xb0, 'anl', 2, ['c', '/bit']); _add(0xb2, 'cpl', 2, ['bit']); _add(0xb3, 'cpl', 1, ['c'])
_add(0xb4, 'cjne', 3, ['a', '#', 'rel'], 'cond'); _add(0xb5, 'cjne', 3, ['a', 'dir', 'rel'], 'cond')
_add(0xc0, 'push', 2, ['dir']); _add(0xc2, 'clr', 2, ['bit']); _add(0xc3, 'clr', 1, ['c'])
_add(0xc4, 'swap', 1, ['a']); _add(0xc5, 'xch', 2, ['a', 'dir'])
_add(0xd0, 'pop', 2, ['dir']); _add(0xd2, 'setb', 2, ['bit']); _add(0xd3, 'setb', 1, ['c'])
_add(0xd4, 'da', 1, ['a']); _add(0xd5, 'djnz', 3, ['dir', 'rel'], 'cond')
_add(0xe0, 'movx', 1, ['a', '@dptr']); _add(0xe4, 'clr', 1, ['a']); _add(0xe5, 'mov', 2, ['a', 'dir'])
_add(0xf0, 'movx', 1, ['@dptr', 'a']); _add(0xf4, 'cpl', 1, ['a']); _add(0xf5, 'mov', 2, ['dir', 'a'])
assert len(OPS) == 256, len(OPS)


def decode(code, pc):
    op = code[pc]
    mnem, size, spec, flow = OPS[op]
    if mnem == '.db' or pc + size > len(code):
        return None
    b = code[pc:pc + size]
    ops = _ops(spec, b, pc, size)
    if op == 0x85:          # MOV dst,src is encoded as 85 src dst
        ops = [ops[1], ops[0]]
    ins = Insn(pc, size, mnem, ops, raw=bytes(b))
    codeops = [v for k, v in ops if k == 'code']
    if flow == 'jmp':
        ins.targets, ins.falls = codeops, False
    elif flow == 'cond':
        ins.targets = codeops
    elif flow == 'call':
        ins.targets, ins.call = codeops, True
    elif flow == 'ret':
        ins.falls = False
    elif flow == 'ind':
        ins.falls, ins.indirect = False, True
    return ins


def fmt_op(kind, v, sym):
    """sym(kind, value) -> str or None for symbolic substitution."""
    s = sym(kind, v) if sym else None
    if s is not None:
        return s
    if kind in ('a', 'c', 'ab', 'dptr'):
        return kind
    if kind in ('@dptr', '@a+dptr', '@a+pc'):
        return kind
    if kind == '@r':
        return f'@r{v}'
    if kind == 'r':
        return f'r{v}'
    if kind == '#':
        return f'#0x{v:02x}'
    if kind == '#16':
        return f'#0x{v:04x}'
    if kind in ('dir', 'bit'):
        return f'0x{v:02x}'
    if kind == '/bit':
        return f'/0x{v:02x}'
    if kind == 'code':
        return f'0x{v:04x}'
    raise ValueError(kind)
