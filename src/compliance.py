"""合规检查（本地规则，发布前人工审核辅助）。

只做风险提示，不代替平台审核。禁用词针对"玄学科普"常见夸大/迷信/诱导表述。
"""
from __future__ import annotations

# (关键词, 风险说明)
RISK_TERMS: list[tuple[str, str]] = [
    ("包治百病", "夸大医疗功效"),
    ("改命", "绝对化/迷信承诺"),
    ("转运改运", "迷信诱导"),
    ("必发财", "绝对化收益承诺"),
    ("包你", "绝对化承诺"),
    ("百分百", "绝对化表述"),
    ("稳赚不赔", "投资收益承诺"),
    ("鬼神附体", "易引发恐慌的迷信表述"),
    ("诅咒", "负面诱导"),
]

# 需要在"玄学"语境下提醒（但不直接判失败）的词
WARN_TERMS = ["算命", "风水", "命理", "占卜"]


def check_compliance(text: str) -> tuple[bool, list[str]]:
    """返回 (是否通过, 提示列表)。

    命中禁用词 -> (False, [...]); 仅命中提示词或全部正常 -> (True, [...])。
    """
    issues: list[str] = []
    for term, reason in RISK_TERMS:
        if term in text:
            issues.append(f"命中禁用词「{term}」：{reason}")
    passed = not issues
    for term in WARN_TERMS:
        if term in text:
            issues.append(f"提示：内容涉及「{term}」，建议客观科普表述")
    return passed, issues
