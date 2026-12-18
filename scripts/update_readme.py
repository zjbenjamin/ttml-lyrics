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
    """圆形头像 SVG 片段：内嵌图片或首字母占位圆，外加金色描边。"""
    uri = avatar_data_uri(user)
    if uri:
        body = (f'<clipPath id="{clip_id}"><circle cx="{cx}" cy="{cy}" r="{r}"/></clipPath>'
                f'<image href="{uri}" x="{cx - r}" y="{cy - r}" width="{2 * r}" '
                f'height="{2 * r}" clip-path="url(#{clip_id})"/>')
    else:
        initial = escape((user[:1] or "?").upper())
        body = (f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="rgba(147,167,216,.18)"/>'
                f'<text x="{cx}" y="{cy + r * 0.36:.0f}" text-anchor="middle" '
                f'font-size="{r:.0f}" font-weight="700" fill="#c7d4f5" '
                f'font-family="system-ui,sans-serif">{initial}</text>')
    return body + f'<circle class="aring" cx="{cx}" cy="{cy}" r="{r + 2}"/>'


# ---- 动态深色毛玻璃设计系统（与最近上传卡一致）----
_FONT = "'MiSans',system-ui,'PingFang SC','Microsoft YaHei',sans-serif"


def _glass_css(extra=""):
    return f"""<style>
.title{{font:800 34px {_FONT};fill:#fff;letter-spacing:1px}}
.sub{{font:400 15px {_FONT};fill:#8b96b5;letter-spacing:2px}}
.glow1{{animation:drift 16s ease-in-out infinite alternate}}
.glow2{{animation:drift2 20s ease-in-out infinite alternate}}
.sweep{{animation:sweep 7s ease-in-out infinite}}
.rise{{animation:rise .8s cubic-bezier(.2,.7,.2,1) both}}
.dot{{fill:#7ee2a8;animation:pulse 1.8s ease-in-out infinite}}
.livering{{fill:none;stroke:#7ee2a8;stroke-width:1.5;animation:livering 1.8s ease-out infinite;transform-box:fill-box;transform-origin:center}}
.live{{font:700 12px system-ui,sans-serif;fill:#7ee2a8;letter-spacing:2px}}
.tile{{fill:rgba(255,255,255,.045);stroke:rgba(255,255,255,.10)}}
.accent{{fill:url(#acc)}}
@keyframes pulse{{0%,100%{{opacity:.5}}50%{{opacity:1}}}}
@keyframes livering{{0%{{transform:scale(.45);opacity:.9}}100%{{transform:scale(1.7);opacity:0}}}}
@keyframes drift{{from{{transform:translate(-50px,-20px)}}to{{transform:translate(60px,30px)}}}}
@keyframes drift2{{from{{transform:translate(40px,20px)}}to{{transform:translate(-60px,-30px)}}}}
@keyframes sweep{{0%,55%{{transform:translateX(-420px) skewX(-18deg);opacity:0}}70%{{opacity:.06}}100%{{transform:translateX(980px) skewX(-18deg);opacity:0}}}}
@keyframes rise{{from{{opacity:0;transform:translateY(14px)}}to{{opacity:1;transform:none}}}}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}
{extra}</style>"""


