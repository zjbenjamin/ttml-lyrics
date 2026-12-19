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
import hashlib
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
        m = re.search(r"贡献者[:：]?\s*@([A-Za-z0-9-]+)", rel.get("body") or "")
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
    """圆形头像 SVG 片段：内嵌图片或首字母占位圆，外加绿色描边。"""
    uri = avatar_data_uri(user)
    if uri:
        body = (f'<clipPath id="{clip_id}"><circle cx="{cx}" cy="{cy}" r="{r}"/></clipPath>'
                f'<image href="{uri}" x="{cx - r}" y="{cy - r}" width="{2 * r}" '
                f'height="{2 * r}" preserveAspectRatio="xMidYMid slice" '
                f'clip-path="url(#{clip_id})"/>')
    else:
        initial = escape((user[:1] or "?").upper())
        body = (f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#1d2b4f"/>'
                f'<text x="{cx}" y="{cy + r * 0.36:.0f}" text-anchor="middle" '
                f'font-size="{r:.0f}" font-weight="700" fill="#3ddc97" '
                f'font-family="system-ui,sans-serif">{initial}</text>')
    return body + f'<circle class="aring" cx="{cx}" cy="{cy}" r="{r + 2}"/>'


# ---- 深夜歌词板设计系统（深蓝紫渐变 + 珊瑚红/薄荷/天蓝，与主页/TTML 仓库同调）----
# 夜间模式：卡片自带深色底 + 蓝紫夜光描边，在 GitHub 深色底 #0d1117 上不糊成一片；
# 白天深卡压白底同样成立。正文 Markdown 随 GitHub 主题自动变色。
_FONT = "'MiSans',system-ui,'PingFang SC','Microsoft YaHei',sans-serif"
_MONO = "ui-monospace,'SF Mono','JetBrains Mono',Menlo,Consolas,monospace"
_INK, _MUTED, _LINE = "#f5f7ff", "#a7b0d8", "#2e3768"
_CORAL, _MINT, _SKY, _VIOLET, _AMBER = "#ff5c7a", "#3ddc97", "#56c8ff", "#b18cff", "#ffc24b"
_GREEN, _BLUE, _PURPLE = _MINT, _SKY, _VIOLET  # 旧名别名


def _glass_css(extra=""):
    return f"""<style>
.title{{font:800 32px {_FONT};fill:{_INK};letter-spacing:.5px}}
.sub{{font:500 14px {_MONO};fill:{_MUTED};letter-spacing:1px}}
.rise{{animation:rise .7s cubic-bezier(.2,.7,.2,1) both}}
.dot{{fill:{_MINT};animation:pulse 1.8s ease-in-out infinite}}
.livering{{fill:none;stroke:{_MINT};stroke-width:1.5;animation:livering 1.8s ease-out infinite;transform-box:fill-box;transform-origin:center}}
.live{{font:700 12px {_MONO};fill:{_MINT};letter-spacing:2px}}
.tile{{fill:#161b36;stroke:{_LINE}}}
.accent{{fill:{_CORAL}}}
.cursor{{fill:{_CORAL};animation:blink 1.1s steps(1) infinite}}
@keyframes pulse{{0%,100%{{opacity:.45}}50%{{opacity:1}}}}
@keyframes livering{{0%{{transform:scale(.45);opacity:.9}}100%{{transform:scale(1.7);opacity:0}}}}
@keyframes rise{{from{{opacity:0;transform:translateY(12px)}}to{{opacity:1;transform:none}}}}
@keyframes blink{{0%,55%{{opacity:1}}56%,100%{{opacity:0}}}}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}
{extra}</style>"""


