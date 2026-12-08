import dataclasses
import os
import re
import subprocess
import threading
import time

from . import activation, locks, updater

MARKER = b'name=NX2Saria-stub'
MIN_REVISION = 4
FIRST_AFTER = 10
RETRY_AFTER = 60
TRIES = 5
ASK_TIMEOUT = 20
SLOW_RUN = 1.0
REVISION = re.compile(r'[1-9][0-9]{0,8}')
STEADY = ('current', 'no_payload', 'no_installed_stub', 'unsupported', 'skipped reason=failed_before')
STATE_FILE = 'stub-bridge.txt'


class BridgeError(Exception):
    pass


def stub_info(path):
    flags = {'creationflags': 0x08000000} if os.name == 'nt' else {}
    try:
        done = subprocess.run([str(path), '--stub-info'], capture_output=True, timeout=ASK_TIMEOUT, **flags)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return done.stdout.decode('ascii', 'replace') if done.returncode == 0 else ''


def reported_revision(text):
    values = dict(line.partition('=')[::2] for line in text.splitlines())
    revision = values.get('revision', '')
    if values.get('name') != 'NX2Saria-stub' or not REVISION.fullmatch(revision):
        return None
    return int(revision)


def installed_revision(path, ask=stub_info):
    if MARKER not in path.read_bytes():
        return 0
    return reported_revision(ask(path))


def payload(layout, version):
    folder = layout.apps / version / 'stub'
    try:
        text = (folder / 'stub-version.txt').read_text(encoding='utf-8-sig').strip()
    except (OSError, UnicodeDecodeError):
        return None
    program = folder / activation.STUB_NAMES[0]
    if not REVISION.fullmatch(text) or not program.is_file():
        return None
    return program, int(text)


