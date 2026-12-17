#!/usr/bin/env python3
"""更新 TTML 歌词仓库 README 统计区与 SVG 卡片。

数据来源（按可用性自动降级）：
- 本地仓库 .ttml 文件数（歌词总数、歌词列表）
- git log 提交作者（贡献者兜底）
- GitHub API（环境变量 GITHUB_REPOSITORY + GH_TOKEN/GITHUB_TOKEN）：
  发行版数量、发行版说明里的「贡献者：@xxx」、仓库贡献者

贡献值规则：每首歌词 10 分；同一人多首累加。
头像：下载 https://github.com/<用户名>.png?size=96 转 base64 内嵌进 SVG
（GitHub 渲染 SVG 时禁止加载外部图片，外链头像会失踪）；下载失败用首字母占位圆。

用法：在仓库根目录运行  python3 scripts/update_readme.py
"""
import base64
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


_avatar_cache = {}


def avatar_data_uri(user):
    """下载 96px 头像转 base64 data URI 内嵌；失败返回 None（用首字母占位）。"""
    if user in _avatar_cache:
        return _avatar_cache[user]
    uri = None
    try:
        req = urllib.request.Request(
            f"https://github.com/{quote(user)}.png?size=96",
            headers={"User-Agent": "ttml-lyrics-readme-updater"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read(512 * 1024)
            ctype = (r.headers.get_content_type() or "").lower()
        if data and ctype.startswith("image/"):
            # 有 PIL 时压成 JPEG 控制体积，没有就原样内嵌
            try:
                import io
                from PIL import Image
                im = Image.open(io.BytesIO(data)).convert("RGB")
                im.thumbnail((96, 96))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=82)
                data, ctype = buf.getvalue(), "image/jpeg"
            except Exception:
                pass
            uri = f"data:{ctype};base64," + base64.b64encode(data).decode()
    except Exception as e:
        print(f"头像下载失败 @{user}，用首字母占位：{e}", file=sys.stderr)
    _avatar_cache[user] = uri
    return uri


def avatar_svg(user, cx, cy, r, clip_id):
    """圆形头像 SVG 片段：内嵌图片或首字母占位圆，外加金色描边。"""
    uri = avatar_data_uri(user)
    if uri:
        body = (f'<clipPath id="{clip_id}"><circle cx="{cx}" cy="{cy}" r="{r}"/></clipPath>'
                f'<image href="{uri}" x="{cx - r}" y="{cy - r}" width="{2 * r}" '
                f'height="{2 * r}" clip-path="url(#{clip_id})"/>')
    else:
        initial = escape((user[:1] or "?").upper())
        body = (f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#1e3a5f"/>'
                f'<text x="{cx}" y="{cy + r * 0.36:.0f}" text-anchor="middle" '
                f'font-size="{r:.0f}" font-weight="700" fill="#93c5fd" '
                f'font-family="system-ui,sans-serif">{initial}</text>')
    return body + f'<circle class="ring" cx="{cx}" cy="{cy}" r="{r + 2}"/>'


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
        parts.append(f'''{avatar_svg(user, 105, cy, 34, f"a{i}")}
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


def thanks_svg(per_user):
    top = sorted(per_user.items(), key=lambda kv: -kv[1])[:3]
    h = 180
    if top:
        # 前三贡献者头像 + 名字一行排开
        cells = []
        x = 50
        for i, (user, n) in enumerate(top):
            cells.append(avatar_svg(user, x + 22, 112, 22, f"t{i}"))
            label = f"@{user} · 贡献 {n} 首 · {n * POINTS_PER_SONG} 分"
            cells.append(f'<text class="line" x="{x + 56}" y="120">{escape(label)}</text>')
            x += 56 + 13 * len(label) + 36
        middle = "".join(cells)
    else:
        middle = '<text class="line" x="50" y="120">期待第一位贡献者</text>'
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{h}" viewBox="0 0 900 {h}" role="img" aria-label="鸣谢贡献者">
<style>
.bg{{fill:#111827}}.bar{{fill:#38bdf8;animation:slide 2.6s ease-in-out infinite}}
.title{{font:700 30px system-ui,'PingFang SC','Microsoft YaHei',sans-serif;fill:#fff}}
.line{{font:400 21px system-ui,'PingFang SC','Microsoft YaHei',sans-serif;fill:#e5e7eb}}
.ring{{fill:none;stroke:#facc15;stroke-width:3;animation:pulse 2.6s ease-in-out infinite}}
@keyframes slide{{0%,100%{{opacity:.45}}50%{{opacity:1}}}}
@keyframes pulse{{0%,100%{{opacity:.4}}50%{{opacity:1}}}}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}
</style>
<rect class="bg" width="900" height="{h}" rx="20"/><rect class="bar" x="0" y="0" width="10" height="{h}" rx="5"/>
<text class="title" x="50" y="46">鸣谢贡献者</text>
<text class="line" x="50" y="78">感谢每一位把歌词做细、把注音对准的人。</text>
{middle}
<text class="line" x="50" y="158">你的名字也会出现在这里。</text>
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
    (ROOT / "assets/thanks.svg").write_text(thanks_svg(per_user), encoding="utf-8")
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
