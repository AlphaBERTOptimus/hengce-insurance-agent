"""自建字符图校验。答案只留在本进程内存，图片响应和 JSON 都不带答案。"""
from __future__ import annotations

import random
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
_lock = threading.Lock()
_live: dict[str, tuple[str, float, bytes]] = {}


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


def _purge(now: float) -> None:
    dead = [key for key, (_, exp, _) in _live.items() if exp < now]
    for key in dead:
        _live.pop(key, None)
    if len(_live) > 400:
        for key, _ in sorted(_live.items(), key=lambda item: item[1][1])[:100]:
            _live.pop(key, None)


def issue() -> tuple[str, str]:
    """返回 (题目编号, 图片地址)。答案不在返回值里。"""
    text = "".join(secrets.choice(ALPHABET) for _ in range(COUNT))
    png = _render(text, random.Random(secrets.randbits(64)))
    cid = secrets.token_urlsafe(12)
    now = time.monotonic()
    with _lock:
        _purge(now)
        _live[cid] = (text, now + TTL, png)
    return cid, f"/api/captcha/{cid}.png"


def png_of(cid: str) -> bytes | None:
    with _lock:
        item = _live.get(cid)
    if not item or item[1] < time.monotonic():
        return None
    return item[2]


def verify(cid: str, answer: str) -> bool:
    """一次性。答错、过期或重复使用都失败，题目随即作废。"""
    cid = (cid or "").strip()
    guess = "".join(ch for ch in (answer or "").upper() if ch.isalnum())
    with _lock:
        item = _live.pop(cid, None)
    if not item or item[1] < time.monotonic():
        return False
    return len(guess) == COUNT and secrets.compare_digest(item[0], guess)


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
