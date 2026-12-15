"""背景音乐（BGM）生成与混音。

默认用程序生成的一段柔和五声音阶轻音乐——不下载、不抓取任何平台音乐，
无版权风险，纯 Python 标准库实现，离线/云端都能用。
也可设置 BGM_FILE 指向自己的音乐文件（版权由使用者自行负责）。

环境变量：
    SHORTVIDEO_BGM=off  关闭 BGM
    BGM_FILE=/path/x.mp3 使用自有音乐文件
    BGM_VOLUME=0.12      BGM 音量（0-1，默认 0.12，配音清晰优先）
"""
from __future__ import annotations

import array
import math
import os
import subprocess
import wave
from pathlib import Path

from . import config

DEFAULT_VOLUME = 0.12
SAMPLE_RATE = 22050  # BGM 采样率（够用且生成更快）

# 五声音阶（宫商角徵羽）两个八度，柔和循环
MELODY_HZ = (261.63, 293.66, 329.63, 392.00, 440.00, 523.25, 587.33)
MELODY_SEQ = (0, 2, 4, 3, 2, 1, 0, 2, 3, 4, 5, 4, 3, 2, 1, 0)
BASS_SEQ = (0, 3, 2, 4)
NOTE_SECONDS = 0.85

# 免费背景音乐（纯程序生成，零版权风险）：
# 三和弦铺底让听感从"电子单音"变成"有和声的轻音乐"。每行是三个音在 MELODY_HZ
# 中的下标，构成大/小三和弦，随乐句缓慢更替，配少量泛音与颤音增加真实感。
CHORDS = (
    (0, 2, 4),  # 宫和弦 C-E-G
    (3, 5, 0),  # 徵和弦 G-B-D(高八度近似)
    (1, 3, 5),  # 商和弦 D-F-A
    (4, 6, 2),  # 羽和弦 A-C-E
)
CHORD_SECONDS = NOTE_SECONDS * 4


class BGMError(RuntimeError):
    pass


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise BGMError(f"命令失败：{' '.join(cmd)}\n{proc.stderr[-1500:]}")


def volume() -> float:
    try:
        v = float(os.environ.get("BGM_VOLUME", DEFAULT_VOLUME))
    except ValueError:
        return DEFAULT_VOLUME
    return max(0.0, min(1.0, v))


def enabled() -> bool:
    return os.environ.get("SHORTVIDEO_BGM", "").strip().lower() != "off"


def _note(freq: float, seconds: float, amp: float) -> array.array:
    """生成一个带 ADSR 包络的柔和音符（基频 + 少量二次谐波）。"""
    n = int(seconds * SAMPLE_RATE)
    buf = array.array("h")
    attack = int(n * 0.12)
    release = int(n * 0.35)
    for i in range(n):
        if i < attack:
            env = i / max(attack, 1)
        elif i > n - release:
            env = (n - i) / max(release, 1)
        else:
            env = 1.0
        t = i / SAMPLE_RATE
        # 轻微颤音（vibrato）：5Hz 内调制音高，听感更像真实弹拨/吹奏乐器
        vib = 1.0 + 0.004 * math.sin(2 * math.pi * 5.0 * t)
        ph = 2 * math.pi * freq * vib * t
        val = (
            math.sin(ph)
            + 0.22 * math.sin(2 * ph)      # 二次泛音
            + 0.09 * math.sin(3 * ph)      # 三次泛音
        )
        buf.append(int(max(-1.0, min(1.0, val * env * amp)) * 32767))
    return buf


def generate(duration: float, out_wav: Path) -> None:
    """生成 duration 秒的轻音乐到 out_wav（16bit 单声道 wav）。

    生成式轻音乐，无任何第三方素材、零版权风险：
      旋律层：五声音阶 + 二次/三次泛音 + 轻微颤音（vibrato）
      和声层：四和弦缓慢更替的三和弦铺底
      低音层：根音长音
    本地与云端用完全相同算法，离线可复现。
    """
    total = int(duration * SAMPLE_RATE)
    samples = array.array("h", [0]) * total
    note_len = int(NOTE_SECONDS * SAMPLE_RATE)
    chord_len = int(CHORD_SECONDS * SAMPLE_RATE)
    notes = [_note(freq / 2, NOTE_SECONDS, 0.30) for freq in MELODY_HZ]
    bass = [_note(freq / 4, NOTE_SECONDS * 4, 0.16) for freq in MELODY_HZ]

    def add(buf, start, gain):
        for j, v in enumerate(buf):
            if start + j >= total:
                break
            samples[start + j] += int(v * gain)

    # 和声铺底：每个乐句换一次和弦，三个音叠加、音量很轻，只做背景垫
    chord_pos = 0
    ci = 0
    while chord_pos < total:
        chord = CHORDS[ci % len(CHORDS)]
        for n_idx in chord:
            pad = _note(MELODY_HZ[n_idx] / 2, CHORD_SECONDS, 0.10)
            add(pad, chord_pos, 0.45)
        chord_pos += chord_len
        ci += 1

    # 旋律 + 低音
    pos = 0
    idx = 0
    while pos < total:
        mel = notes[MELODY_SEQ[idx % len(MELODY_SEQ)]]
        add(mel, pos, 0.55)
        if idx % 4 == 0:
            b = bass[BASS_SEQ[(idx // 4) % len(BASS_SEQ)]]
            add(b, pos, 1.0)
        pos += note_len
        idx += 1

    # 整段淡入淡出，避免开头/结尾突然出现或截断
    fade_in = min(int(1.2 * SAMPLE_RATE), total // 4)
    fade_out = min(int(2.0 * SAMPLE_RATE), total // 3)
    for i in range(total):
        g = 1.0
        if i < fade_in:
            g *= i / max(fade_in, 1)
        if i > total - fade_out:
            g *= (total - i) / max(fade_out, 1)
        samples[i] = int(max(-32768, min(32767, int(samples[i] * g))))

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(samples.tobytes())


def _prepare_source(duration: float, work: Path) -> tuple[Path, str]:
    custom = os.environ.get("BGM_FILE", "").strip()
    if custom:
        p = Path(custom).expanduser()
        if not p.exists():
            raise BGMError(f"BGM_FILE 指定的文件不存在：{p}")
        return p, f"自有音乐文件 {p.name}（版权由使用者负责）"
    generated = work / "bgm.wav"
    generate(duration, generated)
    return generated, "程序生成五声音阶轻音乐（无版权）"


def mix(voice: Path, duration: float, work: Path) -> tuple[Path, dict]:
    """把配音与 BGM 混成一条最终音轨，返回 (混音音轨, 说明)。"""
    if not enabled():
        return voice, {"启用": False, "说明": "SHORTVIDEO_BGM=off"}

    src, source = _prepare_source(duration, work)
    out = work / "audio_mixed.wav"
    vol = volume()
    filt = (
        f"[0:a]volume=1.0[a0];[1:a]volume={vol}[a1];"
        "[a0][a1]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]"
    )
    _run([
        config.ffmpeg_bin(), "-y",
        "-i", str(voice), "-stream_loop", "-1", "-i", str(src),
        "-filter_complex", filt, "-map", "[a]",
        "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(out),
    ])
    if not out.exists() or out.stat().st_size < 1024:
        raise BGMError("BGM 混音后未生成有效音频")
    return out, {
        "启用": True,
        "来源": source,
        "音量": vol,
        "混音文件": out.name,
    }
