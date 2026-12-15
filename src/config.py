"""路径与环境配置。

关键：BASE 基于 __file__ 动态计算，绝不使用任何硬编码绝对路径，
保证仓库 clone 到任意机器、任意目录后都能直接运行。
"""
from __future__ import annotations

import os
from pathlib import Path

# src/config.py -> 父目录的父目录即仓库根目录
BASE = Path(__file__).resolve().parent.parent
SRC = BASE / "src"
DATA = BASE / "data"
OUTPUT_ROOT = BASE / "成片"
PENDING_DIR = OUTPUT_ROOT / "待审核"
TOPICS_MD = DATA / "选题库.md"
SCRIPTS_MD = DATA / "口播稿库.md"
TEMPLATES_JSON = DATA / "templates.json"

# 账号名：默认「三生静心」，可用环境变量 SHORTVIDEO_ACCOUNT 覆盖
ACCOUNT = os.environ.get("SHORTVIDEO_ACCOUNT", "三生静心")

# 竖屏 9:16 参数
VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
FPS = 30


def ensure_dirs() -> None:
    PENDING_DIR.mkdir(parents=True, exist_ok=True)
    DATA.mkdir(parents=True, exist_ok=True)


def resolve_font(bold: bool = False) -> str | None:
    """返回中文字体文件路径。

    优先读取环境变量 SHORTVIDEO_FONT / SHORTVIDEO_FONT_BOLD，
    再回退到常见系统字体（Windows 微软雅黑 / Linux Noto CJK）。
    找不到返回 None，由调用方决定降级策略。
    """
    env_key = "SHORTVIDEO_FONT_BOLD" if bold else "SHORTVIDEO_FONT"
    env_val = os.environ.get(env_key)
    if env_val and Path(env_val).exists():
        return env_val

    candidates = []
    if bold:
        candidates += [
            r"C:\Windows\Fonts\msyhbd.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
        ]
    else:
        candidates += [
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\simhei.ttf",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        ]
    for c in candidates:
        if Path(c).exists():
            return c
    return None


def ffmpeg_bin() -> str:
    return os.environ.get("FFMPEG_BIN", "ffmpeg")


def ffprobe_bin() -> str:
    return os.environ.get("FFPROBE_BIN", "ffprobe")
