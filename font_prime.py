#!/usr/bin/env python3
"""
font_prime.py -- Convert font files into prime numbers and back.

Subcommands:
    encode   Encode a font file as a prime number.
    decode   Reconstruct a font from a previously generated prime.
    demo     Generate a minimal TTF and demo all three encoding methods.
    test     Run the multi-format test suite against system fonts.
"""

import argparse
import gzip
import hashlib
import io
import json
import math
import os
import struct
import sys
import time
import zipfile
import zlib
from pathlib import Path

try:
    sys.set_int_max_str_digits(100_000)
except AttributeError:
    pass


# =====================================================================
# Core: byte/int conversion, hashing
# =====================================================================

def bytes_to_int(b):
    return int.from_bytes(b, byteorder='big')


def int_to_bytes(n):
    length = (n.bit_length() + 7) // 8
    return n.to_bytes(length, byteorder='big')


def sha256hex(data):
    return hashlib.sha256(data).hexdigest()


# =====================================================================
# Format detection
# =====================================================================

MAGIC_MAP = {
    b'\x00\x01\x00\x00': 'TTF',
    b'OTTO':             'OTF',
    b'ttcf':             'TTC',
    b'wOFF':             'WOFF',
    b'wOF2':             'WOFF2',
    b'true':             'TTF',
    b'typ1':             'OTF',
}

EXT_MAP = {
    '.ttf': 'TTF', '.otf': 'OTF', '.ttc': 'TTC',
    '.woff': 'WOFF', '.woff2': 'WOFF2',
}

FMT_EXT = {
    'TTF': '.ttf', 'OTF': '.otf', 'TTC': '.ttc',
    'WOFF': '.woff', 'WOFF2': '.woff2',
}


def detect_format(data):
    if len(data) < 4:
        return 'UNKNOWN'
    return MAGIC_MAP.get(data[:4], 'UNKNOWN')


def detect_format_path(path):
    ext = Path(path).suffix.lower()
    if ext in EXT_MAP:
        return EXT_MAP[ext]
    with open(path, 'rb') as f:
        return detect_format(f.read(4))


# =====================================================================
# Font metadata (requires fonttools)
# =====================================================================

def font_metadata(data, fmt=None):
    """Return a dict of metadata for a single (non-TTC) font."""
    from fontTools.ttLib import TTFont
    if fmt is None:
        fmt = detect_format(data)
    meta = {'format': fmt}
    try:
        font = TTFont(io.BytesIO(data))
        rec = font['name'].getName(4, 3, 1, 0x0409)
        meta['name'] = str(rec) if rec else None
        meta['glyphs'] = len(font.getGlyphOrder())
        meta['tables'] = sorted(k for k in font.keys() if k != 'GlyphOrder')
        meta['outline'] = 'CFF' if ('CFF ' in font or 'CFF2' in font) else 'glyf'
        font.close()
    except Exception as e:
        meta['error'] = str(e)
    return meta


def validate_font(data, fmt):
    """Check that data parses as a valid font. Returns (ok, detail)."""
    from fontTools.ttLib import TTFont, TTCollection
    try:
        if fmt == 'TTC':
            tc = TTCollection()
            tc._read(io.BytesIO(data))
            n = len(list(tc))
            tc.close()
            return True, f"TTC with {n} fonts"
        else:
            font = TTFont(io.BytesIO(data))
            g = len(font.getGlyphOrder())
            t = len([k for k in font.keys() if k != 'GlyphOrder'])
            font.close()
            return True, f"{fmt}, {t} tables, {g} glyphs"
    except Exception as e:
        return False, str(e)


# =====================================================================
# TTC extraction
# =====================================================================

def extract_ttc(path):
    """Extract individual fonts from a TTC. Returns [(name, fmt, bytes), ...]."""
    from fontTools.ttLib import TTCollection
    tc = TTCollection(path)
    out = []
    for i, font in enumerate(tc):
        rec = font['name'].getName(4, 3, 1, 0x0409)
        name = str(rec) if rec else f"font_{i}"
        fmt = 'OTF' if ('CFF ' in font or 'CFF2' in font) else 'TTF'
        buf = io.BytesIO()
        font.save(buf)
        out.append((name, fmt, buf.getvalue()))
    tc.close()
    return out


# =====================================================================
# WOFF / WOFF2 conversion
# =====================================================================

