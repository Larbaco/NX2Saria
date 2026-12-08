import dataclasses
import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path

from . import versions

UI_VALUES = ('auto', 'tk', 'ask')
DEFAULT_UI = 'ask'
STATES = ('applying', 'applied')
FROM_UIS = ('tk', 'electron')
HEALTHY_STARTS = 3
ELECTRON_FLAGS = ('--uninstall',)
ELECTRON_VALUE_FLAGS = ('--from', '--continue-update', '--rolled-back', '--play-window')
PLAY_WINDOW_REASONS = ('no_game', 'mods_build')
JOURNAL_KEYS = ('state', 'from_app', 'to_app', 'from_shell', 'to_shell', 'python', 'nonce', 'from_ui')
STUB_KEY, STUB_OLD = 'stub', 'old'
STUB_NAMES = ('NX2Saria.exe', 'NX2navi.exe')

SHELL_ID = re.compile(r'[0-9a-f]{16}')
NONCE = re.compile(r'[0-9a-f]{32}')
APP_VERSION = re.compile(r'v?[0-9]+(\.[0-9]+)*(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?')
PYTHON_STEP = re.compile(r'same|next|python\.old(-[0-9]+)?')
INTERFACE = re.compile(r'[1-9][0-9]{0,8}')
KEY = re.compile(r'[a-z][a-z0-9_]{0,31}')
VALUE = re.compile(r'[A-Za-z0-9._+-]{0,64}')


class JournalError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class Journal:
    state: str
    from_app: str
    to_app: str
    from_shell: str
    to_shell: str
    python: str
    nonce: str
    from_ui: str
    extra: tuple = ()
    stub: str = ''


@dataclasses.dataclass(frozen=True)
class Selection:
    ui: str
    reason: str
    args: tuple


@dataclasses.dataclass(frozen=True)
class Revert:
    journal: Journal
    app: str
    python: str
    shell: str
    failed: str
    problems: tuple

    @property
    def complete(self):
        return not self.problems


def shells(layout):
    return layout.root / 'shell'


def shell_dir(layout, shell_id):
    return shells(layout) / _checked(SHELL_ID, shell_id, 'shell id')


def shell_part(layout, shell_id):
    return shells(layout) / (_checked(SHELL_ID, shell_id, 'shell id') + '.part')


def shell_current_file(layout):
    return shells(layout) / 'current.txt'


def shell_previous_file(layout):
    return shells(layout) / 'previous.txt'


def shell_failed_file(layout):
    return shells(layout) / 'failed.txt'


def health_file(layout):
    return shells(layout) / 'health.json'


def interface_file(layout, shell_id):
    return shell_dir(layout, shell_id) / 'interface.txt'


def accepts_file(layout, version):
    return layout.apps / _checked(APP_VERSION, version, 'app version') / 'electron' / 'shell-accepts.txt'


def trial_file(layout):
    return layout.data / 'update-trial.txt'


def ui_file(layout):
    return layout.data / 'launcher-ui.json'


def ready_file(layout, nonce):
    return layout.data / 'ready' / _checked(NONCE, nonce, 'nonce')


def _checked(pattern, value, what):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f'not a {what}: {value!r}')
    return value


def _say(log, text):
    if log:
        log(f'activation: {text}')