def _glass_bg(h):
    """深灰黑渐变 + 雾蓝光晕漂移 + 玻璃高光 + 流光扫过 + 细边框。"""
    return f"""<defs>
<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#20242f"/><stop offset=".5" stop-color="#12141b"/><stop offset="1" stop-color="#08090c"/>
</linearGradient>
<linearGradient id="acc" x1="0" y1="0" x2="0" y2="1">
<stop offset="0" stop-color="#c7d4f5"/><stop offset="1" stop-color="#5f76b8"/>
</linearGradient>
<linearGradient id="glass" x1="0" y1="0" x2="0" y2="1">
<stop offset="0" stop-color="#ffffff" stop-opacity=".10"/><stop offset=".45" stop-color="#ffffff" stop-opacity=".02"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/>
</linearGradient>
<radialGradient id="gl1"><stop offset="0" stop-color="#93a7d8" stop-opacity=".34"/><stop offset="1" stop-color="#93a7d8" stop-opacity="0"/></radialGradient>
<radialGradient id="gl2"><stop offset="0" stop-color="#ffffff" stop-opacity=".13"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/></radialGradient>
<clipPath id="clip"><rect width="900" height="{h}" rx="28"/></clipPath>
</defs>
<g clip-path="url(#clip)">
<rect width="900" height="{h}" fill="url(#bg)"/>
<circle class="glow1" cx="820" cy="-40" r="320" fill="url(#gl1)"/>
<circle class="glow2" cx="40" cy="{h}" r="300" fill="url(#gl2)"/>
<rect width="900" height="{h}" fill="url(#glass)"/>
<rect class="sweep" x="0" y="0" width="150" height="{h}" fill="#ffffff" opacity="0"/>
</g>
<rect width="898" height="{h - 2}" x="1" y="1" rx="27" fill="none" stroke="rgba(255,255,255,.14)"/>"""


def _live_pill(x=716, y=32):
    return f"""<rect x="{x}" y="{y}" width="136" height="34" rx="17" fill="rgba(126,226,168,.10)" stroke="rgba(126,226,168,.35)"/>
<circle class="livering" cx="{x + 26}" cy="{y + 17}" r="11"/>
<circle class="dot" cx="{x + 26}" cy="{y + 17}" r="5"/>
<text class="live" x="{x + 42}" y="{y + 22}">LIVE</text>"""


def banner_svg():
    """横幅：动态深色毛玻璃 + 玻璃音符徽 + 均衡器律动 + 功能小胶囊。"""
    h = 248
    pills = ["逐字注音", "歌词翻译", "时间轴对齐", "一键贡献"]
    pill_svg, px = [], 48
    for i, t in enumerate(pills):
        w = 34 + len(t) * 17
        pill_svg.append(
            f'<g class="rise" style="animation-delay:{0.15 + i * 0.12:.2f}s">'
            f'<rect x="{px}" y="188" width="{w}" height="34" rx="17" '
            f'fill="rgba(255,255,255,.055)" stroke="rgba(255,255,255,.14)"/>'
            f'<circle cx="{px + 18}" cy="205" r="4" fill="#93a7d8"/>'
            f'<text class="pill" x="{px + 30}" y="211">{t}</text></g>')
        px += w + 14
    bars = "".join(
        f'<rect class="eq" style="animation-delay:{i * 0.14:.2f}s" '
        f'x="{724 + i * 18}" y="{202 - bh}" width="9" height="{bh}" rx="4.5"/>'
        for i, bh in enumerate([26, 44, 62, 38, 54, 30]))
    extra = f"""
.eyebrow{{font:700 14px {_FONT};fill:#93a7d8;letter-spacing:4px}}
.big{{font:800 58px {_FONT};fill:#fff;letter-spacing:1px}}
.bsub{{font:400 20px {_FONT};fill:#aebadd}}
.pill{{font:600 15px {_FONT};fill:#e6ecfa}}
.note{{font-size:64px;fill:#dbe4ff;animation:float 3.6s ease-in-out infinite}}
.eq{{fill:url(#acc);opacity:.85;transform-box:fill-box;transform-origin:bottom;animation:eq 1.15s ease-in-out infinite alternate}}
.orbit{{fill:none;stroke:rgba(147,167,216,.35);stroke-width:1.2;stroke-dasharray:4 7;animation:spin 26s linear infinite;transform-box:fill-box;transform-origin:center}}
@keyframes float{{0%,100%{{transform:translateY(0)}}50%{{transform:translateY(-10px)}}}}
@keyframes eq{{from{{transform:scaleY(.45)}}to{{transform:scaleY(1)}}}}
@keyframes spin{{to{{transform:rotate(360deg)}}}}
"""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{h}" viewBox="0 0 900 {h}" role="img" aria-label="TTML 歌词仓库">
{_glass_css(extra)}
{_glass_bg(h)}
<text class="eyebrow rise" x="50" y="56">TTML LYRICS · 逐字歌词仓库</text>
<text class="big rise" style="animation-delay:.08s" x="48" y="122">TTML 歌词仓库</text>
<text class="bsub rise" style="animation-delay:.16s" x="50" y="162">一键贡献 · 自动发行版 · 直接下载 .ttml 文件</text>
{chr(10).join(pill_svg)}
<circle cx="772" cy="86" r="58" fill="rgba(255,255,255,.05)" stroke="rgba(255,255,255,.14)"/>
<circle class="orbit" cx="772" cy="86" r="72"/>
<text class="note" x="772" y="108" text-anchor="middle">♪</text>
{bars}
</svg>
'''


def head_pill_svg(text, live=False):
    """板块标题小胶囊：深色毛玻璃底 + 雾蓝点（实时板块绿点呼吸）。"""
    w = 58 + len(text) * 19
    dot = ('<circle class="livering" cx="22" cy="18" r="10"/>'
           '<circle class="dot" cx="22" cy="18" r="5"/>') if live else \
          '<circle cx="22" cy="18" r="5" fill="#93a7d8"/>'
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="36" viewBox="0 0 {w} 36" role="img" aria-label="{escape(text)}">
{_glass_css(f".t{{font:700 17px {_FONT};fill:#fff;letter-spacing:1px}}")}
<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#20242f"/><stop offset="1" stop-color="#0b0c10"/></linearGradient></defs>
<rect width="{w}" height="36" rx="18" fill="url(#bg)" stroke="rgba(255,255,255,.16)"/>
{dot}<text class="t" x="38" y="24">{escape(text)}</text>
</svg>
'''