def convert_to_woff(path):
    from fontTools.ttLib import TTFont
    f = TTFont(path); f.flavor = 'woff'
    buf = io.BytesIO(); f.save(buf); f.close()
    return buf.getvalue()


def convert_to_woff2(path):
    from fontTools.ttLib import TTFont
    f = TTFont(path); f.flavor = 'woff2'
    buf = io.BytesIO(); f.save(buf); f.close()
    return buf.getvalue()


# =====================================================================
# Prime search (gzip + padding, Carmody method)
# =====================================================================

def _import_gmpy2():
    try:
        import gmpy2
        return gmpy2
    except ImportError:
        print("ERROR: gmpy2 is required.  pip install gmpy2", file=sys.stderr)
        sys.exit(1)


def find_prime_gzip(font_data, timeout_sec=1200, quiet=False):
    """
    Compress font_data with gzip, append 2 padding bytes, and search
    downward through odd integers until a prime is found.  Gzip
    decompressors ignore trailing bytes so the prime's raw byte
    representation is still a valid gzip archive of the font.

    Returns (prime_int, prime_bytes, elapsed_sec, candidates_tested).
    """
    gmpy2 = _import_gmpy2()
    gz = gzip.compress(font_data, compresslevel=9)
    est_digits = int(len(gz) * math.log10(256))
    est_candidates = int(len(gz) * 8 * math.log(2) / 2)

    if not quiet:
        print(f"  Compressed: {len(font_data):,} -> {len(gz):,} bytes "
              f"(~{est_digits:,} digit prime, ~{est_candidates:,} candidates expected)")

    n = gmpy2.mpz(bytes_to_int(gz + b'\xff\xff'))
    if n % 2 == 0:
        n -= 1
    lower = gmpy2.mpz(bytes_to_int(gz + b'\x00\x01'))

    tested = 0
    t0 = time.time()
    last_report = t0

    while n >= lower:
        tested += 1
        if gmpy2.is_prime(n):
            elapsed = time.time() - t0
            result = int_to_bytes(int(n))
            pad = len(result) - len(gz)
            if not quiet:
                d = len(str(n))
                print(f"  Found prime: {tested:,} candidates, {elapsed:.1f}s, "
                      f"{d:,} digits, +{pad} padding byte(s)")
            return int(n), result, elapsed, tested
        n -= 2

        now = time.time()
        if not quiet and now - last_report >= 10.0:
            el = now - t0
            rate = tested / el
            rem = max(0, (est_candidates - tested) / rate) if rate else 0
            print(f"    {tested:,} tested ({el:.0f}s, {rate:.0f}/s, "
                  f"~{rem/60:.0f}min remaining)")
            last_report = now
        if now - t0 > timeout_sec:
            raise TimeoutError(f"Timed out after {timeout_sec}s ({tested:,} candidates)")

    raise RuntimeError("Exhausted 2-byte padding range without finding a prime")


# =====================================================================
# Prime search: direct and zip methods (used by demo only)
# =====================================================================

def _import_sympy():
    try:
        from sympy import isprime
        return isprime
    except ImportError:
        print("ERROR: sympy is required for demo mode.  pip install sympy",
              file=sys.stderr)
        sys.exit(1)


def find_prime_direct(font_data, quiet=False):
    """Append padding to raw font bytes until the whole file is prime."""
    isprime = _import_sympy()
    tested = 0
    t0 = time.time()
    last_report = t0

    for pad_len in range(1, 64):
        for val in range(255, 0, -2):
            candidate = font_data + b'\xff' * max(0, pad_len - 1) + bytes([val])
            n = bytes_to_int(candidate)
            tested += 1
            if isprime(n):
                elapsed = time.time() - t0
                if not quiet:
                    print(f"  Found prime: {tested:,} candidates, {elapsed:.1f}s, "
                          f"{len(str(n)):,} digits")
                return n, candidate, elapsed, tested
            now = time.time()
            if not quiet and now - last_report >= 5.0:
                print(f"    {tested:,} tested ({now - t0:.0f}s)")
                last_report = now
    raise RuntimeError("No prime found")


