#!/usr/bin/env python3
"""把发行版、仓库文件与附件统一补全为「歌名 - 歌手」。

查全部 releases，逐个规范化：
- 标题保持原有不改（覆盖更新不重算标题、不加尾随序号），
  只有标题缺失时才补全为「歌名 - 歌手」；
- 说明改为新样式：标题 + 表格（歌名/歌手/文件/贡献者）+
  下载/预览按钮链接，不露裸长链接，保留原歌词来源链接；
- 仓库 .ttml 文件名保留原有的歌名/歌手文件名，覆盖时不重命名；
  下载按钮指向 raw 文件，保存名即原文件名；
- 发行说明保留历次「覆盖更新：日期时间」记录，规范化时不抹掉；
- 附件 label 一律改为完整文件名（已有但不完整的也改）。
  GitHub 会净化附件实际文件名（非 ASCII 被去掉），无法保留中文名，
  故页面以完整 label 显示，完整文件名的下载走下载按钮；
- 无 .ttml 附件的发行版补传附件（英文安全名 + 完整 label）。

由 update-readme 工作流运行（push .ttml / 发行版发布后触发），
需要 GH_TOKEN/GITHUB_TOKEN 与 GITHUB_REPOSITORY 环境变量。

开头先自动删除多余的重复发行版（cleanup_duplicate_releases），
同一首歌只留一个正版，再做下面的规范化，避免给重复版白干活。
"""
import json
import os
import re
import sys
import urllib.parse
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
        return json.load(r) if r.status != 204 else None


