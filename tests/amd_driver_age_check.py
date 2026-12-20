# needs: clang
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT / 'runtime'
MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')
DESCRIPTION = """Check the warning for AMD's Vulkan driver older than 2.0.262 on Windows.

Builds tests/amd_driver_age_check.c on runtime/vk/amd_driver_age.h alone: which driver versions count as old (2.0.233
does, 2.0.262, 2.0.279 and 2.0.4xx do not, another driver or Linux never), the version text, and the file that keeps the
notice to once per driver version. Then checks statically that the device's driver is checked right after it is
chosen (runtime/vk/vk_device.c), that the notice is shown only from the game's own start (runtime/vk/vk_sync.c
vk_sync_start(), not from the probes that call vk_init()), and that every language has the notice's four texts."""
IDS = ('UI_OLD_AMD_DRIVER_TITLE', 'UI_OLD_AMD_DRIVER_TEXT', 'UI_OLD_AMD_DRIVER_OPEN', 'UI_OLD_AMD_DRIVER_CONTINUE')
LANGS = ('text_en', 'text_ru', 'text_pt_br', 'text_zh_hans')


def compiler():
    if os.environ.get('CC'):
        return os.environ['CC']
    if os.name == 'nt' and (MSYS_BIN / 'clang.exe').exists():
        return str(MSYS_BIN / 'clang.exe')
    return shutil.which('clang') or 'clang'


def body(src, head):
    m = re.search(re.escape(head) + r'\s*\{', src)
    if not m:
        return ''
    depth, k = 0, m.end() - 1
    for e in range(k, len(src)):
        depth += {'{': 1, '}': -1}.get(src[e], 0)
        if not depth:
            return src[k + 1:e]
    return ''


def static_checks():
    fails = []
    dev = (RT / 'vk' / 'vk_device.c').read_text(encoding='utf-8')
    a, b = dev.find('vk_caps_driver(g_vk.phys);'), dev.find('vk_old_driver_check(g_vk.props.deviceName')
    if not 0 <= a < b or dev.count('vk_old_driver_check(') != 1:
        fails.append('vk_device.c does not check the driver once, right after vk_caps_driver()')
    sync = body((RT / 'vk' / 'vk_sync.c').read_text(encoding='utf-8'), 'void vk_sync_start(void)')
    a, b = sync.find('if (!vk_init())'), sync.find('vk_old_driver_notice();')
    if not 0 <= a < b:
        fails.append('vk_sync_start does not show the notice right after vk_init()')
    for path in sorted(RT.rglob('*.c*')):
        if path.name in ('vk_sync.c', 'vk_old_driver.c'):
            continue
        if 'vk_old_driver_notice(' in path.read_text(encoding='utf-8', errors='replace'):
            fails.append(f'{path.relative_to(ROOT)} shows the notice: only the game\'s start may')
    od = (RT / 'vk' / 'vk_old_driver.c').read_text(encoding='utf-8')
    for i in IDS:
        if f'menu_text({i})' not in od:
            fails.append(f'vk_old_driver.c does not use {i}')
    if 'SDL_ShowMessageBox(' not in od or 'ESCAPEKEY_DEFAULT' not in od:
        fails.append('the notice is not a message box whose Escape goes on')
    text = (RT / 'ui' / 'ui_text.c').read_text(encoding='utf-8')
    for lang in LANGS:
        start = text.find(f'static const char *const {lang}[')
        block = text[start:text.find('\n};', start)] if start >= 0 else ''
        for i in IDS:
            m = re.search(r'\[' + i + r'\] = "((?:[^"\\]|\\.)*)"', block)
            if not m:
                fails.append(f'{lang} has no {i}')
            elif i == 'UI_OLD_AMD_DRIVER_TEXT' and (m.group(1).count('%s') != 2 or '%' in m.group(1).replace('%s', '')):
                fails.append(f'{lang} {i} must hold the two %s (the version, the minimum) and no other %')
            elif i == 'UI_OLD_AMD_DRIVER_TEXT' and 'amd.com' not in m.group(1):
                fails.append(f'{lang} {i} does not name AMD\'s site')
    return fails


def main():
    if '--help' in sys.argv:
        print(DESCRIPTION)
        return 0
    work = ROOT / 'build' / 'test' / 'amd_driver_age'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / ('amd_driver_age_check.exe' if os.name == 'nt' else 'amd_driver_age_check')
    env = dict(os.environ)
    if os.name == 'nt' and MSYS_BIN.exists():
        env['PATH'] = str(MSYS_BIN) + os.pathsep + env.get('PATH', '')
    subprocess.check_call([compiler(), '-O1', '-Wall', '-Wextra', '-Werror', '-I', str(RT / 'vk'),
                           str(ROOT / 'tests' / 'amd_driver_age_check.c'), '-o', str(exe)], env=env)
    bad = subprocess.run([str(exe)], env=env).returncode != 0
    fails = static_checks()
    for f in fails:
        print('FAIL', f)
    print(f'static: {"FAILED" if fails else "ok"}')
    return 1 if bad or fails else 0


if __name__ == '__main__':
    sys.exit(main())
