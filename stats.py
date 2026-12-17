"""Statistics of the user's own channels: views per video, collected from
the public channel pages (yt-dlp, no login), and what they say:

* per channel — videos, views, typical (median) views, growth since yesterday;
* per topic — which hashtags/themes get more views than usual *for the
  channel they were posted on* (so a big and a small channel can be
  compared), e.g. «#рыбалка ×2.1»;
* per project — the same for whole podcasts.

Uploaded videos are matched to the queue items they came from (by link or
title), so the topic of a clip is the tags it was posted with.
"""
import json
import os
import re
import statistics
from datetime import date, datetime
from pathlib import Path

STATS_FILE = Path(os.path.expanduser("~")) / ".clipstudio2_stats.json"
LIMIT = 80          # newest videos read per channel
MIN_VIDEOS = 2      # a topic needs at least this many videos to be shown
# Tags everyone puts everywhere — they say nothing about the topic.
GENERIC = set("""shorts short fyp foryou foryoupage fy рек рекомендации рекомендация врек tiktok tiktoker
youtube youtubeshorts reels viral trend trending тренд тренды подпишись подписка like likes video видео
врекомендации хочуврек топ top ytshorts shortsvideo funny смешно юмор""".split())
_TAG = re.compile(r"#([\w\d_]+)", re.UNICODE)


def channel_url(account):
    """Public page with the channel's videos, from what the user typed in the
    channel settings (a link or @handle). None if nothing is set."""
    raw = (account.get("profile_url") or "").strip()
    if not raw:
        return None
    if account["platform"] == "youtube":
        if not raw.startswith("http"):
            raw = "https://www.youtube.com/" + ("" if raw.startswith("@") else "@") + raw
        raw = raw.split("?")[0].rstrip("/")
        for tail in ("/videos", "/featured", "/streams", "/shorts"):
            if raw.endswith(tail):
                raw = raw[: -len(tail)]
        return raw + "/shorts"
    if not raw.startswith("http"):
        raw = "https://www.tiktok.com/" + ("" if raw.startswith("@") else "@") + raw
    return raw.split("?")[0].rstrip("/")


def fetch(account, limit=LIMIT):
    """(followers or None, [video]) for one channel. video: id, title,
    views, likes, comments, url, posted (iso date or '')."""
    import yt_dlp
    url = channel_url(account)
    if not url:
        raise ValueError("не указана ссылка на канал")
    options = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": "in_playlist",
               "playlistend": limit, "js_runtimes": {"deno": {}, "node": {}}}
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=False)
    videos = []
    for e in info.get("entries") or []:
        if not e or not e.get("id"):
            continue
        stamp = e.get("timestamp")
        videos.append({
            "id": str(e["id"]),
            "title": e.get("description") or e.get("title") or "",
            "views": int(e.get("view_count") or 0),
            "likes": e.get("like_count"),
            "comments": e.get("comment_count"),
            "url": e.get("url") or e.get("webpage_url") or "",
            "posted": datetime.fromtimestamp(stamp).date().isoformat() if stamp else "",
        })
    return info.get("channel_follower_count"), videos


def _norm(text):
    text = _TAG.sub(" ", (text or "").lower())
    return "".join(ch for ch in text if ch.isalnum())[:40]


def tags_of(text):
    return [t.lower() for t in _TAG.findall(text or "")]


def match(videos, items):
    """Attach to each video the queue item it was uploaded from (same
    account): by video id in the saved link, else by the start of the title."""
    by_norm = [(_norm(i["title"]), i) for i in items if _norm(i["title"])]
    for v in videos:
        found = next((i for i in items if i.get("url") and v["id"] in i["url"]), None)
        if not found:
            n = _norm(v["title"])
            found = next((i for k, i in by_norm if n and (n.startswith(k[:30]) or k.startswith(n[:30]))), None)
        if found:
            v["item"] = found["id"]
            v["tags"] = [t.lstrip("#").lower() for t in found.get("tags") or []]
            v["group"] = found.get("group", "")
            v["file"] = found.get("file", "")
        else:
            v["tags"] = tags_of(v["title"])
    return videos


def load():
    try:
        return json.loads(STATS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"updated": "", "channels": {}, "seen": {}}


def save(data):
    tmp = STATS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, STATS_FILE)


def collect(accounts, queue_items, log=print, today=None):
    """Read every channel that has a link and store the result."""
    data = load()
    today = (today or date.today()).isoformat()
    for account in accounts:
        if not channel_url(account):
            continue
        log(f"Статистика «{account['name']}»…")
        entry = data["channels"].get(account["id"], {})
        try:
            followers, videos = fetch(account)
            items = [i for i in queue_items if i["account"] == account["id"]]
            entry = {"videos": match(videos, items), "followers": followers, "error": "",
                     "read_at": datetime.now().isoformat(timespec="minutes")}
            seen = data.setdefault("seen", {}).setdefault(account["id"], {})
            seen[today] = {v["id"]: v["views"] for v in videos}
            for old in sorted(seen)[:-2]:  # growth() compares the last two days
                del seen[old]
        except Exception as exc:
            entry["error"] = str(exc).splitlines()[-1][:300]
            log(f"«{account['name']}»: статистика не прочиталась — {entry['error']}")
        data["channels"][account["id"]] = entry
    data["updated"] = datetime.now().isoformat(timespec="minutes")
    save(data)
    return data


