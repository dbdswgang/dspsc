"""强制合规风控 + 抖音平台流量规则（钩子之后、配音之前）。

来源：用户提供的《最高优先级：强制合规风控规则》（8 条）与
《抖音平台流量专属强制规则》（6 条）。

按用户确认的四处调整落地：
1. 限定前缀从第二句起（钩子豁免），保证 3 秒留人不被铺垫破坏。
2. 中段留存钩子改为全片 1 处（成片约 43-70 秒，不存在 3-4 分钟跨度）。
3. 医疗兜底仅在命中身体/心理词时触发，作为结尾短句，不命中不硬塞。
4. 禁用词/敏感词区分「转述民俗说法」与「揭批骗局」：前者替换弱化，
   后者保留原词并前置标注，避免揭批内容被弱化到语义不清。

输出：改写后的完整口播稿 + 逐条改动报告。报告随发布信息卡落盘，
供人工审核。设置 SHORTVIDEO_RISK=off 可关闭（默认开启）。
"""
from __future__ import annotations

import os
import re

ACCOUNT_DEFAULT = "三生静心"

# 1) 民俗概念限定前缀（按命中句序轮换）
LIMIT_PREFIXES = [
    "在东北出马民俗传承中",
    "民间传说里",
    "老辈讲究",
    "按民俗说法",
]
FOLK_TERMS = [
    "出马", "堂口", "仙家", "胡黄白柳灰", "看事", "查事", "报事",
    "立堂", "香童", "弟马", "仙缘", "打窍", "附体", "感应", "闯堂",
    "法事", "超度", "香火", "师父", "收徒", "仙",
]
ALREADY_LIMITED = ("在东北", "民间传说", "老辈", "按民俗", "传说里", "讲究")
# 引导/过渡句：加限定前缀会破坏语流，跳过（限定从板块正文起）
INTRO_SIGNALS = (
    "先说清楚", "到底指什么", "是什么意思", "往下拆", "换个角度",
    "说到这儿", "说到这里", "最后，", "可偏偏", "再讲讲", "往下看",
)

# 2) 敏感词弱化（转述民俗说法时替换）
SOFTEN_MAP = {
    "外仙闯堂": "外来杂缘闯堂",
    "附体": "感应",
    "招邪": "气场杂乱",
}
# 揭批信号：命中则保留原词（不弱化/不替换），以便讲清骗局话术
EXPOSE_SIGNALS = (
    "骗子", "套路", "骗局", "话术", "所谓", "别信", "忽悠",
    "吓唬", "收钱", "报价", "揭批", "拆解",
)
# 正统定义段信号：讲「正统含义/本源由来」时保留术语，避免被弱化到讲不透
ORTHODOX_SIGNALS = ("正统", "本源", "准确含义", "传承里讲", "老辈讲")

# 8) 禁用词 -> 合规替换话术
BANNED_MAP = {
    "显灵": "被说成很灵验",
    "改命": "改变人生走向的说法",
    "根治": "改善",
    "必遭报应": "会有现实后果",
    "家破人亡": "家庭失和、钱财损失",
}

# 4) 玄学恐怖后果 -> 现实落点
HARM_MAP = {
    "招来灾祸": "带来现实中的麻烦和花费",
    "折寿": "损耗精气神",
    "鬼缠身": "心理压力变大",
    "厄运缠身": "生活节奏被打乱",
    "血光之灾": "现实中的意外风险",
}

# 3) 骗子恐吓话术信号（命中则前置标注）
SCARE_SIGNALS = (
    "不打理就", "不破解就", "否则会", "会出事", "要倒霉",
    "后果严重", "会有灾", "不办就", "不做法事就",
)

# 5) 医疗兜底触发词（用具体词组，避免「心理/情绪」这类宽泛词误触发，
#    例如选题名「心理话术」不应被当成身体/情绪问题）
MEDICAL_TERMS = (
    "身体不适", "生病了", "得了病", "失眠", "焦虑症", "抑郁症",
    "情绪崩溃", "心理疾病", "头疼欲裂", "心慌气短", "看医生",
)
# 7) 价值正向词（已有则不重复补）
POSITIVE_TERMS = ("科学", "理性", "行善", "踏实", "善良", "修身", "正信")

# 抖音流量规则插入文案
VALUE_TEMPLATE = "看完这条，你能分清哪些是民俗文化、哪些是骗人套路，少花冤枉钱。"
RETENTION_LINE = "接下来这点最关键，一定要看到最后。"
GOLDEN_LINE = "民俗是文化，套路是生意，别把两件事混为一谈。"
CTA_MID = "觉得在理，评论区扣个1。"
CTA_END = "觉得有用，点赞收藏，也转给身边需要的朋友。"
IDENTITY_LINE = "这里是{account}，专注民俗科普，我们下期见。"
MEDICAL_LINE = "提醒一句：身体不适请及时就医，情绪问题请寻求专业帮助。"
BOUNDARY_LINE = "我们批判的是骗人的套路，不是民俗文化本身。"
VALUE_POSITIVE_LINE = "理性看待民俗，修心行善，踏实过日子，相信科学。"