def _glass_bg(h, filename="lyrics.ttml"):
    """深夜歌词板底：蓝紫渐变 + 珊瑚/天蓝光晕 + 顶栏 + 夜光描边。"""
    return f"""<defs>
<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#0b1026"/><stop offset=".55" stop-color="#1a0f2e"/>
<stop offset="1" stop-color="#2b0f1e"/></linearGradient>
<radialGradient id="glowA"><stop offset="0" stop-color="#fa2c55" stop-opacity=".38"/>
<stop offset="1" stop-color="#fa2c55" stop-opacity="0"/></radialGradient>
<radialGradient id="glowB"><stop offset="0" stop-color="#56c8ff" stop-opacity=".30"/>
<stop offset="1" stop-color="#56c8ff" stop-opacity="0"/></radialGradient>
<clipPath id="clip"><rect width="900" height="{h}" rx="16"/></clipPath>
</defs>
<g clip-path="url(#clip)">
<rect width="900" height="{h}" fill="url(#bg)"/>
<circle cx="830" cy="-30" r="260" fill="url(#glowA)"/>
<circle cx="40" cy="{h + 30}" r="240" fill="url(#glowB)"/>
<rect width="900" height="44" fill="#ffffff" fill-opacity=".05"/>
<rect y="44" width="900" height="1" fill="#aab8ff" fill-opacity=".22"/>
</g>
<circle cx="26" cy="22" r="6" fill="#ff5f57"/><circle cx="46" cy="22" r="6" fill="#febc2e"/><circle cx="66" cy="22" r="6" fill="#28c840"/>
<text x="88" y="27" font-family="{_MONO}" font-size="13.5" fill="{_MUTED}">{escape(filename)}</text>
<rect width="897" height="{h - 3}" x="1.5" y="1.5" rx="15" fill="none" stroke="#aab8ff" stroke-opacity=".5" stroke-width="1.6"/>"""


def _live_pill(x=748, y=64):
    return f"""<rect x="{x}" y="{y}" width="112" height="34" rx="17" fill="#0e2a22" stroke="#1f6f52"/>
<circle class="livering" cx="{x + 26}" cy="{y + 17}" r="11"/>
<circle class="dot" cx="{x + 26}" cy="{y + 17}" r="5"/>
<text class="live" x="{x + 42}" y="{y + 22}">LIVE</text>"""


