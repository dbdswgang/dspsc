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
import os
import shutil
from datetime import datetime
from pathlib import Path

from src import bgm, compose, config, content, hook, risk_control, script_prompt, storyboard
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

    # ---------- 选题/文案 md 产物（本地与云端同构）----------
    @staticmethod
    def _topic_source_note(topic: str) -> str:
        """标注本次选题出自哪个梯队/来源，便于人工复核。"""
        try:
            from src import topic_miner
            data = topic_miner.load_saved_tiers()
            if data:
                for tier in topic_miner.TIERS:
                    if topic in data.get(tier["name"], []):
                        return f"选题词三梯队 · {tier['name']}"
            if topic in content.load_topics():
                return "选题库.md"
        except Exception:
            pass
        return "命令行/环境变量指定"

    def _write_topic_md(self, out_dir: Path, topic: str, ts: str) -> None:
        """把本次自动选题的结果与来源单独写成 选题.md。"""
        lines = [
            "# 本次选题",
            "",
            f"- 选题：{topic}",
            f"- 选题来源：{self._topic_source_note(topic)}",
            f"- 账号：{config.ACCOUNT}",
            f"- 生成时间：{ts}",
            "",
            "> 选题来自仓库 data/ 下的选题词三梯队 / 选题库（本地与云端同一份数据）；",
            "> 若通过 SHORTVIDEO_TOPIC 或命令行指定，则来源标注为手动指定。",
        ]
        (out_dir / "选题.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    @staticmethod
    def _write_script_md(
        out_dir: Path, topic: str, title: str, script: str,
        script_source: str, hook_text: str, hook_source: str, ts: str,
    ) -> None:
        """把本次生成的标题/钩子/完整口播稿单独写成 文案.md。"""
        hook_one_line = " ".join(x.strip() for x in hook_text.splitlines() if x.strip())
        lines = [
            "# 本次文案",
            "",
            f"- 选题：{topic}",
            f"- 标题：{title}",
            f"- 开头钩子：{hook_one_line}（来源：{hook_source}）",
            f"- 文案来源：{script_source}",
            f"- 篇幅档位：{script_prompt.script_style()}",
            f"- 正文字数：{len(script.replace(chr(10), ''))}",
            f"- 生成时间：{ts}",
            "",
            "## 口播稿正文",
            "",
            script.strip(),
            "",
        ]
        (out_dir / "文案.md").write_text("\n".join(lines), encoding="utf-8")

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
        # 选题 / 文案过程单独存 md（本地与云端一致，均随成片 artifact 上传）
        self._write_topic_md(out_dir, topic, ts)
        self._write_script_md(out_dir, topic, title, script, script_source, hook_text, hook_source, ts)
        print(f"[1/7] 选题完成：{topic}")
        print(f"      标题：{title}")
        print(f"      口播稿来源：{script_source}（{script_prompt.script_style()} 档）")
        print(f"      钩子：{hook_text}（{hook_source}）")
        print(f"      风控：限定前缀 {len(risk_report.get('限定前缀', []))} 处 / "
              f"敏感弱化 {len(risk_report.get('敏感词弱化', []))} 处 / "
              f"禁用词 {len(risk_report.get('禁用词替换', []))} 处")

        # 2) 合规检查（对风控改写后的文案复核）
        passed, issues = self.check_compliance(script)
        if not passed:
            print(f"[2/7] 合规检查未通过：{issues}")
        else:
            print(f"[2/7] 合规检查通过（提示 {len(issues)} 条）")

        # 3) 分句合帧 + 配音（先定帧，再按每帧真实时长配音，保证音画同步）
        #    分镜、配图、字幕帧、画面帧、视频片段全部以 frame_texts 为唯一来源，
        #    按下标一一对应，保证合成顺序与时间轴都不会混乱。
        sentences = split_sentences(script)
        # 15 字短句合并成字幕帧，避免六板块稿帧数暴涨
        frame_texts = script_prompt.group_sentences(sentences)

        from src import voice

        wav = work / "voice.wav"
        try:
            # 逐帧合成并拼接：每帧配音时长 = 该帧字幕/画面的显示时长
            engine, audio_durations = voice.synth_timed(frame_texts, wav)
        except voice.TTSError as exc:
            # 如实报错，不跳过、不造假
            raise RuntimeError(f"配音失败（卡在第 3 步 AI 配音）：{exc}") from exc
        duration = compose.probe_duration(wav)
        if abs(duration - sum(audio_durations)) > 0.5:
            print(
                f"[warn] 配音总时长 {duration:.2f}s 与逐帧累计 "
                f"{sum(audio_durations):.2f}s 不一致，将以逐帧时长为准"
            )
        mixed_audio, bgm_info = bgm.mix(wav, duration, work)
        bgm_note = f" + BGM（{bgm_info['来源']}，音量 {bgm_info['音量']}）" if bgm_info.get("启用") else "（BGM 已关闭）"
        print(f"[3/7] 配音完成：{engine}（{len(audio_durations)} 帧逐帧对齐）{bgm_note}")

        # 4) 分镜提示词 + 按分镜顺序配图 + 画面/字幕烧录

        shots: list[dict] = []
        shot_images: list[Path | None] | None = None
        bg_source = ""
        if storyboard.storyboard_enabled():
            shots = storyboard.build_shots(frame_texts, topic=topic, title=title)
            # 分镜表供人工审核，顺序即最终成片顺序
            (out_dir / "分镜提示词.md").write_text(
                storyboard.to_markdown(shots, topic, title), encoding="utf-8"
            )
            (out_dir / "分镜提示词.json").write_text(
                json.dumps(shots, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            shot_images, shot_source = storyboard.generate_images(
                shots, work / "storyboard",
                steps=int(os.environ.get("SHORTVIDEO_STORYBOARD_STEPS", "4")),
            )
            bg_source = shot_source
            print(f"[4/7] 分镜提示词完成：{len(shots)} 镜（顺序即成片顺序）")
            print(f"      分镜配图：{shot_source}")
        else:
            print("[4/7] 分镜已关闭（SHORTVIDEO_STORYBOARD=off），用关键词背景")

        # 顺序自检：分镜数必须等于字幕帧数；配图列表长度须等于字幕帧数
        if shots:
            assert len(shots) == len(frame_texts), "分镜数与字幕帧数不一致"
        if shot_images is not None:
            assert len(shot_images) == len(frame_texts), "配图数与字幕帧数不一致"

        try:
            frames, bg_source = render_frames(
                title, frame_texts, work / "frames",
                account=config.ACCOUNT, topic=topic,
                shot_images=shot_images, bg_source_override=bg_source,
            )
        except FontMissingError as exc:
            raise RuntimeError(f"画面生成失败（卡在第 4 步字幕字体）：{exc}") from exc
        if len(frames) != len(frame_texts) or len(audio_durations) != len(frame_texts):
            raise RuntimeError(
                f"时间轴数量不一致：画面 {len(frames)} / 配音 {len(audio_durations)} / 字幕 {len(frame_texts)}"
            )
        # 字幕时间轴直接取每帧配音的真实时长，不再按总时长平均切分
        write_srt(frame_texts, audio_durations, out_dir / "字幕.srt")
        shutil.copy(wav, out_dir / "配音.wav")
        print(f"[5/7] 画面与字幕完成：{len(frames)} 帧，音频 {duration:.1f}s（逐帧对齐）")
        print(f"      画幅：{config.ASPECT}（{config.VIDEO_WIDTH}x{config.VIDEO_HEIGHT}）"
              f" / 字幕字体：美人篆 / 背景来源：{bg_source}")

        # 5) 合成 16:9 成片
        video = out_dir / "video.mp4"
        try:
            real_duration = compose.compose(
                frames, mixed_audio, video, duration, durations=audio_durations
            )
        except compose.ComposeError as exc:
            raise RuntimeError(f"合成失败（卡在第 5 步成片合成）：{exc}") from exc
        print(f"[6/7] 成片完成：{video}")

        # 7) 发布信息卡（仅物料信息，不含任何自动发布代码）
        cards = {
            "选题": topic,
            "标题": title,
            "开头钩子": hook_text,
            "钩子来源": hook_source,
            "口播稿来源": script_source,
            "选题_md": "选题.md",
            "文案_md": "文案.md",
            "篇幅档位": script_prompt.script_style(),
            "文风校验": script_prompt.lint_script(raw_script),
            "口播稿字数": len(script.replace("\n", "")),
            "视频时长秒": round(real_duration, 2),
            "成片相对路径": str(video.relative_to(self.base)).replace("\\", "/"),
            "字幕文件": "字幕.srt",
            "画幅": f"{config.ASPECT}（{config.VIDEO_WIDTH}x{config.VIDEO_HEIGHT}）",
            "字幕字体": "美人篆",
            "音画同步": "逐帧配音真实时长驱动字幕/画面（非平均切分）",
            "字幕帧数": len(frame_texts),
            "背景来源": bg_source,
            "分镜": {
                "启用": bool(shots),
                "分镜数": len(shots),
                "配图数": sum(1 for x in (shot_images or []) if x is not None),
                "提示词文件": "分镜提示词.md" if shots else "",
                "说明": "分镜→配图→字幕帧→视频片段按下标一一对应，顺序即成片顺序",
            },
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
        print(f"[7/7] 发布信息卡完成：{card_path}")
        return cards
