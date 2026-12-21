"""Zero-dependency QR Code codec (ISO/IEC 18004), byte mode, versions 1-40.

Pure Python standard library only. Encodes bytes/text to a QR module matrix and
decodes clean, axis-aligned QR images (PNG via Pillow, or SVG made by this module).
Decoding expects an unrotated image with a quiet zone; camera photos that are
rotated, skewed or blurry should be scanned with a phone or a dedicated decoder.
"""
import re
import struct
import zlib
from xml.sax.saxutils import quoteattr

# ---------------------------------------------------------------- GF(256)
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a, b):
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _gf_div(a, b):
    if b == 0:
        raise ZeroDivisionError
    if a == 0:
        return 0
    return _EXP[(_LOG[a] - _LOG[b]) % 255]


def _poly_mul(p, q):
    r = [0] * (len(p) + len(q) - 1)
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            r[i + j] ^= _gf_mul(a, b)
    return r


def _rs_generator(n):
    g = [1]
    for i in range(n):
        g = _poly_mul(g, [1, _EXP[i]])
    return g


def rs_encode(data, n_ec):
    g = _rs_generator(n_ec)
    res = list(data) + [0] * n_ec
    for i in range(len(data)):
        c = res[i]
        if c:
            for j in range(1, len(g)):
                res[i + j] ^= _gf_mul(g[j], c)
    return res[len(data):]


def _poly_eval(p, x):
    y = 0
    for c in p:
        y = _gf_mul(y, x) ^ c
    return y


def rs_decode(block, n_ec):
    """Correct errors in `block` (data + ec). Returns corrected data codewords."""
    msg = list(block)
    synd = [_poly_eval(msg, _EXP[i]) for i in range(n_ec)]
    if max(synd) == 0:
        return msg[:-n_ec] if n_ec else msg
    # Berlekamp-Massey
    err_loc = [1]
    old_loc = [1]
    for i in range(n_ec):
        delta = synd[i]
        for j in range(1, len(err_loc)):
            delta ^= _gf_mul(err_loc[len(err_loc) - 1 - j], synd[i - j])
        old_loc = old_loc + [0]
        if delta != 0:
            if len(old_loc) > len(err_loc):
                new_loc = [_gf_mul(x, delta) for x in old_loc]
                old_loc = [_gf_div(x, delta) for x in err_loc]
                err_loc = new_loc
            err_loc = [a ^ _gf_mul(delta, b) for a, b in zip(err_loc + [0] * (len(old_loc) - len(err_loc)), old_loc)] \
                if len(old_loc) > len(err_loc) else \
                [a ^ _gf_mul(delta, b) for a, b in zip(err_loc, old_loc + [0] * (len(err_loc) - len(old_loc)))]
    while err_loc and err_loc[0] == 0:
        err_loc.pop(0)
    n_err = len(err_loc) - 1
    if n_err * 2 > n_ec:
        raise ValueError("too many errors to correct")
    # Chien search
    err_pos = []
    n = len(msg)
    for i in range(n):
        if _poly_eval(err_loc, _EXP[(255 - i) % 255]) == 0:
            err_pos.append(n - 1 - i)
    if len(err_pos) != n_err:
        raise ValueError("could not locate errors")
    # Forney
    synd_rev = synd[::-1]
    err_eval = _poly_mul(synd_rev, err_loc)
    err_eval = err_eval[len(err_eval) - n_ec:]
    for pos in err_pos:
        coef_pos = n - 1 - pos
        xi_inv = _EXP[(255 - coef_pos) % 255]
        num = _poly_eval(err_eval, xi_inv)
        denom = 1
        for other in err_pos:
            if other != pos:
                denom = _gf_mul(denom, 1 ^ _EXP[(other - pos) % 255])
        if denom == 0:
            raise ValueError("Forney failure")
        msg[pos] ^= _gf_div(num, denom)
    synd = [_poly_eval(msg, _EXP[i]) for i in range(n_ec)]
    if max(synd) != 0:
        raise ValueError("correction failed")
    return msg[:-n_ec]


