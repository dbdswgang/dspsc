"""标记选题为已发布，之后自动选题会跳过它。

用法：
    python mark_published.py "先吓后骗的心理话术怎么一步步让人掏钱"
    python mark_published.py --card 成片/待审核/20261215_112242/发布信息卡.json
    python mark_published.py --list        # 查看已发布记录
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src import publish_log


def main() -> int:
    ap = argparse.ArgumentParser(description="标记已发布选题")
    ap.add_argument("topic", nargs="?", help="要标记的选题名")
    ap.add_argument("--card", help="从发布信息卡 json 读取选题")
    ap.add_argument("--list", action="store_true", help="列出已发布记录")
    args = ap.parse_args()

    if args.list:
        items = publish_log.load()
        print(f"已发布记录（{len(items)} 条）：")
        for i, t in enumerate(items, 1):
            print(f"  {i}. {t}")
        return 0

    topic = args.topic
    if args.card:
        data = json.loads(Path(args.card).read_text(encoding="utf-8"))
        topic = data.get("选题")
        if not topic:
            print("[ERROR] 信息卡里没有「选题」字段")
            return 1

    if not topic:
        print("[ERROR] 请提供选题名，或用 --card 指定信息卡")
        return 1

    if publish_log.add(topic):
        print(f"[OK] 已标记发布：{topic}")
        print("     后续自动选题会跳过它。")
    else:
        print(f"[提示] 该选题已在记录中或与之重复：{topic}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
