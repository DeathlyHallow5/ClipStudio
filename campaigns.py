"""Clipping campaigns: brands and creators who pay for clips of their videos.

The list is read from the public "discover" page of Content Rewards (no
account, nothing paid) and only when the user asks for it. The campaign list
is part of that page's own data. Joining a campaign happens on their site.

How the page is read is adapted from PeakCut (MIT, see THIRD_PARTY.md).
"""
import json
import re
import urllib.request

URL = "https://contentrewards.com/c/discover/clipping"
PAGE = "https://contentrewards.com/c/campaigns/"
PLATFORMS = {"tiktok": "TikTok", "instagram": "Instagram", "youtube": "YouTube", "x": "X",
             "facebook": "Facebook", "snapchat": "Snapchat"}
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def _payload(page):
    """The page's data arrives as quoted pieces pushed one after another."""
    out = []
    for piece in re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', page):
        try:
            out.append(json.loads('"' + piece + '"'))
        except ValueError:
            continue
    return "".join(out)


def _text(value, limit):
    return " ".join(_CONTROL.sub(" ", str(value or "")).split())[:limit]


def _money(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return round(number, 2) if 0 <= number < 1e9 else 0.0


def _row(c):
    if not isinstance(c, dict):
        return None
    cid, title = str(c.get("id") or ""), _text(c.get("title"), 120)
    if not _UUID.fullmatch(cid) or not title:
        return None
    return {"id": cid, "title": title, "brand": _text(c.get("brand"), 60),
            "category": _text(c.get("category"), 40), "about": _text(c.get("description"), 500),
            "rate": _money(c.get("payoutSortRaw")),
            "per_view": c.get("type") == "cpm",  # otherwise a shared prize pool
            "budget": _money(c.get("budgetTotalRaw")), "left": _money(c.get("availableBudgetRaw")),
            "creators": int(_money(c.get("creatorCountRaw"))),
            "platforms": [PLATFORMS[p] for p in c.get("platforms") or [] if p in PLATFORMS],
            "apply": bool(c.get("requiresApplication")), "url": PAGE + cid}


def parse(page):
    """Every campaign of the page once, in the page's own order."""
    text, decoder, seen, out = _payload(page), json.JSONDecoder(), set(), []
    for found in re.finditer(r'"campaigns":\[', text):
        try:
            rows, _ = decoder.raw_decode(text, found.end() - 1)
        except ValueError:
            continue
        for c in rows:
            row = _row(c)
            if row and row["id"] not in seen:
                seen.add(row["id"])
                out.append(row)
    return out


def fetch():
    request = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"})
    with urllib.request.urlopen(request, timeout=30) as response:
        rows = parse(response.read().decode("utf-8", "replace"))
    if not rows:
        raise RuntimeError("Сайт Content Rewards изменил страницу, список кампаний не прочитался.")
    return rows
