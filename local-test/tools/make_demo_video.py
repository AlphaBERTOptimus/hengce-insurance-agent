#!/usr/bin/env python3
"""Render the single feature-showcase video: compare/detail/tax/trust/scripts, then report/signing/logo finale."""
from pathlib import Path
import math
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
OUT = WEB / "media" / "demo-compare-30s.mp4"
POSTER = WEB / "media" / "demo-compare-poster.jpg"
W, H, FPS, DURATION = 1280, 720, 30, 46
PINE = (23, 53, 44)
CREAM = (244, 241, 234)
PAPER = (255, 254, 251)
GOLD = (201, 164, 92)
INK = (38, 48, 44)
MUTED = (101, 112, 106)
GREEN_BG = (227, 239, 232)
BLUE = (47, 95, 143)

SANS = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
SERIF = "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"


def font(size, serif=False):
    return ImageFont.truetype(SERIF if serif else SANS, size)


def wrap(draw, text, fnt, width):
    lines, line = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(line); line = ""; continue
        if draw.textlength(line + ch, font=fnt) > width and line:
            lines.append(line); line = ch
        else:
            line += ch
    if line:
        lines.append(line)
    return lines


def rounded(draw, box, radius, fill, outline=None, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def fit_image(path, size):
    return ImageOps.fit(Image.open(path).convert("RGB"), size, Image.LANCZOS)


def contain_image(path, size, bg=CREAM):
    im = Image.open(path).convert("RGB")
    im.thumbnail(size, Image.LANCZOS)
    canvas = Image.new("RGB", size, bg)
    canvas.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
    return canvas


def load_logo(tmp):
    raw = Path(tmp) / "logo.png"
    # Rasterise the vector at 4x so edges stay crisp (ffmpeg decodes SVG small).
    svg = (WEB / "brand/logo-horizontal-on-dark.svg").read_text()
    big = Path(tmp) / "logo-big.svg"
    big.write_text(svg.replace("<svg ", '<svg width="8800" height="5600" ', 1))
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-i", str(big),
        "-vf", "scale=2400:-1:flags=lanczos", str(raw),
    ], check=True)
    im = Image.open(raw).convert("RGBA")
    bbox = im.getchannel("A").getbbox()
    return im.crop(bbox) if bbox else im


def bubble(draw, x, y, width, who, text, mine=False, alpha=1.0):
    fnt, small = font(27), font(19)
    lines = wrap(draw, text, fnt, width - 44)
    height = 48 + len(lines) * 38
    fill = GREEN_BG if mine else PAPER
    outline = (190, 211, 198) if mine else (224, 218, 203)
    rounded(draw, (x, y, x + width, y + height), 20, fill, outline, 2)
    draw.text((x + 22, y + 14), who, font=small, fill=MUTED)
    yy = y + 45
    for line in lines:
        draw.text((x + 22, yy), line, font=fnt, fill=INK)
        yy += 38
    return height


