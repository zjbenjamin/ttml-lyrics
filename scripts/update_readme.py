#!/usr/bin/env python3
"""更新 TTML 歌词仓库 README 统计区与 SVG 卡片。

数据来源（按可用性自动降级）：
- 本地仓库 .ttml 文件数（歌词总数、歌词列表）
- git log 提交作者（贡献者兜底）
- GitHub API（环境变量 GITHUB_REPOSITORY + GH_TOKEN/GITHUB_TOKEN）：
  发行版数量、发行版说明里的「贡献者：@xxx」、仓库贡献者

贡献值规则：每首歌词 10 分；同一人多首累加。
头像：https://github.com/<用户名>.png?size=128

用法：在仓库根目录运行  python3 scripts/update_readme.py
"""
import json
import os
import re
import subprocess
import sys
import urllib.request
from collections import Counter
from html import escape
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
REPO = os.environ.get("GITHUB_REPOSITORY", "zjbenjamin/ttml-lyrics")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
POINTS_PER_SONG = 10


def api(path):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}{path}",
        headers={"Accept": "application/vnd.github+json",
                 **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {})},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def lyric_files():
    return sorted(p for p in ROOT.rglob("*.ttml") if ".git" not in p.parts)


def git_authors(files):
    """每首歌词最近一次提交的作者 GitHub 用户名（noreply 邮箱解析），失败返回空。"""
    out = {}
    for f in files:
        try:
            email = subprocess.check_output(
                ["git", "log", "-1", "--format=%ae", "--", str(f.relative_to(ROOT))],
                cwd=ROOT, text=True, timeout=15).strip()
        except Exception:
            continue
        m = re.search(r"(?:\d+\+)?([A-Za-z0-9-]+)@users\.noreply\.github\.com", email)
        if m:
            out[f.name] = m.group(1)
    return out


def collect():
    files = lyric_files()
    per_user = Counter()
    releases = []
    if TOKEN:
        try:
            releases = api("/releases?per_page=100")
        except Exception as e:
            print(f"发行版读取失败，跳过：{e}", file=sys.stderr)
    # 发行版说明解析贡献者（每发行版记 1 首）
    for rel in releases:
        m = re.search(r"贡献者[:：]\s*@([A-Za-z0-9-]+)", rel.get("body") or "")
        if m:
            per_user[m.group(1)] += 1
    if not per_user:  # 兜底：git 作者
        for user in git_authors(files).values():
            per_user[user] += 1
    if not per_user and files:
        per_user[REPO.split("/")[0]] = len(files)
    return files, releases, per_user


def card(title, lines, h=180):
    texts = "".join(
        f'<text class="line" x="50" y="{78 + i * 36}">{escape(l)}</text>'
        for i, l in enumerate(lines))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{h}" viewBox="0 0 900 {h}" role="img" aria-label="{escape(title)}">