def banner_svg():
    """横幅：深夜歌词板 + 音译/原文/翻译三行扫光 + 功能胶囊 + 均衡器。"""
    h = 332
    pills = ["逐字注音", "歌词翻译", "时间轴对齐", "一键贡献"]
    pill_svg, px = [], 76
    for i, t in enumerate(pills):
        w = 40 + len(t) * 17
        pill_svg.append(
            f'<g class="rise" style="animation-delay:{0.15 + i * 0.12:.2f}s">'
            f'<rect x="{px}" y="282" width="{w}" height="34" rx="17" '
            f'fill="#161b36" stroke="{_LINE}"/>'
            f'<text class="hash" x="{px + 16}" y="304">#</text>'
            f'<text class="pill" x="{px + 34}" y="304">{t}</text></g>')
        px += w + 14
    bars = "".join(
        f'<rect class="eq" style="animation-delay:{i * 0.14:.2f}s" '
        f'x="{748 + i * 18}" y="{300 - bh}" width="9" height="{bh}" rx="4.5"/>'
        for i, bh in enumerate([20, 34, 44, 28, 40, 24]))
    extra = f"""
.eyebrow{{font:600 15px {_MONO};fill:{_MINT}}}
.big{{font:800 56px {_FONT};fill:{_INK};letter-spacing:1px}}
.bsub{{font:400 19px {_FONT};fill:{_MUTED}}}
.pill{{font:600 15px {_FONT};fill:{_INK}}}
.hash{{font:700 15px {_MONO};fill:{_CORAL}}}
.note{{font-size:56px;fill:#ffffff;animation:float 3.6s ease-in-out infinite}}
.eq{{fill:{_CORAL};opacity:.85;transform-box:fill-box;transform-origin:bottom;animation:eq 1.15s ease-in-out infinite alternate}}
.orbit{{fill:none;stroke:#aab8ff;stroke-opacity:.55;stroke-width:1.4;stroke-dasharray:4 7;animation:spin 26s linear infinite;transform-box:fill-box;transform-origin:center}}
.roman{{font:500 13px {_MONO};fill:{_MINT};letter-spacing:2px}}
.lyric{{font:800 23px {_FONT};fill:{_INK};letter-spacing:3px}}
.trans{{font:400 13.5px {_FONT};fill:{_MUTED}}}
.sweep{{animation:sweep 3.4s ease-in-out infinite}}
@keyframes float{{0%,100%{{transform:translateY(0)}}50%{{transform:translateY(-9px)}}}}
@keyframes eq{{from{{transform:scaleY(.45)}}to{{transform:scaleY(1)}}}}
@keyframes spin{{to{{transform:rotate(360deg)}}}}
@keyframes sweep{{0%{{transform:translateX(-180px)}}55%,100%{{transform:translateX(640px)}}}}
"""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{h}" viewBox="0 0 900 {h}" role="img" aria-label="TTML 歌词仓库">
{_glass_css(extra)}
{_glass_bg(h, "ttml-lyrics/README.md")}
<defs>
<linearGradient id="noteGrad" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#fa2c55"/><stop offset="1" stop-color="#8250df"/></linearGradient>
<linearGradient id="sweepGrad" x1="0" y1="0" x2="1" y2="0">
<stop offset="0" stop-color="#ffffff" stop-opacity="0"/>
<stop offset=".5" stop-color="#ffffff" stop-opacity=".16"/>
<stop offset="1" stop-color="#ffffff" stop-opacity="0"/></linearGradient>
<clipPath id="strip"><rect x="68" y="200" width="572" height="66" rx="14"/></clipPath>
</defs>
<text class="eyebrow rise" x="76" y="82">$ git clone ttml-lyrics &amp;&amp; sing</text>
<text class="big rise" style="animation-delay:.08s" x="74" y="144">TTML 歌词仓库</text>
<text class="bsub rise" style="animation-delay:.16s" x="76" y="180">一键贡献 · 自动发行版 · 直接下载 .ttml 文件</text>
<rect class="cursor" x="446" y="160" width="10" height="22"/>
<g class="rise" style="animation-delay:.24s">
<rect x="68" y="200" width="572" height="66" rx="14" fill="#10142c" stroke="{_LINE}"/>
<g clip-path="url(#strip)"><rect class="sweep" x="68" y="200" width="180" height="66" fill="url(#sweepGrad)"/></g>
<text class="roman" x="92" y="224">zhu zi zhu yin · shi jian zhou dui qi</text>
<text class="lyric" x="92" y="250">逐字注音，时间轴对齐</text>
<rect x="92" y="256" width="44" height="3" rx="1.5" fill="{_CORAL}"/>
</g>
{chr(10).join(pill_svg)}
<circle cx="790" cy="128" r="54" fill="url(#noteGrad)"/>
<circle class="orbit" cx="790" cy="128" r="68"/>
<text class="note" x="790" y="148" text-anchor="middle">♪</text>
{bars}
</svg>
'''


def head_pill_svg(text, live=False):
    """板块标题小胶囊：深色底 + 夜光描边 + 珊瑚 //（实时板块绿点呼吸）。"""
    w = 60 + len(text) * 17
    dot = ('<circle class="livering" cx="24" cy="18" r="10"/>'
           '<circle class="dot" cx="24" cy="18" r="5"/>') if live else \
          f'<text x="14" y="24" font-family="{_MONO}" font-size="15" font-weight="700" fill="{_CORAL}">//</text>'
    tx = 40 if live else 42
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="36" viewBox="0 0 {w} 36" role="img" aria-label="{escape(text)}">
{_glass_css(f".t{{font:700 17px {_FONT};fill:{_INK};letter-spacing:1px}}")}
<rect width="{w - 2}" height="34" x="1" y="1" rx="17" fill="#141a38" stroke="#aab8ff" stroke-opacity=".5" stroke-width="1.4"/>
{dot}<text class="t" x="{tx}" y="24">{escape(text)}</text>
</svg>
'''


def stats_svg(n_songs, n_releases, n_users, total_points):
    """实时贡献统计：四块深色指标砖，等宽大数字 + 彩色侧条。"""
    h = 252
    metrics = [
        (str(n_songs), "首", "歌词总数", _CORAL),
        (str(n_releases), "个", "发行版", _SKY),
        (str(n_users), "人", "贡献者", _VIOLET),
        (str(total_points), "分", f"总贡献值 · 每首 {POINTS_PER_SONG} 分", _AMBER),
    ]
    tiles = []
    for i, (num, unit, label, color) in enumerate(metrics):
        x = 68 + i * 202
        tiles.append(f'''<g class="rise" style="animation-delay:{i * 0.13:.2f}s">
<rect class="tile" x="{x}" y="140" width="186" height="88" rx="14"/>
<rect x="{x}" y="156" width="4" height="56" rx="2" fill="{color}"/>
<circle cx="{x + 164}" cy="160" r="4" fill="{color}"/>
<text class="num" x="{x + 24}" y="188">{escape(num)}<tspan class="unit"> {escape(unit)}</tspan></text>
<text class="mlabel" x="{x + 24}" y="214">{escape(label)}</text></g>''')
    extra = f"""
.num{{font:800 38px {_MONO};fill:{_INK}}}
.unit{{font:600 16px {_FONT};fill:{_MUTED}}}
.mlabel{{font:400 14px {_FONT};fill:{_MUTED}}}
"""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{h}" viewBox="0 0 900 {h}" role="img" aria-label="实时贡献统计">
{_glass_css(extra)}
{_glass_bg(h, "stats.json")}
<text class="title" x="76" y="92">实时贡献统计</text>
<text class="sub" x="76" y="120">// live stats · 随每次贡献自动更新</text>
{_live_pill()}
{chr(10).join(tiles)}
</svg>
'''


def card(title, lines, h=200):
    """通用深色卡（鸣谢等）：标题 + 正文行。"""
    texts = "".join(
        f'<text class="line rise" style="animation-delay:{0.1 + i * 0.13:.2f}s" '
        f'x="76" y="{140 + i * 36}">{escape(l)}</text>'
        for i, l in enumerate(lines))
    extra = f".line{{font:400 20px {_FONT};fill:#d6dcf5}}"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{h}" viewBox="0 0 900 {h}" role="img" aria-label="{escape(title)}">
{_glass_css(extra)}
{_glass_bg(h, "thanks.md")}
<text class="title" x="76" y="92">{escape(title)}</text>
<rect class="accent" x="76" y="106" width="44" height="4" rx="2"/>
{texts}
</svg>
'''


