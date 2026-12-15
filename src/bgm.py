"""背景音乐（BGM）挑选、无缝循环与混音。

来源优先级：
  1. BGM_FILE 显式指定的音乐文件
  2. bgm/ 文件夹里随机挑一首（用户上传，版权自行负责）
  3. 程序生成五声音阶轻音乐（无版权兜底，离线/云端都能用）

用户上传的音乐会先生成"首尾无缝衔接"的循环体（跨淡处理），
再无限循环并裁剪到与口播等长，开头淡入、结尾淡出。

环境变量：
    SHORTVIDEO_BGM=off    关闭 BGM
    BGM_FILE=/path/x.mp3  指定自有音乐文件（最高优先级）
    BGM_DIR=/path/dir     覆盖 bgm/ 文件夹路径
    BGM_VOLUME=0.12       BGM 音量（0-1，默认 0.12，配音清晰优先）
"""
from __future__ import annotations

import array
import math
import os
import random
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


# 用户上传 BGM 支持的扩展名
AUDIO_EXTS = (
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".wma", ".opus", ".aiff", ".aif",
)


def _bgm_dir() -> Path:
    custom = os.environ.get("BGM_DIR", "").strip()
    if custom:
        return Path(custom).expanduser()
    return config.BGM_DIR


def _random_upload() -> Path | None:
    """从 BGM 文件夹随机挑一首音频，没有就返回 None。"""
    folder = _bgm_dir()
    if not folder.exists():
        return None
    files = [
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in AUDIO_EXTS
    ]
    if not files:
        return None
    return random.choice(sorted(files))


def _decode_wav(src: Path, work: Path) -> Path:
    """把任意支持的音频解码成 44100Hz 立体声 s16le wav。"""
    out = work / "bgm_decoded.wav"
    _run([
        config.ffmpeg_bin(), "-y", "-i", str(src),
        "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(out),
    ])
    if not out.exists() or out.stat().st_size < 1024:
        raise BGMError(f"无法解码音乐文件：{src}")
    return out


def _seamless_loop(decoded: Path, work: Path, xfade: float = 0.6) -> Path:
    """生成首尾等功率交叉淡化衔接的循环体 wav，使拼接处无跳变。"""
    with wave.open(str(decoded), "rb") as w:
        ch = w.getnchannels()
        rate = w.getframerate()
        data = array.array("h")
        data.frombytes(w.readframes(w.getnframes()))
    n_frames = len(data) // ch
    f = int(xfade * rate)
    # 源太短时缩短交叉区，保证前后都留得住
    if n_frames < 2 * f + rate:
        f = max(1, n_frames // 8)
    if f < 2:
        return decoded
    split = n_frames - f
    core = data[: split * ch]
    bridge = array.array("h", [0]) * (f * ch)
    for i in range(f):
        t = (i / (f - 1)) * (math.pi / 2)
        ca, sa = math.cos(t), math.sin(t)
        tail_i = (split + i) * ch
        head_i = i * ch
        for c in range(ch):
            v = data[tail_i + c] * ca + data[head_i + c] * sa
            bridge[i * ch + c] = int(max(-32768, min(32767, v)))
    out = work / "bgm_loop.wav"
    with wave.open(str(out), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((core + bridge).tobytes())
    return out


def _prepare_source(duration: float, work: Path) -> tuple[Path, str, bool]:
    """返回 (源路径, 来源说明, 是否用户音乐需无缝循环处理)。"""
    # 1) 显式指定优先级最高
    custom = os.environ.get("BGM_FILE", "").strip()
    if custom:
        p = Path(custom).expanduser()
        if not p.exists():
            raise BGMError(f"BGM_FILE 指定的文件不存在：{p}")
        return p, f"自有音乐文件 {p.name}（版权由使用者负责）", True
    # 2) bgm/ 文件夹随机挑一首
    uploaded = _random_upload()
    if uploaded:
        return (
            uploaded,
            f"bgm/ 文件夹随机挑选：{uploaded.name}（版权由使用者负责）",
            True,
        )
    # 3) 程序生成兜底（离线/云端无上传音乐时）
    generated = work / "bgm.wav"
    generate(duration, generated)
    return generated, "程序生成五声音阶轻音乐（无版权）", False


def mix(voice: Path, duration: float, work: Path) -> tuple[Path, dict]:
    """把配音与 BGM 混成一条最终音轨，返回 (混音音轨, 说明)。

    用户上传的音乐会先做首尾无缝衔接，再循环并严格裁剪到与口播等长；
    开头淡入、结尾淡出，避免突然出现/中断。
    """
    if not enabled():
        return voice, {"启用": False, "说明": "SHORTVIDEO_BGM=off"}

    src, source, need_loop = _prepare_source(duration, work)
    loop_note = ""
    if need_loop:
        # 用户音乐：解码后做首尾跨淡，生成可无缝衔接的循环体
        xf = os.environ.get("BGM_XFADE", "").strip().lower() not in ("0", "off", "false")
        try:
            decoded = _decode_wav(src, work)
            if xf:
                loop_src = _seamless_loop(decoded, work)
                loop_note = "；首尾交叉淡化无缝循环"
            else:
                loop_src = decoded
                loop_note = "；直接循环"
        except (BGMError, OSError, ValueError) as exc:
            # 解码/处理失败则退回源文件，保证成片不中断
            loop_src = src
            loop_note = f"；无缝处理失败改用源文件循环（{str(exc)[:80]}）"
    else:
        loop_src = src
        loop_note = "；单次播放（按口播时长生成）"

    out = work / "audio_mixed.wav"
    vol = volume()
    # 结尾淡出起点：留 2 秒淡出；口播很短时缩短淡入淡出，避免吃掉配音
    fade_in = min(1.5, duration / 10) if duration > 0 else 0.5
    fade_out_start = max(duration - 2.0, 0.0)
    filt = (
        f"[0:a]volume=1.0[a0];"
        f"[1:a]volume={vol},afade=t=in:st=0:d={fade_in:.2f},"
        f"afade=t=out:st={fade_out_start:.2f}:d=2.0[a1];"
        "[a0][a1]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]"
    )
    _run([
        config.ffmpeg_bin(), "-y",
        "-i", str(voice), "-stream_loop", "-1", "-i", str(loop_src),
        "-filter_complex", filt, "-map", "[a]",
        "-t", f"{duration:.3f}",
        "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(out),
    ])
    if not out.exists() or out.stat().st_size < 1024:
        raise BGMError("BGM 混音后未生成有效音频")
    return out, {
        "启用": True,
        "来源": source + loop_note,
        "音量": vol,
        "混音文件": out.name,
        "循环": "循环至口播结束（首尾无缝衔接 + 淡入淡出）" if need_loop else "单次播放",
    }
