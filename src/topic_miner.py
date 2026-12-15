"""选题词挖掘：按三梯队模型产出细分主题词。

来源优先级：
1) 配置了 LLM_API_KEY 时，用内置提示词调用大模型，并结合检索素材生成；
2) 未配置时，用内置的主题词种子库（基于公开检索整理），保证离线可用。

重要说明（诚实标注）：
本模块无法直接抓取抖音/快手/视频号的实时热榜（三大平台无公开热榜 API，
第三方数据平台需付费账号）。种子库是基于公开网页检索整理的细分主题词，
并非平台官方实时数据。接入付费数据源时，把数据以文本形式传入 generate() 的
extra_material 参数即可参与生成。
"""
from __future__ import annotations

import json
import os
import re

from . import config

# ---------- 排除规则：宽泛概念词 ----------
EXCLUDE_WORDS = ["仙缘", "打窍", "婴灵", "冤亲债主", "出马仙", "保家仙", "民间信仰", "封建迷信"]

# ---------- 三梯队结构定义 ----------
TIERS = [
    {
        "name": "第一梯队：高搜索核心词",
        "trait": "长尾搜索流量稳定，适合打底内容",
    },
    {
        "name": "第二梯队：高互动痛点词",
        "trait": "评论转发率高，适合涨精准粉",
    },
    {
        "name": "第三梯队：爆款话题词",
        "trait": "自带争议与流量倾斜，适合冲爆款",
    },
]

# ---------- 内置主题词种子库（基于公开检索整理，非平台实时数据）----------
SEED = {
    "第一梯队：高搜索核心词": [
        "立堂口完整流程是怎样的",
        "胡黄白柳灰五大家仙分别指什么",
        "出马和萨满到底有什么区别",
        "香头与弟马分别负责什么",
        "文堂子和武堂子有什么不同",
        "仙家不过山海关的说法从哪来",
        "保家仙的神龛怎么摆放才有讲究",
        "闯关东怎么把华北四大门带到东北",
    ],
    "第二梯队：高互动痛点词": [
        "查事时反复问的三句固定话术是什么",
        "念咒语引导身体反应是怎么做到的",
        "为什么查未来结果总是不顺利",
        "立堂口报价6600元是怎么构成的",
        "查事50元到100元的收费差在哪",
        "身体不适被说成打灾该怎么分辨",
        "被说身上带仙该如何理性应对",
        "家里长辈沉迷看事直播怎么劝",
    ],
    "第三梯队：爆款话题词": [
        "做法事复合收19万后被拉黑全过程",
        "888元斩桃花3588元补运气的连环收费套路",
        "东北就业两条路上岸和出马的梗从哪来",
        "大仙直播看病被记者暗访拆穿实录",
        "铁粉托儿是怎么在直播间带节奏的",
        "先吓后骗的心理话术怎么一步步让人掏钱",
        "明星电影话剧都在讲出马仙是巧合吗",
        "算法为什么越刷玄学越给你推玄学",
    ],
}

# ---------- LLM 提示词（贴合用户原始需求）----------
PROMPT_TEMPLATE = """你是短视频选题策划。请围绕「东北出马民俗、北方民间信仰」，产出细分主题词。

检索范围：抖音、快手、视频号三大平台
时间范围：近7天内的热门数据（如无法获取实时数据，请基于你掌握的知识并明确说明）
检索方向：高搜索量主题、高互动话题、高赞视频核心主题、评论区高频提问

排除规则：
自动过滤以下宽泛概念词：仙缘、打窍、婴灵、冤亲债主、出马仙、保家仙等大而泛的词。
优先输出：细分场景、具体流程、鉴别方法、行业乱象类主题。
要求：全部为细分具体主题，不要宽泛大词。

输出格式：分三梯队，每梯队至少6个主题词，并标注流量属性：
第一梯队：高搜索核心词（长尾搜索流量稳定，适合打底内容）
第二梯队：高互动痛点词（评论转发率高，适合涨精准粉）
第三梯队：爆款话题词（自带争议与流量倾斜，适合冲爆款）

只输出 JSON，结构为：
{"第一梯队：高搜索核心词": ["..."], "第二梯队：高互动痛点词": ["..."], "第三梯队：爆款话题词": ["..."]}

补充检索素材：
{extra_material}
"""


def is_excluded(topic: str) -> bool:
    """命中任一宽泛概念词则排除。"""
    return any(w in topic for w in EXCLUDE_WORDS)


def _call_llm(extra_material: str) -> dict | None:
    # 与文案写稿统一：优先 DeepSeek 密钥，兼容旧名 LLM_API_KEY
    api_key = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("LLM_API_KEY")
    if not api_key:
        return None
    try:
        import urllib.request

        endpoint = os.environ.get(
            "LLM_API_ENDPOINT", "https://api.deepseek.com/chat/completions"
        )
        model = os.environ.get("LLM_MODEL", "deepseek-flash")
        prompt = PROMPT_TEMPLATE.format(extra_material=extra_material or "（无补充素材）")
        body = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
        }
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
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"].strip()
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            return None
        return parsed
    except Exception as exc:
        print(f"[warn] 选题词 LLM 生成失败，降级种子库：{exc}")
        return None


