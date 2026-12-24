# needs: clang
import argparse
import subprocess
from pathlib import Path

from c_build import ROOT, compiler, environment, program

DESCRIPTION = """Build and run the mesh pipeline key reporting guard without a GPU or game data."""


def main():
    ap = argparse.ArgumentParser(description=DESCRIPTION)
    ap.add_argument('--work', type=Path, default=ROOT / 'build' / 'test' / 'mesh-pipeline-check')
    a = ap.parse_args()
    a.work = a.work.resolve()
    a.work.mkdir(parents=True, exist_ok=True)
    cc = compiler()
    exe = a.work / program('mesh_pipeline_check')
    env = environment()
    subprocess.run([cc, '-std=gnu11', '-O1', '-Wall', '-Werror', str(ROOT / 'tests' / 'mesh_pipeline_check.c'),
                    '-o', str(exe)], check=True, env=env)
    return subprocess.run([str(exe)], env=env).returncode


if __name__ == '__main__':
    raise SystemExit(main())
