import os
import sys
import time

from . import activation, build, build_recovery, jobs, updater, versions

CAPABILITY = 'apply_update'
LOCK_WAIT = 20.0
STARTUP_LIMIT = 120.0
START_KEYS = ('continue_update', 'rolled_back')


def version_argument(value):
    if isinstance(value, str) and len(value) <= 64 and activation.APP_VERSION.fullmatch(value):
        return value
    return None


def start_arguments(request, args):
    found, invalid = {}, []
    for key in START_KEYS:
        raw = request.get(key)
        if raw is None:
            raw = getattr(args, key)
        found[key] = version_argument(raw)
        if raw is not None and found[key] is None:
            invalid.append(key)
    return found, invalid


def unavailable_reason(layout):
    if layout.dev:
        return 'development'
    return '' if os.environ.get('NX2SARIA_ENTRY') else 'no NX2SARIA_ENTRY'


class WorkerUpdate(jobs.BackgroundUpdate):
    def __init__(self, ctx):
        super().__init__(ctx, lambda args: True, enabled=not unavailable_reason(ctx.layout))
        self.release = None
        self.applied = None
        self.wanted = ''
        self.why = ''
        self.refused = None
        self.failed = ''
        self.deadline = None
        self.started = time.monotonic()
        self.marker = os.environ.get('NX2SARIA_READY_FILE', '')
        self.health = self._health()

    def _health(self):
        try:
            info = activation.health_file(self.ctx.layout).stat()
        except OSError:
            return None
        return info.st_ino, info.st_mtime_ns, info.st_size

    def _confirmed(self):
        up = bool(self.marker and os.path.isfile(self.marker)) or self._health() != self.health
        return up and not activation.trial_file(self.ctx.layout).exists()

    def active(self):
        return self.deadline is not None or bool(self.job and not getattr(self.job, 'seen', False))

    def trial_wait(self):
        return ''

    def checked(self):
        super().checked()
        self.failed = ''

    def refuse(self, ver, reason):
        if self.refused != (ver, reason):
            self.refused = (ver, reason)
            self.ctx.log(f'update: apply {ver} refused: {reason}')
        return reason

    def block(self, game, running, busy, locked):
        if not locked or busy:
            return 'busy'
        layout = self.ctx.layout
        if build_recovery.blocked(layout) or activation.apply_blocked(layout, updater.current(layout)):
            return 'recovery_pending'
        if running or (game and build.game_running(game)):
            return 'game_running'
        return ''

    def switch(self, ver):
        layout = self.ctx.layout
        if self.why:
            self.ctx.log(f'update: auto install {ver} (why={self.why})')
        if sys.platform.startswith('linux') and updater.runtime_moves(layout, updater.staged_info(layout, ver) or {}):
            from .platform.linux import refresh_installed_wrapper
            refresh_installed_wrapper(layout.root, layout.app)
        journal = updater.install_staged(layout, ver, log=self.ctx.log, defer_runtime=True)
        self.applied = {'version': ver, 'old': journal.from_app, 'nonce': journal.nonce}
        self.ctx.log(f'update: applied {ver} from={journal.from_app} '
                     f'shell={journal.from_shell or "none"}->{journal.to_shell or "none"} '
                     f'python={journal.python} trial={journal.nonce}')

    def request(self, version, game, running, busy, locked):
        if not self.enabled:
            self.refuse(version, 'unavailable')
            return 'unavailable'
        reason = self.block(game, running, busy, locked)
        if reason:
            return self.refuse(version, reason)
        ready = self.ready(self.release)
        if self.staging():
            if version not in (self.job.ver, ready and ready['version']):
                return self.refuse(version, 'not_staged')
            self.asked, self.wanted = True, version
            self.ctx.log(f'update: apply {version} waits for the download of {self.job.ver}')
            return 'waiting'
        if not ready or ready['version'] != version:
            return self.refuse(version, 'not_staged')
        self.install(game, self.release, 'selected', asked=True)
        return 'applied' if self.applied else 'failed'

    def finish_asked(self, game, running, busy, locked):
        if not self.asked or self.staging() or self.applied:
            return ''
        ready = self.ready(self.release)
        if not ready or versions.newer(self.wanted, ready['version']):
            self.asked = False
            self.ctx.log(f'update: apply {self.wanted} refused: not_staged')
            return 'stage_failed'
        reason = self.block(game, running, busy, locked)
        if reason:
            self.refuse(ready['version'], reason)
            return ''
        if self.install(game, self.release, 'the download finished', asked=True):
            return ''
        self.asked = False
        return 'apply_failed'

    def auto(self, why, game, running, busy, locked):
        if not self.enabled or self.applied or not self.ctx.settings.get('auto_install'):
            return
        ready = self.ready(self.release)
        if not ready or ready['version'] == self.failed or (why == 'startup' and not build.installed(game)):
            return
        if why == 'minute' and not self.waiting:
            return
        reason = self.block(game, running, busy, locked)
        if reason:
            if not self.waiting:
                self.ctx.log(f'update: auto install {ready["version"]} waits: {reason} (why={why})')
            self.waiting = True
            self.refuse(ready['version'], reason)
            return
        self.why, self.error = why, ''
        try:
            self.install(game, self.release, why)
        finally:
            self.why = ''
        if self.error:
            self.failed = ready['version']

    def trigger(self, why, **state):
        if self.asked:
            return self.finish_asked(**state)
        self.auto(why, **state)
        return ''

    def expect_start(self):
        if self.enabled:
            self.deadline = time.monotonic() + STARTUP_LIMIT

    def startup(self, **state):
        if self.deadline is None:
            return
        if self._confirmed():
            self.deadline = None
            ready = self.ready(self.release)
            self.ctx.log(f'update: start confirmed after {int((time.monotonic() - self.started) * 1000)} ms, '
                         f'auto_install={"on" if self.ctx.settings.get("auto_install") else "off"} '
                         f'staged={ready["version"] if ready else "none"}')
            self.auto('startup', **state)
        elif time.monotonic() >= self.deadline:
            self.deadline = None
            self.ctx.log(f'update: no auto install at startup: the start was not confirmed in {STARTUP_LIMIT:.0f} s')

    def stop(self):
        if not self.staging():
            return None
        self.job.cancel()
        return self.job.thread