def _typical(videos):
    views = [v["views"] for v in videos]
    return statistics.median(views) if views else 0


def growth(data, account_id):
    """Views gained since the previous day that has a record, or None.

    Counted video by video: only the newest videos are read, so when a new one
    pushes an old one out, the difference of the totals would go down."""
    seen = data.get("seen", {}).get(account_id, {})
    days = sorted(seen)
    if len(days) < 2:
        return None
    before, now = seen[days[-2]], seen[days[-1]]
    # Newest first: an unknown video after the last known one is an old one that
    # came back into the list (something was deleted), not a new one.
    known = [i for i, video in enumerate(now) if video in before]
    last = known[-1] if known else len(now)
    return sum(max(0, views - before.get(video, 0)) for i, (video, views) in enumerate(now.items())
               if video in before or i < last)


def by_channel(data, accounts):
    rows = []
    for a in accounts:
        entry = data["channels"].get(a["id"])
        if not entry:
            continue
        videos = entry.get("videos") or []
        best = max(videos, key=lambda v: v["views"], default=None)
        rows.append({"account": a, "videos": len(videos), "views": sum(v["views"] for v in videos),
                     "typical": _typical(videos), "followers": entry.get("followers"),
                     "growth": growth(data, a["id"]), "best": best, "error": entry.get("error", ""),
                     "ours": sum(1 for v in videos if v.get("item"))})
    return rows


def _scored(data, accounts):
    """(video, account, views relative to the channel's typical video)."""
    for a in accounts:
        videos = (data["channels"].get(a["id"]) or {}).get("videos") or []
        typical = _typical(videos)
        for v in videos:
            yield v, a, (v["views"] / typical if typical else 0.0)


def by_topic(data, accounts, groups=()):
    """Topics (hashtags) sorted from the strongest: videos, typical views,
    'lift' = how many times better than usual on the same channel."""
    skip = set(GENERIC)
    for a in accounts:  # a channel's own tags are on all its videos
        skip.update(t.lstrip("#").lower() for t in (a.get("hashtags") or "").split())
    for g in groups:   # projects are shown separately
        skip.update(t.lstrip("#").lower() for t in (g.get("hashtags") or "").split())
    topics = {}
    for v, a, lift in _scored(data, accounts):
        for tag in set(v.get("tags") or []):
            if tag in skip or len(tag) < 3:
                continue
            t = topics.setdefault(tag, {"tag": tag, "lifts": [], "views": [], "channels": set(), "best": None})
            t["lifts"].append(lift)
            t["views"].append(v["views"])
            t["channels"].add(a["name"])
            if not t["best"] or v["views"] > t["best"]["views"]:
                t["best"] = v
    rows = [{"tag": t["tag"], "videos": len(t["views"]), "typical": statistics.median(t["views"]),
             "lift": statistics.median(t["lifts"]), "channels": sorted(t["channels"]), "best": t["best"]}
            for t in topics.values() if len(t["views"]) >= MIN_VIDEOS]
    return sorted(rows, key=lambda r: (-r["lift"], -r["videos"]))


def by_project(data, accounts, groups):
    rows = []
    for g in groups:
        scored = [(v, lift) for v, a, lift in _scored(data, accounts) if v.get("group") == g["id"]]
        if scored:
            views = [v["views"] for v, _ in scored]
            rows.append({"group": g, "videos": len(scored), "views": sum(views),
                         "typical": statistics.median(views), "lift": statistics.median(l for _, l in scored)})
    return sorted(rows, key=lambda r: -r["lift"])


def short(n):
    if n is None:
        return "—"
    n = float(n)
    for size, suffix in ((1e9, " млрд"), (1e6, " млн"), (1e3, " тыс")):
        if abs(n) >= size:
            return f"{n / size:.1f}".rstrip("0").rstrip(".") + suffix
    return str(int(n))


def report(data, accounts, groups=()):
    """Plain-text daily report (for Telegram)."""
    lines = [f"📊 ClipStudio — отчёт за {date.today():%d.%m}"]
    for r in by_channel(data, accounts):
        if r["error"]:
            lines.append(f"• {r['account']['name']}: ошибка — {r['error']}")
            continue
        g = r["growth"]
        lines.append(f"• {r['account']['name']}: {short(r['views'])} просмотров"
                     f"{f' (+{short(g)} за сутки)' if g else ''}, обычно {short(r['typical'])} на видео")
    topics = by_topic(data, accounts, groups)
    if topics:
        lines.append("\n🔥 Темы лучше обычного:")
        lines += [f"#{t['tag']} ×{t['lift']:.1f} ({t['videos']} видео)" for t in topics[:5] if t["lift"] > 1]
        weak = [t for t in topics if t["lift"] < .7][-3:]
        if weak:
            lines.append("🧊 Хуже обычного: " + ", ".join(f"#{t['tag']} ×{t['lift']:.1f}" for t in weak))
    projects = by_project(data, accounts, groups)
    if projects:
        lines.append("\n🎙 Проекты: " + ", ".join(f"{p['group']['name']} ×{p['lift']:.1f}" for p in projects))
    return "\n".join(lines)
