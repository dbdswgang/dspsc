"""每日出片主入口。

本地手动： python3.11 run_daily.py
定时自动： 由 Windows 任务计划 / cron / GitHub Actions 调用同一脚本
"""
from __future__ import annotations

import sys

from kit import ShortVideoKit


def main() -> int:
    kit = ShortVideoKit()
    card = kit.run()
    print("=" * 48)
    print(f"成片完成：{card['标题']}")
    print("=" * 48)
    return 0


if __name__ == "__main__":
    sys.exit(main())
