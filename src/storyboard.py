"""逐句分镜提示词生成 + 按分镜顺序配图。

来源：用户提供的《出马玄学口播稿·逐句分镜·水墨风·16:9 横屏通用模板》。
把口播稿的每个「字幕帧文本」转成一个分镜（编号/情绪/景别/象征物/提示词），
再按编号顺序生成 16:9 水墨风配图。

关键设计——顺序对齐：
    分镜[i]  <-  字幕帧[i]  <-  画面帧[i]  <-  视频片段[i]
分镜直接由 kit 里的 frame_texts 生成（与字幕完全同源），配图文件名带序号，
渲染时按 index 取图，因此合成不会错位。

配图后端可切换（环境变量 SHORTVIDEO_IMAGE_BACKEND）：
  - auto（默认）：优先级降级链 HelloGen → image.z.ai → 智谱CogView → Cloudflare。
    每张分镜按顺序尝试，第一个成功的后端胜出；该后端失效（登录态/密钥问题、
    连续失败）即在本次运行内熔断，后续镜直接交给下一后端。最终仍失败才回退背景。
  - hellogen：网页自动化调用 HelloGen 免费 Z-Image Turbo（水墨画质更好），
    本地可用（依赖登录态+Chrome，登录态失效由 auth_guard 自动续期/弹窗重登）。
  - zai / zai-web：复用 image.z.ai 网页登录态直接调其生成接口（GLM-Image，
    16:9 1728x960），仅本地可用；登录态失效会自动弹 Chrome 登录一次。
  - zai-api：官方 Z.AI GLM-Image API（按量付费，$0.015/张），密钥从 ZAI_API_KEY
    环境变量读取，云端 Actions 也能用；出图尺寸 1728x960（16:9）。
  - cogview（别名 cogview-flash / zhipu）：智谱 BigModel 官方免费模型
    CogView-3-Flash，密钥从 BIGMODEL_API_KEY 读取，云端可用；返回图右下角
    有「AI生成」水印，脚本裁掉底部 10% 后输出 16:9（官方去水印参数需签免责声明）。
  - cloudflare：免费 API、云端可用，作为最后的兜底。
可用 SHORTVIDEO_IMAGE_CHAIN 覆盖链顺序（逗号分隔，如 "hellogen,zai,cogview,cloudflare"）。
设为某个具体后端名则只用该后端（不降级）。
凭据缺失或全部后端出图失败时该镜返回 None，渲染回退到关键词背景，并在日志/
信息卡如实标注，不伪造。
"""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path

from . import config

# ---------- 固定基底词（纯正向；绝不把负面词送进生图模型） ----------
# 说明：CogView/GLM-Image/HelloGen/z.ai 均无独立 negative_prompt 通道，
# 中文文生图模型对「不/无/负面：」这类否定理解很差，反而会把提到的概念画出来
# （实测：把「文字、写实照片、西式元素」写进 prompt → 画面出现乱码文字和照片拼贴）。
# 因此 prompt 只含正向画面描述；负面要求改写为正向约束，且只留在人工审核文档里。
BASE_STYLE = (
    "中国水墨画，宣纸质感，写意笔触，墨色浓淡自然，淡彩点缀，"
    "大面积留白，东方民俗意境，安静、神秘、克制、有故事感，"
    "纯风景与静物空镜，画面干净通透"
)
# 仅供人工审核/文档展示，不拼进任何生图 prompt。
NEGATIVE_FOR_REVIEW = (
    "文字、水印、logo、真实神像、佛像、仙家真身、恐怖鬼脸、血腥、"
    "仪式感过强、畸形手指、多余肢体、脸部模糊、低清晰度、杂乱背景、"
    "过多人物、竖屏、9:16、比例错误、黑边、裁切主体、摄影感、写实照片、"
    "3D渲染、CG、油画、厚涂、水彩过度鲜艳、霓虹、高饱和、塑料质感、"
    "现代建筑、西式元素、赛博朋克"
)

# 正向画面约束（替代原负面词）：用「只出现什么」表达，避免模型画出被禁元素。
# 放在 prompt 末尾，强化模型对画风与构图的注意力。
POSITIVE_GUARD = (
    "整幅为手绘水墨意境，仅见自然景物与朴素器物，"
    "留白充足，笔触柔和，色调古雅"
)

