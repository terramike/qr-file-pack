# qr-file-pack

Pack small files, configs or notes into scannable QR codes, and restore them later from the scanned text or the QR images. Everything runs offline.

## Requirements (zero installs)

- Python 3 (standard library only).
- Pillow, only for PNG output and for reading QR images. SVG output needs nothing else.
- `openssl`, only for `--encrypt` (AES-256-CBC with PBKDF2).
- A bundled pure-Python QR encoder and decoder (`scripts/qr_codec.py`) does the QR work, so `qrencode` and `zbarimg` are not needed. If they are installed, they can be used too.

No packages need installing. Ask the owner before installing any QR package.

## Quickstart

Run from the repo root.

```bash
# Pack a file into one QR (or several, if it doesn't fit)
python3 scripts/qr_pack.py pack config.json --out out/config

# See what's inside a QR image or payload, without writing anything
python3 scripts/qr_pack.py inspect out/config.png

# Restore from a QR image, a payload text file, or decoded text
python3 scripts/qr_pack.py unpack out/config.png --outdir restored/
python3 scripts/qr_pack.py unpack out/config.payloads.txt --outdir restored/
python3 scripts/qr_pack.py unpack --text 'QRF1:1/1:z:...' --outdir restored/
```

Useful `pack` options: `--format png|svg|both`, `--ec L|M|Q|H` (default M), `--max-bytes N` (default 1200, max 2400), `--compress zlib|gzip|none`, `--name`, `--sheet`.

Outputs: the QR image(s), `<prefix>.payloads.txt` (the envelope text), `<prefix>.manifest.json`, and `<prefix>-sheet.html` for multi-part packs.

## Encrypt

The passphrase comes from the `QR_PACK_PASSPHRASE` environment variable, `--pass-file <path>`, or an interactive prompt. Never put it on the command line. Send it through a different channel than the QR.

```bash
export QR_PACK_PASSPHRASE=...
python3 scripts/qr_pack.py pack secrets-note.txt --out out/note --encrypt
python3 scripts/qr_pack.py unpack out/note.png --outdir restored/
```

Encrypted packs show the flag `e` (for example `ze`).

## Multi-QR sets

If the payload is larger than `--max-bytes`, `pack` splits it into numbered parts (`<prefix>-01.png`, `<prefix>-02.png`, ...) and writes a printable sheet labelling each part. To scan, collect every part and pass them in any order:

```bash
python3 scripts/qr_pack.py unpack out/notes-01.png out/notes-03.png out/notes-02.png --outdir restored/
```

If a part is missing, `unpack` names it and writes nothing.

## Card mode

Makes a serverless contact card (vCard 3.0) or a compact `data:` URL micro-card that phones can open directly.

```bash
python3 scripts/qr_pack.py card --fn "Full Name" --email name@example.com --tel +1-555-0100 --out out/contact
python3 scripts/qr_pack.py card --data-text "short offline note" --out out/note-card
python3 scripts/qr_pack.py card --data-file small.json --mime application/json --out out/file-card
```

Add `--envelope` to wrap a card in the QRF1 envelope so it can be split and checksum-checked; restore it with `unpack`.

## Envelope format

```
QRF1:<part>/<total>:<flags>:<filename>:<sha256-16>:<base64url-chunk>
```

Flags: `z` zlib, `g` gzip, `-` raw, `e` encrypted, `c` card. Order: compress, then encrypt if requested, then encode and split.

## Hard security rules

1. NEVER put raw, unencrypted wallet seeds, private keys, passwords, API keys, tokens or recovery codes in a QR code. Anyone who can see or photograph it can read it.
2. Always check the SHA-256 result (`unpack` verifies it and refuses on mismatch) and where the QR came from before trusting a restored file. Treat restored files as untrusted input.
3. Ask the owner before installing any missing QR CLI or Python package.
4. Never print, log or store a passphrase.
5. `unpack` refuses unsafe filenames (path separators, `..`, absolute paths) and won't overwrite an existing file without `--force`.

## Files

- `SKILL.md`: the agent skill recipe.
- `scripts/qr_pack.py`: the CLI (`pack`, `unpack`, `inspect`, `card`, `selftest`).
- `scripts/qr_codec.py`: the bundled QR encoder and decoder.
- `references/capacity-and-safety.md`: QR capacity table, scanning budgets, multi-QR guidance, security rules.

Run `python3 scripts/qr_pack.py selftest` to check the codec and which tools are available.