# ---------------------------------------------------------------- tables
# Per version: [ (ec_per_block, [(count, data_per_block), ...]) for L, M, Q, H ]
_EC_TABLE = {
    1: [(7, [(1, 19)]), (10, [(1, 16)]), (13, [(1, 13)]), (17, [(1, 9)])],
    2: [(10, [(1, 34)]), (16, [(1, 28)]), (22, [(1, 22)]), (28, [(1, 16)])],
    3: [(15, [(1, 55)]), (26, [(1, 44)]), (18, [(2, 17)]), (22, [(2, 13)])],
    4: [(20, [(1, 80)]), (18, [(2, 32)]), (26, [(2, 24)]), (16, [(4, 9)])],
    5: [(26, [(1, 108)]), (24, [(2, 43)]), (18, [(2, 15), (2, 16)]), (22, [(2, 11), (2, 12)])],
    6: [(18, [(2, 68)]), (16, [(4, 27)]), (24, [(4, 19)]), (28, [(4, 15)])],
    7: [(20, [(2, 78)]), (18, [(4, 31)]), (18, [(2, 14), (4, 15)]), (26, [(4, 13), (1, 14)])],
    8: [(24, [(2, 97)]), (22, [(2, 38), (2, 39)]), (22, [(4, 18), (2, 19)]), (26, [(4, 14), (2, 15)])],
    9: [(30, [(2, 116)]), (22, [(3, 36), (2, 37)]), (20, [(4, 16), (4, 17)]), (24, [(4, 12), (4, 13)])],
    10: [(18, [(2, 68), (2, 69)]), (26, [(4, 43), (1, 44)]), (24, [(6, 19), (2, 20)]), (28, [(6, 15), (2, 16)])],
    11: [(20, [(4, 81)]), (30, [(1, 50), (4, 51)]), (28, [(4, 22), (4, 23)]), (24, [(3, 12), (8, 13)])],
    12: [(24, [(2, 92), (2, 93)]), (22, [(6, 36), (2, 37)]), (26, [(4, 20), (6, 21)]), (28, [(7, 14), (4, 15)])],
    13: [(26, [(4, 107)]), (22, [(8, 37), (1, 38)]), (24, [(8, 20), (4, 21)]), (22, [(12, 11), (4, 12)])],
    14: [(30, [(3, 115), (1, 116)]), (24, [(4, 40), (5, 41)]), (20, [(11, 16), (5, 17)]), (24, [(11, 12), (5, 13)])],
    15: [(22, [(5, 87), (1, 88)]), (24, [(5, 41), (5, 42)]), (30, [(5, 24), (7, 25)]), (24, [(11, 12), (7, 13)])],
    16: [(24, [(5, 98), (1, 99)]), (28, [(7, 45), (3, 46)]), (24, [(15, 19), (2, 20)]), (30, [(3, 15), (13, 16)])],
    17: [(28, [(1, 107), (5, 108)]), (28, [(10, 46), (1, 47)]), (28, [(1, 22), (15, 23)]), (28, [(2, 14), (17, 15)])],
    18: [(30, [(5, 120), (1, 121)]), (26, [(9, 43), (4, 44)]), (28, [(17, 22), (1, 23)]), (28, [(2, 14), (19, 15)])],
    19: [(28, [(3, 113), (4, 114)]), (26, [(3, 44), (11, 45)]), (26, [(17, 21), (4, 22)]), (26, [(9, 13), (16, 14)])],
    20: [(28, [(3, 107), (5, 108)]), (26, [(3, 41), (13, 42)]), (30, [(15, 24), (5, 25)]), (28, [(15, 15), (10, 16)])],
    21: [(28, [(4, 116), (4, 117)]), (26, [(17, 42)]), (28, [(17, 22), (6, 23)]), (30, [(19, 16), (6, 17)])],
    22: [(28, [(2, 111), (7, 112)]), (28, [(17, 46)]), (30, [(7, 24), (16, 25)]), (24, [(34, 13)])],
    23: [(30, [(4, 121), (5, 122)]), (28, [(4, 47), (14, 48)]), (30, [(11, 24), (14, 25)]), (30, [(16, 15), (14, 16)])],
    24: [(30, [(6, 117), (4, 118)]), (28, [(6, 45), (14, 46)]), (30, [(11, 24), (16, 25)]), (30, [(30, 16), (2, 17)])],
    25: [(26, [(8, 106), (4, 107)]), (28, [(8, 47), (13, 48)]), (30, [(7, 24), (22, 25)]), (30, [(22, 15), (13, 16)])],
    26: [(28, [(10, 114), (2, 115)]), (28, [(19, 46), (4, 47)]), (28, [(28, 22), (6, 23)]), (30, [(33, 16), (4, 17)])],
    27: [(30, [(8, 122), (4, 123)]), (28, [(22, 45), (3, 46)]), (30, [(8, 23), (26, 24)]), (30, [(12, 15), (28, 16)])],
    28: [(30, [(3, 117), (10, 118)]), (28, [(3, 45), (23, 46)]), (30, [(4, 24), (31, 25)]), (30, [(11, 15), (31, 16)])],
    29: [(30, [(7, 116), (7, 117)]), (28, [(21, 45), (7, 46)]), (30, [(1, 23), (37, 24)]), (30, [(19, 15), (26, 16)])],
    30: [(30, [(5, 115), (10, 116)]), (28, [(19, 47), (10, 48)]), (30, [(15, 24), (25, 25)]), (30, [(23, 15), (25, 16)])],
    31: [(30, [(13, 115), (3, 116)]), (28, [(2, 46), (29, 47)]), (30, [(42, 24), (1, 25)]), (30, [(23, 15), (28, 16)])],
    32: [(30, [(17, 115)]), (28, [(10, 46), (23, 47)]), (30, [(10, 24), (35, 25)]), (30, [(19, 15), (35, 16)])],
    33: [(30, [(17, 115), (1, 116)]), (28, [(14, 46), (21, 47)]), (30, [(29, 24), (19, 25)]), (30, [(11, 15), (46, 16)])],
    34: [(30, [(13, 115), (6, 116)]), (28, [(14, 46), (23, 47)]), (30, [(44, 24), (7, 25)]), (30, [(59, 16), (1, 17)])],
    35: [(30, [(12, 121), (7, 122)]), (28, [(12, 47), (26, 48)]), (30, [(39, 24), (14, 25)]), (30, [(22, 15), (41, 16)])],
    36: [(30, [(6, 121), (14, 122)]), (28, [(6, 47), (34, 48)]), (30, [(46, 24), (10, 25)]), (30, [(2, 15), (64, 16)])],
    37: [(30, [(17, 122), (4, 123)]), (28, [(29, 46), (14, 47)]), (30, [(49, 24), (10, 25)]), (30, [(24, 15), (46, 16)])],
    38: [(30, [(4, 122), (18, 123)]), (28, [(13, 46), (32, 47)]), (30, [(48, 24), (14, 25)]), (30, [(42, 15), (32, 16)])],
    39: [(30, [(20, 117), (4, 118)]), (28, [(40, 47), (7, 48)]), (30, [(43, 24), (22, 25)]), (30, [(10, 15), (67, 16)])],
    40: [(30, [(19, 118), (6, 119)]), (28, [(18, 47), (31, 48)]), (30, [(34, 24), (34, 25)]), (30, [(20, 15), (61, 16)])],
}
EC_LEVELS = {"L": 0, "M": 1, "Q": 2, "H": 3}
_EC_FORMAT_BITS = {"L": 0b01, "M": 0b00, "Q": 0b11, "H": 0b10}

