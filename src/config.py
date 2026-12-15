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
FONT_DIR = DATA / "字体"
BACKGROUND_DIR = DATA / "素材" / "背景"
# 用户上传的 BGM 文件夹（随机挑选、无缝循环；音频文件默认不入库）
BGM_DIR = BASE / "bgm"

# 账号名：默认「三生静心」，可用环境变量 SHORTVIDEO_ACCOUNT 覆盖
ACCOUNT = os.environ.get("SHORTVIDEO_ACCOUNT", "三生静心")

# 画幅：16:9 横屏（默认），可用 SHORTVIDEO_ASPECT=9:16 切回竖屏
ASPECT = os.environ.get("SHORTVIDEO_ASPECT", "16:9")
if ASPECT == "9:16":
    VIDEO_WIDTH, VIDEO_HEIGHT = 1080, 1920
else:
    VIDEO_WIDTH, VIDEO_HEIGHT = 1920, 1080
FPS = 30


def ensure_dirs() -> None:
    PENDING_DIR.mkdir(parents=True, exist_ok=True)
    DATA.mkdir(parents=True, exist_ok=True)
    BACKGROUND_DIR.mkdir(parents=True, exist_ok=True)


def resolve_font(bold: bool = False) -> str | None:
    """返回正文/标题中文字体路径（非篆体）。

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


def resolve_seal_font() -> str | None:
    """返回「美人篆」字体路径；找不到返回 None，由调用方明确报错。

    本项目字幕/标题只使用美人篆，不使用任何替代字体。
    查找顺序：
      1. 环境变量 SHORTVIDEO_FONT_SEAL 指定的路径
      2. data/字体/ 下文件名含「美人篆」或 meiren 的 ttf/otf/ttc
    找不到返回 None —— 调用方必须报错，禁止静默降级。
    """
    env_val = os.environ.get("SHORTVIDEO_FONT_SEAL")
    if env_val and Path(env_val).exists():
        return env_val

    if FONT_DIR.exists():
        for pattern in ("*.ttf", "*.otf", "*.ttc"):
            for f in sorted(FONT_DIR.glob(pattern)):
                name = f.name.lower()
                if "美人篆" in f.name or "meiren" in name:
                    return str(f)
    return None


def ffmpeg_bin() -> str:
    return os.environ.get("FFMPEG_BIN", "ffmpeg")


def ffprobe_bin() -> str:
    return os.environ.get("FFPROBE_BIN", "ffprobe")
