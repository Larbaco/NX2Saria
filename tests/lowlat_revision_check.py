# needs: clang, vma, vulkan
import os
import subprocess
import sys
from pathlib import Path

from c_build import ROOT, build, environment
import runtime_include

MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')
REVISIONS = ('1', '2', '3')


def vma_include():
    for d in (os.environ.get('VMA_INCLUDE'), MSYS_BIN.parent / 'include' / 'vma', ROOT / 'toolchain' / 'vma',
              Path('/usr/include')):
        if d and (Path(d) / 'vk_mem_alloc.h').is_file():
            return Path(d)
    sys.exit('lowlat_revision_check: vk_mem_alloc.h not found (docs/building.md)')


def main():
    env = environment()
    exe = build('lowlat_revision_check', '-std=gnu11', '-O1', '-Wall', '-Werror', '-Wno-unused-function',
                '-Wno-bitwise-instead-of-logical', '-fno-strict-aliasing',
                include=[*runtime_include.flags(), '-I', str(vma_include())])
    bad = 0
    for rev in REVISIONS:
        bad += subprocess.run([str(exe), rev], env=env).returncode != 0
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
