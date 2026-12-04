# needs: spirv-val
import importlib.util
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')
DESCRIPTION = """The per-object motion fragment shader that tools/make_mvobj_fs.py assembles is valid SPIR-V.

Runs the generator in memory (it writes nothing), puts input locations in the Location word as
runtime/vk/vk_exec_draw.c mo_fs() does, and passes each module to spirv-val (Vulkan 1.1, as tools/build_shaders.py
targets the runtime's shaders). The shader once selected a vec4 with a scalar condition, which SPIR-V before 1.4 does
not allow (VUID-VkShaderModuleCreateInfo-pCode-08737 under the validation layer, at locations 13 and 15)."""


def tool(name):
    if os.name == 'nt' and (MSYS_BIN / (name + '.exe')).exists():
        return str(MSYS_BIN / (name + '.exe'))
    return shutil.which(name) or name


def main():
    if '--help' in sys.argv:
        print(DESCRIPTION)
        return 0
    spec = importlib.util.spec_from_file_location('make_mvobj_fs', ROOT / 'tools' / 'make_mvobj_fs.py')
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    words, at = list(gen.w), gen.a.loc_word
    fails = 0
    with tempfile.TemporaryDirectory() as tmp:
        for loc in (0, 13, 15, 31):
            w = list(words)
            w[at] = loc
            f = Path(tmp) / ('mvobj_%d.spv' % loc)
            f.write_bytes(struct.pack('<%dI' % len(w), *w))
            v = subprocess.run([tool('spirv-val'), '--target-env', 'vulkan1.1', str(f)], capture_output=True, text=True)
            lines = [ln for ln in (v.stdout + v.stderr).splitlines() if ln.strip()]
            print('location %d: spirv-val %s%s' % (loc, 'ok' if not v.returncode else 'FAILED',
                                                   '' if not lines else ': ' + ' '.join(lines[:2])))
            fails += v.returncode != 0
    print('mvobj_fs_check: %s' % ('FAILED' if fails else 'passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
