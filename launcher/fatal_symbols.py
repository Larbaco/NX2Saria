import bisect
import re
from pathlib import Path

from .build import FATAL_TAIL, game_log_path
from .platform import game_executable

MAP_NAME = 'nx2navi.map'
STALE_S = 60
NAME_MAX = 60
EXE_ADDRESS = re.compile(r'\(nx2saria\+(0x[0-9a-f]+)\)')
MODULE_ADDRESS = re.compile(r'\(([^()+]+)\+(0x[0-9a-f]+)\)')
RECORDING_LAYERS = (('bandicam', 'Bandicam'), ('mirillis', 'Mirillis Action!'))
LIFTED = re.compile(r'^\s+in lifted function (f_[0-9a-f]+)\b')
LIFTED_OBJECT = re.compile(r'^(main|sdk|subsdk\d*)_')
COFF_LINE = re.compile(r'^\s*([0-9a-f]+)\s+([0-9a-f]+)\s+(\d+)\s+(.*)$')
ELF_LINE = re.compile(r'^\s*([0-9a-f]+)\s+[0-9a-f]+\s+([0-9a-f]+)\s+(\d+)\s+(.*)$')


class ExeMap:
    def __init__(self, symbols, objects, base):
        self.symbols = sorted(symbols)
        self.objects = sorted(objects)
        self.base = base
        self._sa = [a for a, _ in self.symbols]
        self._oa = [a for a, _, _ in self.objects]

    def name(self, offset):
        at = offset + self.base
        j = bisect.bisect_right(self._oa, at) - 1
        obj = self.objects[j] if j >= 0 and at < self.objects[j][0] + self.objects[j][1] else None
        if obj is None:
            return ''
        if LIFTED_OBJECT.match(obj[2]):
            return f'in {obj[2]}'
        i = bisect.bisect_right(self._sa, at) - 1
        if i >= 0 and self.symbols[i][0] >= obj[0]:
            start, sym = self.symbols[i]
            return f'{short_name(sym)}+{at - start:#x}'
        return f'in {obj[2]}'


def short_name(sym):
    if len(sym) <= NAME_MAX:
        return sym
    cut = sym.find('(', 1)
    if 0 < cut <= NAME_MAX:
        return sym[:cut]
    head = sym[:NAME_MAX]
    cut = head.rfind('::')
    return head[:cut] if cut > 0 else head


def object_name(text):
    name = text.strip().split(':(')[0]
    return re.split(r'[/\\]', name)[-1]


def parse_map(lines):
    lines = iter(lines)
    header = next(lines, '')
    elf = 'VMA' in header
    col_in, col_sym = header.find(' In ') + 1, header.find('Symbol')
    if col_in <= 0 or col_sym <= 0:
        return None
    pattern = ELF_LINE if elf else COFF_LINE
    symbols, objects, first = [], [], None
    for line in lines:
        m = pattern.match(line)
        if not m:
            continue
        addr, size, text = int(m.group(1), 16), int(m.group(2), 16), m.group(4)
        rest = text.strip()
        if not addr or not rest:
            continue
        col = m.start(4) + len(text) - len(text.lstrip())
        if col >= col_sym:
            if ' = ' not in rest:
                symbols.append((addr, rest))
        elif col >= col_in:
            if '(.text' in rest and size:
                objects.append((addr, size, object_name(rest)))
        elif first is None:
            first = addr
    base = (first & ~0xfff) if elf and first is not None else 0
    return ExeMap(symbols, objects, base)


def load_map(game_dir):
    if not game_dir:
        return None, 'no game folder'
    path = Path(game_dir) / MAP_NAME
    exe = game_executable(game_dir)
    try:
        map_time = path.stat().st_mtime
    except OSError:
        return None, f'no {MAP_NAME} in the game folder'
    try:
        if exe.stat().st_mtime - map_time > STALE_S:
            return None, f'{MAP_NAME} is older than the executable'
    except OSError:
        pass
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            exe_map = parse_map(f)
        return exe_map, '' if exe_map else f'{MAP_NAME} has no header of a linker map'
    except OSError as e:
        return None, f'{MAP_NAME} could not be read: {e}'


def lifted_after_fatal(game_dir):
    try:
        with open(game_log_path(game_dir), 'rb') as f:
            f.seek(max(0, f.seek(0, 2) - FATAL_TAIL))
            lines = f.read().decode('utf-8', 'replace').splitlines()
    except OSError:
        return ''
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].startswith('FATAL: '):
            for line in lines[i + 1:i + 6]:
                m = LIFTED.match(line)
                if m:
                    return m.group(1)
            return ''
    return ''


def recording_program(module):
    low = (module or '').lower()
    return next((program for word, program in RECORDING_LAYERS if word in low), '')


def name_layer(fatal, log=None):
    m = MODULE_ADDRESS.search(fatal or '')
    program = recording_program(m.group(1)) if m else ''
    if not program:
        return fatal
    if log:
        log(f'telemetry: the crash is in {m.group(1)}, the Vulkan layer of {program}, a recording program')
    return fatal[:m.end() - 1] + f' = Vulkan layer of {program}' + fatal[m.end() - 1:]


def name_fatal(fatal, game_dir, log=None, exe_map=None):
    m = EXE_ADDRESS.search(fatal or '')
    if not m:
        return name_layer(fatal, log)
    why = ''
    if exe_map is None:
        exe_map, why = load_map(game_dir)
    named = exe_map.name(int(m.group(1), 16)) if exe_map else ''
    lifted = lifted_after_fatal(game_dir) if game_dir else ''
    if lifted:
        named = f'in lifted function {lifted}'
    if not named:
        if log:
            log(f'telemetry: the crash address nx2saria+{m.group(1)} has no name: {why or "outside the map"}')
        return fatal
    if log:
        log(f'telemetry: the crash address nx2saria+{m.group(1)} is {named}')
    sep = ' ' if named.startswith('in ') else ' = '
    return fatal[:m.end() - 1] + sep + named + fatal[m.end() - 1:]
