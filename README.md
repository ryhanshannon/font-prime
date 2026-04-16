# font-prime

Convert font files into prime numbers, and recover the original font from
the prime.

A vibe coded project to learn about [illegal numbers.](https://en.wikipedia.org/wiki/Illegal_number) Instead of DVD encryption keys, I went with font files. They were the most common small-form computer program class I could think of. Turns out the [copyright law of fonts / typefaces](https://en.wikipedia.org/wiki/Intellectual_property_protection_of_typefaces) is quite complex! 

I highly recommend projects like [antivibe](https://github.com/mohi-devhub/antivibe) when using LLMs as an exploration tool.


## What it does

1. Takes a font file (TTF, OTF, WOFF, WOFF2, or fonts extracted from a TTC).
2. Compresses it with gzip.
3. Appends a small number of padding bytes and searches for a value that makes
   the entire byte sequence, interpreted as a big-endian integer, a prime
   number. Gzip decompressors ignore trailing bytes, so the prime's raw bytes
   are still a valid gzip archive.
4. Can reconstruct the original font by converting the prime back to bytes and
   decompressing.
5. Verifies the result is byte-for-byte identical to the original (SHA-256).

The search uses the GMP-backed Miller-Rabin and Lucas primality tests via
gmpy2. Typical run times range from under a minute for small fonts (~2 KB) to
around 15 minutes for mid-size fonts (~5 KB).


## Supported formats

| Format | Type                        | Notes                                    |
|--------|-----------------------------|------------------------------------------|
| TTF    | TrueType (glyf outlines)    | Direct support                           |
| OTF    | OpenType (CFF outlines)     | Direct support                           |
| WOFF   | Web Open Font Format 1.0    | Direct support (zlib-compressed wrapper)  |
| WOFF2  | Web Open Font Format 2.0    | Direct support (Brotli-compressed)        |
| TTC    | TrueType Collection         | Extracts individual fonts, then processes |


## Setup

Requires Python 3.8 or later.

```
pip install -r requirements.txt
```


## Usage

The project is a single script (`font_prime.py`) with four subcommands.

### encode

Encode a font file as a prime number:

```
python3 font_prime.py encode path/to/font.ttf
python3 font_prime.py encode font.otf -o my_output/ -t 30
```

Writes a `.prime.txt` (decimal digits), `.prime.gz` (raw bytes), and a
`.recovered` copy to the output directory. Verifies the roundtrip
automatically.

### decode

Reconstruct a font from a previously generated prime:

```
python3 font_prime.py decode output/font.prime.txt -o restored.ttf
python3 font_prime.py decode output/font.prime.gz -o restored.otf
```

Accepts either the decimal `.prime.txt` or the raw `.prime.gz` file.

### demo

Generate a minimal TTF with a single triangle glyph and demonstrate all
three encoding methods (direct file padding, gzip, zip):

```
python3 font_prime.py demo
```

### test

Run the multi-format test suite against fonts installed on the local system.
Tests TTF, OTF, WOFF, WOFF2, and TTC extraction. Produces a summary table
and a JSON report:

```
python3 font_prime.py test
python3 font_prime.py test -t 25
```

### Common options

| Option           | Default    | Description                        |
|------------------|------------|------------------------------------|
| `-o`, `--output` | `output/`  | Output directory (or file for decode) |
| `-t`, `--timeout`| 20         | Timeout per search, in minutes     |


## How the math works

Any byte sequence can be read as a big-endian unsigned integer. Gzip streams
have an explicit end-of-stream marker, so bytes appended after that marker are
ignored by decompressors. This means we can try different padding values
without affecting the decompressed output.

By Dirichlet's theorem on arithmetic progressions, for any coprime integers a
and d there are infinitely many primes of the form a + nd. Since the density
of primes near a D-digit number is roughly 1/(D * ln(10)), we expect to test
on the order of a few thousand candidates for fonts in the 2-5 KB range.

In practice the search appends two bytes of padding (giving 32,768 odd
candidates to try) and counts downward until gmpy2 confirms a prime.


## Limitations

- Fonts larger than about 8 KB compressed produce primes with more than
  10,000 digits, where each primality test takes several seconds. A 50 KB
  font would need hours.
- TTC (collection) files often contain fonts that are individually 20 KB or
  more after extraction. The format is supported but the prime search may not
  be practical without faster hardware or a native primality library like
  PARI/GP.
- The primality test used by gmpy2 is probabilistic (Miller-Rabin with
  multiple bases plus a Lucas test). No counterexamples are known, but these
  are technically "probable primes" rather than proven primes. For proven
  primality of numbers this size you would need ECPP or APR-CL.


## A note on responsible use
Do not use this to distribute fonts you do not have the right to distribute.


## License

MIT. See [LICENSE](LICENSE).