def _fnv8(text):
    # 与网页端 ghHashKey 同算法，安全名两边一致
    h = 0x811C9DC5
    for ch in text:
        h ^= ord(ch)
        h = (h * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def ascii_slug(name):
    stem = re.sub(r"\.ttml$", "", name, flags=re.I)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", stem).strip("-")
    # 全非 ASCII 时可能只剩尾随数字（…歌手 2 -> 2.ttml），看不出是哪首
    if not re.search(r"[A-Za-z]", slug):
        return "lyrics-" + _fnv8(name) + ".ttml"
    # 剥掉非 ASCII 后同 slug 会撞名（Lemon-米津玄师 / Lemon-另一歌手），带哈希区分
    if any(ord(c) > 127 for c in stem):
        slug += "-" + _fnv8(name)
    return slug + ".ttml"


def repo_ttml_files():
    return sorted(p.name for p in ROOT.glob("*.ttml"))


def list_releases():
    out, page = [], 1
    while True:
        batch = api(f"/repos/{REPO}/releases?per_page=100&page={page}")
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def upload_asset(release, filepath, label):
    name = ascii_slug(label)
    url = (f"https://uploads.github.com/repos/{REPO}/releases/{release['id']}/assets"
           f"?name={urllib.parse.quote(name)}&label={urllib.parse.quote(label)}")
    req = urllib.request.Request(
        url, method="POST", data=filepath.read_bytes(),
        headers={"Accept": "application/vnd.github+json",
                 "Authorization": f"Bearer {TOKEN}",
                 "Content-Type": "application/octet-stream"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def clean(value):
    return (value or "").strip().strip("`").strip().strip("*").strip()


def parse_field(body, field):
    m = re.search(rf"^\|[^|]*?{field}\s*\|\s*(.+?)\s*\|\s*$", body, re.M)
    if not m:
        m = re.search(rf"^[-*]?\s*{field}\s*[:：]\s*(.+?)\s*$", body, re.M)
    value = clean(m.group(1)) if m else ""
    return "" if value in ("-", "—", "–") else value


def strip_tail_paren(text):
    return re.sub(r"\s*[（(][^（）()]*[）)]\s*$", "", text).strip()


def filename_part(text):
    text = text.replace("/", " & ")
    text = re.sub(r'[\\:*?"<>|]', " ", text)
    return re.sub(r"\s+", " ", text).strip()


def match_file(body, title, song, file_field, repo_files):
    if file_field in repo_files:
        return file_field
    decoded = urllib.parse.unquote(body)
    for name in repo_files:
        if name in body or name in decoded:
            return name
    # 歌名+歌手全对上优先；只对歌名时须歌手也对得上或缺歌手，
    # 不能按字母序拿同歌名另一歌手的版本顶替
    artist = parse_field(body, "歌手")
    for name in repo_files:
        stem = name[:-5]
        if song and artist and stem == f"{song} - {artist}":
            return name
    for key in (song, title):
        if not key:
            continue
        for name in repo_files:
            stem = name[:-5]
            if stem == key:
                return name
            if stem.startswith(key + " - "):
                file_artist = stem[len(key) + 3:]
                if not artist or file_artist == artist:
                    return name
    return file_field if file_field.endswith(".ttml") else ""


def extract_sources(body):
    # 与网页端 ghExtractSources 同口径：GitHub/仓库/raw/工具站
    # （含预览链接）都不算歌词来源，免得规范化时把工具链接
    # 当「来源1」写回去、越积越多还裸露
    urls = []
    for url in re.findall(r"https?://[^\s)>\]]+", body or ""):
        url = url.rstrip(".,，。)）】>")
        if re.search(r"github\.com/|raw\.githubusercontent\.com/"
                     r"|zjbenjamin\.github\.io/", url):
            continue
        if url not in urls:
            urls.append(url)
    return urls[:8]


def md_escape(s):
    return re.sub(r"([\\`*_\[\]<>|])", r"\\\1", s or "")


def source_links_md(sources):
    # 来源链接不裸露：只显示「来源 N · 域名」，URL 空格/括号编码
    out = []
    for i, u in enumerate((sources or [])[:8]):
        host = urllib.parse.urlparse(u).hostname or ""
        host = re.sub(r"^www\.", "", host)
        safe = (u.strip().replace(" ", "%20").replace("(", "%28")
                .replace(")", "%29").replace("<", "%3C").replace(">", "%3E"))
        label = f"来源 {i + 1}" + (f" · {host}" if host else "")
        out.append(f"[{label}]({safe})")
    return "　·　".join(out)


def overwrite_lines(body):
    out = []
    for ln in (body or "").splitlines():
        if re.match(r"^[-*]?\s*覆盖更新[:：]", ln.strip()):
            line = ln.strip().lstrip("-* ").strip()
            if line not in out:
                out.append(line)
    return out


def build_body(title, song, artist, target_file, contributor, sources,
               keep_overwrite=()):
    # 发行说明美化标准（与网页端 ghReleaseBody、工作流 notes_for
    # 同一模板，改一处须三处同步）：标题+引用+emoji 表格+按钮行，
    # 来源只显示域名不裸露长链接，覆盖记录 ### 🕘 分节
    quoted = urllib.parse.quote(target_file)
    raw = f"https://raw.githubusercontent.com/{REPO}/main/{quoted}"
    blob = f"https://github.com/{REPO}/blob/main/{quoted}"
    preview = ("https://zjbenjamin.github.io/ttml-xiu-gai/?preview=" + quoted)
    who = contributor if contributor and contributor != "—" else ""
    size_row = ""
    try:
        size = (ROOT / target_file).stat().st_size
        size_text = f"{size / 1024:.1f} KB" if size >= 1024 else f"{size} 字节"
        size_row = f"| 💾 大小 | {size_text} |\n"
    except OSError:
        pass
    lines = [
        f"## 🎵 {md_escape(title)}",
        "",
        "> TTML 逐字歌词" + (f" · 由 {who} 一键贡献" if who else ""),
        "",
        "| 项目 | 内容 |",
        "| --- | --- |",
        f"| 🎤 歌名 | {md_escape(song)} |",
    ]
    if artist:
        lines.append(f"| 🌟 歌手 | {md_escape(artist)} |")
    lines += [
        f"| 📄 文件 | `{target_file.replace('`', '')}` |",
    ]
    if size_row:
        lines.append(size_row.rstrip("\n"))
    if who:
        lines.append(f"| 🙌 贡献者 | {who} |")
    lines += [
        "| 🛠️ 来源 | [TTML 修改](https://zjbenjamin.github.io/ttml-xiu-gai/) 一键贡献 |",
        "",
        f"[⬇️ **下载歌词**]({raw})　[▶️ **预览歌词**]({preview})　"
        f"[📂 **仓库文件**]({blob})",
        "",
        "---",
        "",
        "附件即歌词文件，下载后导入支持 TTML 的播放器（如光锥音乐）即可使用。"
        + (f"感谢 {who} 的贡献。" if who.startswith("@") else "")
        + "想贡献你的歌词：打开 [TTML 修改]"
          "(https://zjbenjamin.github.io/ttml-xiu-gai/)，"
          "登录 GitHub 后一键贡献即可。",
    ]
    if sources:
        lines += ["", f"**🔗 歌词来源**　{source_links_md(sources)}"]
    if keep_overwrite:
        lines += ["", "---", "", "### 🕘 覆盖记录", ""] + \
            [f"- {ln}" for ln in keep_overwrite]
    return "\n".join(lines) + "\n"

def main():
    if not TOKEN:
        print("缺少 GH_TOKEN/GITHUB_TOKEN", file=sys.stderr)
        return 1
    # 先自动删多余的重复发行版（同歌只留正版），失败不拖垮规范化
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import cleanup_duplicate_releases
        cleanup_duplicate_releases.cleanup()
    except Exception as e:
        print(f"重复发行版清理失败（下次触发重试）：{e}", file=sys.stderr)
    repo_files = repo_ttml_files()
    changed = 0
    for rel in list_releases():
        if rel.get("draft"):
            continue
        body = rel.get("body") or ""
        old_title = (rel.get("name") or "").strip()
        song = parse_field(body, "歌名")
        artist = parse_field(body, "歌手")
        file_field = parse_field(body, "文件")
        contributor = parse_field(body, "贡献者")
        matched = match_file(body, old_title, song, file_field, repo_files)
        file_song = file_artist = ""
        if matched.endswith(".ttml") and " - " in matched[:-5]:
            file_song, file_artist = matched[:-5].split(" - ", 1)
        if song and " - " in song:
            head, tail = song.split(" - ", 1)
            if not artist:
                song, artist = head.strip(), tail.strip()
            elif tail.strip() == artist.strip():
                song = head.strip()
            # 歌名本身带「 - 」且尾段不是歌手：保留完整歌名，不截断
        song = song or file_song or strip_tail_paren(old_title)
        artist = artist or file_artist
        artist_title = filename_part(strip_tail_paren(artist))
        # 发行标题保持原来的，覆盖更新不重算、不加尾随序号
        title = old_title or (f"{song} - {artist_title}" if artist_title else song)
        # 文件名保留原有的歌名/歌手文件名，覆盖不重命名
        if matched:
            target_file = matched
        elif song and artist_title:
            target_file = f"{filename_part(song)} - {artist_title}.ttml"
        else:
            target_file = f"{filename_part(song)}.ttml"
            print(f"警告：{old_title} 缺歌手信息，无法补全文件名")
        if not contributor:
            login = (rel.get("author") or {}).get("login", "")
            contributor = ("自动发布（@github-actions）" if login in ("github-actions[bot]", "github-actions")
                           else f"@{login}" if login else "—")
        new_body = build_body(title, song, strip_tail_paren(artist), target_file,
                              contributor, extract_sources(body),
                              overwrite_lines(body))
        if old_title != title or body.strip() != new_body.strip():
            payload = {"body": new_body}
            if old_title != title:
                payload["name"] = title
            api(f"/repos/{REPO}/releases/{rel['id']}", method="PATCH",
                payload=payload)
            print(f"更新发行版：{old_title} -> {title}")
            changed += 1
        assets = [a for a in rel.get("assets", [])
                  if a["name"].lower().endswith(".ttml")
                  or (a.get("label") or "").lower().endswith(".ttml")]
        if not assets:
            local = ROOT / target_file
            if local.exists():
                upload_asset(rel, local, target_file)
                print(f"{title}：补传附件 label={target_file}")
                changed += 1
            else:
                print(f"警告：{title} 无附件且仓库无 {target_file}")
        for asset in assets:
            if asset.get("label") != target_file:
                api(f"/repos/{REPO}/releases/assets/{asset['id']}", method="PATCH",
                    payload={"label": target_file})
                print(f"{title}：附件 label {asset.get('label')} -> {target_file}")
                changed += 1
    print(f"完成，共 {changed} 处更新")
    return 0


if __name__ == "__main__":
    sys.exit(main())
