#!/usr/bin/env python3
"""自动删除多余的重复发行版，只留一个正版。

背景：一键贡献重试 / 旧缓存页面曾把同一首歌建出 2-4 个发行版
（Believer、Dancing With Your Ghost 均四连发），靠手动删不长久。
本脚本每次运行把全部发行版按「同一首歌」分组，每组只留正版，
其余自动删除（发行版 + 对应 tag），正版内重复附件也只留一份。

同一首歌的判定（任一强证据命中即同组，宁可漏删不误删）：
1. .ttml 附件 digest（sha256）相同且大小相同；
2. 标题归一化相同（简繁/全半角/大小写/标点/括号尾缀折叠，
   尾随序号如「CHROMANCE 2」也折掉）且附件大小或 label 相同；
3. 说明「文件」字段 / 附件 label 归一化相同且标题歌名相同。
同歌名但歌手明确不同不算同组（判定 2/3 都带歌手或文件证据）。

正版选择：已发布 > 草稿；有完整 .ttml 附件 > 无附件；
tag 无「-2/-3」后缀 > 有后缀；标题带「歌名 - 歌手」> 不带；
其余取创建时间最早。

防竞态：刚建不到 30 秒、附件还没传完的发行版不删（等下一次
触发再清）；但附件 digest 已与正版完全一致的，说明已传完，
不受 30 秒限制。

触发方式：
- fix_asset_labels.py 开头调用（update-readme 工作流在 push .ttml /
  发行版 published、edited 时运行），无需改工作流即自动清理；
- 也可手动运行：python3 scripts/cleanup_duplicate_releases.py [--dry-run]
需要 GH_TOKEN/GITHUB_TOKEN 与 GITHUB_REPOSITORY 环境变量。
"""
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone

REPO = os.environ.get("GITHUB_REPOSITORY", "zjbenjamin/ttml-lyrics")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
GRACE_SECONDS = 30

# 常见繁→简（艺人名/歌名里高频字；与网页端搜索折叠同一思路，只折不改原文）
TRAD2SIMP = str.maketrans({
    "師": "师", "麼": "么", "這": "这", "們": "们", "個": "个", "來": "来",
    "時": "时", "會": "会", "國": "国", "愛": "爱", "夢": "梦", "淚": "泪",
    "風": "风", "雲": "云", "樂": "乐", "聲": "声", "聽": "听", "說": "说",
    "話": "话", "語": "语", "詞": "词", "詩": "诗", "書": "书", "寫": "写",
    "畫": "画", "點": "点", "燈": "灯", "門": "门", "開": "开", "關": "关",
    "還": "还", "過": "过", "進": "进", "遠": "远", "邊": "边", "裡": "里",
    "後": "后", "現": "现", "發": "发", "頭": "头", "臉": "脸", "眼": "眼",
    "見": "见", "長": "长", "飛": "飞", "鳥": "鸟", "魚": "鱼", "龍": "龙",
    "鳳": "凤", "蘭": "兰", "蓮": "莲", "櫻": "樱", "樹": "树", "葉": "叶",
    "華": "华", "麗": "丽", "潔": "洁", "靜": "静", "靈": "灵", "魂": "魂",
    "傷": "伤", "痛": "痛", "歡": "欢", "喜": "喜", "憂": "忧", "愁": "愁",
    "離": "离", "別": "别", "歸": "归", "鄉": "乡", "園": "园", "場": "场",
    "慶": "庆", "節": "节", "禮": "礼", "義": "义", "萬": "万", "億": "亿",
    "與": "与", "為": "为", "無": "无", "雙": "双", "對": "对", "應": "应",
    "當": "当", "從": "从", "將": "将", "讓": "让", "給": "给", "謝": "谢",
})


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
        body = r.read()
        return json.loads(body) if body else None


