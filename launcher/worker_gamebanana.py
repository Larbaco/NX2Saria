import os
import threading
import time
import urllib.parse

from . import gamebanana, jobs, mod_install, mod_layout, mods
from .context import shorten_always

API_ENV = 'NX2SARIA_GAMEBANANA_URL'
LOOPBACK = ('127.0.0.1', 'localhost', '::1')
KEPT_PAGES = 4
MAX_LINES = 10
CHECKED_MODS = 64
CHECK_SECONDS = 120
OFFERED_FILES = 8
UPDATE_KINDS = {'new file': 'new_file', 'changed': 'changed', 'choose': 'choose', 'gone': 'gone',
                'no files': 'no_files'}


def text(value, units):
    return str(value or '').encode('utf-16-le', 'replace')[:units * 2].decode('utf-16-le', 'ignore')


def override():
    value = (os.environ.get(API_ENV) or '').strip()
    if not value:
        return None
    parts = urllib.parse.urlsplit(value)
    if parts.scheme not in ('http', 'https') or (parts.hostname or '').lower() not in LOOPBACK:
        return None
    return value if value.endswith('/') else value + '/', frozenset((parts.hostname.lower(),))


def file_view(f):
    return {'id': f.id, 'name': text(f.name, 200), 'size': f.size, 'version': text(f.version, 60),
            'added': f.added or None, 'description': text(f.description, 600),
            'checked_ok': gamebanana.checked_ok(f), 'checked': [text(c, 60) or None for c in f.checked]}


def page_view(page):
    return {'id': page.id, 'name': text(page.name, 200), 'author': text(page.author, 100),
            'version': text(page.version, 60), 'updated': page.updated or None, 'url': text(page.page, 300),
            'gone': page.gone, 'rated': page.rated, 'elsewhere': page.elsewhere,
            'files': [file_view(f) for f in page.files]}


def layout_view(file_id, layout):
    return {'file_id': file_id,
            'roots': [{'path': text(r.path, 300), 'name': text(r.name, 200), 'what': mod_layout.what(r),
                       'has_code': mod_layout.has_code(r)} for r in layout.roots],
            'programs': len(layout.programs)}


def offered_view(update, f):
    return {'id': f.id, 'label': text(f.description or f.version or f.name, 60),
            'version': text(f.version or update.page.version, 40), 'size': f.size,
            'checked': [text(c, 40) or None for c in f.checked]}


def update_view(update):
    return {'why': UPDATE_KINDS[update.why], 'author': text(update.page.author, 60), 'url': text(update.page.page, 120),
            'files': [offered_view(update, f) for f in update.files[:OFFERED_FILES]]}


def same_source(update, mod_folder):
    now = mod_install.source_of(mod_folder)
    return bool(now) and all(now.get(k) == update.source.get(k) for k in ('mod', 'file', 'md5'))


class Bounded:
    def __init__(self, ctx, client, stop):
        self.ctx, self.client, self.stop = ctx, client, stop
        self.asked = set()
        self.deadline = time.monotonic() + CHECK_SECONDS
        self.said = False

    def mod(self, mod_id):
        late = time.monotonic() >= self.deadline
        full = mod_id not in self.asked and len(self.asked) >= CHECKED_MODS
        if self.stop.is_set() or late or full:
            if not self.said:
                self.said = True
                why = 'the worker is leaving' if self.stop.is_set() else 'the time limit' if late else 'the page limit'
                self.ctx.log(f'mods: gamebanana: the update check stopped asking after {len(self.asked)} page(s): {why}')
            raise gamebanana.GameBananaError('not asked')
        self.asked.add(mod_id)
        return self.client.mod(mod_id)


def brings_new_code(folder, roots):
    if not any(mod_layout.has_code(r) for r in roots):
        return False
    try:
        installed = mod_layout.classify(mod_install.tree_names(folder)).roots
    except OSError:
        return True
    return not any(mod_layout.has_code(r) for r in installed)


