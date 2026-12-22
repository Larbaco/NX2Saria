# needs: clang
import subprocess
import sys

from c_build import ROOT, build, environment


def main():
    work = ROOT / 'build' / 'test' / 'pipeline_cache_file'
    work.mkdir(parents=True, exist_ok=True)
    env = environment()
    exe = build('pipeline_cache_file_check', '-O1', '-Wall', '-Werror')
    return subprocess.run([str(exe), str(work)], env=env, timeout=600).returncode


if __name__ == '__main__':
    sys.exit(main())
