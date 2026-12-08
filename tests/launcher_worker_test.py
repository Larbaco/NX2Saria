import json
import http.server
import threading
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class MinuteInstallTest(unittest.TestCase):
    def update(self, block):
        from launcher import worker_update
        update = worker_update.WorkerUpdate.__new__(worker_update.WorkerUpdate)
        update.ctx = type('Ctx', (), {})()
        update.ctx.settings = {'auto_install': True}
        update.ctx.lines = []
        update.ctx.log = update.ctx.lines.append
        update.enabled, update.applied, update.failed, update.release = True, None, '', None
        update.waiting, update.refused, update.why, update.error = False, None, '', ''
        update.ready = lambda release: {'version': '9.9.9'}
        update.block = lambda *args: block[0]
        update.installs = []

        def install(game, release, why, **kwargs):
            update.installs.append(why)
            update.waiting = False
            return True
        update.install = install
        return update

    def state(self):
        return {'game': '', 'running': False, 'busy': False, 'locked': True}

    def test_the_minute_installs_only_an_update_that_waited_once(self):
        block = ['']
        update = self.update(block)
        update.auto('minute', **self.state())
        self.assertEqual(update.installs, [])
        block[0] = 'game_running'
        update.auto('stage', **self.state())
        update.auto('minute', **self.state())
        self.assertEqual(update.installs, [])
        self.assertTrue(update.waiting)
        self.assertEqual(update.ctx.lines.count('update: auto install 9.9.9 waits: game_running (why=stage)'), 1)
        block[0] = ''
        update.auto('minute', **self.state())
        self.assertEqual(update.installs, ['minute'])
        update.auto('minute', **self.state())
        self.assertEqual(update.installs, ['minute'])


