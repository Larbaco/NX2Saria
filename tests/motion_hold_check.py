# needs: clang
import os
import shutil
import subprocess
import sys
from pathlib import Path
import runtime_include

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests' / 'diff'))
try:
    from common import MSYS_BIN, compiler  # noqa: E402
except ImportError:
    MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')

    def compiler():
        if os.environ.get('CC'):
            return os.environ['CC']
        if os.name == 'nt' and (MSYS_BIN / 'clang.exe').exists():
            return str(MSYS_BIN / 'clang.exe')
        return shutil.which('clang') or 'clang'


def main():
    work = ROOT / 'build' / 'test' / 'motion_hold'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / ('motion_hold_check.exe' if os.name == 'nt' else 'motion_hold_check')
    env = dict(os.environ)
    if os.name == 'nt' and MSYS_BIN.exists():
        env['PATH'] = str(MSYS_BIN) + os.pathsep + env.get('PATH', '')
    subprocess.check_call([compiler(), '-O1', '-Wall', '-Werror', *runtime_include.flags(),
                           str(ROOT / 'tests' / 'motion_hold_check.c'), '-o', str(exe)], env=env)
    rc = subprocess.run([str(exe)], env=env).returncode
    owner = (ROOT / 'runtime' / 'input' / 'motion_owner.c').read_text(encoding='utf-8')
    memory = (ROOT / 'runtime' / 'memory.c').read_text(encoding='utf-8')
    static = [
        ('motion_owner.c asks memory.c whether the heap went lazy', 'mem_heap_lazy()' in owner),
        ('motion_owner.c chooses with motion_hold_on(), the rule checked above', 'motion_hold_on(hold_knob, lazy)' in owner),
        ('motion_owner.c does not read the setting, which takes auto for on', 'NX2SARIA_HEAP_LAZY' not in owner),
        ('the hold is chosen in the capture, after the first SetHeapSize', 'hold_decide();' in owner.split(
            'void motion_owner_capture(')[-1].split('\n}\n')[0]),
        ('mem_heap_lazy() reads the heap_lazy that heap_lazy_decide() stores',
         'int mem_heap_lazy(void)' in memory and '__atomic_load_n(&heap_lazy, __ATOMIC_ACQUIRE)' in memory),
    ]
    for what, ok in static:
        print(f'static: {what}: {"ok" if ok else "FAIL"}')
    return rc or int(not all(ok for _, ok in static))


if __name__ == '__main__':
    sys.exit(main())
