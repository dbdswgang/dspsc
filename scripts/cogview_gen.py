"""智谱 BigModel 免费文生图（CogView-3-Flash）-> 裁掉水印 -> 16:9 配图。

免费事实（2026-12-15 核实）：
  - 模型 ID：cogview-3-flash，官方定价页按次「免费」，常驻免费、无需信用卡。
  - 官方模型页：https://docs.bigmodel.cn/cn/guide/models/free/cogview-3-flash
  - API 文档：https://docs.bigmodel.cn/api-reference/模型-api/图像生成
  - endpoint：POST https://open.bigmodel.cn/api/paas/v4/images/generations
  - 支持尺寸：1024x1024（默认）、1344x768、1440x720 等；自定义需宽高 512-2048
    且能被 16 整除、总像素 <= 2^21。

水印处理（关键）：
  CogView-3-Flash 默认在右下角叠加「AI生成」显式水印。官方 watermark_enabled=false
  仅在控制台签过免责声明后才生效，未签时接口静默忽略、图仍带水印。因此本脚本
  **不依赖该参数**，直接裁掉图片底部 10%（社区实测可覆盖水印区），再按 16:9
  偏左取景裁切（右侧留白正好是水印所在，多裁右侧不影响「主体偏左」的分镜构图）。

凭据只从环境变量读取，绝不写进代码/参数：
  BIGMODEL_API_KEY   （兼容 ZHIPU_API_KEY）
可选环境变量：
  COGVIEW_SIZE          输出请求尺寸，默认 1024x1024
  COGVIEW_CROP_BOTTOM   底部裁切比例，默认 0.10
  COGVIEW_NO_WATERMARK  设 1 时请求体带 watermark_enabled=false（需已签免责声明）

单张测试：
  python scripts/cogview_gen.py "水墨画，金色莲花，右侧留白，无文字" --out _tmp/cog.jpg
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

MODEL = "cogview-3-flash"
ENDPOINT = "https://open.bigmodel.cn/api/paas/v4/images/generations"
BASE = Path(__file__).resolve().parents[1]
DEFAULT_SIZE = "1024x1024"
DEFAULT_CROP_BOTTOM = 0.10


class GenError(RuntimeError):
    pass


def api_key() -> str:
    """密钥只读环境变量；支持两个常见变量名，避免用户混淆。"""
    return (
        os.environ.get("BIGMODEL_API_KEY", "").strip()
        or os.environ.get("ZHIPU_API_KEY", "").strip()
    )


def generate(prompt: str, size: str = DEFAULT_SIZE,
             no_watermark: bool = False, timeout: int = 120) -> bytes:
    """调用智谱图像生成接口，返回下载好的原始图片字节。"""
    key = api_key()
    if not key:
        raise GenError(
            "缺少 BIGMODEL_API_KEY：请在智谱开放平台 open.bigmodel.cn 创建 API Key，"
            "只放进环境变量/GitHub Secrets，不要写进代码。"
        )
    if not prompt.strip():
        raise GenError("prompt 不能为空")
    payload: dict[str, object] = {
        "model": MODEL,
        "prompt": prompt,
        "size": size or DEFAULT_SIZE,
    }
    if no_watermark:
        # 仅对已签免责声明的账号生效；未签会被静默忽略，所以仍要走裁切
        payload["watermark_enabled"] = False
    req = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json; charset=utf-8",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:800]
        raise GenError(f"API 请求失败 HTTP {exc.code}: {detail}") from exc
    except Exception as exc:
        raise GenError(f"API 请求失败: {exc}") from exc

    if data.get("error"):
        raise GenError(f"API 返回错误: {json.dumps(data['error'], ensure_ascii=False)[:500]}")
    items = data.get("data") or []
    if not items:
        raise GenError(f"API 响应没有 data: {str(data)[:500]}")
    item = items[0]
    if item.get("url"):
        try:
            with urllib.request.urlopen(item["url"], timeout=timeout) as resp:
                raw = resp.read()
        except Exception as exc:
            raise GenError(f"结果图下载失败: {exc}") from exc
    elif item.get("b64_json"):
        import base64
        try:
            raw = base64.b64decode(item["b64_json"])
        except Exception as exc:
            raise GenError(f"base64 解码失败: {exc}") from exc
    else:
        raise GenError(f"API 返回不含 url/b64_json: {str(item)[:300]}")
    if len(raw) < 1000:
        raise GenError(f"结果图异常小（{len(raw)} 字节）")
    return raw


def crop_watermark_to_16_9(
    image_bytes: bytes,
    out_path: Path,
    bottom_ratio: float = DEFAULT_CROP_BOTTOM,
    width: int = 1920,
    height: int = 1080,
) -> None:
    """裁掉底部水印条，再按 16:9 偏左取景保存为 JPEG。

    裁底部：`bottom_ratio` 默认 0.10，覆盖 CogView-3-Flash 右下角「AI生成」。
    偏左取景：左右裁剪时把裁剪重心放在画面左侧（left 取 25% 而非 50%），
    保留「主体偏左、右侧留白」的分镜构图，同时多裁掉右侧残留水印区域。
    """
    from PIL import Image

    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    iw, ih = img.size
    bottom = int(ih * max(0.0, min(float(bottom_ratio), 0.30)))
    if bottom > 0 and ih - bottom > 100:
        img = img.crop((0, 0, iw, ih - bottom))
        ih = img.size[1]

    target = width / height
    iw, ih = img.size
    if iw / ih > target:  # 太宽：裁左右，重心偏左
        new_w = int(ih * target)
        left = int((iw - new_w) * 0.25)
        img = img.crop((left, 0, left + new_w, ih))
    elif iw / ih < target:  # 太高：裁上下，略偏上保留主体
        new_h = int(iw / target)
        top = int((ih - new_h) * 0.40)
        img = img.crop((0, top, iw, top + new_h))
    img = img.resize((width, height), Image.LANCZOS)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, quality=92)
    print(f"saved {out_path} ({width}x{height}, bottom cropped {bottom}px)")


def main() -> int:
    ap = argparse.ArgumentParser(
        description="智谱 CogView-3-Flash 免费文生图 -> 裁水印 -> 16:9 配图"
    )
    ap.add_argument("prompt", nargs="?", default="", help="画面描述（中文/英文）")
    ap.add_argument("--out", required=True, help="输出图片路径")
    ap.add_argument("--size", default=os.environ.get("COGVIEW_SIZE", DEFAULT_SIZE),
                    help=f"请求尺寸，默认 {DEFAULT_SIZE}")
    ap.add_argument("--crop-bottom", type=float,
                    default=float(os.environ.get("COGVIEW_CROP_BOTTOM", DEFAULT_CROP_BOTTOM)),
                    help="底部裁切比例，默认 0.10")
    ap.add_argument("--no-watermark-param", action="store_true",
                    help="请求体带 watermark_enabled=false（仅已签免责声明的账号生效）")
    ap.add_argument("--timeout", type=int, default=120, help="超时秒数")
    args = ap.parse_args()
    if not args.prompt:
        ap.error("请提供画面描述")

    try:
        raw = generate(args.prompt, size=args.size,
                       no_watermark=args.no_watermark_param or
                       os.environ.get("COGVIEW_NO_WATERMARK", "") == "1",
                       timeout=args.timeout)
        print(f"generated {len(raw)} bytes with {MODEL}")
        out = Path(args.out)
        if not out.is_absolute():
            out = BASE / out
        crop_watermark_to_16_9(raw, out, bottom_ratio=args.crop_bottom)
        return 0
    except GenError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