class WorkerTest(unittest.TestCase):
    def test_exit_waits_for_network_threads_within_a_bound(self):
        from launcher import worker
        lines = []
        ctx = type('Ctx', (), {'log': staticmethod(lines.append)})()
        release = threading.Event()
        slow = threading.Thread(target=release.wait, args=(0.3,), daemon=True)
        stuck = threading.Thread(target=release.wait, args=(30,), daemon=True)
        slow.start()
        worker.settle_network(ctx, [None, slow])
        self.assertFalse(slow.is_alive())
        self.assertRegex(lines[-1], r'^worker: exit waited for 1 network thread\(s\) \d+ ms, 0 still running$')
        stuck.start()
        with patch.object(worker, 'EXIT_WAIT', 0.2):
            started = time.monotonic()
            worker.settle_network(ctx, [stuck])
        self.assertLess(time.monotonic() - started, 2)
        self.assertRegex(lines[-1], r', 1 still running$')
        release.set()
        lines.clear()
        worker.settle_network(ctx, [slow, None])
        self.assertEqual(lines, [])

    def setUp(self):
        self.enterContext(patch.dict(os.environ, NX2SARIA_ELECTRON_TEST_SEND_REPORTS='0'))
        self.tmp = tempfile.TemporaryDirectory(prefix='nx2-worker-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'launcher'
        (self.root / 'app').mkdir(parents=True)
        (self.root / 'app' / 'current.txt').write_text('0.0.1')
        (self.root / 'data').mkdir()
        (self.root / 'data' / 'launcher.json').write_text('{}')

    def tree(self):
        result = {}
        for path in self.root.rglob('*'):
            name = str(path.relative_to(self.root))
            if not path.is_file():
                result[name] = None
                continue
            try:
                result[name] = path.read_bytes()
            except PermissionError:
                if path.name != 'launcher.lock':
                    raise
                stat = path.stat()
                result[name] = ('locked', stat.st_size, stat.st_mtime_ns)
        return result

    def run_worker(self, request, root=None):
        return subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(root or self.root)],
                              input=json.dumps(request) + '\n', text=True, capture_output=True,
                              cwd=ROOT, timeout=15)

    def test_protocol_mismatch_does_not_write_to_installation(self):
        before = self.tree()
        result = self.run_worker({'id': 1, 'method': 'hello', 'protocol': 999})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)['error']['code'], 'protocol_mismatch')
        self.assertEqual(self.tree(), before)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux AppImage install')
    def test_start_line_identifies_electron_on_an_appimage_install(self):
        app = self.root / 'app' / '0.0.1'
        (app / 'tools').mkdir(parents=True)
        (app / 'tools' / 'make_game.py').touch()
        (app / 'VERSION').write_text('0.0.1')
        (self.root / 'nx2saria-launcher').touch()
        result = subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(self.root),
                                 '--app-version', '0.0.1'],
                                input='{"id":1,"method":"hello","protocol":1}\n',
                                text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text().splitlines()
        self.assertIn('--- NX2Saria launcher 0.0.1 (AppImage install, started by Electron)', log[0])

    def test_hello_fields_record_the_rollback_and_the_restart(self):
        result = self.run_worker({'id': 1, 'method': 'hello', 'protocol': 1,
                                  'rolled_back': '9.0.0+x', 'continue_update': '0.0.0'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((self.root / 'data' / 'launcher.json').read_text())['rolled_back'], '9.0.0')
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertEqual(len(re.findall(r'worker: the stub went back from 9\.0\.0\+x to \S+', log)), 1)
        self.assertRegex(log, r'worker: restart continue_update=0\.0\.0 rolled_back=9\.0\.0\+x lock_wait_ms=\d+\n')
        self.assertNotIn('start flags', log)

    def test_hello_fields_that_are_not_versions_change_nothing(self):
        before = (self.root / 'data' / 'launcher.json').read_text()
        result = self.run_worker({'id': 1, 'method': 'hello', 'protocol': 1,
                                  'rolled_back': '../9.0', 'continue_update': 7})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('continue_update', json.loads(result.stdout.splitlines()[0])['result'])
        self.assertEqual((self.root / 'data' / 'launcher.json').read_text(), before)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertRegex(log, r'worker: restart continue_update=none rolled_back=none lock_wait_ms=\d+ '
                              r'ignored=continue_update,rolled_back\n')
        self.assertNotIn('the stub went back', log)

    def test_hello_without_fields_logs_no_restart_line(self):
        result = self.run_worker({'id': 1, 'method': 'hello', 'protocol': 1})
        self.assertEqual(result.returncode, 0, result.stderr)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertNotIn('worker: restart', log)
        self.assertNotIn('the stub went back', log)

    def test_a_hello_field_wins_over_the_argument(self):
        result = subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(self.root),
                                 '--rolled-back', '8.0.0', '--continue-update', '0.0.0'],
                                input='{"id":1,"method":"hello","protocol":1,"rolled_back":"9.0.0"}\n',
                                text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((self.root / 'data' / 'launcher.json').read_text())['rolled_back'], '9.0.0')
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: restart continue_update=0.0.0 rolled_back=9.0.0 lock_wait_ms=', log)
        self.assertNotIn('8.0.0', log)

    def test_a_rollback_without_the_lock_is_not_saved(self):
        script = ("import builtins,runpy,sys\n"
                  "original=builtins.open\n"
                  "def deny(path,*a,**kw):\n"
                  " if str(path).endswith('launcher.lock'): raise PermissionError('synthetic')\n"
                  " return original(path,*a,**kw)\n"
                  "builtins.open=deny\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "runpy.run_module('launcher.worker',run_name='__main__')\n")
        before = (self.root / 'data' / 'launcher.json').read_text()
        result = subprocess.run([sys.executable, '-c', script, str(self.root)],
                                input='{"id":1,"method":"hello","protocol":1,"rolled_back":"9.0.0"}\n',
                                text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout.splitlines()[0])['result']['lock'], 'unavailable')
        self.assertEqual((self.root / 'data' / 'launcher.json').read_text(), before)
        self.assertIn('worker: the stub went back from 9.0.0 to ',
                      (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_invalid_parent_does_not_open_installation(self):
        before = self.tree()
        result = subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(self.root),
                                 '--parent-pid', '0'], input='{"id":1,"method":"hello","protocol":1}\n',
                                text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)['error']['code'], 'invalid_parent')
        self.assertEqual(self.tree(), before)

    def test_older_path_helper_keeps_report_paths_private(self):
        script = ("import os,sys\n"
                  "from pathlib import Path\n"
                  "from tools import private_paths\n"
                  "del private_paths.shorten_always\n"
                  "sys.modules['private_paths']=private_paths\n"
                  "os.environ['NX2SARIA_LOG_SHORT_PATHS']='0'\n"
                  "from launcher import telemetry,worker\n"
                  "raw=str(Path.home() / 'private' / 'synthetic.log')\n"
                  "assert private_paths.shorten(raw) == raw\n"
                  "assert telemetry.sent_line(raw).changed\n"
                  "assert str(Path.home()) not in telemetry.sent_line(raw)\n")
        result = subprocess.run([sys.executable, '-c', script], text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows parent handle')
    def test_parent_exit_releases_idle_worker_with_pipe_still_open(self):
        script = ("import os,subprocess,sys;"
                  "p=subprocess.Popen([sys.executable,'-m','launcher.worker','--root',sys.argv[1],"
                  "'--parent-pid',str(os.getpid())]);p.wait()")
        parent = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, parent)
        parent.stdin.write('{"id":1,"method":"hello","protocol":1}\n')
        parent.stdin.flush()
        frames = []
        reader = threading.Thread(target=lambda: frames.append(parent.stdout.readline()), daemon=True)
        reader.start()
        reader.join(10)
        self.assertTrue(frames, 'worker did not report ready')
        handshake = json.loads(frames[0])
        self.assertEqual(handshake.get('result', {}).get('lock'), 'held', handshake)
        parent.kill()
        parent.wait(timeout=10)
        reader = threading.Thread(target=parent.stdout.read, daemon=True)
        reader.start()
        reader.join(10)
        self.assertFalse(reader.is_alive(), 'worker retained its output pipe after the parent died')
        self.assertFalse(parent.stdin.closed)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: parent exit idle', log)
        successor = self.run_worker({'id': 2, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(successor.stdout)['result']['lock'], 'held')

    def test_valid_handshake_inspection_and_idle_eof(self):
        frames = [{'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'inspect'}]
        result = subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(self.root)],
                                input=''.join(json.dumps(frame) + '\n' for frame in frames), text=True,
                                capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        hello, inspection = map(json.loads, result.stdout.splitlines())
        self.assertEqual(hello['id'], 1)
        self.assertEqual(hello['result']['protocol'], 1)
        self.assertEqual(hello['result']['lock'], 'held')
        self.assertIn('inspect', hello['result']['capabilities'])
        self.assertFalse(hello['result']['update_waiting'])
        self.assertEqual(inspection['id'], 2)
        self.assertEqual(inspection['result']['status'], 'not_configured')
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: started', log)
        self.assertIn('protocol=1', log)
        self.assertIn('lock=held', log)
        self.assertIn('worker: inspect', log)
        self.assertIn('worker: eof idle', log)

    def test_core_stdout_does_not_corrupt_protocol_frames(self):
        script = ("import runpy,sys\n"
                  "from launcher import inspect_installation as inspection\n"
                  "original=inspection.inspect_installation\n"
                  "def noisy(*args,**kwargs):\n"
                  " print('synthetic library output',flush=True)\n"
                  " return original(*args,**kwargs)\n"
                  "inspection.inspect_installation=noisy\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "runpy.run_module('launcher.worker',run_name='__main__')\n")
        frames = [{'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'inspect'}]
        result = subprocess.run([sys.executable, '-c', script, str(self.root)],
                                input=''.join(json.dumps(frame) + '\n' for frame in frames),
                                text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([json.loads(line)['id'] for line in result.stdout.splitlines()], [1, 2])
        self.assertIn('synthetic library output', result.stderr)

    def test_play_without_built_game_reports_refusal(self):
        worker, hello = self.start_worker()
        self.assertIn('play', hello['result']['capabilities'])
        worker.stdin.write(json.dumps({'id': 2, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        result = json.loads(worker.stdout.readline())
        self.assertEqual(result, {'id': 2, 'result': {'status': 'not_built'}})
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertIn('worker: play status=not_built', (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_installed_worker_plays_the_last_completed_build(self):
        from launcher.platform import game_executable

        active = '0.27.0-rc.4'
        app = self.root / 'app' / active
        (app / 'tools').mkdir(parents=True)
        (app / 'tools' / 'make_game.py').touch()
        (app / 'VERSION').write_text(active)
        (app.parent / 'current.txt').write_text(active)
        game = self.root / 'game'
        (game / 'build-cache').mkdir(parents=True)
        exe = game_executable(game)
        exe.write_text('last finished executable fixture')
        settings = self.root / 'data' / 'launcher.json'
        settings.write_text(json.dumps({'game_dir': str(game), 'telemetry': 'off', 'warn_low_commit': False}))
        receipt = game / 'build-cache' / 'state.json'
        old = {'version': 2, 'kit': '0.26.0', 'steps': {'compile': {}, 'exefs': {}, 'romfs': {}}}
        receipt.write_text(json.dumps(old))
        spy = self.root / 'spawn-attempts'
        script = (
            "import sys\n"
            "from pathlib import Path\n"
            "from types import SimpleNamespace\n"
            "from launcher import commit, worker, winsys\n"
            "target = Path(sys.argv.pop(1))\n"
            "def spawn(*args):\n"
            " with target.open('a') as out: out.write('attempted\\n')\n"
            " return SimpleNamespace(pid=1, returncode=0, poll=lambda: 0)\n"
            "winsys.start_game = spawn\n"
            "def memory(*args):\n"
            " if target.with_name('force-memory').is_file(): return commit.MemoryRequest(100, 200, False)\n"
            "commit.play_memory_request = memory\n"
            "sys.exit(worker.main(sys.argv[1:]))\n"
        )
        process = subprocess.Popen([sys.executable, '-c', script, str(spy), '--root', str(self.root),
                                    '--app-version', active], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, process)

        def request(request_id, method, **fields):
            process.stdin.write(json.dumps({'id': request_id, 'method': method, **fields}) + '\n')
            process.stdin.flush()
            return json.loads(process.stdout.readline())

        self.assertEqual(request(1, 'hello', protocol=1)['result']['version'], active)
        before = request(2, 'inspect')['result']
        self.assertEqual((before['status'], before['rebuild_required'], before['build_version'], before['app_version']),
                         ('ready', True, '0.26.0', active))
        self.assertEqual(request(3, 'play')['result'], {'status': 'started'})
        self.assertEqual(json.loads(process.stdout.readline())['event'], 'game_started')
        self.assertEqual(json.loads(process.stdout.readline())['event'], 'game_ended')
        self.assertEqual(json.loads(receipt.read_text()), old)
        partial = {**old, 'kit': active, 'steps': {'exefs': {}, 'romfs': {}}}
        receipt.write_text(json.dumps(partial))
        inspection = request(4, 'inspect')['result']
        self.assertTrue(inspection['rebuild_required'])
        self.assertNotIn('build_version', inspection)
        self.assertEqual(request(5, 'play')['result'], {'status': 'rebuild_required'})
        self.assertEqual(spy.read_text().splitlines(), ['attempted'])
        receipt.write_text(json.dumps({**old, 'kit': 'v' + active + '+fixture'}))
        self.assertNotIn('rebuild_required', request(6, 'inspect')['result'])
        self.assertEqual(request(7, 'play')['result'], {'status': 'started'})
        self.assertEqual(json.loads(process.stdout.readline())['event'], 'game_started')
        self.assertEqual(json.loads(process.stdout.readline())['event'], 'game_ended')
        spy.with_name('force-memory').touch()
        waiting = request(8, 'play')['result']
        self.assertEqual(waiting['status'], 'memory')
        receipt.write_text(json.dumps(partial))
        self.assertEqual(request(9, 'memory_response', attempt=waiting['attempt'], accept=True)['result'],
                         {'status': 'rebuild_required'})
        self.assertEqual(spy.read_text().splitlines(), ['attempted', 'attempted'])
        self.assertEqual(exe.read_text(), 'last finished executable fixture')
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: play status=rebuild_required', log)
        self.assertEqual(log.count(f'play: game build 0.26.0 under app {active}, rebuild pending'), 1)

    def test_first_run_updates_only_existing_preferences_and_uses_windows_shortcut(self):
        data = self.root / 'data'
        settings = data / 'launcher.json'
        settings.write_text('{"telemetry":"off","future_option":"kept"}')
        shortcut = data / 'shortcut-called'
        script = ("import runpy,sys\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import winsys\n"
                  "root,checked=sys.argv[1:]\n"
                  "def desktop(layout,enabled):\n"
                  " Path(checked).write_text('on' if enabled else 'off')\n"
                  " return True\n"
                  "sys.argv=['launcher.worker','--root',root]\n"
                  "with mock.patch.object(winsys,'desktop_shortcut',desktop):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        requests = [
            {'method': 'hello', 'protocol': 1},
            {'method': 'inspect'},
            {'method': 'first_run_preference', 'key': 'channel', 'value': 'preview'},
            {'method': 'first_run_preference', 'key': 'auto_check', 'value': False},
            {'method': 'first_run_preference', 'key': 'channel', 'value': 'hypothetical'},
            {'method': 'first_run_preference', 'key': 'desktop_shortcut', 'value': False},
            {'method': 'inspect'},
        ]
        result = subprocess.run([sys.executable, '-c', script, str(self.root), str(shortcut)],
                                input=''.join(json.dumps({'id': i, **frame}) + '\n' for i, frame in enumerate(requests)),
                                text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        _, before, channel, auto_check, rejected, on_desktop, after = map(json.loads, result.stdout.splitlines())
        windows = os.name == 'nt'
        self.assertEqual(before['result']['first_run_preferences'], {
            'channel': 'stable', 'auto_check': True, 'desktop_shortcut': True if windows else None})
        self.assertEqual(channel['result']['value'], 'preview')
        self.assertFalse(auto_check['result']['value'])
        self.assertIn('error', rejected)
        updated = {'telemetry': 'off', 'future_option': 'kept', 'channel': 'preview', 'auto_check': False}
        if windows:
            self.assertFalse(on_desktop['result']['value'])
            self.assertEqual(shortcut.read_text(), 'off')
            updated['desktop_shortcut'] = False
        else:
            self.assertIn('error', on_desktop)
            self.assertFalse(shortcut.exists())
        self.assertEqual(after['result']['first_run_preferences'], {
            'channel': 'preview', 'auto_check': False, 'desktop_shortcut': False if windows else None})
        self.assertEqual(json.loads(settings.read_text()), updated)
        log = (data / 'logs' / 'launcher.log').read_text()
        self.assertIn('setting: channel stable -> preview', log)
        self.assertIn('worker: settings first_run key=channel result=saved', log)

    def test_first_run_reports_build_prerequisites_without_installing_packages(self):
        settings = self.root / 'data' / 'launcher.json'
        script = ("import contextlib,runpy,sys\n"
                  "from unittest import mock\n"
                  "from launcher import toolchain\n"
                  "root,mode=sys.argv[1:]\n"
                  "sys.argv=['launcher.worker','--root',root]\n"
                  "def missing(layout): return 'runtime missing' if mode=='runtime' else ''\n"
                  "linux=(mock.patch('launcher.platform.linux.toolchain_missing', "
                  "return_value='Missing compiler: clang.' if mode=='tools' else '') "
                  "if sys.platform.startswith('linux') else contextlib.nullcontext())\n"
                  "with mock.patch.object(toolchain,'zstd_missing',missing), linux:\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        states = {'runtime': 'runtime_zstd_missing', 'tools': 'linux_tools_missing' if sys.platform.startswith('linux') else 'ready',
                  'ready': 'ready'}
        for mode, expected in states.items():
            with self.subTest(mode=mode):
                response = subprocess.run(
                    [sys.executable, '-c', script, str(self.root), mode],
                    input='{"id":1,"method":"hello","protocol":1}\n{"id":2,"method":"inspect"}\n',
                    capture_output=True, text=True, cwd=ROOT, timeout=15)
                self.assertEqual(response.returncode, 0, response.stderr)
                view = json.loads(response.stdout.splitlines()[-1])['result']['first_run_requirements']
                self.assertEqual(view['status'], expected)
                if expected == 'linux_tools_missing':
                    self.assertIn('clang', view['message'])
        self.assertEqual(settings.read_text(), '{}')
        self.assertFalse((self.root / 'game').exists())
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: install requirements status=runtime_zstd_missing', log)

    def test_automatic_update_check_follows_tk_schedule_and_logs_feed_order(self):
        from launcher import feed
        from launcher.platform import game_executable

        app = self.root / 'app' / '0.0.1'
        (app / 'tools').mkdir(parents=True)
        (app / 'tools' / 'make_game.py').touch()
        (app / 'VERSION').write_text('0.0.1')
        game = self.root / 'game'
        (game / 'build-cache').mkdir(parents=True)
        (game / 'build-cache' / 'state.json').write_text('{"kit":"0.0.1","steps":{"compile":{}}}')
        game_executable(game).touch()
        clock = self.root / 'clock'
        clock.write_text('10000')
        release_build = self.root / 'release-build'
        marker = self.root / 'data' / 'job-running.json'
        settings = self.root / 'data' / 'launcher.json'
        settings.write_text(json.dumps({'game_dir': str(game), 'channel': 'preview', 'telemetry': 'off',
                                        'auto_check': False, 'last_check': 9999.0}))
        manifest_name = (feed.LINUX_MANIFEST if sys.platform.startswith('linux') else feed.MANIFEST)
        requests = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                if self.path == '/repos/synthetic/project/releases?per_page=20':
                    if clock.read_text() == '13600':
                        self.send_error(404)
                        return
                    url = f'http://127.0.0.1:{self.server.server_port}'
                    body = [{'tag_name': 'v0.25.0', 'assets': [
                                {'name': manifest_name, 'browser_download_url': url + '/older.json'}]},
                            {'tag_name': 'v0.27.0-rc.4', 'prerelease': True, 'assets': [
                                {'name': manifest_name, 'browser_download_url': url + '/newest.json'}]}]
                elif self.path == '/newest.json':
                    body = {'format': 1, 'version': '0.27.0-rc.4', 'app': {'name': 'scratch.zip'}}
                else:
                    self.send_error(404)
                    return
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_args):
                pass

        with http.server.HTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                (app / 'feed.json').write_text(json.dumps({'type': 'github', 'repo': 'synthetic/project',
                                                           'api': f'http://127.0.0.1:{server.server_port}'}))
                script = (
                    "import sys,time\n"
                    "from pathlib import Path\n"
                    "from types import SimpleNamespace\n"
                    "from launcher import jobs,winsys,worker\n"
                    "def rebuild(job):\n"
                    " end=time.monotonic()+5\n"
                    " release=Path(sys.argv[1],'release-build')\n"
                    " while not release.exists() and not job.cancelled() and time.monotonic()<end:\n"
                    "  time.sleep(.02)\n"
                    " assert release.exists()\n"
                    "jobs.RebuildJob.run=rebuild\n"
                    "winsys.keep_awake=lambda *args: None\n"
                    "clock=Path(sys.argv[2])\n"
                    "worker.time=SimpleNamespace(time=lambda: float(clock.read_text()), monotonic=time.monotonic)\n"
                    "sys.exit(worker.main(['--root',sys.argv[1],'--app-version','0.0.1']))\n"
                )
                args = [sys.executable, '-c', script, str(self.root), str(clock)]
                cli = self.start_cli_holding_lock()
                blocked = subprocess.run(
                    args, cwd=ROOT, input='{"id":1,"method":"hello","protocol":1}\n'
                                         '{"id":2,"method":"check_updates","automatic":"home"}\n',
                    capture_output=True, text=True, timeout=15)
                self.assertEqual(json.loads(blocked.stdout)['error']['code'], 'busy')
                self.assertEqual(requests, [])
                cli.stdin.close()
                self.assertEqual(cli.wait(timeout=10), 0)

                worker = subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, text=True)
                self.addCleanup(self.stop_worker, worker)
                frames = queue.Queue()

                def collect():
                    for line in worker.stdout:
                        frames.put(json.loads(line))

                threading.Thread(target=collect, daemon=True).start()
                def request(method, **fields):
                    worker.stdin.write(json.dumps({'id': 1, 'method': method, **fields}) + '\n')
                    worker.stdin.flush()
                    frame = frames.get(timeout=5)
                    while frame.get('event') == 'job_progress':
                        frame = frames.get(timeout=5)
                    self.assertEqual(frame['id'], 1)
                    return frame['result']

                self.assertEqual(request('hello', protocol=1)['lock'], 'held')
                self.assertEqual(request('check_updates', automatic='home')['status'], 'idle')
                self.assertEqual(request('check_updates', automatic='minute')['status'], 'idle')
                self.assertEqual(requests, [])
                request('settings_preference', key='auto_check', value=True)
                marker.write_text('{}')
                self.assertEqual(request('check_updates', automatic='home')['status'], 'unavailable')
                self.assertEqual(request('check_updates', automatic='minute')['status'], 'unavailable')
                self.assertEqual(requests, [])
                marker.unlink()

                self.assertEqual(request('rebuild')['status'], 'building')
                self.assertEqual(frames.get(timeout=5)['event'], 'job_started')
                self.assertEqual(request('check_updates', automatic='home')['status'], 'unavailable')
                self.assertEqual(request('check_updates', automatic='minute')['status'], 'unavailable')
                self.assertEqual(requests, [])
                release_build.touch()
                job = frames.get(timeout=5)
                while job['event'] == 'job_progress':
                    job = frames.get(timeout=5)
                self.assertEqual((job['event'], job['outcome']), ('job_ended', 'complete'))

                self.assertEqual(request('check_updates', automatic='home')['status'], 'checking')
                event = frames.get(timeout=5)
                self.assertEqual(event['event'], 'update_checked')
                self.assertEqual(event['update'], {'status': 'available', 'version': '0.27.0-rc.4', 'notes': []})
                self.assertEqual(request('check_updates', automatic='home')['status'], 'idle')
                clock.write_text('13599')
                self.assertEqual(request('check_updates', automatic='minute')['status'], 'idle')
                self.assertEqual(len(requests), 2)
                clock.write_text('13600')
                self.assertEqual(request('check_updates', automatic='minute')['status'], 'checking')
                self.assertEqual(frames.get(timeout=5)['update'], {'status': 'failed'})
                self.assertEqual(request('inspect')['status'], 'ready')
                for _ in range(3):
                    self.assertEqual(request('check_updates', automatic='minute')['status'], 'idle')
                self.assertEqual(json.loads(settings.read_text())['last_check'], 10000)
                worker.stdin.close()
                self.assertEqual(worker.wait(timeout=10), 0)
            finally:
                server.shutdown()
                thread.join()
        api = '/repos/synthetic/project/releases?per_page=20'
        self.assertEqual(requests, [api, '/newest.json', api])
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        expected = 'update check: the feed lists v0.25.0 first; v0.27.0-rc.4 is the newest and is the one offered'
        self.assertEqual(log.count(expected), 1)
        self.assertIn('update check: 0.27.0-rc.4 shell=none', log)
        self.assertIn('update check: no releases found for synthetic/project', log)
        self.assertEqual((app.parent / 'current.txt').read_text(), '0.0.1')

    def update_state_fixture(self, **settings):
        from launcher.platform import game_executable

        game = self.root / 'game'
        (game / 'build-cache').mkdir(parents=True, exist_ok=True)
        (game / 'build-cache' / 'state.json').write_text('{"kit":"0.0.1","steps":{"compile":{}}}')
        game_executable(game).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps(
            {'game_dir': str(game), 'telemetry': 'off', **settings}))

    def run_update_frames(self, frames, routes=None):
        requests = []
        routes = routes or {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                if self.path not in routes:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header('Content-Length', str(len(routes[self.path])))
                self.end_headers()
                self.wfile.write(routes[self.path])

            def log_message(self, *_args):
                pass

        with http.server.HTTPServer(('127.0.0.1', 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                script = ("import runpy,sys\n"
                          "from unittest import mock\n"
                          "from launcher import feed\n"
                          "root,url=sys.argv[1:]\n"
                          "sys.argv=['launcher.worker','--root',root]\n"
                          "with mock.patch.object(feed,'load',return_value={'type':'url','url':url}):\n"
                          " runpy.run_module('launcher.worker',run_name='__main__')\n")
                result = subprocess.run(
                    [sys.executable, '-c', script, str(self.root), f'http://127.0.0.1:{server.server_port}/manifest.json'],
                    input=''.join(json.dumps({'id': number, **frame}) + '\n' for number, frame in enumerate(frames, 1)),
                    text=True, capture_output=True, cwd=ROOT, timeout=15)
            finally:
                server.shutdown()
        self.assertEqual(result.returncode, 0, result.stderr)
        answers = {}
        for line in result.stdout.splitlines():
            frame = json.loads(line)
            if 'id' in frame:
                answers[frame['id']] = frame['result']
        return answers, requests, (self.root / 'data' / 'logs' / 'launcher.log').read_text()

    def test_inspection_reports_the_last_check_and_the_waiting_update(self):
        self.update_state_fixture(last_check=time.time() - 300, last_seen='999.0.0')
        answers, _, _ = self.run_update_frames([{'method': 'hello', 'protocol': 1}, {'method': 'inspect'}])
        info = answers[2]['update_info']
        self.assertEqual(info['last']['update'], {'status': 'available', 'version': '999.0.0', 'notes': []})
        self.assertEqual(info['last']['channel'], 'stable')
        self.assertIn(info['last']['age'], range(300, 306))
        self.assertIsNone(info['staged'])
        self.update_state_fixture(last_check=time.time() - 7200, last_seen='999.0.0')
        staged = self.root / 'app' / '999.0.0'
        (staged / 'launcher').mkdir(parents=True)
        (staged / 'launcher' / 'start.pyw').write_text('synthetic')
        (staged / 'VERSION').write_text('999.0.0')
        (staged / 'staged.json').write_text(json.dumps({'version': '999.0.0', 'runtime': ''}))
        answers, _, _ = self.run_update_frames([{'method': 'hello', 'protocol': 1}, {'method': 'inspect'}])
        info = answers[2]['update_info']
        self.assertEqual(info['last']['update']['status'], 'available')
        self.assertIn(info['last']['age'], range(7200, 7206))
        self.assertEqual(info['staged'], '999.0.0')
        self.update_state_fixture(last_check=time.time() - 60, last_seen='0.0.1')
        answers, _, _ = self.run_update_frames([{'method': 'hello', 'protocol': 1}, {'method': 'inspect'}])
        self.assertEqual(answers[2]['update_info']['last']['update']['status'], 'up_to_date')
        self.assertIsNone(answers[2]['update_info']['staged'])
        self.update_state_fixture()
        answers, _, _ = self.run_update_frames([{'method': 'hello', 'protocol': 1}, {'method': 'inspect'}])
        self.assertEqual(answers[2]['update_info']['last'], None)

    def test_a_rolled_back_release_is_reported_as_held(self):
        self.update_state_fixture(last_check=time.time() - 300, last_seen='999.0.0', rolled_back='999.0.0')
        answers, _, log = self.run_update_frames([{'method': 'hello', 'protocol': 1}, {'method': 'inspect'}])
        info = answers[2]['update_info']
        self.assertEqual(info['last']['update'],
                         {'status': 'available', 'version': '999.0.0', 'notes': [], 'held': True})
        self.assertIsNone(info['staged'])
        self.assertEqual(log.count('update: 999.0.0 is not prepared again: it was rolled back'), 1)

        from types import SimpleNamespace
        from unittest.mock import MagicMock

        from launcher import worker

        lines = []
        settings = MagicMock()
        settings.get.side_effect = {'channel': 'stable', 'rolled_back': '999.0.0'}.get
        ctx = SimpleNamespace(settings=settings, log=lines.append, layout=SimpleNamespace(version='0.0.1'))
        for version, held in (('999.0.0', True), ('999.0.1', False)):
            release = SimpleNamespace(version=version, notes='', manifest={}, shell=lambda: None)
            result = worker.checked_update(ctx, SimpleNamespace(result='ok', release=release), {}, 'stable')
            self.assertEqual(result.get('held', False), held)
            self.assertEqual(result['status'], 'available')
        self.assertEqual([line.endswith(' held=rolled_back') for line in lines if 'result=available' in line],
                         [True, False])

    def staged_release(self, shell):
        staged = self.root / 'app' / '999.0.0'
        (staged / 'launcher').mkdir(parents=True)
        (staged / 'launcher' / 'start.pyw').write_text('synthetic')
        (staged / 'VERSION').write_text('999.0.0')
        (staged / 'staged.json').write_text(json.dumps({'version': '999.0.0', 'runtime': '', 'shell': shell}))

    def test_a_waiting_update_is_reported_only_with_its_shell_whole(self):
        sid = 'ab' * 8
        self.update_state_fixture(last_check=time.time() - 7200, last_seen='999.0.0')
        self.staged_release({'id': sid, 'interface': 1})
        frames = [{'method': 'hello', 'protocol': 1}, {'method': 'inspect'}]
        answers, _, _ = self.run_update_frames(frames)
        self.assertIsNone(answers[2]['update_info']['staged'])
        shell = self.root / 'shell' / sid
        shell.mkdir(parents=True)
        (shell / 'shell.json').write_text('{}')
        (shell / 'interface.txt').write_text('1\n')
        answers, _, _ = self.run_update_frames(frames)
        self.assertEqual(answers[2]['update_info']['staged'], '999.0.0')
        (shell / 'interface.txt').write_text('2\n')
        answers, _, _ = self.run_update_frames(frames)
        self.assertIsNone(answers[2]['update_info']['staged'])
        self.assertTrue((shell / 'shell.json').is_file())

    def test_a_check_against_a_feed_with_a_shell_downloads_only_the_manifest(self):
        from launcher import feed

        platform, arch = feed.running_platform(), feed.running_arch()
        fmt = 'zip' if platform == 'win32' else 'tar.gz'
        digest = 'c' * 64
        name = f'NX2Saria-shell-{platform}-{arch}-electron45.4.1-r1.{fmt}'
        manifest = {'format': 1, 'version': '999.0.0', 'app': {'name': 'a.zip', 'size': 1, 'sha256': '0' * 64},
                    'shell': {'name': name, 'size': 146480725, 'sha256': digest, 'id': digest[:16],
                              'electron': '45.4.1', 'platform': platform, 'arch': arch, 'interface': 1,
                              'format': fmt}}
        self.update_state_fixture()
        answers, requests, log = self.run_update_frames(
            [{'method': 'hello', 'protocol': 1}, {'method': 'check_updates'}, {'method': 'inspect'}],
            routes={'/manifest.json': json.dumps(manifest).encode()})
        self.assertEqual(answers[2]['status'], 'checking')
        self.assertEqual(requests, ['/manifest.json'])
        self.assertIn(f'update check: 999.0.0 shell={digest[:16]} electron=45.4.1 interface=1', log)
        self.assertFalse((self.root / 'shell').exists())
        self.assertFalse((self.root / 'data' / 'downloads' / name).exists())
        self.assertFalse((self.root / 'app' / '999.0.0').exists())
        self.assertEqual((self.root / 'app' / 'current.txt').read_text(), '0.0.1')

    def test_startup_check_is_skipped_when_the_last_check_is_recent_and_a_release_is_cached(self):
        self.update_state_fixture(last_check=time.time() - 300, last_seen='999.0.0')
        answers, requests, log = self.run_update_frames([
            {'method': 'hello', 'protocol': 1}, {'method': 'check_updates', 'automatic': 'home'},
            {'method': 'check_updates', 'automatic': 'home'}, {'method': 'check_updates', 'automatic': 'minute'}])
        self.assertEqual([answers[number]['status'] for number in (2, 3, 4)], ['idle', 'idle', 'idle'])
        self.assertEqual(requests, [])
        self.assertRegex(log, r'worker: check startup skipped: last check 30\ds ago is under 600s, cached release 999\.0\.0')
        self.assertEqual(log.count('startup skipped'), 1)

    def test_startup_check_runs_when_the_last_check_is_old_or_no_release_is_cached(self):
        for settings in ({'last_check': time.time() - 700, 'last_seen': '999.0.0'},
                         {'last_check': time.time() - 300, 'last_seen': ''},
                         {'last_check': time.time() - 300, 'last_seen': '999.0.0', 'channel': 'preview', 'auto_check': False}):
            with self.subTest(settings=settings):
                self.update_state_fixture(**settings)
                answers, _, log = self.run_update_frames([
                    {'method': 'hello', 'protocol': 1}, {'method': 'check_updates', 'automatic': 'home'}])
                self.assertEqual(answers[2]['status'], 'idle' if settings.get('auto_check') is False else 'checking')
                self.assertNotIn('startup skipped', log)

    def test_manual_update_check_reads_only_the_manifest_and_leaves_inspection_responsive(self):
        data = self.root / 'data'
        settings = data / 'launcher.json'
        settings.write_text('{"channel":"preview","telemetry":"off","future_option":"kept"}')
        staged = self.root / 'app' / 'untouched'
        staged.mkdir()
        (staged / 'payload').write_text('keep')
        manifest = {'format': 1, 'version': '999.0.0', 'app': {'name': 'synthetic-app.zip'},
                    'notes': '## Release Notes\n- One synthetic change\n[Read more](https://example.test/)\n- Symbols '
                             + '🚀' * 400}
        requests = []
        requested, release, failing = threading.Event(), threading.Event(), threading.Event()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                requested.set()
                release.wait(5)
                if failing.is_set():
                    self.send_response(500)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                body = json.dumps(manifest).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        with http.server.HTTPServer(('127.0.0.1', 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                url = f'http://127.0.0.1:{server.server_port}/manifest.json'
                script = ("import runpy,sys\n"
                          "from unittest import mock\n"
                          "from launcher import feed\n"
                          "root,url=sys.argv[1:]\n"
                          "sys.argv=['launcher.worker','--root',root]\n"
                          "with mock.patch.object(feed,'load',return_value={'type':'url','url':url}):\n"
                          " runpy.run_module('launcher.worker',run_name='__main__')\n")
                worker = subprocess.Popen([sys.executable, '-c', script, str(self.root), url], cwd=ROOT,
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                          text=True)
                self.addCleanup(self.stop_worker, worker)
                frames = queue.Queue()

                def collect():
                    for line in worker.stdout:
                        frames.put(json.loads(line))

                threading.Thread(target=collect, daemon=True).start()

                def request(request_id, method, **fields):
                    worker.stdin.write(json.dumps({'id': request_id, 'method': method, **fields}) + '\n')
                    worker.stdin.flush()
                    frame = frames.get(timeout=5)
                    self.assertEqual(frame['id'], request_id)
                    return frame['result']

                self.assertEqual(request(1, 'hello', protocol=1)['lock'], 'held')
                self.assertEqual(request(2, 'check_updates')['status'], 'checking')
                self.assertTrue(requested.wait(2))
                self.assertEqual(request(3, 'inspect')['status'], 'not_configured')
                self.assertEqual(request(4, 'check_updates')['status'], 'checking')
                self.assertFalse('last_check' in json.loads(settings.read_text()))
                release.set()
                event = frames.get(timeout=5)
                self.assertEqual(event['event'], 'update_checked')
                self.assertEqual(event['update'], {'status': 'available', 'version': '999.0.0',
                                                  'notes': ['Release Notes', 'One synthetic change', 'Symbols ' + '🚀' * 252]})
                shown = request(5, 'check_updates')
                self.assertEqual(shown['status'], 'last_result')
                self.assertEqual(shown['update'], event['update'])
                self.assertEqual(shown['channel'], 'preview')
                self.assertIn(shown['age'], range(0, 5))
                self.assertEqual(request(6, 'first_run_preference', key='channel', value='stable'),
                                 {'key': 'channel', 'value': 'stable'})
                self.assertEqual(request(7, 'check_updates')['status'], 'checking')
                event = frames.get(timeout=5)
                self.assertEqual(event['event'], 'update_checked')
                self.assertEqual(event['update']['status'], 'available')
                self.assertEqual(request(9, 'check_updates', automatic='minute')['status'], 'idle')
                failing.set()
                self.assertEqual(request(10, 'first_run_preference', key='channel', value='preview'),
                                 {'key': 'channel', 'value': 'preview'})
                self.assertEqual(request(11, 'check_updates')['status'], 'checking')
                self.assertEqual(frames.get(timeout=5)['update'], {'status': 'failed'})
                self.assertEqual(request(12, 'check_updates')['status'], 'checking')
                self.assertEqual(frames.get(timeout=5)['update'], {'status': 'failed'})
                worker.stdin.close()
                self.assertEqual(worker.wait(timeout=10), 0)
            finally:
                release.set()
                server.shutdown()
        self.assertEqual(set(requests), {'/manifest.json'})
        self.assertGreaterEqual(len(requests), 4)
        self.assertEqual((staged / 'payload').read_text(), 'keep')
        self.assertEqual((self.root / 'app' / 'current.txt').read_text(), '0.0.1')
        active = json.loads(settings.read_text())
        self.assertGreater(active.pop('last_check'), 0)
        self.assertEqual(active, {'channel': 'preview', 'telemetry': 'off', 'future_option': 'kept',
                                  'last_seen': '999.0.0'})
        log = (data / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: check result=available version=999.0.0 notes=3', log)
        self.assertRegex(log, r'worker: check manual within pause: showing last result age=[0-4]s '
                              r'channel=preview status=available')
        self.assertIn('worker: check manual within pause: channel changed preview->stable, checking', log)
        self.assertRegex(log, r'worker: check manual within pause: last result failed age=[0-4]s '
                              r'channel=preview, checking')

    def test_save_export_uses_existing_format_and_preserves_preferences(self):
        from launcher import saves
        import zipfile

        base = Path(self.tmp.name)
        game = base / 'game'
        account = saves.account_dir(game)
        (account / 'slot_00').mkdir(parents=True)
        (account / 'slot_00' / 'progress.sav').write_bytes(b'synthetic progress')
        (account / 'prod.keys').write_bytes(b'key material sentinel')
        (game / 'logs').mkdir()
        (game / 'logs' / 'nx2saria.log').write_text('synthetic game log')
        (game / 'nx2saria.ini').write_text('coop_room=private-value\nfps_limit=60')
        dest = base / 'exports'
        dest.mkdir()
        settings = self.root / 'data' / 'launcher.json'
        settings.write_text(json.dumps({'game_dir': str(game), 'save_export_dir': str(dest),
                                        'telemetry': 'off', 'future_option': 'kept'}))
        script = ("import runpy,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'reveal'):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        requests = [
            {'method': 'hello', 'protocol': 1}, {'method': 'saves_info'},
            {'method': 'save_preference', 'key': 'save_export_dir', 'value': 'relative'},
            {'method': 'save_preference', 'key': 'export_with_log', 'value': False},
            {'method': 'export_save'},
            {'method': 'save_preference', 'key': 'export_with_log', 'value': True},
            {'method': 'export_save'},
        ]
        response = subprocess.run(
            [sys.executable, '-c', script, str(self.root)],
            input=''.join(json.dumps({'id': i, **frame}) + '\n' for i, frame in enumerate(requests)),
            cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(response.returncode, 0, response.stderr)
        _, info, invalid, _, plain, _, report = [json.loads(line) for line in response.stdout.splitlines()]
        self.assertEqual(info['result'], {'destination': str(dest), 'with_log': True, 'waiting': False, 'pending': False})
        self.assertIn('error', invalid)
        self.assertEqual(plain['result']['files'], 1)
        self.assertFalse(plain['result']['included_log'])
        self.assertTrue(report['result']['included_log'])
        with zipfile.ZipFile(dest / plain['result']['name']) as z:
            self.assertEqual(sorted(z.namelist()), ['manifest.json', 'save/slot_00/progress.sav'])
            self.assertEqual(z.read('save/slot_00/progress.sav'), b'synthetic progress')
        with zipfile.ZipFile(dest / report['result']['name']) as z:
            self.assertEqual(z.read('bug-report/nx2saria.log'), b'synthetic game log')
            self.assertIn(b'fps_limit=60', z.read('bug-report/nx2saria.ini'))
            self.assertNotIn(b'private-value', z.read('bug-report/nx2saria.ini'))
            self.assertFalse(any('keys' in name for name in z.namelist()))
        self.assertEqual((account / 'slot_00' / 'progress.sav').read_bytes(), b'synthetic progress')
        self.assertEqual(json.loads(settings.read_text()), {
            'telemetry': 'off', 'future_option': 'kept', 'game_dir': str(game),
            'save_export_dir': str(dest), 'export_with_log': True})
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: saves export result=ok files=1 report=True', log)

    def test_save_import_validates_backs_up_rolls_back_and_restores(self):
        from launcher import saves

        base = Path(self.tmp.name)
        game = base / 'game'
        account = saves.account_dir(game)
        slot = account / 'slot_00'
        slot.mkdir(parents=True)
        progress = slot / 'progress.sav'
        progress.write_text('original')
        (account / 'option.sav').write_text('original options')
        pending = game / 'profile' / 'save-import'
        pending.mkdir()
        (pending / 'unfinished').write_text('keep until a successful import')
        source = base / 'new-game'
        incoming = saves.account_dir(source) / 'slot_00'
        incoming.mkdir(parents=True)
        (incoming / 'progress.sav').write_text('archive data')
        inbox = game / 'saves'
        archive = saves.export_save(source, inbox, log=lambda _: None)['path']
        invalid = base / 'invalid.zip'
        invalid.write_bytes(b'not a zip')
        selected = base / 'slot_01'
        selected.mkdir()
        (selected / 'progress.sav').write_text('one slot')
        active, fail = base / 'game-active', base / 'fail-swap'
        settings = self.root / 'data' / 'launcher.json'
        settings.write_text(json.dumps({'game_dir': str(game), 'save_export_dir': str(base)}))
        script = ("import runpy,sys\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import saves,winsys\n"
                  "root,active,fail=map(Path,sys.argv[1:])\n"
                  "replace=saves.os.replace\n"
                  "def swap(src,dest):\n"
                  " if Path(src).name=='import' and fail.exists(): raise OSError('synthetic failed swap')\n"
                  " return replace(src,dest)\n"
                  "sys.argv=['launcher.worker','--root',str(root)]\n"
                  "with (mock.patch.object(saves,'game_running',side_effect=lambda _:active.exists()), "
                  "mock.patch.object(saves.os,'replace',swap), mock.patch.object(winsys,'open_path')):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root), str(active), str(fail)],
                                  cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True)
        self.addCleanup(self.stop_worker, worker)

        def request(request_id, method, **fields):
            worker.stdin.write(json.dumps({'id': request_id, 'method': method, **fields}) + '\n')
            worker.stdin.flush()
            response = json.loads(worker.stdout.readline())
            self.assertEqual(response['id'], request_id)
            return response['result']

        self.assertEqual(request(1, 'hello', protocol=1)['lock'], 'held')
        info = request(2, 'saves_info')
        self.assertTrue(info['waiting'])
        self.assertTrue(info['pending'])
        active.touch()
        self.assertEqual(request(3, 'import_save', source='waiting')['status'], 'game_running')
        active.unlink()
        self.assertEqual(request(4, 'import_save', source='archive', path=str(invalid))['status'], 'invalid_save')
        self.assertEqual(progress.read_text(), 'original')
        self.assertTrue(pending.exists())
        self.assertFalse(list(inbox.glob('backup *')))
        fail.touch()
        self.assertEqual(request(5, 'import_save', source='waiting')['status'], 'failed')
        self.assertEqual(progress.read_text(), 'original')
        self.assertTrue(archive.is_file())
        self.assertTrue(pending.exists())
        fail.unlink()
        imported = request(6, 'import_save', source='waiting')
        self.assertEqual((imported['status'], imported['files']), ('ok', 1))
        backup = inbox / imported['backup']
        self.assertEqual((backup / 'slot_00' / 'progress.sav').read_text(), 'original')
        self.assertEqual(progress.read_text(), 'archive data')
        self.assertFalse(archive.exists())
        self.assertTrue(list(inbox.glob('imported */*.zip')))
        self.assertFalse(pending.exists())
        self.assertEqual(request(7, 'import_save', source='folder', path=str(selected))['slot'], 'slot_01')
        self.assertEqual((account / 'slot_01' / 'progress.sav').read_text(), 'one slot')
        self.assertEqual(progress.read_text(), 'archive data')
        self.assertEqual(request(8, 'import_save', source='folder', path=str(backup))['status'], 'ok')
        self.assertEqual(progress.read_text(), 'original')
        self.assertFalse((account / 'slot_01').exists())
        self.assertEqual((account / 'option.sav').read_text(), 'original options')
        self.assertEqual(request(9, 'open_saves_dir')['status'], 'ok')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=10), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: saves import result=ok files=1 backup=True', log)

    def test_mod_management_orders_conflicts_and_uses_existing_play_rebuild(self):
        from launcher.platform import game_executable
        import zipfile

        base = Path(self.tmp.name)
        game = base / 'game'
        (game / 'build-cache').mkdir(parents=True)
        (game / 'exefs').mkdir()
        (game / 'exefs' / 'main').write_bytes(b'NSO0' + bytes(0x44))
        (game / 'build-cache' / 'state.json').write_text(
            json.dumps({'version': 2, 'kit': '0.0.1', 'steps': {'compile': {}, 'exefs': {}, 'romfs': {}}}))
        game_executable(game).write_text('not a real executable')
        alpha = base / 'Alpha'
        (alpha / 'romfs').mkdir(parents=True)
        (alpha / 'romfs' / 'shared.txt').write_text('alpha')
        (alpha / 'cheats').mkdir()
        (alpha / 'cheats' / '0000000000000000.txt').write_text('[Synthetic]\n')
        beta = base / 'Beta.zip'
        with zipfile.ZipFile(beta, 'w') as archive:
            archive.writestr('romfs/shared.txt', 'beta')
        invalid = base / 'invalid.txt'
        invalid.write_text('wrong type')
        active = base / 'game-active'
        (self.root / 'data' / 'launcher.json').write_text(
            json.dumps({'game_dir': str(game), 'warn_low_commit': False, 'telemetry': 'off'}))
        script = ("import hashlib,json,runpy,subprocess,sys\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import jobs,saves,winsys\n"
                  "root,active=map(Path,sys.argv[1:])\n"
                  "def rebuild(job):\n"
                  " job.begin('compile_changed')\n"
                  " game=Path(job.game_dir)\n"
                  " key='Alpha/cheats/0000000000000000.txt'\n"
                  " digest=hashlib.sha256((game/'mods'/key).read_bytes()).hexdigest()\n"
                  " (game/'build-cache'/'mod-code.json').write_text(json.dumps({key:digest}))\n"
                  "def spawn(_): return subprocess.Popen([sys.executable,'-c','pass'],"
                  "stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n"
                  "sys.argv=['launcher.worker','--root',str(root)]\n"
                  "with (mock.patch.object(jobs.ModsRebuildJob,'run',rebuild), mock.patch.object(saves,'game_running',"
                  "side_effect=lambda _: active.exists()), mock.patch.object(winsys,'start_game',spawn), "
                  "mock.patch.object(winsys,'keep_awake'), mock.patch.object(winsys,'open_path')):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root), str(active)], cwd=ROOT,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop_worker, worker)
        frames = queue.Queue()

        def collect():
            for line in worker.stdout:
                frames.put(json.loads(line))

        threading.Thread(target=collect, daemon=True).start()

        def request(request_id, method, **fields):
            worker.stdin.write(json.dumps({'id': request_id, 'method': method, **fields}) + '\n')
            worker.stdin.flush()
            frame = frames.get(timeout=10)
            self.assertEqual(frame['id'], request_id)
            return frame['result']

        self.assertEqual(request(1, 'hello', protocol=1)['lock'], 'held')
        self.assertEqual(request(2, 'mods_list', page=0)['items'], [])
        self.assertFalse((game / 'mods').exists())
        self.assertEqual(request(3, 'mod_add', path=str(invalid))['status'], 'invalid_mod')
        self.assertEqual(request(4, 'mod_add', path=str(alpha))['status'], 'ok')
        self.assertEqual(request(5, 'mod_add', path=str(beta))['status'], 'ok')
        first = request(6, 'mods_list', page=0)['items']
        self.assertEqual([mod['name'] for mod in first], ['Alpha', 'Beta'])
        self.assertTrue(first[0]['waiting'])
        self.assertEqual(first[0]['overlaps'], [{'name': 'Beta', 'files': 1, 'wins': True}])
        active.touch()
        self.assertEqual(request(7, 'mod_enabled', name='Alpha', value=False)['status'], 'game_running')
        self.assertEqual(request(8, 'mod_move', name='Beta', direction=-1)['status'], 'game_running')
        active.unlink()
        self.assertEqual(request(9, 'mod_move', name='Beta', direction=-1)['status'], 'ok')
        self.assertEqual(request(10, 'mod_enabled', name='Alpha', value=False)['status'], 'ok')
        disabled = request(11, 'mods_list', page=0)['items']
        self.assertEqual([mod['name'] for mod in disabled], ['Beta', 'Alpha'])
        self.assertFalse(disabled[1]['enabled'])
        self.assertFalse(disabled[1]['waiting'])
        self.assertEqual(request(12, 'mod_enabled', name='Alpha', value=True)['status'], 'ok')
        enabled = request(13, 'mods_list', page=0)['items']
        self.assertTrue(enabled[1]['waiting'])
        self.assertEqual(enabled[1]['overlaps'], [{'name': 'Beta', 'files': 1, 'wins': False}])
        self.assertEqual(request(14, 'open_mods_dir')['status'], 'ok')
        self.assertEqual(request(15, 'play')['status'], 'building')
        observed = []
        for _ in range(10):
            frame = frames.get(timeout=10)
            observed.append(frame['event'])
            if frame['event'] == 'game_ended':
                break
        self.assertEqual([event for event in observed if event != 'job_progress'],
                         ['job_started', 'job_ended', 'game_started', 'game_ended'])
        self.assertFalse(request(16, 'mods_list', page=0)['items'][1]['waiting'])
        for index in range(5):
            folder = game / 'mods' / f'Extra-{index}' / 'romfs'
            folder.mkdir(parents=True)
            (folder / 'fixture.txt').write_text('synthetic asset')
        tail = request(17, 'mods_list', page=1)
        self.assertEqual((tail['page'], tail['pages'], tail['count'], len(tail['items'])), (1, 2, 7, 1))
        self.assertEqual(request(18, 'mod_move', name=tail['items'][0]['name'], direction=-1)['page'], 0)
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=10), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: mods move result=ok', log)
        self.assertIn('worker: play status=rebuild', log)

    def gamebanana_session(self):
        import hashlib
        import io
        import zipfile
        from launcher.platform import game_executable

        base = Path(self.tmp.name)
        game = base / 'game'
        (game / 'build-cache').mkdir(parents=True)
        (game / 'exefs').mkdir()
        (game / 'exefs' / 'main').write_bytes(b'NSO0' + bytes(0x44))
        (game / 'build-cache' / 'state.json').write_text(
            json.dumps({'version': 2, 'kit': '0.0.1', 'steps': {'compile': {}, 'exefs': {}, 'romfs': {}}}))
        game_executable(game).write_text('not a real executable')
        (self.root / 'data' / 'launcher.json').write_text(
            json.dumps({'game_dir': str(game), 'warn_low_commit': False, 'telemetry': 'off'}))
        routes = self.gb_routes = {}
        slow = threading.Event()

        def archive(fid, members):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w') as z:
                for name, data in members:
                    z.writestr(name, data)
            data = buf.getvalue()
            routes[f'/files/f{fid}.zip'] = (200, {}, data)
            routes[f'/dl/{fid}'] = (302, {'Location': f'/files/f{fid}.zip'}, b'')
            routes[f'/apiv11/File/{fid}/RawFileList'] = (200, {}, '\n'.join(n for n, _d in members).encode())
            return data

        def entry(fid, data, **over):
            item = {'_idRow': fid, '_sFile': f'f{fid}.zip', '_nFilesize': len(data),
                    '_sMd5Checksum': hashlib.md5(data).hexdigest(), '_tsDateAdded': 1790000000, '_sVersion': '1.0',
                    '_sDescription': f'option {fid}', '_sAnalysisResult': 'ok', '_sAvResult': 'clean'}
            item.update(over)
            return item

        def page(mid, files, **over):
            body = {'_idRow': mid, '_sName': 'Blue Tunic', '_aGame': {'_idRow': 26242, '_sName': 'Game'},
                    '_aSubmitter': {'_sName': 'Someone'}, '_sVersion': '1.0', '_tsDateUpdated': 1790000000,
                    '_sProfileUrl': f'https://gamebanana.com/mods/{mid}', '_aFiles': files}
            body.update(over)
            routes[f'/apiv11/Mod/{mid}/ProfilePage'] = (200, {'Content-Type': 'application/json'},
                                                        json.dumps(body).encode())

        plain = archive(11, [('Blue/romfs/a.bin', 'a')])
        page(1001, [entry(11, plain)])
        two = archive(21, [('A/romfs/a.bin', 'a'), ('B/romfs/b.bin', 'b'), ('tool.exe', 'x')])
        page(1002, [entry(21, two)])
        code = archive(31, [('Code/romfs/a.bin', 'a'), ('Code/cheats/0000000000000000.txt', '[Cheat]\n')])
        page(1003, [entry(31, code), entry(32, plain, _sFile='f32.zip')], _sName='Coded')
        routes['/apiv11/File/32/RawFileList'] = (200, {}, b'Blue/romfs/a.bin')
        unchecked = archive(41, [('Blue/romfs/a.bin', 'a')])
        page(1004, [entry(41, unchecked, _sAnalysisResult='pending')], _sName='Unchecked')
        page(1006, [entry(61, plain, _sFile='f61.tar')], _sName='Rar')
        routes['/apiv11/File/61/RawFileList'] = (200, {}, b'Blue/romfs/a.bin')
        big = io.BytesIO()
        with zipfile.ZipFile(big, 'w') as z:
            z.writestr('Slow/romfs/a.bin', bytes(300000))
        slow_data = big.getvalue()
        routes['/apiv11/File/51/RawFileList'] = (200, {}, b'Slow/romfs/a.bin')
        routes['/dl/51'] = (302, {'Location': '/files/slow.zip'}, b'')
        page(1005, [entry(51, slow_data)], _sName='Slow')
        page(1007, [entry(71, plain, _sFile='f71.zip')], _sName='Unlisted')

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == '/files/slow.zip':
                    self.send_response(200)
                    self.send_header('Content-Length', str(len(slow_data)))
                    self.end_headers()
                    try:
                        for index in range(0, len(slow_data), 2000):
                            self.wfile.write(slow_data[index:index + 2000])
                            self.wfile.flush()
                            if slow.wait(0.05):
                                break
                    except OSError:
                        pass
                    return
                found = routes.get(self.path)
                if not found:
                    self.send_error(404)
                    return
                self.send_response(found[0])
                for key, value in found[1].items():
                    self.send_header(key, value)
                self.send_header('Content-Length', str(len(found[2])))
                self.end_headers()
                self.wfile.write(found[2])

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        active = base / 'game-active'
        script = ("import runpy,sys\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import gamebanana,saves,winsys\n"
                  "gamebanana.GAP_SECONDS=0\n"
                  "root,active=map(Path,sys.argv[1:])\n"
                  "sys.argv=['launcher.worker','--root',str(root)]\n"
                  "with (mock.patch.object(saves,'game_running',side_effect=lambda _: active.exists()), "
                  "mock.patch.object(winsys,'keep_awake')):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        env = dict(os.environ, NX2SARIA_GAMEBANANA_URL=f'http://127.0.0.1:{server.server_port}/apiv11')
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root), str(active)], cwd=ROOT, env=env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop_worker, worker)
        frames = queue.Queue()

        def collect():
            for line in worker.stdout:
                frames.put(json.loads(line))

        threading.Thread(target=collect, daemon=True).start()
        events = []

        def take(timeout=15):
            return frames.get(timeout=timeout)

        counter = [0]

        def request(method, **fields):
            counter[0] += 1
            worker.stdin.write(json.dumps({'id': counter[0], 'method': method, **fields}) + '\n')
            worker.stdin.flush()
            while True:
                frame = take()
                if 'event' in frame:
                    events.append(frame)
                    continue
                self.assertEqual(frame['id'], counter[0])
                return frame.get('result', frame)

        def ended():
            while True:
                for index, frame in enumerate(events):
                    if frame['event'] == 'job_ended':
                        return events.pop(index)
                events.append(take(30))

        return worker, request, ended, events, game, active, slow

    def test_gamebanana_lookup_variants_and_install(self):
        worker, request, ended, events, game, active, slow = self.gamebanana_session()
        hello = request('hello', protocol=1)
        self.assertIn('gamebanana', hello['capabilities'])
        bad = request('gb_lookup', text='https://example.com/mods/1')
        self.assertEqual(bad['status'], 'error')
        self.assertIn('no GameBanana link', bad['message'])
        self.assertEqual(request('gb_lookup', text=5)['error']['code'], 'invalid_reference')
        gone = request('gb_lookup', text='999999')
        self.assertEqual(gone['status'], 'error')
        self.assertIn('no such mod', gone['message'])
        two = request('gb_lookup', text='https://gamebanana.com/mods/1002')
        self.assertEqual(two['status'], 'ok')
        self.assertEqual(two['file_index'], 0)
        self.assertEqual((two['page']['id'], two['page']['name'], two['page']['author'], two['page']['url']),
                         (1002, 'Blue Tunic', 'Someone', 'https://gamebanana.com/mods/1002'))
        info = two['page']['files'][0]
        self.assertEqual((info['id'], info['name'], info['checked_ok'], info['checked'], info['added']),
                         (21, 'f21.zip', True, ['ok', 'clean'], 1790000000))
        self.assertEqual([(r['path'], r['has_code']) for r in two['layout']['roots']], [('A', False), ('B', False)])
        self.assertEqual((two['layout']['file_id'], two['layout']['programs']), (21, 1))
        self.assertEqual(request('gb_file', mod_id=1002, file_id=21)['layout'], two['layout'])
        self.assertEqual(request('gb_file', mod_id=1002, file_id=99)['error']['code'], 'invalid_file')
        for chosen, reason in (([], 'no_choice'), (['C'], 'no_choice'), (['A', 'A'], 'no_choice')):
            self.assertEqual(request('gb_install', mod_id=1002, file_id=21, chosen=chosen, confirmed=False),
                             {'status': 'refused', 'reason': reason})
        self.assertEqual(request('gb_install', mod_id=7, file_id=21, chosen=['A'], confirmed=False)['reason'],
                         'not_looked_up')
        active.touch()
        self.assertEqual(request('gb_install', mod_id=1002, file_id=21, chosen=['A'], confirmed=False),
                         {'status': 'refused', 'reason': 'game_running'})
        active.unlink()
        self.assertEqual(request('gb_install', mod_id=1002, file_id=21, chosen=['A', 'B'], confirmed=False),
                         {'status': 'started'})
        done = ended()
        self.assertEqual((done['action'], done['outcome'], done['code']), ('mod_install', 'complete', False))
        self.assertEqual(done['targets'], ['Blue Tunic - A', 'Blue Tunic - B'])
        self.assertEqual([m['name'] for m in done['page']['items']], ['Blue Tunic - A', 'Blue Tunic - B'])
        self.assertTrue(all(m['enabled'] for m in done['page']['items']))
        self.assertTrue(any(e['event'] == 'job_started' for e in events))
        rar = request('gb_lookup', text='1006')
        self.assertEqual(request('gb_install', mod_id=1006, file_id=61, chosen=['Blue'],
                                 confirmed=False)['reason'], 'not_archive')
        self.assertEqual(rar['status'], 'ok')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('mods: gamebanana: test server in use (http://127.0.0.1:', log)
        self.assertIn('mods: gamebanana: mod 1002 looked up: 1 file(s)', log)
        self.assertIn('mods: gamebanana: install mod=1002 file=21 variants=2 code=no checked=yes confirmed=no', log)
        self.assertIn('mods: gamebanana: install mod=1002 result=complete targets=2 code=no', log)
        self.assertIn('mods: gamebanana: install refused: the game is running', log)

    def test_gamebanana_code_and_unchecked_files_need_confirmation(self):
        worker, request, ended, events, game, active, slow = self.gamebanana_session()
        request('hello', protocol=1)
        found = request('gb_lookup', text='nx2saria:https://gamebanana.com/mmdl/32,Mod,1003')
        self.assertEqual((found['file_index'], found['layout']['file_id']), (1, 32))
        first = request('gb_file', mod_id=1003, file_id=31)
        self.assertEqual(first['layout']['roots'][0]['has_code'], True)
        self.assertEqual(request('gb_install', mod_id=1003, file_id=31, chosen=['Code'], confirmed=False),
                         {'status': 'needs_confirmation', 'reasons': ['code']})
        self.assertEqual(request('mods_list', page=0)['items'], [])
        self.assertEqual(request('gb_install', mod_id=1003, file_id=31, chosen=['Code'], confirmed='yes')['status'],
                         'needs_confirmation')
        self.assertEqual(request('gb_install', mod_id=1003, file_id=31, chosen=['Code'], confirmed=True),
                         {'status': 'started'})
        done = ended()
        self.assertEqual((done['outcome'], done['code'], done['targets']), ('complete', True, ['Coded']))
        self.assertTrue(done['page']['items'][0]['enabled'])
        request('gb_lookup', text='1004')
        self.assertEqual(request('gb_install', mod_id=1004, file_id=41, chosen=['Blue'], confirmed=False),
                         {'status': 'needs_confirmation', 'reasons': ['unchecked']})
        self.assertEqual(request('gb_install', mod_id=1004, file_id=41, chosen=['Blue'], confirmed=True)['status'],
                         'started')
        self.assertEqual(ended()['targets'], ['Unchecked'])
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('mods: gamebanana: install mod=1003 needs confirmation: code', log)
        self.assertIn('mods: gamebanana: install mod=1003 file=31 variants=1 code=yes checked=yes confirmed=yes', log)
        self.assertIn('mods: gamebanana: install mod=1003 result=complete targets=1 code=yes', log)
        self.assertIn('mods: gamebanana: install mod=1004 file=41 variants=1 code=no checked=no confirmed=yes', log)

    def test_gamebanana_install_cancel_and_busy_refusals(self):
        worker, request, ended, events, game, active, slow = self.gamebanana_session()
        request('hello', protocol=1)
        self.assertEqual(request('gb_lookup', text='1005')['status'], 'ok')
        self.assertEqual(request('gb_install', mod_id=1005, file_id=51, chosen=['Slow'], confirmed=False),
                         {'status': 'started'})
        self.assertEqual(request('gb_lookup', text='1001')['error']['code'], 'mods_unavailable')
        self.assertEqual(request('mod_remove', name='x')['error']['code'], 'mods_unavailable')
        self.assertEqual(request('cancel_job')['status'], 'cancelling')
        done = ended()
        self.assertEqual((done['action'], done['outcome'], done['targets']), ('mod_install', 'cancelled', []))
        slow.set()
        self.assertEqual(request('mods_list', page=0)['count'], 0)
        mods_folder = game / 'mods'
        self.assertEqual([p.name for p in mods_folder.iterdir()] if mods_folder.exists() else [], [])
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('mods: gamebanana: install mod=1005 result=cancelled targets=0 code=no', log)

    def test_mod_remove_reports_refusals_and_what_it_kept(self):
        worker, request, ended, events, game, active, slow = self.gamebanana_session()
        request('hello', protocol=1)
        request('gb_lookup', text='1001')
        request('gb_install', mod_id=1001, file_id=11, chosen=['Blue'], confirmed=False)
        self.assertEqual(ended()['targets'], ['Blue Tunic'])
        self.assertEqual(request('mod_remove', name='')['error']['code'], 'invalid_mod')
        self.assertEqual(request('mod_remove', name='Blue Tunic', page=-1)['error']['code'], 'invalid_mod')
        refused = request('mod_remove', name='Nothing Here')
        self.assertEqual((refused['status'], refused['name']), ('refused', 'Nothing Here'))
        self.assertIn('not in the mods folder', refused['detail'])
        refused = request('mod_remove', name='../game')
        self.assertEqual(refused['status'], 'refused')
        active.touch()
        self.assertEqual(request('mod_remove', name='Blue Tunic'), {'status': 'game_running', 'name': 'Blue Tunic'})
        self.assertTrue((game / 'mods' / 'Blue Tunic').is_dir())
        active.unlink()
        (game / 'mods' / 'Blue Tunic.zip').write_bytes(b'PK\x05\x06' + bytes(18))
        removed = request('mod_remove', name='Blue Tunic')
        self.assertEqual((removed['status'], removed['name']), ('removed', 'Blue Tunic'))
        self.assertEqual(removed['kept'], ['Blue Tunic.zip'])
        self.assertEqual((removed['page']['count'], removed['page']['items']), (0, []))
        self.assertFalse((game / 'mods' / 'Blue Tunic').exists())
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('mods: removed Blue Tunic', log)
        self.assertIn('worker: mods remove result=removed', log)
        self.assertIn('worker: mods remove result=refused', log)
        self.assertIn('worker: mods remove result=game_running', log)

    def gamebanana_mod(self, game, name, mod, file, latest, md5='0' * 32):
        folder = game / 'mods' / name
        (folder / 'romfs').mkdir(parents=True)
        (folder / 'romfs' / 'old.bin').write_text('old')
        (folder / 'nx2saria-source.json').write_text(json.dumps(
            {'site': 'gamebanana', 'mod': mod, 'file': file, 'md5': md5, 'description': f'option {latest}',
             'version': '0.9', 'variant': ''}))

    def updates_checked(self, events, request):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            found = [e for e in events if e['event'] == 'mod_updates_checked']
            if found:
                self.assertEqual(len(found), 1)
                events.remove(found[0])
                return found[0]
            time.sleep(0.05)
            request('mods_list', page=0)
        self.fail('no update check')

    def rows(self, request):
        first = request('mods_list', page=0)
        items = list(first['items'])
        for number in range(1, first['pages']):
            items += request('mods_list', page=number)['items']
        return {m['name']: m for m in items}

    def test_an_update_warns_about_code_only_when_the_installed_mod_had_none(self):
        from launcher import mod_layout, worker_gamebanana

        def mod(name, files):
            folder = Path(self.tmp.name) / 'mods' / name
            for file in files:
                (folder / file).parent.mkdir(parents=True, exist_ok=True)
                (folder / file).write_text('x')
            return folder

        with_code = mod_layout.classify(['romfs/a.bin', 'cheats/0100000000000000/c.txt']).roots
        without = mod_layout.classify(['romfs/a.bin']).roots
        self.assertTrue(any(mod_layout.has_code(r) for r in with_code))
        plain = mod('Plain', ['romfs/a.bin'])
        coded = mod('Coded', ['romfs/a.bin', 'cheats/0100000000000000/c.txt'])
        self.assertTrue(worker_gamebanana.brings_new_code(plain, with_code))
        self.assertFalse(worker_gamebanana.brings_new_code(coded, with_code))
        self.assertFalse(worker_gamebanana.brings_new_code(plain, without))
        self.assertTrue(worker_gamebanana.brings_new_code(Path(self.tmp.name) / 'mods' / 'Missing', with_code))

    def test_mod_updates_are_checked_once_and_update_in_place(self):
        import hashlib
        from launcher import mods

        worker, request, ended, events, game, active, slow = self.gamebanana_session()
        current = hashlib.md5(self.gb_routes['/files/f21.zip'][2]).hexdigest()
        self.gamebanana_mod(game, 'Old Tunic', 1001, 10, 11)
        self.gamebanana_mod(game, 'Code Mod', 1003, 30, 31)
        self.gamebanana_mod(game, 'Pending Mod', 1004, 40, 41)
        self.gamebanana_mod(game, 'Slow Mod', 1005, 50, 51)
        self.gamebanana_mod(game, 'Unlisted Mod', 1007, 70, 71)
        self.gamebanana_mod(game, 'Current Mod', 1002, 21, 21, md5=current)
        self.gamebanana_mod(game, 'Gone Mod', 999999, 1, 1)
        (game / 'mods' / 'Hand Made' / 'romfs').mkdir(parents=True)
        (game / 'mods' / 'Hand Made' / 'romfs' / 'h.bin').write_text('h')
        mods.set_enabled(game, 'Old Tunic', False)
        mods.move(game, 'Slow Mod', -1)
        order = [m.name for m in mods.scan(game, details=False)]
        hello = request('hello', protocol=1)
        self.assertIn('mod_updates', hello['capabilities'])
        active.touch()
        self.assertEqual([name for name, m in self.rows(request).items() if 'update' in m], [])
        self.assertEqual(request('mod_update', name='Old Tunic', file_id=11, confirmed=False),
                         {'status': 'refused', 'reason': 'game_running'})
        log_file = self.root / 'data' / 'logs' / 'launcher.log'
        self.assertNotIn('updates checked', log_file.read_text())
        active.unlink()
        self.assertEqual(request('mod_update', name='Old Tunic', file_id=11, confirmed=False),
                         {'status': 'refused', 'reason': 'not_offered'})
        request('mods_list', page=0)
        self.assertEqual(self.updates_checked(events, request)['count'], 5)
        rows = self.rows(request)
        self.assertEqual(sorted(name for name, m in rows.items() if 'update' in m),
                         ['Code Mod', 'Old Tunic', 'Pending Mod', 'Slow Mod', 'Unlisted Mod'])
        size = len(self.gb_routes['/files/f11.zip'][2])
        self.assertEqual(rows['Old Tunic']['update'], {
            'why': 'new_file', 'author': 'Someone', 'url': 'https://gamebanana.com/mods/1001',
            'files': [{'id': 11, 'label': 'option 11', 'version': '1.0', 'size': size, 'checked': ['ok', 'clean']}]})
        self.assertEqual([e for e in events if e['event'] == 'mod_updates_checked'], [])
        for name, file_id in (('Old Tunic', 99), ('Old Tunic', '11'), ('Current Mod', 21), ('Hand Made', 11),
                              ('../game', 11), (5, 11)):
            self.assertEqual(request('mod_update', name=name, file_id=file_id, confirmed=True),
                             {'status': 'refused', 'reason': 'not_offered'}, (name, file_id))
        active.touch()
        self.assertEqual(request('mod_update', name='Old Tunic', file_id=11, confirmed=False),
                         {'status': 'refused', 'reason': 'game_running'})
        self.assertTrue((game / 'mods' / 'Old Tunic' / 'romfs' / 'old.bin').is_file())
        active.unlink()
        refused = request('mod_update', name='Unlisted Mod', file_id=71, confirmed=True)
        self.assertEqual((refused['status'], refused['reason']), ('refused', 'unread'))

        self.assertEqual(request('mod_update', name='Old Tunic', file_id=11, confirmed=False), {'status': 'started'})
        done = ended()
        self.assertEqual((done['action'], done['outcome'], done['targets'], done['code']),
                         ('mod_update', 'complete', ['Old Tunic'], False))
        self.assertEqual([p.name for p in sorted((game / 'mods' / 'Old Tunic' / 'romfs').iterdir())], ['a.bin'])
        self.assertEqual(json.loads((game / 'mods' / 'Old Tunic' / 'nx2saria-source.json').read_text())['file'], 11)
        self.assertEqual([m.name for m in mods.scan(game, details=False)], order)
        rows = self.rows(request)
        self.assertEqual((rows['Old Tunic']['enabled'], 'update' in rows['Old Tunic']), (False, False))
        self.assertNotIn('update', next(m for m in done['page']['items'] if m['name'] == 'Old Tunic'))

        self.assertEqual(request('mod_update', name='Code Mod', file_id=31, confirmed=False),
                         {'status': 'needs_confirmation', 'reasons': ['code']})
        self.assertEqual(request('mod_update', name='Code Mod', file_id=31, confirmed='yes')['status'],
                         'needs_confirmation')
        self.assertTrue((game / 'mods' / 'Code Mod' / 'romfs' / 'old.bin').is_file())
        self.assertEqual(request('mod_update', name='Code Mod', file_id=31, confirmed=True), {'status': 'started'})
        done = ended()
        self.assertEqual((done['outcome'], done['code'], done['targets']), ('complete', True, ['Code Mod']))
        self.assertTrue((game / 'mods' / 'Code Mod' / 'cheats').is_dir())
        self.assertEqual(request('mod_update', name='Pending Mod', file_id=41, confirmed=False),
                         {'status': 'needs_confirmation', 'reasons': ['unchecked']})

        self.assertEqual(request('mod_update', name='Slow Mod', file_id=51, confirmed=False), {'status': 'started'})
        self.assertEqual(request('mod_update', name='Pending Mod', file_id=41, confirmed=True)['error']['code'],
                         'mods_unavailable')
        self.assertEqual(request('cancel_job')['status'], 'cancelling')
        done = ended()
        self.assertEqual((done['action'], done['outcome'], done['targets']), ('mod_update', 'cancelled', ['Slow Mod']))
        slow.set()
        self.assertTrue((game / 'mods' / 'Slow Mod' / 'romfs' / 'old.bin').is_file())
        self.assertIn('update', self.rows(request)['Slow Mod'])
        self.assertEqual([m.name for m in mods.scan(game, details=False)], order)
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        log = log_file.read_text()
        self.assertEqual(log.count('mods: gamebanana: updates checked for 7 mod(s): 5 with a new file, 1 current, '
                                   '0 no longer offered, 1 could not be read'), 1)
        self.assertIn('mods: gamebanana: update refused: the game is running', log)
        self.assertIn('mods: gamebanana: update mod=1001 file=10 to=11 code=no checked=yes confirmed=no', log)
        self.assertIn('mods: gamebanana: Old Tunic updated from file 10 (0.9) to file 11 (1.0)', log)
        self.assertIn('mods: gamebanana: update mod=1001 result=complete code=no', log)
        self.assertIn('mods: gamebanana: update mod=1003 needs confirmation: code', log)

    def test_gamebanana_test_server_is_loopback_only(self):
        from launcher import worker_gamebanana
        for value, expected in (('', None), ('https://gamebanana.com/apiv11/', None),
                                ('ftp://127.0.0.1/x', None), ('http://example.com:8000/apiv11/', None)):
            with patch.dict(os.environ, {worker_gamebanana.API_ENV: value}):
                self.assertIsNone(worker_gamebanana.override())
        with patch.dict(os.environ, {worker_gamebanana.API_ENV: 'http://127.0.0.1:8000/apiv11'}):
            self.assertEqual(worker_gamebanana.override(), ('http://127.0.0.1:8000/apiv11/', frozenset(['127.0.0.1'])))

    def test_reports_question_reuses_tk_answers_and_keeps_preview_exact(self):
        import base64
        from launcher import telemetry, versions
        from launcher.platform import game_executable

        game = Path(self.tmp.name) / 'game'
        logs = game / 'logs'
        logs.mkdir(parents=True)
        cache = game / 'build-cache'
        cache.mkdir()
        (cache / 'state.json').write_text('{"kit":"0.0.1","steps":{"compile":{}}}')
        game_executable(game).touch()
        path = self.root / 'data' / 'launcher.json'
        path.write_text(json.dumps({'game_dir': str(game)}))
        summary = telemetry.example_summary()
        (logs / telemetry.SUMMARY).write_text(json.dumps(summary))

        def talk(requests, immediate_timeout=False):
            env = dict(os.environ, NX2SARIA_TELEMETRY_URL='http://127.0.0.1:1',
                       NX2SARIA_ELECTRON_TEST_SEND_REPORTS='0')
            messages = [{'method': 'hello', 'protocol': 1}, *requests]
            startup = ['-m', 'launcher.worker']
            if immediate_timeout:
                startup = ['-c', "import runpy; from launcher import telemetry; telemetry.QUESTION_SECONDS=0; "
                                 "runpy.run_module('launcher.worker', run_name='__main__')"]
            result = subprocess.run([sys.executable, *startup, '--root', str(self.root)], cwd=ROOT,
                                    input=''.join(json.dumps({'id': i, **request}) + '\n'
                                                  for i, request in enumerate(messages, 1)),
                                    env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            return [frame['result'] for frame in map(json.loads, result.stdout.splitlines())]

        hello, opening, preview, touched, refused = talk([
            {'method': 'reports_home', 'after': ''},
            {'method': 'reports_preview', 'offset': 0},
            {'method': 'reports_status'},
            {'method': 'reports_answer', 'answer': "don't send"},
        ])
        ver = versions.display(hello['version'])
        self.assertIn('reports', hello['capabilities'])
        self.assertTrue(opening['question'])
        self.assertIn(opening['seconds'], (29, 30))
        self.assertFalse(opening['send_enabled'])
        self.assertFalse(preview['example'])
        self.assertEqual(base64.b64decode(preview['chunk']), telemetry.body(telemetry.payload(summary, ver)))
        self.assertTrue(touched['question'])
        self.assertIsNone(touched['seconds'])
        self.assertFalse(refused['question'])
        self.assertEqual(refused['consent'], 'off')
        self.assertEqual(json.loads(path.read_text())['telemetry_asked'], ver)
        self.assertFalse((logs / telemetry.SUMMARY).exists())
        self.assertTrue((logs / telemetry.SENT).is_file())
        _, already_asked = talk([{'method': 'reports_home', 'after': ''}])
        self.assertFalse(already_asked['question'])

        path.write_text(json.dumps({'game_dir': str(game)}))
        _, after_job, closed = talk([{'method': 'reports_home', 'after': 'installation'}, {'method': 'reports_close'}])
        self.assertTrue(after_job['question'])
        self.assertIsNone(after_job['seconds'])
        self.assertFalse(closed['question'])
        self.assertEqual(closed['consent'], 'on')
        self.assertEqual(json.loads(path.read_text())['telemetry_notice'], '1')

        path.write_text(json.dumps({'game_dir': str(game)}))
        _, unanswered = talk([{'method': 'reports_home', 'after': ''}])
        self.assertTrue(unanswered['question'])
        self.assertNotIn('telemetry_asked', json.loads(path.read_text()))
        _, expired, notice = talk([{'method': 'reports_home', 'after': ''}, {'method': 'reports_status'}],
                                  immediate_timeout=True)
        self.assertEqual(expired['seconds'], 0)
        self.assertFalse(notice['question'])
        self.assertTrue(notice['notice'])
        self.assertEqual(notice['consent'], 'on')
        self.assertEqual(json.loads(path.read_text())['telemetry_notice'], '1')

    def test_reports_use_exact_tk_bytes_and_shared_sent_marker(self):
        import base64
        from launcher import telemetry, versions
        from launcher.platform import game_executable
        from launcher.settings import Settings

        game = Path(self.tmp.name) / 'game'
        logs = game / 'logs'
        logs.mkdir(parents=True)
        cache = game / 'build-cache'
        cache.mkdir()
        (cache / 'state.json').write_text('{"kit":"0.0.1","steps":{"compile":{}}}')
        game_executable(game).touch()
        version = (ROOT / 'VERSION').read_text().strip()
        summary = telemetry.example_summary()
        pending = logs / telemetry.SUMMARY
        sent = logs / telemetry.SENT
        settings = self.root / 'data' / 'launcher.json'
        requests = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                data = self.rfile.read(int(self.headers['Content-Length']))
                requests.append((self.path, data))
                self.send_response(201 if self.path == '/v1/session' else 410)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f'http://127.0.0.1:{server.server_port}'

        def enter(sending, state, retired=False, comment=None):
            settings.write_text(json.dumps({'game_dir': str(game), 'telemetry': state,
                                            'telemetry_asked': versions.display(version),
                                            'telemetry_closed': versions.display(version) if retired else ''}))
            env = dict(os.environ, NX2SARIA_TELEMETRY_URL=url,
                       NX2SARIA_ELECTRON_TEST_SEND_REPORTS='1' if sending else '0')
            wire = [{'id': 1, 'method': 'hello', 'protocol': 1},
                    {'id': 2, 'method': 'reports_preview', 'offset': 0},
                    {'id': 3, 'method': 'reports_home', 'after': ''}]
            if comment:
                wire.append({'id': 4, 'method': 'reports_comment', 'text': comment, 'attach': True})
            result = subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(self.root)], cwd=ROOT,
                                    input=''.join(json.dumps(request) + '\n' for request in wire),
                                    env=env, text=True, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            return [frame['result'] for frame in map(json.loads, result.stdout.splitlines())]

        pending.write_text(json.dumps(summary))
        _, _, view = enter(False, 'on')
        self.assertFalse(view['send_enabled'])
        self.assertTrue(pending.exists())
        self.assertEqual(requests, [])
        self.assertIn('telemetry: Electron test sending is off; session summary left for the installed launcher',
                      (self.root / 'data' / 'logs' / 'launcher.log').read_text())
        _, _, view = enter(True, 'off')
        self.assertEqual(view['consent'], 'off')
        self.assertTrue(pending.exists())
        self.assertEqual(requests, [])
        _, _, view = enter(True, 'on', retired=True)
        self.assertTrue(view['closed'])
        self.assertTrue(pending.exists())
        self.assertEqual(requests, [])

        _, preview, view = enter(True, 'on')
        self.assertTrue(view['send_enabled'])
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0][0], '/v1/session')
        self.assertEqual(base64.b64decode(preview['chunk']), requests[0][1])
        self.assertFalse(pending.exists())
        self.assertTrue(sent.exists())
        reporter = telemetry.Reporter(Settings(settings), version, url=url)
        self.assertEqual(reporter.prepare_session(game).reason, 'no session to report')
        self.assertEqual(len(requests), 1)

        pending.write_text(json.dumps(summary))
        self.assertTrue(reporter.send_session(game).ok)
        self.assertEqual(requests[0], requests[1])
        enter(True, 'on')
        self.assertEqual(len(requests), 2)
        self.assertFalse(pending.exists())
        self.assertTrue(sent.exists())
        _, _, _, blocked = enter(False, 'on', comment='Synthetic feedback')
        self.assertEqual(blocked, {'status': 'failed', 'reason': 'test_sending_disabled'})
        self.assertEqual(len(requests), 2)
        (logs / 'nx2saria.log').write_text('synthetic end line\n')
        _, _, _, comment = enter(True, 'off', comment='  Synthetic feedback  ')
        self.assertEqual(comment['status'], 'sending')
        self.assertEqual(len(requests), 3)
        self.assertEqual(requests[-1][0], '/v1/feedback')
        sent_comment = json.loads(requests[-1][1])
        self.assertEqual(sent_comment['text'], 'Synthetic feedback')
        self.assertIsNone(sent_comment['summary'])
        self.assertEqual(sent_comment['log_tail'], 'synthetic end line\n')
        self.assertEqual(json.loads(settings.read_text())['telemetry_closed'], versions.display(version))

    def test_reports_send_each_game_and_keep_a_newer_pending_summary(self):
        from launcher import telemetry
        from launcher.platform import game_executable

        base = Path(self.tmp.name)
        game = base / 'game'
        game.mkdir()
        game_executable(game).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game), 'telemetry': 'on'}))
        started = threading.Event()
        allow_first = threading.Event()
        payloads = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                payloads.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                if len(payloads) == 1:
                    started.set()
                    if not allow_first.wait(timeout=10):
                        self.send_response(500)
                        self.end_headers()
                        return
                self.send_response(201)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(allow_first.set)
        script = ("import runpy,subprocess,sys,json\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit,telemetry\n"
                  "count=0\n"
                  "def spawn(exe):\n"
                  " global count\n"
                  " count+=1\n"
                  " logs=Path(exe).parent/'logs'\n"
                  " logs.mkdir(exist_ok=True)\n"
                  " summary=telemetry.example_summary()\n"
                  " summary['session']['frames']=count\n"
                  " (logs/telemetry.SUMMARY).write_text(json.dumps(summary))\n"
                  " return subprocess.Popen([sys.executable,'-c','pass'],stdin=subprocess.DEVNULL, "
                  "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with (mock.patch.object(winsys,'start_game',spawn), mock.patch.object(winsys,'keep_awake'), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None)):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        env = dict(os.environ, NX2SARIA_ELECTRON_TEST_SEND_REPORTS='1',
                   NX2SARIA_TELEMETRY_URL=f'http://127.0.0.1:{server.server_port}')
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], cwd=ROOT, env=env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop_worker, worker)
        frames = queue.Queue()

        def collect():
            for line in worker.stdout:
                frames.put(json.loads(line))

        threading.Thread(target=collect, daemon=True).start()

        def request(request_id, method, **fields):
            worker.stdin.write(json.dumps({'id': request_id, 'method': method, **fields}) + '\n')
            worker.stdin.flush()
            return frames.get(timeout=10)['result']

        self.assertEqual(request(1, 'hello', protocol=1)['lock'], 'held')
        for attempt in (2, 3):
            self.assertEqual(request(attempt, 'play')['status'], 'started')
            self.assertEqual(frames.get(timeout=10)['event'], 'game_started')
            self.assertEqual(frames.get(timeout=10)['event'], 'game_ended')
            if attempt == 2:
                self.assertTrue(started.wait(timeout=10))
        self.assertEqual(json.loads((game / 'logs' / telemetry.SUMMARY).read_text())['session']['frames'], 2)
        allow_first.set()
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertEqual([data['summary']['session']['frames'] for data in payloads], [1, 2])
        self.assertFalse((game / 'logs' / telemetry.SUMMARY).exists())
        self.assertEqual(json.loads((game / 'logs' / telemetry.SENT).read_text())['session']['frames'], 2)

    def test_electron_locale_preserves_tk_settings_and_other_preferences(self):
        data = self.root / 'data'
        settings = data / 'launcher.json'
        settings.write_text(json.dumps({'channel': 'preview', 'telemetry': 'off'}))
        before = settings.read_bytes()
        preferences = data / 'electron-preferences.json'
        preferences.write_text(json.dumps({'locale': 'unknown', 'unrelated': {'mode': 3}}))
        requests = [
            {'id': 1, 'method': 'hello', 'protocol': 1},
            {'id': 2, 'method': 'language_info'},
            {'id': 3, 'method': 'language_preference', 'value': 'zh-Hans'},
            {'id': 4, 'method': 'language_preference', 'value': ['ru']},
            {'id': 5, 'method': 'language_info'},
        ]
        result = subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(self.root)], cwd=ROOT,
                                input=''.join(json.dumps(request) + '\n' for request in requests),
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        hello, initial, valid, invalid, retained = map(json.loads, result.stdout.splitlines())
        self.assertIn('language', hello['result']['capabilities'])
        self.assertEqual(initial['result'], {'locale': 'automatic'})
        self.assertEqual(valid['result'], {'locale': 'zh-Hans'})
        self.assertEqual(invalid['error']['code'], 'invalid_preference')
        self.assertEqual(retained['result'], valid['result'])
        self.assertEqual(json.loads(preferences.read_text()), {'locale': 'zh-Hans', 'unrelated': {'mode': 3}})
        self.assertEqual(settings.read_bytes(), before)

    def test_uninstall_keeps_or_removes_only_the_selected_game(self):
        base = Path(self.tmp.name)
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=str(base), TEMP=str(base)))
        for remove in (False, True):
            with self.subTest(remove=remove):
                self.root = base / ('remove' if remove else 'retain')
                game, dump, save, entry = self.uninstall_fixture(legacy=remove)
                worker, hello = self.start_worker('0.0.1')
                self.assertIn('uninstall', hello['result']['capabilities'])
                worker.stdin.write(json.dumps({'id': 2, 'method': 'uninstall', 'remove_game': remove}) + '\n')
                worker.stdin.flush()
                scheduled = json.loads(worker.stdout.readline())
                self.assertEqual(scheduled, {'id': 2, 'result': {'status': 'scheduled'}})
                self.assertEqual(worker.wait(timeout=10), 0)
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline and ((self.root / 'app').exists() or (remove and save.exists())):
                    time.sleep(0.1)
                self.assertFalse(entry.exists(), 'the platform uninstall helper did not run')
                self.assertFalse((self.root / 'app').exists())
                self.assertEqual(save.exists(), not remove)
                self.assertEqual(dump.read_text(), 'original dump fixture')
                self.assertEqual((self.root / 'unrelated').read_text(), 'unrelated file fixture')
                if sys.platform.startswith('linux'):
                    log = self.root / 'data' / 'logs' / 'launcher.log'
                    self.assertTrue(log.is_file())
                    self.assertIn(f'worker: uninstall remove_game={remove} result=scheduled', log.read_text())

    def test_uninstall_refuses_unsafe_or_busy_requests(self):
        base = Path(self.tmp.name)
        game, dump, save, entry = self.uninstall_fixture()
        settings = self.root / 'data' / 'launcher.json'
        settings.write_text(json.dumps({'game_dir': str(base), 'dump': str(dump), 'telemetry': 'off'}))
        worker, _ = self.start_worker('0.0.1')

        def request(request_id, remove_game):
            worker.stdin.write(json.dumps({'id': request_id, 'method': 'uninstall', 'remove_game': remove_game}) + '\n')
            worker.stdin.flush()
            return json.loads(worker.stdout.readline())

        self.assertEqual(request(2, 'yes')['error']['code'], 'invalid_uninstall_request')
        self.assertEqual(request(3, True)['result']['status'], 'unsafe_game')
        marker = settings.with_name('job-running.json')
        marker.write_text('{}')
        self.assertEqual(request(4, False)['result']['status'], 'busy')
        marker.unlink()
        entry.unlink()
        self.assertEqual(request(5, False)['result']['status'], 'unsupported')
        self.assertEqual(save.read_text(), 'save fixture')
        self.assertEqual(dump.read_text(), 'original dump fixture')

    def test_uninstall_refuses_an_external_game(self):
        game, dump, save, _ = self.uninstall_fixture()
        script = ("import sys; from launcher import saves, worker; "
                  "saves.game_running = lambda game: True; "
                  "sys.exit(worker.main(sys.argv[1:]))")
        requests = [{'id': 1, 'method': 'hello', 'protocol': 1},
                    {'id': 2, 'method': 'uninstall', 'remove_game': False},
                    {'id': 3, 'method': 'uninstall', 'remove_game': True}]
        result = subprocess.run([sys.executable, '-c', script, '--root', str(self.root), '--app-version', '0.0.1'],
                                cwd=ROOT, input=''.join(json.dumps(request) + '\n' for request in requests),
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        _, keep, remove = map(json.loads, result.stdout.splitlines())
        self.assertEqual(keep['result']['status'], 'busy')
        self.assertEqual(remove['result']['status'], 'busy')
        self.assertEqual(save.read_text(), 'save fixture')
        self.assertEqual(dump.read_text(), 'original dump fixture')

    def uninstall_fixture(self, legacy=False):
        app = self.root / 'app' / '0.0.1'
        (app / 'tools').mkdir(parents=True)
        (app / 'tools' / 'make_game.py').touch()
        (app / 'VERSION').write_text('0.0.1')
        (app.parent / 'current.txt').write_text('0.0.1')
        data = self.root / 'data'
        dump = data / 'downloads' / 'original.synthetic'
        dump.parent.mkdir(parents=True)
        dump.write_text('original dump fixture')
        game = self.root / 'game'
        game.mkdir()
        save = game / 'progress.sav'
        save.write_text('save fixture')
        (data / 'launcher.json').write_text(json.dumps({'game_dir': str(game), 'dump': str(dump), 'telemetry': 'off'}))
        marker = ('NX2navi.exe' if legacy else 'NX2Saria.exe') if os.name == 'nt' else 'nx2saria-launcher'
        entry = self.root / marker
        entry.touch()
        (self.root / 'unrelated').write_text('unrelated file fixture')
        return game, dump, save, entry

    def test_appearance_assets_reuse_the_installed_cache_and_fixed_names(self):
        import base64
        from launcher.ui import sound

        base = Path(self.tmp.name)
        game = base / 'game'
        game.mkdir()
        settings = self.root / 'data' / 'launcher.json'
        settings.write_text(json.dumps({'game_dir': str(game), 'sounds': 'medium'}))
        script = ("import runpy,sys\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import gamefiles\n"
                  "root,game=sys.argv[1:]\n"
                  "def fonts(layout,gd,dump):\n"
                  " assert (gd,dump)==(game,'')\n"
                  " d=layout.cache/'fonts'; d.mkdir(parents=True,exist_ok=True)\n"
                  " (d/'title.otf').write_bytes(b'OTTO-synthetic-title')\n"
                  " (d/'title.family').write_text('Synthetic Title')\n"
                  " (layout.data/'fonts-extracted').touch()\n"
                  "def sounds(layout,gd,dump):\n"
                  " assert (gd,dump)==(game,'')\n"
                  " d=layout.cache/'sounds'; d.mkdir(parents=True,exist_ok=True)\n"
                  " (d/'select.wav').write_bytes(gamefiles.pcm_to_wav(8000,[(0,0),(500,-500)]))\n"
                  " (layout.data/'sounds-extracted').touch()\n"
                  "sys.argv=['launcher.worker','--root',root]\n"
                  "with (mock.patch.object(gamefiles,'extract_fonts',fonts), "
                  "mock.patch.object(gamefiles,'extract_sounds',sounds)):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root), str(game)], cwd=ROOT,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop_worker, worker)
        serial = 0
        frames = queue.Queue()

        def collect():
            for line in worker.stdout:
                frames.put(json.loads(line))
            frames.put(None)

        threading.Thread(target=collect, daemon=True).start()

        def request(method, **fields):
            nonlocal serial
            serial += 1
            worker.stdin.write(json.dumps({'id': serial, 'method': method, **fields}) + '\n')
            worker.stdin.flush()
            try:
                frame = frames.get(timeout=20)
            except queue.Empty:
                self.fail(f'worker timed out waiting for {method}')
            if frame is None:
                self.fail(worker.stderr.read())
            self.assertEqual(frame['id'], serial)
            return frame

        self.assertIn('appearance', request('hello', protocol=1)['result']['capabilities'])
        self.assertEqual(request('appearance_info')['result']['sound_gain'], sound.LEVELS['medium'])
        self.assertFalse((self.root / 'data' / 'fonts-extracted').exists())
        until = time.monotonic() + 10
        while time.monotonic() < until:
            manifest = request('appearance_assets')['result']
            if manifest['status'] != 'loading':
                break
            time.sleep(0.025)
        self.assertEqual(manifest, {'status': 'ready', 'title': True, 'effects': ['select']})
        self.assertTrue((self.root / 'data' / 'sounds-extracted').exists())
        self.assertTrue((self.root / 'data' / 'fonts-extracted').exists())
        title = request('appearance_asset', asset='title', offset=0)['result']
        self.assertEqual(base64.b64decode(title['chunk']), b'OTTO-synthetic-title')
        wav = request('appearance_asset', asset='select', offset=0)['result']
        decoded = sound.read_wav(base64.b64decode(wav['chunk']))
        self.assertEqual((decoded[0], decoded[1]), (8000, 2))
        self.assertTrue(request('appearance_asset', asset='bad', offset=0).get('error'))
        self.assertIsNone(request('appearance_asset', asset='back', offset=0)['result'])
        self.assertEqual(request('appearance_assets')['result'], manifest)
        self.assertEqual(json.loads(settings.read_text()), {'game_dir': str(game), 'sounds': 'medium'})
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)

    def test_background_uses_shared_cache_and_keeps_previous_picture_on_failure(self):
        import base64
        from PIL import Image
        from launcher.ui import picture

        base = Path(self.tmp.name)
        existing, rejected, selected = (base / (name + '.png') for name in ('existing', 'rejected', 'selected'))
        for filename, color in zip((existing, rejected, selected), ('red', 'blue', 'green')):
            Image.new('RGB', (18, 14), color=color).save(filename)
        invalid = base / 'invalid.png'
        invalid.write_text('this is not an image')
        settings = self.root / 'data' / 'launcher.json'
        settings.write_text(json.dumps({'background': str(existing), 'future_key': 'kept'}))
        cache = self.root / 'data' / 'background.npy'
        picture.keep(existing, cache)
        original_cache = cache.read_bytes()
        script = ("import runpy,sys\n"
                  "from unittest import mock\n"
                  "from launcher.settings import Settings\n"
                  "root,rejected=sys.argv[1:]\n"
                  "write=Settings._write\n"
                  "def fail(self,values):\n"
                  " if values.get('background')==rejected: raise OSError('synthetic settings failure')\n"
                  " return write(self,values)\n"
                  "sys.argv=['launcher.worker','--root',root]\n"
                  "with mock.patch.object(Settings,'_write',fail):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root), str(rejected)], cwd=ROOT,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop_worker, worker)
        serial = 0
        frames = queue.Queue()

        def collect():
            for line in worker.stdout:
                frames.put(json.loads(line))
            frames.put(None)

        threading.Thread(target=collect, daemon=True).start()

        def request(method, **fields):
            nonlocal serial
            serial += 1
            worker.stdin.write(json.dumps({'id': serial, 'method': method, **fields}) + '\n')
            worker.stdin.flush()
            try:
                frame = frames.get(timeout=20)
            except queue.Empty:
                self.fail(f'worker timed out waiting for {method}')
            if frame is None:
                self.fail(worker.stderr.read())
            self.assertEqual(frame['id'], serial)
            self.assertIn('result', frame)
            return frame['result']

        self.assertIn('appearance', request('hello', protocol=1)['capabilities'])
        first = request('appearance_image', offset=0)
        self.assertTrue(base64.b64decode(first['chunk']).startswith(b'\x89PNG\r\n\x1a\n'))
        self.assertEqual(request('appearance_background', path=str(invalid))['status'], 'invalid_picture')
        self.assertEqual(request('appearance_background', path=str(rejected))['status'], 'failed')
        self.assertEqual(cache.read_bytes(), original_cache)
        self.assertEqual(json.loads(settings.read_text())['background'], str(existing))
        applied = request('appearance_background', path=str(selected))
        self.assertEqual(applied['status'], 'ok')
        self.assertEqual(applied['appearance']['background'], selected.name)
        self.assertEqual(picture.kept_shape(cache), (picture.KEEP_H, picture.KEEP_W))
        self.assertNotEqual(request('appearance_image', offset=0)['chunk'], first['chunk'])
        self.assertEqual(request('appearance_background', path=None)['status'], 'ok')
        self.assertFalse(cache.exists())
        self.assertIsNone(request('appearance_image', offset=0))
        self.assertTrue(all(file.is_file() for file in (existing, rejected, selected, invalid)))
        self.assertEqual(json.loads(settings.read_text()), {'background': '', 'future_key': 'kept'})
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)

    def test_appearance_view_reads_existing_settings_and_validates_changes(self):
        from launcher.ui import art

        settings = self.root / 'data' / 'launcher.json'
        initial = {'theme': 'lake', 'custom_panel': '#123456', 'background_dim': 67,
                   'animations': True, 'sounds': 'high', 'telemetry': 'off', 'future_option': 'kept'}
        settings.write_text(json.dumps(initial))
        actions = [
            {'method': 'hello', 'protocol': 1},
            {'method': 'appearance_info'},
            {'method': 'appearance_preference', 'key': 'theme', 'value': 'custom'},
            {'method': 'appearance_preference', 'key': 'custom_background', 'value': '#A1B2C3'},
            {'method': 'appearance_preference', 'key': 'custom_panel', 'value': ''},
            {'method': 'appearance_preference', 'key': 'background_dim', 'value': 40},
            {'method': 'appearance_preference', 'key': 'sounds', 'value': 'off'},
            {'method': 'appearance_preference', 'key': 'animations', 'value': False},
            {'method': 'appearance_preference', 'key': 'theme', 'value': 'unknown'},
            {'method': 'appearance_preference', 'key': 'background_dim', 'value': True},
            {'method': 'appearance_preference', 'key': 'custom_panel', 'value': 'invalid color'},
            {'method': 'appearance_preference', 'key': 'telemetry', 'value': 'on'},
            {'method': 'appearance_info'},
        ]
        result = subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(self.root)], cwd=ROOT,
                                input=''.join(json.dumps({'id': i, **action}) + '\n'
                                              for i, action in enumerate(actions, 1)),
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        hello, before, *changes, after = map(json.loads, result.stdout.splitlines())
        self.assertIn('appearance', hello['result']['capabilities'])
        self.assertEqual(before['result']['theme'], 'lake')
        self.assertEqual(before['result']['background_dim'], 60)
        self.assertEqual(before['result']['palette']['background'], art.theme_palette('lake')['window'])
        self.assertTrue(all('result' in change for change in changes[:6]))
        self.assertTrue(all(change['error']['code'] == 'invalid_preference' for change in changes[6:]))
        final = after['result']
        self.assertEqual(final['theme'], 'custom')
        self.assertEqual(final['colors']['background'], '#a1b2c3')
        self.assertEqual(final['colors']['panel'], art.CUSTOM_DEFAULT['panel'])
        self.assertFalse(final['animations'])
        self.assertEqual((final['sounds'], final['background_dim']), ('off', 40))
        self.assertEqual(json.loads(settings.read_text()), initial | {
            'theme': 'custom', 'custom_background': '#a1b2c3', 'custom_panel': '',
            'background_dim': 40, 'animations': False, 'sounds': 'off'})
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: appearance key=theme result=saved', log)

    def test_steam_update_uses_existing_shortcut_and_leaves_other_entries_intact(self):
        import struct
        from launcher import steam
        from launcher.platform import game_executable

        base = Path(self.tmp.name)
        config = base / 'steam' / 'userdata' / '123' / 'config'
        config.mkdir(parents=True)
        native = config.parents[2]
        vdf = config / 'shortcuts.vdf'
        old, unrelated = steam.add_shortcut(b'', '"independent program"', '"independent folder"', '', '', 'Other Game')
        old, existing = steam.add_shortcut(old, '"prior launcher"', '"prior folder"', '--play', '', steam.LEGACY_NAMES[0])
        vdf.write_bytes(old)
        game = base / 'game'
        game.mkdir()
        game_executable(game).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        running = base / 'steam-is-running'
        running.touch()
        script = ("import runpy,sys,subprocess,time\n"
                  "from pathlib import Path\n"
                  "from types import SimpleNamespace\n"
                  "from unittest import mock\n"
                  "from launcher import gameart,steam\n"
                  "from launcher.ui import art\n"
                  "root,native,base=map(Path,sys.argv[1:])\n"
                  "running=base/'steam-is-running'\n"
                  "flatpak=base/'flatpak'/'.var'/'app'/'com.valvesoftware.Steam'/'data'/'Steam'\n"
                  "exe=native/'steam.exe'\n"
                  "only_flatpak=base/'only-flatpak'\n"
                  "def roots(home=None): return [flatpak] if only_flatpak.exists() else [native]\n"
                  "def find(): return (roots()[0],exe)\n"
                  "def close(_): running.unlink(); return True\n"
                  "def restart(args,**kw): (base/'steam-restarted').write_text(Path(args[0]).name)\n"
                  "pics=dict.fromkeys(('portrait','wide','hero','logo'), object())\n"
                  "def artwork(*args):\n"
                  " with (base/'steam-art-calls').open('a') as f: print('call', file=f)\n"
                  " until=time.monotonic()+10\n"
                  " while (base/'hold-steam-art').exists() and time.monotonic()<until: time.sleep(0.02)\n"
                  " return pics\n"
                  "sys.argv=['launcher.worker','--root',str(root)]\n"
                  "with (mock.patch.object(steam,'find_steam',find), mock.patch.object(steam,'steam_roots',roots), "
                  "mock.patch.object(steam,'steam_running',side_effect=running.exists), "
                  "mock.patch.object(steam,'close_steam',close), "
                  "mock.patch.object(steam,'subprocess',SimpleNamespace(Popen=restart,DEVNULL=subprocess.DEVNULL)), "
                  "mock.patch.object(gameart,'make',artwork), mock.patch.object(art,'sprig_icon'), "
                  "mock.patch.object(art,'png_bytes',return_value=b'Synthetic PNG')):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root), str(native), str(base)], cwd=ROOT,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop_worker, worker)
        frames = queue.Queue()
        serial = 0

        def collect():
            for line in worker.stdout:
                frames.put(json.loads(line))
            frames.put(None)

        threading.Thread(target=collect, daemon=True).start()

        def request(method, **fields):
            nonlocal serial
            serial += 1
            worker.stdin.write(json.dumps({'id': serial, 'method': method, **fields}) + '\n')
            worker.stdin.flush()
            frame = frames.get(timeout=10)
            if frame is None:
                self.fail(worker.stderr.read())
            self.assertEqual(frame['id'], serial)
            self.assertIn('result', frame, frame)
            return frame['result']

        def add():
            self.assertEqual(request('steam_add')['status'], 'adding')
            until = time.monotonic() + 10
            while time.monotonic() < until:
                result = request('steam_result')
                if result['status'] != 'adding':
                    return result
                time.sleep(0.05)
            self.fail('Steam task did not finish')

        self.assertIn('steam', request('hello', protocol=1)['capabilities'])
        self.assertEqual(request('steam_info'), {'status': 'added', 'running': True})
        if sys.platform.startswith('linux'):
            self.assertEqual(add()['status'], 'failed')
            self.assertEqual(vdf.read_bytes(), old)
            running.unlink()
            self.assertEqual(add()['status'], 'failed')
            self.assertEqual(vdf.read_bytes(), old)
            (self.root / 'nx2saria-launcher').touch()
        outcome = add()
        self.assertEqual(outcome['status'], 'ok', outcome)
        table = steam.vdf_load(vdf.read_bytes())[0][2]
        entries = [{key: value for _, key, value in row[2]} for row in table]
        self.assertEqual([struct.unpack('<I', row['appid'])[0] for row in entries], [unrelated, existing])
        other, updated = entries
        self.assertEqual(updated['AppName'], steam.NAME)
        self.assertEqual(other['AppName'], 'Other Game')
        self.assertEqual(other['Exe'], '"independent program"')
        self.assertEqual((config / 'grid' / f'{existing}p.png').read_bytes(), b'Synthetic PNG')
        if sys.platform.startswith('linux'):
            self.assertIn('nx2saria-launcher', updated['Exe'])
            self.assertEqual(updated['LaunchOptions'], '--play')
            self.assertEqual((config / 'shortcuts.vdf.nx2saria-bak').read_bytes(), old)
            (base / 'only-flatpak').touch()
            self.assertEqual(request('steam_info')['status'], 'flatpak_unsupported')
            self.assertEqual(request('steam_add')['status'], 'flatpak_unsupported')
            self.assertFalse((base / 'steam-restarted').exists())
            (base / 'only-flatpak').unlink()
        else:
            self.assertEqual((base / 'steam-restarted').read_text(), 'steam.exe')
            self.assertIn('pythonw.exe', updated['Exe'])
            self.assertIn('steam_play.pyw', updated['LaunchOptions'])
            self.assertEqual((config / 'shortcuts.vdf.nx2navi-backup').read_bytes(), old)
        calls = base / 'steam-art-calls'
        calls_before = len(calls.read_text().splitlines())
        gate = base / 'hold-steam-art'
        gate.touch()
        self.assertEqual(request('steam_add')['status'], 'adding')
        self.assertEqual(request('steam_add')['status'], 'adding')
        worker.stdin.close()
        competing = self.run_worker({'id': 1, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(competing.stdout)['error']['code'], 'busy')
        gate.unlink()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertEqual(len(calls.read_text().splitlines()), calls_before + 1)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: steam add result=ok', log)

    def test_crash_offer_uses_existing_marker_guard_and_exact_payload(self):
        import base64
        from launcher import crash_offer, telemetry
        from launcher.platform import game_executable

        base = Path(self.tmp.name)
        game = base / 'game'
        logs = game / 'logs'
        logs.mkdir(parents=True)
        cache = game / 'build-cache'
        cache.mkdir()
        (cache / 'state.json').write_text('{"kit":"0.0.1","steps":{"compile":{}}}')
        game_executable(game).touch()
        settings = self.root / 'data' / 'launcher.json'
        settings.write_text(json.dumps({'game_dir': str(game)}))
        supporting = self.root / 'app' / '0.0.1' / 'launcher'
        supporting.mkdir(parents=True)
        shutil.copyfile(ROOT / 'launcher' / 'crash_offer.py', supporting / 'crash_offer.py')
        log = logs / 'nx2saria.log'
        log.write_text(''.join(f'log {n} '+ ('x' * 272) + '\n' for n in range(400)) +
                       str(base / 'private' / 'synthetic-path') + '\n', encoding='utf-8')
        marker = logs / crash_offer.OFFER
        payloads = []
        post_status = 201

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                payloads.append((self.path, self.rfile.read(int(self.headers['Content-Length']))))
                self.send_response(post_status)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f'http://127.0.0.1:{server.server_port}'

        def make_offer():
            marker.write_text(json.dumps({'kind': 'crash', 'message': 'Synthetic fatal error',
                                          'log': crash_offer.log_stamp(game), 'at': 10}))

        def start(send):
            env = dict(os.environ, NX2SARIA_TELEMETRY_URL=url, NX2SARIA_LOG_SHORT_PATHS='0',
                       HOME=str(base), USERPROFILE=str(base), NX2SARIA_ELECTRON_TEST_SEND_REPORTS=str(int(send)))
            worker = subprocess.Popen([sys.executable, '-m', 'launcher.worker', '--root', str(self.root)],
                                      cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True)
            self.addCleanup(self.stop_worker, worker)
            frames = queue.Queue()
            serial = 0

            def collect():
                for line in worker.stdout:
                    frames.put(json.loads(line))

            threading.Thread(target=collect, daemon=True).start()

            def request(method, **fields):
                nonlocal serial
                serial += 1
                worker.stdin.write(json.dumps({'id': serial, 'method': method, **fields}) + '\n')
                worker.stdin.flush()
                result = frames.get(timeout=10)
                self.assertEqual(result['id'], serial)
                self.assertIn('result', result)
                return result['result']

            request('hello', protocol=1)
            return worker, request

        def preview(request):
            offset = 0
            raw = bytearray()
            while True:
                frame = request('reports_crash_preview', offset=offset)
                chunk = base64.b64decode(frame['chunk'])
                self.assertTrue(chunk)
                raw.extend(chunk)
                offset += len(chunk)
                if offset >= frame['size']:
                    return bytes(raw)

        def await_send(request):
            until = time.monotonic() + 10
            while time.monotonic() < until:
                result = request('reports_crash_status')
                if result['status'] != 'sending':
                    return result
                time.sleep(0.05)
            self.fail('crash request did not finish')

        make_offer()
        worker, request = start(False)
        self.assertTrue(request('reports_home', after='')['question'])
        self.assertEqual(request('reports_crash_open')['status'], 'none')
        self.assertTrue(marker.exists())
        request('reports_answer', answer="don't send")
        offer = request('reports_crash_open')
        self.assertEqual(offer['status'], 'shown')
        self.assertFalse(offer['can_send'])
        self.assertEqual(request('reports_crash_answer', answer='decline')['status'], 'guarded')
        raw = preview(request)
        self.assertGreater(len(raw), 65536)
        prepared = json.loads(raw)
        self.assertEqual(prepared['kind'], 'crash')
        self.assertIn('synthetic-path', prepared['log_tail'])
        self.assertNotIn(str(base).casefold(), prepared['log_tail'].casefold())
        time.sleep(1.05)
        self.assertEqual(request('reports_crash_answer', answer='send')['status'], 'disabled')
        self.assertEqual(payloads, [])
        self.assertTrue(marker.exists())
        self.assertEqual(request('reports_crash_answer', answer='decline')['status'], 'declined')
        self.assertFalse(marker.exists())
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)

        make_offer()
        worker, request = start(True)
        request('reports_home', after='')
        self.assertTrue(request('reports_crash_open')['can_send'])
        self.assertEqual(preview(request), raw)
        time.sleep(1.05)
        self.assertEqual(request('reports_crash_answer', answer='send')['status'], 'sending')
        self.assertEqual(await_send(request)['status'], 'ok')
        self.assertEqual(payloads, [('/v1/feedback', raw)])
        self.assertFalse(marker.exists())
        self.assertIsNone(crash_offer.pending(game, {}, lambda _: None))

        make_offer()
        with log.open('a', encoding='utf-8') as out:
            out.write('a different log\n')
        self.assertEqual(request('reports_crash_open')['status'], 'none')
        self.assertFalse(marker.exists())
        post_status = 400
        make_offer()
        self.assertEqual(request('reports_crash_open')['status'], 'shown')
        time.sleep(1.05)
        self.assertEqual(request('reports_crash_answer', answer='send')['status'], 'sending')
        self.assertEqual(await_send(request)['status'], 'failed')
        self.assertEqual(len(payloads), 2)
        self.assertFalse(marker.exists())
        make_offer()
        self.assertEqual(request('reports_crash_open')['status'], 'none')
        self.assertFalse(marker.exists())

        self.assertFalse(request('reports_crash_preference', value=False)['crash_ask'])
        self.assertEqual(json.loads(settings.read_text())[crash_offer.SETTING], 'off')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertEqual(len(payloads), 2)
        self.assertIn('telemetry: crash log offers in this run of the launcher: ', self.launcher_log())

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux udmabuf settings')
    def test_udmabuf_requires_confirmation_and_refreshes_the_installed_offer(self):
        receipt = Path(self.tmp.name) / 'approval'
        script = ROOT / 'tests' / 'fixtures' / 'worker_udmabuf.py'
        env = {**os.environ, 'PYTHONPATH': str(ROOT)}
        process = subprocess.Popen([sys.executable, str(script), str(receipt), '--root', str(self.root)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, cwd=ROOT, env=env)
        self.addCleanup(self.stop_worker, process)

        def request(request_id, method, **fields):
            process.stdin.write(json.dumps({'id': request_id, 'method': method, **fields}) + '\n')
            process.stdin.flush()
            return json.loads(process.stdout.readline())

        self.assertEqual(request(1, 'hello', protocol=1)['result']['lock'], 'held')
        self.assertEqual(request(2, 'settings_info')['result']['udmabuf_action'], 'apply')
        self.assertEqual(request(3, 'settings_udmabuf', action='remove', confirmed=True)['result']['status'],
                         'unavailable')
        self.assertEqual(request(4, 'settings_udmabuf', action='apply', confirmed=False)['result']['status'],
                         'cancelled')
        marker = self.root / 'data' / 'job-running.json'
        marker.write_text('{}')
        self.assertEqual(request(5, 'settings_udmabuf', action='apply', confirmed=True)['result']['status'], 'busy')
        marker.unlink()
        self.assertFalse(receipt.exists())
        self.assertEqual(request(6, 'settings_udmabuf', action='apply', confirmed=True)['result']['status'], 'applied')
        self.assertEqual(request(7, 'settings_info')['result']['udmabuf_action'], 'remove')
        self.assertEqual(request(8, 'settings_udmabuf', action='remove', confirmed=True)['result']['status'],
                         'cancelled')
        self.assertEqual(request(9, 'settings_info')['result']['udmabuf_action'], 'remove')
        self.assertEqual(request(10, 'settings_udmabuf', action='remove', confirmed=True)['result']['status'],
                         'removed')
        self.assertEqual(request(11, 'settings_info')['result']['udmabuf_action'], 'apply')
        self.assertEqual(receipt.read_text().splitlines(), ['apply', 'remove', 'remove'])
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('udmabuf: offer refused; action=apply', log)
        self.assertIn('udmabuf: offer refused; PolicyKit dialog dismissed', log)
        self.assertIn('udmabuf: after apply: accessible=yes; size_limit_mb=1024', log)

    def test_discord_preference_preserves_the_game_ini_and_refuses_running_work(self):
        game = self.root / 'game'
        game.mkdir()
        settings = self.root / 'data' / 'launcher.json'
        settings.write_text(json.dumps({'game_dir': str(game), 'telemetry': 'off'}))
        before = settings.read_bytes()
        legacy = game / 'nx2navi.ini'
        current = game / 'nx2saria.ini'
        original = b'[game]\r\nother = 5\r\n[discord]\r\ndiscord_rpc = 0\r\ndiscord_app_id = synthetic\r\n'
        legacy.write_bytes(original)
        worker, _ = self.start_worker()

        def request(request_id, **fields):
            worker.stdin.write(json.dumps({'id': request_id, **fields}) + '\n')
            worker.stdin.flush()
            return json.loads(worker.stdout.readline())

        self.assertIs(request(2, method='settings_info')['result']['discord_status'], False)
        self.assertEqual(legacy.read_bytes(), original)
        self.assertFalse(current.exists())
        self.assertEqual(request(3, method='settings_discord', value='on')['error']['code'], 'invalid_preference')
        marker = settings.with_name('job-running.json')
        marker.write_text('{}')
        self.assertEqual(request(4, method='settings_discord', value=True)['error']['code'], 'settings_unavailable')
        self.assertEqual(legacy.read_bytes(), original)
        marker.unlink()
        self.assertEqual(request(5, method='settings_discord', value=True)['result'], {'enabled': True})
        self.assertEqual(current.read_bytes(), original.replace(b'discord_rpc = 0', b'discord_rpc = 1'))
        self.assertEqual(settings.read_bytes(), before)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: settings discord enabled=True result=saved', log)
        self.assertNotIn('discord_app_id', log)
        from types import SimpleNamespace
        from launcher import saves, worker as worker_module
        with patch.object(saves, 'game_running', return_value=True):
            self.assertEqual(worker_module.write_discord_setting(SimpleNamespace(settings={'game_dir': str(game)}), False),
                             (None, 'settings_unavailable'))
        self.assertEqual(current.read_bytes(), original.replace(b'discord_rpc = 0', b'discord_rpc = 1'))

    def test_installed_settings_write_only_allowed_fields_and_open_known_folders(self):
        from fixtures.worker_install_dump import write_dump
        from launcher.platform import game_executable

        base = Path(self.tmp.name)
        game, original, incoming, invalid = (base / name for name in ('game', 'old.nup', 'new.nup', 'wrong.nup'))
        (game / 'build-cache').mkdir(parents=True)
        (game / 'build-cache' / 'state.json').write_text('{"kit":"0.0.1","steps":{"compile":{}}}')
        game_executable(game).touch()
        write_dump(incoming)
        invalid.write_text('not a game dump')
        settings = self.root / 'data' / 'launcher.json'
        initial = {'game_dir': str(game), 'dump': str(original), 'auto_check': False, 'auto_install': False,
                   'keep_cache': True, 'channel': 'stable', 'telemetry': 'off', 'future_key': 'kept',
                   'github_token': 'scratch-feed-secret'}
        settings.write_text(json.dumps(initial))
        opened = base / 'opened'
        script = ("import runpy,sys\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import winsys\n"
                  "root,opened=map(Path,sys.argv[1:])\n"
                  "def remember(path):\n"
                  " with opened.open('a', encoding='utf-8') as f: print(path,file=f)\n"
                  "sys.argv=['launcher.worker','--root',str(root)]\n"
                  "with mock.patch.object(winsys,'open_path',remember):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        requests = [
            {'method': 'hello', 'protocol': 1},
            {'method': 'settings_info'},
            {'method': 'settings_preference', 'key': 'channel', 'value': 'preview'},
            {'method': 'settings_preference', 'key': 'auto_install', 'value': True},
            {'method': 'settings_preference', 'key': 'auto_check', 'value': True},
            {'method': 'settings_preference', 'key': 'keep_cache', 'value': False},
            {'method': 'settings_preference', 'key': 'warn_low_commit', 'value': False},
            {'method': 'settings_preference', 'key': 'keep_cache', 'value': 1},
            {'method': 'settings_preference', 'key': 'telemetry', 'value': 'on'},
            {'method': 'settings_dump', 'file': str(invalid)},
            {'method': 'settings_info'},
            {'method': 'settings_dump', 'file': str(incoming)},
            {'method': 'settings_open', 'target': 'game'},
            {'method': 'settings_open', 'target': 'logs'},
            {'method': 'settings_open', 'target': str(base)},
        ]
        result = subprocess.run([sys.executable, '-c', script, str(self.root), str(opened)], cwd=ROOT, text=True,
                                input=''.join(json.dumps({'id': i, **request}) + '\n'
                                              for i, request in enumerate(requests, 1)),
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        (hello, view, channel, auto_install, auto_check, keep_cache, warn, wrong_type, unrelated, wrong_dump,
         after_wrong, dump, game_folder, logs, wrong_folder) = map(json.loads, result.stdout.splitlines())
        self.assertIn('settings', hello['result']['capabilities'])
        self.assertIn(view['result'].pop('udmabuf_action'), (None, 'apply', 'remove') if os.name != 'nt' else (None,))
        self.assertEqual(view['result'], {key: initial[key] for key in (
            'game_dir', 'dump', 'channel', 'auto_check', 'auto_install', 'keep_cache')} |
            {'warn_low_commit': True if os.name == 'nt' else None, 'desktop_shortcut': None,
             'uninstall_available': False, 'discord_status': True, 'launcher_ui': None})
        self.assertEqual([frame['result']['key'] for frame in [channel, auto_install, auto_check, keep_cache]],
                         ['channel', 'auto_install', 'auto_check', 'keep_cache'])
        if os.name == 'nt':
            self.assertEqual(warn['result']['value'], False)
            initial['warn_low_commit'] = False
        else:
            self.assertEqual(warn['error']['code'], 'invalid_preference')
        self.assertEqual(wrong_type['error']['code'], 'invalid_preference')
        self.assertEqual(unrelated['error']['code'], 'invalid_preference')
        self.assertEqual(wrong_dump['result']['status'], 'invalid_dump')
        self.assertEqual(after_wrong['result']['dump'], str(original))
        self.assertEqual(dump['result']['file'], str(incoming))
        self.assertEqual([game_folder['result'], logs['result']], [{'status': 'ok'}, {'status': 'ok'}])
        self.assertEqual(wrong_folder['error']['code'], 'invalid_target')
        self.assertEqual([Path(entry).resolve() for entry in opened.read_text(encoding='utf-8').splitlines()],
                         [game.resolve(), (self.root / 'data' / 'logs').resolve()])
        self.assertEqual(json.loads(settings.read_text()), initial | {
            'channel': 'preview', 'auto_install': True, 'auto_check': True, 'keep_cache': False, 'dump': str(incoming)})
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: settings key=keep_cache result=saved', log)
        self.assertIn('worker: settings dump result=invalid_dump', log)
        self.assertIn('worker: settings open target=logs result=ok', log)
        self.assertNotIn('scratch-feed-secret', log)

    def test_first_run_destination_proposal_does_not_save_settings_or_create_a_folder(self):
        from launcher.paths import Layout

        selected = Path(self.tmp.name) / 'games'
        selected.mkdir()
        (selected / 'unrelated.txt').write_text('keep')
        long = selected / ('g' * 140) / 'NX2Saria'
        image = long / 'romfs' / 'romfs.bin'
        image.parent.mkdir(parents=True)
        image.write_text('complete stand-in image')
        frames = [
            {'id': 1, 'method': 'hello', 'protocol': 1},
            {'id': 2, 'method': 'install_destination'},
            {'id': 3, 'method': 'install_destination', 'folder': str(selected)},
            {'id': 4, 'method': 'install_destination', 'folder': 'relative'},
            {'id': 5, 'method': 'install_destination', 'folder': str(long)},
        ]
        result = subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(self.root)],
                                input=''.join(json.dumps(frame) + '\n' for frame in frames),
                                text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        _, default, proposed, invalid, existing = map(json.loads, result.stdout.splitlines())
        self.assertEqual(default['result']['folder'], str(Layout(root=self.root.resolve()).default_game_dir()))
        self.assertEqual(default['result']['source'], 'default')
        self.assertEqual(proposed['result']['folder'], str(selected / 'NX2Saria'))
        self.assertEqual(proposed['result']['source'], 'selected')
        self.assertGreaterEqual(proposed['result']['available_gb'], 0)
        self.assertEqual(proposed['result']['required_gb'], 34)
        self.assertFalse(proposed['result']['complete_image'])
        self.assertIs(type(proposed['result']['path_too_long']), bool)
        self.assertEqual(invalid, {'id': 4, 'error': {'code': 'invalid_destination'}})
        self.assertEqual({entry.name for entry in selected.iterdir()}, {'unrelated.txt', long.parent.name})
        self.assertEqual((selected / 'unrelated.txt').read_text(), 'keep')
        self.assertEqual(existing['result']['folder'], str(long))
        self.assertTrue(existing['result']['complete_image'])
        self.assertEqual(existing['result']['path_too_long'], os.name == 'nt')
        self.assertEqual(image.read_text(), 'complete stand-in image')
        self.assertEqual((self.root / 'data' / 'launcher.json').read_text(), '{}')
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: install destination default', log)
        self.assertIn('worker: install destination selected', log)
        self.assertIn('worker: install destination rejected', log)

    def test_first_run_dump_proposal_checks_the_title_and_preserves_settings(self):
        from fixtures.worker_install_dump import write_dump

        root = Path(self.tmp.name)
        valid = root / 'synthetic-game.nup'
        wrong = root / 'different-title.nup'
        write_dump(valid)
        write_dump(wrong, title=1)
        frames = [
            {'id': 1, 'method': 'hello', 'protocol': 1},
            {'id': 2, 'method': 'install_dump'},
            {'id': 3, 'method': 'install_dump', 'file': str(valid)},
            {'id': 4, 'method': 'install_dump', 'file': str(wrong)},
        ]
        result = subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(self.root)],
                                input=''.join(json.dumps(frame) + '\n' for frame in frames),
                                text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        _, empty, selected, rejected = map(json.loads, result.stdout.splitlines())
        self.assertEqual(empty, {'id': 2, 'result': {'file': None, 'source': 'unset'}})
        self.assertEqual(selected, {'id': 3, 'result': {'file': str(valid), 'source': 'selected'}})
        self.assertEqual(rejected, {'id': 4, 'error': {'code': 'invalid_dump'}})
        self.assertEqual((self.root / 'data' / 'launcher.json').read_text(), '{}')
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: install dump selected', log)
        self.assertIn('worker: install dump rejected', log)
        self.assertNotIn(valid.name, log)
        self.assertNotIn(wrong.name, log)

    def test_first_run_finds_newest_dump_and_keeps_a_manual_selection(self):
        from fixtures.worker_install_dump import write_dump

        base = Path(self.tmp.name)
        downloads = base / 'Downloads'
        downloads.mkdir()
        old = downloads / 'older.nup'
        newest = downloads / 'newest.nup'
        write_dump(old)
        write_dump(newest)
        os.utime(old, (100, 100))
        os.utime(newest, (200, 200))
        release = base / 'allow-scan'
        script = ("import contextlib,runpy,sys,time\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import gamefiles\n"
                  "downloads,release=map(Path,sys.argv[2:])\n"
                  "def directories(extra):\n"
                  " until=time.monotonic()+10\n"
                  " while not release.exists() and time.monotonic()<until: time.sleep(0.025)\n"
                  " return [downloads]\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "drives=(mock.patch('launcher.platform.linux.mounted_drives',return_value=[]) "
                  "if sys.platform.startswith('linux') else contextlib.nullcontext())\n"
                  "with mock.patch.object(gamefiles,'candidate_dirs',directories), drives:\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")

        def search(pick):
            release.unlink(missing_ok=True)
            worker = subprocess.Popen([sys.executable, '-c', script, str(self.root), str(downloads), str(release)],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      text=True, cwd=ROOT)
            self.addCleanup(self.stop_worker, worker)
            frames = queue.Queue()
            def collect():
                for line in worker.stdout:
                    frames.put(json.loads(line))
                frames.put(None)

            threading.Thread(target=collect, daemon=True).start()

            def request(request_id, method, **fields):
                worker.stdin.write(json.dumps({'id': request_id, 'method': method, **fields}) + '\n')
                worker.stdin.flush()
                response = frames.get(timeout=10)
                if response is None:
                    self.fail(worker.stderr.read())
                self.assertEqual(response['id'], request_id)
                return response['result']

            self.assertEqual(request(1, 'hello', protocol=1)['lock'], 'held')
            self.assertEqual(request(2, 'search_install_dump')['status'], 'searching')
            self.assertEqual(request(3, 'inspect')['status'], 'not_configured')
            if pick:
                self.assertEqual(request(4, 'install_dump', file=str(pick))['file'], str(pick))
            release.touch()
            for i in range(5, 205):
                result = request(i, 'search_install_dump')
                if result['status'] != 'searching':
                    break
                time.sleep(0.025)
            self.assertEqual(result, {'status': 'complete', 'file': str(pick or newest)})
            worker.stdin.close()
            self.assertEqual(worker.wait(timeout=15), 0)

        search(None)
        search(old)
        self.assertEqual((self.root / 'data' / 'launcher.json').read_text(), '{}')
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: install dump_search result=found count=2', log)
        self.assertIn('worker: install dump_search result=kept count=2', log)
        self.assertNotIn(newest.name, log)
        self.assertNotIn(old.name, log)

    def ready_game(self):
        from launcher.platform import game_executable

        game = self.root / 'game'
        (game / 'build-cache').mkdir(parents=True)
        game_executable(game).write_text('synthetic executable marker')
        (game / 'build-cache' / 'state.json').write_text('{"kit":"0.0.1","steps":{"compile":{}}}')
        (self.root / 'data' / 'launcher.json').write_text(
            json.dumps({'game_dir': str(game), 'telemetry': 'off', 'auto_check': False}))
        return game

    def exchange(self, requests, script=None, env=None, installed_version=None):
        frames = [{'method': 'hello', 'protocol': 1}, *requests]
        command = ([sys.executable, '-c', script, str(self.root)] if script else
                   [sys.executable, '-m', 'launcher.worker', '--root', str(self.root)])
        if installed_version:
            command += ['--app-version', installed_version]
        result = subprocess.run(command, input=''.join(json.dumps({'id': i, **frame}) + '\n'
                                                       for i, frame in enumerate(frames)),
                                text=True, capture_output=True, cwd=ROOT, timeout=30,
                                env={**os.environ, **(env or {})})
        self.assertEqual(result.returncode, 0, result.stderr)
        return [json.loads(line) for line in result.stdout.splitlines()][1:]

    def launcher_log(self):
        return (self.root / 'data' / 'logs' / 'launcher.log').read_text(encoding='utf-8')

    def test_inspection_carries_the_write_watch_warning_only_when_there_is_one(self):
        from types import SimpleNamespace
        from launcher import worker

        for verdict in ('on', None):
            status = {'verdict': verdict, 'release': '6.8', 'error': 0} if verdict else None
            self.assertIsNone(worker.write_watch_view(SimpleNamespace(write_watch=status)))
        if not sys.platform.startswith('linux'):
            return
        self.ready_game()
        inspection, = self.exchange([{'method': 'inspect'}], env={'NX2SARIA_TEST_NO_UFFD': '6.1'})
        notice = inspection['result']['write_watch']
        self.assertEqual((notice['verdict'], notice['release'], notice['required']), ('old', '6.1', '6.7'))
        self.assertTrue(notice['reason'])
        self.assertIn('write watch: old (kernel 6.1;', self.launcher_log())

    def test_start_removes_old_runtimes_only_when_nothing_can_need_them(self):
        def leftovers():
            for name in ('python.old-12', 'python.failed'):
                (self.root / name / 'bin').mkdir(parents=True, exist_ok=True)
                (self.root / name / 'bin' / 'python3').write_text('old runtime')

        leftovers()
        self.exchange([])
        self.assertTrue((self.root / 'python.failed').is_dir())
        self.assertIn('worker: old runtimes found=2 removed=0 kept=2 reason=no_current_runtime', self.launcher_log())
        (self.root / 'python').mkdir()
        marker = self.root / 'data' / 'job-running.json'
        marker.write_text('{}')
        self.exchange([])
        self.assertTrue((self.root / 'python.old-12').is_dir())
        self.assertIn('worker: old runtimes found=2 removed=0 kept=2 reason=build_marker', self.launcher_log())
        marker.unlink()
        self.exchange([])
        self.assertEqual(sorted(path.name for path in self.root.glob('python*')), ['python'])
        self.assertIn('worker: old runtimes found=2 removed=2 kept=0', self.launcher_log())
        self.exchange([])
        self.assertIn('worker: old runtimes found=0 removed=0 kept=0', self.launcher_log())

    def test_launcher_ui_is_offered_with_a_shell_and_saved_for_the_next_start(self):
        from launcher import activation
        from launcher.paths import Layout

        self.ready_game()
        app = self.root / 'app' / '0.0.1'
        (app / 'tools').mkdir(parents=True)
        (app / 'tools' / 'make_game.py').touch()
        (app / 'VERSION').write_text('0.0.1')
        (app / 'electron').mkdir()
        (app / 'electron' / 'shell-accepts.txt').write_text('1\n')
        layout = Layout(root=self.root, app=app)

        def installed(*requests):
            return self.exchange(list(requests), installed_version='0.0.1')

        view, refused = installed({'method': 'settings_info'}, {'method': 'launcher_ui', 'value': 'tk'})
        self.assertIsNone(view['result']['launcher_ui'])
        self.assertEqual(refused['error']['code'], 'settings_unavailable')
        self.assertFalse(activation.ui_file(layout).exists())

        sid = 'ab' * 8
        shell = self.root / 'shell' / sid
        shell.mkdir(parents=True)
        (shell / 'interface.txt').write_text('1\n')
        activation.write_pointer(activation.shell_current_file(layout), sid)
        activation.record_shell_start(layout, sid, True)
        view, ask, bad, saved, after = installed(
            {'method': 'settings_info'}, {'method': 'launcher_ui', 'value': 'ask'},
            {'method': 'launcher_ui', 'value': 1}, {'method': 'launcher_ui', 'value': 'tk'},
            {'method': 'settings_info'})
        self.assertEqual(view['result']['launcher_ui'], 'tk')
        self.assertEqual(ask['error']['code'], 'invalid_preference')
        self.assertEqual(bad['error']['code'], 'invalid_preference')
        self.assertEqual(saved['result'], {'value': 'tk'})
        self.assertEqual(after['result']['launcher_ui'], 'tk')
        self.assertEqual(activation.read_ui(layout), 'tk')
        back, again = installed({'method': 'launcher_ui', 'value': 'auto'}, {'method': 'settings_info'})
        self.assertEqual(back['result'], {'value': 'auto'})
        self.assertEqual(again['result']['launcher_ui'], 'auto')
        self.assertIsNone(activation.read_journal(layout))
        log = self.launcher_log()
        self.assertIn('worker: settings launcher ui=tk result=saved', log)
        self.assertIn('activation: launcher-ui.json written ui=auto', log)

    def test_start_keeps_the_old_runtime_a_pending_update_trial_names(self):
        from launcher import activation
        from launcher.paths import Layout

        (self.root / 'python').mkdir(exist_ok=True)
        for name in ('python.old-3', 'python.failed'):
            (self.root / name / 'bin').mkdir(parents=True, exist_ok=True)
        layout = Layout(root=self.root, app=self.root / 'app' / '0.0.1')
        activation.write_journal(layout, activation.Journal(
            state='applied', from_app='0.0.1', to_app='0.0.2', from_shell='', to_shell='0123456789abcdef',
            python='python.old-3', nonce='0' * 32, from_ui='tk'))
        self.exchange([])
        self.assertEqual(sorted(path.name for path in self.root.glob('python*')), ['python', 'python.old-3'])
        self.assertIn('worker: old runtime python.old-3 kept for the pending update trial', self.launcher_log())
        (self.root / 'python.failed').mkdir()
        (self.root / 'data' / 'update-trial.txt').write_text('state=applying\n')
        self.exchange([])
        self.assertTrue((self.root / 'python.failed').is_dir())
        self.assertIn('reason=trial_unreadable', self.launcher_log())

    def test_rolled_back_notice_is_offered_until_the_window_reports_it_shown(self):
        self.ready_game()
        app = self.root / 'app' / '0.0.1'
        (app / 'tools').mkdir(parents=True)
        (app / 'tools' / 'make_game.py').touch()
        (app / 'VERSION').write_text('0.0.1')
        settings = self.root / 'data' / 'launcher.json'
        values = json.loads(settings.read_text())
        preferences = self.root / 'data' / 'electron-preferences.json'
        preferences.write_text('{"locale":"ru"}')

        def installed(*requests):
            return self.exchange(list(requests), installed_version='0.0.1')

        settings.write_text(json.dumps({**values, 'rolled_back': '0.0.0'}))
        inspection, refused = installed({'method': 'inspect'}, {'method': 'rolled_back_seen'})
        self.assertNotIn('rolled_back', inspection['result'])
        self.assertEqual(refused['error']['code'], 'notice_unavailable')

        settings.write_text(json.dumps({**values, 'rolled_back': '0.0.2'}))
        development, = self.exchange([{'method': 'inspect'}])
        self.assertNotIn('rolled_back', development['result'])
        unshown, = installed({'method': 'inspect'})
        self.assertEqual(unshown['result']['rolled_back'], {'version': '0.0.2', 'current': '0.0.1'})
        before = settings.read_bytes()
        shown, saved, again = installed({'method': 'inspect'}, {'method': 'rolled_back_seen'}, {'method': 'inspect'})
        self.assertEqual(saved['result'], {'status': 'saved'})
        self.assertEqual(again['result']['rolled_back'], shown['result']['rolled_back'])
        self.assertEqual(settings.read_bytes(), before)
        self.assertEqual(json.loads(preferences.read_text()), {'locale': 'ru', 'rolled_back_noticed': '0.0.2'})
        self.assertIn('worker: rolled back notice shown from=0.0.2 to=0.0.1', self.launcher_log())
        later, = installed({'method': 'inspect'})
        self.assertNotIn('rolled_back', later['result'])

    def test_dump_search_looks_in_the_folder_from_the_command_line(self):
        from fixtures.worker_install_dump import write_dump

        folder = Path(self.tmp.name) / 'setup folder'
        folder.mkdir()
        dump = folder / 'from-setup.nup'
        write_dump(dump)
        script = ("import contextlib,runpy,sys\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import gamefiles\n"
                  "def directories(extra):\n"
                  " return [Path(d) for d in extra if Path(d).name=='setup folder']\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "drives=(mock.patch('launcher.platform.linux.mounted_drives',return_value=[]) "
                  "if sys.platform.startswith('linux') else contextlib.nullcontext())\n"
                  "with mock.patch.object(gamefiles,'candidate_dirs',directories), drives:\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")

        def search(value):
            worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
            self.addCleanup(self.stop_worker, worker)

            def request(request_id, method, **fields):
                worker.stdin.write(json.dumps({'id': request_id, 'method': method, **fields}) + '\n')
                worker.stdin.flush()
                return json.loads(worker.stdout.readline())['result']

            request(1, 'hello', protocol=1)
            for i in range(2, 202):
                result = request(i, 'search_install_dump', **{'from': value})
                if result['status'] != 'searching':
                    break
                time.sleep(0.025)
            worker.stdin.close()
            self.assertEqual(worker.wait(timeout=15), 0)
            return result

        self.assertEqual(search(str(folder)), {'status': 'complete', 'file': str(dump)})
        self.assertIn('dump_search result=found count=1', self.launcher_log())
        self.assertRegex(self.launcher_log(), r'dump_search result=found .* from=used')
        for refused in ('setup folder', str(dump)):
            self.assertEqual(search(refused), {'status': 'complete', 'file': None})
        self.assertEqual(self.launcher_log().count('from=invalid'), 2)
        self.assertNotIn(dump.name, self.launcher_log())

    def test_installed_desktop_shortcut_follows_the_stub_and_keeps_the_choice_on_failure(self):
        self.ready_game()
        settings = self.root / 'data' / 'launcher.json'
        before = settings.read_bytes()
        change = {'method': 'settings_preference', 'key': 'desktop_shortcut', 'value': False}
        if os.name != 'nt':
            info, refused = self.exchange([{'method': 'settings_info'}, change])
            self.assertIsNone(info['result']['desktop_shortcut'])
            self.assertEqual(refused['error']['code'], 'invalid_preference')
            self.assertEqual(settings.read_bytes(), before)

        receipt = Path(self.tmp.name) / 'shortcut-calls'
        script = ("import runpy,sys\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import winsys\n"
                  f"receipt=Path({str(receipt)!r})\n"
                  "def desktop(layout,enabled):\n"
                  " with receipt.open('a') as log: log.write('on\\n' if enabled else 'off\\n')\n"
                  " return not enabled\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'desktop_shortcut_available',lambda layout: True), "
                  "mock.patch.object(winsys,'desktop_shortcut',desktop):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        info, removed, failed, after = self.exchange(
            [{'method': 'settings_info'}, change, {**change, 'value': True}, {'method': 'settings_info'}], script=script)
        self.assertIs(info['result']['desktop_shortcut'], True)
        self.assertEqual(removed['result'], {'key': 'desktop_shortcut', 'value': False})
        self.assertEqual(failed['error']['code'], 'shortcut_failed')
        self.assertIs(after['result']['desktop_shortcut'], False)
        self.assertIs(json.loads(settings.read_text())['desktop_shortcut'], False)
        self.assertEqual(receipt.read_text(), 'off\non\n')
        log = self.launcher_log()
        self.assertIn('worker: desktop shortcut enabled=False result=updated', log)
        self.assertIn('worker: desktop shortcut enabled=True result=failed', log)

    def test_first_run_starts_install_job_only_after_confirmed_proposals(self):
        from fixtures.worker_install_dump import write_dump

        root = Path(self.tmp.name)
        dump = root / 'setup-source.nup'
        write_dump(dump)
        folder = root / 'target'
        folder.mkdir()
        occupied = root / 'NX2navi'
        (occupied / 'build-cache').mkdir(parents=True)
        (occupied / 'build-cache' / 'state.json').write_text('{"kit":"0.0.1","steps":{"compile":{}}}')
        from launcher.platform import game_executable
        game_executable(occupied).write_text('stand-in that cannot be run')
        enough_space = root / 'enough-space'
        settings = self.root / 'data' / 'launcher.json'
        settings.write_text('{"desktop_shortcut": false, "telemetry": "off"}')
        script = ("import runpy,sys\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import jobs,paths,winsys\n"
                  "enough_space=Path(sys.argv[2])\n"
                  "def build(job):\n"
                  " job.begin('check')\n"
                  " Path(job.game_dir,'fake-install-done').write_text(Path(job.dump).name)\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(jobs.InstallJob,'run',build), "
                  "mock.patch.object(paths,'free_gb',side_effect=lambda _: 100 if enough_space.exists() else 1), "
                  "mock.patch.object(winsys,'keep_awake'):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root), str(enough_space)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        frames = queue.Queue()

        def collect():
            for line in worker.stdout:
                frames.put(json.loads(line))

        threading.Thread(target=collect, daemon=True).start()

        def request(**message):
            worker.stdin.write(json.dumps(message) + '\n')
            worker.stdin.flush()
            response = frames.get(timeout=10)
            self.assertEqual(response['id'], message['id'])
            return response

        self.assertEqual(request(id=1, method='hello', protocol=1)['result']['lock'], 'held')
        self.assertEqual(request(id=2, method='install')['result']['status'], 'choose_source')
        self.assertEqual(json.loads(settings.read_text()), {'desktop_shortcut': False, 'telemetry': 'off'})
        self.assertEqual(request(id=3, method='install_destination', folder=str(folder))['result']['folder'],
                         str(folder))
        self.assertEqual(request(id=4, method='install_dump', file=str(dump))['result']['file'], str(dump))
        self.assertEqual(request(id=5, method='install')['result']['status'], 'need_space')
        self.assertEqual(json.loads(settings.read_text()), {'desktop_shortcut': False, 'telemetry': 'off'})
        self.assertEqual(list(folder.iterdir()), [])
        enough_space.touch()
        self.assertEqual(request(id=6, method='install_destination', folder=str(occupied))['result']['folder'],
                         str(occupied))
        self.assertEqual(request(id=7, method='install')['result']['status'], 'already_installed')
        self.assertEqual(game_executable(occupied).read_text(), 'stand-in that cannot be run')
        self.assertEqual(request(id=8, method='install_destination', folder=str(folder))['result']['folder'],
                         str(folder))
        self.assertEqual(request(id=9, method='install')['result']['status'], 'building')
        started = frames.get(timeout=10)
        self.assertEqual(started['event'], 'job_started')
        event = frames.get(timeout=10)
        while event['event'] == 'job_progress':
            event = frames.get(timeout=10)
        self.assertEqual((event['event'], event['result'], event['outcome']), ('job_ended', 'ok', 'complete'))
        self.assertEqual(event['session'], started['session'])
        self.assertEqual((folder / 'fake-install-done').read_text(), dump.name)
        self.assertFalse((self.root / 'data' / 'job-running.json').exists())
        self.assertEqual(json.loads(settings.read_text()), {
            'desktop_shortcut': False, 'telemetry': 'off', 'game_dir': str(folder), 'dump': str(dump)})
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: install started', log)
        self.assertIn('job install: ok', log)
        self.assertNotIn('worker: spawn started', log)

    def test_manual_rebuild_protects_the_current_game_and_never_starts_play(self):
        from launcher.platform import game_executable

        folder = Path(self.tmp.name) / 'game'
        cache = folder / 'build-cache'
        (cache / 'obj').mkdir(parents=True)
        (cache / 'obj' / 'stand-in').touch()
        (cache / 'state.json').write_text('{"kit":"0.0.1","steps":{"compile":{}}}')
        executable = game_executable(folder)
        executable.write_text('last finished version')
        settings = self.root / 'data' / 'launcher.json'
        settings.write_text(json.dumps({'game_dir': str(folder), 'dump': 'retained-source', 'keep_cache': False}))
        marker = self.root / 'data' / 'job-running.json'
        marker.write_text('existing marker')
        script = ("import runpy,sys\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import jobs,winsys\n"
                  "def rebuild(job):\n"
                  " assert job.dump=='retained-source'\n"
                  " job.begin('compile_changed')\n"
                  " Path(job.game_dir,'build-finished').touch()\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(jobs.RebuildJob,'run',rebuild), mock.patch.object(winsys,'keep_awake'):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        frames = queue.Queue()

        def collect():
            for line in worker.stdout:
                frames.put(json.loads(line))

        threading.Thread(target=collect, daemon=True).start()

        def request(request_id, method, **fields):
            worker.stdin.write(json.dumps({'id': request_id, 'method': method, **fields}) + '\n')
            worker.stdin.flush()
            response = frames.get(timeout=10)
            self.assertEqual(response['id'], request_id)
            return response['result']

        self.assertEqual(request(1, 'hello', protocol=1)['lock'], 'held')
        self.assertEqual(request(2, 'rebuild')['status'], 'unavailable')
        self.assertEqual(marker.read_text(), 'existing marker')
        marker.unlink()
        self.assertEqual(request(3, 'rebuild')['status'], 'building')
        self.assertEqual(frames.get(timeout=10)['event'], 'job_started')
        event = frames.get(timeout=10)
        while event['event'] == 'job_progress':
            event = frames.get(timeout=10)
        self.assertEqual((event['event'], event['outcome']), ('job_ended', 'complete'))
        self.assertFalse(marker.exists())
        self.assertTrue((folder / 'build-finished').is_file())
        self.assertFalse((cache / 'obj').exists())
        self.assertEqual(executable.read_text(), 'last finished version')
        self.assertEqual(request(4, 'inspect')['status'], 'ready')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: rebuild started', log)
        self.assertNotIn('worker: spawn started', log)

    def test_job_frames_carry_steps_eta_and_a_clean_log_tail_and_the_report_is_served_after_a_failure(self):
        from launcher.platform import game_executable

        folder = Path(self.tmp.name) / 'game'
        cache = folder / 'build-cache'
        cache.mkdir(parents=True)
        (cache / 'state.json').write_text('{"kit":"0.0.1","steps":{"compile":{}}}')
        game_executable(folder).write_text('last finished version')
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(folder)}))
        home = str(Path.home())
        from launcher.context import shorten_always
        private = shorten_always(str(Path.home() / 'private'))
        private_file = shorten_always(str(Path.home() / 'private' / 'file.c'))
        script = ("import runpy,sys,time\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import build,jobs,winsys\n"
                  "def rebuild(job):\n"
                  " release=Path(job.game_dir).parent / 'release'\n"
                  " job.begin('tools_update'); job.finish('tools_update','Ready')\n"
                  " job.begin('lift'); job.progress('lift',0.5,'5 of 10 functions')\n"
                  " for n in range(10): job.log(f'line {n}')\n"
                  " job.log('   '); job.log('@@ internal marker')\n"
                  " job.log('path '+str(Path.home()/'private'/'file.c')+'\\x1b[31m red\\x07')\n"
                  " job.log('x'*500)\n"
                  " end=time.monotonic()+30\n"
                  " while not release.exists() and not job.cancelled() and time.monotonic()<end: time.sleep(0.05)\n"
                  " raise build.BuildError('stand-in stopped in '+str(Path.home()/'private'))\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with (mock.patch.object(jobs.RebuildJob,'run',rebuild), "
                  "mock.patch.object(jobs.Job,'eta',lambda self: 90.0), mock.patch.object(winsys,'keep_awake')):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        frames = queue.Queue()
        threading.Thread(target=lambda: [frames.put(json.loads(line)) for line in worker.stdout], daemon=True).start()

        def request(request_id, method, **fields):
            worker.stdin.write(json.dumps({'id': request_id, 'method': method, **fields}) + '\n')
            worker.stdin.flush()
            while True:
                response = frames.get(timeout=10)
                if response.get('id') == request_id:
                    return response

        hello = request(1, 'hello', protocol=1)
        self.assertIn('job_report', hello['result']['capabilities'])
        self.assertEqual(request(2, 'job_report')['error']['code'], 'no_job_report')
        self.assertEqual(request(3, 'rebuild')['result']['status'], 'building')
        frame = frames.get(timeout=10)
        self.assertEqual(frame['event'], 'job_started')
        frame = frames.get(timeout=10)
        while not (frame['event'] == 'job_progress' and any(line.startswith('xxx') for line in frame.get('lines', []))):
            self.assertEqual(frame['event'], 'job_progress')
            frame = frames.get(timeout=10)
        self.assertLess(len(json.dumps(frame)), 65536)
        self.assertEqual(frame['step'], 'lift')
        self.assertEqual(frame['kind'], 'rebuild')
        self.assertEqual(frame['title'], 'Rebuilding')
        self.assertTrue(0 < frame['fraction'] < 1)
        self.assertEqual(frame['eta'], 90)
        self.assertEqual(frame['steps'][0], {'id': 'tools_update', 'title': 'Update Build Tools', 'state': 'done',
                                             'fraction': 1.0})
        self.assertEqual(frame['steps'][1], {'id': 'lift', 'title': 'Translate the Code', 'state': 'running',
                                             'fraction': 0.5, 'detail': '5 of 10 functions'})
        self.assertEqual({step['state'] for step in frame['steps'][2:]}, {'waiting'})
        self.assertLessEqual(len(frame['steps']), 24)
        self.assertEqual(len(frame['lines']), 6)
        self.assertEqual(frame['lines'][-1], 'x' * 200)
        self.assertEqual(frame['lines'][:4], ['line 6', 'line 7', 'line 8', 'line 9'])
        self.assertTrue(any(line.startswith('path ' + private_file) and line.endswith('red') for line in frame['lines']))
        for line in frame['lines']:
            self.assertLessEqual(len(line), 200)
            self.assertTrue(line.strip() and not line.startswith('@@'))
            self.assertTrue(all(ch.isprintable() for ch in line))
            self.assertNotIn(home, line)
        (Path(self.tmp.name) / 'release').touch()
        event = frames.get(timeout=10)
        while event['event'] == 'job_progress':
            event = frames.get(timeout=10)
        self.assertEqual((event['event'], event['result'], event['outcome']), ('job_ended', 'failed', 'failed'))
        view = event['view']
        self.assertEqual([step['state'] for step in view['steps'][:2]], ['done', 'failed'])
        self.assertEqual(view['step'], 'lift')
        self.assertEqual(view['error'], 'stand-in stopped in ' + private)
        report = request(4, 'job_report')['result']['text']
        self.assertTrue(report.startswith('NX2Saria '))
        lines = report.split('\n')
        self.assertIn('Job: rebuild, step: Translate the Code', lines)
        self.assertIn('Error: stand-in stopped in ' + private, lines)
        self.assertIn('Last lines:', lines)
        self.assertNotIn(home, report)
        self.assertLessEqual(len(report), 16000)
        self.assertTrue(all(len(line) <= 400 for line in lines))
        self.assertEqual(request(5, 'job_report')['result']['text'], report)
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertRegex(log, r'worker: job report ready chars=\d+ lines=\d+ step=lift')
        self.assertIn('worker: job report unavailable', log)
        self.assertEqual(len(re.findall('worker: job report served', log)), 2)

    def test_job_report_text_is_the_one_the_tk_window_copies_and_is_bounded_for_the_worker(self):
        from types import SimpleNamespace
        from launcher import jobs, worker_job_view

        ctx = SimpleNamespace(log=lambda line: None, version='1.2.3', layout=SimpleNamespace(dev=False))
        job = jobs.Job(ctx, ['check', 'exefs'])
        job.begin('check')
        job.error = 'boom'
        job.log('first line')
        job.log('second line')
        self.assertEqual(jobs.report_text(job, '1.2.3', 'release', 'linux'),
                         'NX2Saria 1.2.3 (release), linux\nJob: job, step: Inspect Your Game\nError: boom\n\n'
                         'Last lines:\nfirst line\nsecond line')
        self.assertEqual(jobs.report_text(job, '1.2.3', 'release', 'linux', shorten_text=str.upper),
                         'NX2SARIA 1.2.3 (RELEASE), LINUX\nJOB: JOB, STEP: INSPECT YOUR GAME\nERROR: BOOM\n\n'
                         'LAST LINES:\nFIRST LINE\nSECOND LINE')
        job.error = 'e' * 5000
        for n in range(80):
            job.log(f'{n:03d} ' + 'y' * 900)
        text = worker_job_view.report(ctx, job)
        self.assertLessEqual(len(text), 16000)
        self.assertTrue(all(len(line) <= 400 for line in text.split('\n')))
        self.assertTrue(text.startswith('NX2Saria 1.2.3 (release), '))
        view = worker_job_view.job_view(job)
        self.assertEqual(len(view['lines']), 6)
        self.assertEqual(len(view['error']), 200)
        self.assertIsNone(view['eta'])
        self.assertEqual([step['id'] for step in view['steps']], ['check', 'exefs'])
        self.assertIn('Job: job, step: none\n', jobs.report_text(jobs.Job(ctx, []), '1.2.3', 'release', 'linux'))
        self.assertIsNone(worker_job_view.guarded(ctx, 'view', lambda: 1 / 0))

    def test_build_supervisor_requires_acknowledgement_and_keeps_output_without_control(self):
        scratch = Path(self.tmp.name)
        child_started = scratch / 'builder-started'
        child_release = scratch / 'builder-release'
        child = ("import pathlib,sys,time\n"
                 "started,release=map(pathlib.Path,sys.argv[1:])\n"
                 "started.touch()\n"
                 "print('synthetic output',flush=True)\n"
                 "until=time.monotonic()+10\n"
                 "while not release.exists() and time.monotonic()<until: time.sleep(.02)\n"
                 "sys.exit(0 if release.exists() else 2)\n")

        def supervise(run_dir):
            run_dir.mkdir()
            supervisor = subprocess.Popen(
                [sys.executable, '-m', 'launcher.build_supervisor', '--install-root', str(self.root),
                 '--run-dir', str(run_dir), '--', sys.executable, '-c', child, str(child_started), str(child_release)],
                cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                start_new_session=sys.platform.startswith('linux'))
            self.addCleanup(self.stop_worker, supervisor)
            ready = queue.Queue()
            threading.Thread(target=lambda: ready.put(supervisor.stdout.readline()), daemon=True).start()
            greeting = ready.get(timeout=10)
            self.assertTrue(greeting, supervisor.stderr.read() if not greeting else None)
            identity = json.loads(greeting)
            self.assertEqual(identity['pid'], supervisor.pid)
            self.assertIn(identity['kind'], ('linux_group', 'windows_job', 'windows_pid'))
            return supervisor

        abandoned = scratch / '78a4f94fdd6d427381b4d5347e625ce0'
        supervisor = supervise(abandoned)
        supervisor.stdin.close()
        self.assertEqual(supervisor.wait(timeout=10), 0)
        self.assertFalse(child_started.exists())
        self.assertFalse((abandoned / 'result.json').exists())

        allowed = scratch / '53e981a6529b41c7b8482685990e477e'
        supervisor = supervise(allowed)
        supervisor.stdin.write('start\n')
        supervisor.stdin.flush()
        supervisor.stdin.close()
        deadline = time.monotonic() + 10
        while not child_started.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(child_started.is_file())
        self.assertIsNone(supervisor.poll())
        child_release.touch()
        self.assertEqual(supervisor.wait(timeout=15), 0)
        self.assertEqual((allowed / 'output.log').read_text().strip(), 'synthetic output')
        self.assertEqual(json.loads((allowed / 'result.json').read_text())['code'], 0)

        child_started.unlink()
        child_release.unlink()
        stopped = scratch / 'aefc9690f3ef4ab890540155d48654ff'
        supervisor = supervise(stopped)
        supervisor.stdin.write('start\n')
        supervisor.stdin.flush()
        supervisor.stdin.close()
        deadline = time.monotonic() + 10
        while not child_started.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(child_started.is_file())
        (stopped / 'cancel').touch()
        self.assertEqual(supervisor.wait(timeout=15), 0)
        self.assertNotEqual(json.loads((stopped / 'result.json').read_text())['code'], 0)


    @unittest.skipUnless(os.name == 'nt', 'Windows job objects')
    def test_supervisor_can_build_when_windows_job_assignment_is_refused(self):
        from uuid import uuid4

        run_dir = Path(self.tmp.name) / uuid4().hex
        run_dir.mkdir()
        script = ("import runpy,sys\n"
                  "from unittest import mock\n"
                  "from launcher.platform import windows\n"
                  "kernel=windows.build_group_kernel()\n"
                  "kernel.AssignProcessToJobObject=lambda *args: False\n"
                  "with mock.patch.object(windows,'build_group_kernel',return_value=kernel):\n"
                  " runpy.run_module('launcher.build_supervisor',run_name='__main__')\n")
        result = subprocess.run([sys.executable, '-c', script, '--install-root', str(self.root),
                                 '--run-dir', str(run_dir), '--', sys.executable, '-c', "print('stand-in built')"],
                                input='start\n', cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['kind'], 'windows_pid')
        self.assertEqual((run_dir / 'output.log').read_text().strip(), 'stand-in built')
        self.assertEqual(json.loads((run_dir / 'result.json').read_text())['code'], 0)

    @unittest.skipUnless(sys.platform.startswith('linux') and hasattr(os, 'pidfd_open'), 'Linux process descriptors')
    def test_recovery_stops_a_descendant_after_the_supervisor_dies(self):
        from launcher.platform import linux
        from uuid import uuid4

        data = self.root / 'data'
        token = uuid4().hex
        run_dir = data / 'build-supervisor' / token
        run_dir.mkdir(parents=True)
        began = run_dir / 'began'
        builder = ("import os,pathlib,signal,sys,time\n"
                   "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                   "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))\n"
                   "time.sleep(14)\n")
        supervisor = subprocess.Popen(
            [sys.executable, '-m', 'launcher.build_supervisor', '--install-root', str(self.root),
             '--run-dir', str(run_dir), '--', sys.executable, '-c', builder, str(began)],
            cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True)
        self.addCleanup(self.stop_worker, supervisor)
        ready = queue.Queue()
        threading.Thread(target=lambda: ready.put(supervisor.stdout.readline()), daemon=True).start()
        identity = {**json.loads(ready.get(timeout=10)), 'version': 1, 'token': token}
        marker = data / 'job-running.json'
        marker.write_text(json.dumps({'build': identity, 'kind': 'install', 'task': 'stand-in install'}))
        supervisor.stdin.write('start\n')
        supervisor.stdin.close()
        deadline = time.monotonic() + 5
        pid = None
        while time.monotonic() < deadline:
            try:
                pid = int(began.read_text())
                break
            except (FileNotFoundError, ValueError):
                time.sleep(.02)
        self.assertIsNotNone(pid)
        member = linux.process_identity(pid)
        self.assertEqual(member['session'], supervisor.pid)
        self.addCleanup(linux.signal_verified_member, member, 9)
        supervisor.kill()
        supervisor.wait(timeout=5)
        self.assertNotEqual(linux.process_identity(pid)['state'], 'Z')
        worker, _ = self.start_worker()
        worker.stdin.write('{"id":2,"method":"recover_build","action":"stop"}\n')
        worker.stdin.flush()
        events = queue.Queue()

        def collect():
            for line in worker.stdout:
                events.put(json.loads(line))

        threading.Thread(target=collect, daemon=True).start()
        self.assertEqual(events.get(timeout=5)['result']['status'], 'stopping')
        observed_at = time.monotonic()
        self.assertTrue(marker.is_file())
        event = events.get(timeout=10)
        self.assertEqual(event['inspection']['recovery']['state'], 'interrupted')
        self.assertGreaterEqual(time.monotonic() - observed_at, 4.5)
        self.assertFalse(marker.exists())
        try:
            current = linux.process_identity(pid)
        except (FileNotFoundError, ProcessLookupError):
            current = None
        self.assertTrue(current is None or current['start'] != member['start'] or current['state'] == 'Z')

    def test_worker_publishes_build_identity_before_start_and_build_survives_worker_death(self):
        from launcher import jobs
        from launcher.platform import game_executable
        from types import SimpleNamespace

        base = Path(self.tmp.name)
        game = base / 'game'
        cache = game / 'build-cache'
        cache.mkdir(parents=True)
        (cache / 'state.json').write_text('{"kit":"0.0.1","steps":{"compile":{}}}')
        game_executable(game).write_text('the last finished build')
        data = self.root / 'data'
        marker = data / 'job-running.json'
        (data / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        started, release = base / 'build-saw-marker.json', base / 'end-build'
        builder = ("import pathlib,sys,time\n"
                   "marker,started,release=map(pathlib.Path,sys.argv[1:])\n"
                   "started.write_text(marker.read_text())\n"
                   "until=time.monotonic()+15\n"
                   "while not release.exists() and time.monotonic()<until: time.sleep(.02)\n"
                   "sys.exit(0 if release.exists() else 2)\n")
        worker_code = ("import runpy,sys\n"
                       "from unittest import mock\n"
                       "from launcher import build,jobs,winsys\n"
                       "root=sys.argv[1]\n"
                       "command=[sys.executable,'-c',*sys.argv[2:]]\n"
                       "sys.argv=['launcher.worker','--root',root]\n"
                       "with (mock.patch.object(jobs.RebuildJob,'run',lambda job: job.make_game([], {})), "
                       "mock.patch.object(build,'command',return_value=command), "
                       "mock.patch.object(winsys,'keep_awake')):\n"
                       " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', worker_code, str(self.root), builder,
                                   str(marker), str(started), str(release)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        self.addCleanup(release.touch)
        frames = queue.Queue()

        def collect():
            for line in worker.stdout:
                frames.put(json.loads(line))

        threading.Thread(target=collect, daemon=True).start()
        worker.stdin.write('{"id":1,"method":"hello","protocol":1}\n')
        worker.stdin.flush()
        self.assertEqual(frames.get(timeout=10)['result']['lock'], 'held')
        worker.stdin.write('{"id":2,"method":"rebuild"}\n')
        worker.stdin.flush()
        self.assertEqual(frames.get(timeout=10)['result']['status'], 'building')
        self.assertEqual(frames.get(timeout=10)['event'], 'job_started')
        deadline = time.monotonic() + 10
        captured = None
        while time.monotonic() < deadline:
            try:
                captured = json.loads(started.read_text())
                break
            except (FileNotFoundError, ValueError):
                time.sleep(.02)
        self.assertIsNotNone(captured)
        identity = captured['build']
        self.assertIn(identity['kind'], ('linux_group', 'windows_job', 'windows_pid'))
        self.assertNotEqual(identity['pid'], worker.pid)
        self.assertEqual(captured['kind'], 'rebuild')
        self.assertIsNone(worker.poll())
        worker.kill()
        worker.wait(timeout=10)
        result = data / 'build-supervisor' / identity['token'] / 'result.json'
        self.assertFalse(result.exists())
        reopened, hello = self.start_worker()
        self.assertEqual(hello['result']['lock'], 'held')
        reopened.stdin.write('{"id":5,"method":"inspect"}\n')
        reopened.stdin.flush()
        inspection = json.loads(reopened.stdout.readline())['result']
        self.assertEqual(inspection['recovery']['state'], 'alive')
        self.assertTrue(inspection['job_marker_present'])
        reopened.stdin.write('{"id":2,"method":"play"}\n')
        reopened.stdin.flush()
        self.assertEqual(json.loads(reopened.stdout.readline())['error']['code'], 'job_running')
        reopened.stdin.write('{"id":8,"method":"recover_build","action":"wait"}\n')
        reopened.stdin.flush()
        self.assertEqual(json.loads(reopened.stdout.readline())['result']['status'], 'waiting')
        self.assertEqual(json.loads(marker.read_text())['build'], identity)
        release.touch()
        frames = queue.Queue()
        threading.Thread(target=lambda: frames.put(reopened.stdout.readline()), daemon=True).start()
        event = json.loads(frames.get(timeout=10))
        self.assertEqual((event['event'], event['inspection']['recovery']['state']), ('recovery_changed', 'interrupted'))
        self.assertFalse(event['inspection']['job_marker_present'])
        self.assertFalse(marker.exists())
        self.assertEqual(json.loads(result.read_text())['code'], 0)
        reopened.stdin.close()
        self.assertEqual(reopened.wait(timeout=10), 0)
        marker.write_text(json.dumps(captured))
        self.assertIn('worker: build supervisor ready', (data / 'logs' / 'launcher.log').read_text())
        recovered = jobs.interrupted(SimpleNamespace(layout=SimpleNamespace(data=data)))
        self.assertEqual(recovered['task'], 'the rebuild of the game')
        self.assertEqual(recovered['game_dir'], str(game))
        self.assertFalse(marker.exists())

        marker.write_text(json.dumps(captured))
        recovered_worker, _ = self.start_worker()
        recovered_worker.stdin.write('{"id":5,"method":"inspect"}\n')
        recovered_worker.stdin.flush()
        inspection = json.loads(recovered_worker.stdout.readline())['result']
        self.assertEqual(inspection['recovery']['state'], 'interrupted')
        self.assertEqual(inspection['recovery']['kind'], 'rebuild')
        self.assertFalse(inspection['job_marker_present'])
        recovered_worker.stdin.close()
        self.assertEqual(recovered_worker.wait(timeout=10), 0)


        identity = {**identity, 'pid': os.getpid(), 'start': 1}
        if sys.platform.startswith('linux'):
            identity.update(session=os.getpid(), group=os.getpid())
        else:
            identity['kind'] = 'windows_pid'
        marker.write_text(json.dumps({**captured, 'build': identity}))
        reused, _ = self.start_worker()
        reused.stdin.write('{"id":6,"method":"inspect"}\n')
        reused.stdin.flush()
        inspection = json.loads(reused.stdout.readline())['result']
        self.assertEqual(inspection['recovery']['reason'], 'pid_reused')
        self.assertFalse(marker.exists())
        invalid = b'{broken marker'
        marker.write_bytes(invalid)
        reused.stdin.write('{"id":7,"method":"inspect"}\n')
        reused.stdin.flush()
        inspection = json.loads(reused.stdout.readline())['result']
        self.assertEqual(inspection['recovery']['state'], 'unverified')
        self.assertTrue(inspection['job_marker_present'])
        self.assertEqual(marker.read_bytes(), invalid)
        reused.stdin.close()
        self.assertEqual(reused.wait(timeout=10), 0)


    def test_stop_recovery_ends_a_verified_previous_build(self):
        from launcher.platform import game_executable
        from uuid import uuid4

        data = self.root / 'data'
        folder = Path(self.tmp.name) / 'game'
        (folder / 'build-cache').mkdir(parents=True)
        (folder / 'build-cache' / 'state.json').write_text('{"kit":"0.0.1","steps":{"compile":{}}}')
        game_executable(folder).write_text('last finished build')
        (data / 'launcher.json').write_text(json.dumps({'game_dir': str(folder)}))
        token = uuid4().hex
        run_dir = data / 'build-supervisor' / token
        run_dir.mkdir(parents=True)
        began = run_dir / 'began'
        builder = 'import pathlib,sys,time; pathlib.Path(sys.argv[1]).touch(); time.sleep(12)'
        supervisor = subprocess.Popen(
            [sys.executable, '-m', 'launcher.build_supervisor', '--install-root', str(self.root),
             '--run-dir', str(run_dir), '--', sys.executable, '-c', builder, str(began)],
            cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=sys.platform.startswith('linux'))
        self.addCleanup(self.stop_worker, supervisor)
        identities = queue.Queue()
        threading.Thread(target=lambda: identities.put(supervisor.stdout.readline()), daemon=True).start()
        identity = {**json.loads(identities.get(timeout=10)), 'version': 1, 'token': token}
        marker = data / 'job-running.json'
        marker.write_text(json.dumps({'build': identity, 'kind': 'rebuild', 'task': 'synthetic previous rebuild',
                                      'game_dir': str(folder)}))
        supervisor.stdin.write('start\n')
        supervisor.stdin.close()
        deadline = time.monotonic() + 5
        while not began.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(began.exists())
        self.assertIsNone(supervisor.poll())
        worker, _ = self.start_worker()
        worker.stdin.write('{"id":6,"method":"recover_build","action":"stop"}\n')
        worker.stdin.flush()
        frames = queue.Queue()

        def collect():
            for line in worker.stdout:
                frames.put(json.loads(line))

        threading.Thread(target=collect, daemon=True).start()
        response = frames.get(timeout=5)
        self.assertEqual(response['result']['status'], 'stopping')
        event = frames.get(timeout=5)
        self.assertEqual(event['event'], 'recovery_changed')
        self.assertEqual(event['inspection']['recovery']['state'], 'interrupted')
        self.assertFalse(marker.exists())
        status = supervisor.wait(timeout=2)
        if identity['kind'] == 'windows_job':
            self.assertNotEqual(status, 0)
        else:
            self.assertNotEqual(json.loads((run_dir / 'result.json').read_text())['code'], 0)
        self.assertEqual(game_executable(folder).read_text(), 'last finished build')

    def test_unverified_build_recovery_requires_same_marker_or_a_new_boot(self):
        data = self.root / 'data'
        marker = data / 'job-running.json'
        original = b'broken original'
        changed = b'broken replacement'
        marker.write_bytes(original)
        worker, _ = self.start_worker()

        def request(target, request_id, method, **fields):
            target.stdin.write(json.dumps({'id': request_id, 'method': method, **fields}) + '\n')
            target.stdin.flush()
            return json.loads(target.stdout.readline())

        state = request(worker, 2, 'inspect')['result']
        self.assertEqual(state['recovery']['state'], 'unverified')
        self.assertIn('error', request(worker, 3, 'recover_build', action='stop'))
        marker.write_bytes(changed)
        self.assertIn('error', request(worker, 4, 'recover_build', action='confirm'))
        self.assertEqual(marker.read_bytes(), changed)
        state = request(worker, 5, 'inspect')['result']
        self.assertEqual(state['recovery']['state'], 'unverified')
        recovery = request(worker, 6, 'recover_build', action='confirm')['result']
        self.assertEqual(recovery['inspection']['recovery']['reason'], 'player_confirmed')
        self.assertFalse(marker.exists())
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=10), 0)

        marker.write_bytes(original)
        script = ("import runpy,sys\n"
                  "from unittest import mock\n"
                  "from launcher import build_recovery\n"
                  "root,boot=sys.argv[1:]\n"
                  "sys.argv=['launcher.worker','--root',root]\n"
                  "with mock.patch.object(build_recovery,'boot_identity',return_value=boot):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")

        def after_boot(boot):
            response = subprocess.run([sys.executable, '-c', script, str(self.root), boot],
                                      input='{"id":1,"method":"hello","protocol":1}\n{"id":2,"method":"inspect"}\n',
                                      capture_output=True, text=True, cwd=ROOT, timeout=15)
            self.assertEqual(response.returncode, 0, response.stderr)
            return json.loads(response.stdout.splitlines()[-1])['result']

        self.assertEqual(after_boot('test:before')['recovery']['state'], 'unverified')
        self.assertEqual(after_boot('test:before')['recovery']['state'], 'unverified')
        marker.write_bytes(changed)
        self.assertEqual(after_boot('test:after')['recovery']['state'], 'unverified')
        self.assertEqual(marker.read_bytes(), changed)
        self.assertEqual(after_boot('test:later')['recovery']['reason'], 'boot_changed')
        self.assertFalse(marker.exists())
        log = (data / 'logs' / 'launcher.log').read_text()
        self.assertIn('reason=player_confirmed', log)
        self.assertIn('reason=boot_changed', log)
        self.assertNotIn('test:later', log)

    def test_play_emits_confirmed_start_and_end_without_another_request(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(0.5)'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        worker.stdin.write(json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['id'], 1)
        worker.stdin.write(json.dumps({'id': 2, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'started')
        started = json.loads(worker.stdout.readline())
        ended = json.loads(worker.stdout.readline())
        self.assertEqual((started['event'], ended['event']), ('game_started', 'game_ended'))
        self.assertEqual((started['sequence'], ended['sequence']), (1, 2))
        self.assertEqual(started['session'], ended['session'])
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)

    def test_native_game_restart_retains_the_play_session_and_lock(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        exe = game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')
        if sys.platform == 'win32':
            fixture = os.environ.get('NX2_TEST_RESTART_GAME')
            if not fixture:
                self.skipTest('needs the synthetic Windows restart executable')
            shutil.copyfile(fixture, exe)
        elif sys.platform.startswith('linux'):
            cc = shutil.which('cc')
            if not cc:
                self.skipTest('needs a compiler for the stand-in process')
            subprocess.run([cc, str(ROOT / 'tests' / 'fixtures' / 'worker_restart_game.c'), '-o', str(exe)],
                           check=True, timeout=15)
        else:
            self.skipTest('Linux or Windows native restart')
        (self.root / 'data' / 'launcher.json').write_text(
            json.dumps({'game_dir': str(game), 'warn_low_commit': False}))
        worker, hello = self.start_worker()
        self.assertEqual(hello['result']['lock'], 'held')
        release = game / 'exit-restarted'
        self.addCleanup(release.touch)
        frames = queue.Queue()

        def collect():
            for line in worker.stdout:
                frames.put(json.loads(line))

        threading.Thread(target=collect, daemon=True).start()
        worker.stdin.write('{"id":2,"method":"play"}\n')
        worker.stdin.flush()
        self.assertEqual(frames.get(timeout=10)['result']['status'], 'started')
        started = frames.get(timeout=10)
        self.assertEqual(started['event'], 'game_started')
        log_file = self.root / 'data' / 'logs' / 'launcher.log'
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if (game / 'restarted').is_file() and 'worker: game restart observed' in log_file.read_text():
                break
            time.sleep(0.05)
        self.assertTrue((game / 'restarted').is_file(), 'the stand-in did not start its second copy')
        self.assertEqual(log_file.read_text().count('worker: game restart observed'), 1)
        competitor = self.run_worker({'id': 3, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(competitor.stdout)['error']['code'], 'busy')
        worker.stdin.write('{"id":4,"method":"inspect"}\n')
        worker.stdin.flush()
        self.assertEqual(frames.get(timeout=10)['id'], 4)
        release.touch()
        ended = frames.get(timeout=10)
        self.assertEqual(ended['event'], 'game_ended')
        self.assertEqual(ended['sequence'], started['sequence'] + 1)
        self.assertEqual(ended['session'], started['session'])
        self.assertEqual(ended['code'], 7)
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertIn('the game ended with code 7 after restarting itself', log_file.read_text())

    def test_play_refuses_external_game(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(0.5)'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=True), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        worker.stdin.write(json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['id'], 1)
        worker.stdin.write(json.dumps({'id': 2, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'external_game')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertNotIn('worker: spawn started', (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_second_play_is_refused_while_game_is_running(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(2)'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        worker.stdin.write(json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['id'], 1)
        worker.stdin.write(json.dumps({'id': 2, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'started')
        started = json.loads(worker.stdout.readline())
        self.assertEqual(started['event'], 'game_started')
        worker.stdin.write(json.dumps({'id': 3, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['result']['status'], 'own_game')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_ended')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertEqual(log.count('worker: spawn started'), 1)

    def test_session_summary_is_preserved_without_network(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        hits = []
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                hits.append(self.path)
                self.send_response(200)
                self.end_headers()
            do_GET = do_POST
            def log_message(self, *args):
                pass
        server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = dict(os.environ, NX2SARIA_TELEMETRY_URL=f'http://127.0.0.1:{server.server_port}')
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import pathlib,sys; p=pathlib.Path(sys.argv[1])/\"logs\"; p.mkdir(exist_ok=True); (p/\"session-summary.json\").write_text(\"synthetic-summary\")',str(exe.parent)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT, env=env)
        self.addCleanup(self.stop_worker, worker)
        worker.stdin.write(json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['id'], 1)
        worker.stdin.write(json.dumps({'id': 2, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'started')
        started = json.loads(worker.stdout.readline())
        ended = json.loads(worker.stdout.readline())
        self.assertEqual((started['event'], ended['event']), ('game_started', 'game_ended'))
        self.assertEqual((started['sequence'], ended['sequence']), (1, 2))
        self.assertEqual(started['session'], ended['session'])
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertEqual((game / 'logs' / 'session-summary.json').read_text(), 'synthetic-summary')
        self.assertEqual(hits, [])

    def test_game_session_does_not_modify_waiting_update(self):
        staged = self.root / 'app' / '999.0.0'
        (staged / 'launcher').mkdir(parents=True)
        (staged / 'launcher' / 'start.pyw').write_text('synthetic')
        (staged / 'VERSION').write_text('999.0.0')
        (staged / 'staged.json').write_text(json.dumps({'version': '999.0.0', 'runtime': ''}))
        before = {str(p.relative_to(staged)): p.read_bytes() for p in staged.rglob('*') if p.is_file()}
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(0.5)'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        worker.stdin.write(json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['id'], 1)
        worker.stdin.write(json.dumps({'id': 2, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'started')
        started = json.loads(worker.stdout.readline())
        ended = json.loads(worker.stdout.readline())
        self.assertEqual((started['event'], ended['event']), ('game_started', 'game_ended'))
        self.assertTrue(ended['update_waiting'])
        self.assertEqual({str(p.relative_to(staged)): p.read_bytes() for p in staged.rglob('*') if p.is_file()}, before)
        self.assertEqual((started['sequence'], ended['sequence']), (1, 2))
        self.assertEqual(started['session'], ended['session'])
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)

    def test_memory_decline_does_not_start_game(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(0.5)'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=commit.MemoryRequest(35000,24000,False,8192,False)):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        worker.stdin.write(json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['id'], 1)
        worker.stdin.write(json.dumps({'id': 2, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'memory')
        self.assertEqual(response['result']['memory'], {'remaining': 35000, 'need': 24000, 'unbounded': False,
                                                       'ram': 8192, 'commit': False})
        attempt = response['result']['attempt']
        worker.stdin.write(json.dumps({'id': 3, 'method': 'memory_response', 'attempt': attempt, 'accept': False}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['result']['status'], 'declined')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertIn('play memory: player cancelled', (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_memory_accept_starts_and_follows_game(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(0.5)'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=commit.MemoryRequest(100,None,True)):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        worker.stdin.write(json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['id'], 1)
        worker.stdin.write(json.dumps({'id': 2, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'memory')
        self.assertEqual(response['result']['memory'], {'remaining': 100, 'need': None, 'unbounded': True})
        attempt = response['result']['attempt']
        worker.stdin.write(json.dumps({'id': 3, 'method': 'memory_response', 'attempt': attempt, 'accept': True}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['result']['status'], 'started')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_started')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_ended')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertIn('play memory: player chose to play anyway',
                      (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_memory_dialog_failure_continues_play(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(0.5)'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=commit.MemoryRequest(100,None,True)):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        worker.stdin.write(json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['id'], 1)
        worker.stdin.write(json.dumps({'id': 2, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'memory')
        self.assertEqual(response['result']['memory'], {'remaining': 100, 'need': None, 'unbounded': True})
        attempt = response['result']['attempt']
        worker.stdin.write(json.dumps({'id': 3, 'method': 'memory_response', 'attempt': attempt, 'dialog_error': True}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['result']['status'], 'started')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_started')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_ended')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertIn('play memory: warning dialog unavailable',
                      (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_old_memory_answer_is_rejected_without_starting(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(0.5)'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=commit.MemoryRequest(100,None,True)):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        worker.stdin.write(json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['id'], 1)
        worker.stdin.write(json.dumps({'id': 2, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'memory')
        self.assertEqual(response['result']['memory'], {'remaining': 100, 'need': None, 'unbounded': True})
        attempt = response['result']['attempt']
        worker.stdin.write(json.dumps({'id': 3, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        newer = json.loads(worker.stdout.readline())
        self.assertNotEqual(newer['result']['attempt'], attempt)
        worker.stdin.write(json.dumps({'id': 4, 'method': 'memory_response', 'attempt': attempt, 'accept': True}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['error']['code'], 'stale_or_invalid_decision')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertNotIn('play: ', (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_memory_accept_refuses_if_external_game_started(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(0.5)'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',side_effect=[False,True]), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=commit.MemoryRequest(100,None,True)):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        worker.stdin.write(json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['id'], 1)
        worker.stdin.write(json.dumps({'id': 2, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'memory')
        self.assertEqual(response['result']['memory'], {'remaining': 100, 'need': None, 'unbounded': True})
        attempt = response['result']['attempt']
        worker.stdin.write(json.dumps({'id': 3, 'method': 'memory_response', 'attempt': attempt, 'accept': True}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['result']['status'], 'external_game')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertIn('play: not started: the game is already running', (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_eof_keeps_worker_and_lock_until_synthetic_game_ends(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(2)'], "
                  "stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            self.assertIn('result', json.loads(worker.stdout.readline()))
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_started')
        worker.stdin.close()
        self.assertIsNone(worker.poll())
        busy = self.run_worker({'id': 3, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(busy.stdout)['error']['code'], 'busy')
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: eof game running', log)
        self.assertIn('worker: game ended', log)
        successor = self.run_worker({'id': 4, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(successor.stdout)['result']['lock'], 'held')

    def assert_game_finished(self, marker):
        deadline = time.monotonic() + 10
        observed = None
        while time.monotonic() < deadline:
            try:
                observed = marker.read_text()
            except FileNotFoundError:
                pass
            if observed == 'done':
                return
            time.sleep(0.05)
        self.assertEqual(observed, 'done')

    def test_killed_worker_does_not_kill_synthetic_game(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "marker=sys.argv[2]\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import pathlib,sys,time; time.sleep(1); pathlib.Path(sys.argv[1]).write_text(\"done\")',marker], "
                  "stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root), str(Path(self.tmp.name) / 'game-finished')], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            self.assertIn('result', json.loads(worker.stdout.readline()))
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_started')
        worker.kill()
        worker.wait(timeout=15)
        marker = Path(self.tmp.name) / 'game-finished'
        self.assert_game_finished(marker)
        successor = self.run_worker({'id': 4, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(successor.stdout)['result']['lock'], 'held')

    @unittest.skipIf(sys.platform == 'win32', 'synthetic executable uses a Unix script')
    def test_native_spawn_survives_killed_worker(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        exe = game / 'ocarina'
        exe.write_text('#!/usr/bin/env python3\nimport pathlib,time\ntime.sleep(1)\npathlib.Path(\"game-finished\").write_text(\"done\")\n')
        exe.chmod(0o755)
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            self.assertIn('result', json.loads(worker.stdout.readline()))
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_started')
        worker.kill()
        worker.wait(timeout=15)
        marker = game / 'game-finished'
        self.assert_game_finished(marker)
        successor = self.run_worker({'id': 4, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(successor.stdout)['result']['lock'], 'held')

    @unittest.skipUnless(sys.platform == 'win32' and os.environ.get('NX2_TEST_FAKE_GAME'), 'needs synthetic Windows executable')
    def test_windows_native_spawn_survives_killed_worker(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        shutil.copyfile(os.environ['NX2_TEST_FAKE_GAME'], game / 'ocarina.exe')
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            self.assertIn('result', json.loads(worker.stdout.readline()))
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_started')
        worker.kill()
        worker.wait(timeout=15)
        marker = game / 'game-finished'
        self.assert_game_finished(marker)
        successor = self.run_worker({'id': 4, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(successor.stdout)['result']['lock'], 'held')

    @unittest.skipUnless(sys.platform == 'win32' and os.environ.get('NX2_TEST_FAKE_GAME'), 'needs synthetic Windows executable')
    def test_windows_native_game_finishes_after_all_pipes_close(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        shutil.copyfile(os.environ['NX2_TEST_FAKE_GAME'], game / 'ocarina.exe')
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            self.assertIn('result', json.loads(worker.stdout.readline()))
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_started')
        worker.stdout.close()
        worker.stderr.close()
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertEqual((game / 'game-finished').read_text(), 'done')
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: eof game running', log)
        self.assertIn('worker: game ended', log)

    def test_broken_output_keeps_worker_and_lock_until_game_ends(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(2)'], "
                  "stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            self.assertIn('result', json.loads(worker.stdout.readline()))
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_started')
        worker.stdout.close()
        worker.stdin.write(json.dumps({'id': 5, 'method': 'inspect'}) + '\n')
        worker.stdin.flush()
        self.assertIsNone(worker.poll())
        busy = self.run_worker({'id': 3, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(busy.stdout)['error']['code'], 'busy')
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: game ended', log)
        self.assertIn('worker: game ended', log)
        successor = self.run_worker({'id': 4, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(successor.stdout)['result']['lock'], 'held')

    def test_output_broken_before_end_exits_after_game(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(2)'], "
                  "stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            self.assertIn('result', json.loads(worker.stdout.readline()))
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_started')
        worker.stdout.close()
        self.assertIsNone(worker.poll())
        busy = self.run_worker({'id': 3, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(busy.stdout)['error']['code'], 'busy')
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: game ended', log)
        self.assertIn('worker: game ended', log)
        successor = self.run_worker({'id': 4, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(successor.stdout)['result']['lock'], 'held')

    def test_invalid_frame_keeps_worker_and_lock_until_game_ends(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,subprocess,sys\n"
                  "from unittest import mock\n"
                  "from launcher import winsys,saves,mods,build,commit\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(winsys,'start_game',side_effect=lambda exe: "
                  "subprocess.Popen([sys.executable,'-c','import time; time.sleep(2)'], "
                  "stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=False), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            self.assertIn('result', json.loads(worker.stdout.readline()))
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_started')
        worker.stdin.write('invalid json\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['error']['code'], 'invalid_request')
        worker.stdin.close()
        self.assertIsNone(worker.poll())
        busy = self.run_worker({'id': 3, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(busy.stdout)['error']['code'], 'busy')
        self.assertEqual(worker.wait(timeout=15), 1)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('worker: invalid request', log)
        self.assertIn('worker: game ended', log)
        successor = self.run_worker({'id': 4, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(successor.stdout)['result']['lock'], 'held')

    def test_mod_rebuild_success_resumes_play_after_finished(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,sys\n"
                  "from pathlib import Path\n"
                  "from types import SimpleNamespace\n"
                  "from unittest import mock\n"
                  "from launcher import jobs,mods,build,saves,commit,play,game_session,winsys\n"
                  "class Fake(jobs.Job):\n"
                  " claims=('game',); kind='rebuild'\n"
                  " def __init__(self,ctx,game): super().__init__(ctx,[]); self.game_dir=game; self.after='play'\n"
                  " def run(self): pass\n"
                  "run=SimpleNamespace(running=lambda:False,code=lambda:0,kind='',restarted=False,game_dir=Path(sys.argv[1]).parent/'game')\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(jobs,'ModsRebuildJob',Fake), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=True), "
                  "mock.patch.object(mods,'code_waiting',return_value=['Example']), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None), "
                  "mock.patch.object(play,'start',return_value=(run,None)), "
                  "mock.patch.object(game_session,'finish_game',return_value=game_session.GameEnd('','','',False)), "
                  "mock.patch.object(winsys,'keep_awake'):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'building')
        frames = [json.loads(worker.stdout.readline()) for _ in range(4)]
        self.assertEqual([frame['event'] for frame in frames],
                         ['job_started', 'job_ended', 'game_started', 'game_ended'])
        self.assertEqual(frames[1]['outcome'], 'resume')
        self.assertFalse((self.root / 'data' / 'job-running.json').exists())
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)

    def test_mod_rebuild_requests_memory_decision_before_play(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,sys\n"
                  "from types import SimpleNamespace\n"
                  "from unittest import mock\n"
                  "from launcher import jobs,mods,build,saves,commit,play,game_session,winsys\n"
                  "class Fake(jobs.Job):\n"
                  " claims=('game',); kind='rebuild'\n"
                  " def __init__(self,ctx,game): super().__init__(ctx,[]); self.game_dir=game; self.after='play'\n"
                  " def run(self): pass\n"
                  "run=SimpleNamespace(running=lambda:False,code=lambda:0,kind='',restarted=False)\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(jobs,'ModsRebuildJob',Fake), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=True), "
                  "mock.patch.object(mods,'code_waiting',return_value=['Example']), "
                  "mock.patch.object(commit,'play_memory_request',return_value=commit.MemoryRequest(100,200,False)), "
                  "mock.patch.object(play,'start',return_value=(run,None)), "
                  "mock.patch.object(game_session,'finish_game',return_value=game_session.GameEnd('','','',False)), "
                  "mock.patch.object(winsys,'keep_awake'):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'building')
        frames = [json.loads(worker.stdout.readline()) for _ in range(3)]
        self.assertEqual([frame['event'] for frame in frames], ['job_started', 'job_ended', 'memory_required'])
        attempt = frames[2]['decision']['attempt']
        worker.stdin.write(json.dumps({'id': 3, 'method': 'memory_response', 'attempt': attempt, 'accept': False}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['result']['status'], 'declined')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertNotIn('worker: spawn started', (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_failed_mod_rebuild_allows_next_play_without_rebuild(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,sys\n"
                  "from pathlib import Path\n"
                  "from types import SimpleNamespace\n"
                  "from unittest import mock\n"
                  "from launcher import jobs,mods,build,saves,commit,play,game_session,winsys\n"
                  "class Fake(jobs.Job):\n"
                  " claims=('game',); kind='rebuild'\n"
                  " def __init__(self,ctx,game): super().__init__(ctx,[]); self.game_dir=game; self.after='play'\n"
                  " def run(self): raise OSError(\"synthetic failure\")\n"
                  "run=SimpleNamespace(running=lambda:False,code=lambda:0,kind='',restarted=False,game_dir=Path(sys.argv[1]).parent/'game')\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(jobs,'ModsRebuildJob',Fake), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=True), "
                  "mock.patch.object(mods,'code_waiting',return_value=['Example']), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None), "
                  "mock.patch.object(play,'start',return_value=(run,None)), "
                  "mock.patch.object(game_session,'finish_game',return_value=game_session.GameEnd('','','',False)), "
                  "mock.patch.object(winsys,'keep_awake'):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'building')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'job_started')
        ended = json.loads(worker.stdout.readline())
        self.assertEqual((ended['result'], ended['outcome']), ('failed', 'failed'))
        self.assertFalse((self.root / 'data' / 'job-running.json').exists())
        worker.stdin.write(json.dumps({'id': 3, 'method': 'play'}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['result']['status'], 'started')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_started')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'game_ended')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertIn('whose build did not finish', log)

    def test_mod_job_does_not_start_game_after_output_disconnect(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,sys,time\n"
                  "from types import SimpleNamespace\n"
                  "from unittest import mock\n"
                  "from launcher import jobs,mods,build,saves,commit,play,game_session,winsys\n"
                  "class Fake(jobs.Job):\n"
                  " claims=('game',); kind='rebuild'\n"
                  " def __init__(self,ctx,game): super().__init__(ctx,[]); self.game_dir=game; self.after='play'\n"
                  " def run(self): time.sleep(.4)\n"
                  "run=SimpleNamespace(running=lambda:False,code=lambda:0,kind='',restarted=False)\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(jobs,'ModsRebuildJob',Fake), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=True), "
                  "mock.patch.object(mods,'code_waiting',return_value=['Example']), "
                  "mock.patch.object(commit,'play_memory_request',return_value=None), "
                  "mock.patch.object(play,'start',side_effect=lambda ctx,*a: ((ctx.layout.data/'unexpected-start').touch(),(run,None))[1]), "
                  "mock.patch.object(game_session,'finish_game',return_value=game_session.GameEnd('','','',False)), "
                  "mock.patch.object(winsys,'keep_awake'):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'building')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'job_started')
        worker.stdout.close()
        self.assertEqual(worker.wait(timeout=10), 0)
        self.assertFalse((self.root / 'data' / 'unexpected-start').exists())
        self.assertFalse((self.root / 'data' / 'job-running.json').exists())

    def test_mod_rebuild_cancel_waits_for_cleanup(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,sys,time\n"
                  "from unittest import mock\n"
                  "from launcher import jobs,net,mods,build,saves\n"
                  "class Fake(jobs.Job):\n"
                  " claims=('game',); kind='rebuild'\n"
                  " def __init__(self,ctx,game): super().__init__(ctx,[]); self.game_dir=game; self.after='play'\n"
                  " def run(self):\n"
                  "  while not self.cancelled(): time.sleep(.02)\n"
                  "  raise net.Cancelled()\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(jobs,'ModsRebuildJob',Fake), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=True), "
                  "mock.patch.object(mods,'code_waiting',return_value=['Example']):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'building')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'job_started')
        worker.stdin.write(json.dumps({'id': 3, 'method': 'cancel_job'}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['result']['status'], 'cancelling')
        ended = json.loads(worker.stdout.readline())
        self.assertEqual((ended['event'], ended['result']), ('job_ended', 'cancelled'))
        self.assertFalse((self.root / 'data' / 'job-running.json').exists())
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)

    def test_killed_mod_job_leaves_recoverable_marker(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,sys,time\n"
                  "from unittest import mock\n"
                  "from launcher import jobs,net,mods,build,saves\n"
                  "class Fake(jobs.Job):\n"
                  " claims=('game',); kind='rebuild'\n"
                  " def __init__(self,ctx,game): super().__init__(ctx,[]); self.game_dir=game; self.after='play'\n"
                  " def run(self):\n"
                  "  while not self.cancelled(): time.sleep(.02)\n"
                  "  raise net.Cancelled()\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(jobs,'ModsRebuildJob',Fake), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=True), "
                  "mock.patch.object(mods,'code_waiting',return_value=['Example']):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'building')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'job_started')
        marker = self.root / 'data' / 'job-running.json'
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(marker.exists())
        worker.kill()
        worker.wait(timeout=15)
        self.assertTrue(marker.exists())
        successor, hello = self.start_worker()
        self.assertEqual(hello['result']['lock'], 'held')
        successor.stdin.write(json.dumps({'id': 2, 'method': 'inspect'}) + '\n')
        successor.stdin.flush()
        self.assertTrue(json.loads(successor.stdout.readline())['result']['job_marker_present'])
        successor.stdin.close()
        self.assertEqual(successor.wait(timeout=15), 0)
        self.assertTrue(marker.exists())

    def test_mod_job_emits_sanitized_progress(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,sys,time\n"
                  "from unittest import mock\n"
                  "from launcher import jobs,net,mods,build,saves\n"
                  "class Fake(jobs.Job):\n"
                  " claims=('game',); kind='rebuild'\n"
                  " def __init__(self,ctx,game): super().__init__(ctx,['compile']); self.game_dir=game; self.after='play'\n"
                  " def run(self):\n"
                  "  self.begin(\"compile\")\n"
                  "  while not self.cancelled(): time.sleep(.02)\n"
                  "  raise net.Cancelled()\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(jobs,'ModsRebuildJob',Fake), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=True), "
                  "mock.patch.object(mods,'code_waiting',return_value=['Example']):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'building')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'job_started')
        progress = json.loads(worker.stdout.readline())
        self.assertEqual(progress['event'], 'job_progress')
        self.assertEqual(progress['step'], 'compile')
        self.assertGreaterEqual(progress['fraction'], 0)
        self.assertLessEqual(progress['fraction'], 1)
        worker.stdin.write(json.dumps({'id': 3, 'method': 'cancel_job'}) + '\n')
        worker.stdin.flush()
        self.assertEqual(json.loads(worker.stdout.readline())['result']['status'], 'cancelling')
        ended = json.loads(worker.stdout.readline())
        self.assertEqual((ended['event'], ended['result']), ('job_ended', 'cancelled'))
        self.assertFalse((self.root / 'data' / 'job-running.json').exists())
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)

    def test_eof_cancels_mod_job_and_waits_for_cleanup(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        (game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')).touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        script = ("import runpy,sys,time\n"
                  "from unittest import mock\n"
                  "from launcher import jobs,net,mods,build,saves\n"
                  "class Fake(jobs.Job):\n"
                  " claims=('game',); kind='rebuild'\n"
                  " def __init__(self,ctx,game): super().__init__(ctx,[]); self.game_dir=game; self.after='play'\n"
                  " def run(self):\n"
                  "  while not self.cancelled(): time.sleep(.02)\n"
                  "  raise net.Cancelled()\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch.object(jobs,'ModsRebuildJob',Fake), "
                  "mock.patch.object(saves,'game_running',return_value=False), "
                  "mock.patch.object(mods,'prepare',return_value=[]), "
                  "mock.patch.object(build,'can_rebuild',return_value=True), "
                  "mock.patch.object(mods,'code_waiting',return_value=['Example']):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        worker = subprocess.Popen([sys.executable, '-c', script, str(self.root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, worker)
        for request in ({'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'play'}):
            worker.stdin.write(json.dumps(request) + '\n')
            worker.stdin.flush()
            response = json.loads(worker.stdout.readline())
        self.assertEqual(response['result']['status'], 'building')
        self.assertEqual(json.loads(worker.stdout.readline())['event'], 'job_started')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertFalse((self.root / 'data' / 'job-running.json').exists())
        self.assertIn('worker: job result=cancelled', (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_protocol_frames_use_lf_without_carriage_return(self):
        result = subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(self.root)],
                                input=b'{"id":1,"method":"hello","protocol":1}\n',
                                capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.endswith(b'\n'))
        self.assertNotIn(b'\r', result.stdout)
        self.assertEqual(json.loads(result.stdout)['id'], 1)

    def test_malformed_settings_are_rejected_without_recovery_writes(self):
        (self.root / 'data' / 'launcher.json').write_text('{not valid json')
        before = self.tree()
        result = self.run_worker({'id': 1, 'method': 'hello', 'protocol': 1})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)['error']['code'], 'invalid_installation')
        self.assertEqual(self.tree(), before)

    @unittest.skipIf(sys.platform == 'win32', 'creating symlinks may require Windows privileges')
    def test_cyclic_root_is_rejected_without_a_traceback(self):
        loop = Path(self.tmp.name) / 'loop'
        loop.symlink_to(loop)
        result = self.run_worker({'id': 1, 'method': 'hello', 'protocol': 1}, root=loop)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)['error']['code'], 'invalid_root')
        self.assertNotIn('Traceback', result.stderr)

    def test_unrecognized_root_is_not_changed(self):
        (self.root / 'app' / 'current.txt').unlink()
        before = self.tree()
        result = self.run_worker({'id': 1, 'method': 'hello', 'protocol': 1})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)['error']['code'], 'invalid_root')
        self.assertEqual(self.tree(), before)

    def start_worker(self, installed_version=None):
        args = [sys.executable, '-m', 'launcher.worker', '--root', str(self.root)]
        if installed_version:
            args += ['--app-version', installed_version]
        process = subprocess.Popen(args,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, process)
        process.stdin.write(json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n')
        process.stdin.flush()
        return process, json.loads(process.stdout.readline())

    @staticmethod
    def stop_worker(process):
        if process.stdin and not process.stdin.closed:
            process.stdin.close()
        if process.poll() is None:
            process.wait(timeout=15)
        process.stdout.close()
        process.stderr.close()

    def test_second_worker_and_mutating_cli_are_refused_then_lock_is_released(self):
        worker, hello = self.start_worker()
        self.assertEqual(hello['result']['lock'], 'held')
        before = self.tree()
        second = self.run_worker({'id': 3, 'method': 'hello', 'protocol': 1})
        self.assertEqual(self.tree(), before)
        self.assertEqual(json.loads(second.stdout)['error']['code'], 'busy')
        self.assertNotEqual(second.returncode, 0)
        cli_script = (
            "import sys\n"
            "from launcher import cli, feed\n"
            "run=cli.run\n"
            "def safe_run(args, ctx, held):\n"
            " if args.cmd!='check': raise AssertionError('a mutating command acquired the worker lock')\n"
            " return run(args, ctx, held)\n"
            "cli.run=safe_run\n"
            "feed.latest=lambda *args,**kwargs: feed.Release({'version':'999.0.0'})\n"
            "sys.exit(cli.main(sys.argv[1:]))\n"
        )
        commands = [('tools',), ('install', '--dump', 'scratch.dump', '--game', 'scratch-game'),
                    ('rebuild',), ('update',), ('continue-update', '0.0.0'), ('fonts',)]
        for command in commands:
            with self.subTest(command=command[0]):
                cli = subprocess.run([sys.executable, '-c', cli_script, '--root', str(self.root), *command],
                                     text=True, capture_output=True, cwd=ROOT, timeout=15)
                self.assertEqual(cli.returncode, 1)
                self.assertIn('using', cli.stderr.lower())
                self.assertNotIn('AssertionError', cli.stderr)
        check = subprocess.run([sys.executable, '-c', cli_script, '--root', str(self.root), 'check'],
                               text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertIn('update available: 999.0.0', check.stdout)
        self.assertEqual((self.root / 'data' / 'launcher.json').read_text(), '{}')
        self.assertEqual((self.root / 'app' / 'current.txt').read_text(), '0.0.1')
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        successor = self.run_worker({'id': 4, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(successor.stdout)['result']['lock'], 'held')

    def start_cli_holding_lock(self):
        script = (
            "import sys\n"
            "from launcher import cli\n"
            "def follow(job):\n"
            " print('synthetic CLI job holding lock', flush=True)\n"
            " sys.stdin.readline()\n"
            " return 0\n"
            "cli.follow=follow\n"
            "sys.exit(cli.main(sys.argv[1:]))\n"
        )
        cli = subprocess.Popen([sys.executable, '-c', script, '--root', str(self.root), 'tools'],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, cwd=ROOT)
        self.addCleanup(self.stop_worker, cli)
        opened = queue.Queue()
        threading.Thread(target=lambda: opened.put(cli.stdout.readline()), daemon=True).start()
        self.assertEqual(opened.get(timeout=10).strip(), 'synthetic CLI job holding lock')
        return cli

    def test_worker_refuses_busy_cli_then_acquires_the_same_lock(self):
        cli = self.start_cli_holding_lock()
        before = self.tree()
        denied = self.run_worker({'id': 1, 'method': 'hello', 'protocol': 1})
        self.assertNotEqual(denied.returncode, 0)
        self.assertEqual(json.loads(denied.stdout)['error']['code'], 'busy')
        self.assertEqual(self.tree(), before)

        cli.stdin.close()
        self.assertEqual(cli.wait(timeout=10), 0)
        allowed = self.run_worker({'id': 2, 'method': 'hello', 'protocol': 1})
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(json.loads(allowed.stdout)['result']['lock'], 'held')

    def test_startup_failure_is_sanitized_and_releases_the_lock(self):
        script = ("import runpy,sys\n"
                  "from unittest import mock\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch('launcher.context.Context',side_effect=OSError('private-sentinel')):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        result = subprocess.run([sys.executable, '-c', script, str(self.root)],
                                input=json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n',
                                text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)['error']['code'], 'startup_failed')
        self.assertNotIn('private-sentinel', result.stdout + result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        successor = self.run_worker({'id': 2, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(successor.stdout)['result']['lock'], 'held')

    def apply_install(self, **settings):
        app = self.root / 'app' / '0.0.1'
        (app / 'tools').mkdir(parents=True, exist_ok=True)
        (app / 'tools' / 'make_game.py').touch()
        (app / 'launcher').mkdir(exist_ok=True)
        (app / 'launcher' / 'start.pyw').write_text('synthetic')
        (app / 'VERSION').write_text('0.0.1')
        self.update_state_fixture(**{'auto_check': False, 'auto_install': False, **settings})

    def stage_release(self, version='999.0.0', shell=None):
        staged = self.root / 'app' / version
        (staged / 'launcher').mkdir(parents=True)
        (staged / 'launcher' / 'start.pyw').write_text('synthetic')
        (staged / 'VERSION').write_text(version)
        (staged / 'staged.json').write_text(json.dumps({'version': version, 'runtime': '', 'shell': shell}))

    def apply_worker(self, *args, installed=True, entry=True, env=None, patches='', url='http://127.0.0.1:9/m.json',
                     hello=None):
        script = ("import runpy,sys,time,subprocess\n"
                  "from pathlib import Path\n"
                  "from unittest import mock\n"
                  "from launcher import build,commit,feed,jobs,mods,saves,winsys\n"
                  "root,url,*rest=sys.argv[1:]\n"
                  "feed.load=lambda *args,**kwargs: {'type':'url','url':url}\n"
                  "winsys.keep_awake=lambda *args: None\n"
                  + patches +
                  "sys.argv=['launcher.worker','--root',root,*rest]\n"
                  "runpy.run_module('launcher.worker',run_name='__main__')\n")
        environment = {k: v for k, v in os.environ.items() if k not in ('NX2SARIA_ENTRY', 'NX2SARIA_READY_FILE')}
        if entry:
            environment['NX2SARIA_ENTRY'] = str(self.root / 'synthetic-entry')
        environment.update(env or {})
        command = [sys.executable, '-c', script, str(self.root), url, *args]
        if installed:
            command += ['--app-version', '0.0.1']
        process = subprocess.Popen(command, cwd=ROOT, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop_worker, process)
        frames, events = queue.Queue(), []
        threading.Thread(target=lambda: [frames.put(json.loads(line)) for line in process.stdout], daemon=True).start()
        number = [0]

        def request(method, **fields):
            number[0] += 1
            process.stdin.write(json.dumps({'id': number[0], 'method': method, **fields}) + '\n')
            process.stdin.flush()
            while True:
                frame = frames.get(timeout=15)
                if frame.get('id') == number[0]:
                    return frame.get('result', frame)
                events.append(frame)

        def event(name):
            while True:
                for index, frame in enumerate(events):
                    if frame['event'] == name:
                        return events.pop(index)
                events.append(frames.get(timeout=15))

        process.request, process.event, process.events = request, event, events
        process.hello = request('hello', protocol=1, **(hello or {}))
        return process

    def finish_worker(self, process):
        process.stdin.close()
        self.assertEqual(process.wait(timeout=15), 0)

    def journal_of(self):
        from launcher import activation
        from launcher.paths import Layout

        return activation.read_journal(Layout(root=self.root, app=self.root / 'app' / '0.0.1'))

    def current_app(self):
        return (self.root / 'app' / 'current.txt').read_text().strip()

    def test_a_slow_stub_info_leaves_the_worker_answering_requests(self):
        from launcher import activation

        self.apply_install()
        self.stage_release()
        shell = '0123456789abcdef'
        (self.root / 'shell' / shell).mkdir(parents=True)
        (self.root / 'shell' / shell / 'interface.txt').write_text('1\n')
        (self.root / 'shell' / 'current.txt').write_text(f'{shell}\n')
        (self.root / 'NX2Saria.exe').write_bytes(b'MZ a stub from before --stub-info')
        stub = self.root / 'app' / '0.0.1' / 'stub'
        stub.mkdir(parents=True)
        (stub / 'NX2Saria.exe').write_bytes(b'name=NX2Saria-stub new')
        (stub / 'stub-version.txt').write_text('4\n')
        asked, release = self.root / 'asked', self.root / 'release-stub'
        (self.root / 'ready-marker').touch()
        patches = (
            "from launcher import stub_bridge\n"
            "def slow(path):\n"
            f" Path({str(asked)!r}).touch()\n"
            " end=time.monotonic()+8\n"
            f" while not Path({str(release)!r}).exists() and time.monotonic()<end: time.sleep(0.02)\n"
            " return 'name=NX2Saria-stub\\nrevision=4\\n'\n"
            "init=stub_bridge.Bridge.__init__\n"
            "stub_bridge.Bridge.__init__=lambda self,layout,log,ui: init(self,layout,log,ui,windows=True,ask=slow)\n"
            "stub_bridge.FIRST_AFTER=0\n")
        worker = self.apply_worker(patches=patches, env={'NX2SARIA_READY_FILE': str(self.root / 'ready-marker')})
        end = time.monotonic() + 10
        while not asked.exists() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertTrue(asked.exists(), self.launcher_log())
        started = time.monotonic()
        self.assertEqual(worker.request('inspect')['status'], 'ready')
        self.assertLess(time.monotonic() - started, 4, 'the request waited for --stub-info')
        self.assertEqual(worker.request('apply_update', version='999.0.0'), {'status': 'busy'})
        self.assertEqual(worker.request('launcher_ui', value='auto')['error']['code'], 'preference_save_failed')
        self.assertEqual(worker.request('uninstall', remove_game=False), {'status': 'busy'})
        self.assertEqual(self.current_app(), '0.0.1')
        self.assertEqual(self.journal_of().state, 'applying')
        time.sleep(1.1)
        release.touch()
        self.finish_worker(worker)
        journal = self.journal_of()
        self.assertEqual((journal.state, journal.stub), ('applied', activation.STUB_OLD))
        log = self.launcher_log()
        self.assertIn(f'launcher: stub bridge revision 0->4 result=updated names=NX2Saria.exe trial={journal.nonce}',
                      log)
        self.assertIn('launcher choice: auto could not be saved: the stub bridge is running', log)
        self.assertRegex(log, r'launcher: stub bridge ran on its own thread ms=\d+')

    def test_apply_is_offered_only_with_the_entry_in_an_installed_launcher(self):
        self.apply_install()
        self.stage_release()
        for installed, entry, reason in ((True, False, 'no NX2SARIA_ENTRY'), (False, True, 'development')):
            with self.subTest(reason=reason):
                worker = self.apply_worker(installed=installed, entry=entry)
                self.assertNotIn('apply_update', worker.hello['capabilities'])
                self.assertEqual(worker.request('apply_update', version='999.0.0'), {'status': 'unavailable'})
                self.finish_worker(worker)
                self.assertIn(f'update: apply from Electron off ({reason})', self.launcher_log())
        worker = self.apply_worker()
        self.assertIn('apply_update', worker.hello['capabilities'])
        self.assertIn('update: apply from Electron on auto_install=off', self.launcher_log())
        self.finish_worker(worker)
        self.assertEqual(self.current_app(), '0.0.1')
        self.assertIsNone(self.journal_of())

    def test_apply_is_refused_while_the_game_a_job_a_trial_or_nothing_staged_stands_in_the_way(self):
        from launcher import activation
        from launcher.paths import Layout

        self.apply_install()
        self.stage_release()
        running, release = self.root / 'running', self.root / 'release'
        patches = (f"build.game_running=lambda *args,**kwargs: Path({str(running)!r}).exists()\n"
                   "def rebuild(job):\n"
                   f" while not Path({str(release)!r}).exists() and not job.cancelled():\n"
                   "  time.sleep(.02)\n"
                   "jobs.RebuildJob.run=rebuild\n")
        worker = self.apply_worker(patches=patches)
        for bad in (None, 5, '', '../x', '1' * 70):
            self.assertEqual(worker.request('apply_update', version=bad)['error']['code'], 'invalid_request')
        self.assertEqual(worker.request('apply_update', version='998.0.0'), {'status': 'not_staged'})
        running.touch()
        for _ in range(3):
            self.assertEqual(worker.request('apply_update', version='999.0.0'), {'status': 'game_running'})
        running.unlink()
        self.assertEqual(worker.request('rebuild'), {'status': 'building'})
        self.assertEqual(worker.request('apply_update', version='999.0.0'), {'status': 'busy'})
        release.touch()
        self.assertEqual(worker.event('job_ended')['result'], 'ok')
        marker = self.root / 'data' / 'job-running.json'
        marker.write_text('{}')
        self.assertEqual(worker.request('apply_update', version='999.0.0'), {'status': 'recovery_pending'})
        marker.unlink()
        layout = Layout(root=self.root, app=self.root / 'app' / '0.0.1')
        pending = activation.Journal('applied', '0.0.0', '0.0.1', '', '', 'same', 'b' * 32, 'electron')
        activation.write_journal(layout, pending)
        self.assertEqual(worker.request('apply_update', version='999.0.0'), {'status': 'recovery_pending'})
        self.finish_worker(worker)
        self.assertEqual(self.current_app(), '0.0.1')
        self.assertEqual(self.journal_of(), pending)
        log = self.launcher_log()
        self.assertEqual(log.count('update: apply 999.0.0 refused: game_running'), 1)
        for reason in ('busy', 'recovery_pending'):
            self.assertIn(f'update: apply 999.0.0 refused: {reason}', log)
        self.assertIn('update: apply 998.0.0 refused: not_staged', log)

    def test_apply_switches_with_a_journal_says_so_and_exits_and_the_old_version_is_refused(self):
        sid = 'ab' * 8
        self.apply_install()
        shell = self.root / 'shell' / sid
        shell.mkdir(parents=True)
        (shell / 'shell.json').write_text('{}')
        (shell / 'interface.txt').write_text('1\n')
        self.stage_release(shell={'id': sid, 'interface': 1})
        worker = self.apply_worker()
        result = worker.request('apply_update', version='999.0.0')
        self.assertEqual((result['status'], result['version'], result['old']), ('applied', '999.0.0', '0.0.1'))
        event = worker.event('update_applied')
        self.assertEqual(event, {'event': 'update_applied', 'sequence': event['sequence'], 'session': 0,
                                 'version': '999.0.0', 'old': '0.0.1', 'nonce': result['nonce']})
        self.assertEqual(worker.wait(timeout=15), 0)
        journal = self.journal_of()
        self.assertEqual((journal.state, journal.from_app, journal.to_app, journal.from_shell, journal.to_shell,
                          journal.python, journal.nonce, journal.from_ui),
                         ('applied', '0.0.1', '999.0.0', '', sid, 'same', result['nonce'], 'electron'))
        self.assertEqual(self.current_app(), '999.0.0')
        self.assertEqual((self.root / 'app' / 'previous.txt').read_text().strip(), '0.0.1')
        self.assertEqual((self.root / 'shell' / 'current.txt').read_text().strip(), sid)
        self.assertFalse((self.root / 'app' / '999.0.0' / 'staged.json').exists())
        log = self.launcher_log()
        self.assertIn(f'update: applied 999.0.0 from=0.0.1 shell=none->{sid} python=same trial={result["nonce"]}', log)
        self.assertIn('worker: exit after the update was applied', log)
        self.assertNotIn('auto install', log)
        stale = subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(self.root),
                                '--app-version', '0.0.1'], input='{"id":1,"method":"hello","protocol":1}\n',
                               text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(json.loads(stale.stdout)['error']['code'], 'runtime_incompatible')
        successor = self.run_worker({'id': 2, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(successor.stdout)['result']['lock'], 'held')

    def test_apply_answers_before_it_removes_a_prepared_runtime_nothing_will_use(self):
        self.apply_install()
        self.stage_release()
        staged = self.root / 'app' / '999.0.0'
        (staged / 'staged.json').write_text(json.dumps({'version': '999.0.0', 'runtime': 'py-1'}))
        prepared = staged / 'python.staged'
        prepared.mkdir()
        (prepared / 'runtime-id.txt').write_text('py-1')
        (self.root / 'python').mkdir()
        (self.root / 'python' / 'runtime-id.txt').write_text('py-1')
        gate = self.root / 'hold-removal'
        gate.touch()
        patches = ("import shutil\n"
                   "real=shutil.rmtree\n"
                   "def slow(path,*args,**kwargs):\n"
                   " until=time.monotonic()+40\n"
                   f" while str(path).endswith('python.staged') and Path({str(gate)!r}).exists() and time.monotonic()<until:\n"
                   "  time.sleep(.02)\n"
                   " return real(path,*args,**kwargs)\n"
                   "shutil.rmtree=slow\n")
        worker = self.apply_worker(patches=patches)
        result = worker.request('apply_update', version='999.0.0')
        self.assertEqual(result['status'], 'applied')
        self.assertEqual(worker.event('update_applied')['nonce'], result['nonce'])
        self.assertTrue(prepared.is_dir())
        self.assertFalse((staged / 'staged.json').exists())
        self.assertIsNone(worker.poll())
        gate.unlink()
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertFalse(prepared.exists())
        log = self.launcher_log()
        self.assertIn('update: removing the prepared runtime of 999.0.0 that nothing will use', log)
        self.assertRegex(log, r'update: prepared runtime of 999\.0\.0 removed ms=\d+')
        self.assertLess(log.index('worker: exit after the update was applied'), log.index('update: removing the prepared'))

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux start script')
    def test_apply_leaves_a_new_runtime_waiting_for_the_start_script(self):
        self.apply_install()
        self.stage_release()
        staged = self.root / 'app' / '999.0.0'
        (staged / 'staged.json').write_text(json.dumps({'version': '999.0.0', 'runtime': 'py-2'}))
        (staged / 'python.staged' / 'bin').mkdir(parents=True)
        (staged / 'python.staged' / 'bin' / 'python3').write_text('new')
        (staged / 'python.staged' / 'runtime-id.txt').write_text('py-2')
        (self.root / 'python' / 'bin').mkdir(parents=True)
        (self.root / 'python' / 'bin' / 'python3').write_text('old')
        (self.root / 'python' / 'runtime-id.txt').write_text('py-1')
        (self.root / 'app' / '0.0.1' / 'tools' / 'appimage_install.py').write_bytes(
            (ROOT / 'tools' / 'appimage_install.py').read_bytes())
        wrapper = self.root / 'nx2saria-launcher'
        wrapper.write_text('an older start script')
        worker = self.apply_worker()
        self.assertEqual(worker.request('apply_update', version='999.0.0')['status'], 'applied')
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertEqual((self.root / 'python' / 'runtime-id.txt').read_text(), 'py-1')
        self.assertEqual((self.root / 'python.next' / 'runtime-id.txt').read_text(), 'py-2')
        self.assertEqual(self.journal_of().python, 'next')
        self.assertIn('swap_runtime', wrapper.read_text())
        self.assertIn('shell=none->none python=next', self.launcher_log())

    def download_release(self, damaged=False):
        import hashlib
        import io
        import zipfile

        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as archive:
            archive.writestr('launcher/start.pyw', 'synthetic')
            archive.writestr('VERSION', '999.0.0')
        body = data.getvalue()
        asked, serve = threading.Event(), threading.Event()
        routes = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == '/app.zip':
                    asked.set()
                    serve.wait(15)
                self.send_response(200)
                self.send_header('Content-Length', str(len(routes[self.path])))
                self.end_headers()
                self.wfile.write(routes[self.path])

            def log_message(self, *_args):
                pass

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(serve.set)
        url = f'http://127.0.0.1:{server.server_port}'
        routes['/app.zip'] = body
        routes['/manifest.json'] = json.dumps({
            'format': 1, 'version': '999.0.0',
            'app': {'name': 'app.zip', 'size': len(body), 'url': url + '/app.zip',
                    'sha256': '0' * 64 if damaged else hashlib.sha256(body).hexdigest()}}).encode()
        return url + '/manifest.json', asked, serve

    def test_apply_asked_during_a_download_applies_when_it_ends(self):
        self.apply_install()
        url, asked, serve = self.download_release()
        worker = self.apply_worker(url=url)
        self.assertEqual(worker.request('check_updates')['status'], 'checking')
        worker.event('update_checked')
        self.assertTrue(asked.wait(15))
        self.assertEqual(worker.request('apply_update', version='999.0.0'), {'status': 'waiting'})
        self.assertEqual(worker.request('uninstall', remove_game=False), {'status': 'busy'})
        self.assertEqual(self.current_app(), '0.0.1')
        serve.set()
        self.assertEqual(worker.event('update_applied')['version'], '999.0.0')
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertEqual(self.current_app(), '999.0.0')
        log = self.launcher_log()
        self.assertIn('background update: staging 999.0.0', log)
        self.assertIn('update: apply 999.0.0 waits for the download of 999.0.0', log)
        self.assertIn('update: applied 999.0.0 from=0.0.1 shell=none->none python=same', log)

    def test_a_download_that_fails_after_apply_was_asked_says_so_and_applies_nothing(self):
        self.apply_install()
        url, asked, serve = self.download_release(damaged=True)
        worker = self.apply_worker(url=url)
        worker.request('check_updates')
        worker.event('update_checked')
        self.assertTrue(asked.wait(15))
        self.assertEqual(worker.request('apply_update', version='999.0.0'), {'status': 'waiting'})
        serve.set()
        failure = worker.event('update_apply_failed')
        self.assertEqual((failure['version'], failure['reason'], failure['session']), ('999.0.0', 'stage_failed', 0))
        self.assertEqual(worker.request('apply_update', version='999.0.0'), {'status': 'not_staged'})
        self.finish_worker(worker)
        self.assertEqual(self.current_app(), '0.0.1')
        self.assertIsNone(self.journal_of())

    CONTINUE_PATCHES = ("def rebuild(job):\n"
                        " while not Path(root,'release').exists() and not job.cancelled():\n"
                        "  time.sleep(.02)\n"
                        " Path(root,'continued').write_text(job.old)\n"
                        "jobs.ContinueUpdateJob.run=rebuild\n")

    def test_a_continue_update_start_runs_the_update_job_and_refuses_play_until_it_ends(self):
        for number, (args, hello) in enumerate((((), {'continue_update': '0.0.0'}),
                                                (('--continue-update', '0.0.0'), None))):
            with self.subTest(args=args, hello=hello):
                self.apply_install(auto_install=True)
                if not number:
                    self.stage_release()
                (self.root / 'release').unlink(missing_ok=True)
                (self.root / 'continued').unlink(missing_ok=True)
                ready = self.root / 'data' / 'ready-marker'
                ready.write_text('')
                worker = self.apply_worker(*args, hello=hello, patches=self.CONTINUE_PATCHES,
                                           env={'NX2SARIA_READY_FILE': str(ready)})
                self.assertEqual(worker.hello['continue_update'], '0.0.0')
                self.assertEqual(worker.event('job_started')['session'], 1)
                self.assertEqual(worker.request('play')['error']['code'], 'job_running')
                (self.root / 'release').touch()
                ended = worker.event('job_ended')
                self.assertEqual((ended['result'], ended['outcome']), ('ok', 'complete'))
                time.sleep(1)
                self.assertEqual(worker.request('inspect')['status'], 'ready')
                self.finish_worker(worker)
                self.assertEqual((self.root / 'continued').read_text(), '0.0.0')
                self.assertEqual(self.current_app(), '0.0.1')
        log = self.launcher_log()
        self.assertIn('worker: restart continue_update=0.0.0 rolled_back=none lock_wait_ms=', log)
        self.assertIn('worker: update continue from=0.0.0 to=0.0.1 started', log)
        self.assertNotIn('auto install', log)

    def test_a_rolled_back_start_records_it_and_runs_no_job_and_no_automatic_install(self):
        self.apply_install(auto_install=True)
        self.stage_release('999.0.0')
        ready = self.root / 'data' / 'ready-marker'
        ready.write_text('')
        worker = self.apply_worker(hello={'rolled_back': '999.0.0', 'continue_update': '0.0.0'},
                                   patches=self.CONTINUE_PATCHES, env={'NX2SARIA_READY_FILE': str(ready)})
        self.assertNotIn('continue_update', worker.hello)
        self.assertFalse(worker.hello['update_waiting'])
        time.sleep(1)
        inspection = worker.request('inspect')
        self.assertEqual(inspection['rolled_back'], {'version': '999.0.0', 'current': '0.0.1'})
        self.finish_worker(worker)
        self.assertEqual(worker.events, [])
        self.assertEqual(json.loads((self.root / 'data' / 'launcher.json').read_text())['rolled_back'], '999.0.0')
        self.assertEqual(self.current_app(), '0.0.1')
        self.assertIn('worker: the stub went back from 999.0.0 to 0.0.1', self.launcher_log())

    def test_a_restart_waits_for_the_lock_of_the_process_before_it(self):
        self.apply_install()
        holder = self.start_cli_holding_lock()
        release = threading.Timer(1.5, holder.stdin.close)
        release.start()
        self.addCleanup(release.cancel)
        worker = self.apply_worker(hello={'rolled_back': '999.0.0'})
        self.assertEqual(worker.hello['lock'], 'held')
        self.finish_worker(worker)
        waited = int(re.search(r'lock_wait_ms=(\d+)', self.launcher_log()).group(1))
        self.assertGreaterEqual(waited, 500)

    def test_automatic_install_waits_for_the_confirmed_start(self):
        self.apply_install(auto_install=True)
        self.stage_release()
        marker = self.root / 'data' / 'ready-marker'
        worker = self.apply_worker(env={'NX2SARIA_READY_FILE': str(marker)})
        time.sleep(1.2)
        self.assertEqual(worker.request('inspect')['status'], 'ready')
        self.assertEqual(self.current_app(), '0.0.1')
        marker.write_text('')
        self.assertEqual(worker.event('update_applied')['old'], '0.0.1')
        self.assertEqual(worker.wait(timeout=15), 0)
        log = self.launcher_log()
        self.assertIn('update: start confirmed after ', log)
        self.assertIn('auto_install=on staged=999.0.0', log)
        self.assertIn('update: auto install 999.0.0 (why=startup)', log)

    def test_a_stub_that_records_health_and_removes_the_marker_confirms_the_start(self):
        self.apply_install(auto_install=True)
        self.stage_release()
        worker = self.apply_worker()
        time.sleep(1)
        self.assertEqual(self.current_app(), '0.0.1')
        (self.root / 'shell').mkdir()
        (self.root / 'shell' / 'health.json').write_text('{"shell": "0123456789abcdef", "streak": 1}')
        worker.event('update_applied')
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertIn('update: auto install 999.0.0 (why=startup)', self.launcher_log())

    def test_the_minute_tick_installs_nothing_that_has_not_waited(self):
        self.apply_install()
        self.stage_release()
        worker = self.apply_worker()
        self.assertEqual(worker.request('check_updates', automatic='minute')['status'], 'idle')
        self.assertEqual(worker.request('inspect')['status'], 'ready')
        worker.request('settings_preference', key='auto_install', value=True)
        worker.request('check_updates', automatic='minute')
        self.assertEqual(worker.request('inspect')['status'], 'ready')
        self.assertEqual(self.current_app(), '0.0.1')
        self.assertNotIn('update: auto install', self.launcher_log())

    def test_automatic_install_follows_the_end_of_the_game(self):
        self.apply_install(auto_install=True)
        self.stage_release()
        patches = ("winsys.start_game=lambda exe: subprocess.Popen([sys.executable,'-c','import time; time.sleep(1)'],"
                   "stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n"
                   "saves.game_running=lambda *args,**kwargs: False\n"
                   "build.game_running=lambda *args,**kwargs: False\n"
                   "mods.prepare=lambda *args,**kwargs: []\n"
                   "build.can_rebuild=lambda *args: False\n"
                   "commit.play_memory_request=lambda *args,**kwargs: None\n")
        worker = self.apply_worker(patches=patches)
        self.assertEqual(worker.request('play'), {'status': 'started'})
        self.assertEqual(worker.request('apply_update', version='999.0.0'), {'status': 'game_running'})
        self.assertEqual(worker.request('check_updates', automatic='minute')['status'], 'idle')
        self.assertEqual(self.current_app(), '0.0.1')
        ended = worker.event('game_ended')
        self.assertTrue(ended['update_waiting'])
        applied = worker.event('update_applied')
        self.assertGreater(applied['sequence'], ended['sequence'])
        self.assertEqual(worker.wait(timeout=15), 0)
        self.assertIn('update: auto install 999.0.0 (why=game_exit)', self.launcher_log())

    def test_waiting_update_read_failure_is_sanitized_and_logged(self):
        script = ("import runpy,sys\n"
                  "from unittest import mock\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "with mock.patch('launcher.updater.staged',side_effect=OSError('private-sentinel')):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        result = subprocess.run([sys.executable, '-c', script, str(self.root)],
                                input=json.dumps({'id': 1, 'method': 'hello', 'protocol': 1}) + '\n',
                                text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)['error']['code'], 'startup_failed')
        self.assertNotIn('private-sentinel', result.stdout + result.stderr)
        self.assertIn('worker: startup failed', (self.root / 'data' / 'logs' / 'launcher.log').read_text())
        successor = self.run_worker({'id': 2, 'method': 'hello', 'protocol': 1})
        self.assertEqual(json.loads(successor.stdout)['result']['lock'], 'held')

    def test_unopenable_lock_is_visible_and_logged(self):
        script = ("import builtins,runpy,sys\n"
                  "original=builtins.open\n"
                  "def deny(path,*a,**kw):\n"
                  " if str(path).endswith('launcher.lock'): raise PermissionError('synthetic')\n"
                  " return original(path,*a,**kw)\n"
                  "builtins.open=deny\n"
                  "sys.argv=['launcher.worker','--root',sys.argv[1]]\n"
                  "runpy.run_module('launcher.worker',run_name='__main__')\n")
        result = subprocess.run([sys.executable, '-c', script, str(self.root)],
                                input='{"id":1,"method":"hello","protocol":1}\n'
                                      '{"id":2,"method":"set_hide_while_playing","value":false}\n',
                                text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        hello, preference = map(json.loads, result.stdout.splitlines())
        self.assertEqual(hello['result']['lock'], 'unavailable')
        self.assertEqual(preference['error']['code'], 'preference_unavailable')
        self.assertEqual((self.root / 'data' / 'launcher.json').read_text(), '{}')
        self.assertIn('lock=unavailable', (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_steam_play_remains_available_when_idle_and_refuses_active_job(self):
        game = Path(self.tmp.name) / 'game'
        game.mkdir()
        exe = game / ('ocarina.exe' if sys.platform == 'win32' else 'ocarina')
        exe.touch()
        (self.root / 'data' / 'launcher.json').write_text(json.dumps({'game_dir': str(game)}))
        worker, hello = self.start_worker()
        self.assertEqual(hello['result']['lock'], 'held')
        script = ("import sys\n"
                  "from unittest import mock\n"
                  "from launcher.context import Context\n"
                  "from launcher.paths import Layout\n"
                  "from launcher.ui import app\n"
                  "ctx=Context(Layout(root=sys.argv[1]))\n"
                  "end=app.GameEnd('ended','','',False)\n"
                  "with mock.patch.object(app.mods,'prepare',return_value=[]), "
                  "mock.patch.object(app.build,'can_rebuild',return_value=False), "
                  "mock.patch.object(app.commit,'confirm_play_memory',return_value=True), "
                  "mock.patch.object(app.winsys,'start_game') as spawn, "
                  "mock.patch.object(app,'GameRun') as run, "
                  "mock.patch.object(app.time,'sleep'), mock.patch.object(app,'tell'):\n"
                  " run.return_value.running.return_value=False\n"
                  " run.return_value.end.return_value=end\n"
                  " run.return_value.code.return_value=0\n"
                  " app.play_only(ctx)\n"
                  " print('started' if spawn.called else 'refused')\n")
        def steam():
            result = subprocess.run([sys.executable, '-c', script, str(self.root)], text=True,
                                    capture_output=True, cwd=ROOT, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout.strip()
        self.assertEqual(steam(), 'started')
        marker = self.root / 'data' / 'job-running.json'
        marker.write_text(json.dumps({'task': 'synthetic job', 'kind': 'rebuild', 'started': 1}))
        self.assertEqual(steam(), 'refused')
        self.assertTrue(marker.exists())

    def test_repeated_actions_have_bounded_logging(self):
        worker, hello = self.start_worker()
        for request_id in range(20):
            worker.stdin.write(json.dumps({'id': request_id, 'method': 'inspect'}) + '\n')
            worker.stdin.flush()
            self.assertEqual(json.loads(worker.stdout.readline())['id'], request_id)
        worker.stdin.close()
        self.assertEqual(worker.wait(timeout=15), 0)
        log = (self.root / 'data' / 'logs' / 'launcher.log').read_text()
        self.assertEqual(log.count('worker: inspect status='), 10)
        self.assertEqual(log.count('worker: inspect further events suppressed'), 1)

    def test_waiting_update_is_reported_without_touching_staged_files(self):
        staged = self.root / 'app' / '999.0.0'
        (staged / 'launcher').mkdir(parents=True)
        (staged / 'launcher' / 'start.pyw').write_text('synthetic')
        (staged / 'VERSION').write_text('999.0.0')
        (staged / 'staged.json').write_text(json.dumps({'version': '999.0.0', 'runtime': ''}))
        before = {str(p.relative_to(staged)): p.read_bytes() for p in staged.rglob('*') if p.is_file()}
        result = self.run_worker({'id': 1, 'method': 'hello', 'protocol': 1})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['result']['update_waiting'])
        self.assertEqual({str(p.relative_to(staged)): p.read_bytes() for p in staged.rglob('*') if p.is_file()}, before)
        self.assertIn('update_waiting=True', (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_invalid_frames_are_rejected_before_writing(self):
        for frame in ('not json\n', '{"id":true,"method":"hello","protocol":1}\n',
                      '{"id":1,"method":"hello","protocol":true}\n',
                      '{"id":1,"method":"hello","protocol":1,"extra":NaN}\n',
                      '[' * 1100 + '0' + ']' * 1100 + '\n', 'x' * 65537 + '\n'):
            with self.subTest(frame=frame[:40]):
                before = self.tree()
                result = subprocess.run([sys.executable, '-m', 'launcher.worker', '--root', str(self.root)],
                                        input=frame, text=True, capture_output=True, cwd=ROOT, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(json.loads(result.stdout)['error']['code'], ('invalid_request', 'protocol_mismatch'))
                self.assertEqual(self.tree(), before)

    def test_inspection_failure_is_sanitized_and_does_not_abort_the_worker(self):
        script = ("import runpy,sys\n"
                  "from unittest import mock\n"
                  "from launcher.inspect_installation import inspect_installation\n"
                  "root=sys.argv[1]\n"
                  "initial=inspect_installation(root)\n"
                  "sys.argv=['launcher.worker','--root',root]\n"
                  "with mock.patch('launcher.inspect_installation.inspect_installation',"
                  "side_effect=[initial,OSError('private-sentinel')]):\n"
                  " runpy.run_module('launcher.worker',run_name='__main__')\n")
        frames = [{'id': 1, 'method': 'hello', 'protocol': 1}, {'id': 2, 'method': 'inspect'}]
        result = subprocess.run([sys.executable, '-c', script, str(self.root)],
                                input=''.join(json.dumps(frame) + '\n' for frame in frames),
                                text=True, capture_output=True, cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        hello, failure = map(json.loads, result.stdout.splitlines())
        self.assertEqual(hello['result']['protocol'], 1)
        self.assertEqual(failure, {'id': 2, 'error': {'code': 'inspection_failed'}})
        self.assertNotIn('private-sentinel', result.stdout + result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertIn('worker: inspect failed', (self.root / 'data' / 'logs' / 'launcher.log').read_text())

    def test_unknown_method_returns_structured_error(self):
        worker, hello = self.start_worker()
        worker.stdin.write(json.dumps({'id': 'two', 'method': 'unexpected'}) + '\n')
        worker.stdin.flush()
        response = json.loads(worker.stdout.readline())
        self.assertEqual(response, {'id': 'two', 'error': {'code': 'unknown_method'}})


if __name__ == '__main__':
    unittest.main(verbosity=2)