def stats_svg(n_songs, n_releases, n_users, total_points):
    """实时贡献统计：四块玻璃指标砖，数字大、标签小，错峰入场。"""
    h = 232
    metrics = [
        (str(n_songs), "首", "歌词总数"),
        (str(n_releases), "个", "发行版"),
        (str(n_users), "人", "贡献者"),
        (str(total_points), "分", f"总贡献值 · 每首 {POINTS_PER_SONG} 分"),
    ]
    tiles = []
    for i, (num, unit, label) in enumerate(metrics):
        x = 40 + i * 210
        tiles.append(f'''<g class="rise" style="animation-delay:{i * 0.13:.2f}s">
<rect class="tile" x="{x}" y="118" width="192" height="86" rx="20"/>
<rect class="accent" x="{x}" y="136" width="4" height="50" rx="2"/>
<text class="num" x="{x + 26}" y="166">{escape(num)}<tspan class="unit"> {escape(unit)}</tspan></text>
<text class="mlabel" x="{x + 26}" y="192">{escape(label)}</text></g>''')
    extra = f"""
.num{{font:800 40px {_FONT};fill:#fff}}
.unit{{font:600 17px {_FONT};fill:#93a7d8}}
.mlabel{{font:400 14.5px {_FONT};fill:#8b96b5}}
"""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{h}" viewBox="0 0 900 {h}" role="img" aria-label="实时贡献统计">
{_glass_css(extra)}
{_glass_bg(h)}
<text class="title" x="48" y="60">实时贡献统计</text>
<text class="sub" x="50" y="90">LIVE STATS · 随每次贡献自动更新</text>
{_live_pill()}
{chr(10).join(tiles)}
</svg>
'''


def card(title, lines, h=180):
    """通用玻璃卡（鸣谢等）：标题 + 正文行，错峰入场。"""
    texts = "".join(
        f'<text class="line rise" style="animation-delay:{0.1 + i * 0.13:.2f}s" '
        f'x="50" y="{104 + i * 36}">{escape(l)}</text>'
        for i, l in enumerate(lines))
    extra = f".line{{font:400 20px {_FONT};fill:#d7deef}}"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{h}" viewBox="0 0 900 {h}" role="img" aria-label="{escape(title)}">
{_glass_css(extra)}
{_glass_bg(h)}
<text class="title" x="48" y="60">{escape(title)}</text>
<rect class="accent" x="50" y="74" width="44" height="4" rx="2"/>
{texts}
</svg>
'''