def contributors_svg(per_user):
    """头像墙：每位贡献者一行深色卡，头像珊瑚环，右侧贡献值胶囊。"""
    rows = sorted(per_user.items(), key=lambda kv: -kv[1])[:8]
    if not rows:
        rows = [(REPO.split("/")[0], 0)]
    row_h, gap, top = 76, 12, 140
    h = top + len(rows) * (row_h + gap) - gap + 30
    parts = []
    for i, (user, n) in enumerate(rows):
        y = top + i * (row_h + gap)
        cy = y + row_h // 2
        pts = f"{n * POINTS_PER_SONG} 分"
        pw = 44 + len(pts) * 9
        parts.append(f'''<g class="rise" style="animation-delay:{i * 0.13:.2f}s">
<rect class="tile" x="68" y="{y}" width="792" height="{row_h}" rx="16"/>
<rect class="accent" x="68" y="{y + 18}" width="4" height="{row_h - 36}" rx="2"/>
{avatar_svg(user, 130, cy, 27, f"a{i}")}
<text class="name" x="176" y="{cy - 4}">@{escape(user)}</text>
<text class="meta" x="176" y="{cy + 26}">贡献 {n} 首歌词</text>
<rect x="{832 - pw}" y="{cy - 19}" width="{pw}" height="38" rx="19" fill="#0e2a22" stroke="#1f6f52"/>
<text class="pts" x="{832 - pw / 2:.0f}" y="{cy + 7}" text-anchor="middle">{pts}</text>
</g>''')
    extra = f"""
.name{{font:700 22px {_MONO};fill:{_INK}}}
.meta{{font:400 16px {_FONT};fill:{_MUTED}}}
.pts{{font:700 17px {_FONT};fill:{_MINT}}}
.aring{{fill:none;stroke:{_CORAL};stroke-width:2.5;animation:pulse 2.6s ease-in-out infinite}}
"""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{h}" viewBox="0 0 900 {h}" role="img" aria-label="贡献者头像墙">
{_glass_css(extra)}
{_glass_bg(h, "contributors.md")}
<text class="title" x="76" y="92">贡献者头像墙</text>
<text class="sub" x="76" y="120">// contributors · 把歌词做细的人</text>
{_live_pill()}
{chr(10).join(parts)}
</svg>
'''


def recent_uploads(files, releases, limit=5):
    """最近上传：每首歌词首次合入时间（git log --diff-filter=A）+ 贡献者。

    贡献者优先发行版说明「贡献者：@xxx」，其次 git 提交作者，最后仓库主。
    本地无 git 历史时用文件修改时间兜底。按时间倒序取前 limit 首。
    """
    authors = git_authors(files)
    rel_user = {}
    for rel in releases:
        m = re.search(r"贡献者[:：]?\s*@([A-Za-z0-9-]+)", rel.get("body") or "")
        if m:
            rel_user[rel.get("name") or ""] = m.group(1)
    rows = []
    for f in files:
        ts, date = 0, ""
        try:
            line = subprocess.check_output(
                ["git", "log", "--diff-filter=A", "--format=%ct %cs", "--",
                 str(f.relative_to(ROOT))],
                cwd=ROOT, text=True, timeout=15).strip().splitlines()[-1]
            ts_s, date = line.split(None, 1)
            ts = int(ts_s)
        except Exception:
            pass
        if not date:
            import datetime
            ts = int(f.stat().st_mtime)
            date = datetime.date.fromtimestamp(ts).isoformat()
        user = (next((u for name, u in rel_user.items()
                      if f.stem in name or f.stem.split("（")[0].strip() in name), None)
                or authors.get(f.name) or REPO.split("/")[0])
        rows.append((ts, date, f.stem, user))
    rows.sort(key=lambda r: (r[0], r[2]), reverse=True)
    return [(date, stem, user) for _ts, date, stem, user in rows[:limit]]


def _wrap_text(text, max_w, font=20):
    """按估算字宽折行（CJK 全宽、拉丁半宽），完整显示不截断不省略。

    行首空格去掉；闭合标点不单独落到下一行行首（宁可本行略超宽）。
    """
    lines, cur, w = [], "", 0.0
    for ch in text:
        cw = font if ord(ch) > 0x2E7F else font * 0.55
        if cur.strip() and w + cw > max_w and ch not in "）)】」』，。、；：！？,.!?;:%":
            lines.append(cur.rstrip())
            cur, w = ("" if ch == " " else ch), (0.0 if ch == " " else cw)
        else:
            if not cur and ch == " ":
                continue
            cur += ch; w += cw
    if cur.strip():
        lines.append(cur.rstrip())
    return lines or [""]


def recent_svg(rows):
    """最近上传卡：深夜歌词板、歌名/歌手分行、完整折行不截断。"""
    items = rows or [("", "暂无歌词，期待第一首贡献。", "")]
    parts, y = [], 140
    for i, (date, stem, user) in enumerate(items):
        song, sep, artist = stem.rpartition(" - ")
        if not sep:
            song, artist = stem, ""
        song_lines = _wrap_text(song, 660, 23)
        artist_lines = _wrap_text(artist, 660, 18) if artist else []
        row_h = 26 + len(song_lines) * 31 + len(artist_lines) * 25 + 20
        delay = f"{i * 0.16:.2f}s"
        parts.append(
            f'<g class="rise" style="animation-delay:{delay}">'
            f'<rect class="tile" x="68" y="{y}" width="792" height="{row_h}" rx="16"/>'
            f'<rect class="accent" x="68" y="{y + 18}" width="4" height="{row_h - 36}" rx="2"/>'
            f'<circle cx="118" cy="{y + 40}" r="21" fill="#2b1230" stroke="{_CORAL}" stroke-opacity=".65"/>'
            f'<text class="numt" x="118" y="{y + 48}" text-anchor="middle">{i + 1:02d}</text>')
        ty = y + 46
        for tl in song_lines:
            parts.append(f'<text class="song" x="158" y="{ty}">{escape(tl)}</text>')
            ty += 31
        for tl in artist_lines:
            parts.append(f'<text class="artist" x="158" y="{ty + 2}">{escape(tl)}</text>')
            ty += 25
        meta = " · ".join(x for x in ((f"@{user}" if user else ""), date) if x)
        if meta:
            parts.append(f'<text class="meta" x="832" y="{y + row_h - 16}" text-anchor="end">{escape(meta)}</text>')
        parts.append('</g>')
        y += row_h + 16
    h = y + 22
    extra = f"""
.song{{font:700 23px {_FONT};fill:{_INK}}}
.artist{{font:500 18px {_FONT};fill:{_SKY}}}
.meta{{font:400 14px {_MONO};fill:{_MUTED}}}
.numt{{font:800 16px {_MONO};fill:{_CORAL}}}
"""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{h}" viewBox="0 0 900 {h}" role="img" aria-label="最近上传">
{_glass_css(extra)}
{_glass_bg(h, "recent.log")}
<text class="title" x="76" y="92">最近上传</text>
<text class="sub" x="76" y="120">// recent uploads · 最新贡献歌词</text>
{_live_pill()}
{chr(10).join(parts)}
</svg>
'''