def chat_frame(t, report):
    im = Image.new("RGB", (W, H), CREAM)
    d = ImageDraw.Draw(im)
    # Header fills the frame; no empty stage.
    d.rectangle((0, 0, W, 92), fill=PINE)
    d.text((48, 24), "知全 · 一句话出对比报告", font=font(34, True), fill=(241, 236, 223))
    d.text((1000, 31), "86 家 / 3,545 款", font=font(24), fill=(220, 226, 218))
    # Right report preview stays visible while the dialogue streams.
    rounded(d, (790, 122, 1232, 650), 22, PAPER, (224, 218, 203), 2)
    preview = report.resize((414, 278), Image.LANCZOS)
    im.paste(preview, (804, 150))
    d.text((820, 452), "完整对比报告", font=font(30, True), fill=PINE)
    d.text((820, 500), "KPI · 事实表 · 差异高亮", font=font(23), fill=MUTED)
    rounded(d, (820, 548, 1090, 600), 26, PINE)
    d.text((850, 559), "只列事实，不推荐", font=font(23), fill=(241, 236, 223))

    messages = [
        (0.4, "经纪人", "对比中英人寿爱守护C款和爱相伴（典藏版），生成产品对比报告", True),
        (4.2, "知全", "正在查条款库：两款都在 86 家 / 3,545 款内。", False),
        (8.0, "知全", "给付比例要点各 1 条，责任免除逐条标红。", False),
        (11.8, "知全", "差异高亮完成，结论页只陈述差异，不推荐。", False),
    ]
    rounded(d, (48, 642, 752, 696), 27, PAPER, (224, 218, 203), 2)
    d.text((76, 655), "一句话告诉知全…", font=font(23), fill=MUTED)
    rounded(d, (648, 650, 736, 688), 19, PINE)
    d.text((670, 655), "发送", font=font(22), fill=(241, 236, 223))
    y = 122
    for start, who, text, mine in messages:
        if t < start:
            # Typing indicator occupies the next bubble instead of blank space.
            rounded(d, (48, y, 300, y + 72), 20, PAPER, (224, 218, 203), 2)
            dots = "." * (1 + int(t * 3) % 3)
            d.text((76, y + 18), "知全正在整理" + dots, font=font(24), fill=MUTED)
            break
        x = 112 if mine else 48
        y += bubble(d, x, y, 640, who, text, mine) + 18
    return im


SEGMENTS = [
    ("产品对比报告", "对比中英人寿爱守护C款和爱相伴（典藏版），生成产品对比报告",
     ["正在查条款库：两款都在 86 家 / 3,545 款内，给付比例要点各 1 条。",
      "差异高亮完成，结论页只陈述差异，不推荐。"],
     "完整对比报告", "KPI · 事实表 · 差异高亮", "compare"),
    ("产品详情报告", "生成中英人寿爱守护C款重大疾病保险的产品详情报告",
     ["保障图解与时间轴生成中，责任免除逐条标红。",
      "同类均值按真实库实算，信托字段待核实已标注，不编造。"],
     "完整详情报告", "保障图解 · 免责标红 · 同类均值", "detail"),
    ("税优双额度测算", "应纳税所得额 50 万，个养缴满、税优 2400 有码，省多少税？",
     ["节税额按扣除前后税额相减，不用 14,400 乘边际税率。",
      "当年少缴 4,320 元；个养领取 3% 税单独列，不混算。"],
     "当年少缴 4,320 元", "扣除前后税额相减 · 领取 3% 单独列", None),
    ("保险金信托", "保险金信托门槛多少？和家族信托有什么区别？",
     ["对照表首批 7 家标来源：平安、招商信诺门槛查证 100 万元。",
      "其余 5 家待核实，不拿行业口径冒充；不推荐信托公司。"],
     "门槛查证 100 万元", "平安 · 招商信诺 · 其余待核实", None),
    ("话术库", "客户说太贵了怎么回？给我异议处理话术",
     ["「您说贵，我完全理解。先不看保费，看这笔钱买的是什么：万一收入中断，房贷和孩子教育每月还要照付。」",
      "「缺口还差 77 万元，保单每年 6,000 元，摊到每天约 16 元。预算紧先调保额，保障不断。」"],
     "照着说就行", "完整异议话术 · 发出前经纪人确认", None),
]
SEG_LEN = 7.2

