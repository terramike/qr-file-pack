#!/usr/bin/env python3
"""qr_pack.py - pack small files into QR codes and unpack them again.

Zero installs: uses only the Python standard library, plus Pillow (for PNG I/O)
and the bundled pure-Python QR codec (qr_codec.py). If `qrencode` or `zbarimg`
happen to be installed they can be used with --engine qrencode / as a decoder,
but nothing is required.

Envelope (one QR per part):
    QRF1:<part>/<total>:<flags>:<filename>:<sha256-16>:<base64url-chunk>
  flags: z = zlib compressed, g = gzip compressed, - = stored raw,
         e = encrypted with openssl AES-256-CBC (PBKDF2),
         c = card (a serverless vCard or data: URL micro-card).

Commands: pack, unpack, inspect, card, selftest.  Run with -h for details.
"""
import argparse
import base64
import getpass
import gzip
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import zlib

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qr_codec  # noqa: E402

MAGIC = "QRF1"
ENV_RE = re.compile(
    r"QRF1:(\d{1,4})/(\d{1,4}):([-zgec]{1,3}):([^:\r\n]{1,400}):([0-9a-f]{16}):([A-Za-z0-9_\-=]*)")
DEFAULT_PASS_ENV = "QR_PACK_PASSPHRASE"
MAX_PARTS = 999
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff")


class QrPackError(Exception):
    pass


# ------------------------------------------------------------------ helpers
def b64u_enc(b):
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def b64u_dec(s):
    s = s.strip()
    try:
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    except Exception:
        raise QrPackError("payload is not valid base64url")


def sha256_hex(b):
    return hashlib.sha256(b).hexdigest()


def encode_name(name):
    return urllib.parse.quote(name, safe="._-")


def decode_name(enc):
    return urllib.parse.unquote(enc)


def safe_filename(name):
    """Return a bare, safe filename or raise. Refuses traversal and separators."""
    if name is None:
        raise QrPackError("missing filename")
    n = name.strip()
    if not n or n in (".", ".."):
        raise QrPackError("unsafe filename in envelope: %r" % name)
    if "/" in n or "\\" in n or "\x00" in n or os.path.isabs(n) or n.startswith("~"):
        raise QrPackError("unsafe filename in envelope (path separators or absolute path): %r" % name)
    if ".." in n.split(os.sep):
        raise QrPackError("unsafe filename in envelope: %r" % name)
    if any(ord(c) < 32 for c in n):
        raise QrPackError("unsafe filename in envelope (control characters)")
    return n


def envelope(part, total, flags, name_enc, sha16, chunk):
    return "%s:%d/%d:%s:%s:%s:%s" % (MAGIC, part, total, flags, name_enc, sha16, chunk)


def parse_envelopes(text):
    """Find all QRF1 envelopes in a text (tolerates surrounding prose/whitespace)."""
    out = []
    for m in ENV_RE.finditer(text):
        part, total, flags, name, sha16, chunk = m.groups()
        out.append({"part": int(part), "total": int(total), "flags": flags,
                    "name": name, "sha16": sha16, "chunk": chunk, "raw": m.group(0)})
    return out


# ------------------------------------------------------------------ crypto
def get_passphrase(args, confirm=False):
    var = getattr(args, "pass_env", None) or DEFAULT_PASS_ENV
    if getattr(args, "pass_file", None):
        with open(args.pass_file, "r", encoding="utf-8") as f:
            pw = f.readline().rstrip("\r\n")
    elif os.environ.get(var):
        pw = os.environ[var]
    elif sys.stdin.isatty():
        pw = getpass.getpass("Passphrase: ")
        if confirm and getpass.getpass("Confirm passphrase: ") != pw:
            raise QrPackError("passphrases do not match")
    else:
        raise QrPackError("no passphrase: set env %s, pass --pass-file, or run in a terminal for a prompt" % var)
    if not pw:
        raise QrPackError("empty passphrase")
    return pw


