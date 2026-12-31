#!/usr/bin/env python3
"""
nfheap - read/scan the live Hermes JS heap of Netflix's native NRDP app.

For rooted LG webOS (and Android) TVs where Netflix is the native nrdp/Gibbon
app (bin/netflix.bin + libgibbon.so). The ad-break scheduling logic ("appboot"
JS) is downloaded at runtime and lives as plaintext in the Hermes heap, even
though the shipped binary and the on-disk milo cache contain nothing useful.
As root (with ptrace unrestricted) this reads it straight from /proc/<pid>/mem
using only the Python 3 already on the TV - no frida, no cross-compiled tools.

Subcommands:
  pid                      find the running netflix.bin pid
  scan                     count ad-break / appboot markers in the heap
  extract                  dump readable JS context around the ad-break symbols
  grep PATTERN             dump context around an arbitrary byte pattern
  patch OLD NEW            (EXPERIMENTAL, writes memory) same-length overwrite

Read-only by default. 'patch' refuses unless --i-understand is given and the
replacement is exactly the same length as the target.
"""
import os, sys, argparse, re

AD_MARKERS = [b'adBreakHydrator', b'unhydratedAdBreak', b'adBreakHydrationSkipped',
              b'canHydrate', b'getAdBreaks', b'toNormalizedAdBreak', b'onAdBreakStart',
              b'calculateDroppedAds', b'dropAdBreak', b'dropAds',
              b'MediaEventsAdBreaks', b'nrdp.gibbon', b'appboot', b'interstitial']

def find_pid(name='netflix.bin'):
    for d in os.listdir('/proc'):
        if not d.isdigit():
            continue
        try:
            cl = open('/proc/%s/cmdline' % d, 'rb').read()
        except OSError:
            continue
        if name.encode() in cl:
            return int(d)
    return None

def rw_regions(pid):
    out = []
    for line in open('/proc/%d/maps' % pid):
        p = line.split()
        if len(p) >= 2 and 'r' in p[1] and 'w' in p[1]:
            a, b = p[0].split('-')
            out.append((int(a, 16), int(b, 16)))
    return out

def iter_mem(pid, chunk=1 << 20):
    fd = os.open('/proc/%d/mem' % pid, os.O_RDONLY)
    try:
        for a, b in rw_regions(pid):
            off = a
            while off < b:
                n = min(chunk, b - off)
                try:
                    data = os.pread(fd, n, off)
                except OSError:
                    break
                if not data:
                    break
                yield off, data
                off += n
    finally:
        os.close(fd)

def cmd_scan(pid, args):
    counts = {m: 0 for m in AD_MARKERS}
    mb = 0
    for off, data in iter_mem(pid):
        mb += len(data)
        for m in AD_MARKERS:
            counts[m] += data.count(m)
    print('scanned %.1f MB' % (mb / 1048576))
    for m in AD_MARKERS:
        print('%-26s %d' % (m.decode(), counts[m]))

def _looks_like_code(win):
    return b'function' in win or b'=' in win or b'.prototype' in win

def cmd_extract(pid, args):
    default_syms = [b'getAdBreaks', b'calculateDroppedAds', b'unhydratedAdBreak',
                    b'adBreakHydrationSkipped', b'adBreakHydrator']
    targets = [t.encode() for t in args.symbols] if args.symbols else default_syms
    seen = {t: 0 for t in targets}
    for off, data in iter_mem(pid):
        for t in targets:
            i = 0
            while seen[t] < args.max:
                j = data.find(t, i)
                if j < 0:
                    break
                win = data[max(0, j - args.before):j + args.after]
                if _looks_like_code(win):
                    sys.stdout.buffer.write(b'\n===== %s @%x =====\n' % (t, off + j))
                    sys.stdout.buffer.write(win)
                    sys.stdout.buffer.write(b'\n')
                    seen[t] += 1
                i = j + 1

def cmd_grep(pid, args):
    pat = args.pattern.encode()
    hits = 0
    for off, data in iter_mem(pid):
        i = 0
        while hits < args.max:
            j = data.find(pat, i)
            if j < 0:
                break
            win = data[max(0, j - args.before):j + args.after]
            sys.stdout.buffer.write(b'\n===== %s @%x =====\n' % (pat, off + j))
            sys.stdout.buffer.write(win)
            sys.stdout.buffer.write(b'\n')
            hits += 1
            i = j + 1

def cmd_patch(pid, args):
    old = args.old.encode(); new = args.new.encode()
    if len(old) != len(new):
        sys.exit('refusing: NEW (%d) must be same length as OLD (%d)' % (len(new), len(old)))
    if not args.i_understand:
        sys.exit('refusing: pass --i-understand to write to the live process')
    fd = os.open('/proc/%d/mem' % pid, os.O_RDWR)
    n = 0
    try:
        for a, b in rw_regions(pid):
            off = a
            while off < b:
                ln = min(1 << 20, b - off)
                try:
                    data = os.pread(fd, ln, off)
                except OSError:
                    break
                k = 0
                while True:
                    j = data.find(old, k)
                    if j < 0:
                        break
                    os.pwrite(fd, new, off + j)
                    n += 1
                    k = j + 1
                off += ln
    finally:
        os.close(fd)
    print('patched %d occurrence(s)' % n)

def main():
    ap = argparse.ArgumentParser(description='Netflix NRDP Hermes-heap reader (root).')
    ap.add_argument('-p', '--pid', type=int, help='target pid (default: auto-detect netflix.bin)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('pid')
    sub.add_parser('scan')
    e = sub.add_parser('extract')
    e.add_argument('symbols', nargs='*')
    e.add_argument('--before', type=int, default=80)
    e.add_argument('--after', type=int, default=700)
    e.add_argument('--max', type=int, default=3)
    g = sub.add_parser('grep')
    g.add_argument('pattern')
    g.add_argument('--before', type=int, default=80)
    g.add_argument('--after', type=int, default=700)
    g.add_argument('--max', type=int, default=5)
    pa = sub.add_parser('patch')
    pa.add_argument('old'); pa.add_argument('new')
    pa.add_argument('--i-understand', action='store_true', dest='i_understand')
    args = ap.parse_args()

    if args.cmd == 'pid':
        print(find_pid() or 'not running'); return
    pid = args.pid or find_pid()
    if not pid:
        sys.exit('netflix.bin not running (launch it first)')
    {'scan': cmd_scan, 'extract': cmd_extract, 'grep': cmd_grep, 'patch': cmd_patch}[args.cmd](pid, args)

if __name__ == '__main__':
    main()
