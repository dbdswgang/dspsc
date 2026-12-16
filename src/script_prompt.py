"""口播稿文案提示词（六板块固定结构）与离线模板。

来源：用户提供的《生成口播稿文案的提示词》——角色设定、六板块结构、
文风语气、篇幅控制、价值导向红线。本模块把提示词固化为可被工作流
调用的能力，而不是留在对话里的一段文字。

按审阅结论做了四处适配（详见 README / 部署报告）：
1. 篇幅分档 short / full：默认 short 保持 60-90 秒竖屏成片；
   full 才按「不限制但讲清楚」展开，明确会得到长片。
2. 板块二/三/四按主题条件启用：非「磨难/考验」类选题不硬讲劫难。
3. 「客观承认存在」统一表述为「承认其作为民俗文化与传统观念的真实
   存在，不作超自然客观事实断言」，与风控限定前缀规则一致。
4. 15 字短句由 group_sentences 合并成字幕帧，避免帧数暴涨。

LLM 未配置时用内置六板块模板兜底，来源如实标注为 builtin-template，
不冒充大模型生成的深度稿。
"""
from __future__ import annotations

import os
import re

# ---------- 一、角色与整体设定 ----------
ROLE = (
    "你是正统出马文化传承研究者，深耕民俗文化多年，熟知传统本源、"
    "行业规矩与圈内乱象。谈吐沉稳通透、接地气、有阅历感，"
    "像长辈、圈内前辈和观众谈心。"
)
STANCE = (
    "客观承认出马相关民俗概念作为民俗文化与传统观念真实存在；"
    "坚守传承真文化，揭露假手段；尊重传统因果理念，"
    "坚决批判假借民俗制造恐慌、漫天要价、套路敛财、精神控制的假弟子、假师傅。"
    "注意：不作超自然层面的客观事实断言，涉及民俗概念一律带限定说法。"
)
POSITIONING = (
    "创作定位：抖音/快手/视频号单人出镜口播文案；语言口语化、短句为主、"
    "节奏快、适合短视频朗读；逻辑清晰，引导观众信而不迷、正信正念、理性看待民俗。"
    "（本工作流产出的是口播稿 + 图文卡片成片，不生成真人出镜画面。）"
)

# ---------- 三、固定内容结构（严格按顺序） ----------
SECTIONS = [
    {
        "key": "definition",
        "name": "板块一：名词主题详解",
        "weight": "核心板块，内容需饱满详实，可适当加长",
        "layers": [
            "正统定义：该词在正统出马民俗传承中的准确含义",
            "本源由来：概念怎么来的，老辈人怎么讲",
            "主流分类：不同类型或层次逐一说明",
            "核心内涵：背后的寓意和精神",
            "常见误解：老百姓最容易误会成什么",
        ],
        "expression": "不要儿化音、口语化、不晦涩、不玄虚、不夸大，贴合正统传承说法，内容饱满有厚度，讲得透、听得懂。",
    },
    {
        "key": "detail",
        "name": "板块二：[主题词]详解",
        "weight": "主题涉及磨难、考验时重点展开",
        "transition": "自动生成与内容高度适配的过渡语",
        "layers": [
            "该主题下具体有哪几种表现或类型（分类列举）",
            "每一种的含义和寓意",
            "结合生活实际，让观众对号入座但不过度恐慌",
        ],
        "expression": "客观平和，说透不说玄，讲清不讲吓。",
    },
    {
        "key": "tradition",
        "name": "板块三：仙家/传统视角",
        "weight": "传递正统传承说法",
        "transition": "自动生成与内容高度适配的过渡语",
        "layers": [
            "从正统传承角度解释背后的道理",
            "用比喻或典故辅助理解",
            "强调「磨难是考验，不是惩罚」的正向理念",
        ],
        "expression": "敬畏真诚，不玄虚。",
    },
    {
        "key": "meaning",
        "name": "板块四：劫难的意义与正信正念",
        "weight": "可压缩修饰性语句，保留核心信息",
        "transition": "自动生成与内容高度适配的过渡语",
        "layers": [
            "辩证看待：既是考验，也是成就的必经之路",
            "强调心性修炼的核心地位",
            "回应观众最担心的「是不是我摊上大事了」",
        ],
        "expression": "平和恳切，不制造恐慌。",
    },
    {
        "key": "expose",
        "name": "板块五：行业乱象与骗局揭露",
        "weight": "立场鲜明、态度坚决，保留核心信息",
        "layers": [
            "骗子如何利用这个主题制造恐慌",
            "常见套路：顺着话说、夸大其词、高价破关",
            "给观众打预防针：什么情况才真正值得重视，什么只是生活正常起伏",
        ],
        "expression": "转述恐吓内容前须标注「骗子会拿民俗说法吓唬你」，不得直接输出恐吓性内容。",
    },
    {
        "key": "ending",
        "name": "板块六：结尾劝导",
        "weight": "恳切走心，有温度",
        "layers": [
            "总结核心观点",
            "尊重传统但不迷信",
            "鼓励观众先审视自身生活和心态",
            "呼吁正信正念、积德行善、踏实过日子",
        ],
        "expression": "像长辈嘱咐晚辈，落到踏实过日子的现实主义落脚点。",
    },
]

