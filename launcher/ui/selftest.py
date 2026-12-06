import os
import subprocess
import sys
import time
from pathlib import Path

from .. import feed, jobs, versions


def grab_gdi(x, y, w, h, path):
    import ctypes
    from ctypes import wintypes
    import numpy as np
    from . import art
    user32, gdi32 = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32')
    vp = ctypes.c_void_p
    user32.GetDC.restype = gdi32.CreateCompatibleDC.restype = gdi32.CreateCompatibleBitmap.restype = vp
    gdi32.SelectObject.restype = vp
    user32.GetDC.argtypes = gdi32.CreateCompatibleDC.argtypes = gdi32.DeleteObject.argtypes = [vp]
    gdi32.DeleteDC.argtypes = [vp]
    user32.ReleaseDC.argtypes = gdi32.SelectObject.argtypes = [vp, vp]
    gdi32.CreateCompatibleBitmap.argtypes = [vp, ctypes.c_int, ctypes.c_int]
    gdi32.BitBlt.argtypes = [vp, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, vp, ctypes.c_int,
                             ctypes.c_int, wintypes.DWORD]
    gdi32.GetDIBits.argtypes = [vp, vp, ctypes.c_uint, ctypes.c_uint, vp, vp, ctypes.c_uint]
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, w, h)
    old = gdi32.SelectObject(mem, bmp)
    gdi32.BitBlt(mem, 0, 0, w, h, screen, x, y, 0x00CC0020)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG), ('biHeight', wintypes.LONG),
                    ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                    ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', wintypes.LONG),
                    ('biYPelsPerMeter', wintypes.LONG), ('biClrUsed', wintypes.DWORD),
                    ('biClrImportant', wintypes.DWORD)]
    bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = (ctypes.c_ubyte * (w * h * 4))()
    gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)
    gdi32.SelectObject(mem, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(None, screen)
    a = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)[..., [2, 1, 0, 3]].copy()
    a[..., 3] = 255
    Path(path).write_bytes(art.png_bytes(a))
    return True


