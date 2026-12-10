import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT / 'runtime'
MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')


def compiler():
    if os.environ.get('CC'):
        return os.environ['CC']
    if os.name == 'nt' and (MSYS_BIN / 'clang.exe').exists():
        return str(MSYS_BIN / 'clang.exe')
    return shutil.which('clang') or 'clang'

SCHEMA = {
    'schema': 'str', 'version': 'str', 'game_version': 'str',
    'os': {'family': 'family', 'name': ('text', 64), 'wine': 'bool'},
    'cpu': {'name': ('text', 64), 'threads': ('int', 1024)},
    'ram_mb': ('int', 4194304),
    'gpu': {'name': ('text', 64), 'vendor': 'hex', 'device': 'hex', 'driver': ('text', 64), 'vram_mb': ('int', 4194304)},
    'display': {'output': 'token', 'render_scale': 'token', 'fullscreen': 'bool', 'game_aspect': 'token',
                'picture': 'token'},
    'settings': {'preset': 'token', 'upscaler': 'token', 'taa': 'token', 'dlss': 'token', 'framegen': 'token',
                 'fps_limit': ('int', None), 'vk_present': 'token', 'replay_pipe': ('int', 4)},
    'mesh': {'path': 'token', 'reason': 'token'},
    'session': {'duration_s': ('int', 30 * 24 * 3600), 'suspended_s': ('int', 30 * 24 * 3600), 'frames': ('int', None), 'end': 'end'},
    'frametime': {'fps_mean': ('dec', 2000), 'fps_low_1pct': ('dec', 2000), 'worst_ms': ('dec', 600000),
                  'over_25ms': ('int', None), 'over_100ms': ('int', None)},
    'startup': {'shader_prewarm_ms': ('int', None), 'shaders_translated': ('int', None),
                'pipelines_built': ('int', None), 'pipeline_build_ms': ('int', None)},
    'patches': 'names',
    'mods': {'count': ('int', 512), 'code': ('int', 512)},
    'fatal': ('text', 300),
}
NOT_NULL = {'schema', 'version', 'game_version', 'session.end'}
TOKEN = re.compile(r'[A-Za-z0-9_.:x+-]{1,32}')


def check_leaf(path, kind, v, raw):
    if v is None:
        return [] if path not in NOT_NULL else [f'{path} is null']
    kind, cap = kind if isinstance(kind, tuple) else (kind, None)
    if kind == 'str':
        return [] if isinstance(v, str) and v else [f'{path}: {v!r} is not a non-empty string']
    if kind == 'family':
        return [] if v in ('windows', 'linux') else [f'{path}: {v!r}']
    if kind == 'end':
        return [] if v in ('normal', 'fatal', 'device_lost', 'crash') else [f'{path}: {v!r}']
    if kind == 'bool':
        return [] if isinstance(v, bool) else [f'{path}: {v!r} is not a bool']
    if kind == 'hex':
        return [] if isinstance(v, str) and re.fullmatch(r'0x[0-9a-f]{4}', v) else [f'{path}: {v!r}']
    if kind == 'names':
        ok = (isinstance(v, list) and len(v) <= 96 and len(set(v)) == len(v)
              and all(isinstance(n, str) and re.fullmatch(r'[a-z0-9_]{1,32}', n) for n in v))
        return [] if ok else [f'{path}: {v!r} is not a list of patch set names']
    if kind == 'token':
        return [] if isinstance(v, str) and TOKEN.fullmatch(v) else [f'{path}: {v!r} is not a token']
    if kind == 'text':
        bad = []
        if not isinstance(v, str):
            return [f'{path}: {v!r} is not a string']
        if len(v) > cap:
            bad.append(f'{path}: {len(v)} characters, over {cap}')
        if any(ord(c) < 0x20 or 0x7f <= ord(c) < 0xa0 or 0xd800 <= ord(c) < 0xe000 for c in v):
            bad.append(f'{path}: a control character or surrogate in {v!r}')
        if v != v.strip():
            bad.append(f'{path}: spaces at an end of {v!r}')
        return bad
    if kind == 'int':
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            return [f'{path}: {v!r} is not a non-negative int']
        return [f'{path}: {v} over {cap}'] if cap and v > cap else []
    if kind == 'dec':
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            return [f'{path}: {v!r} is not a non-negative number']
        if cap and v > cap:
            return [f'{path}: {v} over {cap}']
        m = re.search(r'"' + re.escape(path.split('.')[-1]) + r'": ([0-9.]+)', raw)
        return [] if m and re.fullmatch(r'\d+(\.\d)?', m.group(1)) else [f'{path}: {m and m.group(1)} has more than 1 decimal']
    return [f'{path}: unknown kind {kind}']


