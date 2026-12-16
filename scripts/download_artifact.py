#!/usr/bin/env python3
"""
多线程分段下载 GitHub Actions artifact。

背景：云端成片 artifact 存在 Azure blob（productionresultssa*.blob.core.windows.net），
国内直连单条 TCP 连接常被限速到 30~40KB/s。本脚本用 HTTP Range 把文件切成多段，
每段一条独立连接并发下载，带宽可叠加，实测可从 30KB/s 提升到数 MB/s。

用法：
  # 给 artifact ID（自动用 GH_TOKEN 换取临时直链）
  python scripts/download_artifact.py --id 1696428867516951560478 --out _tmp/cloud.zip

  # 直接给 blob 直链（签名 URL）
  python scripts/download_artifact.py --url "https://productionresultssa8.blob.core.windows.net/..." --out _tmp/cloud.zip

  # 指定并发数（默认 16）
  python scripts/download_artifact.py --id ... --out ... -n 24

环境变量：GH_TOKEN（给 --id 时必填，仅本地读取，不入日志）
"""
from __future__ import annotations

import argparse
import concurrent.futures
import os
import sys
import threading
import time
import urllib.error
import urllib.request

UA = {"User-Agent": "dspsc-artifact-downloader/1.0"}
REPO = "dbdswgang/dspsc"
CHUNK = 256 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def api_get(path: str, token: str):
    h = dict(UA)
    h["Authorization"] = f"Bearer {token}"
    h["Accept"] = "application/vnd.github+json"
    return urllib.request.urlopen(
        urllib.request.Request(f"https://api.github.com{path}", headers=h), timeout=60
    )


def latest_artifact_id(token: str) -> str:
    """取最近一次成功 run 里 name 以『成片-』开头的 artifact id。"""
    runs = __import__("json").load(api_get(f"/repos/{REPO}/actions/runs?per_page=10", token))
    for run in runs.get("workflow_runs", []):
        if run.get("status") != "completed" or run.get("conclusion") != "success":
            continue
        arts = __import__("json").load(api_get(run["artifacts_url"].replace("https://api.github.com", ""), token))
        for a in arts.get("artifacts", []):
            if a["name"].startswith("成片-") and not a.get("expired"):
                return str(a["id"])
    raise RuntimeError("未找到可用的成片 artifact")


def resolve_url(artifact_id: str, token: str) -> str:
    """用 GitHub API 把 artifact id 换成 Azure blob 临时直链。"""
    api = f"/repos/{REPO}/actions/artifacts/{artifact_id}/zip"
    h = dict(UA)
    h["Authorization"] = f"Bearer {token}"
    h["Accept"] = "application/vnd.github+json"
    opener = urllib.request.build_opener(NoRedirect)
    try:
        opener.open(urllib.request.Request(f"https://api.github.com{api}", headers=h), timeout=60)
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location")
        if e.code in (301, 302, 303, 307, 308) and loc:
            return loc
        raise RuntimeError(f"获取直链失败：HTTP {e.code}") from e
    raise RuntimeError("API 未返回重定向直链")