def grab(app, path):
    app.root.update()
    x, y = app.root.winfo_rootx(), app.root.winfo_rooty()
    w, h = app.root.winfo_width(), app.root.winfo_height()
    if os.name == 'nt':
        try:
            return grab_gdi(x, y, w, h, path)
        except Exception as e:
            app.ctx.log(f'selftest: screen capture failed: {e!r}')
    try:
        from PIL import ImageGrab
        ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=os.environ.get('DISPLAY') if os.name != 'nt' else None
                       ).save(path)
        return True
    except Exception:
        pass
    try:
        subprocess.run(['import', '-window', str(app.root.winfo_id()), str(path)], check=True, capture_output=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def ahead_of(version):
    try:
        nums, _ = versions.parse(version)
    except ValueError:
        return '99.0.0'
    return f'{nums[0]}.{nums[1] + 1}.0'


LONG_VERSIONS = ('0.27.0-rc.1', '0.127.10-rc.12')


def fake_release(version='0.3.11'):
    m = {'format': 1, 'version': version, 'app': {'name': f'NX2Saria-app-{version}.zip', 'size': 1, 'sha256': '0'}}
    notes = ('- Each program module comes from the .nup package that holds it whole.\n'
             '- The PC stays awake while the game builds.\n- This launcher: one-click install, updates and play.')
    return feed.Release(m, notes)


def states(app):
    ctx = app.ctx
    s = app.settings
    s['dump'] = s.get('dump') or str(Path.home() / 'Downloads' / 'Ocarina of Time.nup')
    s['game_dir'] = s.get('game_dir') or ('D:\\Games\\NX2Saria' if os.name == 'nt' else '/games/NX2Saria')
    app.dumps = [Path(s['dump'])]

    def first_run():
        app.show('first_run', len(app.rows_first_run()) - 1)

    def installing():
        j = jobs.InstallJob(ctx, s['dump'], s['game_dir'])
        for sid, val in (('tools', 'Done · 0:48'), ('check', 'Version 1.1.1'), ('exefs', 'Done · 0:04'),
                         ('romfs', 'Done · 0:31')):
            j.step(sid).state, j.step(sid).value, j.step(sid).fraction = jobs.DONE, val, 1.0
        j.begin('lift')
        j.progress('lift', 0.34, '412 of 1,204 chunks')
        j.started = time.time() - 192
        for ln in ('check: Ocarina of Time 1.1.1 (build e0f3ccfa)', 'romfs: 26.0 of 26.0 GB, 31 s', 'lift:',
                   '  emitting with 16 workers', '  emitted 412/1204 chunks, 18s'):
            j.lines.append(ln)
        app.job, app.job_return, app.job_back = j, 'home', 'first_run'
        app.show('job')

    def home():
        app.release, app.checked_at, app.check, app.check_error, app.message = None, time.time() - 5, None, '', ''
        app.show('home', 0)

    def home_long_versions():
        layout, kind = app.layout, type(app.layout)
        try:
            for version in LONG_VERSIONS:
                layout.__class__ = type('LongVersion', (kind,), {'version': version})
                home()
                app.root.update()
                row = next(r for r in app.rows if r.label == 'Updates')
                if not row.shown or '…' in row.shown or row.shown not in (row.value,) + row.short:
                    raise AssertionError(f'Updates of {version} shows {row.shown!r}, cut')
                app.ctx.log(f'selftest: Updates of {version} shows {row.shown!r}')
        finally:
            layout.__class__ = kind
        home()

    def rc2_release():
        source = Path(__file__).resolve().parents[2] / 'docs' / 'releases' / 'v0.19.0-rc.2.md'
        notes = source.read_text(encoding='utf-8') if source.is_file() else (
            '- The Controls tab says what each button does in the game, under its name.\n'
            '- The labels follow the game’s button in all four menu languages.\n'
            '- Also has all of 0.19.0-rc.1: menu tabs by mouse, field of view, a crash fix, personal folders out of logs.\n'
            '\nYour saves, mods and settings stay where they are when you update.\n'
            '\nPre-release: a release candidate for the Preview channel. Not tried on Windows yet.\n'
            '\n[Install or update](https://github.com/Larbaco/NX2Saria/blob/main/docs/install.md) ·\n')
        return feed.Release({'format': 1, 'version': ahead_of(ctx.version), 'app': {'name': 'test.zip', 'size': 1,
                                                                                  'sha256': '0'}},
                            notes)

    def update_ready():
        app.release = rc2_release()
        app.show('home', 1)

    def whats_new_before():
        update_ready()
        row = next(r for r in app.rows if r.label == 'Updates')
        row.desc = lambda: {'title': f'Version {ahead_of(ctx.version)} Is Ready', 'divider': True,
                            'subtitle': "What's New", 'bullets': [
                                'The Controls tab says what each button does in the game, under its name: "A: Actions / dash", "X: Jump", and so on.',
                                'The labels follow the game’s button, in all four menu languages: swapping keys or buttons does not move them.',
                                'Also has all of 0.19.0-rc.1: menu tabs by mouse, field of view on 1.1.1, a crash fix, personal folders out of logs.',
                                'Your saves, mods and settings stay where they are when you update.',
                                'Pre-release: a release candidate for the Preview channel. Not tried on Windows yet: tab clicks, field of view, labels.',
                                '[Install or update](https://github.com/Larbaco/NX2Saria/blob/main/docs/install.md) ·']}
        app.render()

    def whats_new_end():
        if getattr(app, 'notes_canvas', None) and getattr(app, 'notes_scrollbar', None):
            app.notes_canvas.yview_moveto(1.0)

    def updating():
        j = jobs.UpdateDownloadJob(ctx, fake_release(ahead_of(ctx.version)))
        for sid, val in (('download', 'Done · 0:06'), ('verify', 'Checksum OK')):
            j.step(sid).state, j.step(sid).value, j.step(sid).fraction = jobs.DONE, val, 1.0
        j.skip('tools_update', 'Unchanged')
        j.step('lift').state, j.step('lift').value, j.step('lift').fraction = jobs.DONE, 'Done · 0:41', 1.0
        j.begin('compile_changed')
        j.progress('compile_changed', 0.61, '238 of 391 changed files')
        j.started = time.time() - 104
        app.job, app.job_return = j, 'home'
        app.show('job')

    def settings():
        app.show('settings', 0)

    def settings_launcher():
        from .. import activation
        was = activation.current_shell
        activation.current_shell = lambda layout: '0' * 16
        try:
            app.show('settings', 0)
            app.show('settings', next(i for i, r in enumerate(app.rows) if r.label == 'Launcher'))
            app.root.update()
        finally:
            activation.current_shell = was

    def try_electron():
        app.message = ''
        app.show('try_electron', 0)

    def udmabuf():
        previous = ctx.udmabuf
        ctx.udmabuf = {'accessible': False, 'limit_mb': 64, 'needs_fix': True, 'offered': True,
                       'reason': '', 'steamos': False}
        app.show('udmabuf', 0)
        ctx.udmabuf = previous

    def failed():
        j = jobs.InstallJob(ctx, s['dump'], s['game_dir'])
        for sid, val in (('tools', 'Done · 0:48'), ('check', 'Version 1.1.1'), ('exefs', 'Done · 0:04'),
                         ('romfs', 'Done · 0:31'), ('lift', 'Done · 0:48')):
            j.step(sid).state, j.step(sid).value, j.step(sid).fraction = jobs.DONE, val, 1.0
        j.step('compile').state, j.step('compile').value = jobs.FAILED, 'Stopped'
        j.result, j.error = 'failed', '3 files did not compile'
        j.started, j.finished = time.time() - 362, time.time()
        for ln in ('compile:', '  compiled 1200 of 1212, 236 s', 'error: 3 files did not compile'):
            j.lines.append(ln)
        app.job, app.job_return, app.job_back = j, 'home', 'first_run'
        app.show('job')

    def uninstall():
        app.show('uninstall', 0)

    def shaders():
        j = jobs.InstallJob(ctx, s['dump'], s['game_dir'])
        for sid, val in (('tools', 'Done · 0:48'), ('check', 'Version 1.1.1'), ('exefs', 'Done · 0:04'),
                         ('romfs', 'Done · 0:31'), ('lift', 'Done · 0:48'), ('compile', 'Done · 4:12')):
            j.step(sid).state, j.step(sid).value, j.step(sid).fraction = jobs.DONE, val, 1.0
        j.begin('shaders')
        j.progress('shaders', 0.5 + 0.5 * 6214 / 20480, 'Built 6,214 of 20,480 shaders for your graphics card')
        j.started = time.time() - 611
        for ln in ('  shaders: translated 20480 of 20480, 141 s', '  shaders: built 6214 of 20480, 402 s'):
            j.lines.append(ln)
        app.job, app.job_return, app.job_back = j, 'home', 'first_run'
        app.show('job')

    def import_saves():
        app.release, app.message, app.export_message = None, '', ''
        app.save_message = ('Save imported from NX2Saria-save-2026-11-09_17-30-05.zip (exported 2026-11-09 with NX2Saria '
                            '0.6.1). Your old save is in saves' + chr(92) + 'backup 2026-11-09 18.02.44.')
        app.show('saves', next(i for i, r in enumerate(app.rows_saves()) if r.label == 'Import a Save'))

    def export_save():
        app.save_message = ''
        app.export_message = ('Exported 14 files with the game' + chr(39) + 's log and settings to '
                              + str(Path.home() / 'Downloads' / 'NX2Saria-save-2026-11-09_17-30-05-bug-report.zip')
                              + '.')
        app.show('saves', 0)

    def update_staged():
        rel = rc2_release()
        staged = {'version': rel.version, 'runtime': '', 'prerelease': False, 'notes': rel.notes}
        app.bg.ready = lambda release=None: staged
        app.release, app.message = rel, ''
        app.show('home', 1)

    def customize():
        app.bg.ready = lambda release=None: None
        app.release, app.message, app.look_message = None, '', ''
        app.show('customize', 0)

    def color_scheme():
        from . import art
        was = s.get('theme')
        s['theme'] = list(art.THEMES)[2]
        app.apply_look()
        app.show('home', 0)
        s['theme'] = was

    def custom_picker():
        from . import art
        was = {k: s.get(k) for k in ('theme', 'custom_background', 'custom_panel', 'custom_buttons')}
        s.update(theme='custom', custom_background='#3a1d5c', custom_panel='#24324a', custom_buttons='#2f6fb0')
        app.apply_look()
        app.open_picker('buttons')
        s.update(was)
        art.set_theme(was['theme'], app.custom_colors())

    def restore_scheme():
        app.apply_look()
        app.show('home', 0)

    was_game = s.get('game_dir')

    def mods_screen():
        import atexit
        import shutil
        import tempfile
        game = Path(tempfile.mkdtemp(prefix='nx2navi-selftest-'))
        atexit.register(shutil.rmtree, game, True)
        for name, files in (('HD Textures', 40), ('Better Menus', 12), ('Classic Music', 3)):
            for k in range(files):
                f = game / 'mods' / name / 'romfs' / ('UI' if k < 6 else name.split()[0]) / f'file{k}.bin'
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(b'0')
        (game / 'mods' / 'Old Plugin' / 'exefs').mkdir(parents=True)
        (game / 'mods' / 'Old Plugin' / 'exefs' / 'subsdk9').write_bytes(b'0')
        (game / 'nx2navi.ini').write_text('[mods]\nmods_disabled = Classic Music\n', encoding='utf-8')
        s['game_dir'] = str(game)
        app.mods_page, app.mods_message = 0, ''
        app.show('mods', next(i for i, r in enumerate(app.rows_mods()) if r.label == 'HD Textures'))

    def mod_order():
        app.show('mod_order', 1)

    def gamebanana_page():
        from .. import gamebanana, mod_layout
        f = gamebanana.ModFile(1889402, 'tunic_colours_v2.zip', 18_400_000, '0' * 32, 1794685489, 'v2.0',
                               'Three colours', ('ok', 'clean'), 'https://gamebanana.com/dl/1889402')
        app.gb_text = 'https://gamebanana.com/mods/738051'
        app.gb_page = gamebanana.ModPage(738051, 'Tunic Colours', 'An Author', 'v2.0', 1794685489,
                                         'https://gamebanana.com/mods/738051', [f], [], False, False, False)
        app.gb_file, app.gb_message = 0, ''
        app.gb_layouts = {f.id: mod_layout.classify([
            '0400486024DEC000/Red/romfs/Actor/a.bin', '0400486024DEC000/Green/romfs/Actor/a.bin',
            '0400486024DEC000/Blue/romfs/Actor/a.bin', '0400486024DEC000/Blue/exefs/E0F3CCFAF50065AE.ips'])}
        app.gb_chosen = {'0400486024DEC000/Red', '0400486024DEC000/Blue'}
        app.show('mod_gb', 3)

    def gamebanana_code():
        app.show('mod_gb_code', 2)

    def gamebanana_updates():
        from .. import gamebanana, mod_install
        f = gamebanana.ModFile(1909184, 'better_menus_v3.zip', 2_300_000, '0' * 32, 1795909283, 'v3.0', 'Dark',
                               ('ok', 'clean'), 'https://gamebanana.com/dl/1909184')
        page = gamebanana.ModPage(740938, 'Better Menus', 'An Author', 'v3.0', 1795909283,
                                  'https://gamebanana.com/mods/740938', [f], [], False, False, False)
        src = {'site': 'gamebanana', 'mod': 740938, 'file': 1881877, 'description': 'Dark', 'version': 'v2.1'}
        app.gb_checked = True
        app.gb_updates = {'Better Menus': mod_install.Update('Better Menus', src, page, 1881877, [f], 'new file'),
                          'Classic Music': mod_install.Update('Classic Music', src, None, None, [], 'gone')}
        app.show('mods', next(i for i, r in enumerate(app.rows_mods()) if r.label == 'Updates'))

    def gamebanana_update_list():
        app.show('mod_updates', 0)

    def restore_game():
        s['game_dir'] = was_game
        app.show('home', 0)

    def consent():
        app.open_question(preview=True)

    def sent_view():
        app.open_sent('consent')

    def reports():
        app.reports_message = ''
        app.show('reports', 0)

    def comment():
        app.comment_draft = ('The water temple stutters when the water level changes, on the second floor. '
                             'It started with the last update.')
        app.comment_log, app.comment_message = True, ''
        app.show('comment', 1)

    def crash_offer_screen():
        app.open_crash_offer_preview()

    result = [('1-first-run', first_run), ('2-installing', installing), ('3a-home-long-versions', home_long_versions),
            ('3-home', home),
            ('4a-whats-new-before', whats_new_before), ('4-update-ready', update_ready),
            ('4b-whats-new-end', whats_new_end), ('5-updating', updating), ('6-settings', settings),
            ('6a-settings-launcher', settings_launcher), ('25-try-electron', try_electron),
            ('7-build-failed', failed), ('8-uninstall', uninstall),
            ('10-import-saves', import_saves),
            ('10-shaders', shaders), ('11-update-staged', update_staged), ('12-export-save', export_save),
            ('13-customize', customize), ('14-color-scheme', color_scheme), ('15-custom-picker', custom_picker),
            ('16-first-scheme', restore_scheme), ('17-mods', mods_screen), ('18-mod-order', mod_order),
            ('18a-gamebanana', gamebanana_page), ('18b-gamebanana-code', gamebanana_code),
            ('18c-mods-updates', gamebanana_updates), ('18d-mod-updates', gamebanana_update_list),
            ('19-home-again', restore_game), ('20-consent', consent), ('21-sent-view', sent_view),
            ('22-reports', reports), ('23-comment', comment),
            ('24-crash-offer', crash_offer_screen)]
    if sys.platform.startswith('linux'):
        result.insert(11, ('9-udmabuf', udmabuf))
    return result


def run(app, shots):
    out = Path(shots) if shots else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    seq = states(app)
    ok = True

    def step(i=0):
        nonlocal ok
        if i >= len(seq):
            app.ctx.log(f'selftest: {len(seq)} screens drawn')
            print(f'selftest: {len(seq)} screens drawn' + (f', shots in {out}' if out else ''), flush=True)
            app.root.after(100, app.root.destroy)
            return
        name, fn = seq[i]
        try:
            fn()
            app.root.update()
        except Exception as e:
            ok = False
            print(f'selftest: {name}: {e!r}', file=sys.stderr, flush=True)
            raise
        if out:
            app.root.after(350, lambda: (grab(app, out / f'{name}.png'), step(i + 1)))
        else:
            app.root.after(50, lambda: step(i + 1))
    step()