# ---------- 情绪词库（来自用户模板） ----------
EMOTIONS = [
    "警示", "心疼", "克制", "释然", "迷茫", "焦虑", "窘迫", "心虚",
    "愧疚", "后悔", "无力", "紧张", "压迫", "孤立", "空落", "警觉",
    "点醒", "安抚", "理性", "希望", "安定", "陪伴", "共鸣", "自省",
    "看穿", "拒绝", "守住", "行动",
]

# 象征物规则：(命中词, 核心象征物[多个变体], 场景, 主情绪, 辅助情绪, 光线, 色彩)
# 只用象征物/空镜，不出现神像、真身、恐怖、血腥（符合用户模板的水墨安全替代）。
# 每个象征物给多个变体，按镜头序号轮换，避免同一文案里反复出现同一画面。
RULES: list[tuple[tuple[str, ...], tuple[str, ...], str, str, list[str], str, str]] = [
    (("钱", "花", "高价", "报价", "转账", "收费", "破财", "铜钱", "算盘"),
     ("空木匣与散落铜钱", "旧秤与几枚铜钱", "翻倒的竹筒与铜钱", "合上的旧账本"),
     "旧木桌边", "警示", ["心疼", "克制"],
     "暖黄烛光", "墨色浓淡、淡赭、暗红点缀"),
    (("香火", "堂口", "供奉", "香炉", "红烛", "保家仙", "跳神"),
     ("旧铜香炉一缕青烟", "香炉中三炷细香", "供桌上一盏长明灯", "半卷经幡垂落"),
     "半掩木门的老堂屋", "神秘", ["克制", "敬畏"],
     "残灯微光", "墨色浓淡、暗红点缀"),
    (("仙家", "师傅", "弟子", "真身", "胡黄白柳"),
     ("无字旧木牌的模糊剪影", "云雾里空置的藤椅", "山门前一双旧布鞋", "半掩的门环与光影"),
     "山门云雾里", "克制", ["警觉", "神秘"],
     "雾中微光", "墨色浓淡、淡青"),
    (("路", "岔", "走", "选择", "门槛", "山门", "窄"),
     ("雾中石阶与岔路", "雨夜两扇小径", "独木桥头一盏灯", "石阶转弯处的脚印"),
     "雨夜山路", "迷茫", ["警觉", "孤立"],
     "雾中微光", "墨色浓淡、淡青"),
    (("家", "日子", "屋檐", "凉茶", "老窗", "炊烟", "过日子", "踏实"),
     ("老村屋与半掩木门", "檐下晾着粗布衣", "窗台一把凉茶壶", "院中石桌与竹椅"),
     "安静家院", "安定", ["陪伴", "安抚"],
     "冷暖对比光", "墨色浓淡、淡赭"),
    (("怕", "吓", "恐慌", "担心", "摊上大事", "出事", "灾"),
     ("门槛内外的冷暖光", "窗纸上晃动的树影", "雨夜里一扇紧闭的门", "空巷尽头的孤灯"),
     "深夜屋门", "压迫", ["紧张", "焦虑"],
     "冷月微光", "冷蓝加暗红点缀"),
    (("镜", "边界", "清醒", "看穿", "误会", "真相"),
     ("旧铜镜里的模糊暗影", "水面一轮破碎月影", "窗棂投下的格状光影", "半展的旧折扇"),
     "老窗月光下", "自省", ["点醒", "理性"],
     "冷月微光", "墨色浓淡、淡青"),
    (("骗", "套路", "吓唬", "夸大", "敛财", "生意", "谎"),
     ("一只将熄的灯笼", "雨檐下歪斜的旧伞", "空荡的旧柜台", "半掉的招牌布幔"),
     "雨夜旧檐下", "看穿", ["警示", "拒绝"],
     "残灯微光", "墨色浓淡、暗红点缀"),
    (("心性", "修", "因果", "福报", "积德", "行善", "正信", "放下", "执念"),
     ("案上一盏小灯", "窗边一盆素心兰", "石阶上扫拢的落叶", "茶盏旁摊开的旧书"),
     "老屋窗边", "释然", ["安定", "希望"],
     "晨光穿雾", "墨色浓淡、淡青、淡赭"),
    (("节气", "冬至", "立冬", "自然", "农时", "观星", "四季", "规律", "古人"),
     ("枯树新芽与远山", "晨雾里的稻田", "檐下冰凌与日出", "一群归雁过山头"),
     "晨雾山野", "希望", ["释然", "安定"],
     "晨光穿雾", "墨色浓淡、淡青"),
    (("最后", "结尾", "总结", "关注", "下期", "科普"),
     ("山巅背影与云海日出", "远山轮廓与一轮朝阳", "云海中的孤松", "石阶尽头透出的天光"),
     "山巅石阶", "释然", ["希望", "安定"],
     "晨光穿雾", "墨色浓淡、淡青、淡赭"),
]

