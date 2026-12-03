# needs: clang
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')
DESCRIPTION = """Build and run tests/imgui_nav_check.cpp: Dear ImGui as the menu sets it up (runtime/ui/imgui_nav.h), the pad's
Menu button held while a keyboard navigation key is pressed, then Alt alone. Without imgui_nav_setup() the context's
Alt-toggle key is ImGuiKey_None there and ImGui's own assertion ends the run (the abort players reported); with it
none fails. No GPU, no game files.

Usage: python tests/imgui_nav_check.py
"""


def compiler():
    if os.environ.get('CXX'):
        return os.environ['CXX']
    if os.name == 'nt' and (MSYS_BIN / 'clang++.exe').exists():
        return str(MSYS_BIN / 'clang++.exe')
    return shutil.which('clang++') or 'clang++'


def main():
    if len(sys.argv) > 1:
        print(DESCRIPTION)
        return 0
    work = ROOT / 'build' / 'test' / 'imgui_nav'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / ('imgui_nav_check.exe' if os.name == 'nt' else 'imgui_nav_check')
    env = dict(os.environ)
    if os.name == 'nt' and MSYS_BIN.exists():
        env['PATH'] = str(MSYS_BIN) + os.pathsep + env.get('PATH', '')
    subprocess.run([compiler(), '-std=c++17', '-O1', '-w', '-I', str(ROOT / 'runtime' / 'third_party' / 'imgui'), '-I',
                    str(ROOT / 'runtime'), str(ROOT / 'tests' / 'imgui_nav_check.cpp'), '-o', str(exe)], check=True,
                   env=env)
    old = subprocess.run([str(exe), '--old'], capture_output=True, text=True, env=env)
    new = subprocess.run([str(exe)], capture_output=True, text=True, env=env)
    print(old.stdout.strip())
    print(new.stdout.strip())
    fails = 0
    if old.returncode != 70 or 'IsNamedKey(key)' not in old.stdout:
        print(f'imgui_nav_check: FAIL: without imgui_nav_setup the assertion did not fire (exit {old.returncode}): '
              f'the case no longer reproduces the abort, so it proves nothing')
        fails += 1
    if new.returncode != 0:
        print(f'imgui_nav_check: FAIL: with imgui_nav_setup the run ended with {new.returncode}')
        fails += 1
    print('imgui_nav_check: ' + ('FAILED' if fails else 'passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