_ALIGN = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
    7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50], 11: [6, 30, 54],
    12: [6, 32, 58], 13: [6, 34, 62], 14: [6, 26, 46, 66], 15: [6, 26, 48, 70],
    16: [6, 26, 50, 74], 17: [6, 30, 54, 78], 18: [6, 30, 56, 82], 19: [6, 30, 58, 86],
    20: [6, 34, 62, 90], 21: [6, 28, 50, 72, 94], 22: [6, 26, 50, 74, 98],
    23: [6, 30, 54, 78, 102], 24: [6, 28, 54, 80, 106], 25: [6, 32, 58, 84, 110],
    26: [6, 30, 58, 86, 114], 27: [6, 34, 62, 90, 118], 28: [6, 26, 50, 74, 98, 122],
    29: [6, 30, 54, 78, 102, 126], 30: [6, 26, 52, 78, 104, 130], 31: [6, 30, 56, 82, 108, 134],
    32: [6, 34, 60, 86, 112, 138], 33: [6, 30, 58, 86, 114, 142], 34: [6, 34, 62, 90, 118, 146],
    35: [6, 30, 54, 78, 102, 126, 150], 36: [6, 24, 50, 76, 102, 128, 154],
    37: [6, 28, 54, 80, 106, 132, 158], 38: [6, 32, 58, 84, 110, 136, 162],
    39: [6, 26, 54, 82, 110, 138, 166], 40: [6, 30, 58, 86, 114, 142, 170],
}