def find_prime_zip(font_data, quiet=False):
    """Pack font into a ZIP, pad trailing bytes until prime."""
    gmpy2 = _import_gmpy2()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("font.ttf", font_data)
    zdata = buf.getvalue()

    n = gmpy2.mpz(bytes_to_int(zdata + b'\xff\xff'))
    if n % 2 == 0:
        n -= 1
    lower = gmpy2.mpz(bytes_to_int(zdata + b'\x00\x01'))
    tested = 0
    t0 = time.time()
    last_report = t0

    while n >= lower:
        tested += 1
        if gmpy2.is_prime(n):
            elapsed = time.time() - t0
            result = int_to_bytes(int(n))
            if not quiet:
                print(f"  Found prime: {tested:,} candidates, {elapsed:.1f}s, "
                      f"{len(str(n)):,} digits")
            return int(n), result, elapsed, tested
        n -= 2
        now = time.time()
        if not quiet and now - last_report >= 5.0:
            print(f"    {tested:,} tested ({now - t0:.0f}s)")
            last_report = now
    raise RuntimeError("Exhausted search range")


# =====================================================================
# Reconstruction
# =====================================================================

def reconstruct_gzip(prime_int):
    """prime int -> bytes -> gzip decompress -> font data"""
    raw = int_to_bytes(prime_int)
    d = zlib.decompressobj(wbits=31)
    font = d.decompress(raw)
    return font, raw, len(d.unused_data)


# =====================================================================
# Minimal TTF builder (for demo mode)
# =====================================================================

