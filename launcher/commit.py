import math
from collections import namedtuple
import os

from . import gameini, winsys

MemoryRequest = namedtuple('MemoryRequest', 'remaining need unbounded ram commit', defaults=(None, True))


DEFAULT_MEM_NEED_MB = 24576
RAM_MIN_MB = 10240
DONT_WARN = ("Don't warn me again: turn off Warn About Low Commit in launcher Settings, or set mem_need_mb = 0 "
             'in nx2saria.ini.')


def game_commit_need(game_dir):
    value = os.environ.get('NX2SARIA_MEM_NEED_MB', os.environ.get('NX2NAVI_MEM_NEED_MB'))
    if value is None:
        try:
            value = gameini.get(game_dir, 'MEM_NEED_MB', choices=True)
        except OSError:
            value = ''
    if not value:
        return DEFAULT_MEM_NEED_MB
    try:
        need = float(value)
    except ValueError:
        return 0
    return 0 if math.isnan(need) else need


def needs_commit_warning(remaining, need):
    return need > 0 and remaining < need


def commit_warning(remaining, need):
    if not needs_commit_warning(remaining, need):
        return ''
    return (f'Windows has {int(remaining)} MiB of committed memory left (RAM plus page file). '
            f'The game typically needs about {need:g} MiB while you play.\n\n'
            f'{winsys.WINDOWS_LOW_COMMIT_ADVICE}\n'
            f'{DONT_WARN}\n\nPlay anyway?')


def ram_short(ram):
    return 0 < (ram or 0) < RAM_MIN_MB


def ram_warning(ram):
    if not ram_short(ram):
        return ''
    return (f'This PC has {ram / 1024:.1f} GB of RAM. The game keeps about 12 GB in RAM while you play. In the '
            "game's session reports, three in four sessions on PCs with about 8 GB did not end normally, most often "
            'because the graphics card was lost; on PCs with 12 or 16 GB about four in five did. Closing other '
            'programs helps; more RAM is what fixes it.')


def linux_ram_mb():
    try:
        with open('/proc/meminfo', encoding='ascii') as f:
            for line in f:
                if line.startswith('MemTotal:'):
                    return int(line.split()[1]) / 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def fatal_summary(fatal):
    names = {1455: 'ERROR_COMMITMENT_LIMIT', 8: 'ERROR_NOT_ENOUGH_MEMORY', 1450: 'ERROR_NO_SYSTEM_RESOURCES'}
    for code, name in names.items():
        if f'Win32 {code} ({name})' in fatal:
            return (f'Windows ran out of memory it can promise (RAM plus page file), Win32 {code} {name}. '
                    'Close memory-heavy programs; turn on or enlarge the page file (fixed 32768 MB for 16 GB RAM), '
                    'then restart Windows.')
    return ''


def set_warning_enabled(settings, enabled, log):
    settings['warn_low_commit'] = bool(enabled)
    settings.save()
    log(f'launcher setting: warn_low_commit = {int(bool(enabled))}')


def play_memory_request(game_dir, log, settings=None):
    try:
        info = winsys.system_commit_info()
    except (AttributeError, OSError) as e:
        log(f'play memory: commit check unavailable ({e}); continuing')
        return None
    if info is None:
        ram = linux_ram_mb() if os.name != 'nt' else 0
        if ram_short(ram):
            log(f'play memory: {ram:.1f} MiB RAM, below the {RAM_MIN_MB} MiB the game needs in play (log only here)')
        return None
    used, limit, ram = info
    remaining = max(0, limit - used)
    need = game_commit_need(game_dir)
    warning = commit_warning(remaining, need)
    try:
        page_file_managed = winsys.page_file_is_system_managed()
    except (AttributeError, OSError) as e:
        page_file_managed = None
        log(f'play memory: page-file mode unavailable ({e})')
    warning_enabled = settings is None or settings.get('warn_low_commit', True)
    should_warn = warning and page_file_managed is False and warning_enabled
    if need <= 0:
        status = 'disabled by mem_need_mb'
    elif page_file_managed is True:
        status = 'system-managed page file; log only'
    elif page_file_managed is None:
        status = 'page-file mode unknown; log only'
    elif not warning_enabled:
        status = 'disabled in launcher Settings'
    else:
        status = 'warning' if warning else 'enough'
    short = ram_short(ram) and warning_enabled and need > 0
    if ram_short(ram):
        status += f'; RAM below the {RAM_MIN_MB} MiB the game needs in play, ' + ('asked' if short else 'not shown')
    log(f'play memory: commit {used:.1f} of {limit:.1f} MiB used, {remaining:.1f} MiB left, '
        f'{ram:.1f} MiB RAM, game estimate {need:g} MiB, page file '
        f'{"system-managed" if page_file_managed is True else "fixed or off" if page_file_managed is False else "unknown"} '
        f'({status})')
    if not should_warn and not short:
        return None
    return MemoryRequest(remaining, None if math.isinf(need) else need, math.isinf(need), ram if short else None,
                         bool(should_warn))


def play_memory_warning(request):
    commit_text = commit_warning(request.remaining, float('inf') if request.unbounded else request.need) \
        if request.commit else ''
    ram_text = ram_warning(request.ram) if request.ram else ''
    if not ram_text:
        return commit_text
    if commit_text:
        return f'{ram_text}\n\n{commit_text}'
    return f'{ram_text}\n\n{DONT_WARN}\n\nPlay anyway?'


def play_memory_response(log, play=None, error=None):
    if error is not None:
        log(f'play memory: warning dialog unavailable ({error}); continuing')
        return True
    log('play memory: player chose to play anyway' if play else 'play memory: player cancelled')
    return play


def confirm_play_memory(game_dir, log, root=None, settings=None):
    request = play_memory_request(game_dir, log, settings)
    if request is None:
        return True
    try:
        play = winsys.confirm_play(play_memory_warning(request), root)
    except (AttributeError, OSError) as e:
        return play_memory_response(log, error=e)
    return play_memory_response(log, play=play)
