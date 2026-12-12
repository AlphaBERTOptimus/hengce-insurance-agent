"""问卷二维码。只在本进程里画，不请求外部服务。"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CAPTION = "微信扫码填写家庭问卷"
FILENAME = "zhiquan-questionnaire-qr.png"
_LOGO = Path(__file__).resolve().parents[2] / "web" / "brand" / "logo.png"
_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJKsc-Regular.otf",
)


def _cjk_font() -> Path:
    for raw in _FONT_CANDIDATES:
        path = Path(raw)
        if path.is_file():
            return path
    raise FileNotFoundError("缺少中文字体，无法生成问卷二维码。")

# ISO/IEC 18004 纠错级别 M。每项是 (块数, 块总码字, 块数据码字)，两组时第二组码字多 1。
_ECC_M = {
    1: ((1, 26, 16),),
    2: ((1, 44, 28),),
    3: ((1, 70, 44),),
    4: ((2, 50, 32),),
    5: ((2, 67, 43),),
    6: ((4, 43, 27),),
    7: ((4, 49, 31),),
    8: ((2, 60, 38), (2, 61, 39)),
    9: ((3, 58, 36), (2, 59, 37)),
    10: ((4, 69, 43), (1, 70, 44)),
    11: ((1, 80, 50), (4, 81, 51)),
    12: ((6, 58, 36), (2, 59, 37)),
}
_ALIGN = {
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
    10: (6, 28, 50),
    11: (6, 30, 54),
    12: (6, 32, 58),
}
# 纠错级别 M、掩码 0 到 7 的格式信息。
_FORMAT_M = (0x5412, 0x5125, 0x5E7C, 0x5B4B, 0x45F9, 0x40CE, 0x4F97, 0x4AA0)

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


def _mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs(data: list[int], nsym: int) -> list[int]:
    gen = [1]
    for i in range(nsym):
        nxt = [0] * (len(gen) + 1)
        for j, coeff in enumerate(gen):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _mul(coeff, _EXP[i])
        gen = nxt
    rem = [0] * nsym
    for value in data:
        factor = value ^ rem[0]
        rem = rem[1:] + [0]
        for i, coeff in enumerate(gen[1:]):
            rem[i] ^= _mul(coeff, factor)
    return rem


def _data_bytes(payload: bytes, version: int, capacity: int) -> list[int]:
    count_bits = 8 if version <= 9 else 16
    bits = [0, 1, 0, 0]
    length = len(payload)
    for shift in range(count_bits - 1, -1, -1):
        bits.append((length >> shift) & 1)
    for byte in payload:
        for shift in range(7, -1, -1):
            bits.append((byte >> shift) & 1)
    bits.extend([0, 0, 0, 0][: max(0, capacity * 8 - len(bits))])
    while len(bits) % 8:
        bits.append(0)
    out = []
    for i in range(0, len(bits), 8):
        value = 0
        for bit in bits[i:i + 8]:
            value = (value << 1) | bit
        out.append(value)
    pad_i = 0
    while len(out) < capacity:
        out.append(0xEC if pad_i % 2 == 0 else 0x11)
        pad_i += 1
    return out[:capacity]


def _blocks(data: list[int], version: int) -> list[int]:
    groups = _ECC_M[version]
    chunks = []
    offset = 0
    ecc = []
    for count, total, data_len in groups:
        nsym = total - data_len
        for _ in range(count):
            block = data[offset:offset + data_len]
            offset += data_len
            chunks.append(block)
            ecc.append(_rs(block, nsym))
    mixed = []
    longest = max(len(block) for block in chunks)
    for i in range(longest):
        for block in chunks:
            if i < len(block):
                mixed.append(block[i])
    for i in range(len(ecc[0])):
        for block in ecc:
            mixed.append(block[i])
    return mixed


def _mark(matrix, reserved, row: int, col: int, value: int) -> None:
    matrix[row][col] = value
    reserved[row][col] = True


def _finder(matrix, reserved, row: int, col: int) -> None:
    size = len(matrix)
    for y in range(-1, 8):
        for x in range(-1, 8):
            rr, cc = row + y, col + x
            if not (0 <= rr < size and 0 <= cc < size):
                continue
            edge = y in (-1, 7) or x in (-1, 7)
            outer = y in (0, 6) or x in (0, 6)
            core = 2 <= y <= 4 and 2 <= x <= 4
            _mark(matrix, reserved, rr, cc, 0 if edge else (1 if outer or core else 0))


def _align_at(matrix, reserved, cx: int, cy: int) -> None:
    if reserved[cy][cx]:
        return
    for y in range(-2, 3):
        for x in range(-2, 3):
            _mark(matrix, reserved, cy + y, cx + x, 1 if max(abs(x), abs(y)) != 1 else 0)


def _functions(version: int):
    size = version * 4 + 17
    matrix = [[0] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]
    _finder(matrix, reserved, 0, 0)
    _finder(matrix, reserved, 0, size - 7)
    _finder(matrix, reserved, size - 7, 0)
    for i in range(size):
        if not reserved[6][i]:
            _mark(matrix, reserved, 6, i, 1 if i % 2 == 0 else 0)
        if not reserved[i][6]:
            _mark(matrix, reserved, i, 6, 1 if i % 2 == 0 else 0)
    for cy in _ALIGN.get(version, ()):
        for cx in _ALIGN[version]:
            _align_at(matrix, reserved, cx, cy)
    _mark(matrix, reserved, size - 8, 8, 1)
    for i in range(9):
        reserved[8][i] = True
        reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True
    if version >= 7:
        for i in range(6):
            for k in range(3):
                reserved[size - 11 + k][i] = True
                reserved[i][size - 11 + k] = True
    return matrix, reserved


def _place(matrix, reserved, codewords: list[int]) -> None:
    bits = []
    for byte in codewords:
        for shift in range(7, -1, -1):
            bits.append((byte >> shift) & 1)
    size = len(matrix)
    index = 0
    for right in range(size - 1, 0, -2):
        if right <= 6:
            right -= 1
        for vertical in range(size):
            for z in (0, 1):
                col = right - z
                upwards = ((right & 2) == 0) ^ (col < 6)
                row = (size - 1 - vertical) if upwards else vertical
                if reserved[row][col]:
                    continue
                matrix[row][col] = bits[index] if index < len(bits) else 0
                index += 1


def _mask_hit(mask: int, row: int, col: int) -> bool:
    if mask == 0:
        return (row + col) % 2 == 0
    if mask == 1:
        return row % 2 == 0
    if mask == 2:
        return col % 3 == 0
    if mask == 3:
        return (row + col) % 3 == 0
    if mask == 4:
        return (row // 2 + col // 3) % 2 == 0
    if mask == 5:
        return (row * col) % 2 + (row * col) % 3 == 0
    if mask == 6:
        return ((row * col) % 2 + (row * col) % 3) % 2 == 0
    return ((row + col) % 2 + (row * col) % 3) % 2 == 0


def _apply_mask(matrix, reserved, mask: int) -> list[list[int]]:
    size = len(matrix)
    out = [[0] * size for _ in range(size)]
    for row in range(size):
        for col in range(size):
            value = matrix[row][col]
            if not reserved[row][col] and _mask_hit(mask, row, col):
                value ^= 1
            out[row][col] = value
    return out


def _format(matrix, mask: int) -> None:
    bits = _FORMAT_M[mask]
    size = len(matrix)
    voffset = 0
    hoffset = 0
    for i in range(8):
        vbit = (bits >> i) & 1
        hbit = (bits >> (14 - i)) & 1
        if i == 6:
            voffset = 1
            hoffset = 1
        matrix[i + voffset][8] = vbit
        matrix[8][i + hoffset] = hbit
        matrix[8][size - 1 - i] = vbit
        matrix[size - 1 - i][8] = hbit
    matrix[size - 8][8] = 1


def _version_bits(version: int) -> int:
    value = version << 12
    for bit in range(17, 11, -1):
        if value & (1 << bit):
            value ^= 0x1F25 << (bit - 12)
    return (version << 12) | (value & 0xFFF)


def _version(matrix, version: int) -> None:
    if version < 7:
        return
    info = _version_bits(version)
    size = len(matrix)
    for i in range(6):
        bit1 = (info >> (i * 3)) & 1
        bit2 = (info >> (i * 3 + 1)) & 1
        bit3 = (info >> (i * 3 + 2)) & 1
        matrix[size - 11][i] = bit1
        matrix[size - 10][i] = bit2
        matrix[size - 9][i] = bit3
        matrix[i][size - 11] = bit1
        matrix[i][size - 10] = bit2
        matrix[i][size - 9] = bit3


def _penalty(matrix) -> int:
    size = len(matrix)
    score = 0
    for row in matrix:
        run = 1
        for i in range(1, size):
            if row[i] == row[i - 1]:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run = 1
    for col in range(size):
        run = 1
        for row in range(1, size):
            if matrix[row][col] == matrix[row - 1][col]:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run = 1
    dark = sum(sum(row) for row in matrix)
    score += abs(dark * 100 // (size * size) - 50) // 5 * 10
    return score


def qr_matrix(text: str, mask: int | None = None) -> list[list[int]]:
    payload = text.encode("utf-8")
    version = 0
    capacity = 0
    for candidate, groups in _ECC_M.items():
        room = sum(count * data_len for count, _total, data_len in groups) * 8
        count_bits = 8 if candidate <= 9 else 16
        if room >= 4 + count_bits + len(payload) * 8:
            version = candidate
            capacity = sum(count * data_len for count, _total, data_len in groups)
            break
    if not version:
        raise ValueError("链接太长，放不进二维码。")
    codewords = _blocks(_data_bytes(payload, version, capacity), version)
    base, reserved = _functions(version)
    _place(base, reserved, codewords)
    chosen = range(8) if mask is None else (mask,)
    best = None
    best_score = 10 ** 9
    for item in chosen:
        drawn = _apply_mask(base, reserved, item)
        _format(drawn, item)
        _version(drawn, version)
        score = _penalty(drawn)
        if score < best_score:
            best = drawn
            best_score = score
    return best or []


def questionnaire_qr_png(url: str) -> bytes:
    matrix = qr_matrix(url)
    module = 8
    quiet = 4
    size = (len(matrix) + quiet * 2) * module
    qr = Image.new("RGB", (size, size), "white")
    draw = ImageDraw.Draw(qr)
    for row, line in enumerate(matrix):
        for col, bit in enumerate(line):
            if bit:
                x = (col + quiet) * module
                y = (row + quiet) * module
                draw.rectangle((x, y, x + module - 1, y + module - 1), fill="black")
    logo = Image.open(_LOGO).convert("RGBA")
    logo_h = 72
    logo_w = max(1, round(logo.width * logo_h / logo.height))
    logo = logo.resize((logo_w, logo_h), Image.Resampling.LANCZOS)
    font = ImageFont.truetype(str(_cjk_font()), 28)
    caption = CAPTION
    left, top, right, bottom = font.getbbox(caption)
    caption_w = right - left
    width = max(size, logo_w, caption_w) + 48
    height = 24 + logo_h + 16 + size + 16 + (bottom - top) + 24
    card = Image.new("RGB", (width, height), "white")
    card.paste(logo, ((width - logo_w) // 2, 24), logo)
    card.paste(qr, ((width - size) // 2, 24 + logo_h + 16))
    draw = ImageDraw.Draw(card)
    draw.text(((width - caption_w) // 2, 24 + logo_h + 16 + size + 16), caption, fill="#17352c", font=font)
    buf = BytesIO()
    card.save(buf, format="PNG")
    return buf.getvalue()
