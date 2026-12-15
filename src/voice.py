"""AI 配音（TTS）。

默认使用离线 pyttsx3（Windows SAPI / Linux espeak），无需任何 API Key。
可选：设置 TTS_ENGINE=edge 使用 edge-tts（需网络、免费），并安装 edge-tts。
所有密钥/端点仅通过环境变量读取，绝不写死。
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path


class TTSError(RuntimeError):
    pass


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

    voice = os.environ.get("TTS_VOICE", "zh-CN-XiaoxiaoNeural")

    async def _run() -> None:
        communicate = edge_tts.Communicate(text, voice)
        await communicate.save(str(out_mp3))

    try:
        asyncio.run(_run())
    except Exception as exc:
        raise TTSError(f"edge-tts 合成失败：{exc}") from exc
    if not out_mp3.exists() or out_mp3.stat().st_size < 1024:
        raise TTSError("edge-tts 未生成有效音频")
    return f"edge-tts({voice})"