def check_obj(prefix, schema, obj, raw):
    if not isinstance(obj, dict):
        return [f'{prefix or "summary"}: not an object']
    bad = []
    if set(obj) != set(schema):
        bad.append(f'{prefix or "summary"}: keys {sorted(obj)}, want {sorted(schema)}')
    for k, kind in schema.items():
        path = f'{prefix}.{k}' if prefix else k
        if k not in obj:
            continue
        if isinstance(kind, dict):
            bad += check_obj(path, kind, obj[k], raw)
        else:
            bad += check_leaf(path, kind, obj[k], raw)
    return bad


def expect(name, s):
    bad = []
    if name == 'full':
        want = {'version': '0.19.0-rc.2', 'game_version': '1.1.1', 'schema': 'nx2saria.session/1'}
        bad += [f'full: {k} = {s[k]!r}' for k, v in want.items() if s[k] != v]
        if s['frametime'] != {'fps_mean': 59.9, 'fps_low_1pct': 52.1, 'worst_ms': 88.4, 'over_25ms': 14, 'over_100ms': 0}:
            bad.append(f'full: frametime {s["frametime"]}')
        if s['gpu']['vendor'] != '0x10de' or s['gpu']['device'] != '0x2786' or s['settings']['preset'] != 'high':
            bad.append(f'full: gpu {s["gpu"]}, preset {s["settings"]["preset"]!r}')
        if s['display'] != {'output': '2560x1440', 'render_scale': 'game', 'fullscreen': True, 'game_aspect': '16:10',
                            'picture': '2304x1440'}:
            bad.append(f'full: display {s["display"]}')
        if s['session'] != {'duration_s': 1834, 'suspended_s': 7260, 'frames': 109800, 'end': 'normal'}:
            bad.append(f'full: session {s["session"]}')
        if s['settings']['replay_pipe'] != 2 or s['mesh'] != {'path': 'fallback', 'reason': 'radv_rdna2_hang'}:
            bad.append(f'full: replay_pipe {s["settings"]["replay_pipe"]!r}, mesh {s["mesh"]}')
        if s['patches'] != ['fps60', 'wide_hud', 'mod_1a2b3c4d', 'zstd'] or s['mods'] != {'count': 2, 'code': 1}:
            bad.append(f'full: patches {s["patches"]}, mods {s["mods"]}')
    elif name == 'all_null':
        leaves = [v for k, o in s.items() if isinstance(o, dict) for v in o.values()] + [s['ram_mb'], s['patches'], s['fatal']]
        if s['session']['end'] != 'crash' or sum(v is not None for v in leaves) != 1 or not all(v is None for v in s['frametime'].values()):
            bad.append(f'all_null: something besides session.end is set: {s}')
    elif name == 'hostile':
        if s['os']['name'] != 'Ubuntu "24.04" \\ LTS':
            bad.append(f'hostile: os.name {s["os"]["name"]!r}')
        if s['cpu']['name'] != 'Café “CPU”    🎮':
            bad.append(f'hostile: cpu.name {s["cpu"]["name"]!r}')
        if s['gpu']['name'] != 'N' * 64 or s['gpu']['driver'] != 'padded':
            bad.append(f'hostile: gpu {s["gpu"]}')
        if [s['display'][k] for k in ('output', 'render_scale', 'game_aspect')] != ['other'] * 3:
            bad.append(f'hostile: display {s["display"]}')
        if len(s['fatal']) != 300:
            bad.append(f'hostile: fatal is {len(s["fatal"])} characters, want 300')
        if (s['cpu']['threads'], s['ram_mb'], s['gpu']['vram_mb'], s['session']['duration_s'],
                s['session']['suspended_s']) != (1024, 4194304, 4194304, 2592000, 2592000):
            bad.append('hostile: numbers past the limits are not held at them')
        if s['gpu']['vendor'] is not None or s['gpu']['device'] != '0x0001':
            bad.append(f'hostile: vendor {s["gpu"]["vendor"]!r} device {s["gpu"]["device"]!r}')
        if s['frametime']['fps_mean'] != 2000 or s['frametime']['fps_low_1pct'] is not None or s['frametime']['worst_ms'] != 600000:
            bad.append(f'hostile: frametime {s["frametime"]}')
    elif name == 'device_lost':
        if s['session']['end'] != 'device_lost' or not all(v is None for v in s['frametime'].values()) or not s['fatal'].startswith('vk: the GPU'):
            bad.append(f'device_lost: {s["session"]}, {s["frametime"]}, {s["fatal"]!r}')
    return bad


