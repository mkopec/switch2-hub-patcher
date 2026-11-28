"""Assemble an absolute-address patch (asm/*.asm) with SDCC and check that it
only writes inside the expected CODE regions."""
import shutil
import subprocess
import tempfile
from pathlib import Path

ASM = Path(__file__).resolve().parent / 'asm'


def parse_hex(text, regions, entries):
    memory = {}
    ended = False
    for line in text.splitlines():
        if not line:
            continue
        if ended or not line.startswith(':'):
            raise ValueError('bad HEX ordering')
        record = bytes.fromhex(line[1:])
        if len(record) < 5 or len(record) != record[0] + 5 or sum(record) & 255:
            raise ValueError('bad HEX length/checksum')
        n, address, kind = record[0], int.from_bytes(record[1:3], 'big'), record[3]
        if kind == 1 and n == 0 and address == 0:
            ended = True
        elif kind == 0:
            for i, byte in enumerate(record[4:-1]):
                at = address + i
                if at in memory or not any(lo <= at < hi for lo, hi in regions):
                    raise ValueError(f'overlay byte {at:04X} outside its regions')
                memory[at] = byte
        else:
            raise ValueError('unsupported HEX record')
    if not ended or not all(at in memory for at in entries):
        raise ValueError('missing entry point or EOF')
    return memory


def assemble(name, regions, entries):
    """Assemble asm/<name>.asm; returns {address: byte}."""
    with tempfile.TemporaryDirectory(prefix=f'vl103-{name}-') as directory:
        directory = Path(directory)
        shutil.copyfile(ASM / f'{name}.asm', directory / f'{name}.asm')
        for command in (['sdas8051', '-los', f'{name}.asm'],
                        ['sdld', '-n', '-i', f'{name}.rel']):
            result = subprocess.run(command, cwd=directory, text=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=30)
            if result.returncode:
                raise RuntimeError(result.stdout)
        return parse_hex((directory / f'{name}.ihx').read_text(), regions, entries)