def probe(url: str) -> tuple[int, bool]:
    """探测总大小与是否支持 Range。优先 HEAD，失败退回 Range GET。"""
    try:
        req = urllib.request.Request(url, headers=dict(UA), method="HEAD")
        with urllib.request.urlopen(req, timeout=60) as r:
            length = int(r.headers.get("Content-Length", "0"))
            ranged = "bytes" in (r.headers.get("Accept-Ranges", "") or "").lower()
            if length:
                return length, ranged
    except Exception:
        pass
    # HEAD 不可用（部分 SAS 只允许 GET）：请求 1 字节拿 Content-Range
    req = urllib.request.Request(url, headers={**UA, "Range": "bytes=0-0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        cr = r.headers.get("Content-Range", "")
        if cr and "/" in cr:
            return int(cr.rsplit("/", 1)[1]), r.status == 206
        length = int(r.headers.get("Content-Length", "0"))
        return length, r.status == 206


def download_range(url: str, start: int, end: int, path: str, progress, lock) -> None:
    """下载 [start, end] 字节段，写入预分配文件的对应偏移。失败重试 4 次。"""
    want = end - start + 1
    last_exc = None
    for attempt in range(4):
        got = 0
        try:
            req = urllib.request.Request(
                url, headers={**UA, "Range": f"bytes={start}-{end}"}
            )
            with urllib.request.urlopen(req, timeout=180) as r, open(path, "r+b") as f:
                if r.status not in (200, 206):
                    raise RuntimeError(f"Range 请求返回 HTTP {r.status}")
                if r.status == 200 and start != 0:
                    raise RuntimeError("服务器忽略 Range，无法并发下载")
                f.seek(start)
                while True:
                    chunk = r.read(CHUNK)
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    with lock:
                        progress[0] += len(chunk)
            if got != want:
                raise RuntimeError(f"分段长度不符：{got}/{want}")
            return
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            with lock:
                progress[0] -= got  # 回滚重复写入的计数
            time.sleep(1 + attempt)
    raise RuntimeError(f"分段 {start}-{end} 下载失败：{last_exc}")


def single_download(url: str, out: str) -> None:
    print("[!] 服务器不支持 Range，退回单线程（速度取决于链路）", file=sys.stderr)
    with urllib.request.urlopen(
        urllib.request.Request(url, headers=dict(UA)), timeout=180
    ) as r, open(out, "wb") as f:
        while True:
            chunk = r.read(CHUNK)
            if not chunk:
                break
            f.write(chunk)


def main() -> None:
    ap = argparse.ArgumentParser(description="多线程下载 GitHub Actions artifact")
    ap.add_argument("--id", help="artifact ID（需 GH_TOKEN）")
    ap.add_argument("--url", help="blob 直链（签名 URL）")
    ap.add_argument("--out", required=True, help="输出文件路径")
    ap.add_argument("-n", type=int, default=16, help="并发连接数（默认 16）")
    ap.add_argument("--token", help="GitHub token，默认读环境变量 GH_TOKEN")
    ap.add_argument("--latest", action="store_true", help="自动下载最近一次成功运行的成片 artifact")
    args = ap.parse_args()

    url = args.url
    if not url:
        token = args.token or os.environ.get("GH_TOKEN")
        if not token:
            sys.exit("缺少 GH_TOKEN 环境变量（或用 --token 传入）")
        artifact_id = args.id
        if not artifact_id and args.latest:
            print("[1/3] 查找最近一次成功运行的成片 artifact...")
            artifact_id = latest_artifact_id(token)
        if not artifact_id:
            sys.exit("需要 --id / --latest / --url 之一")
        print(f"[1/3] 解析 artifact {artifact_id} 的直链...")
        url = resolve_url(artifact_id, token)

    print("[2/3] 探测文件大小与 Range 支持...")
    total, ranged = probe(url)
    if not total or not ranged:
        single_download(url, args.out)
        print(f"[3/3] 完成：{args.out}")
        return

    n = max(1, min(args.n, total // (1024 * 1024)))  # 每段至少约 1MB
    seg = total // n
    bounds = [
        (i * seg, total - 1 if i == n - 1 else (i + 1) * seg - 1)
        for i in range(n)
    ]
    tmp = args.out + ".part"
    with open(tmp, "wb") as f:
        f.truncate(total)

    progress = [0]
    lock = threading.Lock()
    start_t = time.time()
    stop = threading.Event()

    def reporter() -> None:
        while not stop.is_set():
            done = progress[0]
            elapsed = time.time() - start_t
            speed = done / elapsed / 1024 / 1024 if elapsed > 0 else 0
            sys.stdout.write(
                f"\r[3/3] {done * 100 // total:3d}% "
                f"{done / 1048576:.1f}/{total / 1048576:.1f} MB  {speed:.2f} MB/s"
            )
            sys.stdout.flush()
            stop.wait(2)

    t = threading.Thread(target=reporter, daemon=True)
    t.start()
    print(
        f"      大小 {total / 1048576:.1f} MB，{n} 段并发，单线程 curl 约需 "
        f"{total / 40 / 1024:.0f} 分钟（按 40KB/s）"
    )
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=n) as ex:
            futures = [
                ex.submit(download_range, url, s, e, tmp, progress, lock)
                for s, e in bounds
            ]
            for fut in futures:
                fut.result()
    finally:
        stop.set()
    sys.stdout.write("\n")

    actual = os.path.getsize(tmp)
    if actual != total:
        raise RuntimeError(f"大小校验失败：{actual} != {total}")
    os.replace(tmp, args.out)
    elapsed = time.time() - start_t
    print(
        f"      完成：{args.out}（{total / 1048576:.1f} MB，"
        f"{elapsed:.1f}s，平均 {total / elapsed / 1048576:.2f} MB/s）"
    )


if __name__ == "__main__":
    main()