def list_releases():
    out, page = [], 1
    while True:
        batch = api(f"/repos/{REPO}/releases?per_page=100&page={page}")
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def fold(s):
    """归一化折叠：全半角、简繁、大小写，去空格与标点。"""
    s = unicodedata.normalize("NFKC", s or "").translate(TRAD2SIMP).lower()
    return "".join(ch for ch in s if ch.isalnum())


def strip_tail_paren(text):
    return re.sub(r"\s*[（(][^（）()]*[）)]\s*$", "", text or "").strip()


def title_key(release):
    """标题键：去括号尾缀、去尾随序号（CHROMANCE 2 → CHROMANCE）。"""
    title = strip_tail_paren((release.get("name") or "").strip())
    title = re.sub(r"\s+\d{1,2}$", "", title)
    return fold(title)


def song_key(release):
    title = strip_tail_paren((release.get("name") or "").strip())
    return fold(re.split(r"\s*[-–—]\s*", title, maxsplit=1)[0])


def ttml_assets(release):
    return [a for a in release.get("assets") or []
            if (a.get("name") or "").lower().endswith(".ttml")
            or (a.get("label") or "").lower().endswith(".ttml")]


def asset_digests(release):
    return {(a.get("digest"), a.get("size")) for a in ttml_assets(release)
            if a.get("digest") and (a.get("size") or 0) > 0}


def asset_sizes(release):
    return {a.get("size") for a in ttml_assets(release) if (a.get("size") or 0) > 0}


def asset_labels(release):
    return {fold(a.get("label")) for a in ttml_assets(release) if a.get("label")}


def file_field(release):
    body = release.get("body") or ""
    m = re.search(r"^\|\s*文件\s*\|\s*`?([^|`]+?)`?\s*\|\s*$", body, re.M)
    return fold(m.group(1)) if m else ""


def same_song(a, b):
    """两发行版是否同一首歌（强证据才算，见模块 docstring）。"""
    if asset_digests(a) & asset_digests(b):
        return True
    ta, tb = title_key(a), title_key(b)
    if ta and ta == tb:
        if asset_sizes(a) & asset_sizes(b):
            return True
        if asset_labels(a) & asset_labels(b):
            return True
        # 标题完全相同且至少一方无附件（空壳重复版）：同组，留有附件的
        if not ttml_assets(a) or not ttml_assets(b):
            return True
    fa, fb = file_field(a), file_field(b)
    labels_a = asset_labels(a) | ({fa} if fa else set())
    labels_b = asset_labels(b) | ({fb} if fb else set())
    if labels_a & labels_b and song_key(a) and song_key(a) == song_key(b):
        return True
    return False


