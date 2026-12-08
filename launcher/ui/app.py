import argparse
import collections
import colorsys
import math
import os
import random
import shutil
import signal
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path

from .. import (NAME, activation, build, build_recovery, commit, crash_offer, feed, gamebanana, gameini, gamefiles,
               game_session, jobs, locks, mod_install, mod_layout, mods, mods_job, saves, steam, stub_bridge, telemetry,
               toolchain, updater, versions, winsys, play as play_core)
from ..build import FATAL_TAIL, game_log_path, last_fatal  # noqa: F401 (FATAL_TAIL: tests)
from ..context import Context
from ..game_session import (ASKED_SIGNALS, EXIT_CODES, FATAL_CODES, FATAL_SHOWN, GameEnd, GameRun, LOG_CUT_LINE,
                            LOG_WHERE, OWN_EXIT_LINES, exit_code_text, game_end, log_has_own_exit, log_is_new, note_exit_in_log,
                            shown_fatal, shown_path)
from ..paths import INSTALL_SPACE_GB, drop_partial_image, free_gb, install_folder, long_path_problem, partial_image_gb
from ..platform import game_executable
from . import art, picture, sound

W, H = 1000, 640
BAND = (0, 1000, 56)
PIC_TOP = 60
TITLE_BUTTONS = (('min', 908, 954), ('close', 954, 1000))
PANEL = (112, 60, 580)
ROWS = (140, 552, 96)
LABEL_W = 222
GAP = 12
DESC = (614, 336)
P = art.PALETTE
FRAME_MS = 15
if os.name != 'nt':
    FRAME_MS = 33
SPARKS = 22
DEPTH = {'first_run': 0, 'home': 0, 'job': 1, 'saves': 1, 'settings': 1, 'customize': 1, 'uninstall': 2,
         'color': 2, 'mods': 1, 'mod_order': 2, 'mod_remove': 2, 'mod_remove_ask': 3, 'mod_gb': 2, 'mod_gb_code': 3, 'mod_updates': 2, 'udmabuf': 2, 'reports': 2,
         'consent': 1, 'sent_view': 3, 'try_electron': 1,
         'comment': 3, 'crash_offer': 1}
MODS_PAGE = 7
ORDER_PAGE = 10
PICKER_BOX = (614, 100, 336, 452)
SQUARE = (667, 160, 897, 390)
BAR = (667, 408, 897, 430)
CUSTOM_LABELS = {'background': 'Background Color', 'panel': 'Panel Color', 'buttons': 'Button Color'}
CUSTOM_DESC = {'background': 'The color behind the menus.', 'panel': 'The color of the panels and the top bar.',
               'buttons': 'The color of the buttons.'}
DIMS = picture.DIMS
SOUND_LEVELS = (('off', 'Off'), ('low', 'Low'), ('medium', 'Medium'), ('high', 'High'))
REPORT_VALUES = {'': 'Not Asked Yet', 'on': 'On', 'off': 'Off'}
SENT_BOX = (632, 200, 932, 520)
COMMENT_BOX = (640, 158, 924, 312)
GB_BOX = (640, 158, 924, 194)
CODE_WARNING = ('This mod changes the game\'s code: it runs inside the game, with the same access to your PC as the '
                'game has. Add it only from an author you trust. The game is built again with it at the next Play, '
                'which takes a few minutes.')
COMMENT_WARNING = ('Your text is sent as you write it: leave out your e-mail or name if you do not want them sent. '
                   'The log lines have your folders written short.')


class Row:
    def __init__(self, kind, label='', value='', style='normal', big=False, icon=None, badge=False, desc=None,
                 on=None, left=None, right=None, get=None, options=None, fraction=0.0, actions=None, check=False,
                 focus_value=False, height=None, enabled=True, short=()):
        self.kind, self.label, self.value, self.style, self.short = kind, label, value, style, tuple(short)
        self.big, self.icon, self.badge, self.desc, self.check = big, icon, badge, desc, check
        self.on, self.left, self.right, self.get, self.options = on, left, right, get, options
        self.fraction, self.actions, self.focus_value, self.enabled = fraction, actions or [], focus_value, enabled
        default_h = {'divider': 26, 'action': 54, 'pair': 44}.get(kind, 64 if big else 40)
        self.h = height or default_h
        self.rect = self.value_rect = self.shown = None
        self.parts = []

    @property
    def focusable(self):
        return self.kind != 'divider'


_measured = {}


def measure(font, text):
    key = (font.name, text)
    w = _measured.get(key)
    if w is None:
        if len(_measured) > 20000:
            _measured.clear()
        w = _measured[key] = font.measure(text)
    return w


def fit(font, text, width):
    if measure(font, text) <= width:
        return text
    lo, hi = 1, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        keep = mid // 2
        cand = text[:keep] + '…' + text[len(text) - (mid - keep):]
        if measure(font, cand) <= width:
            lo = mid
        else:
            hi = mid - 1
    keep = lo // 2
    return text[:keep] + '…' + text[len(text) - (lo - keep):]


REPORTS_ON_NOTICE = 'Session reports are on. You can change this in Settings > Session Reports.'
LAUNCHER_NAMES = {'auto': 'Electron', 'tk': 'Python Tk'}
NEXT_OPEN = 'The change applies the next time NX2Saria opens.'
SHELL_FAILED_NOTICE = 'The new launcher did not start, so NX2Saria kept this one.'


FORCED_CHECK_PAUSE = jobs.FORCED_CHECK_PAUSE

UPDATE_TAKES = ('That takes a few minutes when little changed, and half an hour or more when the game\'s code or '
                'its shaders are built again.')


def drive_of(path):
    return Path(path).anchor.rstrip('\\/') or str(Path(path).parent)


