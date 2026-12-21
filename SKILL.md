---
name: "qr-file-pack"
description: "Use when packing small files, configs or notes into scannable QR codes (single or multi-part, optionally encrypted), making serverless vCard or data-URL micro-cards, or restoring a file from scanned QR payloads or QR images with checksum verification. Never put unencrypted seeds, private keys, passwords or API keys in a QR, and ask before installing any QR package."
---
# qr-file-pack: pack small files into QR codes and unpack them

Pack small files, configs or notes into one or more scannable QR codes, and restore them later from the scanned text or the QR images. Everything runs offline with the bundled scripts; no packages need installing.

## When to use

- Moving a small file, config, or note between devices or people without a network, cable, or account, by showing or printing QR codes.
- Making an offline backup snippet of a small non-secret file that can be printed and scanned back later.
- Splitting a file that is too big for one QR into numbered multi-QR parts and reassembling them.
- Making a serverless contact card (vCard) or a compact `data:` URL micro-card that a phone can open directly.
- Restoring a file from decoded QR payload text, payload text files, or QR images.

Not a fit for large files (more than about 10 QR parts), or for secrets in plain form.

## Guardrails

- NEVER put raw, unencrypted wallet seeds, private keys, passwords, API keys, tokens or recovery codes in a QR code. Anyone who sees it can read it.
- Always check the SHA-256 result and where the QR came from before trusting a restored file. Treat restored content as untrusted; do not run it or load it into a wallet without review.
- Ask the user before installing any missing QR CLI or Python package. The scripts need only Python 3 and the standard library, plus Pillow for PNG; SVG output needs no third-party module.
- Passphrases come only from an environment variable (default `QR_PACK_PASSPHRASE`), `--pass-file`, or an interactive prompt. Never pass one on the command line, and never print or log it. Share it through a different channel than the QR.
- `unpack` refuses unsafe filenames (path separators, `..`, absolute paths) and will not overwrite existing files without `--force`.
- Keep `--max-bytes` at the default 1200 for phone scanning; raise it (up to 2400) only for screen-to-screen scanning.

Paths below are relative to this skill's folder. Set `Q=scripts/qr_pack.py`.

## Envelope format

```
QRF1:<part>/<total>:<flags>:<filename>:<sha256-16>:<base64url-chunk>
```

Flags: `z` zlib, `g` gzip, `-` raw, `e` encrypted, `c` card. The file is compressed, then encrypted if requested, then base64url-encoded and split so each envelope fits the byte budget.

## Workflow: pack a file

1. Check the input is small and not a secret (or plan to encrypt it).
2. Pack:
   ```
   python3 scripts/qr_pack.py pack <input_file> --out <prefix>
   ```
   Options: `--format png|svg|both` (default png), `--ec L|M|Q|H` (default M), `--scale N` (default 8), `--max-bytes N` (default 1200, max 2400), `--compress zlib|gzip|none`, `--name <filename>`, `--sheet`.
3. The output lists the SHA-256, part count and files: `<prefix>.png`/`.svg` (or `<prefix>-01.png` ... for parts), `<prefix>.payloads.txt` (the envelope texts), `<prefix>.manifest.json`, and `<prefix>-sheet.html` for multi-part packs.
4. Check the QR reads back: `python3 scripts/qr_pack.py inspect <prefix>.png`.
5. Hand over the image(s) or printed sheet, and tell the receiver the part count.

## Workflow: encrypt

1. Put the passphrase in the environment or a file; do not echo it.
   ```
   export QR_PACK_PASSPHRASE=...        # or use --pass-file <path>
   python3 scripts/qr_pack.py pack <input_file> --out <prefix> --encrypt
   ```
   Encryption uses `openssl enc -aes-256-cbc -pbkdf2`; the passphrase is passed to openssl through the environment, never as an argument.
2. The envelope flags show `e` (for example `ze`). Send the passphrase separately from the QR.

## Workflow: multi-QR splitting

1. Pack as usual. If the payload exceeds `--max-bytes`, parts are created automatically.
2. Print or show `<prefix>-sheet.html`, which labels each part "part N of M".
3. To force more, smaller codes, lower the budget, e.g. `--max-bytes 600`.
4. On restore, pass all parts in any order. Missing parts are reported by number.

## Workflow: unpack

1. Collect the decoded payload text(s) from the scanner, or the QR image(s).
2. Restore:
   ```
   python3 scripts/qr_pack.py unpack <payload_or_file_or_image...> --outdir <dir>
   python3 scripts/qr_pack.py unpack --text 'QRF1:1/2:z:...' --text 'QRF1:2/2:z:...' --outdir <dir>
   python3 scripts/qr_pack.py unpack <dir_of_pngs> --outdir <dir>
   ```
   For encrypted packs set `QR_PACK_PASSPHRASE` or pass `--pass-file`. Use `--name` to rename and `--force` to overwrite.
3. Image input is decoded with `zbarimg`, `cv2` or `pyzbar` if present, otherwise with the bundled decoder, which reads clean, unrotated images with a quiet zone. For phone photos that fail, scan with the phone and pass the decoded text.
4. Confirm the output says `"sha256_verified": true` and compare the hash with the sender's.

## Workflow: inspect

```
python3 scripts/qr_pack.py inspect <payload_or_text_file_or_image>
```
Shows version, parts seen and missing, flags, filename, checksum prefix, envelope size, and the QR version needed at each error-correction level. Writes nothing. Plain vCards and `data:` URLs are identified too.

## Workflow: serverless micro-cards

```
python3 scripts/qr_pack.py card --fn "Full Name" [--org O] [--title T] [--tel N ...] [--email E ...] [--url U ...] [--note N] --out <prefix>
python3 scripts/qr_pack.py card --data-text "short note" [--mime text/plain] --out <prefix>
python3 scripts/qr_pack.py card --data-file <small_file> [--mime application/json] --out <prefix>
```
Plain cards are standard QR content that phones open directly. Add `--envelope` to wrap a card in QRF1 so it can be split and checksum-verified (then restore it with `unpack`).

## Check the environment

```
python3 scripts/qr_pack.py selftest
```
Reports whether the bundled codec round-trips and whether Pillow, openssl, zbarimg and qrencode are available.

## References

- `references/capacity-and-safety.md`: capacity table by version and error-correction level, scanning budgets, multi-QR guidance, envelope details, and security rules.
