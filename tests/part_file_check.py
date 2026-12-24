# needs: clang
import shutil
import subprocess
import sys

from c_build import PLATFORM_ALONE, PLATFORM_LIBS, ROOT, build, environment


def main():
    work = ROOT / 'build' / 'test' / 'part_file'
    shutil.rmtree(work / 'files', ignore_errors=True)
    (work / 'files').mkdir(parents=True)
    env = environment()
    exe = build('part_file_check', '-O1', '-g', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                '-march=x86-64-v3', sources=PLATFORM_ALONE, libs=['-lm', *PLATFORM_LIBS])
    files = work / 'files'
    code = subprocess.run([str(exe), str(files)], env=env, timeout=120).returncode
    if code:
        return code

    killed = files / 'killed.tsv'
    killed.write_text('the whole older file\n', encoding='utf-8')
    p = subprocess.Popen([str(exe), str(files), 'hang'], env=env, stdout=subprocess.PIPE, text=True)
    try:
        said = p.stdout.readline().strip()
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
    fails = []
    if said != 'writing':
        fails.append(f'the writer did not start ({said!r})')
    if killed.read_text(encoding='utf-8') != 'the whole older file\n':
        fails.append('the older file changed although the new one was never complete')
    part = killed.with_name('killed.tsv.part')
    if not part.is_file() or part.read_text(encoding='utf-8') != 'the first half of the new file\n':
        fails.append('the half that was written is not in killed.tsv.part')
    for f in fails:
        print('FAIL:', f)
    print('part_file_check: the killed writer left %s' % ('a wrong file' if fails else 'the older file whole'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