def contributors_svg(per_user):
    """头像墙：每位贡献者一整行玻璃卡，头像雾蓝光环，右侧贡献值胶囊。"""
    rows = sorted(per_user.items(), key=lambda kv: -kv[1])[:8]
    if not rows:
        rows = [(REPO.split("/")[0], 0)]
    row_h, gap, top = 92, 16, 118
    h = top + len(rows) * (row_h + gap) - gap + 34
    parts = []
    for i, (user, n) in enumerate(rows):
        y = top + i * (row_h + gap)
        cy = y + row_h // 2
        pts = f"{n * POINTS_PER_SONG} 分"
        pw = 56 + len(pts) * 11
        parts.append(f'''<g class="rise" style="animation-delay:{i * 0.13:.2f}s">
<rect class="tile" x="40" y="{y}" width="820" height="{row_h}" rx="22"/>
<rect class="accent" x="40" y="{y + 18}" width="4" height="{row_h - 36}" rx="2"/>
{avatar_svg(user, 108, cy, 33, f"a{i}")}
<text class="name" x="166" y="{cy - 4}">@{escape(user)}</text>
<text class="meta" x="166" y="{cy + 26}">贡献 {n} 首歌词</text>
<rect x="{828 - pw}" y="{cy - 19}" width="{pw}" height="38" rx="19" fill="rgba(147,167,216,.13)" stroke="rgba(147,167,216,.38)"/>
<text class="pts" x="{828 - pw / 2:.0f}" y="{cy + 7}" text-anchor="middle">{pts}</text>
</g>''')
    extra = f"""
.name{{font:700 22px {_FONT};fill:#ffffff}}
.meta{{font:400 16px {_FONT};fill:#93a7d8}}
.pts{{font:700 17px {_FONT};fill:#dbe4ff}}
.aring{{fill:none;stroke:#93a7d8;stroke-width:2.5;animation:pulse 2.6s ease-in-out infinite}}
"""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{h}" viewBox="0 0 900 {h}" role="img" aria-label="贡献者头像墙">
{_glass_css(extra)}
{_glass_bg(h)}
<text class="title" x="48" y="60">贡献者头像墙</text>
<text class="sub" x="50" y="90">CONTRIBUTORS · 把歌词做细的人</text>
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
        # 排序用提交时间戳 %ct（同日多首也能分先后），显示仍用 %cs 日期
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
    """按估算字宽折行（CJK 全宽、拉丁半宽），完整显示不截断不省略。"""
    lines, cur, w = [], "", 0.0
    for ch in text:
        cw = font if ord(ch) > 0x2E7F else font * 0.55
        if cur and w + cw > max_w:
            lines.append(cur); cur, w = ch, cw
        else:
            cur += ch; w += cw
    if cur: lines.append(cur)
    return lines or [""]


