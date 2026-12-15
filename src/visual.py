"""竖屏画面生成 + 字幕烧录（PIL）。

无需外部素材库：用渐变背景 + 标题 + 分句字幕生成 1080x1920 画面，
保证离线可用。若 data/素材/ 存在图片，则随机取用作为背景。
"""
from __future__ import annotations

import random
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import config


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"[。！？!?\n]+", text)
    return [p.strip() for p in parts if p.strip()]


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = config.resolve_font(bold=bold)
    if path:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _gradient(w: int, h: int, seed: int) -> Image.Image:
    rnd = random.Random(seed)
    c1 = (18 + rnd.randint(0, 25), 18 + rnd.randint(0, 20), 40 + rnd.randint(0, 40))
    c2 = (60 + rnd.randint(0, 40), 30 + rnd.randint(0, 25), 90 + rnd.randint(0, 50))
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        t = y / max(h - 1, 1)
        r = int(c1[0] * (1 - t) + c2[0] * t)
        g = int(c1[1] * (1 - t) + c2[1] * t)
        b = int(c1[2] * (1 - t) + c2[2] * t)
        for x in range(w):
            px[x, y] = (r, g, b)
    return img


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    cur = ""
    for ch in text:
        trial = cur + ch
        if draw.textlength(trial, font=font) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


def render_frames(
    title: str, sentences: list[str], out_dir: Path, account: str = ""
) -> list[Path]:
    """每个分句渲染一张竖屏 PNG，字幕烧录在画面上。返回图片路径列表。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    w, h = config.VIDEO_WIDTH, config.VIDEO_HEIGHT
    title_font = _font(64, bold=True)
    body_font = _font(52)
    sub_font = _font(46, bold=True)
    frames: list[Path] = []

    for idx, sentence in enumerate(sentences):
        img = _gradient(w, h, seed=idx * 7 + 3)
        draw = ImageDraw.Draw(img)

        # 顶部标题
        title_lines = _wrap(draw, title, title_font, w - 120)[:3]
        y = 140
        for line in title_lines:
            draw.text((60, y), line, font=title_font, fill=(255, 224, 130))
            y += 82

        # 账号角标（身份强化·开篇画面层）：仅在首帧显示
        if account and idx == 0:
            acc_font = _font(40, bold=True)
            draw.text((60, 70), account, font=acc_font, fill=(150, 200, 255))
            draw.text((60, 112), "专注民俗科普", font=_font(28), fill=(180, 190, 215))

        # 中部装饰线
        divider_y = y + 40
        draw.line((60, divider_y, w - 60, divider_y), fill=(255, 224, 130), width=4)

        # 正文（当前分句）
        body_y = divider_y + 90
        body_lines = _wrap(draw, sentence, body_font, w - 120)[:8]
        for line in body_lines:
            draw.text((60, body_y), line, font=body_font, fill=(245, 245, 250))
            body_y += 76

        # 底部固定字幕条（烧录）
        bar_top = h - 300
        draw.rectangle((0, bar_top, w, h), fill=(0, 0, 0))
        sub_lines = _wrap(draw, sentence, sub_font, w - 80)[:3]
        sy = bar_top + 45
        for line in sub_lines:
            draw.text((40, sy), line, font=sub_font, fill=(255, 255, 255))
            sy += 68

        p = out_dir / f"frame_{idx:04d}.png"
        img.save(p)
        frames.append(p)
    return frames


def write_srt(sentences: list[str], durations: list[float], out_path: Path) -> None:
    """生成字幕文件（与烧录画面同步，供审核/复核）。"""
    def ts(t: float) -> str:
        ms = int(t * 1000)
        hh, ms = divmod(ms, 3600000)
        mm, ms = divmod(ms, 60000)
        ss, ms = divmod(ms, 1000)
        return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"

    lines = []
    t = 0.0
    for i, (s, d) in enumerate(zip(sentences, durations), start=1):
        lines.append(str(i))
        lines.append(f"{ts(t)} --> {ts(t + d)}")
        lines.append(s)
        lines.append("")
        t += d
    out_path.write_text("\n".join(lines), encoding="utf-8")