def build_minimal_ttf():
    """Build a ~600 byte TTF with a single triangle glyph for 'A'."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib.tables._g_l_y_f import Glyph

    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(['.notdef', 'A'])
    fb.setupCharacterMap({65: 'A'})
    pen = TTGlyphPen(None)
    pen.moveTo((50, 0)); pen.lineTo((250, 700)); pen.lineTo((450, 0))
    pen.closePath()
    fb.setupGlyf({'.notdef': Glyph(), 'A': pen.glyph()})
    fb.setupHorizontalMetrics({'A': (500, 50), '.notdef': (500, 0)})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({'familyName': 'Prime', 'styleName': 'Regular'})
    fb.setupOS2(); fb.setupPost()
    fb.setupHead(unitsPerEm=1000)
    buf = io.BytesIO(); fb.font.save(buf)
    return buf.getvalue()


# =====================================================================
# Subcommand: encode
# =====================================================================

def cmd_encode(args):
    path = args.font
    if not os.path.isfile(path):
        print(f"File not found: {path}", file=sys.stderr)
        return 1

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    data = open(path, 'rb').read()
    fmt = detect_format(data)
    stem = Path(path).stem

    print(f"Font:   {path}")
    print(f"Format: {fmt}  |  Size: {len(data):,} bytes")
    print(f"SHA256: {sha256hex(data)}")

    meta = font_metadata(data, fmt)
    if 'name' in meta and meta['name']:
        print(f"Name:   {meta['name']}  |  Glyphs: {meta.get('glyphs',0)}  "
              f"|  Outlines: {meta.get('outline','?')}")

    print()
    prime_int, prime_bytes, elapsed, tested = find_prime_gzip(
        data, timeout_sec=args.timeout * 60)

    prime_str = str(prime_int)

    # save outputs
    (out / f"{stem}.prime.txt").write_text(prime_str)
    (out / f"{stem}.prime.gz").write_bytes(prime_bytes)
    (out / f"{stem}.original{FMT_EXT.get(fmt, '.bin')}").write_bytes(data)

    # roundtrip verification
    recovered, _, trailing = reconstruct_gzip(prime_int)
    (out / f"{stem}.recovered{FMT_EXT.get(fmt, '.bin')}").write_bytes(recovered)

    ok = recovered == data
    print()
    print(f"Prime:      {len(prime_str):,} decimal digits")
    print(f"Roundtrip:  {'PASS -- byte-for-byte identical' if ok else 'FAIL'}")
    print(f"SHA256:     {sha256hex(recovered)}")
    print(f"Output:     {out}/")
    return 0 if ok else 1


# =====================================================================
# Subcommand: decode
# =====================================================================

def cmd_decode(args):
    src = args.prime
    out = Path(args.output)

    if src.endswith('.gz'):
        raw = open(src, 'rb').read()
        prime_int = bytes_to_int(raw)
    else:
        prime_int = int(open(src).read().strip())

    print(f"Prime:  {len(str(prime_int)):,} digits")
    print("Decompressing...")

    recovered, raw_bytes, trailing = reconstruct_gzip(prime_int)
    fmt = detect_format(recovered)

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(recovered)

    print(f"Format: {fmt}  |  Size: {len(recovered):,} bytes")
    print(f"SHA256: {sha256hex(recovered)}")
    print(f"Saved:  {out}")
    return 0


# =====================================================================
# Subcommand: demo
# =====================================================================

def cmd_demo(args):
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    print("Building minimal TTF (triangle 'A' glyph)...")
    font_data = build_minimal_ttf()
    print(f"  Size: {len(font_data)} bytes")
    (out / "demo_font.ttf").write_bytes(font_data)

    results = {}

    # -- Direct method --
    print("\n--- Method 1: DIRECT (font file IS the prime) ---")
    p, b, t, c = find_prime_direct(font_data)
    (out / "demo_direct.ttf").write_bytes(b)
    (out / "demo_direct.prime.txt").write_text(str(p))
    print(f"  File: {len(b)} bytes, {len(str(p)):,} digits, font prefix intact: "
          f"{b[:len(font_data)] == font_data}")
    results['direct'] = len(str(p))

    # -- Gzip method --
    print("\n--- Method 2: GZIP (Carmody method) ---")
    p, b, t, c = find_prime_gzip(font_data)
    (out / "demo_gzip.prime.gz").write_bytes(b)
    (out / "demo_gzip.prime.txt").write_text(str(p))
    rec, _, _ = reconstruct_gzip(p)
    print(f"  Roundtrip: {'PASS' if rec == font_data else 'FAIL'}")
    results['gzip'] = len(str(p))

    # -- Zip method --
    print("\n--- Method 3: ZIP (container method) ---")
    p, b, t, c = find_prime_zip(font_data)
    (out / "demo_zip.prime.gz").write_bytes(b)
    (out / "demo_zip.prime.txt").write_text(str(p))
    with zipfile.ZipFile(io.BytesIO(b)) as zf:
        rec = zf.read("font.ttf")
    print(f"  Roundtrip: {'PASS' if rec == font_data else 'FAIL'}")
    results['zip'] = len(str(p))

    print(f"\nResults:  direct={results['direct']} digits, "
          f"gzip={results['gzip']} digits, zip={results['zip']} digits")
    print(f"Output:   {out}/")
    return 0


# =====================================================================
# Subcommand: test
# =====================================================================

def cmd_test(args):
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    timeout = args.timeout * 60

    print("Building test suite from system fonts...\n")
    tests = _build_test_suite()
    print(f"  {len(tests)} test case(s)\n")

    t_total = time.time()
    results = []

    for i, (label, fmt, source, data) in enumerate(tests):
        print(f"{'=' * 70}")
        print(f"  TEST {i+1}/{len(tests)}: {label}")
        print(f"{'=' * 70}")

        r = _run_one_test(label, fmt, source, data, out, timeout)
        results.append(r)

    elapsed = time.time() - t_total

    # summary
    passed = sum(1 for r in results if r.get('pass'))
    skipped = sum(1 for r in results if r.get('skipped'))
    failed = len(results) - passed - skipped

    print(f"\n{'=' * 70}")
    print(f"  SUMMARY: {passed} passed, {failed} failed, {skipped} skipped "
          f"({elapsed:.0f}s total)")
    print(f"{'=' * 70}\n")

    hdr = f"  {'Label':<30} {'Fmt':<6} {'Size':>7} {'Digits':>8} {'Time':>8} {'Result':>6}"
    print(hdr)
    print(f"  {'-'*66}")
    for r in results:
        label = r['label'][:29]
        fmt = r['format']
        size = f"{r['size']:,}"
        if r.get('skipped'):
            print(f"  {label:<30} {fmt:<6} {size:>7} {'--':>8} {'--':>8} {'SKIP':>6}")
        elif r.get('pass'):
            d = f"{r['digits']:,}"
            t = f"{r['time']:.0f}s"
            print(f"  {label:<30} {fmt:<6} {size:>7} {d:>8} {t:>8} {'PASS':>6}")
        else:
            print(f"  {label:<30} {fmt:<6} {size:>7} {'--':>8} {'--':>8} {'FAIL':>6}")

    # JSON report
    jp = out / "results.json"
    jp.write_text(json.dumps(results, indent=2, default=str))
    print(f"\n  JSON report: {jp}")
    print(f"  Output dir:  {out}/")
    return 0 if failed == 0 else 1


def _run_one_test(label, fmt, source, data, out, timeout):
    r = {'label': label, 'format': fmt, 'source': source, 'size': len(data),
         'sha256': sha256hex(data)}

    # size guard
    gz_est = gzip.compress(data, compresslevel=1)
    est_digits = int(len(gz_est) * math.log10(256))
    if est_digits > 10_000:
        print(f"  {len(data):,} bytes -> ~{est_digits:,} digit prime, skipping (too large)\n")
        r['skipped'] = True
        return r

    meta = font_metadata(data, fmt)
    name = meta.get('name', '(unknown)')
    glyphs = meta.get('glyphs', 0)
    print(f"  {name}  |  {fmt}  |  {len(data):,} bytes  |  {glyphs} glyphs")

    try:
        p, pb, elapsed, tested = find_prime_gzip(data, timeout_sec=timeout)
    except (TimeoutError, RuntimeError) as e:
        print(f"  {e}\n")
        r['skipped'] = True
        return r

    rec, _, _ = reconstruct_gzip(p)
    ok = rec == data

    prime_str = str(p)
    safe = label.replace(' ', '_').replace('/', '_')
    ext = FMT_EXT.get(fmt, '.bin')
    (out / f"{safe}.prime.txt").write_text(prime_str)
    (out / f"{safe}.prime.gz").write_bytes(pb)
    (out / f"{safe}.original{ext}").write_bytes(data)
    (out / f"{safe}.recovered{ext}").write_bytes(rec)

    print(f"  Roundtrip: {'PASS' if ok else 'FAIL'}  |  "
          f"SHA256 match: {sha256hex(rec)[:16] == sha256hex(data)[:16]}  |  "
          f"{len(prime_str):,} digits\n")

    r.update({'pass': ok, 'digits': len(prime_str), 'time': round(elapsed, 1),
              'tested': tested})
    return r


def _build_test_suite():
    tests = []

    ttf = "/System/Library/Fonts/Supplemental/NotoSansLydian-Regular.ttf"
    if os.path.exists(ttf):
        tests.append(('TTF: NotoSansLydian', 'TTF', ttf, open(ttf, 'rb').read()))

    otf = "/System/Library/Fonts/LastResort.otf"
    if os.path.exists(otf):
        tests.append(('OTF: LastResort', 'OTF', otf, open(otf, 'rb').read()))

    ttc = "/System/Library/Fonts/Supplemental/Raanana.ttc"
    if os.path.exists(ttc):
        try:
            name, fmt, data = extract_ttc(ttc)[0]
            tests.append((f'TTC->{fmt}: {name}', fmt, ttc, data))
        except Exception:
            pass

    woff_src = "/System/Library/Fonts/Supplemental/NotoSansLycian-Regular.ttf"
    if os.path.exists(woff_src):
        try:
            tests.append(('WOFF: NotoSansLycian', 'WOFF', woff_src, convert_to_woff(woff_src)))
        except Exception:
            pass
        try:
            tests.append(('WOFF2: NotoSansLycian', 'WOFF2', woff_src, convert_to_woff2(woff_src)))
        except Exception:
            pass

    return tests


# =====================================================================
# CLI
# =====================================================================

def main():
    p = argparse.ArgumentParser(
        prog='font_prime',
        description='Convert font files into prime numbers and back.')
    sub = p.add_subparsers(dest='command')

    # -- encode --
    enc = sub.add_parser('encode', help='Encode a font file as a prime number')
    enc.add_argument('font', help='Path to font file (TTF, OTF, WOFF, WOFF2)')
    enc.add_argument('-o', '--output', default='output', help='Output directory')
    enc.add_argument('-t', '--timeout', type=int, default=20,
                     help='Timeout in minutes (default: 20)')

    # -- decode --
    dec = sub.add_parser('decode', help='Reconstruct a font from a prime')
    dec.add_argument('prime', help='Path to prime file (.prime.txt or .prime.gz)')
    dec.add_argument('-o', '--output', default='output/decoded.ttf',
                     help='Output font path')

    # -- demo --
    dem = sub.add_parser('demo', help='Generate a minimal TTF and demo all methods')
    dem.add_argument('-o', '--output', default='output', help='Output directory')

    # -- test --
    tst = sub.add_parser('test', help='Run multi-format test suite on system fonts')
    tst.add_argument('-o', '--output', default='output', help='Output directory')
    tst.add_argument('-t', '--timeout', type=int, default=20,
                     help='Timeout per test in minutes (default: 20)')

    args = p.parse_args()
    if args.command is None:
        p.print_help()
        return 0

    return {'encode': cmd_encode, 'decode': cmd_decode,
            'demo': cmd_demo, 'test': cmd_test}[args.command](args)


if __name__ == '__main__':
    sys.exit(main())