def split(text: str) -> list[str]:
    """与 visual.split_sentences 一致的分句规则。"""
    parts = re.split(r"[。！？!?\n]+", text)
    return [p.strip() for p in parts if p.strip()]


def _end_punct(s: str) -> str:
    s = s.strip()
    if not s:
        return s
    return s if s[-1] in "。！？!?" else s + "。"


def _word_rules(sent: str, report: dict, idx: int) -> str:
    """敏感词弱化 / 禁用词替换 / 危害落地（揭批场景保留原词）。"""
    s = sent
    expose = any(k in s for k in EXPOSE_SIGNALS)
    orthodox = (not expose) and any(k in s for k in ORTHODOX_SIGNALS)

    for src, dst in SOFTEN_MAP.items():
        if src in s:
            if expose:
                report["敏感词弱化"].append({"句序": idx, "词": src, "处理": "揭批场景保留原词"})
            elif orthodox:
                report["敏感词弱化"].append({"句序": idx, "词": src, "处理": "正统定义段保留术语"})
            else:
                s = s.replace(src, dst)
                report["敏感词弱化"].append({"句序": idx, "原": src, "改": dst})

    for src, dst in BANNED_MAP.items():
        if src in s:
            if expose:
                report["禁用词替换"].append({"句序": idx, "词": src, "处理": "引述场景保留，已前置标注"})
            else:
                s = s.replace(src, dst)
                report["禁用词替换"].append({"句序": idx, "原": src, "改": dst})

    for src, dst in HARM_MAP.items():
        if src in s:
            s = s.replace(src, dst)
            report["危害落地"].append({"句序": idx, "原": src, "改": dst})
    return s


def _annotate_scare(sent: str, report: dict, idx: int) -> str:
    """转述骗子恐吓内容前，强制前置标注。"""
    if "骗子会拿民俗说法" in sent:
        return sent
    if any(k in sent for k in SCARE_SIGNALS):
        marked = "骗子会拿民俗说法吓唬你：" + sent
        report["骗子话术标注"].append({"句序": idx, "处理": "前置标注", "内容": marked})
        return marked
    return sent


def _limit_prefix(sent: str, report: dict, idx: int, counter: list[int]) -> str:
    """民俗概念句加限定前缀；第 0 句（钩子）豁免，已有前缀不重复加。"""
    if idx == 0:
        return sent
    if any(k in sent for k in ALREADY_LIMITED):
        return sent
    if any(k in sent for k in INTRO_SIGNALS):
        return sent
    if not any(k in sent for k in FOLK_TERMS):
        return sent
    prefix = LIMIT_PREFIXES[counter[0] % len(LIMIT_PREFIXES)]
    counter[0] += 1
    report["限定前缀"].append({"句序": idx, "前缀": prefix, "处理": "句首加限定"})
    return prefix + "，" + sent


