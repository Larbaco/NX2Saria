# needs: clang
import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')
BENCH_HOST = 'TKHO f64=1 sbuf=0 sg=64,64,32 gather=8 zero_locals bda'
DESCRIPTION = """The mesh fallback's compute modules of the translator's mesh and task programs are the same, bit for bit, as
a reference version of runtime/gfx/mesh_fb.c makes them (default v0.30.0-rc.1): a change to the converter that should
leave the game's own modules alone must not make the driver compile them again.

Reads the translations and their inputs from a shader cache pack (game data: --pack, nothing without it), writes the
pairs under build/test/mesh_fb_identity, builds a small converter twice (the reference's mesh_fb.c from git, and the
working tree's), converts every pair with each and compares the modules. The pack names a translation by
sha256("TKSK", KEY_VERSION, the translator identity mixed with the host options, the input id), so --host gives the host
options the pack was made with (runtime/gfx/gfx_shader.c host_text; the default is a RADV bench's)."""


def tool(name):
    if os.name == 'nt' and (MSYS_BIN / (name + '.exe')).exists():
        return str(MSYS_BIN / (name + '.exe'))
    return shutil.which(name) or name


def pairs(pack, host, out):
    data = pack.read_bytes()
    ident = [ln.strip() for ln in (pack.parent / 'identities.txt').read_text().splitlines()
             if ln.strip() and not ln.startswith('#')]
    count = struct.unpack_from('<I', data, 8)[0]
    spv, ins = {}, []
    for i in range(count):
        name, kind, ln, off = struct.unpack_from('<32sIIQ', data, 16 + 48 * i)
        if kind == 1:
            spv[name] = data[off:off + ln]
        elif kind == 4 and struct.unpack_from('<6I', data, off)[2] in (6, 7):
            ins.append((name, data[off:off + ln]))
    names = []
    for base in ident:
        xid = hashlib.sha256(bytes.fromhex(base) + host.encode()).digest()
        for iid, raw in ins:
            key = hashlib.sha256(b'TKSK' + struct.pack('<I', 5) + xid + iid).digest()
            if key in spv:
                n = iid.hex()[:16]
                (out / (n + '.in')).write_bytes(raw)
                (out / (n + '.spv')).write_bytes(spv[key])
                names.append(n)
        if names:
            break
    (out / 'list.txt').write_text('\n'.join(names) + '\n')
    return names, len(ins)


def build(cc, src_dir, exe):
    subprocess.check_call([cc, '-std=gnu11', '-O1', '-Wall', '-I', str(src_dir),
                           str(ROOT / 'tests' / 'mesh_fb_identity_check.c'), str(src_dir / 'mesh_fb.c'), '-o', str(exe)])


def main():
    ap = argparse.ArgumentParser(description=DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--pack', help='shader-cache.pack (game data, outside the repository)')
    ap.add_argument('--host', default=BENCH_HOST)
    ap.add_argument('--ref', default='v0.30.0-rc.1', help='the git revision whose mesh_fb.c is the reference')
    args = ap.parse_args()
    if not args.pack or not Path(args.pack).is_file():
        print('mesh_fb_identity_check: skipped: no --pack (a shader cache pack is game data)')
        return 0
    work = ROOT / 'build' / 'test' / 'mesh_fb_identity'
    shutil.rmtree(work, ignore_errors=True)
    for d in ('pairs', 'ref', 'out_ref', 'out_now'):
        (work / d).mkdir(parents=True)
    names, total = pairs(Path(args.pack), args.host, work / 'pairs')
    print('mesh_fb_identity_check: %d mesh and task inputs in the pack, %d with their translation' % (total, len(names)))
    if not names:
        print('mesh_fb_identity_check: FAILED: no input matched a translation; give the pack\'s host options with --host')
        return 1
    for f in ('mesh_fb.c', 'mesh_fb.h'):
        (work / 'ref' / f).write_bytes(subprocess.check_output(['git', '-C', str(ROOT), 'show',
                                                                '%s:runtime/gfx/%s' % (args.ref, f)]))
    cc = os.environ.get('CC') or tool('clang')
    ext = '.exe' if os.name == 'nt' else ''
    build(cc, work / 'ref', work / ('conv_ref' + ext))
    build(cc, ROOT / 'runtime' / 'gfx', work / ('conv_now' + ext))
    for exe, out in (('ref', 'out_ref'), ('now', 'out_now')):
        r = subprocess.run([str(work / ('conv_' + exe + ext)), str(work / 'pairs'), str(work / 'pairs' / 'list.txt'),
                            str(work / out)], capture_output=True, text=True)
        print('%s (%s): %s' % (exe, args.ref if exe == 'ref' else 'working tree', r.stdout.strip()))
    same = differ = 0
    for n in names:
        a = (work / 'out_ref' / (n + '.cs.spv')).read_bytes()
        b = (work / 'out_now' / (n + '.cs.spv')).read_bytes()
        if a == b:
            same += 1
        else:
            differ += 1
            if differ <= 5:
                print('  differs: %s (%d and %d bytes)' % (n, len(a), len(b)))
    print('mesh_fb_identity_check: %d of %d modules identical to %s, %d differ: %s'
          % (same, len(names), args.ref, differ, 'FAILED' if differ else 'passed'))
    return 1 if differ else 0


if __name__ == '__main__':
    sys.exit(main())
