"""画出站点图标和分享图。需要 Pillow，只在改视觉时运行，运行结果提交到 web/。

    python3 -m pip install pillow
    python3 tools/make_brand_assets.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
FONT = Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")
PINE = (23, 53, 44)
GOLD = (201, 164, 92)
PAPER = (244, 241, 234)
INK = (24, 34, 30)
MUTED = (57, 68, 63)


def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT), size)


def seal(size: int) -> Image.Image:
    img = Image.new("RGB", (size, size), PINE)
    draw = ImageDraw.Draw(img)
    inset = max(2, size // 16)
    draw.rounded_rectangle((inset, inset, size - 1 - inset, size - 1 - inset), radius=max(2, size // 10), outline=GOLD, width=max(1, size // 32))
    glyph = font(int(size * 0.62))
    draw.text((size / 2, size / 2 + size * 0.02), "衡", font=glyph, fill=GOLD, anchor="mm")
    return img


def og() -> Image.Image:
    img = Image.new("RGB", (1200, 630), PAPER)
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 428, 630), fill=PINE)
    mark = seal(220)
    img.paste(mark, (104, 205))
    draw.text((500, 150), "保险经纪人助理", font=font(28), fill=GOLD)
    draw.text((500, 210), "知全", font=font(92), fill=PINE)
    draw.text((500, 340), "查询公开条款，测算保障缺口", font=font(36), fill=INK)
    draw.text((500, 430), "寿险 / 年金 / 重疾 / 医疗 / 意外", font=font(28), fill=MUTED)
    draw.text((500, 520), "示例与测算仅供参考，不构成投保建议", font=font(24), fill=MUTED)
    return img


def main() -> None:
    WEB.mkdir(parents=True, exist_ok=True)
    seal(180).save(WEB / "apple-touch-icon.png", "PNG")
    og().save(WEB / "og.png", "PNG")
    seal(32).save(WEB / "favicon.ico", format="ICO", sizes=[(16, 16), (32, 32)])


if __name__ == "__main__":
    main()
