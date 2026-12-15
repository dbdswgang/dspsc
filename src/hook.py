"""开头钩子（3秒留人）：拼在口播稿之前的第一句话。

风格：悬念 / 反常识 / 痛点 / 数字 / 场景代入。要求短（20-38字）、口语化、
客观理性、不夸大迷信——与整体合规基调一致。

来源优先级：
    SHORTVIDEO_HOOK 环境变量 > data/钩子库.md 对应选题 > 内置模板自动挑
"""
from __future__ import annotations

import os
import re

from . import config

HOOK_MD = config.DATA / "钩子库.md"
_HEADER = [
    "# 开头钩子库",
    "",
    "格式一（按选题指定）：`## 选题名` 后跟一行钩子。",
    "格式二（通用模板）：`- 模板`，用 {topic} 作占位符。",
    "选题有专门钩子时优先用它；否则从通用模板按选题长度稳定挑一个。",
    "",
]

# 内置通用钩子模板：短、悬念、理性科普向
TEMPLATES = [
    "你以为{topic}是玄学？看完这条，认知可能会被刷新。",
    "关于{topic}，多数人都搞错了一件事。",
    "{topic}到底怎么回事？三分钟讲清楚，别再被忽悠。",
    "如果有人跟你讲{topic}，先别急着信，听我说完。",
    "刷到这条之前，你对{topic}的理解，可能一直是错的。",
    "{topic}这事，行业内的人都不会告诉你真相。",
]


def _read_md() -> tuple[dict[str, str], list[str]]:
    """返回 (按选题的钩子 dict, 通用模板 list)。"""
    specific: dict[str, str] = {}
    generic: list[str] = []
    if not HOOK_MD.exists():
        return specific, generic
    text = HOOK_MD.read_text(encoding="utf-8")
    parts = re.split(r"^##\s+(.+?)\s*$", text, flags=re.MULTILINE)
    for i in range(1, len(parts) - 1, 2):
        title = parts[i].strip()
        body = parts[i + 1].strip()
        for line in body.splitlines():
            s = re.sub(r"^\s*[-*+]\s*", "", line.strip())
            if s and not s.startswith("#"):
                specific[title] = s
                break
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("-") and "{topic}" in s:
            generic.append(re.sub(r"^\s*[-*+]\s*", "", s))
    return specific, generic


def make_hook(topic: str) -> tuple[str, str]:
    """返回 (钩子文本, 来源说明)。"""
    forced = os.environ.get("SHORTVIDEO_HOOK", "").strip()
    if forced:
        return forced, "环境变量 SHORTVIDEO_HOOK"

    specific, generic = _read_md()
    if topic in specific:
        return specific[topic], "钩子库（按选题指定）"

    templates = generic or TEMPLATES
    hook = templates[len(topic) % len(templates)].format(topic=topic)
    return hook, "内置钩子模板"


def attach(topic: str, script: str) -> tuple[str, str, str]:
    """把钩子拼到口播稿前，返回 (完整口播稿, 钩子, 来源)。"""
    hook, source = make_hook(topic)
    full = f"{hook}\n{script}".strip()
    return full, hook, source
