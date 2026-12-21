# QR capacity and safety reference

## Byte-mode capacity (maximum bytes per QR, ISO/IEC 18004)

| Version | Modules | L (~7% recovery) | M (~15%) | Q (~25%) | H (~30%) |
|---|---|---|---|---|---|
| 1 | 21x21 | 17 | 14 | 11 | 7 |
| 2 | 25x25 | 32 | 26 | 20 | 14 |
| 3 | 29x29 | 53 | 42 | 32 | 24 |
| 4 | 33x33 | 78 | 62 | 46 | 34 |
| 5 | 37x37 | 106 | 84 | 60 | 44 |
| 6 | 41x41 | 134 | 106 | 74 | 58 |
| 8 | 49x49 | 192 | 152 | 108 | 84 |
| 10 | 57x57 | 271 | 213 | 151 | 119 |
| 12 | 65x65 | 367 | 287 | 203 | 155 |
| 15 | 77x77 | 520 | 412 | 292 | 220 |
| 20 | 97x97 | 858 | 666 | 482 | 382 |
| 25 | 117x117 | 1273 | 997 | 715 | 535 |
| 30 | 137x137 | 1732 | 1370 | 982 | 742 |
| 35 | 157x157 | 2303 | 1809 | 1283 | 983 |
| 40 | 177x177 | 2953 | 2331 | 1663 | 1273 |

The envelope adds a header of roughly 30 to 60 bytes (`QRF1:<part>/<total>:<flags>:<filename>:<sha256-16>:`), and base64url adds about 33% on top of the compressed (and possibly encrypted) bytes.

## Recommended byte budgets

| Use | `--max-bytes` | Typical QR version at EC M | Notes |
|---|---|---|---|
| Phone camera, printed or on another screen (default) | 1200 | up to ~v27 | Reliable for most phone scanners |
| Comfortable phone scanning, small print | 600 to 800 | up to ~v20 | Use when the code will be printed small |
| Screen-to-screen, good camera, clean display | up to 1800 | up to ~v34 | Test with the target phone first |
| Upper limit supported by the tool | 2400 | v40 at L, does not fit M | Only for screen scanning; `--ec L` may be needed |

- Default error correction is M. Use Q or H for printed codes that may get scuffed; the code gets denser for the same data.
- Keep the quiet zone (the white border, 4 modules by default) and print at high contrast, black on white.
- Render at `--scale 8` or larger for print. SVG scales without blur.

## Multi-QR guidelines

- `pack` splits automatically when the envelope would exceed `--max-bytes`. Parts are numbered `<part>/<total>`.
- Multi-part packs also get a printable HTML sheet (`<prefix>-sheet.html`) with every part labelled "part N of M".
- Every part repeats the filename, flags, total and checksum prefix, so mixed or conflicting parts are detected.
- `unpack` needs every part. It reports missing part numbers and refuses to write anything until all are present.
- Keep multi-part sets small (a handful of codes). Past roughly 10 parts, a file is a poor fit for QR; use another transfer method.
- Label printed sheets with the filename and the part count.

## Envelope format

```
QRF1:<part>/<total>:<flags>:<filename>:<sha256-16>:<base64url-chunk>
```

- `flags`: `z` zlib, `g` gzip, `-` uncompressed; `e` encrypted (openssl AES-256-CBC with PBKDF2); `c` card.
- `filename` is percent-encoded.
- `sha256-16` is the first 16 hex characters of the SHA-256 of the original, uncompressed file.
- Order: compress, then encrypt, then base64url, then split.

## Hard security rules

1. NEVER put raw, unencrypted wallet seeds, private keys, passwords, API keys, tokens or recovery codes into a QR code. A QR code is readable by anyone who sees or photographs it. If a secret truly must travel by QR, encrypt it with `--encrypt` and share the passphrase through a separate channel; prefer not to move secrets by QR at all.
2. Always verify the SHA-256 checksum (unpack does this and refuses on mismatch) and the provenance of a scanned QR file before trusting it. Treat restored files as untrusted input: do not execute scripts, import configs into wallets, or open files from unknown sources without review.
3. Ask the user before installing any missing CLI or Python QR package (`qrencode`, `zbarimg`, `qrcode`, `segno`, `opencv`, `pyzbar`, and so on). The bundled scripts work with zero installs.
4. Passphrases are read only from an environment variable, a passphrase file, or an interactive prompt. Never put a passphrase on the command line, and never print, log or store it.
5. `unpack` refuses filenames with path separators, `..`, absolute paths or control characters, and never overwrites an existing file unless `--force` is given.
