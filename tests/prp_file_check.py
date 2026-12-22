# needs: clang
import importlib.util
import subprocess
import sys

from c_build import ROOT, build, environment


def main():
    work = ROOT / 'build' / 'test' / 'prp_file'
    work.mkdir(parents=True, exist_ok=True)
    env = environment()
    exe = build('prp_file_check', '-O1', '-Wall', '-Werror')
    rc = subprocess.run([str(exe), str(work)], env=env).returncode
    if rc:
        return rc
    sys.path.insert(0, str(ROOT / 'tools'))
    spec = importlib.util.spec_from_file_location('make_game', ROOT / 'tools' / 'make_game.py')
    mg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mg)
    want = {'programs': bytes(range(32)).hex(), 'answers': bytes(range(0x40, 0x60)).hex(),
            'translator': bytes(range(0x80, 0xa0)).hex()}
    got = mg.prepared_from(work)
    if got != want:
        print(f'FAIL: tools/make_game.py prepared_from reads {got}, the game wrote {want}')
        return 1
    print('prepared list file: tools/make_game.py reads what the game writes')
    return 0


if __name__ == '__main__':
    sys.exit(main())
