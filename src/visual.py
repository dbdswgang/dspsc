"""16:9 横屏画面生成 + 美人篆字幕烧录（PIL）。

设计：
- 画幅由 config.ASPECT / config.VIDEO_WIDTH / VIDEO_HEIGHT 决定（默认 16:9 横屏 1920x1080）。
- 字幕与标题只使用「美人篆」字体；找不到字体时明确报错，不静默降级。
- 背景图优先取 config.BACKGROUND_DIR 下按文案关键词匹配的素材（用户自备，
  支持免费网站下载的图），无匹配素材时回退到程序生成的渐变底色。
"""
from __future__ import annotations

import random
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import config


class FontMissingError(RuntimeError):
    """找不到美人篆字体时抛出，禁止静默降级。"""


# 关键词 -> 背景素材子目录名。按文案命中数量选择最合适的主题背景。
# 用户把免费网站下载的图放进 data/素材/背景/<主题>/ 即可自动匹配。
BACKGROUND_THEMES: dict[str, list[str]] = {
    "节气历法": ["节气", "立春", "惊蛰", "春分", "清明", "谷雨", "立夏", "小满",
               "芒种", "夏至", "小暑", "大暑", "立秋", "处暑", "白露", "秋分",
               "寒露", "霜降", "立冬", "小雪", "大雪", "冬至", "小寒", "大寒",
               "农历", "二十四节气", "四时", "季节"],
    "出马民俗": ["出马", "仙家", "萨满", "东北", "堂口", "供奉", "香火", "民俗",
               "胡黄白柳", "保家仙", "巫", "萨满教", "跳神", "还愿"],
    "命理八字": ["八字", "命理", "五行", "生辰", "属相", "生肖", "天干", "地支",
               "大运", "流年", "八字", "命格", "富贵", "八字合婚"],
    "风水家居": ["风水", "方位", "阳宅", "阴宅", "财位", "格局", "朝向", "宅基地",
               "搬家", "镇宅", "门窗", "床头", "厨房"],
    "梦境解梦": ["梦", "解梦", "周公", "梦境", "预兆", "兆头", "梦见"],
    "易卦术数": ["易经", "八卦", "卦", "爻", "周易", "阴阳", "太极", "占卜",
               "六十四卦", "奇门", "术数"],
    "修身心性": ["修行", "静心", "心性", "因果", "福报", "善", "德", "修身",
               "积德", "静心", "心安", "放下", "执念"],
}

IMAGE_EXTS = ("*.jpg", "*.jpeg", "*.png", "*.JPG", "*.JPEG", "*.PNG",
              "*.webp", "*.WEBP", "*.bmp", "*.BMP")


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"[。！？!?\n]+", text)
    return [p.strip() for p in parts if p.strip()]


def load_seal_font(size: int) -> ImageFont.FreeTypeFont:
    """加载美人篆字体；找不到明确报错。"""
    path = config.resolve_seal_font()
    if not path:
        raise FontMissingError(
            "未找到美人篆字体：请在 data/字体/ 放入 Aa美人篆 字体文件，"
            "或设置环境变量 SHORTVIDEO_FONT_SEAL 指向字体文件。\n"
            "本项目不使用替代字体。"
        )
    try:
        return ImageFont.truetype(path, size)
    except OSError as exc:
        raise FontMissingError(f"美人篆字体加载失败：{path}\n{exc}") from exc


def _fallback_font(size: int):
    """仅用于角标/装饰小字等非字幕元素；字幕永不降级。"""
    p = config.resolve_font()
    if p:
        try:
            return ImageFont.truetype(p, size)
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


def pick_background(text: str) -> tuple[Path | None, str]:
    """根据文案内容匹配背景素材。

    返回 (图片路径或 None, 主题名)。匹配不到时返回 (None, "渐变底色")。
    """
    base = config.BACKGROUND_DIR
    if not base.exists():
        return None, "渐变底色"

    best_theme = None
    best_score = 0
    for theme, keywords in BACKGROUND_THEMES.items():
        score = sum(text.count(kw) for kw in keywords)
        if score > best_score:
            best_score, best_theme = score, theme
    if not best_theme or best_score == 0:
        return None, "渐变底色"

    def _images_in(folder: Path) -> list[Path]:
        found: list[Path] = []
        if folder.exists():
            for ext in IMAGE_EXTS:
                found.extend(p for p in folder.glob(ext) if p.is_file())
        return found

    # 优先用主题专属图；没有则用根目录通用图（标注为「通用」）
    themed = _images_in(base / best_theme)
    if themed:
        return random.choice(themed), best_theme
    general = _images_in(base)
    if general:
        return random.choice(general), "通用背景"
    return None, "渐变底色"


def _load_background(path: Path, w: int, h: int, seed: int) -> Image.Image:
    """载入背景图并裁剪铺满画幅，叠自适应暗色蒙版保证字幕可读。

    亮色背景（如金色莲花）自动加深蒙版，暗色背景保持原样，
    避免白字/金字与亮背景糊在一起。
    """
    img = Image.open(path).convert("RGB")
    iw, ih = img.size
    scale = max(w / iw, h / ih)
    nw, nh = int(iw * scale), int(ih * scale)
    img = img.resize((nw, nh), Image.LANCZOS)
    left, top = (nw - w) // 2, (nh - h) // 2
    img = img.crop((left, top, left + w, top + h))

    # 估算画面平均亮度：越亮，蒙版越深
    thumb = img.resize((32, 32))
    pixels = list(thumb.getdata())
    avg_lum = sum(0.299 * r + 0.587 * g + 0.114 * b for r, g, b in pixels) / len(pixels)
    extra = int(max(0, (avg_lum - 90)) * 0.9)  # 亮度>90 开始加深，最多约 150
    extra = min(extra, 150)

    # 暗化蒙版：顶部稍暗（标题）、底部更暗（字幕条上方），叠加亮度自适应增量
    overlay = Image.new("L", (w, h), 0)
    od = ImageDraw.Draw(overlay)
    for y in range(h):
        t = y / max(h - 1, 1)
        alpha = int(90 + 70 * t) + extra
        od.line((0, y, w, y), fill=min(alpha, 235))
    black = Image.new("RGB", (w, h), (0, 0, 0))
    return Image.composite(black, img, overlay)


