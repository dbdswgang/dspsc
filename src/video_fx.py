"""视频层特效：随机转场 + 定时淡入淡出的文字 logo + 右侧竖排文案。

全部在 compose 阶段用 ffmpeg 滤镜实现，不改动逐帧配音时长与字幕时间轴，
保证音画严格同步、分镜/配图/字幕帧序不乱。

可用环境变量关闭单项效果以便回退：
- SHORTVIDEO_TRANSITION=off   关闭随机转场（退回硬切 concat）
- SHORTVIDEO_LOGOS=off        关闭两个动态 logo
- SHORTVIDEO_VERTICAL=off     关闭右侧竖排文案
"""
from __future__ import annotations

import os
import random
import shutil
from pathlib import Path

from . import config

# 转场时长（秒）。需小于最短配音帧时长，否则转场会吃掉字幕。
TRANSITION_SEC = 0.4

# 安全的转场类型（水墨写意风格，避免花哨的像素化/径向）
TRANSITIONS = [
    "fade", "fadeblack", "dissolve", "smoothleft", "smoothright",
    "smoothup", "smoothdown", "wipeleft", "wiperight", "wipeup",
    "wipedown", "slideleft", "slideright", "circleopen", "circleclose",
    "vertopen", "vertclose", "horzopen", "horzclose",
]

# 文字样式：金色系，配合水墨画面
LOGO_COLOR = "0xD9B25C"          # 左上/右下 logo 金棕色
VERTICAL_COLOR = "0xC8A96B"      # 竖排文案浅金

TOP_LOGO = "三生堂"
BOTTOM_LOGO = "@三生静心"
VERTICAL_TEXT = "民俗科普理性看待"   # 右侧竖排八字


def _enabled(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() != "off"


def transition_enabled() -> bool:
    return _enabled("SHORTVIDEO_TRANSITION")


def logos_enabled() -> bool:
    return _enabled("SHORTVIDEO_LOGOS")


def vertical_enabled() -> bool:
    return _enabled("SHORTVIDEO_VERTICAL")


def copy_font_ascii(work: Path) -> Path:
    """把美人篆字体复制成 ASCII 文件名，避免中文路径在 ffmpeg filter 中解析失败。"""
    src = config.resolve_seal_font()
    dst = work / "font_seal.ttf"
    if src:
        shutil.copyfile(src, dst)
        return dst
    return Path("")


def write_vertical_file(work: Path) -> Path:
    """竖排文案：每字一行写到 ASCII 文件，供 drawtext textfile 逐行渲染。"""
    p = work / "vertical.txt"
    p.write_text("\n".join(VERTICAL_TEXT), encoding="utf-8")
    return p


def pick_transitions(n: int, seed: int = 20261216) -> list[str]:
    """为 n-1 个衔接点各选一个转场类型（seed 固定→可复现，避免每次全变）。"""
    rnd = random.Random(seed)
    return [rnd.choice(TRANSITIONS) for _ in range(max(0, n - 1))]


def build_xfade_filter(n: int, durations: list[float], transition_sec: float) -> tuple[str, str]:
    """构造 xfade 滤镜链。

    durations[i] 是第 i 段原始配音时长（不含转场补偿 T）。
    每段片段在 compose 里延长为 durations[i]+T（最后一段不加）；xfade 输出
    时长 = offset + 下一段时长，故 offset 取前 k 段配音时长之和，即可让总
    时长精确回到 sum(durations)，音画严格同步。

    返回 (滤镜链字符串, 最终输出 label)。n==1 时返回 ("", "0:v")。
    """
    if n <= 1:
        return "", "0:v"
    trans = pick_transitions(n)
    parts: list[str] = []
    cumulative = 0.0
    prev = "[0:v]"
    for k in range(1, n):
        # offset = 前 k 段原始配音时长之和（durations 不含补偿 T，不能再减）
        cumulative += durations[k - 1]
        out = "[vout]" if k == n - 1 else f"[x{k}]"
        parts.append(
            f"{prev}[{k}:v]xfade=transition={trans[k-1]}:"
            f"duration={transition_sec:.3f}:offset={cumulative:.4f}{out}"
        )
        prev = out
    return ";".join(parts), "vout"


def _esc(text: str) -> str:
    """转义 drawtext text 中的特殊字符。"""
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'").replace(",", "\\,")


def _esc_expr(expr: str) -> str:
    """转义 drawtext 表达式（alpha）中的逗号，否则会被当成滤镜参数分隔符。"""
    return expr.replace(",", "\\,").replace(":", "\\:")


def build_overlay_filters(
    font: Path, vertical_file: Path, with_logo: bool, with_vertical: bool,
    in_label: str = "vout",
) -> tuple[str, str]:
    """在转场输出上叠加：不定时淡入淡出的两个 logo + 右侧竖排文案。

    mod(t, 周期) 构造不规则时间窗实现"不定时"出现；alpha 在窗口两端淡入淡出。
    返回 (滤镜链字符串, 最终输出 label)。无叠加时返回 ("", in_label)。
    """
    fp = font.as_posix().replace("'", "\\'")
    vfp = vertical_file.as_posix().replace("'", "\\'")
    filters: list[str] = []
    prev = f"[{in_label}]"

    if with_logo:
        period = 47.0
        # 左上"三生堂"：周期 47s 内 [6,15] 出现，前后 1.5s 淡入淡出
        a_top = (
            f"if(between(mod(t,{period}),6,15),"
            f"min(min((mod(t,{period})-6)/1.5,(15-mod(t,{period}))/1.5),1),0)"
        )
        filters.append(
            f"{prev}drawtext=fontfile='{fp}':text='{_esc(TOP_LOGO)}':"
            f"fontsize=64:fontcolor={LOGO_COLOR}:x=72:y=64:"
            f"alpha='{_esc_expr(a_top)}'[lg1]"
        )
        prev = "[lg1]"
        # 右下"@三生静心"：同周期 [28,38] 出现
        a_bot = (
            f"if(between(mod(t,{period}),28,38),"
            f"min(min((mod(t,{period})-28)/1.5,(38-mod(t,{period}))/1.5),1),0)"
        )
        # 右下角用固定坐标（text_h 对特殊字符计算不准，避免贴边被裁）
        filters.append(
            f"{prev}drawtext=fontfile='{fp}':text='{_esc(BOTTOM_LOGO)}':"
            f"fontsize=52:fontcolor={LOGO_COLOR}:"
            f"x=w-text_w-72:y=h-150:"
            f"alpha='{_esc_expr(a_bot)}'[lg2]"
        )
        prev = "[lg2]"

    if with_vertical:
        # 竖排 textfile 的 text_h 只按单行计，不能用 (h-text_h)/2 居中，
        # 否则 8 行字会溢出底部。固定起点放在右上区域，避开右下 logo。
        filters.append(
            f"{prev}drawtext=fontfile='{fp}':textfile='{vfp}':"
            f"fontsize=36:fontcolor={VERTICAL_COLOR}:"
            f"line_spacing=0:x=w-100:y=90[vtxt]"
        )
        prev = "[vtxt]"

    if not filters:
        return "", in_label
    return ";".join(filters), prev.strip("[]")
