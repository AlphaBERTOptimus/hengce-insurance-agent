"""自建字符图校验。

答案不放进 JSON，也不写进题目编号。题目编号是「到期时间.随机数.HMAC」，
HMAC 用服务端密钥盖住答案。进程重启后，只要密钥没变、题目还没过期，
提交的答案仍然能验过。图片字节只缓存在本进程里，重启后那张图的地址会 404，
已经显示在页面上的图不受影响。同一进程里一道题只能用一次；答错也作废。
"""
from __future__ import annotations

import hashlib
import hmac
import random
import re
import secrets
import struct
import threading
import time
import zlib

# 5 位宽、7 行高，左为高位。去掉 0/O、1/I/L。
_FONT = {
    "2": (0b11111, 0b00001, 0b00001, 0b11111, 0b10000, 0b10000, 0b11111),
    "3": (0b11111, 0b00001, 0b00001, 0b01110, 0b00001, 0b00001, 0b11111),
    "4": (0b10001, 0b10001, 0b10001, 0b11111, 0b00001, 0b00001, 0b00001),
    "5": (0b11111, 0b10000, 0b10000, 0b11110, 0b00001, 0b00001, 0b11110),
    "6": (0b01110, 0b10000, 0b10000, 0b11110, 0b10001, 0b10001, 0b01110),
    "7": (0b11111, 0b00001, 0b00010, 0b00100, 0b01000, 0b01000, 0b01000),
    "8": (0b01110, 0b10001, 0b10001, 0b01110, 0b10001, 0b10001, 0b01110),
    "9": (0b01110, 0b10001, 0b10001, 0b01111, 0b00001, 0b00001, 0b01110),
    "A": (0b01110, 0b10001, 0b10001, 0b11111, 0b10001, 0b10001, 0b10001),
    "B": (0b11110, 0b10001, 0b10001, 0b11110, 0b10001, 0b10001, 0b11110),
    "C": (0b01111, 0b10000, 0b10000, 0b10000, 0b10000, 0b10000, 0b01111),
    "D": (0b11110, 0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b11110),
    "E": (0b11111, 0b10000, 0b10000, 0b11110, 0b10000, 0b10000, 0b11111),
    "F": (0b11111, 0b10000, 0b10000, 0b11110, 0b10000, 0b10000, 0b10000),
    "G": (0b01111, 0b10000, 0b10000, 0b10011, 0b10001, 0b10001, 0b01111),
    "H": (0b10001, 0b10001, 0b10001, 0b11111, 0b10001, 0b10001, 0b10001),
    "J": (0b00111, 0b00010, 0b00010, 0b00010, 0b00010, 0b10010, 0b01100),
    "K": (0b10001, 0b10010, 0b10100, 0b11000, 0b10100, 0b10010, 0b10001),
    "M": (0b10001, 0b11011, 0b10101, 0b10101, 0b10001, 0b10001, 0b10001),
    "N": (0b10001, 0b11001, 0b10101, 0b10011, 0b10001, 0b10001, 0b10001),
    "P": (0b11110, 0b10001, 0b10001, 0b11110, 0b10000, 0b10000, 0b10000),
    "Q": (0b01110, 0b10001, 0b10001, 0b10001, 0b10101, 0b10010, 0b01101),
    "R": (0b11110, 0b10001, 0b10001, 0b11110, 0b10100, 0b10010, 0b10001),
    "S": (0b01111, 0b10000, 0b10000, 0b01110, 0b00001, 0b00001, 0b11110),
    "T": (0b11111, 0b00100, 0b00100, 0b00100, 0b00100, 0b00100, 0b00100),
    "U": (0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b01110),
    "V": (0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b01010, 0b00100),
    "W": (0b10001, 0b10001, 0b10001, 0b10101, 0b10101, 0b10101, 0b01010),
    "X": (0b10001, 0b10001, 0b01010, 0b00100, 0b01010, 0b10001, 0b10001),
    "Y": (0b10001, 0b10001, 0b01010, 0b00100, 0b00100, 0b00100, 0b00100),
    "Z": (0b11111, 0b00001, 0b00010, 0b00100, 0b01000, 0b10000, 0b11111),
}
ALPHABET = "".join(_FONT)
SCALE = 3
GAP = 6
PAD = 8
COUNT = 4
TTL = 300
INK = (23, 53, 44)
BG = (244, 241, 234)
_TOKEN = re.compile(r"(\d{10,12})\.([0-9a-f]{16})\.([0-9a-f]{64})")
_lock = threading.Lock()
_secret = b""
_images: dict[str, tuple[float, bytes]] = {}
_used: dict[str, float] = {}


def _png(width: int, height: int, rows: list[bytes]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + row for row in rows)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def _decode_png(data: bytes) -> list[list[tuple[int, int, int]]]:
    pos = 8
    width = height = 0
    idat = b""
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        tag = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        if tag == b"IHDR":
            width, height = struct.unpack(">II", chunk[:8])
        elif tag == b"IDAT":
            idat += chunk
        elif tag == b"IEND":
            break
        pos += 12 + length
    raw = zlib.decompress(idat)
    stride = width * 3
    rows = []
    src = 0
    for _ in range(height):
        src += 1
        row = raw[src:src + stride]
        src += stride
        rows.append([(row[i], row[i + 1], row[i + 2]) for i in range(0, stride, 3)])
    return rows