DEFAULT_RULE = (
    ("案上一盏小灯与旧木桌", "窗下摊开的旧书与茶盏", "院中石桌上一把旧扇",
     "廊下一盆素心兰", "雨后青石阶与水洼", "檐角风铃与竹影",
     "老井边的木桶与青苔", "半开的木窗与月光"),
    "老屋静室", "克制", ["自省", "共鸣"],
    "暖黄烛光", "墨色浓淡",
)

# 景别循环：特写→中景→远景空镜→特写……每 3-5 镜插一个空镜做呼吸
SHOT_SIZES = ["特写", "中景", "远景空镜", "特写", "中景", "空镜"]

# 情绪 -> 运镜（水墨风克制：固定/缓推/缓拉/横移为主）
CAMERA_BY_EMOTION = {
    "警示": "缓慢推近", "压迫": "缓慢推近", "紧张": "轻微手持晃动",
    "焦虑": "缓慢推近", "警觉": "变焦", "看穿": "变焦",
    "释然": "缓慢拉远", "安定": "缓慢拉远", "希望": "缓慢拉远",
    "心疼": "缓慢推近", "迷茫": "横移", "孤立": "缓慢拉远",
    "自省": "环绕", "神秘": "空镜缓移", "克制": "固定镜头",
}
CAMERA_SPEED = {
    "缓慢推近": "极慢", "缓慢拉远": "平稳", "横移": "缓慢",
    "空镜缓移": "极慢", "环绕": "缓慢", "变焦": "轻微",
    "固定镜头": "平稳", "轻微手持晃动": "轻微", "升降": "缓慢",
}


def _rule_for(text: str) -> tuple[str, str, str, list[str], str, str]:
    """按文案命中词选象征物/场景/情绪/光线/色彩。

    象征物改成元组后，这里只返回元组本身；具体变体由 build_shots 按镜头序号选，
    保证同一主题下连续镜头画面不重复。
    """
    for words, symbols, scene, emo, extras, light, color in RULES:
        if any(w in text for w in words):
            return symbols, scene, emo, extras, light, color
    return DEFAULT_RULE


def _camera_for(emotion: str, shot_size: str, idx: int, prev: str) -> str:
    """选运镜：情绪优先；空镜用空镜缓移；同景别连续时避免重复运镜。"""
    if "空镜" in shot_size:
        base = "空镜缓移"
    else:
        base = CAMERA_BY_EMOTION.get(emotion, "固定镜头")
    if base == prev and idx % 2 == 1:
        for alt in ("横移", "缓慢推近", "缓慢拉远", "固定镜头"):
            if alt != prev:
                return alt
    return base


def build_shots(
    frame_texts: list[str], topic: str = "", title: str = ""
) -> list[dict]:
    """把每个字幕帧转成一个分镜（严格按输入顺序，数量一一对应）。"""
    shots: list[dict] = []
    prev_camera = ""
    symbol_counts: dict[str, int] = {}  # 同一象征物用过的次数 -> 轮换变体
    for idx, text in enumerate(frame_texts):
        clean = re.sub(r"[。！？!?\n]+$", "", text).strip()
        symbol_pool, scene, emotion, extras, light, color = _rule_for(clean)
        # 按该象征物已出现次数轮换变体，均匀分布，避免同一文案里画面雷同
        pool_key = "|".join(symbol_pool)
        seen = symbol_counts.get(pool_key, 0)
        symbol = symbol_pool[seen % len(symbol_pool)]
        symbol_counts[pool_key] = seen + 1
        shot_size = SHOT_SIZES[idx % len(SHOT_SIZES)]
        camera = _camera_for(emotion, shot_size, idx, prev_camera)
        prev_camera = camera
        speed = CAMERA_SPEED.get(camera, "缓慢")
        # 大标题/角标在左上，字幕主体偏左，故默认右侧留白
        whitespace = "画面右侧留白"
        brief = f"{symbol}，{scene}，{shot_size}，{light}，{color}"
        # 关键：只送正向描述。负面词只在 NEGATIVE_FOR_REVIEW 里供人工审核，
        # 绝不进 prompt——中文生图模型看到「负面：文字/照片」反而会画出它们。
        image_prompt = (
            f"{BASE_STYLE}，{POSITIVE_GUARD}，"
            f"横屏16:9，{brief}，主体偏左，{whitespace}"
        )
        keyword = clean[:12]
        motion = (
            f"镜头{camera}，{speed}速度，"
            + ("自然流动" if "空镜" in shot_size else "轻微电影感动态")
        )
        shots.append({
            "编号": f"{idx + 1:03d}",
            "口播句": clean,
            "口播句关键词": keyword,
            "主情绪": emotion,
            "辅助情绪": "、".join(extras[:2]),
            "景别": shot_size,
            "运镜方式": camera,
            "运镜速度": speed,
            "留白位置": whitespace,
            "核心象征物": symbol,
            "场景": scene,
            "光线": light,
            "色彩": color,
            "提示词简版": brief,
            "图生视频运镜词": motion,
            "文生图提示词": image_prompt,
        })
    return shots


