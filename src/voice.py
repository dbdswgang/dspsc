"""AI 配音（TTS）。

默认使用离线 pyttsx3（Windows SAPI / Linux espeak），无需任何 API Key。
可选：设置 TTS_ENGINE=edge 使用 edge-tts（需网络、免费），并安装 edge-tts。
所有密钥/端点仅通过环境变量读取，绝不写死。
"""
from __future__ import annotations

import os
import subprocess
import wave
from pathlib import Path

from . import config


class TTSError(RuntimeError):
    pass


def synth_timed(texts: list[str], out_wav: Path) -> tuple[str, list[float]]:
    """逐帧配音并拼接，返回 (引擎名, 每帧真实时长秒)。

    关键：不再把整段稿子一次性合成后再按“总时长/帧数”平均切分。
    每帧（字幕/画面/分镜的最小单位）单独合成一段音频，探测真实时长后
    按顺序拼接成完整音轨。这样字幕出现时间、画面切换时间与实际朗读的
    句子严格一一对应，彻底解决“声音和字幕对不上”。

    临时片段存到 out_wav 同级的 _tts_segments，完成后清理。
    """
    if not texts:
        raise TTSError("没有可配音的文本")
    engine = os.environ.get("TTS_ENGINE", "local").lower()
    tmp = out_wav.parent / "_tts_segments"
    tmp.mkdir(parents=True, exist_ok=True)
    segs: list[Path] = []
    durations: list[float] = []
    label = ""

    for i, text in enumerate(texts):
        if engine == "edge":
            raw = tmp / f"raw_{i:04d}.mp3"
            label = _synth_edge(text, raw)
        else:
            raw = tmp / f"raw_{i:04d}.wav"
            label = _synth_local(text, raw)
        seg = tmp / f"seg_{i:04d}.wav"
        proc = subprocess.run(
            [
                config.ffmpeg_bin(), "-y", "-i", str(raw),
                "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(seg),
            ],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            raise TTSError(f"配音片段转换失败（第 {i + 1} 帧）：{proc.stderr[-500:]}")
        with wave.open(str(seg), "rb") as w:
            dur = w.getnframes() / float(w.getframerate())
        if dur <= 0:
            raise TTSError(f"第 {i + 1} 帧配音时长异常：{dur}")
        durations.append(dur)
        segs.append(seg)

    list_file = tmp / "concat.txt"
    # concat 清单里的路径必须写成绝对路径：ffmpeg 会把相对路径解析为
    # 相对于清单文件自身所在目录，导致在 Windows 上拼错路径。
    list_file.write_text(
        "".join(f"file '{p.resolve().as_posix()}'\n" for p in segs), encoding="utf-8"
    )
    proc = subprocess.run(
        [
            config.ffmpeg_bin(), "-y", "-f", "concat", "-safe", "0",
            "-i", str(list_file), "-c:a", "pcm_s16le", str(out_wav),
        ],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise TTSError(f"配音拼接失败：{proc.stderr[-800:]}")
    if not out_wav.exists() or out_wav.stat().st_size < 1024:
        raise TTSError("拼接后未生成有效配音文件")

    for p in tmp.glob("*"):
        if p.is_file():
            p.unlink()
    try:
        tmp.rmdir()
    except OSError:
        pass
    return label, durations


def synth(text: str, out_wav: Path) -> str:
    """把 text 合成到 out_wav，返回引擎名称。失败抛出 TTSError。"""
    engine = os.environ.get("TTS_ENGINE", "local").lower()
    if engine == "edge":
        return _synth_edge(text, out_wav)
    return _synth_local(text, out_wav)


def _synth_local(text: str, out_wav: Path) -> str:
    try:
        import pyttsx3
    except ImportError as exc:
        raise TTSError(
            "缺少 pyttsx3，请执行：python -m pip install pyttsx3 pypiwin32"
        ) from exc
    try:
        engine = pyttsx3.init()
        rate = os.environ.get("TTS_RATE", "-20")
        try:
            engine.setProperty("rate", int(rate))
        except (ValueError, TypeError):
            pass
        engine.save_to_file(text, str(out_wav))
        engine.runAndWait()
    except Exception as exc:
        raise TTSError(f"本地 TTS 合成失败：{exc}") from exc
    if not out_wav.exists() or out_wav.stat().st_size < 1024:
        raise TTSError("本地 TTS 未生成有效音频，请检查系统是否安装中文语音包")
    return "pyttsx3(local)"


def _synth_edge(text: str, out_mp3: Path) -> str:
    try:
        import asyncio

        import edge_tts
    except ImportError as exc:
        raise TTSError("TTS_ENGINE=edge 需要：python -m pip install edge-tts") from exc

    # 默认云健（男声·激情有力），配低沉参数最接近「霸气青叔」的成熟气场。
    # 云扬（zh-CN-YunyangNeural）为沉稳播报风，可用 TTS_VOICE 环境变量切回。
    voice = os.environ.get("TTS_VOICE", "zh-CN-YunjianNeural")
    rate = os.environ.get("TTS_RATE_EDGE", "-8%")   # 降速显沉稳
    pitch = os.environ.get("TTS_PITCH_EDGE", "-8Hz")  # 降调显霸气

    async def _run() -> None:
        communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
        await communicate.save(str(out_mp3))

    try:
        asyncio.run(_run())
    except Exception as exc:
        raise TTSError(f"edge-tts 合成失败：{exc}") from exc
    if not out_mp3.exists() or out_mp3.stat().st_size < 1024:
        raise TTSError("edge-tts 未生成有效音频")
    return f"edge-tts({voice}, rate={rate}, pitch={pitch})"