def apply(text: str, topic: str, hook_text: str, account: str = ACCOUNT_DEFAULT) -> tuple[str, dict]:
    """输入含钩子的完整口播稿，返回 (风控后文案, 改动报告)。"""
    if os.environ.get("SHORTVIDEO_RISK", "").lower() == "off":
        return text, {"已关闭": True, "说明": "SHORTVIDEO_RISK=off"}

    sents = split(text)
    if not sents:
        return text, {"空文本": True}

    report: dict = {
        "账号名": account,
        "限定前缀": [],
        "敏感词弱化": [],
        "骗子话术标注": [],
        "危害落地": [],
        "医疗兜底": [],
        "边界区分": [],
        "价值正向": [],
        "禁用词替换": [],
        "抖音流量规则": {
            "3秒钩子": {"完成": bool(hook_text), "内容": hook_text},
            "30秒价值承诺": {},
            "中段留存钩子": {},
            "指令型互动": [],
            "身份强化": {},
            "金句锚点": {},
        },
    }

    # 钩子区（双钩子开场：痛点 + 身份价值 + 踩坑）整体豁免改写，
    # 避免给钩子加限定前缀或被弱化，破坏 3 秒留人效果。
    hook_n = len(split(hook_text)) if hook_text else 0
    counter = [0]
    processed: list[str] = []
    for i, sent in enumerate(sents):
        if i < hook_n:
            processed.append(sent)
            continue
        s = _word_rules(sent, report, i)
        s = _annotate_scare(s, report, i)
        s = _limit_prefix(s, report, i, counter)
        processed.append(s)

    joined = "".join(processed)
    final: list[str] = [processed[0]]  # 钩子豁免，保持第 0 句直击痛点
    body = processed[1:]

    # 2) 30 秒价值承诺：双钩子第 2 句已含身份+价值承诺，命中则不重复插入
    value_markers = ("看完你能", "看完这条", "看完你能分清", "看完就懂", "收获")
    has_value = any(
        any(m in x for m in value_markers) for x in processed[: hook_n + 2]
    )
    if has_value:
        report["抖音流量规则"]["30秒价值承诺"] = {
            "完成": True, "说明": "双钩子已含身份引入+价值承诺，未重复插入"
        }
    else:
        final.append(VALUE_TEMPLATE)
        report["抖音流量规则"]["30秒价值承诺"] = {
            "完成": True, "内容": VALUE_TEMPLATE, "位置": "开篇第2句"
        }

    # 3)+6)+4互动) 中段：留存钩子 + 金句 + 互动1（全片 1 处，约 20 秒位置）
    mid = max(1, len(body) // 2)
    for j, s in enumerate(body):
        if j == mid:
            final.append(RETENTION_LINE)
            report["抖音流量规则"]["中段留存钩子"] = {
                "完成": True, "内容": RETENTION_LINE, "位置": f"全片中段（第 {mid + 2} 句）"
            }
            if any("民俗是文化" in x and "套路是生意" in x for x in processed):
                report["抖音流量规则"]["金句锚点"] = {
                    "完成": True, "说明": "六板块结尾已含金句，未重复插入"
                }
            else:
                final.append(GOLDEN_LINE)
                report["抖音流量规则"]["金句锚点"] = {"完成": True, "内容": GOLDEN_LINE}
            final.append(CTA_MID)
            report["抖音流量规则"]["指令型互动"].append(
                {"位置": "中段共情点", "内容": CTA_MID}
            )
        final.append(s)

    # 5) 医疗兜底：命中身体/心理词才加；7) 价值正向：缺则补；6) 边界区分：有骗子内容才补
    tail: list[str] = []
    if any(k in joined for k in ("骗子", "套路", "骗局", "话术")) and not any(
        "批判的是骗人的套路" in x for x in processed
    ):
        tail.append(BOUNDARY_LINE)
        report["边界区分"].append({"处理": "补充边界句", "内容": BOUNDARY_LINE})

    hit_medical = [k for k in MEDICAL_TERMS if k in joined]
    if hit_medical:
        tail.append(MEDICAL_LINE)
        report["医疗兜底"].append({"触发词": hit_medical, "内容": MEDICAL_LINE})
    else:
        report["医疗兜底"].append({"处理": "未命中身体/情绪词，未插入"})

    if not any(k in joined for k in POSITIVE_TERMS):
        tail.append(VALUE_POSITIVE_LINE)
        report["价值正向"].append({"处理": "补充正向落点", "内容": VALUE_POSITIVE_LINE})

    # 5) 身份强化：结尾口头 1 次（开篇由画面角标承担）；互动2 放结尾
    identity = IDENTITY_LINE.format(account=account)
    replaced = False
    new_final: list[str] = []
    for x in final:
        if "关注我" in x or "下期再见" in x:
            new_final.append(identity)
            replaced = True
        else:
            new_final.append(x)
    final = new_final
    if not replaced:
        final.append(identity)
    report["抖音流量规则"]["身份强化"] = {
        "开篇": f"画面角标：{account}", "结尾": identity
    }
    tail.append(CTA_END)
    report["抖音流量规则"]["指令型互动"].append({"位置": "结尾", "内容": CTA_END})

    final.extend(tail)
    new_text = "\n".join(_end_punct(x) for x in final if x.strip())
    return new_text, report


def format_report_md(report: dict, generated_at: str = "") -> str:
    """把风控报告渲染成便于人工审核的 Markdown。"""
    lines = [
        "# 风控审核报告",
        "",
        f"生成时间：{generated_at or '—'}",
        f"账号名：{report.get('账号名', '—')}",
        "",
        "## 规则来源",
        "",
        "《最高优先级强制合规风控规则》8 条 +《抖音平台流量专属强制规则》6 条。",
        "",
        "## 已确认的四处调整",
        "",
        "1. 限定前缀从第二句起（钩子豁免），保证 3 秒留人。",
        "2. 中段留存钩子改为全片 1 处（成片约 43-70 秒，不存在 3-4 分钟跨度）。",
        "3. 医疗兜底仅在命中身体/心理词时触发。",
        "4. 禁用词/敏感词区分「转述民俗说法」与「揭批骗局」。",
        "",
        "## 逐条改动",
        "",
    ]
    for key in (
        "限定前缀", "敏感词弱化", "骗子话术标注", "危害落地",
        "医疗兜底", "边界区分", "价值正向", "禁用词替换",
    ):
        lines.append(f"### {key}")
        lines.append("")
        items = report.get(key, [])
        if isinstance(items, list) and items:
            for item in items:
                if isinstance(item, dict):
                    lines.append("- " + "，".join(f"{k}={v}" for k, v in item.items()))
                else:
                    lines.append(f"- {item}")
        else:
            lines.append("- 未触发")
        lines.append("")

    lines.append("### 抖音流量规则")
    lines.append("")
    dr = report.get("抖音流量规则", {})
    for key, val in dr.items():
        if isinstance(val, list):
            for item in val:
                lines.append(f"- {key}：{item}")
        elif isinstance(val, dict):
            lines.append(f"- {key}：" + "，".join(f"{k}={v}" for k, v in val.items()))
        else:
            lines.append(f"- {key}：{val}")
    lines.append("")
    return "\n".join(lines)