def function(source, signature):
    start = source.index(signature)
    brace = source.index('{', start)
    depth, end = 1, brace + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return re.sub(r'//[^\n]*', '', source[start:end])


def static_checks():
    bad = 0
    gp = function((RT / 'gfx' / 'gfx_present.c').read_text(encoding='utf-8'), 'void rt_exit_steps(unsigned what)')
    a, b = gp.find('prof_write('), gp.find('session_summary_exit(')
    ok = 0 <= a < b
    print(f'static: gfx_present.c rt_exit_steps writes the summary after prof_write: {"ok" if ok else "FAIL"}')
    bad += not ok
    fe = function((RT / 'dispatch.c').read_text(encoding='utf-8'),
                  'static void fatal_end(int code, const char *fmt, va_list ap) {')
    a, b, c = fe.find('va_copy('), fe.find('perf_summary_flush_try('), fe.find('session_summary_fatal(code')
    ok = 0 <= a and 0 <= b < c
    print(f'static: dispatch.c fatal_end copies the va_list and writes the summary after perf_summary_flush_try: '
          f'{"ok" if ok else "FAIL"}')
    bad += not ok
    ch = function((RT / 'main.c').read_text(encoding='utf-8'), 'static void crash_handler(const PlatCrash *x)')
    ok = 'session_summary' not in ch.replace('session_summary_age_line();', '')
    print(f'static: main.c crash_handler writes no summary: {"ok" if ok else "FAIL"}')
    bad += not ok
    for name, body in (('main.c crash_handler', ch), ('dispatch.c fatal_end', fe)):
        ok = body.count('session_summary_age_line();') == 1 and 'local time' not in body
        print(f'static: {name} logs the session\'s age with its time: {"ok" if ok else "FAIL"}')
        bad += not ok
    return bad + header_checks()