def render_frames(
    title: str,
    sentences: list[str],
    out_dir: Path,
    account: str = "",
    topic: str = "",
    shot_images: list[Path | None] | None = None,
    bg_source_override: str = "",
) -> tuple[list[Path], str]:
    """每个分句渲染一张横屏 PNG，美人篆字幕烧录在画面上。

    shot_images：按分镜编号顺序排列的背景图列表（None 表示该镜回退）。
    必须保证 len(shot_images) == len(sentences)，画面帧 i 用 shot_images[i]，
    从而与字幕帧、视频片段严格对齐，合成不会乱序。

    返回 (图片路径列表, 背景来源描述)。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    w, h = config.VIDEO_WIDTH, config.VIDEO_HEIGHT
    is_landscape = w >= h

    # 字体：标题与字幕只用美人篆；角标等装饰小字用普通字体
    title_size = 76 if is_landscape else 64
    body_size = 62 if is_landscape else 52
    sub_size = 70 if is_landscape else 46
    title_font = load_seal_font(title_size)
    body_font = load_seal_font(body_size)
    sub_font = load_seal_font(sub_size)

    bg_path, bg_theme = pick_background(topic + "".join(sentences))
    fallback_source = f"{bg_theme}（{bg_path.name}）" if bg_path else "渐变底色"
    bg_source = bg_source_override or fallback_source

    frames: list[Path] = []
    for idx, sentence in enumerate(sentences):
        shot_img = shot_images[idx] if shot_images and idx < len(shot_images) else None
        if shot_img is not None and Path(shot_img).exists():
            img = _load_background(Path(shot_img), w, h, seed=idx)
        elif bg_path:
            img = _load_background(bg_path, w, h, seed=idx)
        else:
            img = _gradient(w, h, seed=idx * 7 + 3)
        draw = ImageDraw.Draw(img)

        if is_landscape:
            # ===== 16:9 横屏布局 =====
            # 顶部标题（左对齐）
            title_lines = _wrap(draw, title, title_font, w - 160)[:2]
            y = 70
            for line in title_lines:
                draw.text((90, y), line, font=title_font, fill=(255, 224, 130),
                          stroke_width=2, stroke_fill=(0, 0, 0))
                y += 96

            # 右上角账号角标（仅首帧）
            if account and idx == 0:
                acc_font = _fallback_font(38)
                tw = draw.textlength(account, font=acc_font)
                draw.text((w - 90 - tw, 70), account, font=acc_font,
                          fill=(150, 200, 255))
                tag = "专注民俗科普"
                tw2 = draw.textlength(tag, font=_fallback_font(26))
                draw.text((w - 90 - tw2, 122), tag, font=_fallback_font(26),
                          fill=(180, 190, 215))

            # 唯一字幕：中部偏下大字（美人篆，白色+深色描边，适应亮背景）
            # 不使用底部黑条，让背景图完整露出
            sub_lines = _wrap(draw, sentence, sub_font, w - 200)[:4]
            line_h = 92
            block_h = len(sub_lines) * line_h
            sy = int(h * 0.52) - block_h // 2  # 以画面 52% 高度为中心
            # 半透明深色衬底用独立 RGBA 图层叠加，保证亮背景上文字可读
            panel = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            pd = ImageDraw.Draw(panel)
            for line in sub_lines:
                lw = draw.textlength(line, font=sub_font)
                pad_x, pad_y = 28, 10
                pd.rounded_rectangle(
                    ((w - lw) / 2 - pad_x, sy - pad_y,
                     (w + lw) / 2 + pad_x, sy + 78 + pad_y),
                    radius=12, fill=(0, 0, 0, 130),
                )
                sy += line_h
            img = Image.alpha_composite(img.convert("RGBA"), panel).convert("RGB")
            draw = ImageDraw.Draw(img)
            sy = int(h * 0.52) - block_h // 2
            for line in sub_lines:
                lw = draw.textlength(line, font=sub_font)
                draw.text(((w - lw) / 2, sy), line, font=sub_font,
                          fill=(255, 255, 255), stroke_width=1, stroke_fill=(0, 0, 0))
                sy += line_h
        else:
            # ===== 9:16 竖屏布局（SHORTVIDEO_ASPECT=9:16 时） =====
            title_lines = _wrap(draw, title, title_font, w - 120)[:3]
            y = 140
            for line in title_lines:
                draw.text((60, y), line, font=title_font, fill=(255, 224, 130))
                y += 82
            if account and idx == 0:
                acc_font = _fallback_font(40)
                draw.text((60, 70), account, font=acc_font, fill=(150, 200, 255))
                draw.text((60, 112), "专注民俗科普", font=_fallback_font(28),
                          fill=(180, 190, 215))
            divider_y = y + 40
            draw.line((60, divider_y, w - 60, divider_y), fill=(255, 224, 130), width=4)
            body_y = divider_y + 90
            body_lines = _wrap(draw, sentence, body_font, w - 120)[:8]
            for line in body_lines:
                draw.text((60, body_y), line, font=body_font, fill=(245, 245, 250))
                body_y += 76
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
    return frames, bg_source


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