def thanks_svg(per_user=None):
    # 鸣谢卡不重复列贡献者（贡献者只在头像墙出现）
    return card("鸣谢贡献者", [
        "感谢每一位把歌词做细、把注音对准的人。",
        "你的名字也会出现在上面的头像墙里。",
    ], h=204)



def replace_between(text, start, end, body):
    pat = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if not pat.search(text):
        return text
    return pat.sub(lambda _m: f"{start}\n{body}\n{end}", text, count=1)


# README 顶部简介（脚本托管，防回退）：一句话说清仓库是什么、能干什么。
INTRO_MD = """<p align="center"><strong>大家用「TTML 修改」做好的逐字歌词</strong> —— 带注音、带翻译、时间轴对齐。</p>

<p align="center"><sub>// 直接下载 .ttml · 在线预览歌词板 · 一键贡献自动发行版</sub></p>"""
_SEARCH_BUTTONS = (
    '<p align="center">\n'
    '  <a href="https://zjbenjamin.github.io/ttml-xiu-gai/">'
    '<img alt="搜索歌词" src="https://img.shields.io/badge/'
    '搜索歌词-歌名%20%2F%20歌手-fa2c55?style=flat&labelColor=141a38"></a>\n'
    '  <a href="#歌词列表"><img alt="歌词列表" '
    'src="https://img.shields.io/badge/歌词列表-全部歌词-56c8ff?style=flat&labelColor=141a38"></a>\n'
    '</p>\n')

