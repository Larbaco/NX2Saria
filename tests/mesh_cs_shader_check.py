# needs: clang, glslc, spirv-val
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')
DESCRIPTION = """The compute modules the mesh fallback makes from a mesh or task program declare Shader.

A mesh or task shader that declares only MeshShadingEXT (glslc's, as the probe's own runtime/shaders/meshfb_probe_m.mesh
and meshfb_probe_t.task) has Shader only through it; runtime/gfx/mesh_fb.c drops MeshShadingEXT, so it puts Shader in
its place. Builds the two programs with glslc as tools/build_shaders.py does, runs meshfb_mesh_cs and meshfb_task_cs on
them, and checks the capability and that spirv-val (Vulkan 1.2) no longer finds the memory model without it. glslc's
modules also name the old entry function and its locals, and the converter keeps the names of what it does not remove
(so the translator's modules stay as they were): spirv-val reports those names, which this check prints and allows."""


def tool(name):
    if os.name == 'nt' and (MSYS_BIN / (name + '.exe')).exists():
        return str(MSYS_BIN / (name + '.exe'))
    return shutil.which(name) or name


def main():
    if '--help' in sys.argv:
        print(DESCRIPTION)
        return 0
    work = ROOT / 'build' / 'test' / 'mesh_cs_shader'
    work.mkdir(parents=True, exist_ok=True)
    spv = {}
    for name, stage in (('meshfb_probe_m', 'mesh'), ('meshfb_probe_t', 'task')):
        out = work / (name + '.spv')
        src = ROOT / 'runtime' / 'shaders' / (name + '.' + stage)
        opt = [] if '// build_shaders: keep functions' in src.read_text(encoding='utf-8') else ['-O']
        subprocess.check_call([tool('glslc'), *opt, '--target-env=vulkan1.2', '-fshader-stage=' + stage,
                               str(src), '-o', str(out)])
        spv[stage] = out
    exe = work / ('mesh_cs_shader_check.exe' if os.name == 'nt' else 'mesh_cs_shader_check')
    cc = os.environ.get('CC') or tool('clang')
    subprocess.check_call([cc, '-std=gnu11', '-O1', '-Wall', '-Werror', '-I', str(ROOT / 'runtime' / 'gfx'),
                           str(ROOT / 'tests' / 'mesh_cs_shader_check.c'), str(ROOT / 'runtime' / 'gfx' / 'mesh_fb.c'),
                           '-o', str(exe)])
    rc = subprocess.run([str(exe), str(spv['mesh']), str(spv['task']), str(work)]).returncode
    sys.stdout.flush()
    for name in ('fb_mesh', 'fb_task'):
        f = work / (name + '.spv')
        if not f.exists():
            continue
        v = subprocess.run([tool('spirv-val'), '--target-env', 'vulkan1.2', str(f)], capture_output=True, text=True)
        lines = [ln for ln in (v.stdout + v.stderr).splitlines() if ln.strip()]
        bad = [ln for ln in lines if 'MemoryModel' in ln or 'capabilit' in ln.lower()]
        names = v.returncode and not bad and any('forward referenced IDs' in ln for ln in lines)
        state = 'ok' if not v.returncode else 'FAILED' if not names else 'only names of removed ids (allowed)'
        print('%s: spirv-val %s%s' % (name, state, '' if not lines else ': ' + lines[0]))
        if v.returncode and not names:
            rc = 1
    print('mesh_cs_shader_check: %s' % ('FAILED' if rc else 'passed'))
    return rc


if __name__ == '__main__':
    sys.exit(main())
