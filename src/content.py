"""选题 / 标题 / 口播稿生成。

优先读取 data/ 下用户提供的 Markdown；文件不存在或为空时，用内置模板，
保证离线、无 API Key 也能出片。若设置 LLM_API_KEY，可选走大模型写稿。
"""
from __future__ import annotations

import json
import os
import re
from datetime import date

from . import config, script_prompt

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
    "自然界的节气变化和人的生活息息相关，于是把经验一代代记录下来。\n"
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
    """生成口播稿：兼容旧调用，返回稿子正文。"""
    return make_script_with_meta(topic)[0]


def make_script_with_meta(topic: str) -> tuple[str, str]:
    """生成口播稿，返回 (正文, 来源)。如实标注来源，不冒充大模型稿。

    优先级：用户口播稿库.md > LLM（按六板块提示词） > 六板块内置模板。
    """
    # 1) 用户提供的口播稿库
    custom = _read_script_for_topic(topic)
    if custom:
        return custom, "口播稿库.md"

    # 2) 可选 LLM：走固化后的六板块提示词
    # 文案大模型默认 DeepSeek：优先读 DEEPSEEK_API_KEY，兼容旧名 LLM_API_KEY
    api_key = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("LLM_API_KEY")
    if api_key:
        try:
            return _llm_script(topic, api_key), "LLM（六板块提示词）"
        except Exception as exc:  # 如实打印并降级，不伪造
            print(f"[warn] LLM 写稿失败，降级六板块内置模板：{exc}")

    # 3) 六板块内置模板（离线可用）
    return script_prompt.build_offline_script(topic, config.ACCOUNT), "六板块内置模板（非大模型）"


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
    """OpenAI 兼容接口调用：提示词走 script_prompt.build_prompt。

    Endpoint / Model / 温度 / max_tokens 均走环境变量，密钥只在请求头。
    """
    import urllib.request

    endpoint = os.environ.get(
        "LLM_API_ENDPOINT", "https://api.deepseek.com/chat/completions"
    )
    model = os.environ.get("LLM_MODEL", "deepseek-flash")
    style = script_prompt.script_style()
    max_tokens = int(os.environ.get("LLM_MAX_TOKENS", "1000" if style == "short" else "4000"))
    body = {
        "model": model,
        "temperature": float(os.environ.get("LLM_TEMPERATURE", "0.8")),
        "max_tokens": max_tokens,
        "messages": [
            {"role": "user", "content": script_prompt.build_prompt(topic, config.ACCOUNT)}
        ],
    }
    # DeepSeek V4 默认可能开启思考链，写稿不需要，显式关闭以免把思考过程写进稿子
    if "deepseek" in endpoint:
        body["thinking"] = {"type": "disabled"}
    payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    import concurrent.futures

    def _call() -> str:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"].strip()

    # 硬兜底：内层 60s 只管连接/单次读取，慢速持续吐字节时拦不住；
    # 外层 120s 总超时强制中断，交上层降级到内置六板块模板，避免整轮静默卡住。
    hard_timeout = float(os.environ.get("LLM_HARD_TIMEOUT", "120"))
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    future = executor.submit(_call)
    try:
        return future.result(timeout=hard_timeout)
    finally:
        executor.shutdown(wait=False)
