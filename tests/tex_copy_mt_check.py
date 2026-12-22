# needs: clang, vma
import subprocess
import sys
from pathlib import Path

from c_build import PLATFORM_ALONE, PLATFORM_LIBS, ROOT, compiler, environment, program
import runtime_include

MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')


def vma_include():
    for d in (MSYS_BIN.parent / 'include' / 'vma', ROOT / 'toolchain' / 'vma', Path('/usr/include')):
        if (d / 'vk_mem_alloc.h').is_file():
            return d
    sys.exit('tex_copy_mt_check: vk_mem_alloc.h not found (docs/building.md)')


def main():
    work = ROOT / 'build' / 'test' / 'tex_copy_mt'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / program('tex_copy_mt_check')
    env = environment()
    rt = ROOT / 'runtime'
    subprocess.check_call([compiler(), '-O1', '-g', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                           '-march=x86-64-v3', *runtime_include.flags(rt), '-I', str(vma_include()),
                           str(ROOT / 'tests' / 'tex_copy_mt_check.c'), str(rt / 'gfx' / 'tex_deswizzle.c'), str(rt / 'par_jobs.c'), *map(str, PLATFORM_ALONE), '-o', str(exe), '-lzstd', '-lm',
                           *PLATFORM_LIBS], env=env)
    return subprocess.run([str(exe)], env=env, timeout=300).returncode


if __name__ == '__main__':
    sys.exit(main())
