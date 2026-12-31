# nfheap

Tools for inspecting the live **Hermes JavaScript heap** of Netflix's native
**NRDP / Gibbon** app on rooted TVs (LG webOS and Android TV), for ad-break
interoperability research on hardware you own.

## Why the heap

On webOS, Netflix is a **native** app (`appinfo.json` `type:native`,
`bin/netflix.bin` is a tiny launcher; the real code is `lib/libgibbon.so`, which
embeds the **Hermes** JS engine, **MSL**, and the Gibbon renderer, alongside
`libnrddpi.so` and `libbridge.so`). It is **not** a web app, so userscript /
WebAppManager injection does not apply.

The pieces people usually look for are dead ends:

| Layer | Why it doesn't help |
|---|---|
| NRDP SDK / `Nrdp2Bridge` / `libbridge` | plumbing (HTTP/WS, disk cache, native↔JS glue) — **no ad logic** |
| shipped `libgibbon.so` on disk | ad-break symbols absent; the ad code is **downloaded** at runtime |
| `milo-disk-cache` on disk | entries are wrapped/encrypted — not plaintext |
| DNS / host blocking | ads are **same-host SSAI** from the content CDN — nothing to block |
| external APIs (SSAP, Luna `getPipelineState`, media controller, DIAL, Firebolt) | none expose live ad/playback metadata |

What **is** reachable: the downloaded **appboot** JS runs as **plaintext in the
Hermes heap**. As root with `ptrace` unrestricted, you can read it straight from
`/proc/<pid>/mem` with the Python 3 already on the TV. The real seam is the
**ad-break hydrator / ad-policy** code, not the reactive model:

- `adBreakHydrator`, `unhydratedAdBreak`, `canHydrate`, **`adBreakHydrationSkipped`** (the app's own skip path)
- `calculateDroppedAds`, **`dropAdBreak` / `dropAds`** (a built-in ad-drop subsystem)
- `getAdBreaks` / `toNormalizedAdBreak` is the **reactive media-events model — a decoy**; forcing it to `[]` does **not** stop a pre-roll.

## Usage (run as root on the TV)

```sh
python3 nfheap.py pid                 # find the running netflix.bin pid
python3 nfheap.py scan                # count ad-break / appboot markers in the heap
python3 nfheap.py extract             # dump readable JS around the ad-break symbols
python3 nfheap.py grep 'dropAdBreak'  # context around any pattern
```

Everything above is **read-only**. `extract`/`grep` print the live minified JS so
you can locate the hydrator and the drop path on your own build (symbol spans are
minified and versioned, so they differ between devices/versions — re-confirm
against your own dump).

The ad-break **instances** only populate during live playback of an **ad-tier**
title; the ad-break **code** is present even in preload.

### Experimental: `patch`

```sh
python3 nfheap.py patch 'OLD' 'NEW' --i-understand
```

Same-length overwrite of the live heap (refuses otherwise). Writing to a running
DRM process can crash playback, and SSAI may be stitched irreversibly (the ad
video can keep playing while only the UI desyncs) — treat this as a probe, not a
product.

## frida on these TVs

LG webOS TV userspace is **armel (soft-float EABI)** — loader `/lib/ld-linux.so.3`,
glibc 2.35. Official frida ships only `armhf`/`arm64`/`musl` servers, which **will
not run** here. This repo's GitHub Actions workflow
(`.github/workflows/frida-armel.yml`) cross-compiles a **soft-float
`frida-server`** from source and publishes it.

**Prebuilt binary:** [`frida-server-armel` (release `frida-armel`)](../../releases/tag/frida-armel)
— frida 17.32.3, soft-float, needs glibc ≤2.34. Verified running on an LG C2
(webOS 22, glibc 2.35): `--version` → `17.32.3`. Usage:

```sh
# on the TV (as root)
chmod +x frida-server-armel
./frida-server-armel -l 0.0.0.0:27042 &
# from a host with matching frida-tools (pip install frida==17.32.3 frida-tools)
frida-ps -H <tv-ip>:27042
```

Build notes (for rebuilding): must run in a **Debian container** with
`crossbuild-essential-armel` (not Ubuntu's cross toolchain — its newer glibc
headers vs an older sysroot cause `__isoc23_*`/`_dl_hwcap` link errors), and the
`arm-linux-gnueabi-*` compilers are wrapped to force **`-marm`** (GLib's embedded
Valgrind client-request magic is ARM-mode and won't assemble under frida's default
`-mthumb`). Use this to hook the hydrator directly when `/proc/mem` isn't ergonomic
enough.

## Scope

Research and interoperability on devices you own. Not affiliated with Netflix or LG.