class Bench:
    def __init__(self, ctx):
        self.thread = None
        self.ctx = ctx
        self.pages = {}
        self.layouts = {}
        self.busy = False
        self.lines = {}
        self.client = None
        self.hosts = None
        self.updates = {}
        self.checked = False
        self.check_thread = None
        self.stop = threading.Event()

    def say(self, key, line):
        count = self.lines.get(key, 0)
        self.lines[key] = count + 1
        if count < MAX_LINES:
            self.ctx.log(f'mods: gamebanana: {line}')
        elif count == MAX_LINES:
            self.ctx.log(f'mods: gamebanana: further {key} lines suppressed')

    def api(self):
        if self.client is None:
            found = override()
            options = {}
            if found:
                options = {'api': found[0], 'hosts': found[1]}
                self.hosts = found[1]
                self.ctx.log(f'mods: gamebanana: test server in use ({found[0]})')
            self.client = gamebanana.Client(version=self.ctx.version, log=self.ctx.log, **options)
        return self.client

    def remember(self, page, layouts):
        self.pages.pop(page.id, None)
        self.pages[page.id] = page
        while len(self.pages) > KEPT_PAGES:
            del self.pages[next(iter(self.pages))]
        self.layouts.update(layouts)

    def find(self, mod_id, file_id):
        page = self.pages.get(mod_id) if type(mod_id) is int else None
        file = next((f for f in page.files if f.id == file_id), None) if page and type(file_id) is int else None
        return page, file

    def lookup_work(self, mod_id, ref_file):
        client = self.api()

        def work():
            try:
                page = client.mod(mod_id)
                index = next((i for i, f in enumerate(page.files) if f.id == ref_file), 0)
                layout = mod_layout.classify(client.file_list(page.files[index].id)) if page.files else None
                return 'ok', page, index, layout
            except gamebanana.GameBananaError as e:
                return 'error', text(shorten_always(str(e)), 300)
            except Exception as e:
                self.ctx.log(f'mods: gamebanana: lookup failed ({type(e).__name__})')
                return 'error', f'GameBanana could not be asked ({type(e).__name__})'
        return work

    def file_work(self, file_id):
        client = self.api()

        def work():
            try:
                return 'ok', mod_layout.classify(client.file_list(file_id))
            except gamebanana.GameBananaError as e:
                return 'error', text(shorten_always(str(e)), 300)
            except Exception as e:
                self.ctx.log(f'mods: gamebanana: file read failed ({type(e).__name__})')
                return 'error', f'GameBanana could not be asked ({type(e).__name__})'
        return work

    def run(self, work, requests, tag):
        self.busy = True

        def go():
            requests.put(('gb_done', (tag, work())))
        self.thread = threading.Thread(target=go, daemon=True)
        self.thread.start()

    def finish_lookup(self, got):
        self.busy = False
        if got[0] != 'ok':
            self.say('lookup', got[1])
            return {'status': 'error', 'message': got[1]}
        _, page, index, layout = got
        layouts = {page.files[index].id: layout} if layout is not None else {}
        self.remember(page, layouts)
        self.say('lookup', f'mod {page.id} looked up: {len(page.files)} file(s)')
        return {'status': 'ok', 'page': page_view(page), 'file_index': index,
                'layout': layout_view(page.files[index].id, layout) if layout is not None else None}

    def finish_file(self, file_id, got):
        self.busy = False
        if got[0] != 'ok':
            self.say('file', got[1])
            return {'status': 'error', 'message': got[1]}
        self.layouts[file_id] = got[1]
        return {'status': 'ok', 'layout': layout_view(file_id, got[1])}

    def install_check(self, request):
        page, file = self.find(request.get('mod_id'), request.get('file_id'))
        chosen = request.get('chosen')
        if page is None or file is None:
            return {'status': 'refused', 'reason': 'not_looked_up'}
        if page.gone:
            return {'status': 'refused', 'reason': 'gone'}
        layout = self.layouts.get(file.id)
        if layout is None:
            return {'status': 'refused', 'reason': 'not_read'}
        if not layout.roots:
            return {'status': 'refused', 'reason': 'nothing_to_add'}
        if (not isinstance(chosen, list) or not chosen or len(chosen) > len(layout.roots) or
                any(not isinstance(p, str) for p in chosen) or len(set(chosen)) != len(chosen)):
            return {'status': 'refused', 'reason': 'no_choice'}
        roots = {r.path: r for r in layout.roots}
        if any(p not in roots for p in chosen):
            return {'status': 'refused', 'reason': 'no_choice'}
        try:
            mod_install.archive_suffix(file)
        except mod_install.InstallError as e:
            return {'status': 'refused', 'reason': 'not_archive', 'detail': text(str(e), 200)}
        reasons = []
        if any(mod_layout.has_code(roots[p]) for p in chosen):
            reasons.append('code')
        if not gamebanana.checked_ok(file):
            reasons.append('unchecked')
        return {'status': 'ok', 'page': page, 'file': file, 'chosen': [p for p in chosen], 'reasons': reasons}

    def check_updates(self, game, requests):
        if self.checked:
            return
        try:
            if not any(mod_install.source_of(m.path) for m in mods.scan(game, details=False)):
                return
        except OSError:
            return
        self.checked = True
        client = Bounded(self.ctx, self.api(), self.stop)

        def go():
            try:
                got = 'ok', mod_install.check_updates(self.ctx, game, client)
            except Exception as e:
                got = 'error', f'{type(e).__name__}: {shorten_always(str(e))}'
            requests.put(('gb_updates', got))
        self.check_thread = threading.Thread(target=go, daemon=True)
        self.check_thread.start()

    def finish_updates(self, got):
        if got[0] != 'ok':
            self.ctx.log(f'mods: gamebanana: the update check stopped: {got[1]}')
            return None
        self.updates = {u.name: u for u in got[1] if u.why in UPDATE_KINDS and u.page is not None}
        return len(self.updates)

    def annotate(self, game, view):
        if not self.updates:
            return view
        folder = mods.mods_dir(game)
        for item in view['items']:
            update = self.updates.get(item['name'])
            if update and same_source(update, folder / item['name']):
                item['update'] = update_view(update)
        return view

    def offer(self, game, name, file_id):
        update = self.updates.get(name) if isinstance(name, str) else None
        if update is None or type(file_id) is not int or not same_source(update, mods.mods_dir(game) / name):
            return {'status': 'refused', 'reason': 'not_offered'}
        file = next((f for f in update.files if f.id == file_id), None)
        if file is None:
            return {'status': 'refused', 'reason': 'not_offered'}
        if update.page.gone:
            return {'status': 'refused', 'reason': 'gone'}
        try:
            mod_install.archive_suffix(file)
        except mod_install.InstallError as e:
            return {'status': 'refused', 'reason': 'not_archive', 'detail': text(str(e), 200)}
        return {'status': 'ok', 'update': update, 'name': name, 'page': update.page, 'file': file,
                'folder': mods.mods_dir(game) / name}

    def update_check(self, offered):
        update, file = offered['update'], offered['file']
        layout = self.layouts[file.id]
        root = mod_install.match_root(layout, update.source.get('variant', ''))
        roots = [root] if root is not None else layout.roots
        reasons = []
        if brings_new_code(offered['folder'], roots):
            reasons.append('code')
        if not gamebanana.checked_ok(file):
            reasons.append('unchecked')
        return {**offered, 'reasons': reasons}

    def update_job(self, ctx, game, checked):
        return jobs.ModUpdateJob(ctx, game, checked['name'], checked['page'], checked['file'], hosts=self.hosts)

    def install_job(self, ctx, game, checked):
        return jobs.ModInstallJob(ctx, game, checked['page'], checked['file'], checked['chosen'], hosts=self.hosts)
