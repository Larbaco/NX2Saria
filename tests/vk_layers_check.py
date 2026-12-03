# needs: clang
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import runtime_include

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTION = """Build and run tests/vk_layers_check.c: runtime/vk/vk_layers.h's recording layers, vk_layers_off's words and
filters. On Linux with a Vulkan loader, runtime/vk/vk_layers.c runs too against an implicit test layer written into a
temporary XDG_DATA_HOME (a manifest whose library does not exist; the loader lists it all the same): with
vk_layers_off = 0 it is in the implicit layers line and named as Bandicam's; with recording it is kept out and gone
from the loader's list afterwards.

Usage: python tests/vk_layers_check.py
"""
LAYER = 'VK_LAYER_bandicam_helper_check'


def compiler():
    return os.environ.get('CC') or shutil.which('clang') or 'clang'


def run_live(exe, xdg, word):
    env = dict(os.environ, XDG_DATA_HOME=str(xdg))
    env.pop('VK_LOADER_LAYERS_DISABLE', None)
    env.pop('DISPLAY', None)
    r = subprocess.run([str(exe), word], env=env, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout.splitlines()


def main():
    if len(sys.argv) > 1:
        print(DESCRIPTION)
        return 0
    work = Path(tempfile.mkdtemp(prefix='nx2saria-vk-layers-'))
    try:
        exe = work / ('vk_layers_check.exe' if os.name == 'nt' else 'vk_layers_check')
        inc = [*runtime_include.flags()]
        subprocess.check_call([compiler(), '-O1', '-Wall', '-Werror', *inc, str(ROOT / 'tests' / 'vk_layers_check.c'),
                               '-o', str(exe)])
        rc = subprocess.run([str(exe)]).returncode
        if rc or os.name == 'nt' or not shutil.which('pkg-config'):
            return rc
        if subprocess.run(['pkg-config', '--exists', 'vulkan']).returncode:
            print('vk_layers_check: no Vulkan loader to build against; the live part is skipped')
            return rc
        live = work / 'vk_layers_live'
        libs = subprocess.run(['pkg-config', '--libs', 'vulkan'], capture_output=True, text=True).stdout.split()
        subprocess.check_call([compiler(), '-O1', '-Wall', '-Werror', '-Wno-bitwise-instead-of-logical', '-DLIVE', *inc,
                               str(ROOT / 'tests' / 'vk_layers_check.c'), '-o', str(live), *libs])
        xdg = work / 'xdg'
        (xdg / 'vulkan' / 'implicit_layer.d').mkdir(parents=True)
        (xdg / 'vulkan' / 'implicit_layer.d' / 'check.json').write_text(json.dumps({
            'file_format_version': '1.0.0',
            'layer': {'name': LAYER, 'type': 'GLOBAL', 'library_path': 'libVkLayer_nx2saria_check_missing.so',
                      'api_version': '1.3.0', 'implementation_version': '7', 'description': 'vk_layers_check',
                      'functions': {'vkNegotiateLoaderLayerInterfaceVersion': 'vkNegotiateLoaderLayerInterfaceVersion'},
                      'disable_environment': {'NX2SARIA_VK_LAYERS_CHECK_OFF': '1'}}}))
        fails = 0
        code, out = run_live(live, xdg, '0')
        implicit = next((l for l in out if l.startswith('LOG vk: implicit layers')), '')
        print(implicit[:300])
        if code or f'{LAYER} (Vulkan 1.3.0, version 7)' not in implicit or 'vk_layers_off = 0' not in implicit:
            print('vk_layers_check: FAIL: the test layer is not in the implicit layers line'); fails += 1
        if not any(f'vk: {LAYER} is the Vulkan layer of Bandicam' in l for l in out):
            print('vk_layers_check: FAIL: the test layer is not named as a recording program\'s'); fails += 1
        if f'AFTER {LAYER}' not in out:
            print('vk_layers_check: FAIL: with vk_layers_off = 0 the loader no longer lists the test layer'); fails += 1
        code, out = run_live(live, xdg, 'recording')
        print('\n'.join(l for l in out if l.startswith(('LOG vk: layers kept out', 'ENV'))))
        if code or 'ENV *bandicam*,*mirillis*' not in out or f'AFTER {LAYER}' in out:
            print('vk_layers_check: FAIL: vk_layers_off = recording did not keep the test layer out'); fails += 1
        if not any('It is kept out of the game' in l for l in out):
            print('vk_layers_check: FAIL: the line does not say the layer is kept out'); fails += 1
        print('vk_layers_check: the live part ' + ('FAILED' if fails else 'passed'))
        return 1 if fails else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
