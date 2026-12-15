"""标题生成与人工选择。

一个选题生成多风格候选标题，写入 data/标题选择.md 供人工勾选；
出片时按优先级选用：显式 title > SHORTVIDEO_TITLE > 勾选 > 第一个候选。
保证无人值守时自动取第一个候选，仍可完整跑通。
"""
from __future__ import annotations

import json
import os
import re

from . import config

# 内置按风格分组的标题模板，{topic} 为占位符
TITLE_STYLES = {
    "数字效率": [
        "{topic}，3分钟讲清楚",
        "关于{topic}，记住这3点就够了",
    ],
    "反常识": [
        "别再误会了：{topic}的真相",
        "你以为的{topic}，其实不是这样",
    ],
    "一次讲透": [
        "{topic}｜一次性说明白",
        "{topic}，这一篇就够了",
    ],
    "溯源": [
        "涨知识：{topic}从哪来",
        "{topic}的来历，比你想象的更有意思",
    ],
    "提问": [
        "{topic}到底是怎么回事？",
        "为什么要了解{topic}？答案出乎意料",
    ],
    "悬念": [
        "{topic}：很多人第一步就想错了",
        "关于{topic}，有个真相少有人知",
    ],
}

_HEADER = [
    "# 标题选择",
    "",
    "用法：在想用的标题前把 `[ ]` 改成 `[x]`（或在行尾加 `★`）。每个选题只勾一个。",
    "没有勾选的选题，出片时自动用第一个候选。本文件会自动补全新选题，不会覆盖你的勾选。",
    "",
]


def _load_styles() -> dict[str, list[str]]:
    styles = {k: list(v) for k, v in TITLE_STYLES.items()}
    if config.TEMPLATES_JSON.exists():
        try:
            data = json.loads(config.TEMPLATES_JSON.read_text(encoding="utf-8"))
            custom = data.get("styles")
            if isinstance(custom, dict) and custom:
                styles = {k: list(v) for k, v in custom.items() if isinstance(v, list)}
            elif data.get("titles"):
                # 兼容旧格式：titles 作为额外风格并入
                styles["自定义"] = [str(t) for t in data["titles"]]
        except (json.JSONDecodeError, OSError):
            pass
    return styles


def make_candidates(topic: str) -> list[dict]:
    """返回某选题的多风格候选，形如 [{'风格':..., '标题':...}, ...]，去重保序。"""
    out: list[dict] = []
    seen: set[str] = set()
    for style, tpls in _load_styles().items():
        for tpl in tpls:
            title = str(tpl).format(topic=topic).strip()
            if title and title not in seen:
                seen.add(title)
                out.append({"风格": style, "标题": title})
    return out


def _choice_path():
    return config.DATA / "标题选择.md"


def _load_topics() -> list[str]:
    topics: list[str] = []
    if config.TOPICS_MD.exists():
        for line in config.TOPICS_MD.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            s = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s*", "", s)
            if s:
                topics.append(s)
    return topics


def _parse_choices(text: str) -> dict[str, str]:
    """解析已勾选：返回 {选题: 选中的标题}。"""
    chosen: dict[str, str] = {}
    current = None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            current = m.group(1).strip()
            continue
        m = re.match(r"^\s*-\s*\[([ xX])\]\s*(.+?)\s*$", line)
        if m and current:
            title = re.sub(r"\s*[★*]\s*$", "", m.group(2)).strip()
            if m.group(1).lower() == "x" or title.endswith("★"):
                chosen.setdefault(current, title)
    return chosen


def ensure_choice_file(extra_topics: list[str] | None = None) -> None:
    """生成/补全 data/标题选择.md，保留用户已有勾选。"""
    path = _choice_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    chosen = _parse_choices(path.read_text(encoding="utf-8")) if path.exists() else {}

    topics = _load_topics()
    for t in extra_topics or []:
        if t and t not in topics:
            topics.append(t)

    lines = list(_HEADER)
    for topic in topics:
        cands = make_candidates(topic)
        picked = chosen.get(topic)
        lines += [f"## {topic}", ""]
        for c in cands:
            mark = "x" if c["标题"] == picked else " "
            lines.append(f"- [{mark}] {c['标题']}  （{c['风格']}）")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def select_title(
    topic: str, forced: str | None = None
) -> tuple[str, list[dict], str]:
    """选出本次使用的标题。

    返回 (使用标题, 全部候选, 来源说明)。
    优先级：forced > SHORTVIDEO_TITLE > 勾选 > 第一个候选。
    """
    candidates = make_candidates(topic)
    ensure_choice_file([topic])

    path = _choice_path()
    chosen = _parse_choices(path.read_text(encoding="utf-8")).get(topic) if path.exists() else None
    env_title = os.environ.get("SHORTVIDEO_TITLE", "").strip()

    if forced:
        return forced.strip(), candidates, "显式指定"
    if env_title:
        return env_title, candidates, "环境变量 SHORTVIDEO_TITLE"
    if chosen:
        return chosen, candidates, "人工勾选（data/标题选择.md）"
    if candidates:
        return candidates[0]["标题"], candidates, "默认（第一个候选）"
    return topic, candidates, "兜底（选题名）"