def to_markdown(shots: list[dict], topic: str = "", title: str = "") -> str:
    """输出人工可审核的分镜表 + 完整提示词（用户模板格式）。"""
    lines = [
        f"# 分镜提示词 · {title or topic or '口播稿'}",
        "",
        f"- 选题：{topic}",
        f"- 分镜数：{len(shots)}（与字幕帧、画面帧、视频片段一一对应）",
        "- 统一风格：中国水墨画、宣纸质感、写意、墨色浓淡、淡彩点缀、大面积留白",
        f"- 构图：横屏16:9、主体偏左、右侧留白；仅用象征物/空镜，不含神像与文字",
        f"- 人工审核风控项（不送入生图模型）：{NEGATIVE_FOR_REVIEW}",
        "",
        "## 分镜表",
        "",
        "| 编号 | 口播句关键词 | 主情绪 | 辅助情绪 | 景别 | 运镜方式 | 留白位置 | 核心象征物 | 场景 | 光线 | 色彩 | 提示词简版 | 图生视频运镜词 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in shots:
        lines.append(
            "| " + " | ".join([
                s["编号"], s["口播句关键词"], s["主情绪"], s["辅助情绪"],
                s["景别"], s["运镜方式"], s["留白位置"], s["核心象征物"],
                s["场景"], s["光线"], s["色彩"], s["提示词简版"],
                s["图生视频运镜词"],
            ]) + " |"
        )
    lines += ["", "## 逐镜完整提示词（直接可复制生图）", ""]
    for s in shots:
        lines += [
            f"### {s['编号']}（口播：{s['口播句']}）", "",
            f"文生图：{s['文生图提示词']}", "",
            f"运镜：{s['图生视频运镜词']}", "",
        ]
    return "\n".join(lines)


_GEN_CACHE: object | None = None
_COGVIEW_CACHE: object | None = None


def _gen_module():
    """复用已验证的 Cloudflare 生图函数，避免重复实现。"""
    global _GEN_CACHE
    if _GEN_CACHE is None:
        path = config.BASE / "scripts" / "gen_background.py"
        spec = importlib.util.spec_from_file_location("_wb_gen_background", path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"无法加载生图脚本：{path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _GEN_CACHE = mod
    return _GEN_CACHE


def _cogview_module():
    """复用智谱 CogView-3-Flash 生图 + 裁水印脚本。"""
    global _COGVIEW_CACHE
    if _COGVIEW_CACHE is None:
        path = config.BASE / "scripts" / "cogview_gen.py"
        spec = importlib.util.spec_from_file_location("_wb_cogview_gen", path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"无法加载生图脚本：{path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _COGVIEW_CACHE = mod
    return _COGVIEW_CACHE


def storyboard_enabled() -> bool:
    return os.environ.get("SHORTVIDEO_STORYBOARD", "on").strip().lower() not in (
        "off", "0", "false", "no"
    )


def image_backend() -> str:
    """生图后端：auto（默认降级链）/ hellogen / zai(web) / zai-api / cogview / cloudflare。"""
    backend = os.environ.get("SHORTVIDEO_IMAGE_BACKEND", "auto").strip().lower()
    aliases = {
        "zai-web": "zai",
        "cogview-flash": "cogview",
        "zhipu": "cogview",
        "bigmodel": "cogview",
        "fallback": "auto",
        "priority": "auto",
    }
    return aliases.get(backend, backend)


# 优先级降级链：HelloGen → image.z.ai → 智谱CogView → Cloudflare（最后兜底）
DEFAULT_CHAIN = ("hellogen", "zai", "cogview", "cloudflare")
BACKEND_LABELS = {
    "hellogen": "HelloGen水墨风",
    "zai": "image.z.ai GLM-Image",
    "zai-api": "Z.AI GLM-Image API",
    "cogview": "智谱CogView-3-Flash（已裁水印）",
    "cloudflare": "Cloudflare",
}
# 出现这些字样视为「后端已失效」，立即熔断，剩余镜不再重试它。
# 注意：不能只匹配「登录态」——成功日志里也有「登录态有效」，会误熔断。
FATAL_HINTS = (
    "invalid access token", "http 401", "http 403", "code\":401", "code\":403",
    "api key", "缺少 bigmodel", "缺少 zai_api_key", "额度不足",
    "insufficient", "quota", "auth_fail", "等待登录超时",
    # 网页后端自身崩了（Chrome 页面崩溃），重试无意义，立即熔断
    "page crashed", "target closed", "browser has been closed",
)
# 「登录态」相关：必须与失效语义同时出现才算致命（排除「登录态有效」这类成功日志）
LOGIN_FAIL_HINTS = ("缺少", "失效", "过期", "未找到", "请先运行", "重新登录", "无效")


def _is_fatal(exc: Exception) -> bool:
    msg = f"{type(exc).__name__} {exc}".lower()
    if any(hint in msg for hint in FATAL_HINTS):
        return True
    if "登录态" in msg and any(hint in msg for hint in LOGIN_FAIL_HINTS):
        return True
    return False
# 非致命错误连续失败达到该次数也熔断（避免某后端整体不可用时每张都等超时）
MAX_CONSECUTIVE_FAILS = 2


def backend_chain() -> list[str]:
    """返回本次运行的后端尝试顺序。显式指定单一后端时只返回它（不降级）。"""
    backend = image_backend()
    if backend != "auto":
        return [backend]
    raw = os.environ.get("SHORTVIDEO_IMAGE_CHAIN", "").strip()
    if raw:
        chain = [x.strip().lower() for x in raw.split(",") if x.strip()]
        # 过滤未知后端，保证链里都是可识别的名字
        chain = [b for b in chain if b in BACKEND_LABELS]
        if chain:
            return chain
    return list(DEFAULT_CHAIN)


def _web_credentials_present(backend: str) -> bool:
    """是否配置了网页后端的邮箱密码（用于掉线后无头自动填表重登）。"""
    if backend == "hellogen":
        return bool(os.environ.get("HELLOGEN_EMAIL", "").strip()
                    and os.environ.get("HELLOGEN_PASSWORD", "").strip())
    return bool(os.environ.get("ZAI_EMAIL", "").strip()
                and os.environ.get("ZAI_PASSWORD", "").strip())


def _backend_ready(backend: str) -> tuple[bool, str]:
    """开跑前快速判断后端凭据/登录态是否就位，避免每张图都做无效尝试。"""
    if backend in ("hellogen", "zai"):
        name = ".hellogen-state.json" if backend == "hellogen" else ".zai-state.json"
        script = "hellogen_gen.js" if backend == "hellogen" else "zai_gen.js"
        if not (config.BASE / "scripts" / script).exists():
            return False, "脚本不存在"
        if not (config.BASE / "scripts" / name).exists():
            # 云端无显示器、无弹窗能力：登录态未从 Secret 还原时，若已配置
            # 邮箱密码，交给 gen 脚本内 auth_guard 无头自动登录；否则直接跳过。
            if os.environ.get("SHORTVIDEO_CLOUD") == "1" \
                    or os.environ.get("GITHUB_ACTIONS") == "true":
                if _web_credentials_present(backend):
                    return True, "云端将用邮箱密码自动登录"
                return False, "云端未配置登录态 Secret，也未配置邮箱密码"
            # 本地：gen 脚本内 auth_guard 会自动续期/弹窗登录一次。
            # 有 node_modules 才说明能跑网页自动化。
            if not (config.BASE / "node_modules" / "playwright-core").exists():
                return False, "无登录态且无本地浏览器环境"
        return True, ""
    if backend == "cogview":
        if not (os.environ.get("BIGMODEL_API_KEY", "").strip()
                or os.environ.get("ZHIPU_API_KEY", "").strip()):
            return False, "缺少 BIGMODEL_API_KEY"
        return True, ""
    if backend == "zai-api":
        if not os.environ.get("ZAI_API_KEY", "").strip():
            return False, "缺少 ZAI_API_KEY"
        return True, ""
    if backend == "cloudflare":
        if not (os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
                and os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()):
            return False, "缺少 Cloudflare 凭据"
        return True, ""
    return False, f"未知后端 {backend}"


def _run_node(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    """跑 node 出图脚本；把超时/启动失败转成清晰错误（不把整条命令/prompt 打进日志）。"""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        tail = ""
        if exc.stderr:
            tail = (exc.stderr.decode("utf-8", "ignore") if isinstance(exc.stderr, bytes)
                    else exc.stderr).strip()[-240:]
        raise RuntimeError(f"出图脚本超时（>{timeout}s，可能排队过久）：{tail}") from exc
    except FileNotFoundError as exc:
        raise RuntimeError("找不到 node，请先安装 Node.js") from exc


def _tail(proc: subprocess.CompletedProcess, limit: int = 300) -> str:
    """取错误尾部（开头常是无用的命令/prompt 回显），并去掉 node 的 TLS 警告。"""
    text = (proc.stderr or proc.stdout or "").strip()
    text = "\n".join(
        line for line in text.splitlines()
        if "NODE_TLS_REJECT_UNAUTHORIZED" not in line
        and "trace-warnings" not in line
    ).strip()
    return text[-limit:] or f"进程退出码 {proc.returncode}，无错误输出"


def _gen_with_hellogen(prompt: str, out: Path, timeout: int = 150) -> None:
    """调用 HelloGen 网页自动化脚本生成一张图（同步阻塞）。"""
    script = config.BASE / "scripts" / "hellogen_gen.js"
    if not script.exists():
        raise RuntimeError(f"找不到生图脚本：{script}")
    # 登录态缺失/失效时，脚本内 auth_guard 会先尝试邮箱密码自动登录，再续期/弹窗；
    # 这里不前置拦截，自动登录失败由 node 返回非 0，上层按降级链处理。
    cmd = ["node", str(script), prompt, "--out", str(out), "--aspect", "16:9", "--timeout", str(timeout)]
    proc = _run_node(cmd, timeout + 60)
    # 脚本成功时 stdout 输出 JSON {"ok":true,...}
    if proc.returncode != 0 or '"ok":true' not in proc.stdout.replace(" ", ""):
        raise RuntimeError(f"HelloGen 出图失败：{_tail(proc)}")


def _gen_with_zai_web(prompt: str, out: Path, timeout: int = 150) -> None:
    """调用 image.z.ai 网页自动化脚本生成一张图（同步阻塞，仅本地）。"""
    script = config.BASE / "scripts" / "zai_gen.js"
    if not script.exists():
        raise RuntimeError(f"找不到生图脚本：{script}")
    # 登录态缺失/失效时，脚本内 auth_guard 会先尝试邮箱密码自动登录，再续期/弹窗；
    # 这里不前置拦截，自动登录失败由 node 返回非 0，上层按降级链处理。
    # --api：直接调已抓包确认的站内生成接口，比模拟点击更稳、更快
    cmd = ["node", str(script), prompt, "--out", str(out), "--aspect", "16:9", "--api", "--timeout", str(timeout)]
    proc = _run_node(cmd, timeout + 60)
    if proc.returncode != 0 or '"ok":true' not in proc.stdout.replace(" ", ""):
        raise RuntimeError(f"image.z.ai 出图失败：{_tail(proc)}")


def _gen_with_zai_api(prompt: str, out: Path, timeout: int = 120) -> None:
    """调用 Z.AI 官方 GLM-Image API（按量付费），密钥只读环境变量 ZAI_API_KEY。"""
    key = os.environ.get("ZAI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("缺少 ZAI_API_KEY（官方 GLM-Image API 密钥，按量付费）")
    # 官方推荐 16:9 尺寸：1728x960，宽高均在 512-2048 且为 32 的倍数
    payload = json.dumps({
        "model": "glm-image",
        "prompt": prompt,
        "size": "1728x960",
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.z.ai/api/paas/v4/images/generations",
        data=payload,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    item = (data.get("data") or [{}])[0]
    img_bytes = None
    if item.get("b64_json"):
        img_bytes = base64.b64decode(item["b64_json"])
    elif item.get("url"):
        with urllib.request.urlopen(item["url"], timeout=timeout) as resp:
            img_bytes = resp.read()
    if not img_bytes or len(img_bytes) < 1000:
        raise RuntimeError("Z.AI 返回内容不含可用图片")
    out.write_bytes(img_bytes)


def _generate_one(backend: str, prompt: str, out: Path, steps: int) -> None:
    """用指定后端生成单张图并落到 out（16:9）。失败抛异常，由上层决定降级。"""
    if backend == "hellogen":
        # HelloGen 脚本直接输出 1280x720 的 16:9 图
        _gen_with_hellogen(prompt, out)
    elif backend == "zai":
        # image.z.ai 网页版：脚本按 16:9 出图
        _gen_with_zai_web(prompt, out)
    elif backend == "zai-api":
        # Z.AI 官方 API：1728x960 本身就是 16:9
        _gen_with_zai_api(prompt, out)
    elif backend == "cogview":
        # 智谱免费 CogView-3-Flash：先裁底部水印，再输出 16:9
        cog = _cogview_module()
        raw = cog.generate(prompt)
        cog.crop_watermark_to_16_9(raw, out)
    elif backend == "cloudflare":
        gen = _gen_module()
        jpeg = gen.generate(prompt, steps)
        gen.to_16_9(jpeg, out)
    else:
        raise RuntimeError(f"未知后端 {backend}")


def generate_images(
    shots: list[dict], out_dir: Path, steps: int = 4
) -> tuple[list[Path | None], str]:
    """按分镜编号顺序生成配图，按优先级链自动降级。

    每张图依次尝试链中后端，第一个成功者胜出；失败后端在本次运行内熔断
    （凭据问题立即熔断，其他错误连续失败 MAX_CONSECUTIVE_FAILS 次熔断）。
    返回 (图片路径列表, 来源说明)。列表长度 == 分镜数；全部后端都失败的镜为
    None，由渲染层回退到关键词背景。顺序由 shot['编号'] 保证，不 shuffling。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[Path | None] = [None] * len(shots)
    if not shots:
        return results, "未启用分镜配图"

    chain = backend_chain()
    active: list[str] = []
    for backend in chain:
        ready, reason = _backend_ready(backend)
        if ready:
            active.append(backend)
        else:
            print(f"[info] 后端 {backend} 不可用，本次跳过：{reason}")
    if not active:
        return results, "分镜配图 0 张（所有后端均不可用，回退关键词背景）"

    disabled: dict[str, str] = {}
    consecutive: dict[str, int] = {b: 0 for b in active}
    used: dict[str, int] = {b: 0 for b in active}
    ok = 0

    for shot in shots:
        idx = int(shot["编号"]) - 1
        out = out_dir / f"shot_{shot['编号']}.jpg"
        prompt = shot["文生图提示词"]
        for backend in list(active):  # 用快照遍历，允许循环内熔断移除
            if backend in disabled:
                continue
            try:
                _generate_one(backend, prompt, out, steps)
            except Exception as exc:
                consecutive[backend] += 1
                fatal = _is_fatal(exc)
                reason = str(exc).strip()[:160]
                if fatal or consecutive[backend] >= MAX_CONSECUTIVE_FAILS:
                    disabled[backend] = reason
                    active.remove(backend)
                    print(f"[warn] 后端 {backend} 已熔断（{'凭据/登录失效' if fatal else '连续失败'}）：{reason}")
                else:
                    print(f"[warn] 分镜 {shot['编号']} 后端 {backend} 出图失败，尝试下一后端：{reason}")
                continue
            consecutive[backend] = 0
            used[backend] += 1
            results[idx] = out
            ok += 1
            print(f"[info] 分镜 {shot['编号']} 配图来自 {BACKEND_LABELS.get(backend, backend)}")
            break  # 第一个成功的后端胜出
        else:
            print(f"[warn] 分镜 {shot['编号']} 所有可用后端均失败，回退关键词背景")

    detail = " → ".join(
        f"{BACKEND_LABELS.get(b, b)} {used[b]}" for b in chain if used.get(b)
    ) or "无"
    label = "优先级链" if image_backend() == "auto" else "指定后端"
    source = f"分镜配图 {ok}/{len(shots)} 张（{label}：{detail}，按编号顺序）"
    if disabled:
        source += "；熔断：" + "、".join(
            f"{BACKEND_LABELS.get(b, b)}" for b in disabled
        )
    return results, source