_SEARCH_BLOCK = (
    '<img src="assets/head-search.svg" alt="搜索歌词" height="36">\n\n'
    '不用登录，在工具里搜歌名 / 歌手就能下载、预览；也可以直接翻下面的[歌词列表](#歌词列表)。\n\n'
    '> 说明：GitHub 发行版附件名不支持中文/日文，资产列表里显示的是英文安全名；'
    '在网页内点「下载歌词」或在工具里下载，保存到本地就是正常的「歌名 - 歌手.ttml」。\n\n' + _SEARCH_BUTTONS)


def _insert_before(text, anchors, block):
    """把 block 插到第一个命中的锚点正则之前；都不命中则追加到文末。"""
    for pat in anchors:
        m = re.search(pat, text)
        if m:
            return text[:m.start()] + block + "\n" + text[m.start():]
    return text.rstrip() + "\n\n" + block


def ensure_readme_sections(text):
    """README 结构防回退 + 动态 SVG 缓存哈希。顺序固定：先补结构、后加哈希，
    保证新补的引用也带 ?v=、已带哈希的引用不被补结构时剥掉。"""
    # 本地 SVG（横幅/统计卡/头像墙/鸣谢卡/标题胶囊）一律不可点击：
    # 去掉外层 <a> 链接，只留 <img>（下载/预览/搜索等功能按钮不受影响）。
    text = text.replace("assets/contributors.svg", "assets/contributors-v2.svg")
    text = re.sub(
        r'<a\s[^>]*>\s*(<img\s[^>]*src="assets/[^"]+\.svg(?:\?v=[^"]*)?"[^>]*>)\s*</a>',
        r"\1", text)
    # 统计数字只在 stats.svg 卡片出现一次；旧版 STATS 数字行直接清掉防重复
    text = re.sub(r"<!-- STATS:START -->.*?<!-- STATS:END -->\n?", "", text, flags=re.S)

    # 旧版顶部重复的「一键贡献」徽章删掉（搜索区已有入口），防回退
    text = re.sub(
        r'<p align="center">\s*<a href="https://zjbenjamin\.github\.io/ttml-xiu-gai/">'
        r'<img alt="一键贡献歌词"[^>]*></a>\s*</p>\n?', "", text)
    # 长简介（无托管标记的旧生成版）整段升级为精简版
    if "<!-- INTRO:START -->" not in text and "这里收集的是社区贡献" in text:
        text = re.sub(
            r'<p align="center"><strong>大家用「TTML 修改」.*?(?:头像墙。|一键贡献[^<]*。)',
            lambda _m: f"<!-- INTRO:START -->\n{INTRO_MD}\n<!-- INTRO:END -->",
            text, count=1, flags=re.S)

    # 顶部简介：有托管标记就整段刷新；旧版一句话简介原地升级；
    # 两者都没有则补到横幅下方。
    if "<!-- INTRO:START -->" in text:
        text = replace_between(text, "<!-- INTRO:START -->", "<!-- INTRO:END -->", INTRO_MD)
    elif "大家用 TTML 修改做好的逐字歌词，带注音、带翻译、时间轴对齐。" in text:
        text = re.sub(
            r'<p align="center">大家用 TTML 修改做好的逐字歌词，带注音、带翻译、时间轴对齐。</p>',
            lambda _m: f"<!-- INTRO:START -->\n{INTRO_MD}\n<!-- INTRO:END -->",
            text, count=1)
    else:
        block = f"<!-- INTRO:START -->\n{INTRO_MD}\n<!-- INTRO:END -->\n"
        m = re.search(r'<img src="assets/banner\.svg(?:\?v=[^"]*)?"[^>]*>\n</p>', text)
        text = (text[:m.end()] + "\n\n" + block + text[m.end():]) if m \
            else block + "\n" + text

    # 搜索区防回退：标题胶囊、搜索按钮、歌词列表锚点各自独立检查补回，
    # 任一被删/改坏都能恢复，不依赖其他部分还在。
    if "assets/head-search.svg" not in text:
        text = _insert_before(text, [
            r'<img src="assets/head-live\.svg',
            r'<img src="assets/stats\.svg',
            r'<img src="assets/head-lyrics\.svg',
            r'<!-- LYRICS:START -->',
        ], _SEARCH_BLOCK)
    elif "搜索歌词-歌名" not in text:
        m = re.search(r'<img src="assets/head-search\.svg(?:\?v=[^"]*)?"[^>]*>', text)
        if m:
            text = text[:m.end()] + "\n\n" + _SEARCH_BUTTONS + text[m.end():]
    if 'id="歌词列表"' not in text:
        text = _insert_before(text, [
            r'<img src="assets/head-lyrics\.svg',
            r'<!-- LYRICS:START -->',
        ], '<a id="歌词列表"></a>')

    # 搜索区规范化：已有搜索区整段换成精简版（文案/按钮不回退成长版）
    if "assets/head-search.svg" in text:
        text = re.sub(
            r'<img src="assets/head-search\.svg(?:\?v=[^"]*)?"[^>]*>.*?'
            r'(?=<img src="assets/head-live\.svg|<img src="assets/stats\.svg|'
            r'<img src="assets/head-lyrics\.svg|<!-- LYRICS:START -->)',
            lambda _m: _SEARCH_BLOCK + "\n", text, count=1, flags=re.S)
    # 怎么贡献规范化为两步；鸣谢卡与头像墙重复，整段去掉防回退
    if "assets/head-contribute.svg" in text:
        text = re.sub(
            r'<img src="assets/head-contribute\.svg(?:\?v=[^"]*)?"[^>]*>.*?'
            r'(?=<img src="assets/head-thanks\.svg|<p align="center"><sub>歌词版权|\Z)',
            '<img src="assets/head-contribute.svg" alt="怎么贡献" height="36">\n\n'
            '1. 打开 [TTML 修改](https://zjbenjamin.github.io/ttml-xiu-gai/)，'
            '补好注音和翻译，登录 GitHub 后点「一键贡献」。\n'
            '2. 合并后自动生成发行版并注明来源，你的名字会进上面的头像墙。\n\n',
            text, count=1, flags=re.S)
    text = re.sub(r'<img src="assets/head-thanks\.svg(?:\?v=[^"]*)?"[^>]*>\n?', "", text)
    text = re.sub(
        r'<p align="center">\s*<img src="assets/thanks\.svg(?:\?v=[^"]*)?"[^>]*>\s*</p>\n?',
        "", text)

    # 最近上传卡放实时贡献板块（头像墙下方）；缺失时自动补回防回退。
    if "assets/recent.svg" not in text:
        recent_block = ('<p align="center">\n'
                        '  <img src="assets/recent.svg" alt="最近上传" width="900">\n'
                        '</p>\n')
        m = re.search(
            r'<img src="assets/contributors-v2\.svg(?:\?v=[^"]*)?" '
            r'alt="贡献者头像墙" width="900">\n</p>', text)
        text = (text[:m.end()] + "\n\n" + recent_block + text[m.end():]) if m \
            else _insert_before(text, [r'<img src="assets/head-lyrics\.svg',
                                       r'<!-- LYRICS:START -->'], recent_block)

    # 动态 SVG 引用加 ?v=<内容哈希> 绕 GitHub 图片缓存（camo）：
    # 内容一变 URL 就变，README 立刻显示新卡，不等缓存过期。
    for name in ("banner", "head-live", "head-search", "head-lyrics", "head-contribute",
                 "head-thanks", "stats", "recent", "contributors-v2", "thanks"):
        svg_path = ROOT / f"assets/{name}.svg"
        if not svg_path.exists():
            continue
        ver = hashlib.sha256(svg_path.read_bytes()).hexdigest()[:8]
        text = re.sub(rf'src="assets/{re.escape(name)}\.svg(?:\?v=[^"]*)?"',
                      f'src="assets/{name}.svg?v={ver}"', text)
    return text


