import os
import shutil
import subprocess
from pathlib import Path

import runtime_include

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT / 'runtime'
MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')
WIN = os.name == 'nt'
PLATFORM_SOURCES = [RT / 'platform' / ('win32.c' if WIN else 'linux.c'), RT / 'platform' / 'common.c']
PLATFORM_ALONE = [*PLATFORM_SOURCES, ROOT / 'tests' / 'platform_stand_ins.c']
PLATFORM_LIBS = ['-lbcrypt', '-lws2_32', '-lpsapi', '-lwinmm', '-ldbghelp', '-lshell32', '-lole32', '-luser32',
                 '-ladvapi32'] if WIN else ['-lpthread']


def tool(name):
    if WIN and (MSYS_BIN / f'{name}.exe').exists():
        return str(MSYS_BIN / f'{name}.exe')
    return shutil.which(name) or name


def compiler(name='clang', variable='CC'):
    return os.environ.get(variable) or tool(name)


def environment():
    env = dict(os.environ)
    if WIN and MSYS_BIN.exists():
        env['PATH'] = str(MSYS_BIN) + os.pathsep + env.get('PATH', '')
    return env


def program(name):
    return f'{name}.exe' if WIN else name


def build(name, *flags, sources=(), include=None, libs=()):
    work = ROOT / 'build' / 'test' / name.removesuffix('_check')
    work.mkdir(parents=True, exist_ok=True)
    exe = work / program(name)
    subprocess.check_call([compiler(), *flags, *(runtime_include.flags() if include is None else include),
                           str(ROOT / 'tests' / f'{name}.c'), *map(str, sources), '-o', str(exe), *libs],
                          env=environment())
    return exe


def run(exe, *args, timeout=None):
    return subprocess.run([str(exe), *map(str, args)], env=environment(), timeout=timeout).returncode


def check(name, *flags, timeout=None, **parts):
    exe = build(name, *flags, **parts)
    try:
        return run(exe, timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f'{name}: FAIL: the check did not end within {timeout} s')
        return 1


def function(source, signature):
    start = source.index(signature)
    brace = source.index('{', start)
    depth, end = 1, brace + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


def cut(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i)]