def header_checks():
    bad = 0
    ss = (RT / 'session_summary.c').read_text(encoding='utf-8')

    def check(ok, what):
        print(f'static: {what}: {"ok" if ok else "FAIL"}')
        return not ok
    name = re.search(r'#define HEADER_NAME "([^"]+)"', ss)
    sys.path.insert(0, str(ROOT))
    from launcher import telemetry
    bad += check(name and name.group(1) == telemetry.HEADER, 'session_summary.c HEADER_NAME is the launcher\'s HEADER')
    head = function(ss, 'void session_summary_header(const char *at)')
    line = re.search(r'"(telemetry: session header written to logs/)%s', head)
    bad += check(line and (line.group(1) + telemetry.HEADER).encode() == telemetry.HEADER_LINE,
                 'session_summary_header logs the line the launcher looks for')
    bad += check('plat_file_write_atomic(header_path' in head and 'gather(&s, &g, "running", 0)' in head,
                 'session_summary_header writes the file atomically, without the session\'s times')
    start = function(ss, 'void session_summary_start(void)')
    a, b = start.find('plat_file_delete(header_path)'), start.find('session_summary_header("start")')
    bad += check('plat_suspended_ns(' in start and 'st_start(' in start,
                 'session_summary_start reads the sleep clocks and starts the tracker')
    bad += check(0 <= a < b, 'session_summary_start removes the last run\'s header before it writes its own')
    write = function(ss, 'static void write_summary(const char *end, const char *fatal_line)')
    bad += check('header_lock' not in write and 'gather(&s, &g, end, 1)' in write,
                 'write_summary takes no header lock (the fatal end runs it on a failing thread)')
    sites = [('vk/vk_device.c', 'vk_caps_init(&g_vk);', 'session_summary_header("the Vulkan device");'),
             ('boot.c', 'wide_init();', 'session_summary_header("the game\'s start");'),
             ('ui/option_rows.cpp', 'opt_save_now();', 'session_summary_header("settings applied");')]
    calls = 0
    for path in sorted(RT.rglob('*.c*')):
        calls += path.read_text(encoding='utf-8', errors='replace').count('session_summary_header(')
    for path, before, call in sites:
        text = (RT / path).read_text(encoding='utf-8')
        a, b = text.find(before), text.find(call)
        bad += check(0 <= a < b and text.count(call) == 1, f'{path}: {call} once, after {before}')
    bad += check(calls == len(sites) + 2, f'session_summary_header is called at the start and the {len(sites)} '
                 'places above only (none per frame)')
    return bad


def age_lines(work):
    sys.path.insert(0, str(ROOT))
    from launcher import telemetry
    want = [(4012, 0), (4012, None), None, (100, 7), (5, 5), (30 * 24 * 3600, 0)]
    lines = (work / 'age_lines.txt').read_text(encoding='utf-8').splitlines()
    got = []
    for ln in lines:
        m = telemetry.AGE_LINE.match(ln)
        got.append(m and (int(m.group(1)), None if m.group(2) is None else int(m.group(2))))
    ok = got == want
    print(f'age lines: the launcher reads the {len(lines)} lines ss_age_line writes: {"ok" if ok else "FAIL"}')
    if not ok:
        print(f'  {got}')
    return not ok


def main():
    bad = static_checks()
    work = ROOT / 'build' / 'test' / 'session_summary'
    work.mkdir(parents=True, exist_ok=True)
    for f in work.glob('*.json'):
        f.unlink()
    exe = work / ('session_summary_check.exe' if os.name == 'nt' else 'session_summary_check')
    env = dict(os.environ)
    if os.name == 'nt' and MSYS_BIN.exists():
        env['PATH'] = str(MSYS_BIN) + os.pathsep + env.get('PATH', '')
    subprocess.check_call([compiler(), '-O1', '-Wall', '-Wextra', '-Werror', '-I', str(RT),
                           str(ROOT / 'tests' / 'session_summary_check.c'), str(RT / 'session_summary_fmt.c'),
                           '-o', str(exe), '-lm'], env=env)
    bad += subprocess.run([str(exe), str(work)], env=env).returncode != 0
    for name in ('full', 'all_null', 'hostile', 'device_lost'):
        raw = (work / f'{name}.json').read_text(encoding='utf-8')
        try:
            s = json.loads(raw)
        except ValueError as e:
            print(f'{name}: not JSON: {e}: FAIL\n{raw}')
            bad += 1
            continue
        problems = check_obj('', SCHEMA, s, raw) + expect(name, s)
        print(f'{name}: {len(raw.encode())} bytes, {"ok" if not problems else "FAIL"}')
        for p in problems:
            print(f'  {p}')
        bad += bool(problems)
    bad += age_lines(work)
    print(f'session_summary_check: {"FAILED" if bad else "ok"}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