class Bridge:
    def __init__(self, layout, log, from_ui, windows=None, ask=stub_info):
        self.layout, self.log, self.from_ui, self.ask = layout, log, from_ui, ask
        self.enabled = not layout.dev and (os.name == 'nt' if windows is None else windows)
        self.tries = 0
        self.said = set()
        self.thread = None
        self.again = False

    def start(self, busy=''):
        self.again = False
        self.thread = threading.Thread(target=self._background, args=(busy,), name='stub-bridge')
        self.thread.start()

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def wait(self):
        if self.thread:
            self.thread.join()

    def _background(self, busy):
        started = time.monotonic()
        self.again = self.run(busy)
        took = time.monotonic() - started
        if took >= SLOW_RUN:
            self.log(f'launcher: stub bridge ran on its own thread ms={int(took * 1000)}')

    def _say(self, old, new, result):
        state = f'revision {"unknown" if old is None else old}->{"none" if new is None else new} result={result}'
        line = f'launcher: stub bridge {state}'
        if line in self.said:
            return
        self.said.add(line)
        steady = result in STEADY
        if steady and self._last_state() == state:
            return
        self.log(line)
        if steady:
            self._remember(state)

    def _last_state(self):
        try:
            return (self.layout.data / STATE_FILE).read_text(encoding='ascii').strip()
        except (OSError, UnicodeDecodeError):
            return ''

    def _remember(self, state):
        try:
            activation.write_atomic(self.layout.data / STATE_FILE, f'{state}\n'.encode('ascii'))
        except OSError:
            pass

    def run(self, busy=''):
        if not self.enabled:
            return False
        self.tries += 1
        again = self.tries < TRIES
        if busy:
            self._say(None, None, f'deferred reason={busy}')
            return again
        try:
            lock = locks.FileLock(self.layout.instance_lock, 'the stub bridge')
        except locks.Busy:
            self._say(None, None, 'deferred reason=lock_held')
            return again
        try:
            if lock.key is None:
                self._say(None, None, 'deferred reason=lock_unavailable')
                return False
            return self._locked() and again
        except (OSError, ValueError, activation.JournalError) as e:
            self._say(None, None, f'failed reason={type(e).__name__}')
            return False
        finally:
            lock.release()

    def _present(self):
        return [name for name in activation.STUB_NAMES if activation.stub_file(self.layout, name).is_file()]

    def _settle_journal(self, revisions):
        layout = self.layout
        try:
            journal = activation.read_journal(layout)
        except activation.JournalError:
            self._say(None, None, 'deferred reason=journal_unreadable')
            return False, False
        shell_trial = activation.tk_shell_trial(journal)
        if journal is None or (shell_trial and not journal.stub):
            return True, False
        if not activation.stub_only(journal) and not shell_trial:
            self._say(None, None, 'deferred reason=trial_pending')
            return False, True
        if journal.state == 'applying':
            done = activation.revert(layout, 'applying', self.log)
            if not done.complete:
                self._say(None, None, 'failed reason=revert_incomplete')
            return done.complete, False
        if any(revision is None or revision >= MIN_REVISION for revision in revisions().values()):
            self._say(None, None, f'awaiting_confirmation trial={journal.nonce}')
            return False, False
        activation.drop_journal(layout, self.log)
        return True, False

    def _revisions(self):
        return {name: installed_revision(activation.stub_file(self.layout, name), self.ask)
                for name in self._present()}

    def _locked(self):
        layout = self.layout
        ready, again = self._settle_journal(self._revisions)
        if not ready:
            return again
        version = updater.current(layout)
        revisions = self._revisions()
        old = None if not revisions or None in revisions.values() else min(revisions.values())
        found = payload(layout, version) if activation.APP_VERSION.fullmatch(version) else None
        new = found[1] if found else None
        if not revisions:
            self._say(None, new, 'no_installed_stub')
        elif old is None:
            self._say(None, new, 'failed reason=installed_unreadable')
        elif not found:
            self._say(old, None, 'no_payload')
        elif new <= old:
            self._leftovers()
            self._say(old, new, 'current')
        elif new < MIN_REVISION:
            self._say(old, new, 'unsupported')
        else:
            self._replace(version, found[0].read_bytes(), old, new,
                          [name for name, revision in revisions.items() if revision < new])
        return False

    def _leftovers(self):
        activation.drop_old_stubs(self.layout, self.log)
        for name in activation.STUB_NAMES:
            activation.stub_file(self.layout, name, '.new').unlink(missing_ok=True)

    def _failed_before(self, data):
        for name in activation.STUB_NAMES:
            failed = activation.stub_file(self.layout, name, '.failed')
            if failed.is_file() and failed.read_bytes() == data:
                return True
        return False

    def _replace(self, version, data, old, new, names):
        layout = self.layout
        if MARKER not in data:
            self._say(old, new, 'failed reason=payload_unmarked')
            return
        if self._failed_before(data):
            self._say(old, new, 'skipped reason=failed_before')
            return
        for name in names:
            activation.stub_file(layout, name, '.old').unlink(missing_ok=True)
            activation.write_atomic(activation.stub_file(layout, name, '.new'), data)
        found = activation.read_journal(layout)
        set_aside = activation.tk_shell_trial(found)
        shell = activation.current_shell(layout)
        journal = activation.Journal(state='applying', from_app=version, to_app=version, from_shell=shell,
                                     to_shell=shell, python='same', nonce=activation.new_nonce(),
                                     from_ui=self.from_ui, stub=activation.STUB_OLD)
        if set_aside:
            activation.write_journal(layout, journal, self.log)
            self.log(f'activation: trial {found.nonce} set aside for the stub swap')
        else:
            activation.begin_trial(layout, journal, self.log)
        try:
            for name in names:
                live = activation.stub_file(layout, name)
                os.replace(live, activation.stub_file(layout, name, '.old'))
                os.replace(activation.stub_file(layout, name, '.new'), live)
            for name in names:
                got = reported_revision(self.ask(activation.stub_file(layout, name)))
                if got != new:
                    raise BridgeError(f'stub_info={"none" if got is None else got}')
            activation.write_journal(layout, dataclasses.replace(journal, state='applied'), self.log)
        except (OSError, BridgeError) as e:
            reason = str(e) if isinstance(e, BridgeError) else type(e).__name__
            done = activation.revert(layout, 'bridge_failed', self.log)
            self._say(old, new, f'failed reason={reason} undone={"yes" if done.complete else "no"}')
            if done.complete:
                self._arm_again(set_aside, version)
                self._leftovers()
            return
        self._say(old, new, f'updated names={",".join(names)} trial={journal.nonce}')
        self._arm_again(set_aside, version)

    def _arm_again(self, set_aside, version):
        if set_aside and activation.read_ui(self.layout) == 'auto':
            activation.arm_shell_trial(self.layout, version, self.log)
