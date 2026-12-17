#!/usr/bin/env python3
"""歌词仓库自动查重：push / PR 时由 dedupe-check 工作流运行。

三类重复，任一命中即失败（退出码 1）并输出重复文件清单：
1. 同文件名（不同目录下同名 .ttml 也算）；
2. 同歌名 + 艺人（归一化：去空格/标点/大小写/全半角，去「（内嵌TTML）」
   等后缀，认「歌名 - 艺人」「歌名-艺人」写法）；
3. 内容完全相同（CRLF 归一化后 sha256 相同）。

用法：在仓库根目录运行  python3 scripts/dedupe_check.py
"""
import hashlib
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def normalize(s):
    """归一化：全半角统一、转小写、去空格与标点符号。"""
    s = unicodedata.normalize("NFKC", s).lower()
    return "".join(ch for ch in s if ch.isalnum())


def song_artist(stem):
    """从文件名解析 (歌名, 艺人) 归一化键；解析不出艺人时艺人为空。"""
    name = re.sub(r"[（(][^）)]*[）)]\s*$", "", stem).strip()  # 去（内嵌TTML）等后缀
    parts = re.split(r"\s*[-–—]\s*", name, maxsplit=1)
    if len(parts) == 2 and parts[0] and parts[1]:
        return normalize(parts[0]), normalize(parts[1])
    return normalize(name), ""


def content_hash(path):
    data = path.read_bytes().replace(b"\r\n", b"\n").rstrip(b"\n")
    return hashlib.sha256(data).hexdigest()


def main():
    files = sorted(p for p in ROOT.rglob("*.ttml") if ".git" not in p.parts)
    problems = []

    def check(label, key_of):
        groups = defaultdict(list)
        for f in files:
            groups[key_of(f)].append(f)
        for key, group in groups.items():
            if key and len(group) > 1:
                problems.append((label, group))

    check("同文件名", lambda f: f.name)
    check("同歌名+艺人", lambda f: song_artist(f.stem))
    check("内容完全相同", content_hash)

    if not problems:
        print(f"查重通过：{len(files)} 首歌词，无重复。")
        return 0
    print("查重发现重复歌词，请删除或合并以下文件后重新提交：")
    for label, group in problems:
        print(f"\n[{label}]")
        for f in group:
            print(f"  - {f.relative_to(ROOT).as_posix()}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
