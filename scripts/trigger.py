"""统一云端触发器：通过 GitHub API 触发 workflow_dispatch，让任意客户端出片。

任何能运行本脚本、或能发 HTTP POST 的地方（WorkBuddy 电脑/手机、豆包电脑/手机、
快捷指令、curl）都能触发云端生成。

安全约束：
- GH_TOKEN 只从环境变量读取，绝不写入代码、配置或提交到仓库。
- 需要 PAT 具备 repo 权限（勾选 workflow 或 repo 即可触发 Actions）。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

OWNER = os.environ.get("GH_REPO_OWNER", "dbdswgang")
REPO = os.environ.get("GH_REPO_NAME", "dspsc")
WORKFLOW = os.environ.get("GH_WORKFLOW", "daily.yml")
REF = os.environ.get("GH_REF", "main")


def trigger(topic: str | None = None) -> int:
    token = os.environ.get("GH_TOKEN")
    if not token:
        print("[ERROR] 未设置 GH_TOKEN。请先设置 GitHub PAT（需 repo 权限）为环境变量 GH_TOKEN。")
        return 2

    url = (
        f"https://api.github.com/repos/{OWNER}/{REPO}"
        f"/actions/workflows/{WORKFLOW}/dispatches"
    )
    body: dict = {"ref": REF}
    if topic:
        body["inputs"] = {"topic": topic}
    else:
        body["inputs"] = {}

    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "shortvideo-workflow-trigger",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            # workflow_dispatch 成功返回 204 No Content
            print(f"[OK] 已触发云端出片：HTTP {resp.status}")
            print(f"查看进度：https://github.com/{OWNER}/{REPO}/actions")
            return 0
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(f"[ERROR] GitHub API 返回 {exc.code}：{detail[:600]}")
        return 1
    except Exception as exc:
        print(f"[ERROR] 触发失败：{exc}")
        return 1


if __name__ == "__main__":
    topic_arg = sys.argv[1] if len(sys.argv) > 1 else None
    sys.exit(trigger(topic_arg))
