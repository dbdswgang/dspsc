"""用 Cloudflare Workers AI 免费文生图 API 生成 16:9 背景素材。

免费额度：每天 10,000 Neurons，UTC 00:00 重置，无需信用卡。
模型：@cf/black-forest-labs/flux-1-schnell（FLUX.1 schnell，Apache-2.0，可商用无水印）。
官方文档：https://developers.cloudflare.com/workers-ai/models/flux-1-schnell/
定价页：https://developers.cloudflare.com/workers-ai/platform/pricing/

重要：官方 input schema 只有 prompt 与 steps(<=8)，且 additionalProperties=false。
网传的 width/height/guidance 参数会导致 400 错误，本脚本不使用它们；
出图后用 PIL 中心裁剪为 16:9。

用法：
    python scripts/gen_background.py "金色莲花祥云，暖色调" --theme 修身心性
    python scripts/gen_background.py "..." --out data/素材/背景/通用_xxx.jpg

凭据只从环境变量读取，绝不写进代码/参数：
    CLOUDFLARE_ACCOUNT_ID
    CLOUDFLARE_API_TOKEN      # 需 Workers AI - Read / Edit 权限
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import sys
import urllib.request
from pathlib import Path

MODEL = "@cf/black-forest-labs/flux-1-schnell"
# 定时任务使用的内置中文 prompt（写在 UTF-8 源码里，避免经 shell 传递丢失中文）
DEFAULT_CLOUD_PROMPT = (
    "金色莲花祥云，暖橙色调，禅意宁静，传统中式插画风格，"
    "适合玄学科普视频背景，画面下方留白，无文字"
)
API_TMPL = (
    "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"
)
BASE = Path(__file__).resolve().parents[1]


class GenError(RuntimeError):
    pass


def generate(prompt: str, steps: int = 4) -> bytes:
    """调用 Cloudflare Workers AI，返回 JPEG 字节。"""
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not account or not token:
        raise GenError(
            "缺少凭据：请设置环境变量 CLOUDFLARE_ACCOUNT_ID 和 "
            "CLOUDFLARE_API_TOKEN（只放环境变量/GitHub Secrets，不要写进代码）。"
        )
    if not (1 <= len(prompt) <= 2048):
        raise GenError("prompt 长度须在 1-2048 字符之间")
    steps = max(1, min(int(steps), 8))  # 官方上限 8

    url = API_TMPL.format(account=account, model=MODEL)
    body = json.dumps({"prompt": prompt, "steps": steps}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:800]
        raise GenError(f"API 请求失败 HTTP {exc.code}：{detail}") from exc
    except Exception as exc:
        raise GenError(f"API 请求失败：{exc}") from exc

    if not payload.get("success"):
        errs = payload.get("errors", [])
        raise GenError(f"API 返回错误：{json.dumps(errs, ensure_ascii=False)[:800]}")
    image_b64 = (payload.get("result") or {}).get("image")
    if not image_b64:
        raise GenError(f"API 响应里没有 image 字段：{str(payload)[:500]}")
    try:
        return base64.b64decode(image_b64)
    except Exception as exc:
        raise GenError(f"base64 解码失败：{exc}") from exc


def to_16_9(jpeg_bytes: bytes, out_path: Path, width: int = 1920, height: int = 1080) -> None:
    """把生成的图中心裁剪为 16:9 并保存。"""
    from PIL import Image

    img = Image.open(io.BytesIO(jpeg_bytes)).convert("RGB")
    iw, ih = img.size
    target_ratio = width / height
    if iw / ih > target_ratio:  # 太宽，裁左右
        new_w = int(ih * target_ratio)
        left = (iw - new_w) // 2
        img = img.crop((left, 0, left + new_w, ih))
    elif iw / ih < target_ratio:  # 太高，裁上下
        new_h = int(iw / target_ratio)
        top = (ih - new_h) // 2
        img = img.crop((0, top, iw, top + new_h))
    img = img.resize((width, height), Image.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, quality=92)
    print(f"已保存 16:9 背景图：{out_path}（{width}x{height}）")


def read_gh_event_prompt() -> tuple[str, str, int]:
    """从 GitHub Actions 的 event payload（UTF-8 JSON）读取 prompt/theme/steps。

    workflow_dispatch 的中文输入经 ${{ inputs.xxx }} 注入 shell 会变成 '?'，
    但 event payload 文件里保留原始 UTF-8，从这里读可避免中文丢失。
    """
    event_path = os.environ.get("GITHUB_EVENT_PATH")
    if not event_path or not Path(event_path).exists():
        raise GenError("未找到 GITHUB_EVENT_PATH，无法读取 workflow 输入")
    with open(event_path, encoding="utf-8") as f:
        event = json.load(f)
    inputs = event.get("inputs") or {}
    prompt = str(inputs.get("prompt") or "").strip()
    theme = str(inputs.get("theme") or "").strip()
    try:
        steps = int(inputs.get("steps") or 4)
    except (ValueError, TypeError):
        steps = 4
    if not prompt:
        raise GenError("event payload 里没有 prompt")
    return prompt, theme, steps


def main() -> int:
    ap = argparse.ArgumentParser(description="Cloudflare 免费文生图 -> 16:9 背景素材")
    ap.add_argument("prompt", nargs="?", default="", help="画面描述（中文/英文均可）")
    ap.add_argument("--steps", type=int, default=4, help="扩散步数，1-8，默认 4")
    ap.add_argument("--theme", default="", help="主题文件夹名，如 修身心性；与 --out 二选一")
    ap.add_argument("--out", default="", help="直接指定输出图片路径")
    ap.add_argument("--name", default="AI背景", help="用 --theme 时的文件名前缀")
    ap.add_argument("--from-gh-event", action="store_true",
                    help="从 GitHub Actions event payload 读取 prompt/theme/steps（避免中文经 shell 丢失）")
    ap.add_argument("--default-prompt", action="store_true",
                    help="使用脚本内置中文 prompt（定时任务用）")
    args = ap.parse_args()

    if not args.out and not args.theme and not args.from_gh_event and not args.default_prompt:
        ap.error("请指定 --out 或 --theme")

    prompt, theme, steps = args.prompt, args.theme, args.steps
    if args.from_gh_event:
        prompt, ev_theme, ev_steps = read_gh_event_prompt()
        if ev_theme:
            theme = ev_theme
        steps = ev_steps
    elif args.default_prompt:
        prompt = DEFAULT_CLOUD_PROMPT

    print(f"[文生图] 模型：{MODEL} / steps={steps}")
    print(f"[文生图] 提示词：{prompt}")
    try:
        jpeg = generate(prompt, steps)
        print(f"[文生图] 出图成功，{len(jpeg)} 字节")
        if args.out:
            out = Path(args.out)
            if not out.is_absolute():
                out = BASE / out
        else:
            folder = BASE / "data" / "素材" / "背景" / args.theme
            out = folder / f"{args.name}_{os.environ.get('RUN_ID', 'local')}.jpg"
        to_16_9(jpeg, out)
        return 0
    except GenError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