def _openssl(args_list, data, pw):
    if not shutil.which("openssl"):
        raise QrPackError("openssl is not available; encryption/decryption needs the openssl CLI")
    env = dict(os.environ)
    env["_QR_PACK_PW"] = pw
    try:
        p = subprocess.run(["openssl"] + args_list + ["-pass", "env:_QR_PACK_PW"],
                           input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    finally:
        env.pop("_QR_PACK_PW", None)
    if p.returncode != 0:
        raise QrPackError("openssl failed (wrong passphrase or corrupt data)")
    return p.stdout


def encrypt(data, pw):
    return _openssl(["enc", "-aes-256-cbc", "-pbkdf2", "-salt"], data, pw)


def decrypt(data, pw):
    return _openssl(["enc", "-d", "-aes-256-cbc", "-pbkdf2"], data, pw)


# ------------------------------------------------------------------ rendering
def have_pillow():
    try:
        import PIL  # noqa: F401
        return True
    except Exception:
        return False


def render(text, path_base, fmt, ec, scale):
    """Render one QR. Returns (list of written files, version)."""
    data = text.encode("utf-8")
    written = []
    version = None
    if fmt in ("png", "both") or fmt == "svg":
        pass
    matrix = None
    if fmt in ("svg", "both", "png"):
        try:
            matrix, version, _ = qr_codec.encode(data, ec)
        except ValueError as e:
            raise QrPackError("QR encode failed: %s (lower --max-bytes or use --ec L)" % e)
    if fmt in ("svg", "both"):
        p = path_base + ".svg"
        with open(p, "w", encoding="utf-8") as f:
            f.write(qr_codec.to_svg(matrix, scale=scale))
        written.append(p)
    if fmt in ("png", "both"):
        p = path_base + ".png"
        if have_pillow():
            qr_codec.to_png(matrix, p, scale=scale)
        elif shutil.which("qrencode"):
            lvl = ec.upper()
            subprocess.run(["qrencode", "-l", lvl, "-s", str(scale), "-m", "4", "-o", p, "-r", "-"],
                           input=data, check=True)
        else:
            raise QrPackError("PNG output needs Pillow or qrencode; use --format svg")
        written.append(p)
    return written, version


def write_sheet(path, title, items, note=""):
    """items: list of (label, svg_text or png path)."""
    cells = []
    for label, content in items:
        if content.endswith(".png") and os.path.exists(content):
            with open(content, "rb") as f:
                src = "data:image/png;base64," + base64.b64encode(f.read()).decode()
            img = '<img src="%s" alt="%s">' % (src, html.escape(label))
        else:
            img = content
        cells.append('<figure>%s<figcaption>%s</figcaption></figure>' % (img, html.escape(label)))
    doc = """<!doctype html><html><head><meta charset="utf-8"><title>%s</title>
<style>
body{font-family:sans-serif;margin:16px}
.grid{display:flex;flex-wrap:wrap;gap:18px}
figure{margin:0;text-align:center;page-break-inside:avoid}
figure img,figure svg{width:62mm;height:62mm;image-rendering:pixelated}
figcaption{font-size:12px;margin-top:4px}
@media print{figure img,figure svg{width:58mm;height:58mm}}
</style></head><body><h1>%s</h1><p>%s</p><div class="grid">%s</div></body></html>
""" % (html.escape(title), html.escape(title), html.escape(note), "".join(cells))
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
    return path


def sheet_item(path_base, written):
    for p in written:
        if p.endswith(".svg"):
            with open(p, encoding="utf-8") as f:
                return f.read()
    return written[0]


# ------------------------------------------------------------------ split
def build_parts(payload_b64, flags, name_enc, sha16, max_bytes):
    total = 1
    while True:
        header_len = len(envelope(total, total, flags, name_enc, sha16, ""))
        room = max_bytes - header_len
        if room < 16:
            raise QrPackError("--max-bytes %d is too small for the envelope header (%d bytes)" % (max_bytes, header_len))
        need = max(1, -(-len(payload_b64) // room))
        if need == total:
            break
        total = need
        if total > MAX_PARTS:
            raise QrPackError("payload needs more than %d QR parts; file too large for QR" % MAX_PARTS)
    size = -(-len(payload_b64) // total)
    chunks = [payload_b64[i:i + size] for i in range(0, len(payload_b64), size)] or [""]
    total = len(chunks)
    return [envelope(i + 1, total, flags, name_enc, sha16, c) for i, c in enumerate(chunks)]


def qr_fit(text, ec):
    try:
        _, v, _ = qr_codec.encode(text.encode("utf-8"), ec)
        return v
    except ValueError:
        return None


# ------------------------------------------------------------------ commands
def _emit(parts, prefix, args, title, note, manifest_extra):
    fmt = args.format
    written_all = []
    versions = []
    for i, p in enumerate(parts):
        base = prefix if len(parts) == 1 else "%s-%02d" % (prefix, i + 1)
        w, v = render(p, base, fmt, args.ec, args.scale)
        written_all += w
        versions.append(v)
    payloads_file = prefix + ".payloads.txt"
    with open(payloads_file, "w", encoding="utf-8") as f:
        f.write("\n".join(parts) + "\n")
    written_all.append(payloads_file)
    sheet = None
    if len(parts) > 1 or args.sheet:
        items = []
        for i in range(len(parts)):
            base = prefix if len(parts) == 1 else "%s-%02d" % (prefix, i + 1)
            ws = [base + e for e in (".svg", ".png") if os.path.exists(base + e)]
            items.append(("part %d of %d" % (i + 1, len(parts)), sheet_item(base, ws)))
        sheet = write_sheet(prefix + "-sheet.html", title, items, note)
        written_all.append(sheet)
    manifest = dict(manifest_extra)
    manifest.update({"parts": len(parts), "qr_versions": versions, "ec": args.ec,
                     "max_envelope_bytes": max(len(p.encode()) for p in parts),
                     "files": written_all})
    with open(prefix + ".manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    written_all.append(prefix + ".manifest.json")
    return written_all, versions, sheet


def _check_limits(args):
    if not 100 <= args.max_bytes <= 2400:
        raise QrPackError("--max-bytes must be between 100 and 2400")
    if args.ec.upper() not in "LMQH" or len(args.ec) != 1:
        raise QrPackError("--ec must be L, M, Q or H")
    args.ec = args.ec.upper()


def cmd_pack(args):
    _check_limits(args)
    with open(args.input, "rb") as f:
        data = f.read()
    name = safe_filename(args.name or os.path.basename(os.path.abspath(args.input)))
    digest = sha256_hex(data)
    if args.compress == "zlib":
        body, cf = zlib.compress(data, 9), "z"
    elif args.compress == "gzip":
        body, cf = gzip.compress(data, 9, mtime=0), "g"
    else:
        body, cf = data, "-"
    flags = cf
    if args.encrypt:
        body = encrypt(body, get_passphrase(args, confirm=True))
        flags += "e"
    parts = build_parts(b64u_enc(body), flags, encode_name(name), digest[:16], args.max_bytes)
    for p in parts:
        if qr_fit(p, args.ec) is None:
            raise QrPackError("a part does not fit in a QR at EC %s; lower --max-bytes" % args.ec)
    prefix = args.out or os.path.splitext(name)[0] + "-qr"
    os.makedirs(os.path.dirname(os.path.abspath(prefix)), exist_ok=True)
    files, versions, sheet = _emit(parts, prefix, args, "QR file pack: " + name,
                                   "Scan every part, then run qr_pack.py unpack on the decoded texts.",
                                   {"kind": "file", "filename": name, "original_bytes": len(data),
                                    "sha256": digest, "flags": flags, "encrypted": bool(args.encrypt),
                                    "compression": args.compress})
    print(json.dumps({"ok": True, "filename": name, "original_bytes": len(data), "sha256": digest,
                      "flags": flags, "parts": len(parts), "qr_versions": versions,
                      "files": files}, indent=2))


def _vcard_escape(s):
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def cmd_card(args):
    _check_limits(args)
    if args.data_file:
        with open(args.data_file, "rb") as f:
            raw = f.read()
        mime = args.mime or "text/plain"
        text = "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode())
        kind = "data-url"
        name = os.path.basename(args.data_file)
    elif args.data_text is not None:
        mime = args.mime or "text/plain"
        text = "data:%s;charset=utf-8,%s" % (mime, urllib.parse.quote(args.data_text, safe=""))
        if args.base64_data:
            text = "data:%s;base64,%s" % (mime, base64.b64encode(args.data_text.encode()).decode())
        kind = "data-url"
        name = "card.txt"
    else:
        if not args.fn:
            raise QrPackError("card needs --fn NAME (vCard) or --data-text/--data-file (data: URL)")
        lines = ["BEGIN:VCARD", "VERSION:3.0", "FN:" + _vcard_escape(args.fn),
                 "N:%s;;;;" % _vcard_escape(args.n or args.fn)]
        for k, vals in (("ORG", [args.org] if args.org else []), ("TITLE", [args.title] if args.title else []),
                        ("TEL", args.tel or []), ("EMAIL", args.email or []), ("URL", args.url or []),
                        ("NOTE", [args.note] if args.note else [])):
            for v in vals:
                lines.append("%s:%s" % (k, _vcard_escape(v)))
        lines.append("END:VCARD")
        text = "\n".join(lines)
        kind = "vcard"
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", args.fn) + ".vcf"
    raw = text.encode("utf-8")
    if args.envelope:
        digest = sha256_hex(raw)
        parts = build_parts(b64u_enc(raw), "c", encode_name(name), digest[:16], args.max_bytes)
    else:
        if len(raw) > args.max_bytes:
            raise QrPackError("card is %d bytes, over --max-bytes %d; shorten it or use --envelope to split"
                              % (len(raw), args.max_bytes))
        parts = [text]
        digest = sha256_hex(raw)
    for p in parts:
        if qr_fit(p, args.ec) is None:
            raise QrPackError("card does not fit in a QR at EC %s" % args.ec)
    prefix = args.out or "card-qr"
    os.makedirs(os.path.dirname(os.path.abspath(prefix)), exist_ok=True)
    files, versions, sheet = _emit(parts, prefix, args, "QR card: " + name, "",
                                   {"kind": kind, "filename": name, "bytes": len(raw), "sha256": digest,
                                    "envelope": bool(args.envelope)})
    print(json.dumps({"ok": True, "kind": kind, "bytes": len(raw), "parts": len(parts),
                      "qr_versions": versions, "files": files}, indent=2))


# ------------------------------------------------------------------ reading inputs
def _decode_image(path):
    errs = []
    if shutil.which("zbarimg"):
        p = subprocess.run(["zbarimg", "--quiet", "--raw", "-Sdisable", "-Sqrcode.enable", path],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode == 0 and p.stdout:
            return p.stdout.decode("utf-8", "replace").rstrip("\n")
        errs.append("zbarimg found nothing")
    try:
        import cv2  # optional
        img = cv2.imread(path)
        if img is not None:
            txt, pts, _ = cv2.QRCodeDetector().detectAndDecode(img)
            if txt:
                return txt
        errs.append("cv2 found nothing")
    except ImportError:
        pass
    try:
        from pyzbar.pyzbar import decode as zdecode  # optional
        from PIL import Image
        res = zdecode(Image.open(path))
        if res:
            return res[0].data.decode("utf-8", "replace")
        errs.append("pyzbar found nothing")
    except ImportError:
        pass
    try:
        out, _ = qr_codec.decode_image(path)
        return out.decode("utf-8", "replace")
    except Exception as e:
        errs.append("built-in decoder: %s" % e)
    raise QrPackError("could not decode QR image %s (%s). Scan it with a phone or another reader and pass "
                      "the decoded text instead: qr_pack.py unpack --text '<decoded text>' ..." % (path, "; ".join(errs)))


def collect_payloads(inputs, texts):
    found = []
    for t in texts or []:
        found += parse_envelopes(t)
    for item in inputs or []:
        if os.path.isfile(item):
            if item.lower().endswith(IMAGE_EXT):
                found += parse_envelopes(_decode_image(item))
            else:
                with open(item, "r", encoding="utf-8", errors="replace") as f:
                    found += parse_envelopes(f.read())
        elif item.startswith(MAGIC + ":"):
            found += parse_envelopes(item)
        elif os.path.isdir(item):
            for fn in sorted(os.listdir(item)):
                p = os.path.join(item, fn)
                if os.path.isfile(p) and fn.lower().endswith(IMAGE_EXT):
                    try:
                        found += parse_envelopes(_decode_image(p))
                    except QrPackError:
                        pass
        else:
            found += parse_envelopes(item)
    return found


def assemble(envs):
    if not envs:
        raise QrPackError("no QRF1 envelopes found in the inputs")
    groups = {}
    for e in envs:
        groups.setdefault((e["total"], e["flags"], e["name"], e["sha16"]), {})
        g = groups[(e["total"], e["flags"], e["name"], e["sha16"])]
        if e["part"] in g and g[e["part"]] != e["chunk"]:
            raise QrPackError("conflicting copies of part %d" % e["part"])
        g[e["part"]] = e["chunk"]
    if len(groups) > 1:
        raise QrPackError("inputs contain parts from %d different packs; unpack one pack at a time" % len(groups))
    (total, flags, name, sha16), g = next(iter(groups.items()))
    missing = [i for i in range(1, total + 1) if i not in g]
    bad = [i for i in g if not 1 <= i <= total]
    if bad:
        raise QrPackError("part numbers out of range: %s" % bad)
    return {"total": total, "flags": flags, "name": name, "sha16": sha16, "chunks": g, "missing": missing}


def restore(info, args):
    if info["missing"]:
        raise QrPackError("missing part(s) %s of %d" % (", ".join(map(str, info["missing"])), info["total"]))
    body = b64u_dec("".join(info["chunks"][i] for i in range(1, info["total"] + 1)))
    flags = info["flags"]
    if "e" in flags:
        body = decrypt(body, get_passphrase(args))
    try:
        if "z" in flags:
            data = zlib.decompress(body)
        elif "g" in flags:
            data = gzip.decompress(body)
        else:
            data = body
    except Exception:
        raise QrPackError("decompression failed: payload corrupt")
    digest = sha256_hex(data)
    if digest[:16] != info["sha16"]:
        raise QrPackError("SHA-256 mismatch: restored data does not match the envelope checksum")
    return data, digest


def cmd_unpack(args):
    envs = collect_payloads(args.inputs, args.text)
    info = assemble(envs)
    data, digest = restore(info, args)
    name = safe_filename(decode_name(info["name"]))
    outdir = args.outdir or "."
    os.makedirs(outdir, exist_ok=True)
    target = os.path.join(outdir, args.name or name)
    if args.name:
        safe_filename(args.name)
    real_dir = os.path.realpath(outdir)
    if os.path.dirname(os.path.realpath(target)) != real_dir:
        raise QrPackError("refusing to write outside the output directory")
    if os.path.exists(target) and not args.force:
        raise QrPackError("%s already exists; use --force to overwrite or --name to rename" % target)
    with open(target, "wb") as f:
        f.write(data)
    print(json.dumps({"ok": True, "written": target, "bytes": len(data), "sha256": digest,
                      "sha256_verified": True, "parts": info["total"], "flags": info["flags"]}, indent=2))


def cmd_inspect(args):
    src = args.input
    texts = []
    raw_card = None
    if os.path.isfile(src):
        if src.lower().endswith(IMAGE_EXT):
            t = _decode_image(src)
            texts.append(t)
            raw_card = t
        else:
            with open(src, "r", encoding="utf-8", errors="replace") as f:
                texts.append(f.read())
    elif not src.startswith(MAGIC + ":") and ("/" in src or src.lower().endswith(IMAGE_EXT + (".txt",))):
        raise QrPackError("file not found: %s" % src)
    else:
        texts.append(src)
        raw_card = src
    envs = []
    for t in texts:
        envs += parse_envelopes(t)
    if not envs:
        if raw_card is None:
            raw_card = texts[0]
        kind = "vcard" if raw_card.strip().upper().startswith("BEGIN:VCARD") else \
            "data-url" if raw_card.strip().startswith("data:") else "unknown"
        n = len(raw_card.encode("utf-8"))
        print(json.dumps({"envelope": False, "content_kind": kind, "bytes": n,
                          "qr_version_M": qr_fit(raw_card, "M"),
                          "preview": raw_card[:200]}, indent=2))
        return
    groups = {}
    for e in envs:
        groups.setdefault((e["total"], e["flags"], e["name"], e["sha16"]), set()).add(e["part"])
    report = []
    for (total, flags, name, sha16), parts in groups.items():
        sizes = [len(e["raw"].encode()) for e in envs
                 if (e["total"], e["flags"], e["name"], e["sha16"]) == (total, flags, name, sha16)]
        report.append({
            "version": MAGIC, "parts_total": total, "parts_seen": sorted(parts),
            "parts_missing": [i for i in range(1, total + 1) if i not in parts],
            "flags": flags, "compressed": "zlib" if "z" in flags else "gzip" if "g" in flags else "none",
            "encrypted": "e" in flags, "card": "c" in flags,
            "filename": decode_name(name), "sha256_16": sha16,
            "largest_envelope_bytes": max(sizes),
            "qr_versions": {lvl: sorted({qr_fit(e["raw"], lvl) or 0 for e in envs}) for lvl in "LMQH"},
            "fits_default_budget_1200": max(sizes) <= 1200,
        })
    print(json.dumps(report if len(report) > 1 else report[0], indent=2))


def cmd_selftest(args):
    import random
    random.seed(3)
    ok = 0
    with tempfile.TemporaryDirectory() as d:
        for v, ec in ((1, "M"), (10, "L"), (25, "Q"), (40, "L")):
            data = bytes(random.randrange(33, 127) for _ in range(min(600, qr_codec.byte_capacity(v, ec))))
            m, vv, _ = qr_codec.encode(data, ec)
            p = os.path.join(d, "t.png")
            qr_codec.to_png(m, p)
            out, _ = qr_codec.decode_image(p)
            ok += out == data
    print(json.dumps({"codec_roundtrips_ok": ok, "of": 4, "pillow": have_pillow(),
                      "openssl": bool(shutil.which("openssl")), "zbarimg": bool(shutil.which("zbarimg")),
                      "qrencode": bool(shutil.which("qrencode"))}, indent=2))
    return 0 if ok == 4 else 1


def add_render_opts(sp):
    sp.add_argument("--format", choices=["png", "svg", "both"], default="png")
    sp.add_argument("--ec", default="M", help="error correction L/M/Q/H (default M)")
    sp.add_argument("--scale", type=int, default=8, help="pixels per module (default 8)")
    sp.add_argument("--max-bytes", type=int, default=1200, help="max envelope bytes per QR (default 1200, max 2400)")
    sp.add_argument("--sheet", action="store_true", help="also write a printable HTML sheet for a single QR")


def add_pass_opts(sp):
    sp.add_argument("--pass-env", help="name of env var holding the passphrase (default QR_PACK_PASSPHRASE)")
    sp.add_argument("--pass-file", help="file whose first line is the passphrase")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Pack small files into QR codes and unpack them.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack", help="pack a file into QR image(s)")
    p.add_argument("input")
    p.add_argument("--out", help="output prefix")
    p.add_argument("--name", help="filename stored in the envelope (default: input basename)")
    p.add_argument("--compress", choices=["zlib", "gzip", "none"], default="zlib")
    p.add_argument("--encrypt", action="store_true", help="encrypt with openssl AES-256-CBC PBKDF2")
    add_render_opts(p)
    add_pass_opts(p)
    u = sub.add_parser("unpack", help="restore a file from payload texts, text files, or QR images")
    u.add_argument("inputs", nargs="*", help="payload strings, .txt files, QR images, or a directory of images")
    u.add_argument("--text", action="append", help="a decoded payload string (repeatable)")
    u.add_argument("--outdir", default=".")
    u.add_argument("--name", help="write under this filename instead of the envelope name")
    u.add_argument("--force", action="store_true")
    add_pass_opts(u)
    i = sub.add_parser("inspect", help="show envelope metadata without writing anything")
    i.add_argument("input", help="payload string, text file, or QR image")
    c = sub.add_parser("card", help="make a serverless vCard or data: URL QR")
    c.add_argument("--fn", help="full name (vCard)")
    c.add_argument("--n", help="family/structured name")
    c.add_argument("--org")
    c.add_argument("--title")
    c.add_argument("--tel", action="append")
    c.add_argument("--email", action="append")
    c.add_argument("--url", action="append")
    c.add_argument("--note")
    c.add_argument("--data-text", help="text for a data: URL micro-card")
    c.add_argument("--data-file", help="file to embed in a base64 data: URL micro-card")
    c.add_argument("--mime")
    c.add_argument("--base64-data", action="store_true", help="base64-encode --data-text")
    c.add_argument("--envelope", action="store_true", help="wrap the card in a QRF1 envelope (allows splitting)")
    c.add_argument("--out")
    add_render_opts(c)
    sub.add_parser("selftest", help="check the bundled QR codec and available tools")
    args = ap.parse_args(argv)
    try:
        rc = {"pack": cmd_pack, "unpack": cmd_unpack, "inspect": cmd_inspect,
              "card": cmd_card, "selftest": cmd_selftest}[args.cmd](args)
        return rc or 0
    except QrPackError as e:
        print(json.dumps({"ok": False, "error": str(e)}), file=sys.stderr)
        return 2
    except FileNotFoundError as e:
        print(json.dumps({"ok": False, "error": str(e)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
