"""Twitch support: highlight signal from the chat replay of a stream recording.

YouTube gives a "most replayed" graph; Twitch does not. Chat is a better
signal for streams anyway: when something funny or crazy happens, viewers
flood the chat. We sample the chat replay along the recording through the
public GraphQL API the twitch.tv player uses, measure message density (with
extra weight for laughing / hype messages) and turn it into the same heatmap
format yt-dlp gives for YouTube, so selection.select() works unchanged.
"""
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor

# Public client id of the twitch.tv web player, not a personal key.
_CLIENT_ID = "kd1unb4b3q4t58fwlpcbzcbnm76a8fp"
_QUERY = ('query{video(id:"%s"){comments(contentOffsetSeconds:%d){edges{node{'
          'contentOffsetSeconds message{fragments{text}}}}}}}')
# Messages that mean "this moment is good": laughter, hype, shock.
_HYPE = re.compile(r"(?i)\b(?:lul|lol|kekw|omegalul|pog\w*|ez|wtf|ахах\w*|хаха\w*|кек\w*|лол|"
                   r"ору|жесть|имба|красава|ебать|wow|клип|clip)\b|[!?]{3,}|\){3,}")
REACTION_DELAY = 8  # chat reacts some seconds after the moment happened


def is_twitch(url):
    return bool(re.search(r"(^|\.)twitch\.tv/", url))


def vod_id(info):
    """Numeric recording id for a twitch.tv/videos/… page, else None (clips, live)."""
    match = re.fullmatch(r"v?(\d+)", str(info.get("id") or ""))
    return match.group(1) if match and "/videos/" in (info.get("webpage_url") or "") else None


def _sample(video, offset):
    body = json.dumps({"query": _QUERY % (video, offset)}).encode()
    request = urllib.request.Request("https://gql.twitch.tv/gql", data=body, headers={
        "Client-ID": _CLIENT_ID, "Content-Type": "application/json"})
    for _ in range(3):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                data = json.load(response)
            break
        except (OSError, ValueError):  # ValueError: a cut-off answer
            continue
    else:
        return None
    edges = ((((data.get("data") or {}).get("video") or {}).get("comments") or {}).get("edges")) or []
    times, hype = [], 0
    for edge in edges:
        node = edge.get("node") or {}
        times.append(float(node.get("contentOffsetSeconds") or 0))
        text = " ".join(f.get("text") or "" for f in (node.get("message") or {}).get("fragments") or [])
        hype += bool(_HYPE.search(text))
    return times, hype


def chat_heatmap(info, report=lambda _: None):
    """Heatmap entries [{'start_time', 'end_time', 'value'}] from chat activity.

    Empty when this is not a Twitch recording or its chat is unavailable.
    """
    video, total = vod_id(info), float(info.get("duration") or 0)
    if not video or total <= 0:
        return []
    # ~1 request per 15 s of stream, at most 1500 requests for very long streams.
    step = max(15, int(total / 1500) + 1)
    offsets = list(range(0, int(total), step))
    rates, done = {}, 0
    with ThreadPoolExecutor(8) as pool:
        for offset, result in zip(offsets, pool.map(lambda o: _sample(video, o), offsets)):
            done += 1
            if done % 40 == 0:
                report(f"Читаю чат Twitch · {round(done / len(offsets) * 100)}%")
            if not result or not result[0]:
                rates[offset] = 0.0
                continue
            times, hype = result
            span = max(times[-1] - offset, 1.0) if len(times) > 1 else step
            # messages per second, laughing/hype messages count double
            rates[offset] = (len(times) + hype) / max(span, 1.0)
    if not any(rates.values()):
        return []
    values = [rates[o] for o in offsets]
    smooth = [sum(values[max(0, i - 1):i + 2]) / len(values[max(0, i - 1):i + 2])
              for i in range(len(values))]
    return [{"start_time": max(0.0, o - REACTION_DELAY), "end_time": max(1.0, o - REACTION_DELAY + step),
             "value": v} for o, v in zip(offsets, smooth)]
