import os
import threading
import urllib.parse

from . import gamebanana, jobs, mod_install, mod_layout
from .context import shorten_always

API_ENV = 'NX2SARIA_GAMEBANANA_URL'
LOOPBACK = ('127.0.0.1', 'localhost', '::1')
KEPT_PAGES = 4
MAX_LINES = 10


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

    def install_job(self, ctx, game, checked):
        return jobs.ModInstallJob(ctx, game, checked['page'], checked['file'], checked['chosen'], hosts=self.hosts)