def main():
    files, releases, per_user = collect()
    total_points = sum(per_user.values()) * POINTS_PER_SONG

    # 最近上传单独一张 recent.svg 卡（歌名/贡献者/日期），stats 不再重复列
    (ROOT / "assets/banner.svg").write_text(banner_svg(), encoding="utf-8")
    for fname, label, live in (("head-live", "实时贡献", True),
                               ("head-search", "搜索歌词", False),
                               ("head-lyrics", "歌词列表", False),
                               ("head-contribute", "怎么贡献", False),
                               ("head-thanks", "鸣谢", False)):
        (ROOT / f"assets/{fname}.svg").write_text(
            head_pill_svg(label, live), encoding="utf-8")
    (ROOT / "assets/stats.svg").write_text(
        stats_svg(len(files), len(releases), len(per_user), total_points),
        encoding="utf-8")
    (ROOT / "assets/recent.svg").write_text(
        recent_svg(recent_uploads(files, releases)), encoding="utf-8")
    (ROOT / "assets/thanks.svg").write_text(thanks_svg(per_user), encoding="utf-8")
    (ROOT / "assets/contributors-v2.svg").write_text(
        contributors_svg(per_user), encoding="utf-8")

    # 统计数字只在 stats.svg 卡片出现一次；旧版 STATS 数字行直接清掉防重复
    def lyric_row(f):
        # 发行版附件直链 releases/download/<tag>/<附件名>，点开即下载落文件，
        # 不跳发行版页面；优先用 API 给的 browser_download_url（附件名已被
        # GitHub 净化时以 API 为准）。
        head = f.stem.split("（")[0].strip()
        asset_url = None
        for r in releases:
            name = r.get("name") or ""
            body = r.get("body") or ""
            if not (f.stem in name or (head and head in name)
                    or (len(name) >= 2 and name in f.stem) or f.name in body):
                continue
            ttml_assets = [a for a in r.get("assets") or []
                           if (a.get("name") or "").lower().endswith(".ttml")]
            # 多附件时优先选附件名与本首歌对应的，避免串到别的歌；
            # 单附件直接用（附件名可能已被 GitHub 净化成 -.TTML.ttml 之类）。
            # label 与文件名完全一致优先，子串命中可能串到同名前缀的另一首
            pick = next((a for a in ttml_assets
                         if (a.get("label") or "") == f.name), None) or next(
                        (a for a in ttml_assets
                         if head and head in (a.get("label") or a.get("name") or "")),
                        ttml_assets[0] if len(ttml_assets) == 1 else None)
            if pick:
                asset_url = pick.get("browser_download_url") or (
                    f"https://github.com/{REPO}/releases/download/"
                    f"{quote(r.get('tag_name') or '')}/{quote(pick['name'])}")
                break
        # 每首歌两个按钮：预览歌词（工具页歌词板）+ 下载文件（发行版附件直链）。
        # 尚无发行版时只给预览：raw 直链是 text/plain，手机点开是文本，
        # 不冒充下载；等自动发行版生成后下次更新会自动补上下载按钮。
        # 预览歌词：跳工具页 ?preview=<文件名> 自动歌词板预览（只读）
        preview_url = ("https://zjbenjamin.github.io/ttml-xiu-gai/?preview="
                       + quote(f.name))
        preview_btn = (
            f'<a href="{escape(preview_url, quote=True)}"><img alt="预览歌词" '
            f'src="https://img.shields.io/badge/预览-歌词板-8250df?style=flat&labelColor=141a38"></a>')
        if asset_url:
            buttons = preview_btn + " " + (
                f'<a href="{escape(asset_url, quote=True)}"><img alt="下载文件" '
                f'src="https://img.shields.io/badge/下载-.ttml-fa2c55?style=flat&labelColor=141a38"></a>')
        else:
            buttons = preview_btn
        return f'<p><strong>{escape(f.stem)}</strong><br>{buttons}</p>'
    lyrics_md = "\n".join([lyric_row(f) for f in files] or ["<p>暂无歌词，期待第一首贡献。</p>"])

    readme = ROOT / "README.md"
    text = ensure_readme_sections(readme.read_text(encoding="utf-8"))
    text = replace_between(text, "<!-- LYRICS:START -->", "<!-- LYRICS:END -->", lyrics_md)
    readme.write_text(text, encoding="utf-8")
    print(f"歌词 {len(files)} 首，发行版 {len(releases)} 个，"
          f"贡献者 {len(per_user)} 人，总贡献值 {total_points} 分")


if __name__ == "__main__":
    main()