def recent_svg(rows):
    """最近上传卡 v2：动态深色毛玻璃、歌名/歌手分行、完整折行不截断。"""
    items = rows or [("", "暂无歌词，期待第一首贡献。", "")]
    parts, y = [], 118
    for i, (date, stem, user) in enumerate(items):
        song, sep, artist = stem.partition(" - ")
        if not sep:
            song, artist = stem, ""
        song_lines = _wrap_text(song, 660, 23)
        artist_lines = _wrap_text(artist, 660, 18) if artist else []
        row_h = 34 + len(song_lines) * 31 + len(artist_lines) * 25 + 30
        delay = f"{i * 0.16:.2f}s"
        parts.append(
            f'<g class="row" style="animation-delay:{delay}">'
            f'<rect class="rowbg" x="40" y="{y}" width="820" height="{row_h}" rx="20"/>'
            f'<rect class="accent" x="40" y="{y + 18}" width="4" height="{row_h - 36}" rx="2"/>'
            f'<circle class="numring" cx="92" cy="{y + 42}" r="21"/>'
            f'<text class="numt" x="92" y="{y + 50}" text-anchor="middle">{i + 1:02d}</text>')
        ty = y + 48
        for tl in song_lines:
            parts.append(f'<text class="song" x="132" y="{ty}">{escape(tl)}</text>')
            ty += 31
        for tl in artist_lines:
            parts.append(f'<text class="artist" x="132" y="{ty + 2}">{escape(tl)}</text>')
            ty += 25
        meta = " · ".join(x for x in ((f"@{user}" if user else ""), date) if x)
        if meta:
            parts.append(f'<text class="meta" x="828" y="{y + row_h - 16}" text-anchor="end">{escape(meta)}</text>')
        parts.append('</g>')
        y += row_h + 16
    h = y + 26
    head = """<svg xmlns="http://www.w3.org/2000/svg" width="900" height="__H__" viewBox="0 0 900 __H__" role="img" aria-label="最近上传">
<style>
.title{font:800 34px 'MiSans',system-ui,'PingFang SC','Microsoft YaHei',sans-serif;fill:#fff;letter-spacing:1px}
.sub{font:400 15px 'MiSans',system-ui,'PingFang SC',sans-serif;fill:#8b96b5;letter-spacing:2px}
.song{font:700 23px 'MiSans',system-ui,'PingFang SC','Microsoft YaHei',sans-serif;fill:#ffffff}
.artist{font:500 18px 'MiSans',system-ui,'PingFang SC',sans-serif;fill:#aebadd}
.meta{font:400 14px 'MiSans',system-ui,sans-serif;fill:#7f8cab}
.numt{font:800 16px system-ui,sans-serif;fill:#dbe4ff}
.numring{fill:rgba(147,167,216,.14);stroke:rgba(147,167,216,.45);stroke-width:1.2}
.rowbg{fill:rgba(255,255,255,.045);stroke:rgba(255,255,255,.10)}
.accent{fill:url(#acc)}
.live{font:700 12px system-ui,sans-serif;fill:#7ee2a8;letter-spacing:2px}
.dot{fill:#7ee2a8;animation:pulse 1.8s ease-in-out infinite}
.ring{fill:none;stroke:#7ee2a8;stroke-width:1.5;animation:ring 1.8s ease-out infinite;transform-origin:742px 49px}
.glow1{animation:drift 16s ease-in-out infinite alternate}
.glow2{animation:drift2 20s ease-in-out infinite alternate}
.sweep{animation:sweep 7s ease-in-out infinite}
.row{animation:rise .8s cubic-bezier(.2,.7,.2,1) both}
@keyframes pulse{0%,100%{opacity:.5}50%{opacity:1}}
@keyframes ring{0%{transform:scale(.45);opacity:.9}100%{transform:scale(1.7);opacity:0}}
@keyframes drift{from{transform:translate(-50px,-20px)}to{transform:translate(60px,30px)}}
@keyframes drift2{from{transform:translate(40px,20px)}to{transform:translate(-60px,-30px)}}
@keyframes sweep{0%,55%{transform:translateX(-420px) skewX(-18deg);opacity:0}70%{opacity:.06}100%{transform:translateX(980px) skewX(-18deg);opacity:0}}
@keyframes rise{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion:reduce){*{animation:none!important}}
</style>
<defs>
<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#20242f"/><stop offset=".5" stop-color="#12141b"/><stop offset="1" stop-color="#08090c"/>
</linearGradient>
<linearGradient id="acc" x1="0" y1="0" x2="0" y2="1">
<stop offset="0" stop-color="#c7d4f5"/><stop offset="1" stop-color="#5f76b8"/>
</linearGradient>
<linearGradient id="glass" x1="0" y1="0" x2="0" y2="1">
<stop offset="0" stop-color="#ffffff" stop-opacity=".10"/><stop offset=".45" stop-color="#ffffff" stop-opacity=".02"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/>
</linearGradient>
<radialGradient id="gl1"><stop offset="0" stop-color="#93a7d8" stop-opacity=".34"/><stop offset="1" stop-color="#93a7d8" stop-opacity="0"/></radialGradient>
<radialGradient id="gl2"><stop offset="0" stop-color="#ffffff" stop-opacity=".13"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/></radialGradient>
<clipPath id="clip"><rect width="900" height="__H__" rx="28"/></clipPath>
</defs>
<g clip-path="url(#clip)">
<rect width="900" height="__H__" fill="url(#bg)"/>
<circle class="glow1" cx="820" cy="-40" r="320" fill="url(#gl1)"/>
<circle class="glow2" cx="40" cy="__H__" r="300" fill="url(#gl2)"/>
<rect width="900" height="__H__" fill="url(#glass)"/>
<rect class="sweep" x="0" y="0" width="150" height="__H__" fill="#ffffff" opacity="0"/>
</g>
<rect width="898" height="__HM2__" x="1" y="1" rx="27" fill="none" stroke="rgba(255,255,255,.14)"/>
<text class="title" x="48" y="60">最近上传</text>
<text class="sub" x="50" y="90">RECENT UPLOADS · 最新贡献歌词</text>
<rect x="716" y="32" width="136" height="34" rx="17" fill="rgba(126,226,168,.10)" stroke="rgba(126,226,168,.35)"/>
<circle class="ring" cx="742" cy="49" r="11"/>
<circle class="dot" cx="742" cy="49" r="5"/>
<text class="live" x="758" y="54">LIVE</text>
"""
    return head.replace("__H__", str(h)).replace("__HM2__", str(h - 2)) + "\n".join(parts) + "\n</svg>\n"

