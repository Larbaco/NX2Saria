import json
import re
import threading
import time
import urllib.error
import urllib.parse
from collections import namedtuple

from . import net

API = 'https://gamebanana.com/apiv11/'
HOSTS = frozenset(('gamebanana.com', 'files.gamebanana.com', 'images.gamebanana.com'))
GAME_ID = 26242
CACHE_SECONDS = 600
GAP_SECONDS = 1.0
ANSWER_LIMIT = 8 << 20
LIST_LIMIT = 4 << 20

ModFile = namedtuple('ModFile', 'id name size md5 added version description checked url')
ModPage = namedtuple('ModPage', 'id name author version updated page files archived elsewhere rated gone')


class GameBananaError(Exception):
    pass


class ShapeError(GameBananaError):
    pass


def parse_ref(text):
    t = (text or '').strip()
    if re.fullmatch(r'\d{1,9}', t):
        return int(t), None
    m = re.search(r'gamebanana\.com/mmdl/(\d{1,9})\s*,\s*Mod\s*,\s*(\d{1,9})', t, re.I)
    if m:
        return int(m.group(2)), int(m.group(1))
    u = urllib.parse.urlsplit(t if '://' in t else 'https://' + t)
    host = (u.hostname or '').lower()
    if host not in ('gamebanana.com', 'www.gamebanana.com'):
        raise GameBananaError('that is no GameBanana link: paste the address of the mod\'s page '
                              '(gamebanana.com/mods/<number>) or its number')
    path = u.path.rstrip('/')
    m = re.fullmatch(r'/mods/(\d{1,9})', path)
    if m:
        return int(m.group(1)), None
    if re.fullmatch(r'/(dl|mmdl)/\d{1,9}', path):
        raise GameBananaError('that is the link of one file: paste the address of the mod\'s page '
                              '(gamebanana.com/mods/<number>) instead')
    raise GameBananaError('that GameBanana link is not a mod\'s page: paste one of the form gamebanana.com/mods/<number>')


def _field(d, key, kind, where, default=None, required=True):
    v = d.get(key, default) if isinstance(d, dict) else default
    if v is None and not required:
        return default
    if kind is int and isinstance(v, bool):
        v = None
    if not isinstance(v, kind):
        raise ShapeError(f'{where}: {key} is {type(v).__name__}, not {kind.__name__}')
    return v


def _file(f, where, dl):
    fid = _field(f, '_idRow', int, where)
    md5 = _field(f, '_sMd5Checksum', str, where).lower()
    if not re.fullmatch(r'[0-9a-f]{32}', md5):
        raise ShapeError(f'{where}: file {fid} has no MD5')
    checked = (_field(f, '_sAnalysisResult', str, where, '', False), _field(f, '_sAvResult', str, where, '', False))
    return ModFile(fid, _field(f, '_sFile', str, where), _field(f, '_nFilesize', int, where), md5,
                   _field(f, '_tsDateAdded', int, where, 0, False), _field(f, '_sVersion', str, where, '', False),
                   _field(f, '_sDescription', str, where, '', False), checked, dl(fid))


def checked_ok(f):
    return f.checked == ('ok', 'clean')


class Client:
    def __init__(self, version='dev', api=API, hosts=HOSTS, log=None, game=GAME_ID):
        self.version, self.api, self.hosts, self.log, self.game = version, api, hosts, log, game
        self._cache = {}
        self._last = 0.0
        self._lock = threading.Lock()

    def download_url(self, file_id):
        return urllib.parse.urljoin(self.api, f'/dl/{int(file_id)}')

    def _get(self, path, limit=ANSWER_LIMIT):
        hit = self._cache.get(path)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
        with self._lock:
            wait = self._last + GAP_SECONDS - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                data = net.get_bytes(self.api + path, version=self.version, limit=limit, hosts=self.hosts)
            except urllib.error.HTTPError as e:
                if e.code in (404, 410):
                    raise GameBananaError('GameBanana has no such mod: it may be private or removed') from None
                raise GameBananaError(f'GameBanana answered HTTP {e.code}: try again later') from None
            except (net.DownloadError, OSError) as e:
                raise GameBananaError(f'GameBanana could not be reached ({e})') from None
            finally:
                self._last = time.monotonic()
        self._cache[path] = (time.monotonic(), data)
        return data

    def _shape(self, path, e):
        if self.log:
            self.log(f'gamebanana: the answer to {path} is not in the form the launcher knows ({e}): the site may '
                     'have changed')
        return GameBananaError('GameBanana answered in a form the launcher does not know: the site may have changed, '
                               'and a launcher update may be needed')

    def mod(self, mod_id):
        path = f'Mod/{int(mod_id)}/ProfilePage'
        raw = self._get(path)
        try:
            d = json.loads(raw.decode('utf-8'))
            if isinstance(d, dict) and d.get('_sErrorCode'):
                raise GameBananaError(f'GameBanana refused the request ({d.get("_sErrorCode")})')
            if _field(d, '_idRow', int, path) != int(mod_id):
                raise ShapeError(f'{path}: another mod ({d["_idRow"]})')
            name = _field(d, '_sName', str, path).strip()
            game = _field(d, '_aGame', dict, path)
            if _field(game, '_idRow', int, path) != self.game:
                raise GameBananaError(f'{name} is a mod for {_field(game, "_sName", str, path, "another game", False)}, '
                                      'not for this game')
            files = [_file(f, path, self.download_url) for f in _field(d, '_aFiles', list, path, [], False)]
            archived = [_file(f, path, self.download_url) for f in _field(d, '_aArchivedFiles', list, path, [], False)]
            author = _field(_field(d, '_aSubmitter', dict, path, {}, False), '_sName', str, path, '', False)
            return ModPage(int(mod_id), name, author, _field(d, '_sVersion', str, path, '', False),
                           _field(d, '_tsDateUpdated', int, path, 0, False),
                           _field(d, '_sProfileUrl', str, path, f'https://gamebanana.com/mods/{int(mod_id)}', False),
                           files, archived, bool(d.get('_aAlternateFileSources')), bool(d.get('_aContentRatings')),
                           bool(d.get('_bIsTrashed') or d.get('_bIsWithheld') or d.get('_bIsPrivate')))
        except ShapeError as e:
            raise self._shape(path, e) from None
        except (ValueError, KeyError, AttributeError) as e:
            raise self._shape(path, e) from None

    def file_list(self, file_id):
        path = f'File/{int(file_id)}/RawFileList'
        raw = self._get(path, LIST_LIMIT)
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError as e:
            raise self._shape(path, e) from None
        if text.lstrip().startswith(('{', '[', '<')):
            raise self._shape(path, 'not a list of names')
        return [ln.strip() for ln in text.splitlines() if ln.strip()]
