"""已发布记录：选题产出时自动跳过已发布过的主题。

发布是人工在平台完成的，程序无法得知，故由用户发布后手动标记：
    python mark_published.py "选题名"
    python mark_published.py --card 成片/待审核/时间戳/发布信息卡.json
也可直接编辑 data/已发布记录.md（每行一个选题，- 前缀可选）。
"""
from __future__ import annotations

import re
from datetime import datetime

from . import config

LOG_MD = config.DATA / "已发布记录.md"
_HEADER = [
    "# 已发布记录",
    "",
    "# 每行一个已发布选题。发布后运行 `python mark_published.py \"选题名\"` 自动追加，",
    "# 或手工在此添加（ `- ` 前缀可选）。选题环节会自动跳过这里的主题。",
    "# 以 # 开头的行是注释，不会被当作选题。",
    "",
]


def _ensure() -> None:
    config.ensure_dirs()
    if not LOG_MD.exists():
        LOG_MD.write_text("\n".join(_HEADER), encoding="utf-8")


def load() -> list[str]:
    """读取已发布选题列表。"""
    _ensure()
    out: list[str] = []
    for line in LOG_MD.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith(">"):
            continue
        s = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s*", "", s)
        # 去掉行内日期备注，如 "选题名  # 2026-12-15"
        s = re.sub(r"\s*#.*$", "", s).strip()
        if s:
            out.append(s)
    return out


def _normalize(text: str) -> str:
    return re.sub(r"[\s，。！？、；：\"'（）()《》]", "", str(text)).lower()


def is_published(topic: str, published: list[str] | None = None) -> bool:
    """判断是否已发布：精确匹配或一方包含另一方（防标题微调后重复）。"""
    pubs = published if published is not None else load()
    t = _normalize(topic)
    if not t:
        return False
    for p in pubs:
        pn = _normalize(p)
        if pn and (pn == t or pn in t or t in pn):
            return True
    return False


def add(topic: str) -> bool:
    """追加一条已发布记录；已存在则跳过。返回是否新增。"""
    _ensure()
    pubs = load()
    if is_published(topic, pubs):
        return False
    text = LOG_MD.read_text(encoding="utf-8").rstrip("\n")
    stamp = datetime.now().strftime("%Y-%m-%d")
    text += f"\n- {topic.strip()}  # {stamp}\n"
    LOG_MD.write_text(text, encoding="utf-8")
    return True