def segment_frame(t, images):
    idx = min(4, int(t // SEG_LEN)); lt = t - idx * SEG_LEN
    name, ask, answers, rtitle, rtext, imgkey = SEGMENTS[idx]
    im = Image.new("RGB", (W, H), CREAM); d = ImageDraw.Draw(im)
    d.rectangle((0, 0, W, 92), fill=PINE)
    d.text((48, 24), f"知全 · {name}", font=font(34, True), fill=(241, 236, 223))
    for i in range(5):
        cx = 1010 + i * 44
        d.ellipse((cx, 34, cx + 24, 58), fill=GOLD if i == idx else (90, 120, 108))
    rounded(d, (790, 122, 1232, 650), 22, PAPER, (224, 218, 203), 2)
    if imgkey:
        im.paste(images[imgkey].resize((414, 278), Image.LANCZOS), (804, 150))
        ty = 452
    else:
        rounded(d, (820, 170, 1202, 400), 20, GREEN_BG)
        for j, line in enumerate(wrap(d, rtitle, font(40, True), 340)):
            d.text((850, 230 + j * 54), line, font=font(40, True), fill=PINE)
        ty = 452
    d.text((820, ty), rtitle, font=font(30, True), fill=PINE)
    for j, line in enumerate(wrap(d, rtext, font(23), 380)):
        d.text((820, ty + 48 + j * 32), line, font=font(23), fill=MUTED)
    rounded(d, (48, 642, 752, 696), 27, PAPER, (224, 218, 203), 2)
    d.text((76, 655), "一句话告诉知全…", font=font(23), fill=MUTED)
    rounded(d, (648, 650, 736, 688), 19, PINE)
    d.text((670, 655), "发送", font=font(22), fill=(241, 236, 223))
    msgs = [(0.3, "经纪人", ask, True), (2.4, "知全", answers[0], False), (4.6, "知全", answers[1], False)]
    y = 122
    for start, who, text, mine in msgs:
        if lt < start:
            rounded(d, (48, y, 300, y + 72), 20, PAPER, (224, 218, 203), 2)
            d.text((76, y + 18), "知全正在整理" + "." * (1 + int(lt * 3) % 3), font=font(24), fill=MUTED)
            break
        y += bubble(d, 112 if mine else 48, y, 640, who, text, mine) + 18
    return im


def report_frame(t, report):
    im = Image.new("RGB", (W, H), CREAM)
    # Slow push-in, whole report remains visible.
    scale = 1.0 + min(0.025, max(0, t - 36) * 0.004)
    size = (int(1180 * scale), int(648 * scale))
    shown = report.resize(size, Image.LANCZOS)
    im.paste(shown, ((W - size[0]) // 2, 28))
    d = ImageDraw.Draw(im)
    rounded(d, (430, 656, 850, 706), 25, PINE)
    d.text((492, 667), "完整报告 · 差异一目了然", font=font(24), fill=(241, 236, 223))
    return im


_SIGNING_BASE = None

def signing_frame(t, photo):
    # Gentle pan across a real advisor/client photo.
    global _SIGNING_BASE
    if _SIGNING_BASE is None:
        _SIGNING_BASE = fit_image(photo, (1420, 720))
    base = _SIGNING_BASE
    x = int(70 + min(55, max(0, t - 40) * 12))
    im = base.crop((x, 0, x + W, H))
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.rectangle((0, 520, W, H), fill=(15, 42, 34, 205))
    d.ellipse((58, 548, 126, 616), fill=GOLD)
    d.line((76, 582, 94, 600), fill=PINE, width=8)
    d.line((94, 600, 114, 564), fill=PINE, width=8)
    d.text((150, 544), "达成交易", font=font(40, True), fill=(255, 254, 251))
    d.text((152, 604), "经纪人确认方案，顺利签单", font=font(27), fill=(224, 232, 225))
    return Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")


_LOGO_BG = None

def _logo_bg():
    global _LOGO_BG
    if _LOGO_BG is not None:
        return _LOGO_BG
    # Cinematic deep-green gradient with a soft centre glow and vignette.
    import numpy as np
    yy, xx = np.mgrid[0:H, 0:W].astype("float32")
    glow = np.exp(-(((xx - W / 2) / 620) ** 2 + ((yy - 330) / 380) ** 2))
    vig = 1 - 0.45 * np.clip(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2 - 0.55, 0, 1)
    top = np.array([13, 38, 30], "float32"); bot = np.array([7, 24, 19], "float32")
    base = top[None, None, :] + (bot - top)[None, None, :] * (yy / H)[:, :, None]
    base += glow[:, :, None] * np.array([26, 34, 22], "float32")[None, None, :]
    _LOGO_BG = Image.fromarray(np.clip(base * vig[:, :, None], 0, 255).astype("uint8"))
    return _LOGO_BG


def logo_frame(logo, t=45.0):
    """Brand finale: logo slow push + fade-in, slogan tracking out, gold sweep, hold."""
    p = min(1.0, max(0.0, (t - 43.0) / 1.4))          # entrance progress
    ease = 1 - (1 - p) ** 3
    im = _logo_bg().copy().convert("RGBA")
    width = int(430 * (0.94 + 0.06 * ease))            # moderate size, slow push-in
    shown = logo.resize((width, int(logo.height * width / logo.width)), Image.LANCZOS)
    alpha = shown.getchannel("A").point(lambda a: int(a * ease))
    shown.putalpha(alpha)
    x, y = (W - width) // 2, 205
    im.alpha_composite(shown, (x, y))
    # Gold light sweeping once across the logo.
    sweep = min(1.0, max(0.0, (t - 43.7) / 1.1))
    if 0 < sweep < 1:
        import numpy as np
        band = Image.new("L", shown.size, 0)
        bd = ImageDraw.Draw(band)
        cx = int(shown.width * sweep)
        for dx in range(-70, 71, 4):
            bd.line((cx + dx, shown.height, cx + dx + 90, 0),
                    fill=int(120 * (1 - abs(dx) / 70)), width=4)
        mask = Image.composite(band, Image.new("L", shown.size, 0), alpha)
        gold = Image.new("RGBA", shown.size, (232, 199, 130, 0)); gold.putalpha(mask)
        im.alpha_composite(gold, (x, y))
    d = ImageDraw.Draw(im)
    # Slogan with letter-spacing expanding as it fades in.
    text, fnt = "保险经纪人助手", font(30)
    spacing = 6 + 16 * ease
    widths = [d.textlength(c, font=fnt) for c in text]
    total = sum(widths) + spacing * (len(text) - 1)
    cx = (W - total) / 2
    col = (232, 226, 210, int(255 * ease))
    for c, w in zip(text, widths):
        d.text((cx, y + shown.height + 42), c, font=fnt, fill=col)
        cx += w + spacing
    # Thin gold rule grows under the slogan, then everything holds.
    rule = int(120 * ease)
    d.rectangle(((W - rule) // 2, y + shown.height + 104, (W + rule) // 2,
                 y + shown.height + 107), fill=(201, 164, 92, int(255 * ease)))
    return im.convert("RGB")


def main():
    report = contain_image(WEB / "media/report-compare-preview.png", (1180, 648))
    images = {"compare": Image.open(WEB / "media/report-compare-preview.png").convert("RGB"),
              "detail": Image.open(WEB / "media/report-detail-preview.png").convert("RGB")}
    with tempfile.TemporaryDirectory() as tmp:
        logo = load_logo(tmp)
        proc = subprocess.Popen([
            "ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "22",
            "-preset", "medium", "-movflags", "+faststart", str(OUT),
        ], stdin=subprocess.PIPE)
        poster = None
        for i in range(FPS * DURATION):
            t = i / FPS
            if t < 36:
                frame = segment_frame(t, images)
            elif t < 40:
                frame = report_frame(t, report)
            elif t < 43:
                frame = signing_frame(t, WEB / "media/photo-handshake.webp")
            else:
                frame = logo_frame(logo, t)
            if abs(t - 6) < 0.5 / FPS:
                poster = frame.copy()
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        if proc.wait():
            raise SystemExit("ffmpeg failed")
        (poster or logo_frame(logo, 45.5)).save(POSTER, quality=88)


if __name__ == "__main__":
    main()
