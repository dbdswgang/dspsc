"""选题词挖掘入口：一键产出三梯队主题词，可选用作选题库。

用法：
    python mine_topics.py                  # 生成三梯队并保存到 data/选题词三梯队.md
    python mine_topics.py --adopt          # 同时把主题词写入 data/选题库.md
    python mine_topics.py --material 文本  # 补充检索素材参与生成（配 LLM key 时生效）
"""
from __future__ import annotations

import argparse
import sys

from src import topic_miner


def main() -> int:
    ap = argparse.ArgumentParser(description="选题词三梯队挖掘")
    ap.add_argument("--adopt", action="store_true", help="把主题词写入选题库.md")
    ap.add_argument("--material", default="", help="补充检索素材文本")
    args = ap.parse_args()

    data = topic_miner.generate(extra_material=args.material)
    path = topic_miner.save(data)
    print("=" * 48)
    print(f"选题词三梯队已生成：{path}")
    print(f"数据来源：{data['_来源说明']}")
    print(f"{data['_排除规则']}")
    for tier in topic_miner.TIERS:
        print(f"  {tier['name']}：{len(data.get(tier['name'], []))} 个")
    print("=" * 48)

    if args.adopt:
        topics = topic_miner.to_topic_pool(data)
        from src import config

        config.ensure_dirs()
        lines = ["# 选题库（由三梯队主题词生成）", ""]
        lines += [f"- {t}" for t in topics]
        config.TOPICS_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"已将 {len(topics)} 个主题词写入选题库")
    return 0


if __name__ == "__main__":
    sys.exit(main())
