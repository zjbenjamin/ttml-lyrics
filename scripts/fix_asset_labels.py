#!/usr/bin/env python3
"""给已有发行版附件补 label 原文件名。

GitHub 会净化附件名（中文被去掉，情蛊…ttml 变 -.TTML.ttml），
页面显示 label 优先。查全部 releases 的 assets：label 为空且
name 被净化（与仓库对应 .ttml 文件名不一致）时，PATCH label
为仓库里的原文件名。已带 label 的不动。

由 update-readme 工作流运行（push .ttml / 发行版发布后触发），
需要 GH_TOKEN/GITHUB_TOKEN 与 GITHUB_REPOSITORY 环境变量。
"""
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = os.environ.get("GITHUB_REPOSITORY", "zjbenjamin/ttml-lyrics")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")


def api(path, method="GET", payload=None):
    req = urllib.request.Request(
        f"https://api.github.com{path}",
        method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Accept": "application/vnd.github+json",
                 "Authorization": f"Bearer {TOKEN}",
                 "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def match_filename(release, filenames):
    """发行版对应的仓库 .ttml 文件名：说明里写了仓库文件优先，
    其次标题与文件名 stem 互含。找不到返回 None。"""
    body = release.get("body") or ""
    for name in filenames:
        if name in body:
            return name
    title = release.get("name") or ""
    for name in filenames:
        stem = name[:-5] if name.lower().endswith(".ttml") else name
        if stem and (stem in title or title in stem
                     or stem.split("（")[0].strip() in title):
            return name
    return None


def main():
    if not TOKEN:
        print("无 GH_TOKEN，跳过附件 label 修复", file=sys.stderr)
        return 0
    filenames = [p.name for p in ROOT.rglob("*.ttml") if ".git" not in p.parts]
    releases = api(f"/repos/{REPO}/releases?per_page=100")
    fixed = 0
    for rel in releases:
        target = match_filename(rel, filenames)
        if not target:
            continue
        for asset in rel.get("assets") or []:
            if not (asset.get("name") or "").lower().endswith(".ttml"):
                continue
            if asset.get("label"):
                continue  # 已有显示名，不动
            if asset.get("name") == target:
                continue  # 名字没被净化
            api(f"/repos/{REPO}/releases/assets/{asset['id']}",
                method="PATCH", payload={"label": target})
            print(f"已补 label：{rel.get('tag_name')} 附件 "
                  f"{asset.get('name')} → 显示「{target}」")
            fixed += 1
    print(f"附件 label 修复完成，共补 {fixed} 个。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