def generate(extra_material: str = "", min_per_tier: int = 6) -> dict:
    """返回三梯队主题词 dict，已按排除规则过滤、每梯队至少 min_per_tier 个。"""
    result = _call_llm(extra_material)
    source = "LLM 生成"
    if not result:
        result = {t["name"]: list(SEED.get(t["name"], [])) for t in TIERS}
        source = "内置种子库（基于公开检索整理，非平台实时数据）"

    cleaned: dict[str, list[str]] = {}
    for tier in TIERS:
        name = tier["name"]
        topics = result.get(name) or []
        if isinstance(topics, str):
            topics = [topics]
        seen = set()
        keep = []
        for t in topics:
            t = str(t).strip()
            if not t or is_excluded(t) or t in seen:
                continue
            seen.add(t)
            keep.append(t)
        # 数量不足时用种子库补足
        if len(keep) < min_per_tier:
            for t in SEED.get(name, []):
                if t not in seen and not is_excluded(t):
                    keep.append(t)
                    seen.add(t)
                if len(keep) >= min_per_tier:
                    break
        cleaned[name] = keep

    cleaned["_来源说明"] = source
    cleaned["_排除规则"] = "已过滤：" + "、".join(EXCLUDE_WORDS)
    return cleaned


def render_markdown(data: dict) -> str:
    """把三梯队结果渲染成 Markdown，供人工查看与选题。"""
    lines = [
        "# 选题词三梯队（东北出马民俗 / 北方民间信仰）",
        "",
        f"> 数据来源：{data.get('_来源说明', '未知')}",
        f"> {data.get('_排除规则', '')}",
        "> 说明：三大平台无公开热榜 API，未接入付费数据源时结果基于公开检索整理，非平台官方实时数据。",
        "",
    ]
    for tier in TIERS:
        name = tier["name"]
        lines += [f"## {name}", f"流量属性：{tier['trait']}", ""]
        for i, t in enumerate(data.get(name, []), 1):
            lines.append(f"{i}. {t}")
        lines.append("")
    return "\n".join(lines)


def save(data: dict | None = None) -> str:
    """生成并保存到 data/选题词三梯队.md，返回相对路径。"""
    data = data or generate()
    config.ensure_dirs()
    path = config.DATA / "选题词三梯队.md"
    path.write_text(render_markdown(data), encoding="utf-8")
    return str(path.relative_to(config.BASE)).replace("\\", "/")


def to_topic_pool(data: dict | None = None) -> list[str]:
    """把三梯队主题词合并为可写入选题库的列表。"""
    data = data or generate()
    out: list[str] = []
    for tier in TIERS:
        for t in data.get(tier["name"], []):
            if t not in out:
                out.append(t)
    return out


def load_saved_tiers() -> dict | None:
    """读取已保存的 data/选题词三梯队.md，还原成 {梯队名: [主题词]}。"""
    path = config.DATA / "选题词三梯队.md"
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    current: str | None = None
    data: dict[str, list[str]] = {}
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            name = m.group(1).strip()
            if name in [t["name"] for t in TIERS]:
                current = name
                data.setdefault(current, [])
            else:
                current = None
            continue
        if current:
            m = re.match(r"^\s*\d+[.)]\s*(.+?)\s*$", line)
            if m and not is_excluded(m.group(1)):
                data[current].append(m.group(1).strip())
    return data or None


def interleaved_pool(data: dict | None = None) -> list[str]:
    """按梯队1→2→3循环穿插，返回一个混合队列。

    例：t1[0],t2[0],t3[0],t1[1],t2[1],t3[1]...
    这样相邻几天分布在不同流量属性的梯队，不会连续打底或连续冲爆款。
    """
    data = data or load_saved_tiers() or generate()
    columns = [data.get(t["name"], []) for t in TIERS]
    out: list[str] = []
    seen: set[str] = set()
    max_len = max((len(c) for c in columns), default=0)
    for i in range(max_len):
        for col in columns:
            if i < len(col):
                t = col[i]
                if t not in seen:
                    seen.add(t)
                    out.append(t)
    return out


def pick_interleaved(
    day_ordinal: int, exclude: list[str] | None = None
) -> tuple[str, str, bool] | None:
    """按日期从穿插队列里取一个选题，自动跳过已发布/被排除的主题。

    exclude: 要跳过的主题列表（传入已发布记录）。为 None 时自动读取已发布记录。
    返回 (选题, 梯队名, 是否跳过了已发布项)；无可用主题返回 None。
    """
    from . import publish_log

    data = load_saved_tiers()
    if not data:
        return None
    pool = interleaved_pool(data)
    if not pool:
        return None

    published = publish_log.load() if exclude is None else exclude
    n = len(pool)
    start = day_ordinal % n
    skipped = False
    for offset in range(n):
        topic = pool[(start + offset) % n]
        if publish_log.is_published(topic, published):
            skipped = True
            continue
        tier_name = ""
        for t in TIERS:
            if topic in data.get(t["name"], []):
                tier_name = t["name"]
                break
        return topic, tier_name, skipped
    return None