<style>
.bg{{fill:#111827}}.bar{{fill:#38bdf8;animation:slide 2.6s ease-in-out infinite}}
.title{{font:700 30px system-ui,'PingFang SC','Microsoft YaHei',sans-serif;fill:#fff}}
.line{{font:400 21px system-ui,'PingFang SC','Microsoft YaHei',sans-serif;fill:#e5e7eb}}
@keyframes slide{{0%,100%{{opacity:.45}}50%{{opacity:1}}}}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}
</style>
<rect class="bg" width="900" height="{h}" rx="20"/><rect class="bar" x="0" y="0" width="10" height="{h}" rx="5"/>
<text class="title" x="50" y="46">{escape(title)}</text>{texts}
</svg>
'''


def contributors_svg(per_user):
    rows = sorted(per_user.items(), key=lambda kv: -kv[1])[:8]
    h = 80 + max(1, len(rows)) * 86
    parts = []
    for i, (user, n) in enumerate(rows):
        cy = 118 + i * 86
        parts.append(f'''<clipPath id="a{i}"><circle cx="105" cy="{cy}" r="34"/></clipPath>
<image href="https://github.com/{user}.png?size=128" x="71" y="{cy - 34}" width="68" height="68" clip-path="url(#a{i})"/>
<circle class="ring" cx="105" cy="{cy}" r="36"/>
<text class="name" x="160" y="{cy - 6}">@{escape(user)}</text>
<text class="meta" x="160" y="{cy + 22}">贡献 {n} 首 · 贡献值 {n * POINTS_PER_SONG} 分</text>''')
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{h}" viewBox="0 0 900 {h}" role="img" aria-label="贡献者头像墙">
<style>
.bg{{fill:#111827}}.title{{font:700 30px system-ui,'PingFang SC','Microsoft YaHei',sans-serif;fill:#fff}}
.name{{font:600 20px system-ui,sans-serif;fill:#e5e7eb}}.meta{{font:400 17px system-ui,'PingFang SC',sans-serif;fill:#93c5fd}}
.ring{{fill:none;stroke:#facc15;stroke-width:3;animation:pulse 2.6s ease-in-out infinite}}
@keyframes pulse{{0%,100%{{opacity:.4}}50%{{opacity:1}}}}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}
</style>
<rect class="bg" width="900" height="{h}" rx="20"/>
<text class="title" x="50" y="46">贡献者头像墙</text>
{chr(10).join(parts)}
</svg>
'''


def replace_between(text, start, end, body):
    pat = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if not pat.search(text):
        return text
    return pat.sub(f"{start}\n{body}\n{end}", text, count=1)


def main():
    files, releases, per_user = collect()
    total_points = sum(per_user.values()) * POINTS_PER_SONG
    latest = files[-1].stem if files else "暂无"
    top = sorted(per_user.items(), key=lambda kv: -kv[1])

    (ROOT / "assets/stats.svg").write_text(card("实时贡献统计", [
        f"歌词总数：{len(files)} 首　·　发行版：{len(releases)} 个　·　贡献者：{len(per_user)} 人",
        f"总贡献值：{total_points} 分（每首歌词 {POINTS_PER_SONG} 分）",
        f"最近更新：{latest}",
    ]), encoding="utf-8")
    (ROOT / "assets/thanks.svg").write_text(card("鸣谢贡献者", [
        "感谢每一位把歌词做细、把注音对准的人。",
        "　·　".join(f"@{u} 贡献 {n} 首" for u, n in top[:3]) or "期待第一位贡献者",
        "你的名字也会出现在这里。",
    ]), encoding="utf-8")
    (ROOT / "assets/contributors.svg").write_text(
        contributors_svg(per_user), encoding="utf-8")

    stats_md = "\n".join([
        f"| 歌词总数 | 发行版 | 贡献者 | 总贡献值 |",
        f"|---|---|---|---|",
        f"| {len(files)} 首 | {len(releases)} 个 | {len(per_user)} 人 | {total_points} 分 |",
        "",
        "| 贡献者 | 头像 | 贡献数量 | 贡献值 |",
        "|---|---|---|---|",
        *[f"| <a href=\"https://github.com/{u}\">@{u}</a> | <img src=\"https://github.com/{u}.png?size=64\" width=\"36\" height=\"36\" alt=\"@{u}\"> | {n} 首 | {n * POINTS_PER_SONG} 分 |"
          for u, n in top],
    ])
    def lyric_row(f):
        rel = f.relative_to(ROOT).as_posix()
        raw = f"https://raw.githubusercontent.com/{REPO}/main/{quote(rel)}"
        rel_url = f"https://github.com/{REPO}/releases"
        for r in releases:
            if f.stem in (r.get("name") or "") or f.stem.split("（")[0].strip() in (r.get("name") or ""):
                rel_url = r.get("html_url") or rel_url
                break
        return (
            f'<p><strong>{escape(f.stem)}</strong><br>'
            f'<a href="{raw}"><img alt="下载文件" src="https://img.shields.io/badge/下载文件-.ttml-38bdf8?style=flat-square"></a> '
            f'<a href="{rel_url}"><img alt="发行版下载" src="https://img.shields.io/badge/发行版-下载-facc15?style=flat-square"></a></p>'
        )
    lyrics_md = "\n".join([lyric_row(f) for f in files] or ["<p>暂无歌词，期待第一首贡献。</p>"])

    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    text = replace_between(text, "<!-- STATS:START -->", "<!-- STATS:END -->", stats_md)
    text = replace_between(text, "<!-- LYRICS:START -->", "<!-- LYRICS:END -->", lyrics_md)
    readme.write_text(text, encoding="utf-8")
    print(f"歌词 {len(files)} 首，发行版 {len(releases)} 个，"
          f"贡献者 {len(per_user)} 人，总贡献值 {total_points} 分")


if __name__ == "__main__":
    main()
