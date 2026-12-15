"""选题 / 标题 / 口播稿生成。

优先读取 data/ 下用户提供的 Markdown；文件不存在或为空时，用内置模板，
保证离线、无 API Key 也能出片。若设置 LLM_API_KEY，可选走大模型写稿。
"""
from __future__ import annotations

import json
import os
import re
from datetime import date

from . import config

# ---------- 内置兜底内容（离线可用） ----------
BUILTIN_TOPICS = [
    "二十四节气科普",
    "为什么冬至要吃饺子",
    "五行到底是不是迷信",
    "古人如何观星定农时",
    "太极图的哲学含义",
]

BUILTIN_TITLE_TEMPLATES = [
    "{topic}，3分钟讲清楚",
    "别再误会了：{topic}的真相",
    "{topic}｜一次性说明白",
    "涨知识：{topic}从哪来",
]

BUILTIN_SCRIPT_TEMPLATE = (
    "大家好，今天我们来聊聊「{topic}」。\n"
    "很多人听过这个词，但真正说得清楚的人并不多。\n"
    "其实它背后，是一套古人观察自然、总结规律的方法。\n"
    "我们先从它的由来说起。早在几千年前，我们的祖先就发现，"
    "自然界的 cambios 和人的生活息息相关，于是把经验一代代记录下来。\n"
    "到了今天，这些知识有的成了民俗，有的被现代科学重新解释。\n"
    "重要的是，我们用理性的眼光去看待它：取其精华，去其糟粕。\n"
    "希望这期内容对你有帮助。关注我，我们下期再见。"
)


def _read_md_lines(path) -> list[str]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        # 支持 "- xxx" / "1. xxx" 列表
        s = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s*", "", s)
        if s:
            out.append(s)
    return out


def load_topics() -> list[str]:
    topics = _read_md_lines(config.TOPICS_MD)
    return topics or list(BUILTIN_TOPICS)


def pick_topic(day: date | None = None) -> str:
    """按日期稳定地选一个选题，避免每天随机导致难以复核。

    优先用「选题词三梯队」穿插选择（梯队1→2→3 轮换，流量属性交替）；
    三梯队文件不存在时回退到选题库.md。可用环境变量
    SHORTVIDEO_TOPIC_SOURCE=tiers|library 强制指定来源。
    """
    from . import topic_miner

    day = day or date.today()
    source = os.environ.get("SHORTVIDEO_TOPIC_SOURCE", "").strip()

    if source != "library":
        picked = topic_miner.pick_interleaved(day.toordinal())
        if picked:
            topic, tier_name, skipped_published = picked
            note = "，已跳过已发布项" if skipped_published else ""
            print(f"      选题来源：三梯队穿插（{tier_name}{note}）")
            return topic

    topics = load_topics()
    return topics[day.toordinal() % len(topics)]


def make_title(topic: str) -> str:
    templates = BUILTIN_TITLE_TEMPLATES
    if config.TEMPLATES_JSON.exists():
        try:
            data = json.loads(config.TEMPLATES_JSON.read_text(encoding="utf-8"))
            templates = data.get("titles") or templates
        except (json.JSONDecodeError, OSError):
            pass
    return templates[len(topic) % len(templates)].format(topic=topic)


def make_script(topic: str) -> str:
    """生成口播稿：优先用户 md，其次可选 LLM，最后内置模板。"""
    # 1) 用户提供的口播稿库：格式要求每段以 topic 标题行 + 正文
    custom = _read_script_for_topic(topic)
    if custom:
        return custom

    # 2) 可选 LLM（不配置也能用）
    api_key = os.environ.get("LLM_API_KEY")
    if api_key:
        try:
            return _llm_script(topic, api_key)
        except Exception as exc:  # 如实抛出由上层记录，这里降级
            print(f"[warn] LLM 写稿失败，降级内置模板：{exc}")

    # 3) 内置模板
    return BUILTIN_SCRIPT_TEMPLATE.format(topic=topic).replace("cambios", "变化")


def _read_script_for_topic(topic: str) -> str | None:
    """在口播稿库里查找与 topic 匹配的段落。

    约定格式：
        ## 选题名
        正文……
    """
    if not config.SCRIPTS_MD.exists():
        return None
    text = config.SCRIPTS_MD.read_text(encoding="utf-8")
    parts = re.split(r"^##\s+(.+?)\s*$", text, flags=re.MULTILINE)
    # parts = [前缀, 标题1, 正文1, 标题2, 正文2, ...]
    for i in range(1, len(parts) - 1, 2):
        if parts[i].strip() == topic.strip():
            body = parts[i + 1].strip()
            return body or None
    return None


def _llm_script(topic: str, api_key: str) -> str:
    """极简 OpenAI 兼容接口调用。Endpoint / Model 均走环境变量。"""
    import urllib.request

    endpoint = os.environ.get(
        "LLM_API_ENDPOINT", "https://api.openai.com/v1/chat/completions"
    )
    model = os.environ.get("LLM_MODEL", "gpt-4o-mini")
    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": f"写一段60秒中文科普口播稿，主题：{topic}。要求口语化、客观理性、不夸大迷信。",
                }
            ],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"].strip()
