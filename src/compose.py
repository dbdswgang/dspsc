"""用 ffmpeg 把图片序列 + 音频合成为 16:9 MP4。

- 逐帧配音真实时长驱动每段画面显示时长（音画同步）
- 相邻帧之间可加随机转场（xfade），带时长补偿，总时长不变
- 可叠加不定时淡入淡出的文字 logo 与右侧竖排文案
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from . import config, video_fx


class ComposeError(RuntimeError):
    pass


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ComposeError(f"命令失败：{' '.join(cmd)}\n{proc.stderr[-2500:]}")


def probe_duration(audio: Path) -> float:
    """用 ffprobe 读取音频时长（秒）。"""
    cmd = [
        config.ffprobe_bin(),
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "json",
        str(audio),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ComposeError(f"ffprobe 失败：{proc.stderr[-1000:]}")
    try:
        return float(json.loads(proc.stdout)["format"]["duration"])
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        raise ComposeError(f"无法解析音频时长：{proc.stdout[:500]}") from exc


def compose(
    frames: list[Path], audio: Path, out_mp4: Path, duration: float,
    durations: list[float] | None = None,
) -> float:
    """合成视频。返回实际视频时长。

    每张图的显示时长优先取 durations（配音逐帧真实时长，与字幕/画面一一
    对应）；未提供时退回平均切分（兼容旧调用）。

    转场开启时：每段片段增加 T 秒尾巴，用 xfade 按累计 offset 衔接，
    总时长精确回到 sum(durations)，音画不变。
    """
    if not frames:
        raise ComposeError("没有可合成的图片帧")
    if not audio.exists():
        raise ComposeError(f"音频不存在：{audio}")

    seg_dir = out_mp4.parent / "_segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    if durations is not None:
        if len(durations) != len(frames):
            raise ComposeError(
                f"逐帧时长数量 {len(durations)} 与画面帧数 {len(frames)} 不一致"
            )
        seg_durations = [float(x) for x in durations]
    else:
        per = duration / len(frames)
        seg_durations = [per] * len(frames)

    n = len(frames)
    use_xfade = video_fx.transition_enabled() and n > 1
    T = video_fx.TRANSITION_SEC
    # 转场尾巴：前 n-1 段各加 T；最后一段不加。xfade 抵消后总时长=sum(durations)
    seg_lengths = [d + (T if i < n - 1 else 0) for i, d in enumerate(seg_durations)]

    seg_files: list[Path] = []
    for i, frame in enumerate(frames):
        seg = seg_dir / f"seg_{i:04d}.mp4"
        _run([
            config.ffmpeg_bin(), "-y", "-loop", "1",
            "-framerate", str(config.FPS), "-i", str(frame),
            "-t", f"{seg_lengths[i]:.6f}",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-vf", f"scale={config.VIDEO_WIDTH}:{config.VIDEO_HEIGHT}",
            "-an", str(seg),
        ])
        seg_files.append(seg)

    # 构造视频滤镜链：转场 -> 叠加文字特效
    inputs: list[str] = []
    for seg in seg_files:
        inputs += ["-i", str(seg)]

    fc_parts: list[str] = []
    if use_xfade:
        xf, xf_out = video_fx.build_xfade_filter(n, seg_durations, T)
        fc_parts.append(xf)
        cur_label = xf_out
    else:
        # 无转场：先 concat 成一路
        list_file = seg_dir / "concat.txt"
        list_file.write_text(
            "".join(f"file '{p.as_posix()}'\n" for p in seg_files), encoding="utf-8"
        )
        inputs = ["-f", "concat", "-safe", "0", "-i", str(list_file)]
        cur_label = "0:v"

    with_logo = video_fx.logos_enabled()
    with_vertical = video_fx.vertical_enabled()
    if with_logo or with_vertical:
        font = video_fx.copy_font_ascii(seg_dir)
        vf_file = video_fx.write_vertical_file(seg_dir) if with_vertical else Path("")
        ov, ov_out = video_fx.build_overlay_filters(
            font, vf_file, with_logo, with_vertical, in_label=cur_label
        )
        if ov:
            fc_parts.append(ov)
            cur_label = ov_out

    filter_complex = ";".join(p for p in fc_parts if p)

    # 叠加音频，时间戳对齐，取音频与视频较短者
    cmd = [config.ffmpeg_bin(), "-y", *inputs, "-i", str(audio)]
    if filter_complex:
        cmd += ["-filter_complex", filter_complex, "-map", f"[{cur_label}]"]
    else:
        cmd += ["-map", "0:v"]
    # 音频输入下标 = 图片输入个数（xfade 时是 n 路，concat 时是 1 路）
    n_video_inputs = n if use_xfade else 1
    cmd += [
        "-map", f"{n_video_inputs}:a",
        "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest", "-movflags", "+faststart",
        str(out_mp4),
    ]
    _run(cmd)
    if not out_mp4.exists() or out_mp4.stat().st_size < 1024:
        raise ComposeError(f"未生成有效视频：{out_mp4}")
    return probe_duration(out_mp4)
