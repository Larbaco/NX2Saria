# needs: clang
import subprocess
import sys

from c_build import ROOT, compiler, environment, function, program

source = (ROOT / 'runtime' / 'main.c').read_text(encoding='utf-8')

FOREIGN = ['RTSSHooks64.dll', 'graphics-hook64.dll', 'GameOverlayRenderer64.dll', 'ReShade64.dll',
           'EOSOverlayVkLayer-Win64.dll', 'VkLayer_steam_fossilize64.dll', 'VkLayer_obs64.dll', 'obs-vulkan64.dll',
           'nvspcap64.dll', 'MirillisLayer.dll', 'VK_LAYER_bandicam_helper.dll']
OWN = ['VkLayer_khronos_validation.dll', 'amdvlk64.dll', 'nvoglv64.dll', 'nvngx_dlss.dll', 'ucrtbase.dll', 'SDL3.dll',
       'amd_fidelityfx_vk.dll', 'ntdll.dll', 'nx2navi_dlssg.dll', '']


def main():
    names = FOREIGN + OWN
    enum = source[source.index('enum { CRASH_NOTE_NONE'):]
    enum = enum[:enum.index('\n') + 1]
    src = ('#include <ctype.h>\n#include <stdio.h>\n#include <string.h>\n#include "vk_layers.h"\n' + function(source, 'static int foreign_hook(') + '\n'
           + enum + function(source, 'static int crash_module_note(')
           + '\nint main(int argc, char **argv) {\n    for (int i = 1; i < argc; i++) printf("%d\\n", foreign_hook(argv[i]));\n'
           '    printf("%d %d %d %d\\n", crash_module_note("RTSSHooks64.dll", 1), crash_module_note("ntdll.dll", 1),\n'
           '           crash_module_note("RTSSHooks64.dll", 0), crash_module_note("amdvlk64.dll", 0));\n'
           '    return 0;\n}\n')
    work = ROOT / 'build' / 'test' / 'foreign_hook'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'foreign_hook_check.c').write_text(src, encoding='utf-8')
    exe = work / program('foreign_hook_check')
    env = environment()
    subprocess.check_call([compiler(), '-O1', '-Wall', '-I', str(ROOT / 'runtime' / 'vk'), str(work / 'foreign_hook_check.c'), '-o', str(exe)], env=env)
    got = subprocess.run([str(exe), *names], env=env, capture_output=True, text=True, timeout=60).stdout.split()
    bad = 0
    for name, g in zip(names, got):
        want = '1' if name in FOREIGN else '0'
        if g != want:
            bad += 1
        print(f'{name or "(outside every module)"}: {"another program" if g == "1" else "not foreign"}'
              f'{"" if g == want else " FAIL"}')
    notes = got[len(names):]
    ok = notes == ['2', '2', '1', '0']
    print(f'crash note: on the RTSS thread (RTSSHooks64.dll, ntdll.dll) the RTSS note, elsewhere RTSSHooks64.dll foreign, '
          f'a driver none: {"ok" if ok else "FAIL " + str(notes)}')
    bad += not ok
    if len(got) != len(names) + 4:
        bad += 1
    print(f'foreign_hook_check: {"FAILED" if bad else "ok"}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