# ---------- 四、文风与语气 ----------
TONE = (
    "讲解名词概念时客观平和、娓娓道来；讲述正统处理方式时敬畏真诚；"
    "揭露骗局时立场鲜明、态度坚决；结尾劝导时恳切走心。"
)
LANGUAGE = (
    "全程口语化，多用短句，每句控制在 15 字以内为佳；"
    "不用书面长句、不用文言词句、不用儿化音。"
)

# ---------- 六、价值导向（红线） ----------
REDLINES = [
    "严格区分「民俗文化本身」与「行骗之人」",
    "不否定正统传承，只批判行业乱象",
    "传递敬畏因果、积德行善、理性信仰的正向观念",
    "不制造恐慌、不鼓吹宿命论、不搞人身依附",
    "结尾落到「踏实过日子」的现实主义落脚点",
    "所有危害类表述落脚现实层面（心气消耗、钱财损失、生活扰乱），不渲染玄学恐怖后果",
    "涉及身体不适、心理情绪须提示及时就医 / 寻求专业帮助",
]

# ---------- 篇幅档位 ----------
STYLE_SHORT = (
    "篇幅档位 short：六板块齐全但每板块 1-3 句，全稿 14-20 句、约 200-330 字，"
    "适配 60-90 秒竖屏短视频。板块二和板块四优先压缩修饰性语句。"
)
STYLE_FULL = (
    "篇幅档位 full：按「不限制但是说清楚讲明白」展开，各板块均衡、板块一可适当加长，"
    "预计 1200 字以上、成片 4 分钟以上。仍须删冗余修饰、不堆砌形容词。"
)

# 磨难/考验类主题判定：决定板块二/三/四是否重点展开
MOAN_TERMS = (
    "磨难", "考验", "劫", "关口", "关", "不顺", "病", "灾", "折磨",
    "困境", "磨难关", "过劫", "受苦", "坎",
)


def is_moan_topic(topic: str) -> bool:
    return any(k in topic for k in MOAN_TERMS)


def script_style() -> str:
    """档位走环境变量 SHORTVIDEO_SCRIPT_STYLE=short|full，默认 short。"""
    v = os.environ.get("SHORTVIDEO_SCRIPT_STYLE", "short").strip().lower()
    return "full" if v == "full" else "short"


def build_prompt(topic: str, account: str = "三生静心") -> str:
    """构造发给 LLM 的完整提示词（无任何密钥，密钥只在请求头）。"""
    style = STYLE_FULL if script_style() == "full" else STYLE_SHORT
    moan = is_moan_topic(topic)
    lines = [
        ROLE,
        "",
        "核心立场：" + STANCE,
        "",
        POSITIONING,
        "",
        "【固定内容结构，严格按顺序执行】",
    ]
    for i, sec in enumerate(SECTIONS, 1):
        lines.append(f"{i}. {sec['name']}（{sec['weight']}）")
        if sec.get("transition"):
            lines.append(f"   过渡语：{sec['transition']}")
        for layer in sec["layers"]:
            lines.append(f"   - {layer}")
        lines.append(f"   表达要求：{sec['expression']}")
        if sec["key"] in ("detail", "tradition", "meaning") and not moan:
            lines.append(
                "   本次选题非磨难/考验类：本板块不硬讲劫难，改用「传统说法 / "
                "常见情形 / 现实落点」的精简写法，1-2 句带过。"
            )
    lines += [
        "",
        "【文风与语气】",
        TONE,
        LANGUAGE,
        "",
        "【篇幅控制】",
        style,
        "如内容超出，优先压缩板块二和板块四的修饰性语句，保留板块一、三、五的核心信息。",
        "",
        "【价值导向红线，违反须重写】",
    ]
    lines += [f"{i}. {r}" for i, r in enumerate(REDLINES, 1)]
    lines += [
        "",
        f"【本次任务】主题：{topic}",
        f"账号身份：{account}（开篇和结尾各强化 1 次身份）。",
        "只输出口播稿正文：一行一句，不要板块标题、不要编号、不要 markdown、不要解释。",
    ]
    return "\n".join(lines)


