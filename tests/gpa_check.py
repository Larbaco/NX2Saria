# needs: clang, vma
import sys
from pathlib import Path

from c_build import ROOT, build, run
import runtime_include

MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')


def vma_include():
    for d in (MSYS_BIN.parent / 'include' / 'vma', ROOT / 'toolchain' / 'vma', Path('/usr/include')):
        if (d / 'vk_mem_alloc.h').is_file():
            return d
    sys.exit('gpa_check: vk_mem_alloc.h not found (docs/building.md)')


def main():
    exe = build('gpa_check', '-std=gnu11', '-O1', '-Wall', '-fno-strict-aliasing',
                sources=[ROOT / 'runtime' / 'vk' / 'vk_gpa.c'],
                include=[*runtime_include.flags(), '-I', str(vma_include())])
    return run(exe)


if __name__ == '__main__':
    sys.exit(main())
