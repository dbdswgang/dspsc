"""ShortVideoKit —— 玄学科普短视频工作流对外主入口。

用法：
    from kit import ShortVideoKit
    k = ShortVideoKit()
    k.check_compliance("二十四节气科普")   # -> (True, [])
    k.latest_card()                       # -> dict | None
    result = k.run()                       # 走完整流程，产出成片 + 发布信息卡
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from src import bgm, compose, config, content, hook, risk_control, script_prompt
from src.compliance import check_compliance
from src.visual import FontMissingError, render_frames, split_sentences, write_srt


class ShortVideoKit:
    def __init__(self, base: Path | None = None):
        # base 仅用于测试隔离；默认走 config.BASE（基于 __file__）
        self.base = Path(base) if base else config.BASE
        self.pending = self.base / "成片" / "待审核"

    # ---------- 对外合规接口 ----------
    def check_compliance(self, text: str) -> tuple[bool, list[str]]:
        return check_compliance(text)

    # ---------- 对外信息卡接口 ----------
    def latest_card(self) -> dict | None:
        """读取最近一次生成的发布信息卡；没有则返回 None。"""
        if not self.pending.exists():
            return None
        cards = sorted(
            self.pending.glob("*/发布信息卡.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if not cards:
            return None
        try:
            return json.loads(cards[0].read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

    # ---------- 完整流程 ----------
    def run(self, topic: str | None = None) -> dict:
        config.ensure_dirs()
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = self.pending / ts
        work = out_dir / "_work"
        out_dir.mkdir(parents=True, exist_ok=True)
        work.mkdir(parents=True, exist_ok=True)

        # 1) 选题 -> 标题 -> 口播稿 -> 开头钩子 -> 风控改写
        topic = topic or content.pick_topic()
        title = content.make_title(topic)
        raw_script, script_source = content.make_script_with_meta(topic)
        script, hook_text, hook_source = hook.attach(topic, raw_script)
        script, risk_report = risk_control.apply(
            script, topic, hook_text, account=config.ACCOUNT
        )
        (out_dir / "口播稿.txt").write_text(script, encoding="utf-8")
        (out_dir / "风控报告.md").write_text(
            risk_control.format_report_md(risk_report, ts), encoding="utf-8"
        )
        print(f"[1/6] 选题完成：{topic}")
        print(f"      标题：{title}")
        print(f"      口播稿来源：{script_source}（{script_prompt.script_style()} 档）")
        print(f"      钩子：{hook_text}（{hook_source}）")
        print(f"      风控：限定前缀 {len(risk_report.get('限定前缀', []))} 处 / "
              f"敏感弱化 {len(risk_report.get('敏感词弱化', []))} 处 / "
              f"禁用词 {len(risk_report.get('禁用词替换', []))} 处")

        # 2) 合规检查（对风控改写后的文案复核）
        passed, issues = self.check_compliance(script)
        if not passed:
            print(f"[2/6] 合规检查未通过：{issues}")
        else:
            print(f"[2/6] 合规检查通过（提示 {len(issues)} 条）")

        # 3) 配音
        from src import voice

        wav = work / "voice.wav"
        try:
            engine = voice.synth(script, wav)
        except voice.TTSError as exc:
            # 如实报错，不跳过、不造假
            raise RuntimeError(f"配音失败（卡在第 3 步 AI 配音）：{exc}") from exc
        duration = compose.probe_duration(wav)
        mixed_audio, bgm_info = bgm.mix(wav, duration, work)
        bgm_note = f" + BGM（{bgm_info['来源']}，音量 {bgm_info['音量']}）" if bgm_info.get("启用") else "（BGM 已关闭）"
        print(f"[3/6] 配音完成：{engine}{bgm_note}")

        # 4) 画面 + 字幕烧录（16:9 横屏 + 美人篆字幕 + 按文案匹配背景图）
        sentences = split_sentences(script)
        # 15 字短句合并成字幕帧，避免六板块稿帧数暴涨（画面与字幕同步）
        frame_texts = script_prompt.group_sentences(sentences)
        try:
            frames, bg_source = render_frames(
                title, frame_texts, work / "frames",
                account=config.ACCOUNT, topic=topic,
            )
        except FontMissingError as exc:
            raise RuntimeError(f"画面生成失败（卡在第 4 步字幕字体）：{exc}") from exc
        per = duration / max(len(frame_texts), 1)
        write_srt(frame_texts, [per] * len(frame_texts), out_dir / "字幕.srt")
        shutil.copy(wav, out_dir / "配音.wav")
        print(f"[4/6] 画面与字幕完成：{len(frames)} 帧，音频 {duration:.1f}s")
        print(f"      画幅：{config.ASPECT}（{config.VIDEO_WIDTH}x{config.VIDEO_HEIGHT}）"
              f" / 字幕字体：美人篆 / 背景来源：{bg_source}")

        # 5) 合成 16:9 成片
        video = out_dir / "video.mp4"
        try:
            real_duration = compose.compose(frames, mixed_audio, video, duration)
        except compose.ComposeError as exc:
            raise RuntimeError(f"合成失败（卡在第 5 步成片合成）：{exc}") from exc
        print(f"[5/6] 成片完成：{video}")

        # 6) 发布信息卡（仅物料信息，不含任何自动发布代码）
        cards = {
            "选题": topic,
            "标题": title,
            "开头钩子": hook_text,
            "钩子来源": hook_source,
            "口播稿来源": script_source,
            "篇幅档位": script_prompt.script_style(),
            "文风校验": script_prompt.lint_script(raw_script),
            "口播稿字数": len(script.replace("\n", "")),
            "视频时长秒": round(real_duration, 2),
            "成片相对路径": str(video.relative_to(self.base)).replace("\\", "/"),
            "字幕文件": "字幕.srt",
            "画幅": f"{config.ASPECT}（{config.VIDEO_WIDTH}x{config.VIDEO_HEIGHT}）",
            "字幕字体": "美人篆",
            "背景来源": bg_source,
            "配音引擎": engine,
            "BGM": bgm_info,
            "账号名": config.ACCOUNT,
            "合规检查": {"通过": passed, "提示": issues},
            "风控报告": risk_report,
            "风控报告文件": "风控报告.md",
            "发布时间建议": "人工审核后，在平台官方『定时发布』入口手动设置",
            "话题标签建议": [topic, "科普", "传统文化"],
            "生成时间": ts,
            "审核状态": "待人工审核",
        }
        card_path = out_dir / "发布信息卡.json"
        card_path.write_text(
            json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"[6/6] 发布信息卡完成：{card_path}")
        return cards
