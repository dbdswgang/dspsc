"""每日出片主入口。

本地手动： python3.11 run_daily.py
定时自动： 由 Windows 任务计划 / cron / GitHub Actions 调用同一脚本
指定选题： 设环境变量 SHORTVIDEO_TOPIC，或命令行传入第一个参数
"""
from __future__ import annotations

import os
import sys

from kit import ShortVideoKit


def main() -> int:
    topic = None
    if len(sys.argv) > 1:
        topic = sys.argv[1]
    elif os.environ.get("SHORTVIDEO_TOPIC"):
        topic = os.environ["SHORTVIDEO_TOPIC"]

    kit = ShortVideoKit()
    card = kit.run(topic=topic)
    print("=" * 48)
    print(f"成片完成：{card['标题']}")
    print("=" * 48)
    return 0


if __name__ == "__main__":
    sys.exit(main())
