# needs: clang
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from launcher import commit

DESCRIPTION = """Build and run tests/fatal_numbers_check.c: each fatal line of runtime/fatal_text.h made with its widest
numbers (6-digit MB and MiB, 64-bit counts, the longest Win32 advice) keeps its numbers within the characters the
telemetry keeps of a fatal line. Also checks that limit against telemetry/src/validate.ts and that the launcher still
recognises the commit line it made. No game files.

Usage: python tests/fatal_numbers_check.py
"""


def main():
    if len(sys.argv) > 1:
        print(DESCRIPTION)
        return 0
    kept = re.search(r'#define FATAL_KEPT_CHARS (\d+)', (ROOT / 'runtime' / 'fatal_text.h').read_text()).group(1)
    server = re.search(r'\bfatal: str\((\d+)\)', (ROOT / 'telemetry' / 'src' / 'validate.ts').read_text()).group(1)
    if kept != server:
        print(f'fatal_numbers_check: FAIL: runtime/fatal_text.h keeps {kept} characters, the telemetry server {server}')
        return 1
    cc = os.environ.get('CC') or shutil.which('clang') or shutil.which('cc')
    if not cc:
        print('fatal_numbers_check: no C compiler found', file=sys.stderr)
        return 2
    work = ROOT / 'build' / 'test' / 'fatal_numbers'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / ('fatal_numbers_check.exe' if os.name == 'nt' else 'fatal_numbers_check')
    subprocess.run([cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-Wformat=2', str(ROOT / 'tests' / 'fatal_numbers_check.c'),
                    '-o', str(exe)], check=True)
    run = subprocess.run([str(exe)], capture_output=True, text=True)
    out = [l for l in run.stdout.splitlines() if not l.startswith('COMMIT ')]
    print('\n'.join(out))
    line = next((l[len('COMMIT '):] for l in run.stdout.splitlines() if l.startswith('COMMIT ')), None)
    if line is None:
        print(f'fatal_numbers_check: FAIL: the check printed no commit line (exit {run.returncode})')
        return 1
    summary = commit.fatal_summary(line[:int(server)])
    if 'Win32 1455 ERROR_COMMITMENT_LIMIT' not in summary:
        print('fatal_numbers_check: FAIL: the launcher does not recognise the commit line as the telemetry keeps it')
        return 1
    print('ok: the launcher recognises the commit line as the telemetry keeps it')
    if run.returncode:
        print('fatal_numbers_check: FAIL')
        return 1
    print('fatal_numbers_check: passed')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