class App:
    def __init__(self, root, ctx, args):
        self.root, self.ctx, self.args = root, ctx, args
        self.opened = time.monotonic()
        self.closed = ''
        self.layout, self.settings = ctx.layout, ctx.settings
        self.s = self.compute_scale()
        self.sprites = {}
        self.photos = {}
        self.rows, self.focus = [], 0
        self.screen = None
        self.job = None
        self.job_rev = -1
        self.job_return = 'home'
        self.check = None
        self.release = None
        self.notes_canvas = None
        self.notes_scrollbar = None
        self.notes_logged = set()
        self.notes_pad_next = 0.0
        self.check_error = ''
        self.checked_at = 0.0
        self.check_started = 0.0
        self.bg = jobs.BackgroundUpdate(ctx, lambda a: winsys.restart(self.layout, a),
                                        enabled=not self.layout.dev and not args.selftest)
        self.row_gap = GAP
        self.message = ''
        self.new_launcher_due = bool(getattr(args, 'offer_electron', False)) and not (args.selftest or args.uninstall)
        self.new_launcher_opened = 0.0
        self.new_launcher_back = 'home'
        self.new_launcher_after = ''
        self.relaunch = None
        self.look_message = ''
        self.save_message = ''
        self.export_message = ''
        self.steam_message = ''
        self.mods_message = ''
        self.mods_page = 0
        self.gb_text, self.gb_page, self.gb_file, self.gb_layouts, self.gb_chosen = '', None, 0, {}, set()
        self.gb_message, self.gb_busy, self.gb_client, self.gb_twins = '', False, None, []
        self.gb_updates, self.gb_checked = {}, False
        self.mods_failed = []
        self.steam_busy = False
        self.steam_flatpak_logged = False
        self.pick = None
        self.pick_drag = None
        self.hex_entry = None
        self.look_after = None
        self.dumps = None
        self.dump_search = None
        self.uninstall_game = False
        self.game_run = None
        telemetry.forget_install_id(self.settings, ctx.log)
        self.reporter = telemetry.Reporter(self.settings, ctx.version, ctx.log)
        self.tasks = telemetry.Tasks()
        self.question = None
        self.question_deadline = None
        self.question_left = None
        self.reports_started = False
        self.offer = None
        self.offer_opened = 0.0
        self.offers = crash_offer.Offers()
        if telemetry.enabled():
            crash_offer.log_state(self.settings, ctx.log)
        self.sent_note = ''
        self.sent_return = 'home'
        self.sent_text = ''
        self.sent_example = False
        self.session_sending = False
        self.comment_draft = ''
        self.comment_log = False
        self.comment_message = ''
        self.comment_busy = False
        self.overlay = None
        self.typing = False
        self.cursor_frames, self.cursor_k = [], 0
        self.last_second = 0
        self.gamepad = winsys.Gamepad()
        self.ctx.log(f'gamepad: {self.gamepad.description}')
        self.tb_hover = None
        self.drag = None
        self.ico = None
        art.set_theme(self.settings.get('theme'), self.custom_colors())
        self.bg_store = self.layout.data / 'background.npy'
        self.picture = None
        self.sounds = sound.Sounds(self.layout.cache, 'off' if args.selftest else self.settings.get('sounds'), ctx.log)
        self.anim_t = 0.0
        self.anim_last = time.perf_counter()
        self.cur_xy = self.cur_target = None
        self.cur_screen = None
        self.slide = 0.0
        self.slide_applied = 0
        self.sparks = []
        self.sprig_xy = None
        self.halo = []
        self.sprig_at = self.halo_k = None
        self.lit = None
        self.moving = False

        root.title(NAME)
        root.resizable(False, False)
        root.configure(background=P['window'])
        self.canvas = tk.Canvas(root, width=self.X(W), height=self.X(H), highlightthickness=0, bd=0,
                                background=P['window'], cursor='arrow')
        self.canvas.pack()
        self.set_icon()
        self.load_fonts()
        self.load_picture()
        self.draw_static()
        self.bind_input()
        self.start()
        self.bridge = stub_bridge.Bridge(self.layout, ctx.log, 'tk')
        if self.bridge.enabled and not args.selftest and not args.uninstall:
            self.root.after(stub_bridge.FIRST_AFTER * 1000, self.bridge_stub)
        if getattr(args, 'screen', None):
            self.open_screen(args.screen)
        self.root.after(80, self.animate)
        self.root.after(150, self.tick)
        self.root.after(50, self.poll_gamepad)
        self.root.after(60000, self.minute)
        self.center()
        self.framed = not winsys.frameless(root)
        self.root.after(60, self.native_window)

    def bridge_stub(self):
        if self.job and self.job.result is None:
            busy = 'job'
        elif self.game_busy(self.settings.get('game_dir')):
            busy = 'game_running'
        else:
            busy = 'build_marker' if build_recovery.blocked(self.layout) else ''
        if self.bridge.run(busy):
            self.root.after(stub_bridge.RETRY_AFTER * 1000, self.bridge_stub)

    def compute_scale(self):
        try:
            s = self.root.winfo_fpixels('1i') / 96.0
        except tk.TclError:
            s = 1.0
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        s = min(max(s, 1.0), sw * 0.94 / W, sh * 0.88 / H)
        return max(0.75, round(s * 4) / 4)

    def X(self, v):
        return int(round(v * self.s))

    def center(self):
        self.root.update_idletasks()
        w, h = self.X(W), self.X(H)
        x = max(0, (self.root.winfo_screenwidth() - w) // 2)
        y = max(0, (self.root.winfo_screenheight() - h) // 3)
        self.root.geometry(f'{w}x{h}+{x}+{y}')

    def set_icon(self):
        try:
            self.photos['icon'] = art.photo(self.root, art.sprig_icon(64))
            self.root.iconphoto(True, self.photos['icon'])
            if os.name == 'nt':
                data = art.sprig_ico()
                self.ico = self.layout.cache / 'nx2saria.ico'
                if not self.ico.is_file() or self.ico.read_bytes() != data:
                    self.ico.write_bytes(data)
        except (tk.TclError, OSError) as e:
            self.ctx.log(f'icon: {e}')

    def native_window(self):
        if self.ico:
            winsys.set_window_icon(self.root, self.ico)
        try:
            self.root.focus_force()
        except tk.TclError:
            pass

    def load_fonts(self):
        fams = {}
        for role, (path, family) in gamefiles.cached_fonts(self.layout).items():
            if winsys.register_font(path):
                fams[role] = family
        available = set(tkfont.families(self.root))
        fallback = next((f for f in ('Segoe UI', 'Source Sans 3', 'Noto Sans', 'DejaVu Sans', 'Helvetica')
                         if f in available), 'TkDefaultFont')
        text = title = fams.get('title') if fams.get('title') in available else fallback
        mono = next((f for f in ('Consolas', 'Cascadia Mono', 'DejaVu Sans Mono', 'Courier New') if f in available),
                    'TkFixedFont')
        self.game_fonts = bool(fams.get('title') and fams['title'] in available)
        self.ctx.log(f'fonts: {text}' + (' (the game\'s, from data/cache/fonts)' if self.game_fonts else
                                        ' (the game\'s Cetra Display is not decoded yet)'))

        self.fspec = {}

        def F(family, px, weight='normal'):
            font = tkfont.Font(root=self.root, family=family, size=-max(8, int(round(px * self.s))), weight=weight)
            self.fspec[id(font)] = (family, max(8, int(round(px * self.s))), weight)
            return font
        self.fcache = {}
        self.f = {'band': F(title, 25), 'big': F(text, 23), 'big_small': F(text, 21), 'label': F(text, 17),
                  'value': F(text, 16), 'desc': F(text, 17), 'small': F(text, 15), 'heading': F(title, 21),
                  'sub': F(title, 17), 'action': F(text, 18), 'status': F(text, 15), 'mono': F(mono, 11.5),
                  'badge': F(text, 15, 'bold'), 'action_big': F(text, 21)}

    def fit_font(self, font, text, width, smallest=0.72):
        if measure(font, text) <= width:
            return font
        family, px, weight = self.fspec[id(font)]
        for size in range(px - 1, max(7, int(px * smallest)) - 1, -1):
            key = (family, size, weight)
            if key not in self.fcache:
                self.fcache[key] = tkfont.Font(root=self.root, family=family, size=-size, weight=weight)
            if measure(self.fcache[key], text) <= width:
                return self.fcache[key]
        return self.fcache[(family, max(7, int(px * smallest)), weight)]

    def value_text(self, r, font, width):
        forms = (r.value,) + r.short
        for text in forms:
            sized = self.fit_font(font, text, width, 0.8)
            if measure(sized, text) <= width:
                r.shown = text
                return sized, text
        sized = self.fit_font(font, forms[-1], width, 0.8)
        r.shown = fit(sized, forms[-1], width)
        return sized, r.shown

    def fonts_from_game(self, game_dir='', dump=''):
        fonts, sounds = not self.game_fonts, not self.sounds.game
        if not fonts and not sounds:
            return

        def work():
            got = heard = {}
            try:
                if fonts:
                    for path, _family in gamefiles.cached_fonts(self.layout).values():
                        winsys.unregister_font(path)
                    got = gamefiles.extract_fonts(self.layout, game_dir, dump)
            except Exception as e:
                self.ctx.log(f'fonts: {e}')
            try:
                if sounds:
                    heard = gamefiles.extract_sounds(self.layout, game_dir, dump)
                    self.ctx.log(f'sounds: {len(heard)} of {len(gamefiles.SOUNDS)} interface sounds from the game')
            except Exception as e:
                self.ctx.log(f'sounds: {e}')
            if got:
                self.root.after(0, self.reload_fonts)
            if heard:
                self.root.after(0, self.sounds.load_game)
        import threading
        threading.Thread(target=work, daemon=True).start()

    def reload_fonts(self):
        self.load_fonts()
        self.draw_static()
        self.render()

    def sprite(self, key, make):
        if key not in self.sprites:
            self.sprites[key] = art.photo(self.root, make())
        return self.sprites[key]

    def animated(self):
        return bool(self.settings.get('animations')) and not self.args.selftest

    def load_picture(self):
        self.picture = None
        src = self.settings.get('background')
        if src:
            if picture.kept_shape(self.bg_store) not in (None, (picture.KEEP_H, picture.KEEP_W)) \
                    and Path(src).is_file():
                try:
                    picture.keep(src, self.bg_store, self.root)
                except (picture.PictureError, OSError, MemoryError, ValueError) as e:
                    self.ctx.log(f'background: {src}: {e!r}; the copy kept before stays')
            self.picture = picture.kept(self.bg_store, self.X(W), self.X(H) - self.X(PIC_TOP))
            if self.picture is None:
                self.ctx.log(f'background: {self.bg_store} is missing or unreadable; the colour scheme\'s backdrop')

    def see_through(self):
        return 0.8 if self.picture is not None else 1.0

    def draw_static(self):
        c, s = self.canvas, self.s
        c.delete('static')
        dim = max(0, min(100, self.settings.get('background_dim', 40))) / 100.0
        c.create_image(0, 0, anchor='nw', tags='static',
                       image=self.sprite('backdrop', lambda: art.backdrop(self.X(W), self.X(H), s, self.picture, dim,
                                                                          self.X(PIC_TOP))))
        self.make_sparks()
        bx0, bx1, bh = BAND
        px0, ptop, px1 = PANEL
        c.create_image(self.X(px0), self.X(ptop), anchor='nw', tags='static',
                       image=self.sprite('panel', lambda: art.panel(self.X(px1) - self.X(px0), self.X(H - ptop), s,
                                                                    self.see_through())))
        c.create_image(self.X(bx0), 0, anchor='nw', tags='static',
                       image=self.sprite('band', lambda: art.band(self.X(bx1) - self.X(bx0), self.X(bh), s)))
        size = max(1, self.X(bh - 8))
        emblem = self.sprite(('sprig', size), lambda: art.sprig_icon(size))
        ew = emblem.width()
        title_w = measure(self.f['band'], NAME)
        gap = self.X(12)
        x = self.X(W / 2) - (ew + gap + title_w) // 2
        size = self.X(bh) - 2
        if ('halo', size) not in self.sprites:
            self.sprites[('halo', size)] = [art.photo(self.root, f) for f in art.halo_frames(size)]
        self.halo = self.sprites[('halo', size)]
        c.create_image(x + ew // 2, self.X(bh / 2), image=self.halo[0], tags=('static', 'halo'))
        self.sprig_xy = (x, self.X(bh / 2))
        self.sprig_at = self.halo_k = None
        c.create_image(x, self.X(bh / 2), anchor='w', image=emblem, tags=('static', 'sprig'))
        tx = x + ew + gap
        c.create_text(tx + 1, self.X(bh / 2) + self.X(2), text=NAME, anchor='w', font=self.f['band'],
                      fill=P['band_shadow'], tags='static')
        c.create_text(tx, self.X(bh / 2), text=NAME, anchor='w', font=self.f['band'], fill=P['band_text'],
                      tags='static')
        c.create_rectangle(0, 0, self.X(W) - 1, self.X(H) - 1, outline=P['frame'], tags='static')
        c.tag_lower('static')
        self.draw_title_buttons()

    def make_sparks(self):
        self.sparks = []
        if not self.animated():
            return
        rnd = random.Random(7)
        for i in range(SPARKS):
            size = self.X((5, 8, 12)[i % 3])
            pics = [self.sprite(('spark', size, a), lambda sz=size, al=a: art.spark(sz, al)) for a in (0.9, 0.55, 0.25)]
            sp = {'x': rnd.uniform(0, W), 'y': rnd.uniform(BAND[2], H), 'vy': rnd.uniform(4, 14),
                  'sway': rnd.uniform(4, 16), 'rate': rnd.uniform(0.4, 1.1), 'phase': rnd.uniform(0, 6.28),
                  'pics': pics, 'shown': 0}
            sp['id'] = self.canvas.create_image(self.X(sp['x']), self.X(sp['y']), image=pics[0], tags=('static', 'spark'))
            self.sparks.append(sp)

    def apply_look(self):
        art.set_theme(self.settings.get('theme'), self.custom_colors())
        self.sprites.clear()
        self.root.configure(background=P['window'])
        self.canvas.configure(background=P['window'])
        self.load_picture()
        self.draw_static()
        self.render()

    def draw_title_buttons(self):
        c, X = self.canvas, self.X
        c.delete('tb')
        bh = X(BAND[2])
        for kind, x0, x1 in TITLE_BUTTONS:
            if self.tb_hover == kind:
                c.create_rectangle(X(x0), 0, X(x1), bh - 1, outline='', tags='tb',
                                   fill=P['close_hover'] if kind == 'close' else P['button_hover'])
            size = X(12)
            glyph = self.sprite(('glyph', kind, size), lambda kd=kind: art.title_glyph(kd, size, self.s))
            c.create_image((X(x0) + X(x1)) // 2, bh // 2, image=glyph, tags='tb')

    def title_button_at(self, x, y):
        if y >= self.X(BAND[2]):
            return None
        for kind, x0, x1 in TITLE_BUTTONS:
            if self.X(x0) <= x < self.X(x1):
                return kind
        return None

    def bind_input(self):
        r = self.root
        for key, fn in (('<Up>', lambda e: self.move(-1)), ('<Down>', lambda e: self.move(1)),
                        ('<Left>', lambda e: self.side(-1)), ('<Right>', lambda e: self.side(1)),
                        ('<Return>', lambda e: self.activate()), ('<KP_Enter>', lambda e: self.activate()),
                        ('<space>', lambda e: self.activate()), ('<Escape>', lambda e: self.back()),
                        ('<Prior>', lambda e: self.scroll_notes(-1)), ('<Next>', lambda e: self.scroll_notes(1)),
                        ('<F5>', lambda e: self.check_now(force=True))):
            r.bind(key, fn)
        self.canvas.bind('<Motion>', self.on_motion)
        self.canvas.bind('<Button-1>', self.on_click)
        self.canvas.bind('<B1-Motion>', self.on_drag)
        self.canvas.bind('<ButtonRelease-1>', self.on_release)
        self.canvas.bind('<Leave>', lambda e: self.set_tb_hover(None))
        r.bind('<Alt-F4>', lambda e: self.on_close())
        r.protocol('WM_DELETE_WINDOW', self.on_close)

    def scroll_notes(self, direction):
        if self.notes_canvas and self.notes_scrollbar:
            self.notes_canvas.yview_scroll(direction * 5, 'units')
            return 'break'

    def poll_gamepad(self):
        try:
            for b in self.gamepad.poll(winsys.in_front(self.root)):
                {'up': lambda: self.move(-1), 'down': lambda: self.move(1), 'left': lambda: self.side(-1),
                 'right': lambda: self.side(1), 'a': self.activate, 'b': self.back,
                 'y': lambda: self.check_now(force=True)}.get(b, lambda: None)()
            now = time.monotonic()
            if (self.notes_canvas and self.notes_scrollbar and self.gamepad.scroll
                    and now >= self.notes_pad_next):
                self.notes_canvas.yview_scroll(self.gamepad.scroll, 'units')
                self.notes_pad_next = now + 0.09
        except Exception as e:
            self.ctx.log(f'gamepad: {e}')
            self.gamepad.dll = None
        self.root.after(50, self.poll_gamepad)

    def focusables(self):
        return [i for i, r in enumerate(self.rows) if r.focusable]

    def move(self, d):
        self.question_touched()
        if self.screen == 'sent_view' and self.overlay:
            self.overlay.yview_scroll(d * 3, 'units')
            return
        if self.typing:
            self.leave_comment_box()
        idx = self.focusables()
        if not idx:
            return
        pos = idx.index(self.focus) if self.focus in idx else 0
        old, self.focus = self.focus, idx[max(0, min(len(idx) - 1, pos + d))]
        self.refocus(old)

    def focused(self):
        return self.rows[self.focus] if 0 <= self.focus < len(self.rows) else None

    def side(self, d):
        self.question_touched()
        r = self.focused()
        if not r:
            return
        if r.kind == 'toggle':
            r.on(d < 0)
        elif r.kind == 'enum':
            (r.left if d < 0 else r.right)()
        elif r.kind == 'pair':
            r.pick = max(0, min(len(r.actions) - 1, getattr(r, 'pick', 0) + d))
        else:
            return
        if r.kind != 'pair':
            self.sounds.play('select')
        self.render()

    def activate(self):
        r = self.focused()
        if not r or not r.enabled or self.offer_guarded():
            return
        if r.kind == 'toggle':
            self.sounds.play('select')
            r.on(not r.get())
        elif r.kind == 'enum':
            self.sounds.play('select')
            r.right()
        elif r.kind == 'pair':
            self.sounds.play('select')
            r.actions[getattr(r, 'pick', 0)][1]()
            return
        elif r.on:
            self.sounds.play('back' if r.kind == 'action' and r.label == 'Back' else 'select')
            r.on()
            return
        self.render()

    def home_row(self, label):
        return next((i for i, r in enumerate(self.rows_home()) if r.label == label), None)

    def back(self):
        if self.screen in ('comment', 'mod_gb') and self.typing:
            self.leave_comment_box()
            return
        if self.offer_guarded():
            return
        if self.screen == 'try_electron':
            self.sounds.play('back')
            self.ctx.log('launcher choice: offer closed without an answer; it is asked again at the next start')
            self.leave_new_launcher()
            return
        if self.screen in ('settings', 'uninstall', 'saves', 'customize', 'job', 'color', 'mods', 'mod_order',
                           'mod_remove', 'mod_remove_ask', 'mod_gb', 'mod_gb_code', 'mod_updates', 'udmabuf', 'reports',
                           'consent',
                           'sent_view', 'comment', 'crash_offer'):
            self.sounds.play('back')
        if self.screen == 'crash_offer':
            self.offer_end('closed')
        elif self.screen == 'consent':
            self.question_end('closed')
        elif self.screen == 'sent_view':
            self.show(self.sent_return, self.return_focus(self.sent_return, 'See What Is Sent'))
        elif self.screen == 'reports':
            self.show('settings', self.row_index(self.rows_settings(), 'Session Reports'))
        elif self.screen == 'comment':
            self.show('reports', self.row_index(self.rows_reports(), 'Send a Comment'))
        elif self.screen == 'color':
            self.pick_done()
        elif self.screen == 'settings':
            self.show('home', self.home_row('Settings'))
        elif self.screen == 'uninstall':
            self.show('settings')
        elif self.screen == 'udmabuf':
            self.show('settings')
        elif self.screen == 'saves':
            self.show('home', self.home_row('Saves'))
        elif self.screen == 'mods':
            self.show('home', self.home_row('Mods'))
        elif self.screen == 'mod_order':
            self.show('mods', self.mods_back_focus())
        elif self.screen == 'mod_remove':
            self.show('mods', self.mods_back_focus('Remove a Mod'))
        elif self.screen == 'mod_remove_ask':
            self.show('mod_remove', self.mod_remove_focus())
        elif self.screen == 'mod_gb':
            self.show('mods', self.mods_back_focus('Add from GameBanana'))
        elif self.screen == 'mod_gb_code':
            self.show('mod_gb', self.gb_install_focus())
        elif self.screen == 'mod_updates':
            self.show('mods', self.mods_back_focus('Updates'))
        elif self.screen == 'customize':
            self.show('home', self.home_row('Customize Launcher'))
        elif self.screen == 'job' and self.job and self.job.result is None:
            self.cancel_job()
        elif self.screen == 'job':
            self.leave_job()

    def hit(self, x, y):
        for i, r in enumerate(self.rows):
            if r.rect and r.focusable:
                x0, y0, x1, y1 = r.rect
                if x0 <= x <= x1 and y0 - self.X(self.row_gap / 2) <= y <= y1 + self.X(self.row_gap / 2):
                    return i
        return None

    def set_tb_hover(self, kind):
        if kind != self.tb_hover:
            self.tb_hover = kind
            self.draw_title_buttons()

    def on_drag(self, e):
        if self.pick_drag:
            self.picker_at(e.x, e.y, self.pick_drag)
            return
        if self.drag:
            dx, dy = self.drag
            self.root.geometry(f'+{e.x_root - dx}+{e.y_root - dy}')

    def on_motion(self, e):
        self.question_touched()
        self.set_tb_hover(self.title_button_at(e.x, e.y))
        i = self.hit(e.x, e.y)
        if i is not None and i != self.focus:
            old, self.focus = self.focus, i
            r = self.rows[i]
            if r.kind == 'pair':
                r.pick = 0 if e.x < (r.rect[0] + r.rect[2]) / 2 else 1
            self.refocus(old)
        elif i is not None and self.rows[i].kind == 'pair':
            r = self.rows[i]
            pick = 0 if e.x < (r.rect[0] + r.rect[2]) / 2 else 1
            if pick != getattr(r, 'pick', 0):
                r.pick = pick
                self.render()

    def on_click(self, e):
        self.question_touched()
        try:
            self.root.focus_force()
        except tk.TclError:
            pass
        kind = self.title_button_at(e.x, e.y)
        if kind == 'close':
            self.on_close()
            return
        if kind == 'min':
            self.set_tb_hover(None)
            winsys.minimize(self.root)
            return
        if e.y < self.X(BAND[2]):
            if not winsys.start_drag(self.root):
                self.drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())
            return
        if self.screen == 'color':
            part = self.picker_at(e.x, e.y)
            if part:
                self.pick_drag = part
                return
        i = self.hit(e.x, e.y)
        if i is None:
            return
        self.focus = i
        r = self.rows[i]
        if not r.enabled:
            self.render()
            return
        if r.kind == 'toggle' and r.value_rect:
            x0, _, x1, _ = r.value_rect
            self.sounds.play('select')
            r.on(e.x < (x0 + x1) / 2)
            self.render()
        elif r.kind == 'enum' and r.value_rect:
            x0, _, x1, _ = r.value_rect
            self.sounds.play('select')
            (r.left if e.x < x0 + (x1 - x0) / 3 else r.right)()
            self.render()
        elif r.kind == 'pair':
            r.pick = 0 if e.x < (r.rect[0] + r.rect[2]) / 2 else 1
            self.sounds.play('select')
            r.actions[r.pick][1]()
        else:
            self.activate()

    def on_release(self, e):
        self.drag = None
        if self.pick_drag:
            self.pick_drag = None
            self.pick_changed(final=True)

    def on_close(self, why='closed by the player', signalled=None):
        if self.closed:
            return
        self.closed = why
        if self.question == 'ask' and signalled is None:
            self.question, self.question_deadline = None, None
            self.reporter.answer_question('closed')
            self.set_waiting_aside()
        if self.offer and signalled is None:
            self.offer_end('closed', leave=True)
        if self.offers.shown:
            self.ctx.log(f'telemetry: crash log offers in {self.offers.counts()}')
        busy = (f'; {self.job.task or self.job.title or type(self.job).__name__} cancelled'
                if self.job and self.job.result is None else '')
        late = f', {time.monotonic() - signalled:.2f} s after the signal' if signalled is not None else ''
        self.ctx.log(f'window {why} on the {self.screen or "first"} screen after '
                     f'{time.monotonic() - self.opened:.0f} s{late}{busy}')
        if self.job and self.job.result is None:
            self.job.cancel()
        if self.bg.staging():
            self.bg.job.cancel()
        self.bg.stop_shell()
        self.sounds.stop()
        self.root.destroy()

    def start(self):
        a = self.args
        gd = self.settings.get('game_dir')
        if a.rolled_back and self.shell_rolled_back():
            self.ctx.log(f'launcher choice: the new launcher did not start; {self.layout.version} goes on in this one')
        elif a.rolled_back:
            self.ctx.log(f'the stub went back from {a.rolled_back} to {self.layout.version}')
            self.settings['rolled_back'] = versions.display(a.rolled_back)
            self.settings.save()
        if getattr(a, 'offer_electron', False):
            self.ctx.log(f'launcher choice: started with --offer-electron setting={activation.read_ui(self.layout)} '
                         f'shell={activation.current_shell(self.layout) or "none"}')
        if self.ctx.zstd_missing:
            self.message = self.ctx.zstd_missing
        if a.rolled_back and self.shell_rolled_back():
            self.message = SHELL_FAILED_NOTICE
        left = None if a.selftest else jobs.interrupted(self.ctx)
        if left:
            self.ctx.log(f'the launcher was stopped during {left["task"]} (started '
                         f'{time.strftime("%Y-%m-%d %H:%M", time.localtime(left.get("started") or 0))}, game folder '
                         f'{left.get("game_dir") or "none"})')
        pending = activation.runtimes_to_keep(self.layout)
        for pattern in ('python.old*', 'python.failed*'):
            for old in self.layout.root.glob(pattern):
                if pending is None or old.name in pending:
                    self.ctx.log(f'old runtime {old.name} kept for the pending update trial')
                    continue
                shutil.rmtree(old, ignore_errors=True)
        if gd or self.settings.get('dump'):
            self.fonts_from_game(gd, self.settings.get('dump'))
        if a.uninstall:
            self.show('uninstall')
        elif a.continue_update is not None and not a.rolled_back:
            if not a.selftest and build.installed(gd) and self.reporter.question_due():
                self.ctx.log('telemetry: the question waits for the update to finish')
            self.run_job(jobs.ContinueUpdateJob(self.ctx, gd if build.installed(gd) else '',
                                                a.continue_update, self.settings.get('dump')), 'home')
        elif build.installed(gd):
            self.show('home')
            self.after_update_notice()
            if left and not self.message:
                self.message = (f'NX2Saria was closed or stopped during {left["task"]}, which did not finish. Play '
                                'starts the last finished build; Rebuild the Game finishes what was left.')
                self.render()
            if self.install_staged('a staged update waited for the launcher to start'):
                return
            if a.play or a.play_window == 'mods_build':
                self.log_play_window('build_then_play')
                self.play()
                return
            self.log_play_window('home')
            if self.settings.get('auto_check'):
                self.check_now()
            self.home_reports()
        else:
            if left and not self.message:
                self.message = (f'NX2Saria was closed or stopped during {left["task"]}, which did not finish. Begin '
                                'Installation goes on from the steps that were done.')
            self.show('first_run')
            self.log_first_run()
            self.find_dumps()
            self.offer_new_launcher()
            self.log_play_window('home')

    def log_play_window(self, action):
        reason = self.args.play_window
        if reason in activation.PLAY_WINDOW_REASONS:
            self.ctx.log(f'launcher: play window ui=tk reason={reason} action={action}')

    def home_reports(self, after=''):
        if self.reports_started or self.args.selftest or self.screen != 'home':
            return
        if self.offer_new_launcher(after):
            return
        if not build.installed(self.settings.get('game_dir')):
            return
        self.reports_started = True
        self.start_reports(after)

    def start_reports(self, after=''):
        self.after_game_reports(startup=True)
        if not self.message and self.reporter.take_notice():
            self.message = REPORTS_ON_NOTICE
            self.render()
        if self.reporter.question_due():
            if after:
                self.ctx.log(f'telemetry: the question opens after {after}, without its countdown')
            self.open_question(countdown=not after)
        else:
            self.offer_crash_log()

    def open_screen(self, name):
        if not telemetry.enabled():
            self.ctx.log(f'--screen {name}: no telemetry server is set (NX2SARIA_TELEMETRY_URL); the screen is hidden')
            return
        if name == 'sent':
            self.open_sent('home')
        elif name == 'consent':
            self.open_question(preview=True)
        elif name == 'crash':
            self.open_crash_offer_preview()
        elif name in ('reports', 'comment'):
            self.show(name)

    def shell_rolled_back(self):
        return versions.display(self.args.rolled_back or '') == versions.display(self.layout.version)

    def offer_new_launcher(self, after=''):
        if not self.new_launcher_due or self.screen not in ('home', 'first_run'):
            return False
        self.new_launcher_due = False
        setting = activation.read_ui(self.layout)
        shell = activation.usable_shell(self.layout, updater.current(self.layout))
        if setting != 'ask' or not shell:
            self.ctx.log(f'launcher choice: not offered: setting={setting} usable_shell={shell or "none"}')
            return False
        self.new_launcher_back, self.new_launcher_after = self.screen, after
        self.new_launcher_opened = time.monotonic()
        self.ctx.log(f'launcher choice: offering the new launcher shell={shell}')
        self.show('try_electron')
        return True

    def try_electron_desc(self):
        return {'title': 'Try the new launcher?',
                'text': ['A new NX2Saria launcher is ready on this PC, with the same game, saves and settings.',
                         'Try the New Launcher closes this window and opens it. If it does not start, this launcher '
                         'comes back by itself.'],
                'fine': ['You can change this later in Settings > Launcher, in either launcher.']}

    def rows_try_electron(self):
        return [
            Row('action', 'Try the New Launcher', on=lambda: self.answer_new_launcher(True), height=44,
                desc=self.try_electron_desc),
            Row('action', 'Keep This One', on=lambda: self.answer_new_launcher(False), height=44,
                desc=self.try_electron_desc),
        ]

    def choose_launcher(self, value):
        try:
            activation.choose_ui(self.layout, value, updater.current(self.layout), self.ctx.log)
        except (OSError, ValueError, activation.JournalError) as e:
            self.ctx.log(f'launcher choice: {value} could not be saved: {e}')
            self.message = f'The choice could not be saved: {e}'
            return False
        return True

    def answer_new_launcher(self, yes):
        if self.screen != 'try_electron':
            return
        value = 'auto' if yes else 'tk'
        self.ctx.log(f'launcher choice: offer answered {"try" if yes else "keep"} ui={value}')
        if self.choose_launcher(value) and yes:
            if self.restart_for_choice():
                return
            self.message = 'Start NX2Saria again to open the new launcher.'
        self.leave_new_launcher()

    def leave_new_launcher(self):
        if self.new_launcher_back == 'home':
            self.show('home', 0)
            self.home_reports(self.new_launcher_after)
        else:
            self.show(self.new_launcher_back)

    def restart_for_choice(self):
        if not winsys.can_restart(self.layout):
            self.ctx.log('launcher choice: no start entry to restart through; it applies at the next start')
            return False
        self.relaunch = []
        self.message = 'Opening the new launcher…'
        if self.bg.staging():
            self.bg.job.cancel()
        self.bg.stop_shell(5.0)
        self.sounds.stop()
        self.render()
        self.root.after(200, self.root.destroy)
        return True

    def launcher_row(self):
        if not activation.current_shell(self.layout):
            return Row('value', 'Launcher', 'Python Tk', 'dim',
                       desc=('The new launcher (Electron) is not available on this PC yet. It downloads after an '
                             'update check, once this version can start it.',))

        def get():
            return LAUNCHER_NAMES['auto' if activation.read_ui(self.layout) == 'auto' else 'tk']

        def flip():
            if self.choose_launcher('tk' if get() == LAUNCHER_NAMES['auto'] else 'auto'):
                self.message = NEXT_OPEN
        return Row('enum', 'Launcher', options=tuple(LAUNCHER_NAMES.values()), get=get, left=flip, right=flip,
                   desc=(f'Electron is the new launcher; Python Tk is this one. {NEXT_OPEN}',))

    def after_update_notice(self):
        if self.args.rolled_back and self.shell_rolled_back():
            self.message = SHELL_FAILED_NOTICE
        elif self.args.rolled_back:
            self.message = (f'Version {self.args.rolled_back} did not start, so NX2Saria went back to '
                            f'{versions.display(self.layout.version)}.')

    def show(self, screen, focus=None):
        if screen != self.screen and self.screen is not None and self.animated():
            deeper = DEPTH.get(screen, 1) >= DEPTH.get(self.screen, 0)
            self.slide = float(self.X(44) if deeper else -self.X(44))
        self.close_hex()
        self.close_overlay()
        self.screen = screen
        self.rows = getattr(self, 'rows_' + screen)()
        idx = self.focusables()
        self.focus = focus if focus is not None and focus in idx else (idx[0] if idx else 0)
        if screen == 'job' and focus is None:
            self.focus = self.job_focus()
        if screen in ('sent_view', 'comment', 'mod_gb'):
            self.open_overlay()
        self.render()

    def log_first_run(self):
        gd = self.game_dir()
        chosen = 'chosen' if self.settings.get('game_dir') else 'default'
        dump = self.settings.get('dump')
        self.ctx.log(f'first run: install folder {gd} ({chosen}), {free_gb(gd) + partial_image_gb(gd):.0f} GB free '
                     f'there; dump {dump or "not chosen yet"}')

    def find_dumps(self):
        import threading
        extra = [self.args.source] if self.args.source else []
        extra.append(str(self.layout.root.parent))

        drives = []
        if sys.platform.startswith('linux'):
            from ..platform.linux import mounted_drives
            drives = mounted_drives()

        def work():
            t0 = time.monotonic()
            try:
                report = {}
                found = gamefiles.find_dumps(self.layout, extra, drives=drives, report=report)
                where = ', '.join(str(d) for d in gamefiles.candidate_dirs(extra)) + ' and their folders'
                if drives:
                    where += (f'; the drives {", ".join(str(d) for d in drives)}, {gamefiles.DRIVES_DEPTH} levels deep'
                              + (f', stopped after {gamefiles.DRIVES_SECONDS:.0f} s' if report.get('stopped') else ''))
                said = f'{len(found)} found, newest {found[0]}' if found else 'none found'
                self.ctx.log(f'dump search: {said} ({report.get("folders", 0)} folders in '
                             f'{time.monotonic() - t0:.1f} s; looked in {where})')
            except Exception as e:
                self.ctx.log(f'dump search: {e}')
                found = []
            self.root.after(0, lambda: self.dumps_found(found))
        self.dump_search = threading.Thread(target=work, daemon=True)
        self.dump_search.start()

    def dumps_found(self, found):
        self.dumps = found
        if found and not self.settings.get('dump'):
            self.settings['dump'] = str(found[0])
            self.settings.save()
            self.fonts_from_game('', str(found[0]))
        if self.screen == 'first_run':
            self.show('first_run', self.focus)

    def game_dir(self):
        return self.settings.get('game_dir') or str(self.layout.default_game_dir())

    def rows_first_run(self):
        dump = self.settings.get('dump')
        if dump:
            dump_value, dump_style, check = Path(dump).name, 'normal', True
            where = str(Path(dump).parent)
            dump_desc = (f'Your dump: {Path(dump).name}, in {where}. Select this row to choose another .nup file.',)
        elif self.dumps is None:
            dump_value, dump_style, check = 'Looking for your dump…', 'dim', False
            dump_desc = ('Looking for your dump of Ocarina of Time in Downloads, Desktop, Documents, '
                         + ('the drives mounted under /mnt and /media ' if sys.platform.startswith('linux') else '')
                         + 'and the folder the setup ran from.',)
        else:
            dump_value, dump_style, check = 'Choose your .nup file', 'salmon', False
            dump_desc = ('Choose your own dump of Ocarina of Time with the 1.1.1 update, as one .nup file. None was '
                         'found in Downloads, Desktop or Documents'
                         + (', nor on the drives mounted under /mnt and /media' if sys.platform.startswith('linux')
                            else '') + '.',)
        gd = self.game_dir()
        need = INSTALL_SPACE_GB
        free = free_gb(gd) + partial_image_gb(gd)
        folder_desc = (f'The game is built into this folder. {free:.0f} GB free on {drive_of(gd)}; the game needs '
                       f'about {need} GB. Select this row to choose another folder.',)
        builds_on = build.builds_on(gd)
        if builds_on and not dump:
            dump_value, dump_style, check = 'Not needed', 'dim', False
            dump_desc = ('This folder already holds the game files of an earlier build, so Begin Installation builds '
                         'the game again from them and does not read a dump.',)
        ready = bool(dump) or builds_on
        tools = (' It downloads 170 MB of build tools first.'
                 if toolchain.download_due(self.layout, self.ctx.version) else '')
        if builds_on:
            begin_desc = (f'Build the game again from the game files already in this folder; the dump is not read. '
                          f'{UPDATE_TAKES}{tools}',)
        elif ready:
            begin_desc = (f'Build Ocarina of Time on this PC from your own dump. It takes 20 to 45 minutes, once, and '
                          f'downloads 170 MB of build tools. The game needs about {need} GB on {drive_of(gd)} '
                          f'({free:.0f} GB free).',)
        else:
            begin_desc = ('Choose your dump first: select Game Dump above.',)
        return [
            Row('value', 'Game Dump', dump_value, dump_style, big=True, check=check, on=self.choose_dump,
                desc=dump_desc),
            Row('value', 'Install Folder', gd, big=True, on=self.choose_folder, desc=folder_desc),
            Row('divider'),
            *([self.toggle('Desktop Shortcut', 'desktop_shortcut',
                           'Put an NX2Saria shortcut on the desktop. The Start menu always has one.')]
              if os.name == 'nt' else []),
            self.toggle('Check for Updates at Start', 'auto_check',
                        'Look for a new version of NX2Saria when the launcher opens, and every hour while it stays '
                        'open. A new version downloads in the background and installs when you are not playing; '
                        'Settings can make it wait until you choose Updates.'),
            self.channel_row(),
            Row('divider'),
            Row('action', 'Begin Installation', on=self.begin_install, desc=begin_desc, enabled=True),
        ]

    def toggle(self, label, key, desc):
        def on(v):
            if key == 'warn_low_commit':
                commit.set_warning_enabled(self.settings, v, self.ctx.log)
            else:
                self.settings[key] = bool(v)
                self.settings.save()
            if key == 'desktop_shortcut':
                winsys.desktop_shortcut(self.layout, bool(v))
        return Row('toggle', label, on=on, get=lambda: bool(self.settings.get(key)), desc=(desc,))

    def channel_row(self):
        def flip():
            self.settings['channel'] = 'preview' if self.settings.get('channel') == 'stable' else 'stable'
            self.settings.save()
            self.release, self.checked_at = None, 0
        return Row('enum', 'Update Channel', options=('Stable', 'Preview'),
                   get=lambda: 'Preview' if self.settings.get('channel') == 'preview' else 'Stable',
                   left=flip, right=flip,
                   desc=('Stable gets each finished release. Preview also gets test builds before they are '
                         'released, which may have new problems.',))

    def discord_row(self, game_dir):
        def on(v):
            if self.game_busy(game_dir):
                self.message = ('Quit the game first, or switch Discord Status in the game\'s menu (Game tab): the '
                                'game writes its settings file while it runs.')
                return
            try:
                gameini.put(game_dir, 'discord', 'discord_rpc', '1' if v else '0')
                self.message = ''
            except OSError as e:
                self.message = f'The game\'s settings could not be written: {e}'

        def get():
            try:
                return gameini.get(game_dir, 'discord_rpc') != '0'
            except OSError:
                return True
        return Row('toggle', 'Discord Status', on=on, get=get,
                   desc=('Set your own Discord application ID as NX2SARIA_DISCORD_APP_ID or discord_app_id in '
                         'nx2saria.ini; no application ID is built in. The activity includes play time, and Discord '
                         'shows the name registered to your ID. The game\'s menu switches it too (Game tab).',))

    def choose_dump(self):
        start = str(Path(self.settings.get('dump')).parent) if self.settings.get('dump') else str(Path.home())
        path = winsys.pick(self.root, 'file', 'Choose your Ocarina of Time dump', start,
                           [('Game dump', '*.nup'), ('All files', '*.*')], self.ctx.log)
        if not path:
            return
        if not gamefiles.is_game_nup(self.layout, path):
            self.message = f'{Path(path).name} is not a dump of Ocarina of Time.'
            self.render()
            return
        self.settings['dump'] = path
        self.settings.save()
        self.message = ''
        self.fonts_from_game('', path)
        self.show(self.screen, self.focus)

    def choose_folder(self):
        path = winsys.pick(self.root, 'folder', 'Choose the folder for the game', str(Path(self.game_dir()).parent),
                           log=self.ctx.log)
        if not path:
            return
        self.settings['game_dir'] = str(install_folder(path))
        self.settings.save()
        self.show(self.screen, self.focus)

    def begin_install(self):
        dump = self.settings.get('dump')
        gd = self.game_dir()
        if not dump and not build.builds_on(gd):
            self.focus = 0
            self.choose_dump()
            return
        if build.builds_on(gd):
            self.ctx.log(f'install: {gd} holds the game files of an earlier build: the game is built again from them'
                         + ('' if dump else ', with no dump chosen'))
        too_long = long_path_problem(gd)
        if too_long:
            self.message = App.friendly(too_long)
            self.render()
            return
        drop_partial_image(gd)
        if free_gb(gd) < INSTALL_SPACE_GB and not (Path(gd) / 'romfs' / 'romfs.bin').is_file():
            self.message = f'{drive_of(gd)} has {free_gb(gd):.0f} GB free; the game needs about {INSTALL_SPACE_GB} GB.'
            self.render()
            return
        self.settings['game_dir'] = gd
        self.settings.save()
        if self.settings.get('desktop_shortcut'):
            winsys.desktop_shortcut(self.layout, True)
        self.run_job(jobs.InstallJob(self.ctx, dump or '', gd), 'home', back='first_run')

    def rows_home(self):
        gd = self.settings.get('game_dir')
        built = build.built_version(gd)
        mine = versions.display(self.layout.version)
        play_value = 'Ocarina of Time'
        staged = self.bg.ready(self.release)
        if staged:
            upd = Row('value', 'Updates', f'Ready · {staged["version"]}', 'orange_arrow', big=True, icon='refresh',
                      badge=True, on=self.start_update, focus_value=True, desc=lambda: self.staged_desc(staged),
                      short=('Ready',))
        elif self.bg.staging():
            upd = Row('value', 'Updates', f'Downloading {self.bg.job.ver}', 'orange_arrow', big=True,
                      icon='refresh', on=self.start_update, focus_value=True, desc=self.staging_desc,
                      short=('Downloading…',))
        elif self.release and jobs.update_available(self.ctx, self.release):
            nv = versions.display(self.release.version)
            upd = Row('value', 'Updates', f'Version {nv}', 'orange_arrow', big=True, icon='refresh', badge=True,
                      on=self.start_update, focus_value=True, desc=self.update_desc, short=(nv,))
        elif self.check and self.check.result is None:
            upd = Row('value', 'Updates', 'Checking…', 'dim', big=True, icon='refresh', on=lambda: None,
                      desc=('Looking for a new version of NX2Saria.',))
        elif self.check_error:
            upd = Row('value', 'Updates', 'Could not check', 'dim', big=True, icon='refresh',
                      on=lambda: self.check_now(force=True),
                      desc=(f'The update check failed: {self.check_error}', 'Select this row to try again.'))
        elif self.checked_at:
            upd = Row('value', 'Updates', f'Up to Date · {mine}', 'normal', big=True, icon='refresh', check=True,
                      on=lambda: self.check_now(force=True), short=(f'Latest · {mine}', 'Up to Date'),
                      desc=(f'{mine} is the newest version. Checked {self.ago(self.checked_at)}.',
                            'Select this row to check again.'))
        else:
            upd = Row('value', 'Updates', f'Version {mine}', 'normal', big=True, icon='refresh',
                      on=lambda: self.check_now(force=True), short=(mine,),
                      desc=(f'You have NX2Saria {mine}. Select this row to look for a new version.',))
        unfinished = not built and build.installed(gd)
        rebuild_value = (f'Built with {versions.display(built)}' if built else
                         'Not Finished' if unfinished else 'Not built')
        rebuild_style = 'normal' if versions.display(built) == mine else 'salmon'
        play_desc = ('Start Ocarina of Time. The launcher steps aside while you play and comes back when you quit.',)
        if built and versions.display(built) != mine:
            play_desc += (f'The game was built with {versions.display(built)}. Rebuild the Game brings it to {mine}.',)
        elif unfinished:
            play_desc += (f'The last rebuild of the game did not finish, so Play starts the build from before it. '
                          f'Rebuild the Game finishes it and brings the game to {mine}; your dump is not needed.',)
        if staged and self.settings.get('auto_install'):
            play_desc += (f'NX2Saria {staged["version"]} is downloaded and installs after you quit the game.',)
        kernel_row = []
        if sys.platform.startswith('linux') and getattr(self.ctx, 'write_watch', None):
            from ..platform import linux
            warn = linux.write_watch_text(self.ctx.write_watch)
            if warn:
                play_desc = (warn[1],) + play_desc
                kernel_row = [Row('value', 'Linux Kernel', warn[0], 'salmon', on=lambda: None, desc=(warn[1],))]
        if self.message:
            play_desc = (self.message,) + play_desc
        return [
            Row('value', 'Play', play_value, big=True, icon='play', on=self.play, desc=play_desc),
            *kernel_row,
            upd,
            Row('divider'),
            Row('value', 'Game Folder', gd, on=lambda: self.open(gd),
                desc=('Open the game folder. The game keeps your save in its profile folder, settings in nx2saria.ini '
                      '(or an existing nx2navi.ini), and logs in logs. Its saves folder holds imports and backups.',)),
            self.saves_row(gd),
            self.mods_row(gd),
            Row('value', 'Rebuild the Game', rebuild_value, rebuild_style, on=self.start_rebuild,
                desc=('Build the game again from the files of the last build. Only what changed is compiled. Use it '
                      'after changing build tools, or if the game stopped starting.',)),
            Row('value', 'Customize Launcher', art.THEMES[art.theme]['label'], 'arrow',
                on=lambda: self.show('customize'),
                desc=('Colour scheme, background picture, animations and sounds.',)),
            Row('value', 'Settings', '', 'arrow', on=lambda: self.show('settings'),
                desc=('Updates, the game folder, the logs and uninstalling.',)),
        ]

    def rows_customize(self):
        names = list(art.THEMES)
        custom = bool(self.settings.get('background'))

        def scheme(d):
            self.settings['theme'] = names[(names.index(art.theme) + d) % len(names)]
            self.settings.save()
            art.set_theme(self.settings['theme'], self.custom_colors())
            self.rows = self.rows_customize()
            self.apply_look()

        def dim(d):
            now = self.settings.get('background_dim', 40)
            at = min(range(len(DIMS)), key=lambda i: abs(DIMS[i] - now))
            self.settings['background_dim'] = DIMS[max(0, min(len(DIMS) - 1, at + d))]
            self.settings.save()
            self.apply_look()

        def animations(v):
            self.settings['animations'] = bool(v)
            self.settings.save()
            self.cur_xy = None
            self.slide = 0.0
            self.apply_look()

        def sounds(d):
            keys = [k for k, _ in SOUND_LEVELS]
            now = self.settings.get('sounds')
            at = keys.index(now if now in keys else sound.DEFAULT_LEVEL)
            self.settings['sounds'] = keys[max(0, min(len(keys) - 1, at + d))]
            self.settings.save()
            self.sounds.set_level(self.settings['sounds'])
            self.sounds.play('select')

        bg_desc = ('Use a picture of your own as the background.',)
        if self.look_message:
            bg_desc = (self.look_message,) + bg_desc
        rows = [
            Row('enum', 'Color Scheme', get=lambda: art.THEMES[art.theme]['label'],
                left=lambda: scheme(-1), right=lambda: scheme(1),
                desc=('The launcher\'s colours. Custom lets you pick your own.',)),
        ]
        if art.theme == 'custom':
            rows += [Row('value', CUSTOM_LABELS[slot], art.CUSTOM[slot], 'swatch',
                         on=lambda sl=slot: self.open_picker(sl), desc=(CUSTOM_DESC[slot],))
                     for slot in art.CUSTOM_SLOTS]
        rows += [
            Row('value', 'Background', Path(self.settings['background']).name if custom else 'Choose a Picture',
                'arrow', on=self.choose_background, desc=bg_desc),
        ]
        if custom:
            rows += [
                Row('enum', 'Background Dimming', get=lambda: f'{self.settings.get("background_dim", 40)} %',
                    left=lambda: dim(-1), right=lambda: dim(1),
                    desc=('Darkens your picture so the text stays easy to read.',)),
                Row('value', 'Remove Background', '', 'arrow', on=self.clear_background,
                    desc=('Go back to the colour scheme\'s own background.',)),
            ]
        rows += [
            Row('divider'),
            Row('toggle', 'Animations', on=animations, get=lambda: bool(self.settings.get('animations')),
                desc=('A gliding cursor, sliding screens and drifting sparks.',)),
            Row('enum', 'Sounds', get=lambda: dict(SOUND_LEVELS).get(self.settings.get('sounds'),
                                                                     dict(SOUND_LEVELS)[sound.DEFAULT_LEVEL]),
                left=lambda: sounds(-1), right=lambda: sounds(1),
                desc=('The game\'s select and back sounds. Low by default.',)),
            Row('divider'),
        ]
        if os.name == 'nt' or sys.platform.startswith('linux'):
            rows += [self.steam_row(), Row('divider')]
        rows += [
            Row('action', 'Back', on=lambda: self.show('home', self.home_row('Customize Launcher')), height=40,
                desc=('Back to the main menu.',)),
        ]
        return rows

    def custom_colors(self):
        return {slot: self.settings.get('custom_' + slot, '') for slot in art.CUSTOM_SLOTS}

    def open_picker(self, slot):
        h = art.CUSTOM.get(slot) or art.CUSTOM_DEFAULT[slot]
        hh, ss, vv = colorsys.rgb_to_hsv(*(int(h[i:i + 2], 16) / 255.0 for i in (1, 3, 5)))
        self.pick = {'slot': slot, 'h': hh, 's': ss, 'v': vv}
        self.show('color', 0)

    def pick_hex(self):
        p = self.pick
        return art.hexcode(*colorsys.hsv_to_rgb(p['h'], p['s'], p['v']))

    def pick_step(self, key, d):
        p = self.pick
        if key == 'h':
            p['h'] = (round(p['h'] * 72) + d) % 72 / 72.0
        else:
            p[key] = max(0.0, min(1.0, (round(p[key] * 20) + d) / 20.0))
        self.pick_changed(final=True)

    def pick_changed(self, final):
        if not self.pick:
            return
        self.settings['custom_' + self.pick['slot']] = self.pick_hex()
        if final:
            self.settings.save()
        if self.screen == 'color':
            self.rows = self.rows_color()
            self.render()
        self.look_soon(0 if final else 120)

    def look_soon(self, ms):
        if self.look_after:
            self.root.after_cancel(self.look_after)
        self.look_after = self.root.after(ms, self.look_now)

    def look_now(self):
        self.look_after = None
        self.apply_look()

    def pick_reset(self):
        slot = self.pick['slot']
        self.settings['custom_' + slot] = ''
        self.settings.save()
        art.CUSTOM[slot] = art.CUSTOM_DEFAULT[slot]
        self.open_picker(slot)
        self.focus = next(i for i, r in enumerate(self.rows) if r.label == 'Reset')
        self.apply_look()

    def pick_done(self):
        slot = self.pick['slot'] if self.pick else 'background'
        if self.look_after:
            self.root.after_cancel(self.look_after)
            self.look_after = None
            self.apply_look()
        rows = self.rows_customize()
        self.show('customize', next((i for i, r in enumerate(rows) if r.label == CUSTOM_LABELS[slot]), 0))

    def rows_color(self):
        p = self.pick
        return [
            Row('enum', 'Hue', get=lambda: f'{round(p["h"] * 360) % 360}°',
                left=lambda: self.pick_step('h', -1), right=lambda: self.pick_step('h', 1)),
            Row('enum', 'Saturation', get=lambda: f'{round(p["s"] * 100)} %',
                left=lambda: self.pick_step('s', -1), right=lambda: self.pick_step('s', 1)),
            Row('enum', 'Brightness', get=lambda: f'{round(p["v"] * 100)} %',
                left=lambda: self.pick_step('v', -1), right=lambda: self.pick_step('v', 1)),
            Row('value', 'Hex Code', self.pick_hex().upper(), 'arrow', on=self.type_hex),
            Row('divider'),
            Row('value', 'Reset', '', 'arrow', on=self.pick_reset),
            Row('divider'),
            Row('action', 'Done', on=self.pick_done, height=40),
        ]

    def picker_at(self, x, y, part=None):
        X, p = self.X, self.pick

        def inside(box, m=0):
            x0, y0, x1, y1 = box
            return X(x0) - X(m) <= x <= X(x1) + X(m) and X(y0) - X(m) <= y <= X(y1) + X(m)

        def frac(v, a, b):
            return max(0.0, min(1.0, (v - X(a)) / max(1, X(b) - X(a))))
        sx0, sy0, sx1, sy1 = SQUARE
        bx0, _, bx1, _ = BAR
        if part == 'square' or (part is None and inside(SQUARE, 4)):
            p['s'] = frac(x, sx0, sx1)
            p['v'] = 1 - frac(y, sy0, sy1)
            part = 'square'
        elif part == 'bar' or (part is None and inside(BAR, 8)):
            p['h'] = min(frac(x, bx0, bx1), 0.9999)
            part = 'bar'
        else:
            return None
        self.pick_changed(final=False)
        return part

    def type_hex(self):
        r = self.focused()
        if self.hex_entry or not r or not r.value_rect:
            return
        x0, y0, x1, y1 = r.value_rect
        X = self.X
        e = tk.Entry(self.canvas, font=self.f['label'], bg=P['value'], fg=P['value_text'],
                     insertbackground=P['value_text'], selectbackground=P['orange'], selectforeground=P['on_text'],
                     relief='flat', justify='center', highlightthickness=1, highlightcolor=P['orange'],
                     highlightbackground=P['value_border'])
        e.insert(0, self.pick_hex().upper())
        e.select_range(0, 'end')
        self.hex_entry = e
        self.canvas.create_window(x0 + X(3), y0 + X(3), anchor='nw', window=e, width=x1 - x0 - X(6),
                                  height=y1 - y0 - X(6), tags='hexentry')
        e.focus_set()

        def take(ev):
            self.hex_typed(e.get())
            return 'break'

        def leave(ev):
            self.close_hex()
            return 'break'
        for key in ('<Return>', '<KP_Enter>'):
            e.bind(key, take)
        e.bind('<Escape>', leave)
        for key in ('<Up>', '<Down>', '<space>'):
            e.bind(key, lambda ev: 'break')
        e.bind('<FocusOut>', lambda ev: self.close_hex())

    @staticmethod
    def parse_hex(text):
        t = text.strip().lstrip('#').lower()
        if len(t) == 3:
            t = ''.join(ch * 2 for ch in t)
        return tuple(int(t[i:i + 2], 16) for i in (0, 2, 4)) if art.HEX.match('#' + t) else None

    def hex_typed(self, text):
        got = self.parse_hex(text)
        if got is None:
            self.sounds.play('back')
            self.hex_entry.select_range(0, 'end')
            return
        self.sounds.play('select')
        hh, ss, vv = colorsys.rgb_to_hsv(*(v / 255.0 for v in got))
        self.pick.update(h=hh, s=ss, v=vv)
        self.close_hex()
        self.pick_changed(final=True)

    def close_hex(self):
        if self.hex_entry:
            e, self.hex_entry = self.hex_entry, None
            self.canvas.delete('hexentry')
            e.destroy()
            try:
                self.root.focus_force()
            except tk.TclError:
                pass

    def draw_picker(self):
        c, X, s, p = self.canvas, self.X, self.s, self.pick
        bx, by, bw, bh = self.side_box()
        self.text(X(bx + 26), X(by + 34), CUSTOM_LABELS[p['slot']], self.f['heading'], P['text_bright'])
        sx0, sy0, sx1, sy1 = SQUARE
        sw, sh = X(sx1) - X(sx0), X(sy1) - X(sy0)
        hue = round(p['h'], 3)
        square = self.sprite(('square', sw, sh, hue), lambda: art.color_square(sw, sh, hue))
        c.create_rectangle(X(sx0) - 1, X(sy0) - 1, X(sx0) + sw, X(sy0) + sh, outline=P['value_border'], tags='dyn')
        c.create_image(X(sx0), X(sy0), anchor='nw', image=square, tags='dyn')
        size = X(18)
        mark = self.sprite(('mark', size), lambda: art.picker_mark(size, s))
        c.create_image(X(sx0) + round(p['s'] * sw), X(sy0) + round((1 - p['v']) * sh), image=mark, tags='dyn')
        bx0, by0, bx1, by1 = BAR
        bw_, bh_ = X(bx1) - X(bx0), X(by1) - X(by0)
        bar = self.sprite(('hues', bw_, bh_), lambda: art.hue_bar(bw_, bh_))
        c.create_rectangle(X(bx0) - 1, X(by0) - 1, X(bx0) + bw_, X(by0) + bh_, outline=P['value_border'], tags='dyn')
        c.create_image(X(bx0), X(by0), anchor='nw', image=bar, tags='dyn')
        c.create_image(X(bx0) + round(p['h'] * bw_), X(by0) + bh_ // 2, image=mark, tags='dyn')
        hexc = self.pick_hex()
        c.create_rectangle(X(bx0), X(452), X(bx0 + 64), X(500), fill=hexc, outline=P['value_border'], tags='dyn')
        self.text(X(bx0 + 80), X(476), hexc.upper(), self.f['label'], P['text_bright'])
        self.text(X(bx + 26), X(526), 'Click or drag the square and the bar.', self.f['small'], P['muted'])

    def steam_row(self):
        found = steam.find_steam()
        if sys.platform.startswith('linux') and found and steam.is_flatpak_root(found[0]) and \
                not steam.native_steam_roots():
            if not self.steam_flatpak_logged:
                accounts = steam.flatpak_accounts()
                if accounts:
                    for number, _cfg in accounts:
                        self.ctx.log(f'steam: account {number}: skipped Flatpak Steam; default sandbox has no host access')
                else:
                    self.ctx.log('steam: Flatpak shortcut skipped; default sandbox has no host access')
                self.steam_flatpak_logged = True
            return Row('value', 'Add to Steam', 'Flatpak not supported', 'dim',
                       desc=('The default Steam Flatpak sandbox cannot run the installed launcher. Use native Steam.',))
        behavior = 'Close Steam before adding it; it will not be restarted automatically.' \
            if sys.platform.startswith('linux') else 'Steam restarts while it is added.'
        desc = ('Adds Ocarina of Time (NX2Saria) to Steam with the leaf icon and artwork from your game.', behavior)
        if self.steam_message:
            desc = (self.steam_message,) + desc
        if self.steam_busy:
            value, style = 'Adding…', 'dim'
        elif not found:
            value, style = 'Steam not found', 'dim'
        else:
            present = steam.added() if sys.platform.startswith('linux') else steam.added(found[0])
            value, style = ('Added' if present else ''), 'arrow'
        return Row('value', 'Add to Steam', value, style, on=self.add_to_steam, desc=desc)

    def add_to_steam(self):
        import threading
        if self.steam_busy:
            return
        gd = self.settings.get('game_dir')
        if not steam.find_steam():
            self.steam_message = 'Steam is not installed on this PC.'
            self.ctx.log('steam: no Steam installation')
            self.sounds.play('back')
            self.show('customize', self.focus)
            return
        if not gd or not game_executable(gd).is_file():
            self.steam_message = 'The game is not built yet.'
            self.sounds.play('back')
            self.show('customize', self.focus)
            return
        self.steam_busy = True
        self.steam_message = 'Adding to Steam…'
        self.sounds.play('select')
        self.show('customize', self.focus)
        dump = self.settings.get('dump')

        def work():
            try:
                text, ok = steam.add(self.layout, gd, dump, self.ctx.log), True
            except steam.SteamError as e:
                text, ok = str(e), False
            except Exception as e:
                import traceback
                self.ctx.log('steam: ' + traceback.format_exc())
                text, ok = f'Adding to Steam failed: {e}', False
            self.ctx.log(f'steam: {text}')
            self.root.after(0, lambda: self.steam_done(text, ok))
        threading.Thread(target=work, daemon=True).start()

    def steam_done(self, text, ok):
        self.steam_busy = False
        self.steam_message = text
        if not ok:
            self.sounds.play('back')
        if self.screen == 'customize':
            self.show('customize', self.focus)

    def choose_background(self):
        start = self.settings.get('background')
        start = str(Path(start).parent) if start and Path(start).parent.is_dir() else \
            str(winsys.known_folder('pictures') or Path.home())
        pattern = ' '.join('*' + t for t in picture.TYPES)
        path = winsys.pick(self.root, 'file', 'Choose a background picture', start,
                           [('Pictures', pattern), ('All files', '*.*')], self.ctx.log)
        if not path:
            return
        try:
            picture.keep(path, self.bg_store, self.root)
        except (picture.PictureError, OSError, MemoryError, ValueError) as e:
            self.ctx.log(f'background: {path}: {e!r}')
            self.look_message = str(e) if isinstance(e, picture.PictureError) else \
                f'{Path(path).name} could not be used as the background: {e}'
            self.sounds.play('back')
            self.show('customize', self.focus)
            return
        self.look_message = ''
        self.settings['background'] = str(Path(path))
        self.settings.save()
        self.apply_look()
        self.show('customize', self.focus)

    def clear_background(self):
        self.settings['background'] = ''
        self.settings.save()
        try:
            self.bg_store.unlink(missing_ok=True)
        except OSError as e:
            self.ctx.log(f'background: {e}')
        self.look_message = ''
        self.apply_look()
        self.show('customize', 1)

    def save_waiting(self, gd):
        if gd and Path(gd).is_dir():
            try:
                saves.ensure_saves_dir(gd)
                return saves.waiting(gd)[0] is not None
            except OSError:
                pass
        return False

    def saves_row(self, gd):
        ready = self.save_waiting(gd)
        desc = ('Export your save into one zip, to attach to a bug report or give to another player, or import a '
                'save someone shared, a Switch save backup or an emulator\'s save.',)
        if ready:
            desc += ('A save waits in the saves folder of the game folder: select this row, then Import a Save.',)
        return Row('value', 'Saves', 'Import Waiting' if ready else '', 'orange_arrow' if ready else 'arrow',
                   on=lambda: self.show('saves'), desc=desc)

    def export_dir(self):
        return saves.export_destination(self.settings)

    def rows_saves(self):
        gd = self.settings.get('game_dir')
        ready = self.save_waiting(gd)
        out = self.export_dir()
        export_desc = ('Write your save into one zip file, to attach to a bug report or give to another player: every '
                       'save slot and a note of the NX2Saria and game versions, never your keys or game files. The '
                       'folder opens with the zip selected.',)
        if self.export_message:
            export_desc = (self.export_message,) + export_desc
        import_desc = ('Make a save someone shared (an NX2Saria-save zip) your save: every slot is replaced. Put the zip '
                       'into the saves folder of the game folder and select this row, or select this row and choose '
                       'the zip.', 'Your current save is copied to the saves folder first.')
        if gd and saves.pending_import(gd):
            import_desc += ('A save imported in the game\'s menu waits for the game\'s next start; an import here '
                            'replaces it.',)
        folder_desc = ('Bring in a save folder: a Switch save backup, an emulator\'s save, another NX2Saria install, or '
                       'one save slot (a folder named slot_00 to slot_05: only that slot is replaced).',
                       'Your current save is copied to the saves folder first.')
        if self.save_message:
            import_desc, folder_desc = (self.save_message,) + import_desc, (self.save_message,) + folder_desc

        def report(v):
            self.settings['export_with_log'] = bool(v)
            self.settings.save()
        return [
            Row('value', 'Export Save', out.name or str(out), on=self.export_save, desc=export_desc),
            Row('toggle', 'Add Log and Settings', on=report, get=lambda: bool(self.settings.get('export_with_log')),
                desc=(f'On: the zip also holds the game\'s latest log ({shown_path("logs", "nx2saria.log")}) and its '
                      'settings '
                      '(nx2saria.ini), which show what happened and with which settings. Existing installations may '
                      'still use nx2navi.log and nx2navi.ini. Keep it on for a bug report: '
                      'while the game has no save yet, Export Save then writes these two alone.',
                      'Off: the save alone, to give to another player.')),
            Row('value', 'Export To', str(out), on=self.choose_export_dir,
                desc=(f'Export Save writes into {out}.', 'Select this row to choose another folder.')),
            Row('divider'),
            Row('value', 'Import a Save', 'From the Saves Folder' if ready else 'Choose a Zip',
                'orange_arrow' if ready else 'arrow', on=lambda: self.import_saves(folder=False), desc=import_desc),
            Row('value', 'Import a Save Folder', 'Choose a Folder', 'arrow',
                on=lambda: self.import_saves(folder=True), desc=folder_desc),
            Row('value', 'Open Saves Folder', '', 'arrow',
                on=lambda: gd and Path(gd).is_dir() and self.open(saves.ensure_saves_dir(gd)),
                desc=('The saves folder of the game folder: saves to import, and a backup of each save an import '
                      'replaced.',)),
            Row('action', 'Back', on=lambda: self.show('home'), height=40, desc=('Back to the main menu.',)),
        ]

    def choose_export_dir(self):
        d = winsys.pick(self.root, 'folder', 'Choose where Export Save writes its zip', str(self.export_dir()),
                        log=self.ctx.log, mustexist=True)
        if d:
            self.settings['save_export_dir'] = str(Path(d))
            self.settings.save()
        self.show('saves', self.focus)

    def export_save(self):
        gd = self.settings.get('game_dir')
        if not gd or not Path(gd).is_dir():
            self.export_message = 'Install the game first.'
        else:
            try:
                r = saves.export_save(gd, self.export_dir(), bug_report=bool(self.settings.get('export_with_log')),
                                      version=versions.display(build.built_version(gd) or self.layout.version),
                                      log=self.ctx.log)
            except (saves.SaveError, OSError) as e:
                self.export_message = f'The save was not exported: {e}'
            else:
                extra = ' with the game\'s log and settings' if r['extras'] else ''
                self.export_message = f'Exported {r["files"]} files{extra} to {r["path"]}.'
                if not r['files']:
                    self.export_message = (f'The game has no save yet: exported its log and settings alone to '
                                           f'{r["path"]}.')
                try:
                    winsys.reveal(r['path'])
                except OSError:
                    pass
        self.show('saves', self.focus)

    def import_saves(self, folder):
        gd = self.settings.get('game_dir')
        if not gd or not Path(gd).is_dir():
            self.save_message = 'Install the game first.'
        elif (self.game_run and self.game_run.alive()) or saves.game_running(gd):
            self.save_message = 'Quit the game first: it keeps its save open while it runs.'
        else:
            try:
                src = None
                if folder:
                    src = winsys.pick(self.root, 'folder', 'Choose the folder with the save',
                                      str(saves.ensure_saves_dir(gd)), log=self.ctx.log, mustexist=True)
                    if not src:
                        return
                elif saves.waiting(gd)[0] is None:
                    src = winsys.pick(self.root, 'file', 'Choose the save to import', str(self.export_dir()),
                                      [('NX2Saria save', '*.zip'), ('All files', '*.*')], self.ctx.log)
                    if not src:
                        return
                r = saves.import_save(gd, src, log=self.ctx.log)
            except (saves.SaveError, OSError) as e:
                self.save_message = f'The save was not imported: {e}'
            else:
                self.save_message = self.imported_text(r)
        self.show('saves', self.focus)

    @staticmethod
    def imported_text(r):
        m = r.get('manifest')
        if m:
            text = (f'Save imported from {r["source"].name} (exported {str(m.get("exported", ""))[:10]} with NX2Saria '
                    f'{m.get("nx2navi") or "?"}).')
        elif r['slot']:
            text = f'Save imported into {r["slot"]}.'
        else:
            text = f'Save imported: {r["files"]} files from {r["source"].name}.'
        return text + (f' Your old save is in {shown_path("saves", r["backup"].name)}.' if r['backup'] else '')

    def mod_list(self, gd, details=True):
        if not gd or not Path(gd).is_dir():
            return []
        try:
            return mods.scan(gd, details=details)
        except OSError as e:
            self.ctx.log(f'mods: {e}')
            return []

    def mods_row(self, gd):
        found = self.mod_list(gd, details=False)
        try:
            waiting = mods.code_waiting(gd) if found else []
        except OSError:
            waiting = []
        on = sum(1 for m in found if m.enabled)
        desc = ('Mods change the game: its pictures, models, sounds, text or code. Put a mod you downloaded into the '
                'mods folder, its .zip, .7z or .rar file as it is or its folder, or select Mods and then Add a Mod: '
                'Play takes it in. Switch each mod on or off, and choose which wins where two change the same file.',)
        if waiting:
            desc += (f'{", ".join(waiting)} changes the game\'s code: Play first builds the game again with it, which '
                     'takes a few minutes.',)
        return Row('value', 'Mods', 'Build Waiting' if waiting else f'{on} On' if found else 'None',
                   'orange_arrow' if waiting else 'arrow', on=lambda: self.show('mods'), desc=desc)

    def mods_page_count(self, n, per):
        return max(1, -(-n // per))

    def rows_mods(self):
        gd = self.settings.get('game_dir')
        folder = mods.mods_dir(gd) if gd else Path('mods')
        found = self.mod_list(gd)
        try:
            self.gb_twins = mod_install.variants_on(gd) if found else []
        except OSError:
            self.gb_twins = []
        self.gb_check_updates(gd, found)
        over = mods.overlaps(found)
        pages = self.mods_page_count(len(found), MODS_PAGE)
        self.mods_page = max(0, min(pages - 1, self.mods_page))
        msg = (self.mods_message,) if self.mods_message else ()
        rows = [
            Row('value', 'Open Mods Folder', str(folder), on=self.open_mods,
                desc=msg + ('Open the mods folder: one folder for each mod. A mod you downloaded goes in as it came, '
                            'an archive (.zip, .7z or .rar) or a folder; Play unpacks archives into folders of their '
                            'own and moves a mod\'s files to where the game looks for them.',
                            'To remove a mod, select Remove a Mod, or switch it off here.')),
            Row('value', 'Add a Mod', 'Choose a File', 'arrow', on=lambda: self.add_mod(folder=False),
                desc=msg + ('Choose a mod you downloaded, a .zip, .7z or .rar file: it is unpacked into the mods '
                            'folder, ready for the game\'s next start.',)),
            Row('value', 'Add a Mod Folder', 'Choose a Folder', 'arrow', on=lambda: self.add_mod(folder=True),
                desc=msg + ('Choose the folder of a mod (one with a romfs, exefs or cheats folder in it, or an '
                            'atmosphere folder): it is copied into the mods folder.',)),
            Row('value', 'Add from GameBanana', 'Link or Number', 'arrow', on=self.gb_open,
                desc=msg + ('Paste the link of a mod\'s page on GameBanana (gamebanana.com/mods/...) or its number: the '
                            'launcher downloads it from there, checks it and puts it in the mods folder.',)),
        ]
        ready = [u for u in self.gb_updates.values() if u.files]
        if ready:
            rows.append(Row('value', 'Updates', f'{len(ready)} Available', 'orange_arrow',
                            on=lambda: self.show('mod_updates'),
                            desc=('GameBanana has a newer file for ' + ', '.join(u.name for u in ready) + '. Select to '
                                  'update: the mod keeps its name, its place in the load order and its On or Off.',)))
        if found:
            rows.append(Row('divider'))
        for m in found[self.mods_page * MODS_PAGE:(self.mods_page + 1) * MODS_PAGE]:
            u = self.gb_updates.get(m.name)
            label = (fit(self.f['label'], m.name, self.X(LABEL_W - 110)) + ' · Update' if u and u.files else
                     fit(self.f['label'], m.name, self.X(LABEL_W - 30)))
            if m.usable:
                rows.append(Row('toggle', label, on=lambda v, m=m: self.switch_mod(m, v), get=lambda m=m: m.enabled,
                                desc=lambda m=m: self.mod_desc(m, over)))
            else:
                rows.append(Row('value', label, 'Not Usable', 'salmon', on=lambda: None,
                                desc=lambda m=m: self.mod_desc(m, over)))
        if pages > 1:
            rows.append(Row('enum', 'More Mods', get=lambda: f'Page {self.mods_page + 1} of {pages}',
                            left=lambda: self.mods_turn(-1, 'mods'), right=lambda: self.mods_turn(1, 'mods'),
                            desc=(f'{len(found)} mods, {MODS_PAGE} to a page: left and right turn the pages.',)))
        if len(found) > 1:
            rows.append(Row('value', 'Load Order', '', 'arrow', on=lambda: self.show('mod_order'),
                            desc=('Where two mods change the same file, the one higher in the load order wins. Set '
                                  'the order here.',)))
        if found:
            rows.append(Row('value', 'Remove a Mod', '', 'arrow', on=lambda: self.show('mod_remove'),
                            desc=('Delete a mod from the mods folder: choose it, then confirm.',)))
        rows.append(Row('action', 'Back', on=lambda: self.show('home', self.home_row('Mods')), height=40,
                        desc=('Back to the main menu.',)))
        return rows

    def mods_turn(self, d, screen):
        self.mods_page += d
        self.show(screen, next((i for i, r in enumerate(getattr(self, 'rows_' + screen)()) if r.label == 'More Mods'),
                               None))

    def mod_desc(self, m, over):
        lines = [self.mods_message] if self.mods_message else []
        if not m.usable:
            lines.append(m.problem)
        what = []
        if m.files:
            what.append(f'replaces {len(m.files):,} of the game\'s files' if len(m.files) > 1 else
                        'replaces one of the game\'s files')
        if m.patches:
            what.append(f'patches the game\'s code ({m.patches} patch file{"s" if m.patches > 1 else ""})')
        if m.cheat_file:
            what.append('brings cheats, which the Cheats tab of the game\'s menu switches on and off')
        if what:
            lines.append('It ' + (', '.join(what[:-1]) + ' and ' + what[-1] if len(what) > 1 else what[0]) + '.')
        if m.name == mods.STAND_INS:
            lines.append('The launcher made it: stand-ins for game files its check found damaged, so that the game '
                         'can load what needs them.')
        src = mod_install.source_of(m.path)
        if src:
            what = ', '.join(str(x) for x in (src.get('description'), src.get('version')) if x)
            lines.append(f'From GameBanana: {src.get("mod_name", "")} by {src.get("author") or "an unnamed author"}'
                         + (f' ({what})' if what else '') + '.')
            u = self.gb_updates.get(m.name)
            if u and u.files:
                lines.append('An update is on GameBanana: select Updates above.')
            elif u and u.why == 'gone':
                lines.append('GameBanana no longer offers it: it stays as it is.')
            if m.enabled:
                twins = [n for mid, _name, names in self.gb_twins for n in names if mid == src['mod'] and n != m.name]
                if twins:
                    lines.append(f'{", ".join(twins)} is another variant of the same mod and is on too: where they '
                                 'change the same file, the one higher in the load order wins.')
        if m.other_version:
            lines.append(f'{m.other_version} of its code patch files are for another version of the game and are '
                         'left out.')
        for other, n, wins in over.get(m.name, [])[:3]:
            lines.append(f'{n:,} of its files are in {other} too: {"this mod" if wins else other} wins, being higher '
                         'in the load order.')
        if m.waiting and m.enabled:
            lines.append('Its code is not in the game yet: Play first builds the game again with it, which takes a '
                         'few minutes.')
        if m.usable:
            lines.append('On: the game loads it at its next start. Off: it stays in the mods folder, unused.')
        return {'title': m.name, 'text': lines}

    def game_busy(self, gd):
        return bool((self.game_run and self.game_run.alive()) or (gd and saves.game_running(gd)))

    def switch_mod(self, m, on):
        gd = self.settings.get('game_dir')
        if self.game_busy(gd):
            self.mods_message = 'Quit the game first: it reads the mods when it starts.'
            return
        try:
            mods.set_enabled(gd, m.name, on)
        except OSError as e:
            self.mods_message = f'The game\'s settings file could not be written: {e}'
            return
        m.enabled, self.mods_message = bool(on), ''
        self.ctx.log(f'mods: {m.name} {"on" if on else "off"}')

    def open_mods(self):
        gd = self.settings.get('game_dir')
        if not gd or not Path(gd).is_dir():
            self.mods_message = 'Install the game first.'
            self.show('mods', self.focus)
            return
        try:
            folder = mods.ensure_mods_dir(gd)
        except OSError as e:
            self.mods_message = f'The mods folder could not be made: {e}'
            self.show('mods', self.focus)
            return
        self.open(folder)

    def add_mod(self, folder):
        gd = self.settings.get('game_dir')
        if not gd or not Path(gd).is_dir():
            self.mods_message = 'Install the game first.'
        else:
            if folder:
                src = winsys.pick(self.root, 'folder', 'Choose the folder of the mod', str(Path.home() / 'Downloads'),
                                  log=self.ctx.log, mustexist=True)
            else:
                src = winsys.pick(self.root, 'file', 'Choose the mod', str(Path.home() / 'Downloads'),
                                  [('Mod', '*.zip *.7z *.rar'), ('All files', '*.*')], self.ctx.log)
            if not src:
                return
            try:
                target = mods.add(gd, src, log=self.ctx.log)
            except (mods.ModError, OSError) as e:
                self.mods_message = f'{Path(src).name} was not added: {e}.'
            else:
                added = next((m for m in self.mod_list(gd) if m.name == target.name), None)
                self.mods_message = f'Added {target.name}.' + (f' {added.problem}' if added and not added.usable else
                                                              ' It is on: the game loads it at its next start.')
        self.show('mods', self.focus)

    def gb_api(self):
        if self.gb_client is None:
            self.gb_client = gamebanana.Client(version=self.ctx.version, log=self.ctx.log)
        return self.gb_client

    def gb_open(self):
        gd = self.settings.get('game_dir')
        if not gd or not Path(gd).is_dir():
            self.mods_message = 'Install the game first.'
            self.show('mods', self.focus)
            return
        self.gb_message = ''
        self.show('mod_gb', 0)

    def gb_files(self):
        return self.gb_page.files if self.gb_page else []

    def gb_current(self):
        files = self.gb_files()
        return files[self.gb_file] if 0 <= self.gb_file < len(files) else None

    def gb_layout(self):
        f = self.gb_current()
        return self.gb_layouts.get(f.id) if f else None

    def gb_default_choice(self):
        lay = self.gb_layout()
        self.gb_chosen = {lay.roots[0].path} if lay and lay.roots else set()

    def gb_fetch(self, work, done, busy_text):
        self.gb_busy, self.gb_message = True, busy_text

        def run():
            try:
                return ('ok', work())
            except gamebanana.GameBananaError as e:
                return ('err', str(e))
            except Exception as e:
                return ('err', f'{type(e).__name__}: {e}')

        def end(got):
            self.gb_busy = False
            kind, value = got if isinstance(got, tuple) and len(got) == 2 and got[0] in ('ok', 'err') else ('err', str(got))
            if kind == 'err':
                self.gb_message = f'{value}.'
                self.ctx.log(f'mods: gamebanana: {value}')
            else:
                self.gb_message = ''
                done(value)
            if self.screen == 'mod_gb':
                self.show('mod_gb', self.focus)
        self.tasks.start(run, end)
        if self.screen == 'mod_gb':
            self.render()

    def gb_lookup(self):
        if self.overlay and self.screen == 'mod_gb':
            self.gb_text = self.overlay.get().strip()
        if self.gb_busy:
            return
        try:
            mid, fid = gamebanana.parse_ref(self.gb_text)
        except gamebanana.GameBananaError as e:
            self.gb_message = f'{e}.'
            self.render()
            return
        client = self.gb_api()

        def work():
            page = client.mod(mid)
            ix = next((i for i, f in enumerate(page.files) if f.id == fid), 0)
            lay = mod_layout.classify(client.file_list(page.files[ix].id)) if page.files else None
            return page, ix, lay

        def done(got):
            page, ix, lay = got
            self.gb_page, self.gb_file = page, ix
            if lay is not None:
                self.gb_layouts[page.files[ix].id] = lay
            self.gb_default_choice()
            self.ctx.log(f'mods: gamebanana: mod {page.id} looked up: {len(page.files)} file(s)')
        self.gb_fetch(work, done, 'Asking GameBanana…')

    def gb_turn(self, d):
        files = self.gb_files()
        if not files or self.gb_busy:
            return
        self.gb_file = (self.gb_file + d) % len(files)
        f = files[self.gb_file]
        if f.id in self.gb_layouts:
            self.gb_default_choice()
            self.show('mod_gb', self.focus)
            return
        client = self.gb_api()

        def done(lay):
            self.gb_layouts[f.id] = lay
            self.gb_default_choice()
        self.gb_fetch(lambda: mod_layout.classify(client.file_list(f.id)), done, 'Reading what the file holds…')

    def gb_choose(self, path, on):
        if on:
            self.gb_chosen.add(path)
        else:
            self.gb_chosen.discard(path)

    def gb_file_label(self):
        f = self.gb_current()
        if not f:
            return 'None'
        return (f.description or f.version or f.name)[:40]

    def gb_page_text(self):
        page = self.gb_page
        lines = [f'By {page.author or "an unnamed author"}' + (f', version {page.version}' if page.version else '') +
                 (f', updated {time.strftime("%Y-%m-%d", time.localtime(page.updated))}' if page.updated else '') + '.',
                 page.page]
        if page.gone:
            lines.append('GameBanana no longer offers this mod.')
        if page.rated:
            lines.append('GameBanana marks this mod as content for adults.')
        if not page.files:
            lines.append('It has no file on GameBanana' + (': its files are on another site, linked from its page.'
                                                           if page.elsewhere else '.'))
        elif page.elsewhere:
            lines.append('Some of its files are on another site, linked from its page: those the launcher cannot add.')
        return lines

    def gb_file_text(self):
        f, lay = self.gb_current(), self.gb_layout()
        lines = [f'{f.name}, {f.size / 1e6:,.1f} MB' + (f', version {f.version}' if f.version else '') +
                 (f', added {time.strftime("%Y-%m-%d", time.localtime(f.added))}' if f.added else '') + '.']
        if not gamebanana.checked_ok(f):
            lines.append(f'GameBanana\'s own check of this file did not pass ({f.checked[0] or "not done"}, '
                         f'{f.checked[1] or "not done"}).')
        if lay is None:
            lines.append('What it holds is being read.')
        elif not lay.roots:
            lines.append('It holds nothing the game reads (a program for another port, an installer, a save or '
                         'source code): it cannot be added.')
        elif len(lay.roots) == 1:
            lines.append(f'It holds {mod_layout.what(lay.roots[0])}.')
        else:
            lines.append(f'It holds {len(lay.roots)} variants: choose the ones to add below. Each becomes a mod of its '
                         'own, which you switch on and order like any other.')
        if lay is not None and lay.programs:
            lines.append(f'{len(lay.programs)} program file(s) in it are left out: the game runs none.')
        return lines

    def gb_code_chosen(self):
        lay = self.gb_layout()
        return [r for r in (lay.roots if lay else []) if r.path in self.gb_chosen and mod_layout.has_code(r)]

    def rows_mod_gb(self):
        page, lay = self.gb_page, self.gb_layout()
        rows = [
            Row('value', 'Link or Number', fit(self.f['value'], self.gb_text, self.X(260)) or 'Select to Type',
                'arrow', on=self.focus_comment_box,
                desc=('Type or paste (Ctrl+V) the link of the mod\'s page, gamebanana.com/mods/<number>, or its number, '
                      'then Enter. A keyboard is needed; Esc or B leaves the box.',)),
            Row('value', 'Look Up', 'Asking…' if self.gb_busy else '', 'arrow', on=self.gb_lookup,
                desc=('Asks GameBanana for the mod: its files and what each holds.',)),
        ]
        if page:
            rows.append(Row('value', fit(self.f['label'], page.name, self.X(LABEL_W - 30)), page.author, on=lambda: None,
                            desc=lambda: {'title': page.name, 'text': self.gb_page_text()}))
            if page.files:
                rows.append(Row('enum', 'File', get=self.gb_file_label, left=lambda: self.gb_turn(-1),
                                right=lambda: self.gb_turn(1),
                                desc=lambda: {'title': self.gb_current().name, 'text': self.gb_file_text()}))
            if lay and len(lay.roots) > 1:
                for r in lay.roots:
                    rows.append(Row('toggle', fit(self.f['label'], r.name or page.name, self.X(LABEL_W - 30)),
                                    on=lambda v, r=r: self.gb_choose(r.path, v), get=lambda r=r: r.path in self.gb_chosen,
                                    desc=lambda r=r: {'title': r.name or page.name, 'text': [
                                        f'It holds {mod_layout.what(r)}.',
                                        'On: added as a mod of its own. Variants of one mod that change the same file '
                                        'can be on together: the one higher in the load order wins.']}))
        rows.append(Row('divider'))
        rows.append(Row('pair', actions=[('Install', self.gb_install),
                                         ('Back', lambda: self.show('mods', self.mods_back_focus('Add from GameBanana')))],
                        desc=lambda: {'title': 'Install', 'text': self.gb_install_text()}))
        return rows

    def gb_install_text(self):
        if not self.gb_page:
            return ['Look up a mod first.']
        lines = ['Install downloads the chosen file from GameBanana, checks it against GameBanana\'s checksum, '
                 'unpacks it with checks (nothing in it runs) and adds each chosen variant to the mods folder, on.']
        if self.gb_code_chosen():
            lines.append(CODE_WARNING)
        return lines

    def gb_install_focus(self):
        return next((i for i, r in enumerate(self.rows_mod_gb()) if r.kind == 'pair'), None)

    def gb_ready(self):
        page, f, lay = self.gb_page, self.gb_current(), self.gb_layout()
        if not page or not f:
            return 'Look up a mod with a file first.'
        if page.gone:
            return 'GameBanana no longer offers this mod.'
        if lay is None:
            return 'What the file holds is still being read.'
        if not lay.roots:
            return 'That file holds nothing the game reads.'
        if not self.gb_chosen:
            return 'Choose at least one variant.'
        try:
            mod_install.archive_suffix(f)
        except mod_install.InstallError as e:
            return f'{e}.'
        return ''

    def gb_install(self):
        why = self.gb_ready()
        if why:
            self.gb_message = why
            self.show('mod_gb', self.focus)
            return
        if self.gb_code_chosen() or not gamebanana.checked_ok(self.gb_current()):
            self.show('mod_gb_code')
            return
        self.gb_start()

    def gb_start(self):
        gd = self.settings.get('game_dir')
        page, f = self.gb_page, self.gb_current()
        self.run_job(jobs.ModInstallJob(self.ctx, gd, page, f, sorted(self.gb_chosen)), 'mods', 'mod_gb')

    def rows_mod_gb_code(self):
        page, f = self.gb_page, self.gb_current()
        code = self.gb_code_chosen()
        text = []
        if code:
            text += [CODE_WARNING, 'It brings ' + '; '.join(f'{r.name or page.name}: {mod_layout.what(r)}' for r in code)
                     + '.']
        if f and not gamebanana.checked_ok(f):
            text.append(f'GameBanana\'s own check of this file did not pass ({f.checked[0] or "not done"}, '
                        f'{f.checked[1] or "not done"}).')
        text.append(f'By {page.author or "an unnamed author"}: {page.page}')
        return [
            Row('value', fit(self.f['label'], page.name, self.X(LABEL_W - 30)), page.author, on=lambda: None,
                desc=lambda: {'title': page.name, 'text': text}),
            Row('divider'),
            Row('pair', actions=[('Install', self.gb_start), ('Cancel', lambda: self.show('mod_gb', self.gb_install_focus()))],
                desc=lambda: {'title': 'Install?', 'text': text}),
        ]

    def draw_gb(self):
        c, X = self.canvas, self.X
        bx, by, bw, bh = self.side_box()
        self.text(X(bx + 26), X(by + 20), 'Add from GameBanana', self.f['heading'], P['text_bright'], anchor='nw')
        y = X(GB_BOX[3] + 14)
        parts = []
        if self.gb_message:
            parts.append((self.gb_message, self.f['desc'], P['gold'] if self.gb_busy else P['salmon']))
        r = self.focused()
        d = r.desc if r else None
        d = d() if callable(d) else d
        if isinstance(d, dict):
            parts += [(t, self.f['small'], P['muted']) for t in d.get('text', []) if t]
        elif isinstance(d, tuple):
            parts += [(t, self.f['small'], P['muted']) for t in d if t]
        for text, font, fill in parts:
            tid = c.create_text(X(bx + 26), y, text=text, font=font, fill=fill, anchor='nw', width=X(bw - 52),
                                tags='dyn')
            y = c.bbox(tid)[3] + X(8)

    def gb_check_updates(self, gd, found):
        if self.gb_checked or not gd or not any(mod_install.source_of(m.path) for m in found):
            return
        self.gb_checked = True
        client = self.gb_api()

        def run():
            try:
                return ('ok', mod_install.check_updates(self.ctx, gd, client))
            except Exception as e:
                return ('err', f'{type(e).__name__}: {e}')

        def end(got):
            if isinstance(got, tuple) and got and got[0] == 'ok':
                self.gb_updates = {u.name: u for u in got[1]}
            else:
                self.ctx.log(f'mods: gamebanana: the update check stopped: {got[1] if isinstance(got, tuple) else got}')
            if self.screen in ('mods', 'mod_updates'):
                self.show(self.screen, self.focus)
        self.tasks.start(run, end)

    def rows_mod_updates(self):
        rows = []
        for u in sorted(self.gb_updates.values(), key=lambda u: u.name.casefold()):
            label = fit(self.f['label'], u.name, self.X(LABEL_W - 30))
            if not u.files:
                why = {'gone': 'Not Offered', 'no files': 'No File'}.get(u.why, 'Not Read')
                rows.append(Row('value', label, why, 'salmon', on=lambda: None,
                                desc=lambda u=u: {'title': u.name, 'text': [
                                    'GameBanana no longer offers this mod: it stays as it is.' if u.why == 'gone' else
                                    'The mod has no file on GameBanana now: it stays as it is.' if u.why == 'no files'
                                    else f'GameBanana could not be read: {u.why}.']}))
                continue
            for f in u.files:
                ver = f.version or u.page.version or f.description or f.name
                rows.append(Row('value', label, fit(self.f['value'], ver, self.X(200)), 'arrow',
                                on=lambda u=u, f=f: self.gb_update(u, f),
                                desc=lambda u=u, f=f: {'title': u.name, 'text': self.gb_update_text(u, f)}))
        rows.append(Row('action', 'Back', on=lambda: self.show('mods', self.mods_back_focus('Updates')), height=40,
                        desc=('Back to the mods.',)))
        return rows

    def gb_update_text(self, u, f):
        src = u.source
        was = ', '.join(str(x) for x in (src.get('description'), src.get('version')) if x) or src.get('file_name', '')
        lines = [f'Installed: {was}.',
                 f'On GameBanana: {f.name}, {f.size / 1e6:,.1f} MB' + (f', version {f.version}' if f.version else '') +
                 (f', {f.description}' if f.description else '') + '.']
        if u.why == 'changed':
            lines.append('The same file was replaced on GameBanana: its checksum changed.')
        elif u.why == 'choose':
            lines.append('The mod has several files now: choose the one for this mod\'s variant.')
        if not gamebanana.checked_ok(f):
            lines.append(f'GameBanana\'s own check of this file did not pass ({f.checked[0] or "not done"}, '
                         f'{f.checked[1] or "not done"}).')
        lines.append('Select to update: the mod keeps its name, its place in the load order and its On or Off. Files '
                     'you changed in its folder are replaced.')
        return lines

    def gb_update(self, u, f):
        gd = self.settings.get('game_dir')
        if self.game_busy(gd):
            self.mods_message = 'Quit the game first: it reads the mods when it starts.'
            self.show('mods', self.mods_back_focus('Updates'))
            return
        self.run_job(jobs.ModUpdateJob(self.ctx, gd, u.name, u.page, f), 'mods', 'mod_updates')

    def rows_mod_order(self):
        gd = self.settings.get('game_dir')
        found = self.mod_list(gd, details=False)
        pages = self.mods_page_count(len(found), ORDER_PAGE)
        self.mods_page = max(0, min(pages - 1, self.mods_page))
        rows = []
        first = self.mods_page * ORDER_PAGE
        for k, m in enumerate(found[first:first + ORDER_PAGE], first + 1):
            rows.append(Row('enum', fit(self.f['label'], m.name, self.X(LABEL_W - 30)), get=lambda k=k: f'{k}',
                            left=lambda m=m: self.order_move(m.name, -1), right=lambda m=m: self.order_move(m.name, 1),
                            desc=lambda m=m, k=k: {'title': m.name, 'text': [
                                f'Number {k} of {len(found)} in the load order{" (off)" if not m.enabled else ""}. '
                                'Left moves it up: it wins over the mods below it where two change the same file. '
                                'Right moves it down.'] + ([self.mods_message] if self.mods_message else [])}))
        if pages > 1:
            rows.append(Row('enum', 'More Mods', get=lambda: f'Page {self.mods_page + 1} of {pages}',
                            left=lambda: self.mods_turn(-1, 'mod_order'), right=lambda: self.mods_turn(1, 'mod_order'),
                            desc=(f'{len(found)} mods, {ORDER_PAGE} to a page: left and right turn the pages.',)))
        rows.append(Row('action', 'Back', on=lambda: self.show('mods', self.mods_back_focus()), height=40,
                        desc=('Back to the mods.',)))
        return rows

    def mods_back_focus(self, label='Load Order'):
        return next((i for i, r in enumerate(self.rows_mods()) if r.label == label), None)

    def rows_mod_remove(self):
        gd = self.settings.get('game_dir')
        found = self.mod_list(gd, details=False)
        pages = self.mods_page_count(len(found), ORDER_PAGE)
        self.mods_page = max(0, min(pages - 1, self.mods_page))
        msg = [self.mods_message] if self.mods_message else []
        rows = []
        first = self.mods_page * ORDER_PAGE
        for m in found[first:first + ORDER_PAGE]:
            rows.append(Row('value', fit(self.f['label'], m.name, self.X(LABEL_W - 30)), 'Remove', 'arrow',
                            on=lambda m=m: self.mod_remove_ask(m.name),
                            desc=lambda m=m: {'title': m.name, 'text': msg + [
                                'Remove deletes this mod\'s folder from the mods folder, after you confirm.'
                                + ('' if m.enabled else ' It is off now.')]}))
        if pages > 1:
            rows.append(Row('enum', 'More Mods', get=lambda: f'Page {self.mods_page + 1} of {pages}',
                            left=lambda: self.mods_turn(-1, 'mod_remove'),
                            right=lambda: self.mods_turn(1, 'mod_remove'),
                            desc=(f'{len(found)} mods, {ORDER_PAGE} to a page: left and right turn the pages.',)))
        rows.append(Row('action', 'Back', on=lambda: self.show('mods', self.mods_back_focus('Remove a Mod')),
                        height=40, desc=('Back to the mods.',)))
        return rows

    def mod_remove_focus(self):
        names = [m.name for m in self.mod_list(self.settings.get('game_dir'), details=False)]
        at = names.index(self.mod_removing) if getattr(self, 'mod_removing', None) in names else 0
        self.mods_page = at // ORDER_PAGE
        return at % ORDER_PAGE

    def mod_remove_ask(self, name):
        self.mod_removing, self.mods_message = name, ''
        self.show('mod_remove_ask')

    def rows_mod_remove_ask(self):
        name = getattr(self, 'mod_removing', '')
        return [
            Row('value', fit(self.f['label'], name, self.X(LABEL_W - 30)), '', on=lambda: None,
                desc=lambda: {'title': name, 'text': [
                    'Remove deletes this mod\'s folder and everything in it. An archive of it in the mods folder '
                    'stays there, and Play does not unpack it again. Its line in the load order and its on or off '
                    'setting go too.']}),
            Row('divider'),
            Row('pair', actions=[('Remove', self.do_mod_remove),
                                 ('Cancel', lambda: self.show('mod_remove', self.mod_remove_focus()))],
                desc=(f'Remove {name} from the mods folder?',)),
        ]

    def do_mod_remove(self):
        gd = self.settings.get('game_dir')
        name = getattr(self, 'mod_removing', '')
        if self.game_busy(gd):
            self.mods_message = 'Quit the game first: it reads the mods when it starts.'
        else:
            try:
                kept = mods.remove(gd, name, log=self.ctx.log)
            except (mods.ModError, OSError) as e:
                self.mods_message = f'{name} was not removed: {e}.'
                self.ctx.log(f'mods: {name} was not removed: {e}')
            else:
                self.mods_message = f'Removed {name}.' + (f' Its archive {", ".join(kept)} stays in the mods folder.'
                                                         if kept else '')
        self.show('mod_remove', self.mod_remove_focus())

    def order_move(self, name, d):
        gd = self.settings.get('game_dir')
        if self.game_busy(gd):
            self.mods_message = 'Quit the game first: it reads the mods when it starts.'
            return
        try:
            mods.move(gd, name, d)
        except OSError as e:
            self.mods_message = f'The game\'s settings file could not be written: {e}'
            return
        self.mods_message = ''
        names = [m.name for m in self.mod_list(gd, details=False)]
        at = names.index(name) if name in names else 0
        self.mods_page = at // ORDER_PAGE
        self.show('mod_order', at % ORDER_PAGE)

    def update_desc(self):
        r = self.release
        nv, mine = versions.display(r.version), versions.display(self.layout.version)
        notes = feed.plain_notes(r.notes)
        return {'title': f'Version {nv} Is Ready',
                'text': [f'You have {mine}. Updating downloads the new version and rebuilds the game. {UPDATE_TAKES} '
                         f'Your saves and settings stay as they are.'],
                'divider': bool(notes), 'subtitle': "What's New" if notes else '', 'bullets': notes,
                'notes_version': r.version}

    def staged_desc(self, m):
        nv, mine = m['version'], versions.display(self.layout.version)
        notes = feed.plain_notes(m.get('notes', ''))
        if self.settings.get('auto_install'):
            text = (f'You have {mine}. Version {nv} is downloaded and installs when you are not playing: after you '
                    'quit the game, or when NX2Saria next opens. Select this row to install it now.')
        else:
            text = f'You have {mine}. Version {nv} is downloaded. Select this row to install it.'
        return {'title': f'Version {nv} Is Ready', 'text': [text],
                'divider': bool(notes), 'subtitle': "What's New" if notes else '', 'bullets': notes,
                'notes_version': m['version'],
                'note': f'Installing restarts the launcher and rebuilds the game. {UPDATE_TAKES} Your saves and '
                        'settings stay as they are.'}

    def staging_desc(self):
        nv, mine = self.bg.job.ver, versions.display(self.layout.version)
        if self.bg.asked:
            then = 'It installs as soon as the download is done.'
        elif self.settings.get('auto_install'):
            then = 'It installs when you are not playing. Select this row to install it as soon as it is downloaded.'
        else:
            then = 'Select this row to install it as soon as it is downloaded.'
        return {'title': f'Downloading Version {nv}',
                'text': [f'You have {mine}. Version {nv} is downloading in the background; you can play meanwhile. '
                         f'{then}']}

    def ago(self, t):
        d = time.time() - t
        if d < 90:
            return 'just now'
        if d < 3600:
            return f'{int(d // 60)} minutes ago'
        return time.strftime('at %H:%M', time.localtime(t))

    def check_now(self, force=False):
        if self.check and self.check.result is None:
            return
        if not force and time.time() - self.settings.get('last_check', 0) < 600 and self.release:
            return
        if force and time.time() - self.check_started < FORCED_CHECK_PAUSE:
            self.message = 'NX2Saria looked for updates less than a minute ago.'
            if self.screen == 'home':
                self.show('home', self.focus)
            return
        self.check_error = ''
        self.check_started = time.time()
        self.check = jobs.CheckJob(self.ctx).start()
        if self.screen == 'home':
            self.show('home', self.focus)

    def check_done(self):
        c = self.check
        self.bg.checked()
        if c.result == 'ok':
            self.release = c.release
            self.checked_at = time.time()
            self.settings['last_check'] = self.checked_at
            if self.release:
                self.settings['last_seen'] = self.release.version
            self.settings.save()
            self.ctx.log(f'update check: {self.release.version if self.release else "no release"}')
        else:
            self.check_error = c.error or 'cancelled'
            self.ctx.log(f'update check: {self.check_error}')
        if self.screen == 'home':
            self.show('home', self.focus)

    def play(self, built=False):
        gd = self.settings.get('game_dir')
        prepared = play_core.prepare(self.ctx, self.settings, gd, self.game_run, self.mods_failed, built)
        if prepared.mod_message is not None:
            self.mods_message = prepared.mod_message
        if prepared.home_message is not None:
            self.message = prepared.home_message
        if prepared.status == 'not_built':
            self.message = 'The game is not built yet.'
            self.render()
            return
        if prepared.status == 'own_game':
            return
        if prepared.status == 'external_game':
            self.message = 'The game is already running.'
            self.render()
            return
        if prepared.status == 'rebuild':
            job = jobs.ModsRebuildJob(self.ctx, gd)
            job.waiting = prepared.waiting
            self.run_job(job, 'home')
            self.message = f'Building the game with the code of {", ".join(prepared.waiting)}; it starts after.'
            return
        accepted = True
        if prepared.memory is not None:
            try:
                answer = winsys.confirm_play(commit.play_memory_warning(prepared.memory), self.root)
            except (AttributeError, OSError) as e:
                accepted = commit.play_memory_response(self.ctx.log, error=e)
            else:
                accepted = commit.play_memory_response(self.ctx.log, play=answer)
        run, error = play_core.start(self.ctx, prepared, gd, accepted)
        if error is not None:
            self.message = f'The game could not start: {error}'
            self.render()
            return
        if run is None:
            return
        self.game_run = run
        self.sounds.play('select')
        if self.settings.get('hide_while_playing'):
            self.root.withdraw()
        self.root.after(1000, self.watch_game)

    def watch_game(self):
        run = self.game_run
        if run and run.running():
            self.root.after(1000, self.watch_game)
            return
        self.game_run = None
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except tk.TclError:
            pass
        if run:
            end = game_session.finish_game(run, self.ctx.log)
            if end.message:
                self.message = end.message
            crash_offer.game_ended(self.settings, run.game_dir, run.kind, run.asked, end.message, self.ctx.log)
        if self.install_staged('the game exited'):
            return
        if self.after_game_reports() is True:
            return
        self.show('home', self.focus)
        self.offer_crash_log()

    def open(self, path):
        try:
            winsys.open_path(path)
        except OSError as e:
            self.message = str(e)
            self.render()

    def start_update(self):
        gd = self.settings.get('game_dir')
        if gd and build.game_running(gd):
            self.message = 'Close the game first: the update rebuilds it.'
            self.show('home', self.focus)
            return
        if self.bg.staging():
            self.bg.asked = True
            self.message = f'Version {self.bg.job.ver} installs as soon as it is downloaded.'
            self.show('home', self.focus)
            return
        if self.bg.ready(self.release):
            if not self.install_staged('selected', asked=True):
                self.message = (f'The update waits for an earlier one to be confirmed: start NX2Saria again, then '
                                'select Updates.' if self.bg.held else
                                'Another download is still stopping: select Updates again in a moment.'
                                if self.bg.stopping else
                                f'The update could not be installed: {self.bg.error or "see the launcher log"}.')
                self.show('home', self.focus)
            return
        if not self.release:
            return
        if not self.bg.stop_shell(5.0):
            self.message = 'Another download is still stopping: select Updates again in a moment.'
            self.show('home', self.focus)
            return
        self.run_job(jobs.UpdateDownloadJob(self.ctx, self.release), 'home')

    def install_staged(self, why, asked=False):
        if self.job and self.job.result is None:
            return False
        running = bool(self.game_run and self.game_run.alive())
        ver = self.bg.install(self.settings.get('game_dir'), self.release, why, asked=asked, running=running)
        if not ver:
            return False
        if self.bg.restarting:
            self.message = f'Installing NX2Saria {ver}…'
            self.root.after(200, self.root.destroy)
        else:
            self.message = f'NX2Saria {ver} is installed: start NX2Saria again to finish it.'
        if self.screen == 'home':
            self.show('home', self.focus)
        return True

    def background_event(self, ev):
        if ev in ('staged', 'failed') and (self.bg.asked or self.bg.waiting):
            if self.install_staged('the download finished'):
                return
            if ev == 'failed' and self.bg.asked:
                self.bg.asked = False
                gd = self.settings.get('game_dir')
                if (self.screen == 'home' and self.release and jobs.update_available(self.ctx, self.release)
                        and not (self.game_run and self.game_run.alive())
                        and not (gd and build.game_running(gd))):
                    self.run_job(jobs.UpdateDownloadJob(self.ctx, self.release), 'home')
                    return
        if self.screen == 'home':
            self.show('home', self.focus)

    def start_rebuild(self):
        gd = self.settings.get('game_dir')
        self.run_job(jobs.RebuildJob(self.ctx, gd, self.settings.get('dump')), 'home')

    def rows_settings(self):
        gd = self.settings.get('game_dir')
        dump = self.settings.get('dump')
        udmabuf_row = []
        if sys.platform.startswith('linux'):
            from ..platform import linux
            if self.ctx.udmabuf and self.ctx.udmabuf['offered']:
                udmabuf_row = [Row('value', 'udmabuf Memory Access', 'Fix Recommended', 'orange_arrow',
                                   on=lambda: self.show('udmabuf'),
                                   desc=('Allow the game to use Linux udmabuf for faster guest memory copies. '
                                         'The change needs administrator approval.',))]
            elif (self.ctx.udmabuf is not None and not self.ctx.udmabuf['needs_fix']
                  and linux.udmabuf_fix_installed() and linux.udmabuf_change_available()):
                udmabuf_row = [Row('value', 'Remove udmabuf Fix', 'Administrator Approval', 'arrow',
                                   on=lambda: self.show('udmabuf'),
                                   desc=('Remove the udev rule and boot-time memory limit installed for udmabuf.',))]
        return [
            self.toggle('Check for Updates at Start', 'auto_check',
                        'Look for a new version of NX2Saria when the launcher opens, and every hour while it stays '
                        'open (also while you play). A new version downloads in the background.'),
            self.toggle('Install Updates Automatically', 'auto_install',
                        'Install a downloaded update by itself when you are not playing: after you quit the game, '
                        'or when NX2Saria opens. Off: it waits until you select Updates. Updates download in the '
                        'background either way.'),
            self.toggle('Hide Launcher While Playing', 'hide_while_playing',
                        'Hide this window while the game runs; it comes back when you quit the game.'),
            *([self.toggle('Warn About Low Commit', 'warn_low_commit',
                           'Before Play, warn when Windows has too little commit left and the page file is disabled or '
                           'fixed-size. Turn this off to stop these prompts; the game still logs the memory figures.')]
              if os.name == 'nt' else []),
            self.toggle('Keep Build Cache', 'keep_cache',
                        'Keep the translated code and compiled files (about 1.5 GB) in the game folder, so an update '
                        'compiles only what changed. Off: they are deleted after each build.'),
            *udmabuf_row,
            self.channel_row(),
            self.launcher_row(),
            *([self.discord_row(gd)] if gd and Path(gd).is_dir() else []),
            *([Row('value', 'Session Reports', REPORT_VALUES.get(self.settings.get('telemetry'), 'Off'), 'arrow',
                   on=lambda: self.show('reports'),
                   desc=('Reports of how the game ran on this PC, sent after you play when you allow it; comments '
                         'to the project; deleting what was sent.',))] if telemetry.enabled() else []),
            Row('divider'),
            Row('value', 'Game Folder', gd or 'Not chosen', on=lambda: gd and self.open(gd),
                desc=('Open the game folder: saves in profile, settings in nx2saria.ini (or an existing nx2navi.ini), '
                      f'and logs in {shown_path("logs", "nx2saria.log")}.',)),
            Row('value', 'Game Dump', Path(dump).name if dump else 'Not chosen', on=self.choose_dump,
                desc=(f'The dump the game was built from: {dump}.' if dump else 'No dump chosen yet.',
                      'Select this row to choose another .nup file.')),
            Row('divider'),
            Row('value', 'Open Logs Folder', '', 'arrow', on=lambda: self.open(self.layout.logs),
                desc=('The launcher\'s logs. Attach launcher.log when you report a problem with installing or '
                      'updating; never send game files.',)),
            Row('value', 'Uninstall NX2Saria', 'Keeps your saves', 'salmon', on=lambda: self.show('uninstall'),
                desc=('Remove the launcher and its build tools. You choose on the next screen whether the built '
                      'game goes too.',)),
            Row('action', 'Back', on=lambda: self.show('home'), height=40, desc=('Back to the main menu.',)),
        ]

    def rows_udmabuf(self):
        if not sys.platform.startswith('linux'):
            return [Row('action', 'Back', on=lambda: self.show('settings'), height=40)]
        from ..platform import linux
        status = self.ctx.udmabuf
        if status is None or (status['needs_fix'] and not status['offered']):
            return [Row('value', 'udmabuf setup is unavailable', 'No system changes can be made.', 'dim'),
                    Row('action', 'Back', on=lambda: self.show('settings'), height=40)]
        action = 'apply' if status['needs_fix'] else 'remove'
        remove = action == 'remove' and linux.udmabuf_fix_installed()
        if action == 'remove' and not remove:
            return [Row('action', 'Back', on=lambda: self.show('settings'), height=40)]
        title = 'Remove the udmabuf Fix' if remove else 'Apply the udmabuf Fix'
        detail = ('This removes the udev permission rule and boot-time 1024 MB setting.' if remove else
                  'This installs a udev permission rule and sets udmabuf size_limit_mb to 1024 MB now and at boot.')
        return [
            Row('value', title, 'pkexec will ask for approval', 'normal', desc=(detail,
                'The launcher does not request administrator access until you select the button below.',)),
            Row('divider'),
            Row('pair', actions=[('Continue', lambda: self.apply_udmabuf(action)),
                                 ('Not Now', lambda: self.udmabuf_refused(action))]),
        ]

    def apply_udmabuf(self, action):
        from ..platform import linux
        self.ctx.log(f'udmabuf: offer accepted; action={action}')
        script = Path(linux.__file__).with_name('udmabuf_fix.sh')
        ok, detail = linux.run_udmabuf_fix(script, action)
        if not ok and detail == 'authorization cancelled':
            self.ctx.log('udmabuf: offer refused; PolicyKit dialog dismissed')
        self.ctx.udmabuf = linux.udmabuf_status()
        self.ctx.log(linux.udmabuf_after_log_line(action, self.ctx.udmabuf))
        self.ctx.log(f'udmabuf: fix {"succeeded" if ok else "failed"}: {detail}')
        if not ok:
            self.message = f'Could not change udmabuf: {detail}.'
        elif action == 'remove':
            self.message = 'The udmabuf fix was removed.'
        elif self.ctx.udmabuf is None:
            self.message = 'The fix ran, but the udmabuf module is no longer present.'
        elif not self.ctx.udmabuf['accessible']:
            self.message = ('The fix ran, but device access is still blocked. Log out and back in, then check the '
                            'launcher log for the updated access and size limit.')
        elif self.ctx.udmabuf['limit_mb'] < linux.UDMABUF_MINIMUM_MB:
            self.message = ('The fix ran, but the udmabuf limit is still below 1024 MB. Check the launcher log for '
                            'the reported limit.')
        else:
            self.message = 'udmabuf is accessible with a 1024 MB limit. Start a new game to use it.'
        self.show('settings')

    def udmabuf_refused(self, action):
        self.ctx.log(f'udmabuf: offer refused; action={action}')
        self.message = 'No system changes were made.'
        self.show('settings')

    @staticmethod
    def row_index(rows, label):
        return next((i for i, r in enumerate(rows) if r.label == label), None)

    def return_focus(self, screen, label=None):
        if screen == 'home':
            return 0
        rows = getattr(self, 'rows_' + screen)()
        return self.row_index(rows, label) if label else None

    def after_game_reports(self, startup=False):
        gd = self.settings.get('game_dir')
        if not gd or not telemetry.enabled():
            return False
        if startup:
            telemetry.synthesize_crash(gd, self.ctx.log)
        if telemetry.pending_summary(gd) is None:
            return False
        if self.settings.get('telemetry') == 'on':
            self.send_pending()
        return False

    def send_pending(self):
        gd = self.settings.get('game_dir')
        if self.session_sending or not gd:
            return
        req = self.reporter.prepare_session(gd)
        if isinstance(req, telemetry.Result):
            return
        self.session_sending = True

        def done(answer):
            self.session_sending = False
            self.reporter.finish_session(gd, req, answer)
        self.tasks.start(lambda: self.reporter.post(req), done)

    def open_question(self, preview=False, countdown=True):
        self.question = 'preview' if preview else 'ask'
        self.question_deadline = time.monotonic() + telemetry.QUESTION_SECONDS if countdown and not preview else None
        self.question_left = None
        self.show('consent')

    def question_touched(self):
        if self.question and self.question_deadline is not None:
            self.question_deadline = None
            self.ctx.log('telemetry: the question\'s countdown stopped at the first input')
            if self.screen == 'consent':
                self.render()

    def question_seconds(self):
        if self.question_deadline is None:
            return None
        return max(0, math.ceil(self.question_deadline - time.monotonic()))

    def question_tick(self):
        if self.question != 'ask' or self.question_deadline is None or self.screen != 'consent':
            return
        left = self.question_seconds()
        if left <= 0:
            self.question_end('timeout')
        elif left != self.question_left and self.screen == 'consent':
            self.render()

    def set_waiting_aside(self):
        gd = self.settings.get('game_dir')
        if gd:
            telemetry.mark_sent(gd)

    def question_end(self, how):
        was, self.question, self.question_deadline = self.question, None, None
        if was == 'ask':
            self.reporter.answer_question(how)
            self.set_waiting_aside()
            if how in ('closed', 'timeout'):
                self.message = REPORTS_ON_NOTICE
        self.show('home', 0)
        if was == 'ask':
            self.offer_crash_log()

    def offer_guarded(self):
        if self.relaunch is not None:
            return True
        if self.screen == 'try_electron':
            return time.monotonic() - self.new_launcher_opened < crash_offer.GUARD_SECONDS
        return (self.screen == 'crash_offer' and self.offer is not None
                and time.monotonic() - self.offer_opened < crash_offer.GUARD_SECONDS)

    def offer_crash_log(self):
        gd = self.settings.get('game_dir')
        log = self.ctx.log
        if self.offer or self.question or self.screen != 'home' or not gd or not telemetry.enabled():
            return False
        if self.game_run or saves.game_running(gd):
            return False
        data = crash_offer.pending(gd, self.settings, log)
        if data is None:
            return False
        if self.offers.refused:
            crash_offer.forget(gd)
            log(f'telemetry: crash log offer: not shown: the server refused one in this run (end: {data["kind"]})')
            return False
        sending = crash_offer.prepare(self.reporter, gd)
        if isinstance(sending, telemetry.Result):
            crash_offer.forget(gd)
            log(f'telemetry: crash log offer: not shown: {sending.reason} (end: {data["kind"]})')
            return False
        self.offers.shown += 1
        log(f'telemetry: crash log offer: shown (end: {data["kind"]}; {sending.head_lines} + {sending.tail_lines} '
            f'lines, {sending.log_bytes} bytes of log)')
        self.offer = {'kind': data['kind'], 'message': data['message'], 'sending': sending, 'preview': False}
        self.offer_opened = time.monotonic()
        self.show('crash_offer')
        return True

    def open_crash_offer_preview(self):
        self.offer = {'kind': 'device_lost', 'preview': True, 'sending': crash_offer.example(self.reporter),
                      'message': 'The game ended with a fatal error (code 72): vk: the graphics device was lost '
                                 f'(VK_ERROR_DEVICE_LOST). {LOG_WHERE}'}
        self.offer_opened = 0.0
        self.show('crash_offer')

    def offer_end(self, how, leave=False):
        offer, self.offer = self.offer, None
        if offer is None:
            return
        gd = self.settings.get('game_dir')
        if offer['preview']:
            if not leave:
                self.show('home', 0)
            return
        crash_offer.forget(gd)
        if how == 'send':
            sending = offer['sending']
            self.message = 'Sending the log…'

            def done(answer):
                got = crash_offer.finish(self.reporter, self.offers, sending, answer)
                self.message = ('The log was sent. Thank you.' if got.ok
                                else f'The log could not be sent: {got.reason}.')
                if self.screen == 'home':
                    self.show('home', self.focus)
            self.tasks.start(lambda: self.reporter.post(sending.request), done)
        else:
            self.offers.declined += 1
            self.ctx.log(f'telemetry: crash log offer: declined ({how}; end: {offer["kind"]}; '
                         f'{self.offers.counts()})')
        if leave:
            return
        if how == 'comment':
            self.comment_log, self.comment_message = True, ''
            self.show('comment')
        else:
            self.show('home', 0)

    def crash_offer_desc(self):
        offer = self.offer or {}
        return {'title': 'Send the log of this crash?',
                'text': [(offer.get('message') or 'The game ended with an error.').replace(' ' + LOG_WHERE, '')],
                'fine': [crash_offer.what_goes(offer['sending']) if offer else '',
                         'Nothing is sent unless you choose Send the Log. Settings > Session Reports turns this '
                         'question off.']}

    def rows_crash_offer(self):
        return [
            Row('action', 'Send the Log', on=lambda: self.offer_end('send'), height=44, desc=self.crash_offer_desc),
            Row('action', "Don't Send", on=lambda: self.offer_end("don't send"), height=44,
                desc=self.crash_offer_desc),
            Row('divider'),
            Row('value', 'See What Is Sent', '', 'arrow', on=self.open_offer_sent, desc=self.crash_offer_desc),
            Row('value', 'Write a Comment', '', 'arrow', on=lambda: self.offer_end('comment'),
                desc=self.crash_offer_desc),
        ]

    def open_offer_sent(self):
        sending = self.offer['sending']
        self.sent_example = bool(self.offer['preview'])
        self.sent_text = sending.request.data.decode('utf-8')
        self.sent_note = ('An example: yours has the lines of your own log.' if self.sent_example else
                          f'{sending.head_lines + sending.tail_lines} lines of the game\'s log'
                          + (' and the report of that session' if sending.summary else '')
                          + ', exactly as they are sent.')
        self.sent_return = 'crash_offer'
        self.show('sent_view')

    def question_line(self):
        left = telemetry.QUESTION_SECONDS if self.question == 'preview' else self.question_seconds()
        self.question_left = left
        if left is None:
            return ("Session reports turn on when you choose Send or close this window. Choose Don't Send to keep "
                    'them off.')
        return (f"Session reports turn on in {left} s or when you close this window. Choose Don't Send to keep "
                'them off.')

    def consent_desc(self):
        return {'title': 'Help improve NX2Saria?',
                'text': [self.question_line()],
                'fine': ['After you play, the launcher can send a short summary of how the game ran: versions, '
                         'system, processor, graphics card and driver, memory, main graphics options, patches that '
                         'are on, number of mods, frame rate, shader preparation time and how the session ended, '
                         'with the error line if any.',
                         'Nothing personal: no name, account, folders or saves, no id of this installation; your '
                         'IP address is not kept. It helps find and fix bugs. Change this in Settings > Session '
                         'Reports.']}

    def rows_consent(self):
        return [
            Row('action', 'Send', on=lambda: self.question_end('send'), height=44, desc=self.consent_desc),
            Row('action', "Don't Send", on=lambda: self.question_end("don't send"), height=44,
                desc=self.consent_desc),
            Row('divider'),
            Row('value', 'See What Is Sent', '', 'arrow', on=lambda: self.open_sent('consent'),
                desc=self.consent_desc),
        ]

    def open_sent(self, came_from):
        self.question_touched()
        summary = telemetry.pending_summary(self.settings.get('game_dir'))
        self.sent_example = summary is None
        data = telemetry.payload(summary or telemetry.example_summary(), self.ctx.version)
        self.sent_text = telemetry.body(data).decode('utf-8')
        self.sent_note = ''
        self.sent_return = came_from
        self.show('sent_view')

    def rows_sent_view(self):
        return [Row('action', 'Back', on=self.back, height=40)]

    def rows_reports(self):
        def flip():
            self.reporter.set_consent(self.settings.get('telemetry') != 'on')
            if self.settings.get('telemetry') == 'on':
                self.send_pending()

        def ask(v):
            self.settings[crash_offer.SETTING] = 'on' if v else 'off'
            self.settings.save()
            crash_offer.log_state(self.settings, self.ctx.log)
        closed = self.reporter.closed()
        return [
            Row('enum', 'Session Reports', options=tuple(REPORT_VALUES.values()),
                get=lambda: REPORT_VALUES.get(self.settings.get('telemetry'), 'Off'), left=flip, right=flip,
                desc=('On: after you play, a short report of how the game ran goes to the project: versions, system, '
                      'processor, graphics card, memory, main graphics options, patches that are on, number of mods, '
                      'play time, frame rate and the error line if any.',
                      'No files, saves, account or folder names, no id of this installation. Your IP address is not '
                      'kept. Reports are deleted after 180 days.',
                      'While they are off, each new version asks once when it first opens.',
                      'The server no longer takes reports from this version.' if closed else '')),
            Row('value', 'See What Is Sent', '', 'arrow', on=lambda: self.open_sent('reports'),
                desc=('The exact text of a report: the one of your last session when it waits to be sent, '
                      'else an example.',)),
            Row('value', 'Send a Comment', '', 'arrow', on=lambda: self.show('comment'),
                desc=('Write to the project: a problem, an idea. It goes when you select Send, also with session '
                      'reports off.',)),
            Row('toggle', 'Ask After a Crash', on=ask, get=lambda: crash_offer.on(self.settings),
                desc=('On: when the game ends with an error or a crash, the launcher asks whether to send the '
                      f"start and the end of the game's log to the project (up to {crash_offer.HEAD_LINES} and "
                      f'{crash_offer.TAIL_LINES} lines).',
                      'Nothing is sent unless you choose Send the Log there, also with session reports off.')),
            Row('divider'),
            Row('action', 'Back', on=self.back, height=40, desc=('Back to Settings.',)),
        ]

    def rows_comment(self):
        n = len(self.comment_draft)

        def attach(v):
            self.comment_log = bool(v)
        return [
            Row('value', 'Your Comment', f'{n} / {telemetry.TEXT_LIMIT}' if n else 'Select to Write', 'arrow',
                on=self.focus_comment_box,
                desc=('Select this row to type into the box (a keyboard is needed); Esc or B leaves it.',)),
            Row('toggle', 'Attach the Last Log Lines', on=attach, get=lambda: self.comment_log,
                desc=(f'Adds the last {telemetry.TAIL_LINES} lines of the game\'s log (at most 24 KB), which help '
                      'with a problem.',)),
            Row('divider'),
            Row('pair', actions=[('Send', self.send_comment), ('Cancel', self.back)],
                desc=('Send sends your text now, with the report of your last session when there is one (See What Is '
                      'Sent), unless Session Reports is Off.',)),
        ]

    def send_comment(self):
        if self.comment_busy:
            return
        self.save_comment_draft()
        req = self.reporter.prepare_feedback(self.comment_draft, self.comment_log, self.settings.get('game_dir'))
        if isinstance(req, telemetry.Result):
            self.comment_message = f'Could not send: {req.reason}.'
            self.render()
            return
        self.comment_busy = True
        self.comment_message = 'Sending…'

        def done(answer):
            self.comment_busy = False
            got = self.reporter.finish_feedback(req, answer)
            if got.ok:
                self.comment_message = 'Sent. Thank you.'
                self.comment_draft = ''
                if self.overlay and self.screen == 'comment':
                    self.overlay.delete('1.0', 'end')
            else:
                self.comment_message = f'Could not send: {got.reason}.'
            if self.screen == 'comment':
                self.show('comment', self.focus)
        self.tasks.start(lambda: self.reporter.post(req), done)
        self.render()

    def open_overlay(self):
        X = self.X
        if self.screen == 'mod_gb':
            x0, y0, x1, y1 = GB_BOX
            e = tk.Entry(self.canvas, font=self.f['value'], bg=P['value'], fg=P['value_text'],
                         insertbackground=P['value_text'], selectbackground=P['orange'], selectforeground=P['on_text'],
                         relief='flat', highlightthickness=1, highlightcolor=P['orange'],
                         highlightbackground=P['value_border'])
            e.insert(0, self.gb_text)
            e.bindtags((str(e), 'Entry', 'all'))
            e.bind('<Escape>', lambda ev: (self.leave_comment_box(), 'break')[1])
            e.bind('<Return>', lambda ev: (self.leave_comment_box(), self.gb_lookup(), 'break')[2])
            e.bind('<FocusIn>', lambda ev: self.set_typing(True))
            e.bind('<FocusOut>', lambda ev: self.set_typing(False))
            self.overlay = e
            self.canvas.create_window(X(x0), X(y0), anchor='nw', window=e, width=X(x1 - x0), height=X(y1 - y0),
                                      tags='overlay')
            return
        x0, y0, x1, y1 = SENT_BOX if self.screen == 'sent_view' else COMMENT_BOX
        sent = self.screen == 'sent_view'
        t = tk.Text(self.canvas, font=self.f['mono'] if sent else self.f['value'], bg=P['value'],
                    fg=P['log_text'] if sent else P['value_text'], insertbackground=P['value_text'],
                    selectbackground=P['orange'], selectforeground=P['on_text'], relief='flat',
                    wrap='char' if sent else 'word', highlightthickness=1, highlightcolor=P['orange'],
                    highlightbackground=P['value_border'], padx=X(8), pady=X(6), undo=not sent)
        if sent:
            t.insert('1.0', self.sent_text)
            t.configure(state='disabled')
        else:
            t.insert('1.0', self.comment_draft)
            t.edit_modified(False)
            t.bindtags((str(t), 'Text', 'all'))
            t.bind('<Escape>', lambda ev: (self.leave_comment_box(), 'break')[1])
            t.bind('<<Modified>>', self.comment_changed)
            t.bind('<FocusIn>', lambda ev: self.set_typing(True))
            t.bind('<FocusOut>', lambda ev: self.set_typing(False))
        self.overlay = t
        self.canvas.create_window(X(x0), X(y0), anchor='nw', window=t, width=X(x1 - x0), height=X(y1 - y0),
                                  tags='overlay')

    def close_overlay(self):
        if self.overlay:
            if self.screen == 'comment':
                self.save_comment_draft()
            elif self.screen == 'mod_gb':
                self.gb_text = self.overlay.get().strip()
            t, self.overlay = self.overlay, None
            self.typing = False
            self.canvas.delete('overlay')
            t.destroy()

    def save_comment_draft(self):
        if self.overlay and self.screen == 'comment':
            self.comment_draft = self.overlay.get('1.0', 'end-1c')[:telemetry.TEXT_LIMIT]

    def comment_changed(self, ev=None):
        t = self.overlay
        if not t or not t.edit_modified():
            return
        if len(t.get('1.0', 'end-1c')) > telemetry.TEXT_LIMIT:
            t.delete(f'1.0+{telemetry.TEXT_LIMIT}c', 'end')
        t.edit_modified(False)
        self.save_comment_draft()
        self.rows[0].value = (f'{len(self.comment_draft)} / {telemetry.TEXT_LIMIT}' if self.comment_draft
                              else 'Select to Write')
        self.render()

    def focus_comment_box(self):
        if self.overlay and self.screen in ('comment', 'mod_gb'):
            self.overlay.focus_set()
            self.set_typing(True)

    def leave_comment_box(self):
        self.set_typing(False)
        try:
            self.root.focus_force()
        except tk.TclError:
            pass

    def set_typing(self, on):
        if self.typing != on:
            self.typing = on
            if on:
                self.focus = 0
            if self.screen in ('comment', 'mod_gb'):
                self.render()

    def side_box(self):
        c, X = self.canvas, self.X
        bx, by, bw, bh = PICKER_BOX
        key = ('desc', X(bw), X(bh) // 4)
        if key not in self.sprites:
            img, pad = art.desc_box(X(bw), X(bh), self.s, self.see_through())
            self.sprites[key] = (art.photo(self.root, img), pad)
        pic, pad = self.sprites[key]
        c.create_image(X(bx) - pad, X(by) - pad, anchor='nw', image=pic, tags='dyn')
        return bx, by, bw, bh

    def draw_sent(self):
        X = self.X
        bx, by, bw, bh = self.side_box()
        self.text(X(bx + 26), X(by + 34), 'Example of What Is Sent' if self.sent_example else 'What Is Sent',
                  self.f['heading'], P['text_bright'])
        line = self.sent_note or ('No report from the game yet: yours has these fields, with your values.'
                                  if self.sent_example else 'The report of your last session, exactly as it is sent.')
        self.text(X(bx + 26), X(by + 56), line, self.f['small'], P['muted'], anchor='nw', width=X(bw - 52))
        self.text(X(bx + 26), X(SENT_BOX[3] + 6), 'Up and down scroll; B or Esc goes back.', self.f['small'],
                  P['muted'], anchor='nw', width=X(bw - 52))

    def draw_comment(self):
        c, X = self.canvas, self.X
        bx, by, bw, bh = self.side_box()
        self.text(X(bx + 26), X(by + 20), 'Send a Comment', self.f['heading'], P['text_bright'], anchor='nw')
        n = len(self.comment_draft)
        c.create_text(X(COMMENT_BOX[2]), X(COMMENT_BOX[3] + 6), text=f'{n} / {telemetry.TEXT_LIMIT}', anchor='ne',
                      font=self.f['small'], fill=P['salmon'] if n >= telemetry.TEXT_LIMIT else P['muted'],
                      tags='dyn')
        y = X(COMMENT_BOX[3] + 30)
        parts = [(COMMENT_WARNING, self.f['small'], P['desc_text'])]
        if self.comment_message:
            parts.append((self.comment_message, self.f['desc'],
                          P['gold'] if self.comment_message.startswith(('Sent', 'Sending')) else P['salmon']))
        r = self.focused()
        hint = r.desc[0] if r and isinstance(r.desc, tuple) and r.desc else ''
        if hint:
            parts.append((hint, self.f['small'], P['muted']))
        for text, font, fill in parts:
            tid = c.create_text(X(bx + 26), y, text=text, font=font, fill=fill, anchor='nw', width=X(bw - 52),
                                tags='dyn')
            y = c.bbox(tid)[3] + X(10)

    def rows_uninstall(self):
        def on(v):
            self.uninstall_game = bool(v)
        gd = self.settings.get('game_dir')
        return [
            Row('toggle', 'Remove the Built Game', on=on, get=lambda: self.uninstall_game,
                desc=(f'On: the game folder ({gd or "none"}) is deleted too, saves included.',
                      'Off: the game folder and your saves stay where they are.')),
            Row('divider'),
            Row('pair', actions=[('Uninstall', self.do_uninstall), ('Cancel', lambda: self.show('settings'))],
                desc=('Uninstall removes NX2Saria, its build tools and its shortcuts. Your dump is never touched.'
                      + ('' if os.name == 'nt' else
                         f' The launcher\'s logs stay in {self.layout.logs}. A Steam shortcut stays in Steam: '
                         'remove it there.'),)),
        ]

    def do_uninstall(self):
        gd = self.settings.get('game_dir') if self.uninstall_game else ''
        if gd and build.game_running(gd):
            self.message = 'Close the game first.'
            self.render()
            return
        self.ctx.log(f'uninstall (game folder too: {bool(gd)})')
        self.bg.stop_shell(5.0)
        keep = [self.settings.get('dump'), '' if gd else self.settings.get('game_dir')]
        winsys.uninstall(self.layout, gd, self.ctx.log, keep=keep)
        self.root.destroy()

    def run_job(self, job, return_to, back=None):
        self.job, self.job_return, self.job_back = job, return_to, back or return_to
        self.job_rev = -1
        self.message = ''
        winsys.keep_awake(True, self.ctx.log)
        job.start()
        self.show('job')

    def rows_job(self):
        j = self.job
        rows = []
        with j.locked():
            steps = [(st.id, st.label, st.state, st.value, st.fraction) for st in j.steps]
        for sid, label, state, value, fraction in steps:
            if state == jobs.RUNNING:
                rows.append(Row('progress', label, fraction=fraction, value=f'{int(fraction * 100)}%',
                                focus_value=True, desc=None))
            else:
                style = {jobs.DONE: 'normal', jobs.SKIPPED: 'dim', jobs.PENDING: 'dim', jobs.FAILED: 'salmon'}[state]
                rows.append(Row('value', label, value, style, check=state == jobs.DONE, desc=None,
                                focus_value=state == jobs.FAILED))
            if sid in ('romfs', 'verify') and sid != steps[-1][0]:
                rows.append(Row('divider'))
        if j.result is None:
            label = {'install': 'Cancel Installation', 'update': 'Cancel Update'}.get(j.kind, 'Cancel')
            rows.append(Row('action', label, on=self.cancel_job, height=44))
        elif j.result == 'failed':
            rows.append(Row('pair', actions=[('Try Again', self.retry_job), ('Copy Report', self.copy_report)]))
        for r in rows:
            r.desc = self.job_desc
        return rows

    def job_focus(self):
        for i, r in enumerate(self.rows):
            if self.job.result == 'failed' and r.kind == 'pair':
                return i
            if r.kind == 'progress':
                return i
        return self.focusables()[-1] if self.focusables() else 0

    def job_desc(self):
        j = self.job
        cur = j.current()
        lines = j.shown_lines()
        if j.result == 'failed':
            return {'title': 'The Build Stopped' if j.kind != 'update' or cur.id not in ('download', 'verify')
                    else 'The Update Stopped',
                    'text': [self.friendly(j.error), 'Nothing in your game folder was changed.' if cur.id not in
                             ('download', 'verify', 'tools', 'tools_update') else ''],
                    'log': lines, 'note': 'Try again first. If it stops again, use Copy Report and send it with your '
                                          'issue. Never send game files.'}
        if j.result == 'cancelled':
            return {'title': 'Cancelled', 'text': ['Nothing was changed that a new start cannot finish.']}
        if j.result == 'ok':
            return {'title': 'Done', 'text': [f'Finished in {jobs.mmss(j.elapsed())}.']}
        text = [cur.desc + (f' {cur.detail}.' if cur.detail else '')]
        eta = j.eta()
        return {'title': self.step_title(cur), 'text': text, 'progress': j.overall(),
                'progress_label': ('Overall', self.eta_text(eta)),
                'log': lines,
                'note': 'Keep using your PC if you like. It stays awake until the build is done.'
                if j.kind != 'update' or cur.id not in ('download', 'verify') else
                'Your saves and settings stay as they are.'}

    @staticmethod
    def eta_text(eta):
        if not eta:
            return ''
        minutes = max(1, int(eta // 60 + 1))
        return 'about 1 minute left' if minutes == 1 else f'about {minutes} minutes left'

    def step_title(self, st):
        return {'tools': 'Gathering Build Tools', 'tools_update': 'Updating Build Tools', 'check': 'Inspecting Your Game',
                'exefs': 'Unpacking the Program', 'romfs': 'Packing the Game Data', 'lift': 'Translating the Code',
                'compile': 'Compiling', 'compile_changed': 'Compiling Changed Files', 'shaders': 'Preparing the Shaders',
                'prompts': 'Drawing the Button Prompts', 'scan': 'Checking the Game Files', 'ready': 'Ready to Play',
                'download': 'Downloading', 'verify': 'Verifying', 'swap': 'Swapping In the New Build'}.get(st.id,
                                                                                                         st.label)

    @staticmethod
    def friendly(err):
        e = (err or 'unknown error').strip()
        return e[0].upper() + e[1:] + ('' if e.endswith('.') else '.')

    def cancel_job(self):
        if self.job and self.job.result is None:
            self.job.cancel()

    def retry_job(self):
        j = self.job
        if isinstance(j, jobs.InstallJob):
            self.run_job(jobs.InstallJob(self.ctx, j.dump, j.game_dir), self.job_return, self.job_back)
        elif isinstance(j, jobs.ContinueUpdateJob):
            self.run_job(jobs.ContinueUpdateJob(self.ctx, j.game_dir, j.old, j.dump), self.job_return)
        elif isinstance(j, jobs.RebuildJob):
            self.run_job(jobs.RebuildJob(self.ctx, j.game_dir, j.dump), self.job_return)
        elif isinstance(j, jobs.UpdateDownloadJob):
            self.run_job(jobs.UpdateDownloadJob(self.ctx, j.release), self.job_return)

    def copy_report(self):
        j = self.job
        report = jobs.report_text(j, self.layout.version, 'checkout' if self.layout.dev else 'release', sys.platform)
        self.root.clipboard_clear()
        self.root.clipboard_append(report)
        self.message = 'Report copied.'
        self.render()

    def leave_job(self):
        j = self.job
        if j.result == 'ok':
            self.show(self.job_return)
        elif j.result == 'cancelled':
            self.show(self.job_back)
        else:
            self.show(self.job_back)
        self.home_reports(j.doing())

    def job_finished(self):
        j = self.job
        winsys.keep_awake(False, self.ctx.log)
        self.ctx.log(f'job {j.kind}: {j.result} {j.error}')
        if j.result in ('ok', 'failed'):
            self.sounds.play('select' if j.result == 'ok' else 'back')
        mod_outcome = mods_job.finish_mods_job(self.ctx, j, self.mods_failed) if j.after == 'play' else None
        if j.result == 'ok':
            if j.after == 'restart':
                if winsys.restart(self.layout, ['--continue-update', versions.display(self.layout.version)]):
                    self.root.after(200, self.root.destroy)
                    return
                self.message = 'The update is ready: start NX2Saria again to finish it.'
            elif j.after == 'staged':
                self.message = 'The update was downloaded; a checkout keeps running from the repository.'
            elif j.after == 'play':
                self.message, self.mods_failed = '', mod_outcome[1]
                self.show('home', self.home_row('Play'))
                self.play(built=True)
                return
            self.mods_failed = []
            if not self.settings.get('keep_cache') and j.kind in ('install', 'update', 'rebuild'):
                self.drop_build_cache()
            if j.kind == 'install':
                self.message = 'The game is built. Select Play.'
            elif j.kind in ('update', 'rebuild'):
                self.message = 'The game is rebuilt and up to date.' if j.kind == 'rebuild' else \
                    f'NX2Saria is now {versions.display(self.layout.version)}.'
                self.release = None
            elif j.kind == 'mod':
                self.mods_message = j.note
                self.gb_updates.pop(getattr(j, 'name', None), None)
            note = getattr(j, 'note', '')
            if note and j.after is None and j.kind != 'mod':
                self.message = f'{self.message} {note}'.strip()
            self.reload_fonts_if_new()
            self.show(self.job_return)
            if j.kind == 'install' and self.settings.get('auto_check'):
                self.check_now()
            self.home_reports(j.doing())
        elif j.result == 'cancelled':
            self.mods_failed = mod_outcome[1] if mod_outcome else getattr(j, 'waiting', self.mods_failed)
            self.show(self.job_back)
            self.home_reports(j.doing())
        else:
            self.mods_failed = mod_outcome[1] if mod_outcome else getattr(j, 'waiting', self.mods_failed)
            self.show('job')

    drop_build_cache = mods_job.drop_build_cache

    def reload_fonts_if_new(self):
        if not self.game_fonts and gamefiles.cached_fonts(self.layout):
            self.reload_fonts()

    def tick(self):
        try:
            if self.check and self.check.result is not None and not getattr(self.check, 'seen', False):
                self.check.seen = True
                self.check_done()
            self.tasks.poll()
            ev = self.bg.poll(self.release, busy=bool(self.job and self.job.result is None))
            if ev:
                self.background_event(ev)
            shell = self.bg.poll_shell(self.release, busy=bool(self.job and self.job.result is None))
            if shell == 'ok' and self.screen == 'settings':
                self.show('settings', self.focus)
            if self.screen == 'job' and self.job:
                if self.job.rev != self.job_rev:
                    self.job_rev = self.job.rev
                    if self.job.result is not None:
                        self.job_finished()
                    else:
                        self.rows = self.rows_job()
                        self.focus = self.job_focus()
                        self.render()
                elif int(time.time()) != self.last_second and self.job.result is None:
                    self.render()
            self.question_tick()
            self.last_second = int(time.time())
        except Exception as e:
            self.ctx.log(f'tick: {e!r}')
        self.root.after(150, self.tick)

    def minute(self):
        try:
            if not self.args.selftest and self.screen in ('home', 'settings'):
                last = max(self.settings.get('last_check', 0.0), self.check_started)
                if self.settings.get('auto_check') and time.time() - last >= jobs.RECHECK:
                    self.check_now()
                if self.bg.waiting and not (self.game_run and self.game_run.alive()):
                    self.install_staged('the game closed')
        except Exception as e:
            self.ctx.log(f'minute: {e!r}')
        self.root.after(60000, self.minute)

    def animate(self):
        moving = False
        try:
            now = time.perf_counter()
            dt = min(0.1, max(0.0, now - self.anim_last))
            self.anim_last = now
            moving = self.animated() and self.root.state() == 'normal' and winsys.in_front(self.root)
            self.moving = moving
            if moving:
                self.anim_t += dt
                self.step_slide(dt)
                self.step_cursor(dt)
                self.step_backdrop(dt)
        except Exception as e:
            self.ctx.log(f'animate: {e!r}')
        self.root.after(FRAME_MS if moving else 300, self.animate)

    def step_slide(self, dt):
        if not self.slide:
            return
        left = self.slide * math.exp(-dt * 16)
        if abs(left) < 1:
            left = 0.0
        self.canvas.move('dyn', int(left) - self.slide_applied, 0)
        self.slide, self.slide_applied = left, int(left)

    def step_cursor(self, dt):
        c = self.canvas
        if self.cursor_frames:
            k = int(self.anim_t / 1.6 * len(self.cursor_frames)) % len(self.cursor_frames)
            if k != self.cursor_k:
                self.cursor_k = k
                c.itemconfigure('cursor', image=self.cursor_frames[k])
        if self.cur_xy and self.cur_target and self.cur_xy != self.cur_target:
            (x, y), (tx, ty) = self.cur_xy, self.cur_target
            f = 1 - math.exp(-dt * 22)
            x, y = x + (tx - x) * f, y + (ty - y) * f
            if abs(tx - x) < 0.6 and abs(ty - y) < 0.6:
                x, y = tx, ty
            self.cur_xy = (x, y)
            c.coords('cursor', round(x) + self.slide_applied, round(y))

    def step_backdrop(self, dt):
        c, t = self.canvas, self.anim_t
        for sp in self.sparks:
            sp['y'] -= sp['vy'] * dt
            if sp['y'] < BAND[2] - 8:
                sp['y'] = H + 8
            at = (self.X(sp['x'] + math.sin(t * sp['rate'] + sp['phase']) * sp['sway']), self.X(sp['y']))
            if at != sp.get('at'):
                sp['at'] = at
                c.coords(sp['id'], *at)
            k = int((math.sin(t * sp['rate'] * 2.3 + sp['phase'] * 3) + 1) * 1.49)
            if k != sp['shown']:
                sp['shown'] = k
                c.itemconfigure(sp['id'], image=sp['pics'][k])
        if self.sprig_xy:
            x, y = self.sprig_xy
            at = (x, y + round(math.sin(t * 2.6) * self.X(2)))
            if at != getattr(self, 'sprig_at', None):
                self.sprig_at = at
                c.coords('sprig', *at)
            if self.halo:
                k = int(t / 2.4 * len(self.halo)) % len(self.halo)
                if k != getattr(self, 'halo_k', None):
                    self.halo_k = k
                    c.itemconfigure('halo', image=self.halo[k])

    def render(self):
        c = self.canvas
        c.delete('dyn')
        if self.screen == 'job' and self.job:
            if self.job.result is None or self.rows == []:
                self.rows = self.rows_job()
            if not (0 <= self.focus < len(self.rows)) or not self.rows[self.focus].focusable:
                self.focus = self.job_focus()
        x0, x1, y = ROWS
        heights, self.row_gap = self.fit_rows(y, H - 46 if self.screen == 'job' else H - 12)
        for i, (r, h) in enumerate(zip(self.rows, heights)):
            self.draw_row_tagged(i, self.X(x0), self.X(y), self.X(x1), self.X(y + h))
            y += h + self.row_gap
        self.lit = self.focus
        self.draw_status()
        self.draw_cursor()
        if self.screen == 'color' and self.pick:
            self.draw_picker()
        elif self.screen == 'sent_view':
            self.draw_sent()
        elif self.screen == 'comment':
            self.draw_comment()
        elif self.screen == 'mod_gb':
            self.draw_gb()
        else:
            self.draw_desc()
        self.slide_applied = int(self.slide)
        if self.slide_applied:
            c.move('dyn', self.slide_applied, 0)

    def draw_row_tagged(self, i, x0, y0, x1, y1):
        c = self.canvas
        last = max(c.find_all() or (0,))
        self.draw_row(self.rows[i], x0, y0, x1, y1)
        for item in c.find_all():
            if item > last:
                c.addtag_withtag(f'row{i}', item)

    def refocus(self, old):
        c, rows = self.canvas, self.rows
        again = sorted({i for i in (self.lit, old, self.focus) if i is not None})
        if (self.slide_applied or self.screen == 'job' or (self.screen == 'color' and self.pick)
                or not all(0 <= i < len(rows) and rows[i].rect for i in again)):
            self.render()
            return
        for i in again:
            c.delete(f'row{i}')
        c.delete('cursor')
        c.delete('desc')
        for i in again:
            self.draw_row_tagged(i, *rows[i].rect)
        self.lit = self.focus
        self.draw_cursor()
        self.draw_desc()

    def fit_rows(self, top, bottom):
        rows = self.rows
        hs = [r.h for r in rows]
        gaps = max(1, len(rows) - 1)
        room = bottom - top
        for stage in ('gaps', 'dividers', 'rows'):
            if stage == 'dividers':
                hs = [min(h, 14) if r.kind == 'divider' else h for r, h in zip(rows, hs)]
            elif stage == 'rows':
                over = sum(hs) + 6 * gaps - room
                cut = -(-over // max(1, sum(1 for r in rows if r.kind != 'divider')))
                hs = [h if r.kind == 'divider' else max(30, h - cut) for r, h in zip(rows, hs)]
            gap = min(GAP, (room - sum(hs)) // gaps)
            if gap >= 6:
                return hs, gap
        if sum(hs) + 6 * gaps <= room:
            return hs, 6
        hs = [min(h, 6) if r.kind == 'divider' else min(h, 29) for r, h in zip(rows, hs)]
        return hs, max(3, min(6, (room - sum(hs)) // gaps))

    def draw_status(self):
        if self.screen != 'job' or not self.job:
            return
        j = self.job
        steps = [s for s in j.steps]
        cur = j.current()
        n = steps.index(cur) + 1 if cur in steps else len(steps)
        left = f'Stopped at step {n} of {len(steps)}' if j.result == 'failed' else f'Step {n} of {len(steps)}'
        if self.message:
            left = self.message
        y = self.X(H - 24)
        self.canvas.create_text(self.X(PANEL[0] + 30), y, text=left, anchor='sw', font=self.f['status'],
                                fill=P['status'], tags='dyn')
        self.canvas.create_text(self.X(PANEL[2] - 30), y, text=f'Elapsed {jobs.mmss(j.elapsed())}', anchor='se',
                                font=self.f['status'], fill=P['status'], tags='dyn')

    def text(self, x, y, text, font, fill, anchor='w', shadow=True, width=0):
        c = self.canvas
        if shadow:
            c.create_text(x + 1, y + 1, text=text, font=font, fill=P['text_shadow'], anchor=anchor, tags='dyn',
                          width=width)
        return c.create_text(x, y, text=text, font=font, fill=fill, anchor=anchor, tags='dyn', width=width)

    def draw_row(self, r, x0, y0, x1, y1):
        c, s, X = self.canvas, self.s, self.X
        r.rect = (x0, y0, x1, y1)
        if r.kind == 'divider':
            img = self.sprite(('filigree', x1 - x0), lambda: art.filigree(x1 - x0, s)[0])
            c.create_image(x0, (y0 + y1) // 2, anchor='w', image=img, tags='dyn')
            return
        if r.kind in ('action', 'pair'):
            parts = [(r.label, r.on)] if r.kind == 'action' else r.actions
            gap = X(GAP)
            w = (x1 - x0 - gap * (len(parts) - 1)) // len(parts)
            r.parts = []
            for k, (label, cb) in enumerate(parts):
                px0 = x0 + k * (w + gap)
                px1 = px0 + w if k < len(parts) - 1 else x1
                lit = r is self.focused() and (r.kind == 'action' or getattr(r, 'pick', 0) == k)
                img = self.sprite(('label', px1 - px0, y1 - y0, lit),
                                  lambda a=px1 - px0, b=y1 - y0: art.label_cell(a, b, s, lit))
                ring = max(1, int(round(s)))
                c.create_image(px0 - ring, y0 - ring, anchor='nw', image=img, tags='dyn')
                font = self.fit_font(self.f['action_big'] if r.h >= 50 else self.f['action'], label,
                                     px1 - px0 - X(16))
                self.text((px0 + px1) // 2, (y0 + y1) // 2, label, font, P['text_bright'], anchor='center')
                r.parts.append(((px0, y0, px1, y1), label, cb))
            r.value_rect = None
            return
        lw = X(LABEL_W)
        lx1 = x0 + lw
        lit = r is self.focused()
        img = self.sprite(('label', lw, y1 - y0, lit), lambda: art.label_cell(lw, y1 - y0, s, lit))
        ring = max(1, int(round(s)))
        c.create_image(x0 - ring, y0 - ring, anchor='nw', image=img, tags='dyn')
        tx = x0 + X(16)
        if r.icon:
            size = X(32)
            ic = self.sprite(('icon', r.icon, size), lambda: art.framed_icon(size, s, r.icon))
            c.create_image(tx, (y0 + y1) // 2, anchor='w', image=ic, tags='dyn')
            tx += size + X(14)
        font = (self.f['big'] if r.icon else self.f['big_small']) if r.big else self.f['label']
        font = self.fit_font(font, r.label, lx1 - tx - X(10) - (X(32) if r.badge else 0))
        tid = self.text(tx, (y0 + y1) // 2, r.label, font, P['text_bright'] if r.big else P['text'])
        if r.badge:
            bx = self.canvas.bbox(tid)[2] + X(10)
            size = X(22)
            b = self.sprite(('badge', size), lambda: art.badge(size, s))
            c.create_image(bx, (y0 + y1) // 2, anchor='w', image=b, tags='dyn')
            c.create_text(bx + (size + 4) // 2, (y0 + y1) // 2, text='!', font=self.f['badge'],
                          fill=P['badge_text'], tags='dyn')
        vx0 = lx1
        r.value_rect = (vx0, y0, x1, y1)
        c.create_rectangle(vx0, y0, x1 - 1, y1 - 1, fill=P['value'], outline=P['value_border'], width=1, tags='dyn')
        pad = X(3) if not r.big else X(4)
        ix0, iy0, ix1, iy1 = vx0 + pad, y0 + pad, x1 - pad, y1 - pad
        cy = (y0 + y1) // 2
        cx = (vx0 + x1) // 2
        vfont = self.f['label'] if r.kind in ('toggle', 'enum', 'progress') or r.style == 'orange_arrow' \
            else self.f['value']
        if r.kind == 'toggle':
            on = bool(r.get())
            mid = (ix0 + ix1) // 2
            for k, (label, sel) in enumerate((('On', on), ('Off', not on))):
                sx0, sx1 = (ix0, mid) if k == 0 else (mid, ix1)
                if sel:
                    self.orange(sx0, iy0, sx1, iy1)
                self.canvas.create_text((sx0 + sx1) // 2, cy, text=label, font=vfont,
                                        fill=P['on_text'] if sel else P['off'], tags='dyn')
        elif r.kind == 'enum':
            self.orange(ix0, iy0, ix1, iy1)
            cw, ch = X(9), X(12)
            for left in (True, False):
                img = self.sprite(('chev', cw, ch, left, 'on'), lambda lf=left: art.chevron(cw, ch, P['on_text'], lf))
                c.create_image(ix0 + X(9) if left else ix1 - X(9), cy, anchor='w' if left else 'e', image=img,
                               tags='dyn')
            self.canvas.create_text(cx, cy, text=r.get(), font=vfont, fill=P['on_text'], tags='dyn')
        elif r.kind == 'progress':
            fw = int((ix1 - ix0) * max(0.0, min(1.0, r.fraction)))
            if fw > 2:
                self.orange(ix0, iy0, ix0 + fw, iy1)
            self.canvas.create_text(cx + 1, cy + 1, text=r.value, font=vfont, fill=P['band_shadow'], tags='dyn')
            self.canvas.create_text(cx, cy, text=r.value, font=vfont, fill=P['on_text'], tags='dyn')
        elif r.style == 'orange_arrow':
            self.orange(ix0, iy0, ix1, iy1)
            cw, ch = X(9), X(12)
            vfont, text = self.value_text(r, vfont, (ix1 - ix0) - X(30) - cw)
            label_w = measure(vfont, text)
            total = label_w + X(10) + cw
            sx = cx - total // 2
            self.canvas.create_text(sx, cy, text=text, font=vfont, fill=P['on_text'], anchor='w', tags='dyn')
            img = self.sprite(('chev', cw, ch, False, 'on'), lambda: art.chevron(cw, ch, P['on_text']))
            c.create_image(sx + label_w + X(10), cy, anchor='w', image=img, tags='dyn')
        elif r.style == 'swatch':
            cw, ch = X(9), X(12)
            img = self.sprite(('chev', cw, ch, False, 'dim'), lambda: art.chevron(cw, ch, P['chevron_dim']))
            c.create_image(x1 - X(16), cy, anchor='e', image=img, tags='dyn')
            tw = measure(vfont, r.value.upper())
            sw = X(26)
            sx = (vx0 + x1 - X(16) - cw - X(10)) // 2 - (sw + X(10) + tw) // 2
            c.create_rectangle(sx, cy - X(9), sx + sw, cy + X(9), fill=r.value, outline=P['value_border'], tags='dyn')
            c.create_text(sx + sw + X(10), cy, text=r.value.upper(), font=vfont, fill=P['value_text'], anchor='w',
                          tags='dyn')
        elif r.style == 'arrow':
            cw, ch = X(9), X(12)
            img = self.sprite(('chev', cw, ch, False, 'dim'), lambda: art.chevron(cw, ch, P['chevron_dim']))
            c.create_image(x1 - X(16), cy, anchor='e', image=img, tags='dyn')
            if r.value:
                right = x1 - X(16) - cw - X(10)
                avail = right - vx0 - X(16)
                vfont = self.fit_font(vfont, r.value, avail, 0.8)
                c.create_text((vx0 + right) // 2, cy, text=fit(vfont, r.value, avail), font=vfont,
                              fill=P['value_text'], tags='dyn')
        else:
            color = {'normal': P['value_text'], 'dim': P['dim'], 'salmon': P['salmon']}.get(r.style, P['value_text'])
            avail = (x1 - vx0) - X(20) - (X(21) if r.check else 0)
            vfont, label = self.value_text(r, vfont, avail)
            tw = measure(vfont, label)
            sx = cx - (tw + (X(21) if r.check else 0)) // 2
            if r.check:
                size = X(14)
                ck = self.sprite(('check', size), lambda: art.check_mark(size, s))
                c.create_image(sx, cy, anchor='w', image=ck, tags='dyn')
                sx += X(21)
            self.canvas.create_text(sx, cy, text=label, font=vfont, fill=color, anchor='w', tags='dyn')

    def orange(self, x0, y0, x1, y1, tags=('dyn',)):
        c = self.canvas
        c.create_rectangle(x0, y0, x1 - 1, y1 - 1, fill=P['orange'], outline=P['orange_dark'], width=1, tags=tags)
        if x1 - x0 > 4:
            c.create_rectangle(x0 + 1, y0 + 1, x1 - 2, y1 - 2, outline=P['orange_light'], width=1, tags=tags)

    def draw_cursor(self):
        r = self.focused()
        self.cursor_frames = []
        if not r or not r.rect:
            self.cur_xy = self.cur_target = None
            return
        if r.kind == 'pair' and r.parts:
            box = r.parts[getattr(r, 'pick', 0)][0]
        elif (r.kind in ('toggle', 'enum', 'progress') or r.focus_value) and r.value_rect:
            box = r.value_rect
        else:
            box = r.rect
        x0, y0, x1, y1 = box
        frames, mg = self.glow(x1 - x0, y1 - y0)
        self.cursor_frames = frames
        self.cursor_k %= len(frames)
        target = (float(x0 - mg), float(y0 - mg))
        glide = self.moving and self.cur_xy and self.cur_screen == self.screen and not self.slide
        self.cur_xy = self.cur_xy if glide else target
        self.cur_target, self.cur_screen = target, self.screen
        self.canvas.create_image(round(self.cur_xy[0]), round(self.cur_xy[1]), anchor='nw',
                                 image=frames[self.cursor_k], tags=('dyn', 'cursor'))

    def glow(self, w, h):
        key = ('glow', w, h)
        if key not in self.sprites:
            frames, mg = art.glow_frames(w, h, self.s)
            self.sprites[key] = ([art.photo(self.root, f) for f in frames], mg)
        return self.sprites[key]

    def draw_desc(self):
        if self.notes_canvas:
            self.notes_canvas.destroy()
            self.notes_canvas = None
        if self.notes_scrollbar:
            self.notes_scrollbar.destroy()
            self.notes_scrollbar = None
        r = self.focused()
        d = r.desc if r else None
        if callable(d):
            d = d()
        if not d:
            if self.message and self.screen != 'job':
                d = (self.message,)
            else:
                return
        if isinstance(d, tuple):
            d = {'text': [t for t in d if t]}
        elif self.message and self.screen in ('first_run', 'settings', 'uninstall', 'udmabuf'):
            d = dict(d)
            d['text'] = [self.message] + list(d.get('text', []))
        c, X = self.canvas, self.X
        dx, dw = DESC
        x0 = X(dx)
        w = X(dw)
        padx, pady = X(26), X(22)
        inner = w - 2 * padx
        items = []
        y = 0

        def add(kind, *args):
            items.append((kind, args))

        if d.get('title'):
            add('text', d['title'], self.f['heading'], P['text_bright'], X(14))
        for t in d.get('text', []):
            if t:
                add('text', t, self.f['desc'], P['desc_text'], X(12))
        if d.get('progress') is not None:
            add('progress', d['progress'], d.get('progress_label', ('', '')))
        if d.get('divider'):
            add('filigree')
        if d.get('subtitle'):
            add('text', d['subtitle'], self.f['sub'], P['gold'], X(8))
        if d.get('bullets'):
            add('notes', d['bullets'])
        if d.get('log'):
            add('log', d['log'])
        for t in d.get('fine', []):
            add('text', t, self.f['small'], P['desc_text'], X(7))
        if d.get('note'):
            add('text', d['note'], self.f['small'], P['muted'], X(4))
        top0 = X(112)
        y = top0 + pady
        made = []
        for kind, args in items:
            if kind == 'text':
                text, font, fill, after = args
                tid = c.create_text(x0 + padx, y, text=text, font=font, fill=fill, anchor='nw', width=inner,
                                    tags=('dyn', 'desc'))
                bb = c.bbox(tid)
                y = bb[3] + after
                made.append(tid)
            elif kind == 'progress':
                frac, (left, right) = args
                c.create_text(x0 + padx, y, text=left, font=self.f['small'], fill=P['muted'], anchor='nw',
                              tags=('dyn', 'desc'))
                c.create_text(x0 + w - padx, y, text=right, font=self.f['small'], fill=P['muted'], anchor='ne',
                              tags=('dyn', 'desc'))
                y += self.f['small'].metrics('linespace') + X(6)
                h = X(22)
                c.create_rectangle(x0 + padx, y, x0 + w - padx - 1, y + h - 1, fill=P['value'],
                                   outline=P['value_border'], tags=('dyn', 'desc'))
                fw = int((inner - X(6)) * frac)
                if fw > 2:
                    self.orange(x0 + padx + X(3), y + X(3), x0 + padx + X(3) + fw, y + h - X(3), ('dyn', 'desc'))
                y += h + X(14)
            elif kind == 'filigree':
                img = self.sprite(('filigree', inner), lambda: art.filigree(inner, self.s)[0])
                c.create_image(x0 + padx, y + X(9), anchor='w', image=img, tags=('dyn', 'desc'))
                y += X(22)
            elif kind == 'bullet':
                (text,) = args
                c.create_rectangle(x0 + padx + X(1), y + X(8), x0 + padx + X(6), y + X(13), fill=P['bullet'],
                                   outline='', tags=('dyn', 'desc'))
                tid = c.create_text(x0 + padx + X(16), y, text=text, font=self.f['value'], fill=P['desc_text'],
                                    anchor='nw', width=inner - X(16), tags=('dyn', 'desc'))
                y = c.bbox(tid)[3] + X(8)
            elif kind == 'notes':
                (notes,) = args
                footer_space = 0
                if d.get('log'):
                    footer_space += self.f['mono'].metrics('linespace') * min(len(d['log']), 6) + X(34)
                if d.get('note'):
                    words, lines, current = d['note'].split(), 0, ''
                    for word in words:
                        candidate = f'{current} {word}'.strip()
                        if current and measure(self.f['small'], candidate) > inner:
                            lines += 1
                            current = word
                        else:
                            current = candidate
                    footer_space += (lines + bool(current)) * self.f['small'].metrics('linespace') + X(8)
                available = X(H - 36) - y - pady - footer_space
                viewport_h = max(X(72), available)
                bullet_x = X(16)
                note_w = inner - bullet_x - X(7)
                line_h = self.f['value'].metrics('linespace')
                wrapped = []
                for note in notes:
                    words, lines, current = note.split(), [], ''
                    for word in words:
                        if measure(self.f['value'], word) > note_w:
                            if current:
                                lines.append(current)
                                current = ''
                            chunk = ''
                            for char in word:
                                if chunk and measure(self.f['value'], chunk + char) > note_w:
                                    lines.append(chunk)
                                    chunk = char
                                else:
                                    chunk += char
                            current = chunk
                            continue
                        candidate = f'{current} {word}'.strip()
                        if current and measure(self.f['value'], candidate) > note_w:
                            lines.append(current)
                            current = word
                        else:
                            current = candidate
                    if current:
                        lines.append(current)
                    wrapped.append(lines or [''])
                total_h = sum(len(lines) * line_h + X(8) for lines in wrapped)
                needs_scroll = total_h > viewport_h
                sb_w = X(7) if needs_scroll else 0
                view_w = inner - sb_w
                child = tk.Canvas(self.root, width=view_w, height=viewport_h, highlightthickness=0, bd=0,
                                  background=P['panel'], yscrollincrement=max(1, line_h), takefocus=False)
                cy = 0
                for lines in wrapped:
                    child.create_rectangle(X(1), cy + X(8), X(6), cy + X(13), fill=P['bullet'], outline='')
                    for line in lines:
                        child.create_text(bullet_x, cy, text=line, font=self.f['value'], fill=P['desc_text'], anchor='nw')
                        cy += line_h
                    cy += X(8)
                child.configure(scrollregion=(0, 0, view_w, max(viewport_h, cy)))
                self.notes_canvas = child
                c.create_window(x0 + padx, y, anchor='nw', window=child, width=view_w, height=viewport_h,
                                tags=('dyn', 'desc'))
                if needs_scroll:
                    sb = tk.Scrollbar(self.root, orient='vertical', command=child.yview, width=sb_w,
                                      troughcolor=P['value'], background=P['gold'], activebackground=P['text_bright'],
                                      highlightthickness=0, bd=0)
                    child.configure(yscrollcommand=sb.set)
                    self.notes_scrollbar = sb
                    c.create_window(x0 + padx + view_w, y, anchor='nw', window=sb, width=sb_w,
                                    height=viewport_h, tags=('dyn', 'desc'))
                    child.bind('<MouseWheel>', lambda e: (child.yview_scroll(-int(e.delta / 120), 'units'), 'break')[1])
                    child.bind('<Button-4>', lambda e: (child.yview_scroll(-1, 'units'), 'break')[1])
                    child.bind('<Button-5>', lambda e: (child.yview_scroll(1, 'units'), 'break')[1])
                    child.bind('<Prior>', lambda e: (child.yview_scroll(-5, 'units'), 'break')[1])
                    child.bind('<Next>', lambda e: (child.yview_scroll(5, 'units'), 'break')[1])
                    version = d.get('notes_version', '')
                    if version and version not in self.notes_logged:
                        self.notes_logged.add(version)
                        self.ctx.log(f"what's new: notes for {version} exceed the panel; scrolling enabled")
                y += viewport_h
            elif kind == 'log':
                (lines,) = args
                lh = self.f['mono'].metrics('linespace')
                shown = [fit(self.f['mono'], ln, inner - X(24)) for ln in lines[-6:]]
                h = lh * max(len(shown), 1) + X(20)
                c.create_rectangle(x0 + padx, y, x0 + w - padx - 1, y + h - 1, fill=P['value'],
                                   outline=P['value_border'], tags=('dyn', 'desc'))
                ty = y + X(10)
                for ln in shown:
                    color = P['salmon'] if ln.lower().startswith(('error', 'stopped')) else P['log_text']
                    c.create_text(x0 + padx + X(12), ty, text=ln, font=self.f['mono'], fill=color, anchor='nw',
                                  tags=('dyn', 'desc'))
                    ty += lh
                y += h + X(14)
        height = (min(y - top0 + pady - X(4), X(H - 36) - top0)
                  if self.notes_canvas and self.notes_scrollbar else y - top0 + pady - X(4))
        top = X(236) if height < X(200) else X(112)
        top = min(top, X(H - 30) - height) if top + height > X(H - 30) else top
        top = max(top, X(112))
        dy = top - top0
        if dy:
            c.move('desc', 0, dy)
        hb = max(X(60), height)
        key = ('desc', w, hb // 4)
        if key not in self.sprites:
            img, pad = art.desc_box(w, hb, self.s, self.see_through())
            self.sprites[key] = (art.photo(self.root, img), pad)
        pic, pad = self.sprites[key]
        bid = c.create_image(x0 - pad, top - pad, anchor='nw', image=pic, tags=('dyn', 'desc'))
        c.tag_lower(bid, 'desc')


def parse_args(argv):
    ap = argparse.ArgumentParser(prog='NX2Saria')
    ap.add_argument('--from', dest='source', help='a folder to look in for the dump first (the setup\'s folder)')
    ap.add_argument('--continue-update', metavar='OLD', help='finish an update after the restart (from OLD)')
    ap.add_argument('--rolled-back', metavar='VERSION', help='the stub went back from VERSION')
    ap.add_argument('--uninstall', action='store_true')
    ap.add_argument('--offer-electron', action='store_true', help='offer the new launcher once (the stub, start script)')
    ap.add_argument('--root', help='the launcher folder (tests)')
    ap.add_argument('--selftest', action='store_true', help='draw every screen and close')
    ap.add_argument('--shots', help='with --selftest: save a PNG of each screen into this folder')
    ap.add_argument('--screen', choices=('consent', 'sent', 'comment', 'reports', 'crash'),
                    help='open this screen of the session reports at once (looking at it, screenshots)')
    ap.add_argument('--play', action='store_true',
                    help='start the game without the window and wait for it (the Steam shortcut, launcher/steam.py)')
    ap.add_argument('--play-window', metavar='REASON', default='',
                    help='Play from Steam needs this window (no_game or mods_build): the start entry passes it on')
    a, _unknown = ap.parse_known_args(argv)
    return a


def single_instance(layout, wait):
    return locks.FileLock(layout.instance_lock, 'the launcher window', wait=wait, where=layout.root)


def tell(text):
    try:
        if os.name == 'nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, NAME, 0x40)
        else:
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showinfo(NAME, text, parent=root)
            root.destroy()
    except Exception:
        print(text, file=sys.stderr)


class WindowNeeded:
    def __init__(self, reason):
        self.reason = reason


def play_only(ctx):
    gd = ctx.settings.get('game_dir')
    exe = game_executable(gd) if gd else None
    if not exe or not exe.is_file():
        return WindowNeeded('no_game')
    try:
        locks.FileLock(ctx.layout.instance_lock, 'play from Steam', where=ctx.layout.root).release()
    except locks.Busy:
        job = jobs.running_job(ctx)
        if job:
            ctx.log(f'play from Steam: not started: the launcher is busy with {job["task"]}')
            tell(f'NX2Saria is busy with {job["task"]}. Start the game when it is done.')
            return 0
    if saves.game_running(gd):
        ctx.log('play from Steam: the game is already running')
        return 0
    try:
        for line in mods.prepare(gd, log=ctx.log):
            pass
        waiting = mods.code_waiting(gd) if build.can_rebuild(gd) else []
    except OSError as e:
        ctx.log(f'play from Steam: mods: {e}')
        waiting = []
    if waiting:
        ctx.log(f'play from Steam: the game is built again first for the code of {", ".join(waiting)}')
        return WindowNeeded('mods_build')
    if not commit.confirm_play_memory(gd, ctx.log, settings=ctx.settings):
        return 0
    started = time.time()
    try:
        run = GameRun(winsys.start_game(exe), gd, started)
    except OSError as e:
        ctx.log(f'play from Steam: {exe}: {e}')
        return None
    ctx.log(f'play from Steam: {exe}')
    time.sleep(2)
    while run.running():
        time.sleep(1)
    end = run.end()
    ctx.log(f'play from Steam: {end.log}')
    kind, asked = game_session.end_kind(run.code(), end), game_session.end_asked(gd, run.code())
    if telemetry.enabled():
        telemetry.synthesize_crash(gd, ctx.log)
    if end.note:
        note_exit_in_log(gd, end.note)
    crash_offer.game_ended(ctx.settings, gd, kind, asked, end.message, ctx.log)
    if end.alarm:
        tell(end.message)
    return 0


def main(argv=None):
    a = parse_args(sys.argv[1:] if argv is None else argv)
    winsys.dpi_aware()
    winsys.app_id()
    from ..paths import Layout
    ctx = Context(Layout(root=a.root) if a.root else None)
    if a.play and not a.selftest:
        code = play_only(ctx)
        if isinstance(code, WindowNeeded):
            if open_play_window(ctx, code.reason):
                return 0
        elif code is not None:
            return code
    lock = None
    if not a.selftest:
        try:
            lock = single_instance(ctx.layout, 20 if (a.continue_update or a.rolled_back) else 2)
        except locks.Busy as e:
            ctx.log(f'not started: {e}')
            tell(f'NX2Saria is already running: {e}.\n\nIts window may be hidden while the game runs; it comes back '
                 'when you quit the game.')
            return 0
    from .. import errors
    errors.install(ctx)
    code = 0
    unwake = None
    app = None
    try:
        root = tk.Tk(className='NX2Saria')
        root.report_callback_exception = errors.window_hook(ctx)
        app = App(root, ctx, a)

        def end_signal(name):
            nonlocal code
            code = 128 + getattr(signal, name)
            at = time.monotonic()
            try:
                root.after(0, lambda: app.on_close(f'ended by {name}', at))
            except tk.TclError:
                pass
        taken = errors.on_end_signals(end_signal)
        if taken:
            how, unwake = errors.wake_for_signals(root)
            ctx.log(f'window: {" and ".join(taken)} {"close" if len(taken) > 1 else "closes"} it, {how}')
        if a.selftest:
            from .selftest import run
            root.after(300, lambda: run(app, a.shots))
        root.mainloop()
        if not app.closed:
            ctx.log(f'window ended on the {app.screen} screen after {time.monotonic() - app.opened:.0f} s')
    finally:
        if unwake:
            unwake()
        errors.finish(ctx)
        if lock:
            lock.release()
    if app is not None and app.relaunch is not None:
        start_again(ctx, app.relaunch)
    return code


def open_play_window(ctx, reason):
    args = ['--play-window', reason]
    if os.name == 'nt' and reason == 'mods_build':
        ctx.log(f'launcher: play needs a window ui=tk reason={reason} keep=steam_tracking')
        return False
    chosen = activation.choose(ctx.layout, args, updater.current(ctx.layout), ctx.log)
    restart = chosen.ui == 'electron' and winsys.can_restart(ctx.layout)
    ctx.log(f'launcher: play needs a window {"predicted=electron" if restart else "ui=tk"} reason={reason}')
    if not restart:
        return False
    try:
        return winsys.restart(ctx.layout, args)
    except OSError as e:
        ctx.log(f'launcher: play window: the restart failed: {e}; the window is Tk')
        return False


def start_again(ctx, args):
    ctx.log('launcher choice: restarting through the start entry')
    try:
        if winsys.restart(ctx.layout, args):
            return
        reason = 'no start entry'
    except OSError as e:
        reason = str(e)
    ctx.log(f'launcher choice: the restart failed: {reason}')
    tell('Start NX2Saria again to open the new launcher.')