# ---------- 离线六板块模板（无 LLM key 时兜底，如实标注） ----------
def _definition(topic: str) -> list[str]:
    return [
        "先说清楚，这个概念到底指什么。",
        "在东北出马民俗传承里，它有明确说法。",
        "老辈人讲，这套规矩传了好几代。",
        "本源上，是把生活经验归到一套说法里。",
        "常见分法有两种，一种讲传承，一种讲规矩。",
        "再往下分，各地还有不同讲法。",
        "核心内涵，是劝人守本分、修心性。",
        "老百姓最容易误会成什么？以为全是玄乎事。",
        "其实它更像一套老辈的生活道理。",
        "讲透不难，难的是别被带偏。",
    ]


def _detail(topic: str, moan: bool) -> list[str]:
    if moan:
        return [
            "说到这里，往下拆开看更清楚。",
            "常见表现有三种，别自己吓自己。",
            "第一种，心里犯堵，日子照旧过。",
            "第二种，事情不顺，短期内扎堆。",
            "第三种，被人一吓，越想越怕。",
            "对上号也别慌，多是生活正常起伏。",
        ]
    return [
        "具体往下拆，常见情形有三类。",
        "一类是老辈传下来的规矩。",
        "一类是各地不同的做法。",
        "还有一类，是后来被人添上去的。",
        "分清这三类，就不容易被绕进去。",
    ]


def _tradition(moan: bool) -> list[str]:
    if moan:
        return [
            "换个角度，从正统传承说说背后道理。",
            "老辈常拿种地打比方，先扎根再结果。",
            "讲究的是心性稳，不是嘴上热闹。",
            "磨难是考验，不是惩罚，这句要记牢。",
            "传承里看重人怎么做，不是怎么说。",
        ]
    return [
        "换个角度，从正统传承说说背后道理。",
        "老辈常拿种地打比方，先扎根再结果。",
        "讲究的是心性稳，不是嘴上热闹。",
    ]


def _meaning(moan: bool) -> list[str]:
    if moan:
        return [
            "说到这儿，再讲讲它到底有什么意义。",
            "辩证看，考验也是长本事的必经路。",
            "心性修炼，才是这一套的核心。",
            "有人担心，是不是自己摊上大事了。",
            "多半不是，先把日子过稳再看。",
        ]
    return [
        "说到这儿，再讲讲它到底有什么意义。",
        "多半不是摊上大事，先把日子过稳再看。",
    ]


def _expose() -> list[str]:
    return [
        "可偏偏有人拿这套说法做起了生意。",
        "骗子先顺着你的话说，让你觉得被说中。",
        "接着夸大其词，把小事说成大坎。",
        "最后抛出高价破关，报价一个比一个狠。",
        "常见套路就三步：顺着说、往大说、开高价。",
        "骗子会拿民俗说法吓唬你：不办就要出事。",
        "什么情况才值得重视？持续花钱、影响吃饭睡觉。",
        "只是生活正常起伏，就不必往玄处想。",
    ]


def _ending(account: str) -> list[str]:
    return [
        "最后，说几句掏心窝的话。",
        "核心就一句：民俗是文化，套路是生意。",
        "尊重传统，但别迷信。",
        "先审视自己的生活和心态，再看别的。",
        "正信正念，积德行善，踏实过日子。",
        f"这里是{account}，专注民俗科普。",
    ]


