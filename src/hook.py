"""双钩子开场：3秒痛点钩子 + 身份引入价值承诺 + 踩坑扩容。

拼在口播稿之前的前三句话：
1. 痛点钩子：一句话戳中最普遍困扰，开门见山，不铺垫、不制造恐慌。
2. 身份引入 + 价值承诺：点明账号身份，告诉观众看完能收获什么。
3. 扩容：一句当年踩过的具体小坑，增强真实感。

合规：开篇点明是聊民俗文化，不用绝对化断言，不渲染恐怖后果。

来源优先级：
    SHORTVIDEO_HOOK 环境变量 > data/钩子库.md 对应选题 > 内置双钩子模板
"""
from __future__ import annotations

import os
import re

from . import config

HOOK_MD = config.DATA / "钩子库.md"
_HEADER = [
    "# 开头钩子库（双钩子开场）",
    "",
    "格式一（按选题指定）：`## 选题名` 后跟一行钩子。",
    "  只写痛点句即可，系统会自动补「身份引入+价值承诺」和「踩坑扩容」两句；",
    "  也可用 / 分隔自己写满三句：`痛点/身份价值/踩坑`。",
    "格式二（通用痛点模板）：`- 模板`，用 {topic} 作占位符。",
    "SHORTVIDEO_HOOK 环境变量指定时，同样作为痛点句（除非内容已含身份，视为完整钩子）。",
    "",
]

# 身份引入 + 价值承诺（账号名取 config.ACCOUNT）
IDENTITY_VALUE = (
    "我是{account}，今天就着民俗文化把这件事说明白，"
    "看完你能分清哪些是老辈讲究、哪些是骗人的套路。"
)

# 踩坑扩容句（按选题长度轮换，增强真实感）
PITFALL_LINES = [
    "我头回接触这事，差点没绷住掏了钱，后来才发现门道其实很朴素。",
    "当年我也交过学费，花了冤枉钱，才换来一句实在话。",
    "记得第一次听说时，我被一句似是而非的说法唬住过，回头看其实挺简单。",
    "那会儿我也踩过坑，把传闻当了真，白忙活了好一阵才回过味。",
]

# 内置痛点钩子模板：直击困扰、开门见山、不恐慌、不绝对化
DOUBLE_HOOK_TEMPLATES = [
    "一提{topic}，你是不是也一头雾水，听了一堆说法反而更糊涂？",
    "{topic}到底咋回事？不少人只听过传闻，真要讲清楚没几个。",
    "关于{topic}，你可能也犯过嘀咕：这到底是老辈讲究，还是有人借机忽悠？",
    "说到{topic}，很多人第一反应就是犯怵，其实真没那么玄乎。",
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
    """返回 (双钩子文本三句, 来源说明)。"""
    account = config.ACCOUNT
    pain: str | None = None
    source = ""

    forced = os.environ.get("SHORTVIDEO_HOOK", "").strip()
    if forced:
        if account in forced or "我是" in forced:
            return forced, "环境变量 SHORTVIDEO_HOOK（完整双钩子）"
        pain, source = forced, "环境变量 SHORTVIDEO_HOOK（痛点句）"

    if pain is None:
        specific, generic = _read_md()
        if topic in specific:
            custom = specific[topic]
            if account in custom or "我是" in custom:
                return custom, "钩子库（按选题指定·完整双钩子）"
            if "/" in custom:  # 用户自己写满三句
                parts = [p.strip() for p in custom.split("/") if p.strip()]
                if len(parts) >= 2:
                    return "\n".join(parts[:3]), "钩子库（按选题指定·双钩子）"
            pain, source = custom, "钩子库（按选题指定·痛点句）"

    if pain is None:
        _, generic = _read_md()
        templates = generic or DOUBLE_HOOK_TEMPLATES
        pain = templates[len(topic) % len(templates)].format(topic=topic)
        source = "内置双钩子模板"

    identity = IDENTITY_VALUE.format(account=account)
    pitfall = PITFALL_LINES[len(topic) % len(PITFALL_LINES)]
    return "\n".join([pain, identity, pitfall]), source


def attach(topic: str, script: str) -> tuple[str, str, str]:
    """把双钩子拼到口播稿前，返回 (完整口播稿, 钩子, 来源)。"""
    hook, source = make_hook(topic)
    body = script.strip()
    # 双钩子已含开场，去掉内置模板的「大家好…」套话，避免重复自我介绍
    if body.startswith("大家好") and "\n" in body:
        body = body.split("\n", 1)[1].strip()
    full = f"{hook}\n{body}".strip()
    return full, hook, source