def group_duplicates(releases):
    """并查集分组，只返回 size>1 的组。"""
    parent = list(range(len(releases)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(releases)):
        for j in range(i + 1, len(releases)):
            if same_song(releases[i], releases[j]):
                parent[find(i)] = find(j)
    groups = {}
    for i, rel in enumerate(releases):
        groups.setdefault(find(i), []).append(rel)
    return [g for g in groups.values() if len(g) > 1]


def keeper_score(release):
    """正版优先分（越大越优先）：已发布、有附件、tag 无后缀、标题完整。"""
    score = 0
    if not release.get("draft"):
        score += 8
    if any((a.get("size") or 0) > 0 and a.get("state") == "uploaded"
           for a in ttml_assets(release)):
        score += 4
    tag = release.get("tag_name") or ""
    if not re.search(r"-\d{1,2}$", tag):
        score += 2
    if " - " in (release.get("name") or ""):
        score += 1
    # 带副本后缀的标题/label 不是正版，干净的优先
    title = (release.get("name") or "").strip()
    if re.search(r"\s+\d{1,2}$", title) or \
            re.search(r"[（(]\d{1,2}[）)]\s*$", title):
        score -= 4
    if any(re.search(r"\s+\d{1,2}\.ttml$", a.get("label") or "", re.I)
           for a in ttml_assets(release)):
        score -= 2
    return score


def pick_keeper(group):
    return sorted(group, key=lambda r: (-keeper_score(r),
                                        r.get("created_at") or ""))[0]


def age_seconds(release, now=None):
    created = release.get("created_at") or ""
    try:
        dt = datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
    except ValueError:
        return float("inf")
    return (now or datetime.now(timezone.utc)).timestamp() - dt.timestamp()


def deletable(extra, keeper, now=None):
    """防竞态：太新的先不删，除非附件 digest 已与正版完全一致。"""
    if asset_digests(extra) & asset_digests(keeper):
        return True
    return age_seconds(extra, now) >= GRACE_SECONDS


def delete_release(release, dry_run=False):
    tag = release.get("tag_name") or ""
    print(f"{'[dry-run] ' if dry_run else ''}删除重复发行版："
          f"{tag}（{release.get('name')}）")
    if dry_run:
        return
    api(f"/repos/{REPO}/releases/{release['id']}", method="DELETE")
    if tag:
        try:
            api(f"/repos/{REPO}/git/refs/tags/{urllib.parse.quote(tag, safe='')}",
                method="DELETE")
        except Exception as e:  # tag 已不存在等，不掩盖主结果
            print(f"  tag {tag} 删除失败（可忽略）：{e}", file=sys.stderr)


def cleanup_duplicate_assets(release, dry_run=False):
    """正版内同 digest/同大小的重复附件只留一份（留 label 完整的最早一份）。"""
    seen, deleted = {}, 0
    assets = sorted(ttml_assets(release),
                    key=lambda a: (0 if a.get("label") else 1,
                                   a.get("created_at") or ""))
    for asset in assets:
        key = (asset.get("digest"), asset.get("size")) if asset.get("digest") \
            else (None, asset.get("size"), fold(asset.get("label")))
        if key in seen and (asset.get("size") or 0) > 0:
            print(f"{'[dry-run] ' if dry_run else ''}删除重复附件："
                  f"{release.get('tag_name')} / {asset.get('name')}")
            if not dry_run:
                api(f"/repos/{REPO}/releases/assets/{asset['id']}",
                    method="DELETE")
            deleted += 1
        else:
            seen[key] = asset
    return deleted


def cleanup(dry_run=False, releases=None, now=None):
    """主入口：返回 (删发行版数, 删附件数)。releases 可注入做测试。"""
    if releases is None:
        releases = list_releases()
    deleted_releases = deleted_assets = 0
    for group in group_duplicates(releases):
        keeper = pick_keeper(group)
        print(f"同歌 {len(group)} 个发行版，保留正版 "
              f"{keeper.get('tag_name')}（{keeper.get('name')}）")
        for extra in group:
            if extra is keeper:
                continue
            if not deletable(extra, keeper, now):
                print(f"  暂缓删除（刚建 {age_seconds(extra, now):.0f}s，"
                      f"等下次触发）：{extra.get('tag_name')}")
                continue
            delete_release(extra, dry_run)
            deleted_releases += 1
    # 正版与无重复的发行版也清内部重复附件
    keeper_ids = {id(pick_keeper(g)) for g in group_duplicates(releases)}
    grouped_ids = {id(r) for g in group_duplicates(releases) for r in g}
    for rel in releases:
        if id(rel) in grouped_ids and id(rel) not in keeper_ids:
            continue  # 已删（或暂缓）的多余版不用再清附件
        deleted_assets += cleanup_duplicate_assets(rel, dry_run)
    print(f"重复清理完成：删发行版 {deleted_releases} 个，"
          f"删重复附件 {deleted_assets} 个。")
    return deleted_releases, deleted_assets


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    dry_run = "--dry-run" in argv or os.environ.get("DRY_RUN") == "1"
    if not TOKEN:
        print("无 GH_TOKEN/GITHUB_TOKEN，跳过重复发行版清理", file=sys.stderr)
        return 0
    try:
        cleanup(dry_run=dry_run)
    except Exception as e:
        # 清理失败不拖垮 update-readme 主流程，下次触发再清
        print(f"重复发行版清理失败（下次触发重试）：{e}", file=sys.stderr)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
