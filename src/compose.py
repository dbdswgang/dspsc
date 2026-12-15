"""用 ffmpeg 把图片序列 + 音频合成为竖屏 MP4。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from . import config


class ComposeError(RuntimeError):
    pass


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ComposeError(f"命令失败：{' '.join(cmd)}\n{proc.stderr[-2000:]}")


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
    frames: list[Path], audio: Path, out_mp4: Path, duration: float
) -> float:
    """合成视频。返回实际视频时长。

    策略：每张图时长 = 音频总时长 / 图片数；最后 concat 后叠加音频。
    """
    if not frames:
        raise ComposeError("没有可合成的图片帧")
    if not audio.exists():
        raise ComposeError(f"音频不存在：{audio}")

    seg_dir = out_mp4.parent / "_segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    per = duration / len(frames)

    seg_files: list[Path] = []
    for i, frame in enumerate(frames):
        seg = seg_dir / f"seg_{i:04d}.mp4"
        _run([
            config.ffmpeg_bin(), "-y", "-loop", "1",
            "-framerate", str(config.FPS), "-i", str(frame),
            "-t", f"{per:.3f}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-vf", f"scale={config.VIDEO_WIDTH}:{config.VIDEO_HEIGHT}",
            "-an", str(seg),
        ])
        seg_files.append(seg)

    list_file = seg_dir / "concat.txt"
    list_file.write_text(
        "".join(f"file '{p.as_posix()}'\n" for p in seg_files), encoding="utf-8"
    )
    silent = seg_dir / "silent.mp4"
    _run([
        config.ffmpeg_bin(), "-y", "-f", "concat", "-safe", "0",
        "-i", str(list_file), "-c", "copy", str(silent),
    ])

    # 叠加音频，时间戳对齐，取音频与视频较短者
    _run([
        config.ffmpeg_bin(), "-y",
        "-i", str(silent), "-i", str(audio),
        "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
        "-shortest", "-movflags", "+faststart",
        str(out_mp4),
    ])
    if not out_mp4.exists() or out_mp4.stat().st_size < 1024:
        raise ComposeError(f"未生成有效视频：{out_mp4}")
    return probe_duration(out_mp4)