def thanks_svg(per_user=None):
    # 鸣谢卡不重复列贡献者（贡献者只在头像墙出现）
    return card("鸣谢贡献者", [
        "感谢每一位把歌词做细、把注音对准的人。",
        "你的名字也会出现在上面的头像墙里。",
    ], h=184)


def replace_between(text, start, end, body):
    pat = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if not pat.search(text):
        return text
    return pat.sub(f"{start}\n{body}\n{end}", text, count=1)


def main():
    files, releases, per_user = collect()
    total_points = sum(per_user.values()) * POINTS_PER_SONG

    # 最近上传单独一张 recent.svg 卡（歌名/贡献者/日期），stats 不再重复列
    (ROOT / "assets/banner.svg").write_text(banner_svg(), encoding="utf-8")
    for fname, label, live in (("head-live", "实时贡献", True),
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
        rel = f.relative_to(ROOT).as_posix()
        # raw 直链 .ttml 文件本身（text/plain，只作无发行版时的预览兜底）
        raw = f"https://raw.githubusercontent.com/{REPO}/main/{quote(rel)}"
        # 发行版附件直链 releases/download/<tag>/<附件名>，点开即下载落文件，
        # 不跳发行版页面；优先用 API 给的 browser_download_url（附件名已被
        # GitHub 净化时以 API 为准）。
        asset_url = None
        for r in releases:
            name = r.get("name") or ""
            body = r.get("body") or ""
            if not (f.stem in name or f.stem.split("（")[0].strip() in name
                    or (name and name in f.stem) or f.name in body):
                continue
            for a in r.get("assets") or []:
                if (a.get("name") or "").lower().endswith(".ttml"):
                    asset_url = a.get("browser_download_url") or (
                        f"https://github.com/{REPO}/releases/download/"
                        f"{quote(r.get('tag_name') or '')}/{quote(a['name'])}")
                    break
            if asset_url:
                break
        # 只留一个下载按钮：优先发行版附件直链（真下载落文件）；
        # raw 直链返回 text/plain，手机点开是文本预览，只在无发行版时
        # 兜底并明确标注「预览」，不冒充下载。
        # 预览歌词：跳工具页 ?preview=<文件名> 自动歌词板预览（只读）
        preview_url = ("https://zjbenjamin.github.io/ttml-xiu-gai/?preview="
                       + quote(f.name))
        preview_btn = (
            f'<a href="{escape(preview_url, quote=True)}"><img alt="预览歌词" '
            f'src="https://img.shields.io/badge/预览歌词-歌词板-a78bfa?style=flat-square"></a>')
        if asset_url:
            buttons = preview_btn + " " + (
                f'<a href="{escape(asset_url, quote=True)}"><img alt="下载文件" '
                f'src="https://img.shields.io/badge/下载文件-.ttml-38bdf8?style=flat-square"></a>')
        else:
            buttons = preview_btn
        return f'<p><strong>{escape(f.stem)}</strong><br>{buttons}</p>'
    lyrics_md = "\n".join([lyric_row(f) for f in files] or ["<p>暂无歌词，期待第一首贡献。</p>"])

    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    text = text.replace("assets/contributors.svg", "assets/contributors-v2.svg")
    # 除歌词列表下载按钮与「一键贡献」功能按钮外，本地 SVG
    # （横幅/统计卡/头像墙/鸣谢卡/标题胶囊）一律不可点击：
    # 去掉外层 <a> 链接，只留 <img>，自动更新不回退。
    text = re.sub(
        r'<a\s[^>]*>\s*(<img\s[^>]*src="assets/[^"]+\.svg(?:\?v=[^"]*)?"[^>]*>)\s*</a>',
        r"\1", text)
    text = re.sub(r"<!-- STATS:START -->.*?<!-- STATS:END -->\n?", "", text, flags=re.S)
    # 最近上传卡放实时贡献板块（头像墙下方）；README 缺失时自动补回防回退，
    # 本地 SVG 不可点击，上面的剥离规则同样覆盖它。
    if "assets/recent.svg" not in text:
        recent_block = ('\n<p align="center">\n'
                        '  <img src="assets/recent.svg" alt="最近上传" width="900">\n'
                        '</p>\n')
        m = re.search(
            r'<img src="assets/contributors-v2\.svg(?:\?v=[^"]*)?" '
            r'alt="贡献者头像墙" width="900">\n</p>', text)
        if m:
            text = text[:m.end()] + "\n" + recent_block + text[m.end():]
    # 动态 SVG 引用加 ?v=<内容哈希> 绕 GitHub 图片缓存（camo）：
    # 内容一变 URL 就变，README 立刻显示新卡，不等缓存过期。
    for name in ("banner", "head-live", "head-lyrics", "head-contribute",
                 "head-thanks", "stats", "recent", "contributors-v2", "thanks"):
        svg_path = ROOT / f"assets/{name}.svg"
        if not svg_path.exists():
            continue
        ver = hashlib.sha256(svg_path.read_bytes()).hexdigest()[:8]
        text = re.sub(rf'src="assets/{re.escape(name)}\.svg(?:\?v=[^"]*)?"',
                      f'src="assets/{name}.svg?v={ver}"', text)
    text = replace_between(text, "<!-- LYRICS:START -->", "<!-- LYRICS:END -->", lyrics_md)
    readme.write_text(text, encoding="utf-8")
    print(f"歌词 {len(files)} 首，发行版 {len(releases)} 个，"
          f"贡献者 {len(per_user)} 人，总贡献值 {total_points} 分")


if __name__ == "__main__":
    main()