def data_capacity_codewords(version, ec):
    ec_per_block, groups = _EC_TABLE[version][EC_LEVELS[ec]]
    return sum(c * d for c, d in groups)


def byte_capacity(version, ec):
    bits = data_capacity_codewords(version, ec) * 8
    bits -= 4 + (8 if version <= 9 else 16)
    return bits // 8


# ---------------------------------------------------------------- encoding
def _choose_version(n, ec, min_version=1):
    for v in range(max(1, min_version), 41):
        if byte_capacity(v, ec) >= n:
            return v
    raise ValueError(f"payload of {n} bytes exceeds QR capacity at level {ec} "
                     f"(max {byte_capacity(40, ec)} bytes)")


def _encode_data(data, version, ec):
    bits = []

    def put(val, n):
        for i in range(n - 1, -1, -1):
            bits.append((val >> i) & 1)

    put(0b0100, 4)
    put(len(data), 8 if version <= 9 else 16)
    for b in data:
        put(b, 8)
    cap = data_capacity_codewords(version, ec) * 8
    put(0, min(4, cap - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    cw = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = [0xEC, 0x11]
    i = 0
    while len(cw) < cap // 8:
        cw.append(pad[i % 2])
        i += 1
    return cw


def _interleave(cw, version, ec):
    ec_per_block, groups = _EC_TABLE[version][EC_LEVELS[ec]]
    blocks, ecblocks = [], []
    pos = 0
    for count, dpb in groups:
        for _ in range(count):
            blk = cw[pos:pos + dpb]
            pos += dpb
            blocks.append(blk)
            ecblocks.append(rs_encode(blk, ec_per_block))
    out = []
    for i in range(max(len(b) for b in blocks)):
        for b in blocks:
            if i < len(b):
                out.append(b[i])
    for i in range(ec_per_block):
        for b in ecblocks:
            out.append(b[i])
    return out


class QR:
    def __init__(self, version):
        self.version = version
        self.size = version * 4 + 17
        self.m = [[0] * self.size for _ in range(self.size)]
        self.f = [[False] * self.size for _ in range(self.size)]  # function modules

    def _set(self, x, y, dark):
        self.m[y][x] = 1 if dark else 0
        self.f[y][x] = True

    def draw_function_patterns(self):
        s = self.size
        for i in range(s):
            self._set(6, i, i % 2 == 0)
            self._set(i, 6, i % 2 == 0)
        for (cx, cy) in [(3, 3), (s - 4, 3), (3, s - 4)]:
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < s and 0 <= y < s:
                        d = max(abs(dx), abs(dy))
                        self._set(x, y, d != 2 and d != 4)
        pos = _ALIGN[self.version]
        n = len(pos)
        for i in range(n):
            for j in range(n):
                if (i == 0 and j == 0) or (i == 0 and j == n - 1) or (i == n - 1 and j == 0):
                    continue
                cx, cy = pos[i], pos[j]
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self._set(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
        self.draw_format(0, "M", reserve_only=True)
        if self.version >= 7:
            self.draw_version()

    def draw_format(self, mask, ec, reserve_only=False):
        s = self.size
        data = (_EC_FORMAT_BITS[ec] << 3) | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = ((data << 10) | rem) ^ 0x5412
        bit = lambda i: ((bits >> i) & 1) == 1
        for i in range(6):
            self._set(8, i, bit(i))
        self._set(8, 7, bit(6))
        self._set(8, 8, bit(7))
        self._set(7, 8, bit(8))
        for i in range(9, 15):
            self._set(14 - i, 8, bit(i))
        for i in range(8):
            self._set(s - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self._set(8, s - 15 + i, bit(i))
        self._set(8, s - 8, True)

    def draw_version(self):
        s = self.size
        rem = self.version
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        bits = (self.version << 12) | rem
        for i in range(18):
            b = ((bits >> i) & 1) == 1
            a, c = s - 11 + i % 3, i // 3
            self._set(a, c, b)
            self._set(c, a, b)

    def draw_codewords(self, data):
        s = self.size
        i = 0
        total = len(data) * 8
        right = s - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(s):
                for j in range(2):
                    x = right - j
                    upward = ((right + 1) & 2) == 0
                    y = s - 1 - vert if upward else vert
                    if not self.f[y][x] and i < total:
                        self.m[y][x] = (data[i >> 3] >> (7 - (i & 7))) & 1
                        i += 1
            right -= 2

    @staticmethod
    def _mask_fn(k, x, y):
        if k == 0: return (x + y) % 2 == 0
        if k == 1: return y % 2 == 0
        if k == 2: return x % 3 == 0
        if k == 3: return (x + y) % 3 == 0
        if k == 4: return (x // 3 + y // 2) % 2 == 0
        if k == 5: return x * y % 2 + x * y % 3 == 0
        if k == 6: return (x * y % 2 + x * y % 3) % 2 == 0
        return ((x + y) % 2 + x * y % 3) % 2 == 0

    def apply_mask(self, k):
        for y in range(self.size):
            for x in range(self.size):
                if not self.f[y][x] and self._mask_fn(k, x, y):
                    self.m[y][x] ^= 1

    def penalty(self):
        s = self.size
        m = self.m
        p = 0
        lines = [row[:] for row in m] + [[m[y][x] for y in range(s)] for x in range(s)]
        for line in lines:
            run = 1
            for i in range(1, s):
                if line[i] == line[i - 1]:
                    run += 1
                else:
                    if run >= 5:
                        p += 3 + run - 5
                    run = 1
            if run >= 5:
                p += 3 + run - 5
            txt = "".join(map(str, line))
            p += 40 * (txt.count("10111010000") + txt.count("00001011101"))
        for y in range(s - 1):
            for x in range(s - 1):
                if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                    p += 3
        dark = sum(sum(r) for r in m)
        total = s * s
        k = (abs(dark * 20 - total * 10) + total - 1) // total - 1
        p += k * 10
        return p


def encode(data, ec="M", min_version=1, mask=None):
    """Encode bytes into a QR matrix. Returns (matrix, version, mask)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    ec = ec.upper()
    if ec not in EC_LEVELS:
        raise ValueError("ec must be one of L, M, Q, H")
    version = _choose_version(len(data), ec, min_version)
    cw = _interleave(_encode_data(data, version, ec), version, ec)
    best = None
    masks = range(8) if mask is None else [mask]
    for k in masks:
        q = QR(version)
        q.draw_function_patterns()
        q.draw_codewords(cw)
        q.apply_mask(k)
        q.draw_format(k, ec)
        pen = q.penalty()
        if best is None or pen < best[0]:
            best = (pen, k, q)
    return best[2].m, version, best[1]


# ---------------------------------------------------------------- rendering
def to_svg(matrix, scale=8, border=4):
    s = len(matrix)
    dim = (s + 2 * border) * scale
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" width="{dim}" height="{dim}" shape-rendering="crispEdges">',
             f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>']
    d = []
    for y in range(s):
        for x in range(s):
            if matrix[y][x]:
                d.append(f"M{(x + border) * scale},{(y + border) * scale}h{scale}v{scale}h-{scale}z")
    parts.append(f'<path d="{"".join(d)}" fill="#000000"/></svg>')
    return "".join(parts)


def to_png(matrix, path, scale=8, border=4):
    from PIL import Image
    s = len(matrix)
    dim = (s + 2 * border) * scale
    img = Image.new("L", (dim, dim), 255)
    px = img.load()
    for y in range(s):
        for x in range(s):
            if matrix[y][x]:
                for yy in range((y + border) * scale, (y + border + 1) * scale):
                    for xx in range((x + border) * scale, (x + border + 1) * scale):
                        px[xx, yy] = 0
    img.save(path)


# ---------------------------------------------------------------- decoding
def _png_gray(path):
    from PIL import Image
    img = Image.open(path).convert("L")
    w, h = img.size
    return w, h, list(img.getdata())


def _binarize(vals):
    lo, hi = min(vals), max(vals)
    thr = (lo + hi) / 2
    return [1 if v < thr else 0 for v in vals]


def _find_finders(bw, w, h):
    """Return candidate finder centres (x, y, module) from row/column ratio scans."""
    cands = []

    def check(runs):
        total = sum(runs)
        if total < 7:
            return None
        mod = total / 7.0
        var = mod / 2.0
        exp = [1, 1, 3, 1, 1]
        for r, e in zip(runs, exp):
            if abs(r - e * mod) > var * e * (1.0 if e == 1 else 0.67):
                return None
        return mod

    rows = {}
    for y in range(h):
        row = bw[y * w:(y + 1) * w]
        runs, colors = [], []
        cur, cnt = row[0], 0
        for v in row:
            if v == cur:
                cnt += 1
            else:
                runs.append(cnt); colors.append(cur); cur, cnt = v, 0
                cnt = 1
        runs.append(cnt); colors.append(cur)
        # runs: look at 5 consecutive starting with dark
        x0 = 0
        for i in range(len(runs)):
            if colors[i] == 1 and i + 4 < len(runs):
                m = check(runs[i:i + 5])
                if m:
                    cx = x0 + runs[i] + runs[i + 1] + runs[i + 2] / 2.0
                    rows.setdefault(round(cx / 2), []).append((cx, y, m))
            x0 += runs[i]
    # cluster row hits by proximity and verify vertically
    pts = [p for lst in rows.values() for p in lst]
    clusters = []
    for cx, y, m in pts:
        for c in clusters:
            if abs(c[0] - cx) < m * 2 and abs(c[3] - y) < m * 3:
                n = c[4]
                c[0] = (c[0] * n + cx) / (n + 1)
                c[1] = (c[1] * n + y) / (n + 1)
                c[2] = (c[2] * n + m) / (n + 1)
                c[3] = y
                c[4] = n + 1
                break
        else:
            clusters.append([cx, y, m, y, 1])
    out = []
    for cx, cy, m, _, n in clusters:
        if n < 3:
            continue
        # vertical cross-check
        xi = int(round(cx))
        col = [bw[y * w + xi] for y in range(h)]
        runs, colors = [], []
        cur = col[0]; cnt = 0
        for v in col:
            if v == cur:
                cnt += 1
            else:
                runs.append(cnt); colors.append(cur); cur = v; cnt = 1
        runs.append(cnt); colors.append(cur)
        ok = False
        y0 = 0
        for i in range(len(runs)):
            if colors[i] == 1 and i + 4 < len(runs):
                mm = check(runs[i:i + 5])
                if mm:
                    ccy = y0 + runs[i] + runs[i + 1] + runs[i + 2] / 2.0
                    if abs(ccy - cy) < m * 3:
                        ok = True
                        cy = ccy
            y0 += runs[i]
        if ok:
            out.append((cx, cy, m))
    return out


def _sample(bw, w, h, ox, oy, ux, uy, vx, vy, i, j):
    x = int(round(ox + ux * i + vx * j))
    y = int(round(oy + uy * i + vy * j))
    if 0 <= x < w and 0 <= y < h:
        return bw[y * w + x]
    return 0


def decode_image(path):
    """Decode a clean QR PNG/JPEG into its byte payload. Raises ValueError."""
    w, h, vals = _png_gray(path)
    bw = _binarize(vals)
    cands = _find_finders(bw, w, h)
    if len(cands) < 3:
        raise ValueError(f"could not find 3 finder patterns (found {len(cands)}); "
                         "use a clear, unrotated image or pass the scanned text instead")
    # pick the three with similar module size, choose arrangement
    cands.sort(key=lambda c: c[2])
    best = None
    from itertools import combinations, permutations
    for trio in combinations(cands, 3):
        mods = [c[2] for c in trio]
        if max(mods) / min(mods) > 1.5:
            continue
        for perm in permutations(trio):
            tl, tr, bl = perm
            ax, ay = tr[0] - tl[0], tr[1] - tl[1]
            bx, by = bl[0] - tl[0], bl[1] - tl[1]
            la, lb = (ax * ax + ay * ay) ** .5, (bx * bx + by * by) ** .5
            if la == 0 or lb == 0 or abs(la - lb) / max(la, lb) > 0.15:
                continue
            cosang = (ax * bx + ay * by) / (la * lb)
            if abs(cosang) > 0.2:
                continue
            # tr should be to the right / clockwise of bl
            if ax * by - ay * bx <= 0:
                continue
            score = abs(la - lb) + abs(cosang) * 10
            if best is None or score < best[0]:
                best = (score, tl, tr, bl, (la + lb) / 2)
    if best is None:
        raise ValueError("finder patterns are not in a square arrangement (rotated or skewed image?)")
    if best is None:
        tl = tr = bl = None
        version = 1
    else:
        _, tl, tr, bl, dist = best
        mod = (tl[2] + tr[2] + bl[2]) / 3
        n_est = dist / mod + 7
        version = int(round((n_est - 17) / 4))
    version = min(40, max(1, version))
    errors = []
    # 1) Bounding-box geometry: exact for clean, axis-aligned images with a quiet zone.
    xs = [i % w for i, b in enumerate(bw) if b]
    ys = [i // w for i, b in enumerate(bw) if b]
    if xs:
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        bw_px, bh_px = x1 - x0 + 1, y1 - y0 + 1
        if abs(bw_px - bh_px) <= 0.05 * max(bw_px, bh_px) + 2:
            est_mod = bw_px / (version * 4 + 17)
            vb = int(round(((bw_px / est_mod) - 17) / 4)) if est_mod else version
            order = [version] + [x for x in range(1, 41) if x != version]
            for vv in order:
                sz = vv * 4 + 17
                mw, mh = bw_px / sz, bh_px / sz
                m = []
                for j in range(sz):
                    y = int(y0 + (j + 0.5) * mh)
                    m.append([bw[y * w + int(x0 + (i + 0.5) * mw)] if 0 <= int(x0 + (i + 0.5) * mw) < w else 0
                              for i in range(sz)])
                # sanity: three finder centres must be dark, and the quiet zone light
                if not (m[3][3] and m[3][sz - 4] and m[sz - 4][3]):
                    continue
                try:
                    return _decode_matrix(m, vv)
                except Exception as e:  # try next version
                    errors.append(str(e))
    # 2) Finder-pattern geometry (slight rotation tolerated), estimated version +/- 1.
    for vv in ((version, version + 1, version - 1) if tl is not None else ()):
        if not 1 <= vv <= 40:
            continue
        sz = vv * 4 + 17
        span = sz - 7
        ux, uy = (tr[0] - tl[0]) / span, (tr[1] - tl[1]) / span
        vx, vy = (bl[0] - tl[0]) / span, (bl[1] - tl[1]) / span
        ox, oy = tl[0] - ux * 3 - vx * 3, tl[1] - uy * 3 - vy * 3
        m = [[_sample(bw, w, h, ox, oy, ux, uy, vx, vy, i, j) for i in range(sz)] for j in range(sz)]
        try:
            return _decode_matrix(m, vv)
        except Exception as e:
            errors.append(str(e))
    raise ValueError("QR decode failed (" + (errors[0] if errors else "unknown") +
                     "); use a clear, unrotated image or pass the scanned text instead")


def _format_decode(m, size):
    bits1 = []
    for i in range(6):
        bits1.append(m[i][8])
    bits1.append(m[7][8]); bits1.append(m[8][8]); bits1.append(m[8][7])
    for i in range(9, 15):
        bits1.append(m[8][14 - i])
    bits2 = []
    for i in range(8):
        bits2.append(m[8][size - 1 - i])
    for i in range(8, 15):
        bits2.append(m[size - 15 + i][8])
    best = None
    for ec_i, mask in [(e, k) for e in range(4) for k in range(8)]:
        data = (ec_i << 3) | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        code = ((data << 10) | rem) ^ 0x5412
        for bits in (bits1, bits2):
            val = 0
            for i, b in enumerate(bits):
                val |= b << i
            d = bin(val ^ code).count("1")
            if best is None or d < best[0]:
                best = (d, ec_i, mask)
    if best[0] > 3:
        raise ValueError("format information unreadable")
    ec = {v: k for k, v in _EC_FORMAT_BITS.items()}[best[1]]
    return ec, best[2]


def _decode_matrix(m, version):
    size = version * 4 + 17
    ec, mask = _format_decode(m, size)
    # function map
    q = QR(version)
    q.draw_function_patterns()
    f = q.f
    bits = []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                upward = ((right + 1) & 2) == 0
                y = size - 1 - vert if upward else vert
                if not f[y][x]:
                    b = m[y][x]
                    if QR._mask_fn(mask, x, y):
                        b ^= 1
                    bits.append(b)
        right -= 2
    cw = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) - 7, 8)]
    ec_per_block, groups = _EC_TABLE[version][EC_LEVELS[ec]]
    sizes = []
    for count, dpb in groups:
        sizes += [dpb] * count
    nb = len(sizes)
    total_data = sum(sizes)
    total_cw = total_data + ec_per_block * nb
    cw = cw[:total_cw]
    blocks = [[] for _ in range(nb)]
    idx = 0
    for i in range(max(sizes)):
        for b in range(nb):
            if i < sizes[b]:
                blocks[b].append(cw[idx]); idx += 1
    ecs = [[] for _ in range(nb)]
    for i in range(ec_per_block):
        for b in range(nb):
            ecs[b].append(cw[idx]); idx += 1
    data = []
    for b in range(nb):
        data += rs_decode(blocks[b] + ecs[b], ec_per_block)
    # parse bitstream, byte mode (also accept alphanumeric/numeric? byte only)
    bs = []
    for c in data:
        for i in range(7, -1, -1):
            bs.append((c >> i) & 1)
    pos = 0

    def get(n):
        nonlocal pos
        v = 0
        for _ in range(n):
            if pos >= len(bs):
                raise ValueError("truncated data")
            v = (v << 1) | bs[pos]
            pos += 1
        return v

    out = bytearray()
    while pos + 4 <= len(bs):
        mode = get(4)
        if mode == 0:
            break
        if mode == 0b0100:
            ln = get(8 if version <= 9 else 16)
            for _ in range(ln):
                out.append(get(8))
        else:
            raise ValueError(f"unsupported QR segment mode {mode:04b} (only byte mode is supported)")
    return bytes(out), {"version": version, "ec": ec, "mask": mask}