def build_offline_script(topic: str, account: str = "三生静心") -> str:
    """无 LLM 时的六板块模板稿。

    short 档按「层次」挑句，不做简单截断——保证板块一的 5 个层次、
    板块五的恐吓标注与打预防针句都保留；full 档全量展开。
    """
    moan = is_moan_topic(topic)
    blocks = [
        _definition(topic),
        _detail(topic, moan),
        _tradition(moan),
        _meaning(moan),
        _expose(),
        _ending(account),
    ]
    if script_style() == "full":
        selected = [list(range(len(b))) for b in blocks]
    else:
        selected = [
            [0, 1, 3, 4, 6, 7],                    # 板块一：正统定义/本源/分类/内涵/误解
            [0, 1, 2, 5] if moan else [0, 1, 2, 4],  # 板块二：分类列举 + 对号入座不恐慌
            [0, 1, 3] if moan else [0, 1],         # 板块三：过渡/比喻/磨难是考验
            [0, 1, 4] if moan else [0, 1],         # 板块四：辩证/心性/回应担心
            [0, 1, 4, 5, 6],                      # 板块五：套路 + 恐吓标注 + 打预防针
            [0, 1, 2, 3, 4],                      # 板块六：4 层（身份句交给风控统一加）
        ]
    out: list[str] = []
    for block, idxs in zip(blocks, selected):
        out.extend(block[i] for i in idxs if i < len(block))
    return "\n".join(out)


# ---------- 文风校验（供人工审核） ----------
ERHUA = ("事儿", "哪儿", "劲儿", "味儿", "门儿", "一会儿", "玩意儿", "空儿")
CLASSICAL = ("之乎", "亦", "乃", "故曰", "皆", "此乃", "所谓者", "矣", "焉")


def lint_script(text: str) -> dict:
    """检查文风要求：儿化音、超长句、文言词。返回问题清单。"""
    sents = [s.strip() for s in re.split(r"[。！？!?\n]+", text) if s.strip()]
    long_sents = [s for s in sents if len(s) > 20]
    too_long = [s for s in sents if len(s) > 25]
    erh = [w for w in ERHUA if w in text]
    classical = [w for w in CLASSICAL if w in text]
    return {
        "句子数": len(sents),
        "平均句长": round(sum(len(s) for s in sents) / max(len(sents), 1), 1),
        "超20字句数": len(long_sents),
        "超20字示例": long_sents[:3],
        "儿化音命中": erh,
        "文言词命中": classical,
        "说明": "每句 15 字为佳属软性要求，超 20 字仅提示；儿化音/文言词/超 25 字视为不通过",
        "通过": not too_long and not erh and not classical,
    }


# 长句切短句的分隔点：中英文逗号/顿号/分号/冒号
_CLAUSE_SEP = re.compile(r"[,，、;；:：]")


def _clauses(sentence: str) -> list[str]:
    """把一个长句按标点切成短子句。"""
    parts = [p.strip() for p in _CLAUSE_SEP.split(sentence) if p.strip()]
    return parts or [sentence.strip()]


def group_sentences(sentences: list[str], max_chars: int = 18) -> list[str]:
    """把口播句切成短句字幕帧（每帧不超过 max_chars 字）。

    旧逻辑只合并不切分，DeepSeek 写的 40+ 字长句会整帧显示，字幕过长。
    现在：先按逗号/顿号/分号/冒号拆成短子句，仍超长的按字数硬切，
    再把相邻短子句拼成一帧（总长不超过 max_chars）。

    画面/配音/分镜/配图仍以本函数输出为唯一来源，下标一一对应，不会乱序。
    max_chars 可用环境变量 SHORTVIDEO_SUBTITLE_MAX_CHARS 覆盖。
    """
    try:
        max_chars = max(8, int(os.environ.get("SHORTVIDEO_SUBTITLE_MAX_CHARS", str(max_chars))))
    except ValueError:
        pass

    frames: list[str] = []
    buf = ""
    for sentence in sentences:
        for clause in _clauses(sentence):
            # 单个子句仍超长，按字数硬切
            while len(clause) > max_chars:
                if buf:
                    frames.append(buf)
                    buf = ""
                frames.append(clause[:max_chars])
                clause = clause[max_chars:]
            if not clause:
                continue
            if not buf:
                buf = clause
            elif len(buf) + len(clause) + 1 <= max_chars:
                buf = f"{buf}，{clause}"
            else:
                frames.append(buf)
                buf = clause
    if buf:
        frames.append(buf)
    return frames or sentences