def _sync_folder(folder):
    if os.name == 'nt':
        return
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def write_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    try:
        with open(tmp, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    _sync_folder(path.parent)


def _remove(path):
    path.unlink(missing_ok=True)
    _sync_folder(path.parent)


def _text(path):
    try:
        return Path(path).read_text(encoding='utf-8-sig')
    except (OSError, UnicodeDecodeError):
        return ''


def read_pointer(path):
    return (_text(path).splitlines() or [''])[0].strip()


def write_pointer(path, value):
    write_atomic(path, f'{value}\n'.encode('utf-8'))


def shell_interface(layout, shell_id):
    if not SHELL_ID.fullmatch(shell_id or ''):
        return None
    text = _text(interface_file(layout, shell_id)).strip()
    return int(text) if INTERFACE.fullmatch(text) else None


def current_shell(layout):
    shell_id = read_pointer(shell_current_file(layout))
    return shell_id if shell_interface(layout, shell_id) is not None else ''


def accepted_interfaces(layout, version):
    if not APP_VERSION.fullmatch(version or ''):
        return None
    lines = [line.strip() for line in _text(accepts_file(layout, version)).splitlines()]
    lines = [line for line in lines if line]
    if not lines or not all(INTERFACE.fullmatch(line) for line in lines):
        return None
    return tuple(int(line) for line in lines)


def failed_shells(layout):
    lines = (line.strip() for line in _text(shell_failed_file(layout)).splitlines())
    return tuple(line for line in lines if SHELL_ID.fullmatch(line))


def add_failed_shell(layout, shell_id, log=None):
    _checked(SHELL_ID, shell_id, 'shell id')
    known = failed_shells(layout)
    if shell_id in known:
        return False
    write_atomic(shell_failed_file(layout), ''.join(f'{i}\n' for i in (*known, shell_id)).encode('ascii'))
    _say(log, f'shell {shell_id} marked failed ({len(known) + 1} in failed.txt)')
    return True


def _ui_document(layout):
    try:
        text = ui_file(layout).read_text(encoding='utf-8-sig')
    except FileNotFoundError:
        return None, ''
    except (OSError, UnicodeDecodeError) as e:
        return None, f'cannot be read: {type(e).__name__}'
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None, 'is not JSON'
    if not isinstance(data, dict):
        return None, 'is not an object'
    if data.get('ui') not in UI_VALUES:
        return data, 'has no ui among ' + ', '.join(UI_VALUES)
    return data, ''


def read_ui(layout, log=None):
    data, problem = _ui_document(layout)
    if problem:
        _say(log, f'launcher-ui.json {problem}; using {DEFAULT_UI}')
        return DEFAULT_UI
    return data['ui'] if data else DEFAULT_UI


def write_ui(layout, value, log=None):
    if value not in UI_VALUES:
        raise ValueError(f'not a launcher ui: {value!r}')
    data, problem = _ui_document(layout)
    kept = {k: v for k, v in (data or {}).items() if k != 'ui'}
    write_atomic(ui_file(layout), (json.dumps({'ui': value, **kept}, indent=1) + '\n').encode('utf-8'))
    replaced = '; the file before it ' + problem if problem else ''
    _say(log, f'launcher-ui.json written ui={value} other_fields={len(kept)}{replaced}')


def _electron_arguments(args):
    rest = iter(args)
    for arg in rest:
        name, sep, value = arg.partition('=')
        if not sep and name in ELECTRON_FLAGS:
            continue
        if name not in ELECTRON_VALUE_FLAGS:
            return False
        if not sep:
            value = next(rest, '')
        if not value or value.startswith('--'):
            return False
    return True


def select_ui(argv, ui, shell_id, interface, accepts, failed):
    args = tuple(a for a in argv if a != '--tk')
    if len(args) != len(argv):
        return Selection('tk', 'flag_tk', args)
    if '--play' in args:
        return Selection('tk', 'play', args)
    if not _electron_arguments(args):
        return Selection('tk', 'argument', args)
    if ui not in UI_VALUES:
        ui = DEFAULT_UI
    if ui == 'tk':
        return Selection('tk', 'setting_tk', args)
    if not shell_id or interface is None:
        return Selection('tk', 'no_shell', args)
    if accepts is None:
        return Selection('tk', 'no_accepts', args)
    if interface not in accepts:
        return Selection('tk', 'interface', args)
    if shell_id in failed:
        return Selection('tk', 'failed', args)
    if ui == 'ask':
        return Selection('ask', 'setting_ask', args)
    return Selection('electron', 'selected', args)


def choose(layout, argv, version, log=None):
    ui = read_ui(layout, log)
    shell_id = current_shell(layout)
    interface = shell_interface(layout, shell_id)
    got = select_ui(argv, ui, shell_id, interface, accepted_interfaces(layout, version), failed_shells(layout))
    _say(log, f'start ui={got.ui} reason={got.reason} setting={ui} app={version} shell={shell_id or "none"} '
              f'interface={interface or "none"}')
    return got


def _journal_problem(j):
    checks = (('state', j.state in STATES), ('from_app', APP_VERSION.fullmatch(j.from_app)),
              ('to_app', APP_VERSION.fullmatch(j.to_app)),
              ('from_shell', not j.from_shell or SHELL_ID.fullmatch(j.from_shell)),
              ('to_shell', SHELL_ID.fullmatch(j.to_shell) if j.to_shell else not j.from_shell),
              ('python', PYTHON_STEP.fullmatch(j.python)), ('nonce', NONCE.fullmatch(j.nonce)),
              ('from_ui', j.from_ui in FROM_UIS), (STUB_KEY, j.stub in ('', STUB_OLD)))
    for key, ok in checks:
        if not ok or not VALUE.fullmatch(getattr(j, key)):
            return f'bad {key}'
    seen = {*JOURNAL_KEYS, STUB_KEY}
    for key, value in j.extra:
        if not KEY.fullmatch(key) or not VALUE.fullmatch(value) or key in seen:
            return 'bad extra key'
        seen.add(key)
    return ''


def format_journal(journal):
    problem = _journal_problem(journal)
    if problem:
        raise JournalError(problem)
    pairs = [(key, getattr(journal, key)) for key in JOURNAL_KEYS]
    pairs += [(STUB_KEY, journal.stub)] if journal.stub else []
    pairs += list(journal.extra)
    return ''.join(f'{key}={value}\n' for key, value in pairs).encode('ascii')


def parse_journal(data):
    try:
        text = data.decode('ascii')
    except UnicodeDecodeError:
        raise JournalError('not ASCII') from None
    if not text.endswith('\n'):
        raise JournalError('the last line has no newline')
    values = {}
    for number, line in enumerate(text.split('\n'), 1):
        line = line.removesuffix('\r')
        if not line:
            continue
        key, sep, value = line.partition('=')
        if not sep or not KEY.fullmatch(key) or not VALUE.fullmatch(value):
            raise JournalError(f'line {number} is not key=value')
        if key in values:
            raise JournalError(f'line {number} repeats {key}')
        values[key] = value
    missing = [key for key in JOURNAL_KEYS if key not in values]
    if missing:
        raise JournalError('no ' + ', '.join(missing))
    stub = values.pop(STUB_KEY, None)
    if stub is not None and stub != STUB_OLD:
        raise JournalError('bad stub')
    extra = tuple((k, v) for k, v in values.items() if k not in JOURNAL_KEYS)
    journal = Journal(**{key: values[key] for key in JOURNAL_KEYS}, extra=extra, stub=stub or '')
    problem = _journal_problem(journal)
    if problem:
        raise JournalError(problem)
    return journal


def read_journal(layout):
    try:
        data = trial_file(layout).read_bytes()
    except FileNotFoundError:
        return None
    return parse_journal(data)



def runtimes_to_keep(layout):
    try:
        journal = read_journal(layout)
    except (OSError, JournalError):
        return None
    if journal is None or not journal.python.startswith('python.old'):
        return set()
    return {journal.python}

def _journal_text(j):
    return (f'trial {j.nonce} state={j.state} app={j.from_app}->{j.to_app} '
            f'shell={j.from_shell or "none"}->{j.to_shell or "none"} python={j.python} from_ui={j.from_ui}'
            + (f' stub={j.stub}' if j.stub else ''))


def write_journal(layout, journal, log=None):
    write_atomic(trial_file(layout), format_journal(journal))
    _say(log, _journal_text(journal))


def stub_only(journal):
    return bool(journal.stub) and journal.from_app == journal.to_app and journal.python == 'same' \
        and journal.from_shell == journal.to_shell


def pending_stub_trial(layout):
    try:
        journal = read_journal(layout)
    except (OSError, JournalError):
        return None
    return journal if journal and journal.state == 'applied' and stub_only(journal) else None


def stale(journal, version):
    if journal.state != 'applied':
        return False
    try:
        return versions.newer(version, journal.to_app)
    except ValueError:
        return False


def settle_trial(layout, version, log=None):
    journal = read_journal(layout)
    if journal is None or not stale(journal, version):
        return journal
    what = f'trial {journal.nonce} is for app {journal.to_app}, older than {version}'
    shell_pending = journal.from_shell != journal.to_shell and journal.to_shell == current_shell(layout)
    if shell_pending or journal.stub:
        kept = dataclasses.replace(journal, from_app=version, to_app=version, python='same',
                                   from_shell=journal.from_shell if shell_pending else journal.to_shell)
        write_atomic(trial_file(layout), format_journal(kept))
        parts = ' and '.join(part for part, on in (('shell', shell_pending), ('stub', journal.stub)) if on)
        _say(log, f'{what}: kept for the {parts} alone')
        return kept
    _remove(trial_file(layout))
    _say(log, f'{what}: removed')
    return None


def settle_install(layout, version, log=None):
    waiting = layout.root / 'python.next'
    waiting_removed = waiting.exists()
    if waiting_removed:
        shutil.rmtree(waiting)
        _sync_folder(layout.root)
    touched = ()
    try:
        journal = read_journal(layout)
    except (OSError, JournalError) as e:
        trial, nonce, why = 'unreadable', '', f' ({type(e).__name__})'
    else:
        trial, nonce, why = 'none', '', ''
        if journal is not None:
            nonce = journal.nonce
            pending = journal.from_shell != journal.to_shell
            if journal.state == 'applying':
                if pending:
                    _revert_shell(layout, journal)
                    touched = ('shell',)
                _remove(trial_file(layout))
                trial, touched = 'dropped', (*touched, 'data/update-trial.txt')
            elif pending and journal.to_shell == current_shell(layout):
                kept = dataclasses.replace(journal, from_app=version, to_app=version, python='same', stub='')
                trial = 'left'
                if kept != journal:
                    write_atomic(trial_file(layout), format_journal(kept))
                    trial, touched = 'narrowed', ('data/update-trial.txt',)
            else:
                _remove(trial_file(layout))
                trial, touched = 'dropped', ('data/update-trial.txt',)
    if trial == 'none' and not waiting_removed:
        return trial, touched
    said = {'none': 'no trial', 'unreadable': f'update-trial.txt cannot be used{why}, left for the start script',
            'left': f'trial {nonce} stays, for the shell alone',
            'narrowed': f'trial {nonce} narrowed to the shell alone',
            'dropped': f'trial {nonce} dropped'}[trial]
    _say(log, f'install of app {version} replaced app and runtime: python.next '
              f'{"removed" if waiting_removed else "not there"}, {said}')
    return trial, touched


def apply_blocked(layout, version=''):
    if not trial_file(layout).exists() or pending_stub_trial(layout) is not None:
        return False
    try:
        journal = read_journal(layout)
    except (OSError, JournalError):
        return True
    return journal is not None and not stale(journal, version)


def update_wait(layout, version, log=None):
    try:
        journal = settle_trial(layout, version, log)
    except (OSError, JournalError) as e:
        return f'update-trial.txt cannot be used: {e}'
    if journal is None or (journal.state == 'applied' and not core_pending(journal)):
        return ''
    return (f'update trial {journal.nonce} is pending (state={journal.state} '
            f'app={journal.from_app}->{journal.to_app} python={journal.python}'
            + (f' stub={journal.stub}' if journal.stub else '') + ')')


def begin_trial(layout, journal, log=None):
    if trial_file(layout).exists():
        try:
            found = read_journal(layout)
        except (OSError, JournalError):
            found = None
        carried = pending_stub_trial(layout)
        if carried is not None:
            journal = dataclasses.replace(journal, stub=carried.stub)
            _say(log, f'trial {journal.nonce} takes over the stub of trial {carried.nonce}')
        elif found is not None and stale(found, journal.from_app):
            kept = settle_trial(layout, journal.from_app, log)
            journal = dataclasses.replace(journal, stub=found.stub)
            back = ''
            if kept is not None and kept.from_shell != kept.to_shell and kept.to_shell == journal.from_shell:
                journal = dataclasses.replace(journal, from_shell=kept.from_shell)
                back = f', a revert goes back to shell {kept.from_shell or "none"}'
            _say(log, f'trial {found.nonce} for app {found.to_app} is older than {journal.from_app}: replaced{back}')
        else:
            raise JournalError('a trial is already pending')
    write_journal(layout, journal, log)
    return journal


def drop_journal(layout, log=None):
    _remove(trial_file(layout))
    _say(log, 'update-trial.txt removed')


def stub_file(layout, name, suffix=''):
    return layout.root / (name + suffix)


def drop_old_stubs(layout, log=None):
    removed, kept = 0, 0
    for name in STUB_NAMES:
        old = stub_file(layout, name, '.old')
        if not old.is_file():
            continue
        try:
            _remove(old)
            removed += 1
        except OSError:
            kept += 1
    if removed or kept:
        _say(log, f'old stubs removed={removed} kept={kept}')


def usable_shell(layout, version):
    shell_id = current_shell(layout)
    accepts = accepted_interfaces(layout, version)
    if not shell_id or accepts is None or shell_interface(layout, shell_id) not in accepts:
        return ''
    return '' if shell_id in failed_shells(layout) else shell_id


def arm_shell_trial(layout, version, log=None):
    shell_id = usable_shell(layout, version)
    if not shell_id:
        _say(log, 'no shell trial: no usable shell')
        return ''
    known, streak = read_health(layout, log)
    if known == shell_id and streak:
        _say(log, f'no shell trial: shell {shell_id} started before, streak={streak}')
        return ''
    pending = settle_trial(layout, version, log)
    if pending is not None and pending_stub_trial(layout) is None:
        _say(log, f'no new shell trial: trial {pending.nonce} is pending')
        return ''
    previous = read_pointer(shell_previous_file(layout))
    if previous == shell_id or previous in failed_shells(layout) or shell_interface(layout, previous) is None:
        previous = ''
    nonce = new_nonce()
    begin_trial(layout, Journal(state='applied', from_app=version, to_app=version, from_shell=previous,
                                to_shell=shell_id, python='same', nonce=nonce, from_ui='tk'), log)
    return nonce


def tk_shell_trial(journal):
    return (journal is not None and journal.state == 'applied' and journal.from_ui == 'tk'
            and journal.from_app == journal.to_app and journal.python == 'same'
            and journal.from_shell != journal.to_shell)


def drop_shell_trial(layout, version, log=None):
    journal = settle_trial(layout, version, log)
    if not tk_shell_trial(journal):
        return False
    if journal.stub:
        write_atomic(trial_file(layout), format_journal(dataclasses.replace(journal, from_shell=journal.to_shell)))
    else:
        _remove(trial_file(layout))
    _say(log, f'trial {journal.nonce} dropped: the new launcher was not chosen'
              + (' (the stub stays on trial)' if journal.stub else ''))
    return True


def choose_ui(layout, value, version, log=None):
    if value not in ('auto', 'tk'):
        raise ValueError(f'not a launcher choice: {value!r}')
    if value == 'auto':
        arm_shell_trial(layout, version, log)
        write_ui(layout, value, log)
    else:
        write_ui(layout, value, log)
        drop_shell_trial(layout, version, log)


def adopt_shell(layout, shell_id, version, log=None):
    _checked(SHELL_ID, shell_id, 'shell id')
    journal = settle_trial(layout, version, log)
    if journal is not None and pending_stub_trial(layout) is None:
        if journal.state != 'applied' or core_pending(journal) or journal.to_shell == usable_shell(layout, version):
            _say(log, f'shell {shell_id} not made current: trial {journal.nonce} is pending')
            return False
        _remove(trial_file(layout))
        _say(log, f'trial {journal.nonce} dropped: its shell cannot start with app {version}')
    old = current_shell(layout)
    if old and old != shell_id:
        write_pointer(shell_previous_file(layout), old)
    write_pointer(shell_current_file(layout), shell_id)
    _say(log, f'shell {shell_id} is current (was {old or "none"})')
    if read_ui(layout, log) == 'auto':
        arm_shell_trial(layout, version, log)
    return True


def new_nonce():
    return secrets.token_hex(16)


def ready_confirmed(layout, nonce):
    return ready_file(layout, nonce).is_file()


def commit(layout, nonce, log=None):
    try:
        journal = read_journal(layout)
    except (JournalError, OSError) as e:
        _say(log, f'trial {nonce} not committed: update-trial.txt: {e}')
        return False
    if journal is None or journal.nonce != nonce or journal.state != 'applied':
        found = 'no journal' if journal is None else f'the journal is {journal.nonce} state={journal.state}'
        _say(log, f'trial {nonce} not committed: {found}')
        return False
    _remove(trial_file(layout))
    _say(log, f'trial {nonce} committed app={journal.to_app} shell={journal.to_shell or "none"}')
    if journal.stub:
        drop_old_stubs(layout, log)
    return True


def core_pending(journal):
    return journal.from_app != journal.to_app or journal.python != 'same' or bool(journal.stub)


def confirm_core(layout, nonce, log=None):
    try:
        journal = read_journal(layout)
    except (JournalError, OSError) as e:
        _say(log, f'trial {nonce} not confirmed by Tk: update-trial.txt: {e}')
        return ''
    if journal is None or journal.nonce != nonce or journal.state != 'applied':
        found = 'no journal' if journal is None else f'the journal is {journal.nonce} state={journal.state}'
        _say(log, f'trial {nonce} not confirmed by Tk: {found}')
        return ''
    if not core_pending(journal):
        return ''
    if (layout.root / 'python.next').exists():
        _say(log, f'trial {nonce} not confirmed by Tk: python.next is waiting')
        return ''
    kept = (f'app={journal.from_app}->{journal.to_app} python={journal.python}'
            + (f' stub={journal.stub}' if journal.stub else ''))
    if journal.from_shell == journal.to_shell:
        _remove(trial_file(layout))
        _say(log, f'trial {nonce} confirmed by Tk, nothing pending {kept}')
        result = 'committed'
    else:
        confirmed = dataclasses.replace(journal, from_app=journal.to_app, python='same', stub='')
        write_atomic(trial_file(layout), format_journal(confirmed))
        _say(log, f'trial {nonce} app confirmed by Tk, shell pending {kept} '
                  f'shell={journal.from_shell or "none"}->{journal.to_shell}')
        result = 'confirmed'
    if journal.stub:
        drop_old_stubs(layout, log)
    return result


def _revert_app(layout, journal):
    if journal.from_app == journal.to_app:
        return 'kept'
    if not (layout.apps / journal.from_app / 'launcher' / 'start.pyw').is_file():
        return 'missing'
    write_pointer(layout.apps / 'current.txt', journal.from_app)
    _remove(layout.apps / 'previous.txt')
    return 'restored'


def _revert_python(layout, step):
    if step == 'same':
        return 'kept'
    result = 'unchanged'
    old = layout.root / step
    if step != 'next' and old.is_dir():
        live = layout.python
        if live.exists():
            failed = layout.root / 'python.failed'
            shutil.rmtree(failed, ignore_errors=True)
            if failed.exists():
                failed = layout.root / f'python.failed-{time.time_ns()}'
            os.replace(live, failed)
        os.replace(old, live)
        result = 'restored'
    waiting = layout.root / 'python.next'
    if waiting.exists():
        shutil.rmtree(waiting)
        if result == 'unchanged':
            result = 'dropped'
    _sync_folder(layout.root)
    return result


def _revert_shell(layout, journal):
    if journal.from_shell == journal.to_shell:
        return 'kept'
    if journal.from_shell:
        write_pointer(shell_current_file(layout), journal.from_shell)
    else:
        _remove(shell_current_file(layout))
    _remove(shell_previous_file(layout))
    return 'restored'


def _revert_stub(layout, journal):
    if not journal.stub:
        return 'kept'
    suffix = '.failed' if journal.state == 'applied' and stub_only(journal) else '.new'
    result = 'unchanged'
    for name in STUB_NAMES:
        live, old = stub_file(layout, name), stub_file(layout, name, '.old')
        if not old.is_file():
            continue
        aside = stub_file(layout, name, suffix)
        if live.exists():
            os.replace(live, aside)
        try:
            os.replace(old, live)
        except OSError:
            if aside.exists() and not live.exists():
                os.replace(aside, live)
            raise
        result = 'restored'
    _sync_folder(layout.root)
    return result


def revert(layout, reason, log=None):
    journal = read_journal(layout)
    if journal is None:
        return None
    problems = []

    def step(name, action):
        try:
            return action()
        except OSError as e:
            problems.append(f'{name}: {e}')
            return 'failed'

    failed = ''
    if journal.state == 'applied':
        if journal.to_shell and journal.to_shell != journal.from_shell:
            failed = journal.to_shell
            step('failed.txt', lambda: add_failed_shell(layout, journal.to_shell, log))
        step('journal', lambda: write_journal(layout, dataclasses.replace(journal, state='applying'), log))
    app = step('app', lambda: _revert_app(layout, journal))
    python = step('python', lambda: _revert_python(layout, journal.python))
    shell = step('shell', lambda: _revert_shell(layout, journal))
    stub = step('stub', lambda: _revert_stub(layout, journal))
    if not problems:
        step('journal', lambda: _remove(trial_file(layout)))
    _say(log, f'trial {journal.nonce} rolled back reason={reason} app={journal.from_app}<-{journal.to_app}:{app} '
              f'python={python} shell={journal.from_shell or "none"}<-{journal.to_shell or "none"}:{shell} '
              f'failed={failed or "none"}' + (f' stub={stub}' if journal.stub else ''))
    if problems:
        _say(log, f'trial {journal.nonce} rollback incomplete, journal kept for the next start: '
                  + '; '.join(problems))
    return Revert(journal, app, python, shell, failed, tuple(problems))


def recover_at_start(layout, log=None):
    try:
        journal = read_journal(layout)
    except JournalError as e:
        path = trial_file(layout)
        os.replace(path, path.with_name(path.name + '.bad'))
        _say(log, f'update-trial.txt is invalid ({e}); set aside as update-trial.txt.bad')
        return 'invalid', None
    if journal is None:
        return 'none', None
    if journal.state == 'applied':
        return 'trial', journal
    done = revert(layout, 'applying', log)
    return ('reverted' if done.complete else 'incomplete'), journal


def read_health(layout, log=None):
    path = health_file(layout)
    if not path.exists():
        return '', 0
    try:
        data = json.loads(_text(path))
        shell_id, streak = data['shell'], data['streak']
        if not SHELL_ID.fullmatch(shell_id) or type(streak) is not int or streak < 0:
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError):
        _say(log, 'health.json is invalid; the streak starts again')
        return '', 0
    return shell_id, streak


def record_shell_start(layout, shell_id, confirmed, log=None):
    _checked(SHELL_ID, shell_id, 'shell id')
    known, streak = read_health(layout, log)
    streak = (streak + 1 if known == shell_id else 1) if confirmed else 0
    streak = min(streak, HEALTHY_STARTS)
    write_atomic(health_file(layout), (json.dumps({'shell': shell_id, 'streak': streak}) + '\n').encode('ascii'))
    _say(log, f'shell {shell_id} start confirmed={"yes" if confirmed else "no"} streak={streak}/{HEALTHY_STARTS}')
    return streak


def prunable_previous_shell(layout):
    current = current_shell(layout)
    previous = read_pointer(shell_previous_file(layout))
    if not current or not SHELL_ID.fullmatch(previous) or previous == current or trial_file(layout).exists():
        return ''
    shell_id, streak = read_health(layout)
    return previous if shell_id == current and streak >= HEALTHY_STARTS else ''
