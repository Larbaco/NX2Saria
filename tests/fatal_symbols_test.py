import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from launcher import fatal_symbols, telemetry  # noqa: E402
from launcher.platform import game_executable  # noqa: E402

COFF_MAP = """Address  Size     Align Out     In      Symbol
00001000 1075c100  4096 .text
00001000 000004c0    16         C:/msys64/ucrt64/lib/crt2.o:(.text)
00001470 00000000     0                 WinMainCRTStartup
000b3b50 00083dff    16         main_main_0006.o:(.text)
000b3b50 00000000     0                 nan2_s
10585590 00022782    16         rt_third_party_imgui_imgui_widgets.o:(.text)
10585600 00000000     0                 ImGui::TabBarLayout(ImGuiTabBar*)
105a1c00 00000000     0                 ImGui::ButtonBehavior(ImRect const&, unsigned int, bool*, bool*, int)
"""

ELF_MAP = """             VMA              LMA     Size Align Out     In      Symbol
          2002e0           2002e0       1c     1 .interp
          2002e0           2002e0       1c     1         <internal>:(.interp)
             120              120       10     1 .tdata
        1150e000         1150e000     1000    16         rt_diag_fatal.o:(.text)
        1150e7d0         1150e7d0       93     1                 rt_fatal
        11600000         11600000    10000    16         main_main_0087.o:(.text)
"""

VERSION_LINE = '[host] version: NX2Saria 0.28.0, game 1.1.1'


class FatalSymbolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='nx2saria-fatal-symbols-'))
        self.game = self.tmp / 'game'
        (self.game / 'logs').mkdir(parents=True)
        game_executable(self.game).write_bytes(b'exe')
        self.lines = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, map_text, log_lines):
        (self.game / fatal_symbols.MAP_NAME).write_text(map_text, encoding='utf-8')
        (self.game / 'logs' / 'nx2saria.log').write_text('\n'.join(log_lines) + '\n', encoding='utf-8')

    def name(self, fatal):
        return fatal_symbols.name_fatal(fatal, self.game, self.lines.append)

    def test_a_runtime_address_gets_its_function_and_offset(self):
        self.write(COFF_MAP, [VERSION_LINE])
        got = self.name('abort (0x16) at host 00007FF74D3249A5 (nx2saria+0x105a49a5)')
        self.assertEqual(got, 'abort (0x16) at host 00007FF74D3249A5 (nx2saria+0x105a49a5 = '
                              'ImGui::ButtonBehavior+0x2da5)')
        self.assertIn('telemetry: the crash address nx2saria+0x105a49a5 is ImGui::ButtonBehavior+0x2da5', self.lines)

    def test_a_short_name_keeps_its_parameters(self):
        self.write(COFF_MAP, [VERSION_LINE])
        got = self.name('abort (0x16) at host 0000000000000000 (nx2saria+0x10585610)')
        self.assertIn('= ImGui::TabBarLayout(ImGuiTabBar*)+0x10)', got)

    def test_lifted_code_takes_the_function_the_log_named(self):
        self.write(COFF_MAP, [VERSION_LINE,
                              'FATAL: access violation (0xc0000005) at host 00007FF72F412AA7 (nx2saria+0xe2aa7), '
                              'reading address 0x48',
                              '  in lifted function f_700003ed00 = main+0x3ed00'])
        got = self.name('access violation (0xc0000005) at host 00007FF72F412AA7 (nx2saria+0xe2aa7), reading address 0x48')
        self.assertEqual(got, 'access violation (0xc0000005) at host 00007FF72F412AA7 (nx2saria+0xe2aa7 in lifted '
                              'function f_700003ed00), reading address 0x48')

    def test_lifted_code_without_its_log_line_gets_its_object(self):
        self.write(COFF_MAP, [VERSION_LINE])
        got = self.name('access violation (0xc0000005) at host 0 (nx2saria+0xe2aa7), reading address 0x48')
        self.assertIn('(nx2saria+0xe2aa7 in main_main_0006.o)', got)

    def test_linux_maps_count_from_the_first_section(self):
        self.write(ELF_MAP, [VERSION_LINE])
        got = self.name('access violation (0xb) at host 0x1150e7e0 (nx2saria+0x1130e7e0), reading address 0x10')
        self.assertIn('(nx2saria+0x1130e7e0 = rt_fatal+0x10)', got)

    def test_an_address_outside_every_object_gets_no_name(self):
        self.write(COFF_MAP, [VERSION_LINE])
        fatal = 'abort (0x16) at host 0 (nx2saria+0x7fffffff)'
        self.assertEqual(self.name(fatal), fatal)
        self.assertIn('outside the map', self.lines[-1])

    def test_a_long_name_is_cut_at_a_scope(self):
        self.assertEqual(fatal_symbols.short_name('(anonymous namespace)::Machine::' + 'x' * 70 + '::step'),
                         '(anonymous namespace)::Machine')

    def test_a_file_that_is_no_map_says_so(self):
        self.write('not a map\n00001000 00000010 4 .text\n', [VERSION_LINE])
        fatal = 'abort (0x16) at host 0 (nx2saria+0x1004)'
        self.assertEqual(self.name(fatal), fatal)
        self.assertIn('has no header of a linker map', self.lines[-1])

    def test_a_map_older_than_the_executable_names_nothing(self):
        self.write(COFF_MAP, [VERSION_LINE])
        old = time.time() - 3600
        os.utime(self.game / fatal_symbols.MAP_NAME, (old, old))
        fatal = 'abort (0x16) at host 0 (nx2saria+0x105a49a5)'
        self.assertEqual(self.name(fatal), fatal)
        self.assertIn('nx2navi.map is older than the executable', self.lines[-1])

    def test_no_map_and_other_modules_leave_the_line(self):
        (self.game / 'logs' / 'nx2saria.log').write_text(VERSION_LINE + '\n', encoding='utf-8')
        fatal = 'abort (0x16) at host 0 (nx2saria+0x105a49a5)'
        self.assertEqual(self.name(fatal), fatal)
        self.assertIn('no nx2navi.map in the game folder', self.lines[-1])
        self.write(COFF_MAP, [VERSION_LINE])
        other = 'access violation (0xc0000005) at host 00007FF809CDAF1C (nvoglv64.dll+0x178af1c), writing address 0'
        self.assertEqual(self.name(other), other)

    def test_a_recording_program_s_layer_is_named(self):
        fatal = 'access violation (0xc0000005) at host 00007FFCD52EF3AA (MirillisLayer.dll+0x1f3aa), reading address 0x8'
        self.assertEqual(self.name(fatal), 'access violation (0xc0000005) at host 00007FFCD52EF3AA (MirillisLayer.dll+'
                                           '0x1f3aa = Vulkan layer of Mirillis Action!), reading address 0x8')
        self.assertIn('Vulkan layer of Bandicam', self.name('access violation (0xc0000005) at host 0 '
                                                           '(VK_LAYER_bandicam_helper.dll+0x102c3), reading address 0'))

    def test_the_launcher_and_the_runtime_know_the_same_recording_layers(self):
        header = (ROOT / 'runtime' / 'vk' / 'vk_layers.h').read_text(encoding='utf-8')
        pairs = re.findall(r'\{"([a-z]+)", "([^"]+)"\}', header)
        self.assertEqual(tuple(pairs), fatal_symbols.RECORDING_LAYERS)

    def test_the_crash_summary_carries_the_name_within_its_300_characters(self):
        fatal = 'abort (0x16) at host 00007FF74D3249A5 (nx2saria+0x105a49a5)'
        self.write(COFF_MAP, [VERSION_LINE, 'FATAL: ' + fatal])
        made = telemetry.synthesize_crash(self.game, self.lines.append)
        self.assertEqual(made['fatal'], fatal[:-1] + ' = ImGui::ButtonBehavior+0x2da5)')
        self.assertLessEqual(len(made['fatal']), telemetry.FATAL_LIMIT)


if __name__ == '__main__':
    unittest.main()