def _render(text: str, rng: random.Random) -> bytes:
    cw = 5 * SCALE
    width = PAD * 2 + COUNT * cw + (COUNT - 1) * GAP
    height = PAD * 2 + 7 * SCALE
    pix = [[BG for _ in range(width)] for _ in range(height)]
    for _ in range(width * height // 7):
        pix[rng.randrange(height)][rng.randrange(width)] = (rng.randrange(180, 230),) * 3
    for _ in range(4):
        y0 = rng.randrange(height)
        slope = rng.choice((-1, 1))
        tone = rng.randrange(150, 200)
        for x in range(width):
            yy = min(height - 1, max(0, y0 + slope * (x % 7) // 3))
            pix[yy][x] = (tone, tone, tone)
    for i, ch in enumerate(text):
        ox = PAD + i * (cw + GAP)
        oy = PAD
        glyph = _FONT[ch]
        for gy, bits in enumerate(glyph):
            for gx in range(5):
                if bits & (1 << (4 - gx)):
                    for dy in range(SCALE):
                        for dx in range(SCALE):
                            pix[oy + gy * SCALE + dy][ox + gx * SCALE + dx] = INK
    raw_rows = [b"".join(bytes(px) for px in row) for row in pix]
    return _png(width, height, raw_rows)


def configure(secret: str) -> None:
    """设置 HMAC 密钥。服务启动时调用；测试也可以直接调用。"""
    global _secret
    _secret = (secret or "").encode("utf-8")


def _mac(answer: str, exp: int, nonce: str) -> str:
    msg = f"{answer}|{exp}|{nonce}".encode("utf-8")
    return hmac.new(_secret, msg, hashlib.sha256).hexdigest()


def _parse(cid: str) -> tuple[int, str, str] | None:
    m = _TOKEN.fullmatch((cid or "").strip())
    if not m:
        return None
    return int(m.group(1)), m.group(2), m.group(3)


def _purge(now: float) -> None:
    dead_png = [key for key, item in _images.items() if item[0] < now]
    for key in dead_png:
        _images.pop(key, None)
    dead_used = [key for key, exp in _used.items() if exp < now]
    for key in dead_used:
        _used.pop(key, None)
    if len(_images) > 400:
        for key, _ in sorted(_images.items(), key=lambda item: item[1][0])[:100]:
            _images.pop(key, None)


def issue() -> tuple[str, str]:
    """返回 (题目编号, 图片地址)。答案不在返回值里，编号里也没有明文答案。"""
    if not _secret:
        configure(secrets.token_hex(32))
    text = "".join(secrets.choice(ALPHABET) for _ in range(COUNT))
    png = _render(text, random.Random(secrets.randbits(64)))
    exp = int(time.time()) + TTL
    nonce = secrets.token_hex(8)
    cid = f"{exp}.{nonce}.{_mac(text, exp, nonce)}"
    with _lock:
        _purge(time.time())
        _images[nonce] = (float(exp), png)
    return cid, f"/api/captcha/{cid}.png"


def png_of(cid: str) -> bytes | None:
    parsed = _parse(cid)
    if not parsed or parsed[0] < time.time():
        return None
    with _lock:
        item = _images.get(parsed[1])
    if not item or item[0] < time.time():
        return None
    return item[1]


def verify(cid: str, answer: str) -> bool:
    """签名和到期时间不依赖进程内存。同一进程里答错、过期或重复使用都失败。"""
    parsed = _parse(cid)
    if not parsed or not _secret:
        return False
    exp, nonce, sig = parsed
    now = time.time()
    if exp < now:
        return False
    guess = "".join(ch for ch in (answer or "").upper() if ch.isalnum())
    with _lock:
        _purge(now)
        if nonce in _used:
            return False
        _used[nonce] = float(exp)
        _images.pop(nonce, None)
    ok = len(guess) == COUNT and secrets.compare_digest(_mac(guess, exp, nonce), sig)
    return ok


def recognize(data: bytes) -> str:
    """测试用：按绘制规则把字符读回来。页面和接口不调用它。"""
    rows = _decode_png(data)
    cw = 5 * SCALE
    found = []
    for i in range(COUNT):
        ox = PAD + i * (cw + GAP)
        oy = PAD
        best, score = "2", -1
        for ch, glyph in _FONT.items():
            hit = 0
            for gy, bits in enumerate(glyph):
                for gx in range(5):
                    pixel = rows[oy + gy * SCALE + SCALE // 2][ox + gx * SCALE + SCALE // 2]
                    dark = pixel == INK
                    if dark == bool(bits & (1 << (4 - gx))):
                        hit += 1
            if hit > score:
                best, score = ch, hit
        found.append(best)
    return "".join(found)
