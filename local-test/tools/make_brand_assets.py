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
    """知全分享图：电影感深绿 + 原版 logo（深底版）+ 保险经纪人助手 + 86 家/3,545 款。"""
    import subprocess
    import tempfile

    import numpy as np

    w, h = 1200, 630
    yy, xx = np.mgrid[0:h, 0:w].astype("float32")
    glow = np.exp(-(((xx - w / 2) / 580) ** 2 + ((yy - 270) / 340) ** 2))
    vig = 1 - 0.45 * np.clip(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2 - 0.55, 0, 1)
    top = np.array([13, 38, 30], "float32"); bot = np.array([7, 24, 19], "float32")
    base = top[None, None, :] + (bot - top)[None, None, :] * (yy / h)[:, :, None]
    base += glow[:, :, None] * np.array([26, 34, 22], "float32")[None, None, :]
    img = Image.fromarray(np.clip(base * vig[:, :, None], 0, 255).astype("uint8")).convert("RGBA")

    with tempfile.TemporaryDirectory() as tmp:
        svg = (WEB / "brand/logo-horizontal-on-dark.svg").read_text()
        big = Path(tmp) / "logo-big.svg"
        big.write_text(svg.replace("<svg ", '<svg width="8800" height="5600" ', 1))
        raw = Path(tmp) / "logo.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(big),
                        "-vf", "scale=2400:-1:flags=lanczos", str(raw)], check=True)
        logo = Image.open(raw).convert("RGBA")
    bbox = logo.getchannel("A").getbbox()
    if bbox:
        logo = logo.crop(bbox)
    width = 460
    shown = logo.resize((width, int(logo.height * width / logo.width)), Image.LANCZOS)
    x, y = (w - width) // 2, 96
    img.alpha_composite(shown, (x, y))

    draw = ImageDraw.Draw(img)
    sans = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    # slogan 字距展开
    text, fnt, spacing = "保险经纪人助手", ImageFont.truetype(sans, 40), 18
    widths = [draw.textlength(c, font=fnt) for c in text]
    total = sum(widths) + spacing * (len(text) - 1)
    cx, sy = (w - total) / 2, y + shown.height + 44
    for c, cw in zip(text, widths):
        draw.text((cx, sy), c, font=fnt, fill=(232, 226, 210, 255))
        cx += cw + spacing
    draw.rectangle(((w - 140) // 2, sy + 74, (w + 140) // 2, sy + 77), fill=GOLD + (255,))
    stats = "86 家保险公司 · 3,545 款产品条款"
    sfnt = ImageFont.truetype(sans, 32)
    draw.text(((w - draw.textlength(stats, font=sfnt)) / 2, sy + 104), stats,
              font=sfnt, fill=(201, 164, 92, 255))
    return img.convert("RGB")


def main() -> None:
    WEB.mkdir(parents=True, exist_ok=True)
    seal(180).save(WEB / "apple-touch-icon.png", "PNG")
    og().save(WEB / "og.png", "PNG")
    seal(32).save(WEB / "favicon.ico", format="ICO", sizes=[(16, 16), (32, 32)])


if __name__ == "__main__":
    main()
